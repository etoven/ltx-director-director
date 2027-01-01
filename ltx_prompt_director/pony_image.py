"""Pony Realism SDXL checkpoint and local image pipeline."""
from pathlib import Path
import math

REPO = 'TheImposterImposters/PonyRealism-v2.2MainVAE'
REVISION = '177cdaff13b5b519156dd3e8fc87ae3d8c16f46a'
CHECKPOINT = 'ponyRealism_v22MainVAE.safetensors'
PREAMBLE = 'score_9, score_8_up, score_7_up, score_6_up, source_real, rating_explicit, '
NEGATIVE = 'score_4, score_3, score_2, score_1, low quality, blurry'


def with_preamble(prompt):
    # Keep standard Pony tags once, followed by the authored description.
    tags = {tag.strip().casefold() for tag in PREAMBLE.split(',') if tag.strip()}
    parts = prompt.strip().split(',')
    while parts and parts[0].strip().casefold() in tags:
        parts.pop(0)
    return PREAMBLE + ','.join(parts).strip()


def download(profile, token=None, config_only=False):
    from huggingface_hub import snapshot_download
    from .local_generation import data_root
    root = data_root() / 'models' / 'pony-realism'
    patterns = ['model_index.json', 'scheduler/*.json', 'text_encoder/*.json',
                'text_encoder_2/*.json', 'tokenizer/*', 'tokenizer_2/*',
                'unet/*.json', 'vae/*.json']
    if not config_only:
        patterns.append(CHECKPOINT)
    snapshot_download(REPO, revision=REVISION, allow_patterns=patterns,
                      local_dir=str(root), token=token)
    changes = {'pony_assets': str(root)}
    if (root / CHECKPOINT).is_file():
        changes['pony_model'] = str(root / CHECKPOINT)
    return changes



def edit_schedule_steps(steps, strength):
    """Choose the full SDXL schedule so strength truncation leaves exactly steps."""
    if steps < 1 or not math.isfinite(strength) or not 0 < strength <= 1:
        raise ValueError('Pony editing requires positive sampling steps and strength between 0 and 1.')
    total=math.ceil(steps/strength)
    # Diffusers truncates with int(total * strength); account for roundoff at
    # exact integer boundaries without changing the user's requested strength.
    while int(total*strength)<steps:
        total+=1
    while total>steps and int((total-1)*strength)>=steps:
        total-=1
    return total



class PonyRuntime:
    """One set of SDXL tensors shared by all compatible image workflows."""
    def __init__(self,pipe,offload):
        self.pipe=pipe
        self.offload=offload

    @property
    def vae(self):
        return self.pipe.vae

    def maybe_free_model_hooks(self):
        self.pipe.maybe_free_model_hooks()

    def pipeline(self,cls):
        if isinstance(self.pipe,cls):
            return self.pipe
        from .local_protocol import progress
        progress('Switching Pony workflow using the loaded SDXL tensors…')
        old=self.pipe
        if self.offload:
            old.maybe_free_model_hooks()
            old.remove_all_hooks()
        # All three SDXL pipelines accept the same U-Net, text encoders,
        # tokenizers and VAE. Retain their identity and adapter modifications.
        self.pipe=cls.from_pipe(old,torch_dtype=old.unet.dtype)
        if self.offload:
            self.pipe.enable_model_cpu_offload()
        return self.pipe


def generate(request):
    import torch
    from PIL import Image, ImageOps
    from diffusers import (StableDiffusionXLPipeline, StableDiffusionXLImg2ImgPipeline,
                           StableDiffusionXLInpaintPipeline, DPMSolverMultistepScheduler)
    from .local_protocol import progress, emit
    from .local_generation import validate_profile
    from .local_model_cache import model, job_scope
    profile = request['profile']
    validate_profile(profile, 'image')
    source = request.get('source')
    references = request.get('references', [])
    if references:
        raise ValueError('Pony Realism supports a source image and mask. Choose Flux for additional reference images.')
    mask = request.get('mask')
    cls = StableDiffusionXLInpaintPipeline if mask else StableDiffusionXLImg2ImgPipeline if source else StableDiffusionXLPipeline
    def load():
        progress('Loading Pony Realism SDXL…')
        device = profile.get('device', 'cuda')
        dtype = torch.float16 if device == 'cuda' else torch.float32
        pipe = cls.from_single_file(profile['pony_model'], config=profile['pony_assets'],
                                    torch_dtype=dtype, local_files_only=True)
        pipe.scheduler = DPMSolverMultistepScheduler.from_config(
            pipe.scheduler.config, algorithm_type='dpmsolver++', use_karras_sigmas=True)
        from .local_lora import active_loras
        from .local_pony_lora import has_loha, load_loha
        rows = active_loras(profile, 'pony', validate=True)
        names = []
        ordinary = []
        for row in rows:
            if has_loha(row['path']):
                progress(f'Loading Pony LyCORIS LoHa {Path(row["path"]).name} · {row["weight"]:g}')
                load_loha(pipe,row,progress)
            else:
                ordinary.append(row)
        for index, row in enumerate(ordinary):
            name = f'pony_{index}'
            progress(f'Loading Pony LoRA {Path(row["path"]).name} · {row["weight"]:g}')
            pipe.load_lora_weights(row['path'], adapter_name=name, local_files_only=True)
            names.append(name)
        if names:
            pipe.set_adapters(names, adapter_weights=[row['weight'] for row in ordinary])
        from .local_image_memory import place_pony
        offload = place_pony(pipe, profile, request)
        pipe.vae.enable_tiling()
        return PonyRuntime(pipe, offload)
    runtime=model(request,load)
    with job_scope(runtime.pipeline(cls),request) as pipe:
        width, height = int(request.get('width', 1024)), int(request.get('height', 1024))
        steps = int(request.get('steps', 30))
        text = request['prompt'].strip()
        from .local_lora import generation_prompt
        if request.get('operation') != 'image_edit':
            text = generation_prompt(text,profile,'pony')
        text = with_preamble(text)
        source_image = Image.open(source).convert('RGB').resize((width,height),Image.Resampling.LANCZOS) if source else None
        mask_image = Image.open(mask).convert('L').resize((width,height),Image.Resampling.LANCZOS) if mask else None
        strength = float(profile.get('pony_inpaint_strength',1.0) if mask else profile.get('pony_strength',.65))
        sampling_steps = steps
        schedule_steps = edit_schedule_steps(steps,strength) if source_image is not None else steps
        if source_image is not None:
            progress(f'Pony edit · {sampling_steps} denoising steps · strength {strength:g}')
        if mask_image is not None:
            if source_image is None or not mask_image.getbbox():
                raise ValueError('Pony inpainting requires a source image and nonempty painted mask.')
            progress(f'Pony inpainting · {width} × {height} · strength {strength:g}')
        def callback(pipeline, step, timestep, kwargs):
            progress('Rendering Pony Realism', (step + 1) / sampling_steps * 95,
                     step=step+1, sampling_steps=sampling_steps)
            done = step + 1
            if done < sampling_steps and (done == 1 or done % max(1,int(profile.get('pony_preview_every',profile.get('preview_every',5)))) == 0):
                latents = kwargs['latents'].detach()
                decode = profile.get('pony_preview_vae',profile.get('image_preview_vae',False))
                if decode:
                    from .local_vae_stages import preview_decode
                    from diffusers.utils.torch_utils import get_module_execution_device
                    dtype = pipe.vae.dtype
                    upcast = dtype == torch.float16 and pipe.vae.config.force_upcast
                    if upcast:
                        pipe.upcast_vae()
                    try:
                        values = latents.to(device=get_module_execution_device(pipe.vae), dtype=pipe.vae.post_quant_conv.weight.dtype)
                        with preview_decode():
                            decoded = pipe.vae.decode(values / pipe.vae.config.scaling_factor, return_dict=False)[0]
                        image = pipe.image_processor.postprocess(decoded, output_type='pil')[0]
                    finally:
                        if upcast:
                            pipe.vae.to(dtype=dtype)
                else:
                    # SDXL four-channel latent RGB projection, approximate noisy preview.
                    factors = latents.new_tensor(((.3920,.4054,.4549),(-.2634,-.0196,.0653),
                                                  (.0568,.1687,-.0755),(-.3112,-.2359,-.2076)))
                    rgb = torch.einsum('chw,cr->hwr',latents[0],factors).float().cpu()
                    pixels = ((rgb.clamp(-1,1)+1)*127.5).to(torch.uint8).numpy()
                    image = Image.fromarray(pixels)
                drafts.submit(image, 'pony-preview', source=source_image, mask=mask_image,
                              preview_mode='noisy' if decode else 'latent', vae_decoded=decode,
                              step=done, sampling_steps=sampling_steps)
            return kwargs
        args = dict(prompt=text, negative_prompt=profile.get('pony_negative', NEGATIVE),
                    num_inference_steps=schedule_steps, guidance_scale=float(profile.get('pony_cfg', 6.0)),
                    generator=torch.Generator('cpu').manual_seed(int(request.get('seed', 42))),
                    callback_on_step_end=callback, callback_on_step_end_tensor_inputs=['latents'])
        if source_image is not None:
            args['image'] = source_image
            args['strength'] = strength
            if request.get('guidance_scale') is not None:
                args['guidance_scale'] = float(request['guidance_scale'])
        else:
            args.update(width=width,height=height)
        if mask_image is not None:
            # SDXL inpaint otherwise defaults to its square training resolution.
            args.update(mask_image=mask_image,width=width,height=height,
                        original_size=(height,width),target_size=(height,width))
        from .local_image_previews import ImageDrafts
        with ImageDrafts(request['job_dir'], width, height, emit) as drafts:
            output = pipe(**args).images[0]
        if output.size != (width,height):
            raise RuntimeError(f'Pony returned {output.width} × {output.height}; expected {width} × {height}.')
        path = Path(request['job_dir']) / 'image.png'
        output.save(path)
        emit('result', path=str(path), media='image')
