"""Native H3 image generation and editing in Director's shared image worker."""
from pathlib import Path

from .local_generation import data_root
from .local_protocol import emit, progress

REPO = 'Comfy-Org/MiniMax-H3-Image'
FILE_SIZES = {'h3_image_model': 20979314802, 'h3_image_vae': 1168505312}
FILES = {
    'h3_image_model': 'diffusion_models/minimax_h3_image_pruned_int8_convrot.safetensors',
    'h3_image_vae': 'vae/minimax_h3_image_vae_fp16.safetensors',
}

PROCESSOR_FILES = ('chat_template.json', 'merges.txt', 'preprocessor_config.json', 'tokenizer.json',
                   'tokenizer_config.json', 'video_preprocessor_config.json', 'vocab.json')


def processor(profile):
    return Path(profile.get('h3_image_assets') or profile.get('video_assets') or
                data_root() / 'models' / 'h3-assets' / 'Ref2VA' / 'processor')


def processor_ready(profile):
    folder = processor(profile)
    return all((folder / name).is_file() for name in PROCESSOR_FILES)


def encoder(profile):
    return profile.get('h3_image_encoder') or profile.get('video_encoder') or ''


def check_file(path, label):
    if not path or not Path(path).is_file() or Path(path).suffix.lower() != '.safetensors':
        raise ValueError(f'Choose a {label} safetensors file in Settings → Local models → Images · H3.')


def validate(profile):
    if profile.get('device', 'cuda') != 'cuda':
        raise ValueError('H3-Image requires the CUDA engine.')
    check_file(encoder(profile), 'MiniMax H3 Qwen3-VL encoder')
    for key, label in [('h3_image_model', 'pruned H3-Image checkpoint'), ('h3_image_vae', 'H3-Image VAE')]:
        check_file(profile.get(key), label)
        path = Path(profile[key])
        if path.name == Path(FILES[key]).name and path.stat().st_size != FILE_SIZES[key]:
            raise ValueError(f'{path.name} has an unexpected size. Check the download in Images · H3.')
        if profile[key] in (profile.get('video_model'), profile.get('video_vae')):
            raise ValueError('The encoder and processor can be shared. Select dedicated H3-Image weights and VAE.')
    if not processor_ready(profile):
        raise ValueError('Choose Get processor files in Settings → Local models → Images · H3.')


def setup(request):
    from huggingface_hub import hf_hub_download

    profile = request['profile']
    changes = {}
    folder = data_root() / 'models' / 'MiniMax-H3-Image'
    token = request.get('hf_token') or None
    if request['kind'] == 'download':
        check_file(encoder(profile), 'MiniMax H3 Qwen3-VL encoder')
    if not processor_ready(profile):
        progress('Getting H3-Image processor files…')
        for name in PROCESSOR_FILES:
            hf_hub_download('MiniMaxAI/MiniMax-H3-Image', 'processor/' + name, local_dir=folder, token=token)
        changes['h3_image_assets'] = str(folder / 'processor')
    if request['kind'] == 'download':
        for key, name in FILES.items():
            current = Path(profile.get(key) or '')
            if current.name == Path(name).name and current.is_file() and current.stat().st_size == FILE_SIZES[key]:
                continue
            progress('Downloading ' + name + '…')
            changes[key] = hf_hub_download(REPO, name, local_dir=folder, token=token)
    emit('result', profile_changes=changes, message='H3-Image files ready. Save settings to use your selections.')


def register_image_models():
    """Extend the pinned DiffSynth registry only for the two supported tensor layouts."""
    from diffsynth.configs import MODEL_CONFIGS, VRAM_MANAGEMENT_MODULE_MAPS as maps

    dit = __package__ + '.local_h3_image_dit.'
    vae = __package__ + '.local_h3_image_vae.'
    transformer = dit + 'H3ImageTransformer'
    codec = vae + 'MiniMaxH3ImageVAE'
    if transformer in maps:
        return
    # Keep the input, conditioning, time, refiner and six output projections in floating point.
    exclude = ['video_patch_proj', 'condition_proj', 'adaln_proj.linear', 'final_layer.video_out']
    exclude.extend(f'token_refiner.blocks.{i}.{layer}' for i in range(2)
                   for layer in ('attn.qkv_proj', 'attn.out_proj', 'mlp.fc1', 'mlp.fc2'))
    maps[transformer] = dict(maps['diffsynth.models.minimax_h3_dit_comfy.MiniMaxH3DiTComfyPruned'])
    maps[codec] = dict(maps['diffsynth.models.minimax_h3_video_vae.MiniMaxH3VideoVAE'])
    for layer in ('torch.nn.Conv2d', 'torch.nn.GroupNorm'):
        maps[codec][layer] = 'diffsynth.core.vram.layers.AutoWrappedModule'
    MODEL_CONFIGS.extend([
        dict(model_hash='f4559d2cb6a7ca48162d36736555ea22', model_name='minimax_h3_image_dit',
             model_class=transformer, state_dict_converter=dit + 'image_keys',
             quant_config=dict(method='comfy_kitchen_int8_w8a8', load_prequantized=True,
                               exclude_modules=exclude)),
        dict(model_hash='e16b57e3180a14235ffcaad014ce2772', model_name='minimax_h3_image_vae',
             model_class=codec, state_dict_converter=vae + 'MiniMaxH3ImageVAEStateDictConverter'),
    ])


def load_pipeline(profile):
    progress('Opening MiniMax H3-Image…')
    import torch
    from diffsynth.core import ModelConfig
    from .local_h3_image_pipeline import MiniMaxH3ImagePipeline
    from .local_h3_quant import (register_encoder, use_cublas_int8, stream_ref2va_projections,
                                 ChunkedH3MLP, MiniMaxH3MLP)

    register_image_models()
    register_encoder(encoder(profile))
    use_cublas_int8()
    offload = profile.get('offload', True)
    reserve = float(profile.get('h3_image_reserve', 2.5))
    limit = max(0, torch.cuda.mem_get_info()[1] / 2**30 - reserve) if offload else None
    if offload:
        progress(f'H3-Image disk offload · {reserve:.2f} GiB reserve · {limit:.2f} GiB device ceiling')

    def config(path, dtype):
        options = dict(offload_device='disk', offload_dtype='disk', onload_device='disk', onload_dtype='disk',
                       preparing_device='cuda', preparing_dtype=dtype, computation_device='cuda',
                       computation_dtype=dtype) if offload else {}
        return ModelConfig(path=str(path), **options)

    pipe = MiniMaxH3ImagePipeline.from_pretrained(
        device='cuda', torch_dtype=torch.bfloat16, vram_limit=limit,
        model_configs=[config(profile['h3_image_model'], torch.bfloat16),
                       config(encoder(profile), torch.bfloat16),
                       config(profile['h3_image_vae'], torch.float16)],
        processor_config=ModelConfig(path=str(processor(profile))))
    if any(model is None for model in (pipe.dit, pipe.text_encoder, pipe.vae)):
        raise ValueError('H3-Image requires the pruned INT8 ConvRot checkpoint, H3 Qwen3-VL and image VAE.')
    for module in pipe.dit.modules():
        if type(module) is MiniMaxH3MLP:
            module.__class__ = ChunkedH3MLP
    stream_ref2va_projections(pipe)
    return pipe


def generate(request):
    if request.get('operation') != 'image_generation' and not request.get('source'):
        raise ValueError('MiniMax H3-Image editing needs a source picture.')
    profile = request['profile']
    steps = int(request.get('steps', profile.get('h3_image_steps', 6)))
    if not 1 <= steps <= 100:
        raise ValueError('H3-Image sampling steps must be between 1 and 100.')
    validate(profile)
    pictures = ([{'path': request['source']}] if request.get('source') else []) + list(request.get('references') or [])
    if len(pictures) > 16:
        raise ValueError('H3-Image accepts up to 16 pictures including the source.')
    width, height = request['width'], request['height']
    if any(side % 32 or not 256 <= side <= 4096 for side in (width, height)):
        raise ValueError('H3-Image requires a 32-pixel grid from 256 to 4096 pixels per side.')
    from PIL import Image, ImageOps
    from .local_memory import snapshot
    from .local_model_cache import job_scope, model
    from .local_previews import latent_rgb
    from .local_image_previews import ImageDrafts

    root = Path(request['job_dir'])
    with job_scope(model(request, lambda: load_pipeline(profile)), request) as pipe:
        progress(f'Encoding prompt and {len(pictures)} picture(s)…', 5)
        images = []
        for picture in pictures:
            if picture.get('path') and Path(picture['path']).is_file():
                with Image.open(picture['path']) as im:
                    images.append(ImageOps.exif_transpose(im).convert('RGB'))
            else:
                from .local_worker import _pil_reference
                image = _pil_reference(picture)
                if image is None:
                    raise ValueError('A reference image is missing.')
                images.append(image)
        with ImageDrafts(root, width, height, emit) as drafts:
            tiny = None
            use_tiny = profile.get('h3_image_preview_tiny') is True

            def step(done, latents, noise, sigma):
                nonlocal tiny, use_tiny
                progress(f'Sampling H3-Image · step {done}/{steps} complete', 20 + 70 * done / steps, step=done, sampling_steps=steps)
                estimate = latents - sigma * noise
                if use_tiny:
                    try:
                        from .local_tiny_preview import load, image_frame
                        if tiny is None:
                            tiny = load(profile, estimate.device)
                        draft = Image.fromarray(image_frame(tiny, estimate))
                    except Exception as error:
                        tiny = None
                        use_tiny = False
                        emit('log', message=f'TinyVAE unavailable ({error}). Using latent previews.')
                if not use_tiny:
                    draft = Image.fromarray(latent_rgb(estimate)[0])
                if done == steps:
                    tiny = None
                drafts.submit(draft, 'h3-image', step=done, sampling_steps=steps,
                              preview_mode='tiny' if use_tiny else 'latent', vae_decoded=use_tiny)

            # Do not silently upscale a 1K request to a 2K sampling grid.
            output = pipe(prompt=request['prompt'], edit_image=images or None, width=width, height=height,
                          min_generation_area=0, seed=int(request.get('seed', 42)),
                          tile_encode_batch_size=1, tile_decode_batch_size=4,
                          num_inference_steps=steps, progress_bar_cmd=iter, step_callback=step)
        path = root / 'image.png'
        output.save(path)
        snapshot('H3-Image decode')
        emit('result', path=str(path), media='image')
