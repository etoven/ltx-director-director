"""Inference process entrypoint. No Qt, web server, or ComfyUI dependency."""
from __future__ import annotations
import contextlib
import json
import math
import os
from pathlib import Path
import sys
import time

from .local_protocol import emit, progress
from . import local_vae_stages as vae_stages


def _pil_reference(value):
    from PIL import Image
    import base64
    from io import BytesIO
    if value.get('path') and Path(value['path']).is_file(): return Image.open(value['path']).convert('RGB')
    data = value.get('image', '')
    if data.startswith('data:image/'):
        return Image.open(BytesIO(base64.b64decode(data.split(',', 1)[1]))).convert('RGB')
    return None


def prepare_float_checkpoint(path, cache, callback=progress):
    """Expand scaled FP8 one tensor at a time, without a full in-memory state dict.

    The source is immutable; the derived safetensors cache is written atomically.
    This supports the scaled FP8 Klein and Qwen encoder files commonly distributed
    separately from tokenizer/config folders. It does not reinterpret INT4/AWQ.
    """
    import hashlib
    import struct
    import torch
    from safetensors import safe_open
    path = Path(path)
    with path.open('rb') as stream:
        size = struct.unpack('<Q', stream.read(8))[0]
        if size > 64 * 1024 * 1024: raise ValueError('Invalid safetensors header.')
        header = json.loads(stream.read(size))
    floats = {'F8_E4M3', 'F8_E5M2', 'F8_E4M3FN', 'F8_E5M2FNUZ', 'F8_E4M3FNUZ'}
    if not any(v.get('dtype') in floats for k, v in header.items() if k != '__metadata__'):
        return str(path)
    identity = str(path.resolve()) + str(path.stat().st_mtime_ns) + str(path.stat().st_size)
    target = Path(cache) / (hashlib.sha256(identity.encode()).hexdigest() + '.safetensors')
    if target.is_file(): return str(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    converted = {}; offset = 0
    for key, info in header.items():
        if key == '__metadata__' or key.endswith(('.weight_scale', '.input_scale')): continue
        amount = math.prod(info['shape']) * (2 if info['dtype'] in floats else
                 (info['data_offsets'][1] - info['data_offsets'][0]) // max(1, math.prod(info['shape'])))
        converted[key] = {**info, 'dtype': 'BF16' if info['dtype'] in floats else info['dtype'],
                          'data_offsets': [offset, offset + amount]}
        offset += amount
    import shutil
    if shutil.disk_usage(target.parent).free < offset + 512 * 1024 * 1024:
        raise RuntimeError(f'FP8 compatibility cache needs {offset / 2**30:.1f} GB of free disk space.')
    payload = json.dumps(converted, separators=(',', ':')).encode()
    payload += b' ' * (-len(payload) % 8)
    temporary = target.with_suffix('.partial')
    try:
        with safe_open(str(path), framework='pt', device='cpu') as tensors, temporary.open('wb') as stream:
            stream.write(struct.pack('<Q', len(payload))); stream.write(payload)
            for index, (key, info) in enumerate(converted.items()):
                tensor = tensors.get_tensor(key)
                if header[key]['dtype'] in floats:
                    tensor = tensor.to(torch.bfloat16)
                    scale_key = key.removesuffix('.weight') + '.weight_scale'
                    if scale_key in header:
                        scale = tensors.get_tensor(scale_key).to(torch.bfloat16)
                        if scale.ndim == 1 and tensor.ndim > 1 and scale.numel() == tensor.shape[0]:
                            scale = scale.reshape(-1, *([1] * (tensor.ndim - 1)))
                        tensor = tensor * scale
                stream.write(tensor.contiguous().reshape(-1).view(torch.uint8).numpy().tobytes())
                if index % 20 == 0:
                    callback('Preparing local weights ' + path.name + f' · {index + 1}/{len(converted)} tensors')
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return str(target)


def _load_image_pipeline(profile, request, *, inpaint=False):
    progress('Starting native image runtime…')
    import torch
    from PIL import Image
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from diffusers import Flux2KleinPipeline, Flux2Transformer2DModel, AutoencoderKLFlux2
    from safetensors.torch import load_file
    from .local_generation import data_root, validate_profile
    validate_profile(profile, 'image')
    assets = Path(profile['image_assets'])
    if not (assets / 'model_index.json').is_file():
        raise ValueError('Download the image configuration/tokenizer files in Local models first.')
    cache = data_root() / 'weight-cache'
    mixed = profile.get('image_variant','4b')=='9b'
    model_file = profile['image_model'] if mixed else prepare_float_checkpoint(profile['image_model'], cache)
    encoder_file = profile['image_encoder'] if mixed else prepare_float_checkpoint(profile['image_encoder'], cache)
    dtype = torch.bfloat16 if profile.get('device') != 'cpu' else torch.float32
    progress('Loading image model…')
    if mixed:
        from .local_image_quant import load_klein_transformer, load_mixed_qwen
        transformer = load_klein_transformer(model_file,assets,dtype,progress)
    else:
        transformer = Flux2Transformer2DModel.from_single_file(model_file, config=str(assets),
            subfolder='transformer', torch_dtype=dtype, local_files_only=True)
    # The Klein text encoder does not use its language-model head. Tie it to the
    # embeddings rather than inventing missing head weights from encoder-only files.
    import shutil
    te_root = cache / ('klein-encoder-' + profile.get('image_variant', '4b'))
    te_root.mkdir(parents=True, exist_ok=True)
    config = json.loads((assets / 'text_encoder/config.json').read_text())
    config['tie_word_embeddings'] = True
    (te_root / 'config.json').write_text(json.dumps(config))
    link = te_root / 'model.safetensors'
    if link.is_symlink() or link.exists(): link.unlink()
    try: link.symlink_to(Path(encoder_file).resolve())
    except OSError: shutil.copyfile(encoder_file, link)
    encoder = (load_mixed_qwen(encoder_file,te_root,dtype,progress) if mixed else
        AutoModelForCausalLM.from_pretrained(str(te_root), torch_dtype=dtype, local_files_only=True))
    for index, layer in enumerate(encoder.model.layers):
        layer.register_forward_pre_hook(lambda module, inputs, number=index + 1, total=len(encoder.model.layers):
            progress(f'Image prompt encoder · layer {number}/{total}'))
    tokenizer = AutoTokenizer.from_pretrained(str(assets / 'tokenizer'), local_files_only=True)
    vae_stages.report("image_load")
    vae = AutoencoderKLFlux2.from_config(str(assets / 'vae/config.json'))
    weights = load_file(profile['image_vae'], device='cpu')
    if any(key.startswith('encoder.down.') for key in weights):
        from diffusers.loaders.single_file_utils import convert_ldm_vae_checkpoint
        bn = {k: v for k, v in weights.items() if k.startswith('bn.')}
        weights = {**convert_ldm_vae_checkpoint(weights, vae.config), **bn}
    vae.load_state_dict(weights, strict=True); del weights
    vae.to(dtype=dtype)
    if inpaint:
        try:from diffusers import Flux2KleinInpaintPipeline
        except ImportError as error:raise RuntimeError('Prepare the local engine in Settings → Local models to install Flux Klein inpainting support.') from error
        pipeline_class=Flux2KleinInpaintPipeline
    else:pipeline_class=Flux2KleinPipeline
    pipe = pipeline_class.from_pretrained(str(assets), transformer=transformer,
        text_encoder=encoder, tokenizer=tokenizer, vae=vae, torch_dtype=dtype, local_files_only=True,
        is_distilled='base' not in Path(profile['image_model']).name.lower())
    from .local_lora import load_image_loras, generation_prompt
    load_image_loras(transformer, profile, progress)
    from .local_image_memory import place_flux
    place_flux(pipe, profile, request)
    pipe.vae.enable_tiling()
    return pipe


def image_generation(request):
    if request.get('operation') == 'upscale':
        from .image_upscale import upscale_request
        return upscale_request(request)
    if request['profile'].get('image_variant') == 'h3_image':
        from .local_h3_image import generate
        return generate(request)
    if request['profile'].get('image_variant') == 'pony':
        from .pony_image import generate
        return generate(request)
    import torch
    from PIL import Image
    from .local_generation import validate_profile
    from .local_lora import generation_prompt
    from .local_model_cache import model, job_scope
    profile=request['profile'];validate_profile(profile,'image')
    inpaint=request.get('operation')=='image_edit' and bool(request.get('mask'))
    with job_scope(model(request,lambda:_load_image_pipeline(profile,request,inpaint=inpaint)),request) as pipe:
        transformer=pipe.transformer
        width = int(request.get('width', 1024)); height = int(request.get('height', 1024))
        steps = int(request.get('steps', 30)); every = max(1, int(profile.get('preview_every', 5)))
        root = Path(request['job_dir']); started = [None]
        from .local_previews import FluxImagePreview
        from .local_image_previews import ImageDrafts
        drafts = ImageDrafts(root, width, height, emit)
        preview = FluxImagePreview(pipe, drafts, width, height, steps, every, decode_vae=profile.get('image_preview_vae',False))
        progress(f'Preview: VAE-decoded estimate · every {every} steps' if profile.get('image_preview_vae',False) is True else f'Preview: live latent RGB · no VAE decoding during sampling · every {every} steps')
        def sampling_started(*_):
            emit("progress", message="Rendering image")
            if started[0] is None:started[0]=time.monotonic()
        transformer.register_forward_pre_hook(sampling_started)
        def callback(pipeline, step, timestep, kwargs):
            done = step + 1
            eta = ((time.monotonic() - started[0]) / done * max(0, steps - done)
                   if started[0] is not None else None)
            progress('Rendering image', done / steps * 95, eta, step=done, sampling_steps=steps)
            preview.finish_step(done)
            return kwargs
        images = []
        if request.get('source'): images.append(Image.open(request['source']).convert('RGB'))
        for ref in request.get('references', []):
            image = _pil_reference(ref)
            if image is not None: images.append(image)
        image_prompt = request['prompt'] if request.get('operation')=='image_edit' else generation_prompt(request['prompt'],profile,'image')
        arguments = dict(prompt=image_prompt, width=width, height=height, num_inference_steps=steps,
            guidance_scale=float(request.get('guidance_scale', 4.0 if 'base' in Path(profile['image_model']).name.lower() else 1.0)),
            generator=torch.Generator('cpu').manual_seed(int(request.get('seed', 42))),
            callback_on_step_end=callback, callback_on_step_end_tensor_inputs=['latents'])
        if images and not inpaint: arguments['image'] = images
        encode = pipe.encode_prompt
        def encode_prompt(*args, **kwargs):
            progress('Encoding image prompt and references…')
            result = encode(*args, **kwargs)
            progress('Prompt encoded; starting image sampling…')
            return result
        pipe.encode_prompt = encode_prompt
        with drafts, vae_stages.codec_stages(pipe.vae, 'image'):
            if inpaint:
                from .flux_image_edit import inpaint_arguments
                arguments.update(inpaint_arguments(pipe,images[0],request['mask'],arguments['generator'],width,height))
                if len(images)>1:arguments['image_reference']=images[1]
            if inpaint:
                from .flux_image_edit import inpaint_noise_region
                with inpaint_noise_region(pipe,request['mask'],width,height):
                    output = pipe(**arguments).images[0]
            else:output = pipe(**arguments).images[0]
        progress('Saving output…')
        path = root / 'image.png'; output.save(path)
        emit('result', path=str(path), media='image')


def _blend_content_box(images):
    """Find stable, symmetric matte bars in source-sized boundary frames."""
    boxes = [image.convert('L').point(lambda value: 255 if value > 12 else 0).getbbox()
             for image in images]
    width, height = images[0].size
    if any(box is None for box in boxes):
        return None
    left, top, right, bottom = zip(*boxes)
    # Keep any area with visible content in any sampled frame. Only remove
    # opposing bars of nearly equal thickness with stable inner edges.
    def inset(a, b, extent):
        leading, trailing = min(a), extent - max(b)
        if (4 <= min(leading, trailing) <= max(leading, trailing) <= extent // 4
                and abs(leading - trailing) <= 3
                and max(a) - leading <= 3 and max(b) - min(b) <= 3):
            return min(leading, trailing)
        return 0

    x, y = inset(left, right, width), inset(top, bottom, height)
    return (x, y, width - x, height - y) if x or y else None


def _center_crop_aspect(image, aspect):
    """Keep native pixels and crop only the dimension outside the target aspect."""
    from .local_conditioning import center_crop_box

    return image.crop(center_crop_box(image.size, aspect))


def read_reference_video(path, *, start=0, duration=15, width=832, height=480, fps=24,
                         fill_tail=True, crop_matte=False, crop_aspect=None, frame_locked=False, blend_frames=None, video_crop=None):
    """Decode a bounded, trimmed silent reference without reading the full movie."""
    import av
    from PIL import Image, ImageOps
    start = max(0.0, float(start)); duration = min(15.0, max(0.0, float(duration)))
    if blend_frames is not None:
        # The caller already bounded this edge to the adjacent timeline clips.
        # A valid H3 group can include frames past a flat 15-second limit.
        duration = int(blend_frames) / fps
    if not math.isfinite(start) or not math.isfinite(duration) or duration<=0:raise ValueError('Video conditioning needs a positive finite trim.')
    frame_locked = frame_locked or crop_matte
    count = max(1, round(duration * fps) if frame_locked else math.ceil(duration * fps))
    output = []
    last_image = None
    last_sample = -1
    probe = [] if crop_matte and not video_crop else None
    content_box = None

    def fit(image):
        if video_crop:
            from .local_sequence_crop import box_for
            image = image.crop(box_for(video_crop, *image.size))
        if content_box:
            image = image.crop(content_box)
        if crop_aspect:
            return _center_crop_aspect(image, crop_aspect)
        return ImageOps.fit(image, (width, height), Image.Resampling.LANCZOS)
    with av.open(str(path)) as container:
        if not container.streams.video: raise ValueError('Reference has no video stream.')
        stream = container.streams.video[0]
        origin=float(stream.start_time*stream.time_base) if stream.start_time is not None else 0.
        if start: container.seek(int((origin+start) / stream.time_base), stream=stream, backward=True)
        target = start;end=start+duration
        for frame in container.decode(stream):
            stamp = float(frame.pts * frame.time_base)-origin if frame.pts is not None else target
            if frame_locked:
                # WebM can store 24 fps at millisecond precision. Assign its
                # timestamps to the nearest frame instead of skipping frames
                # whose timestamps round a fraction below the target time.
                sample = round((stamp - start) * fps)
                if sample >= count:
                    break
                if sample <= last_sample:
                    continue
                last_sample = sample
            else:
                if stamp>=end-1e-6:break
                if stamp+1e-6<start:continue
                if stamp+1e-6<target:continue
            image = frame.to_image().convert('RGB')
            if probe is not None:
                probe.append(image)
                if len(probe) == 3:
                    content_box = _blend_content_box(probe)
                    output[:] = [fit(sample) for sample in output]
                    probe = None
            if probe is None:
                image = fit(image)
            last_image = image
            if frame_locked:
                output.append(image)
            else:
                while target<=stamp+1e-6 and len(output)<count:
                    output.append(image.copy());target=start+len(output)/fps
            if len(output)>=count:break
        # A low/variable-rate source may end between output sample points.
        # Repeat only an in-range frame; never import a frame beyond trim-out.
        while fill_tail and last_image is not None and len(output)<count:output.append(last_image.copy())

    if probe:
        content_box = _blend_content_box(probe)
        output = [fit(sample) for sample in output]
    return output


def read_reference_audio(path, *, start=0, duration=15, rate=32000, blend_frames=None):
    """Decode a bounded reference with the bundled PyAV/FFmpeg runtime."""
    import av
    import numpy as np
    start = max(0.0, float(start)); count = math.ceil(min(15, max(0, float(duration))) * rate)
    if blend_frames is not None:
        # Packed edges start at zero. Keep their complete PCM payload when
        # the original source offset rounded the last sample up.
        count = (round((start + blend_frames / 24) * rate) - round(start * rate)
                 if start else math.ceil(blend_frames * rate / 24))
    chunks = []; copied = 0; cursor = start
    with av.open(str(path)) as container:
        if not container.streams.audio: raise ValueError('Reference has no audio stream.')
        stream = container.streams.audio[0]
        if start: container.seek(int(start / stream.time_base), stream=stream, backward=True)
        resampler = av.AudioResampler(format='fltp', layout='stereo', rate=rate)
        def append(frame):
            nonlocal copied, cursor
            stamp = float(frame.pts * frame.time_base) if frame.pts is not None else cursor
            cursor = stamp + frame.samples / rate
            offset = max(0, round((start - stamp) * rate))
            data = frame.to_ndarray()[:, offset:offset + max(0, count - copied)]
            if data.shape[1]: chunks.append(data.copy()); copied += data.shape[1]
        for frame in container.decode(stream):
            for output in resampler.resample(frame): append(output)
            if copied >= count: break
        if copied < count:
            for output in resampler.resample(None): append(output)
    if not chunks: raise ValueError('The selected audio reference has no samples in this interval.')
    return np.concatenate(chunks, axis=1), rate


def _load_video_pipeline(request):
    refs=[*request.get('conditioning', []), *request.get('references',[])]
    progress('Starting native video runtime…')
    import torch
    from PIL import Image
    from diffsynth.pipelines.minimax_h3_audio_video import MiniMaxH3Pipeline, ModelConfig
    from diffsynth.utils.data.audio_video import write_video_audio
    from .local_generation import validate_profile, align_h3_frames, resolve_video_seed
    profile = request['profile']; validate_profile(profile, 'video')
    from .local_attention import configure as configure_attention
    configure_attention(profile)
    dtype = torch.bfloat16
    device = profile.get('device', 'cuda')
    # Native disk offload reads safetensors as blocks are needed rather than
    # holding both the 20GB DiT and its text encoder in host RAM.
    config = dict(offload_device='disk', offload_dtype='disk', onload_device='disk',
        onload_dtype='disk', preparing_device=device, preparing_dtype=dtype,
        computation_device=device, computation_dtype=dtype) if profile.get('offload', True) else {}
    from .local_h3_quant import register_encoder, register_packaged_vaes, use_cublas_int8
    use_cublas_int8()
    register_packaged_vaes()
    if register_encoder(profile['video_encoder']):
        progress('Using native NVFP4/AWQ encoder with per-layer BF16 computation…')
    progress('Loading pruned H3 and its encoders…')
    from .local_memory import allowance
    reserve=allowance(request)
    limit=max(0,torch.cuda.mem_get_info()[1]/2**30-reserve) if device=='cuda' else None
    model_configs=[]
    for key in ('video_model','video_encoder','video_vae','audio_vae'):
        options=dict(config)
        if key in ('video_vae','audio_vae'):
            codec_dtype=torch.float16 if key=='video_vae' else torch.float32
            options.update(preparing_dtype=codec_dtype,computation_dtype=codec_dtype)
        model_configs.append(ModelConfig(path=profile[key],**options))
    pipe = MiniMaxH3Pipeline.from_pretrained(torch_dtype=dtype, device=device,
        model_configs=model_configs,
        processor_config=ModelConfig(path=profile['video_assets']), vram_limit=limit)
    from .local_lora import load_video_loras, generation_prompt
    load_video_loras(pipe, profile, progress)
    from .local_h3_quant import optimize_h3_convolutions, stream_h3_feed_forward, stream_h3_video_pixels
    optimize_h3_convolutions(pipe); stream_h3_feed_forward(pipe); stream_h3_video_pixels(pipe)
    if profile.get("video_variant") == "ref2va" and device == "cuda":
        from .local_h3_quant import stream_ref2va_projections
        stream_ref2va_projections(pipe)
    encoder = pipe.text_encoder.model
    for label, layers in (('vision', encoder.visual.blocks), ('prompt', encoder.language_model.layers)):
        for index, layer in enumerate(layers):
            layer.register_forward_pre_hook(lambda module, inputs, name=label, number=index + 1, total=len(layers):
                progress(f'H3 {name} encoder · layer {number}/{total}'))
    return pipe


def _fit_timeline_image(image, size, crop_aspect=None):
    return _center_crop_aspect(image, crop_aspect or size)


def trim_reference_output(source, output, frames):
    """Stream-copy from frame zero without exposing a partially written clip."""
    import shutil
    import subprocess
    import av

    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        from imageio_ffmpeg import get_ffmpeg_exe
        ffmpeg = get_ffmpeg_exe()
    pending = output.with_suffix('.partial.mp4')
    try:
        subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-y', '-i', str(source),
                        '-map', '0:v:0', '-map', '0:a:0?', '-t', f'{frames / 24:.9f}',
                        # Limit the final AAC packet's presentation duration
                        # without altering compressed samples (32 kHz output).
                        '-c', 'copy', '-bsf:a', rf'setts=duration=min(DURATION\,{round(frames * 32000 / 24)}-PTS)',
                        '-movie_timescale', '96000', str(pending)], check=True, timeout=300)
        with av.open(str(pending)) as media:
            stream = media.streams.video[0]
            if stream.frames != frames or round(stream.duration * stream.time_base * 24) != frames:
                raise ValueError(f'Ref2VA copy trim expected {frames} frames, got {stream.frames}.')
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)


def video_generation(request):
    from .local_conditioning import align_conditioning_timeline
    from .local_generation import video_request_frames
    profile = request['profile']
    variant = profile.get('video_variant', 'ref2va' if 'ref2va' in Path(profile['video_model']).name.lower() else 'fl2va')
    from .local_conditioning import ref2va_submission_grid, ref2va_video_window, render_conditioning_inputs
    align = ref2va_submission_grid if variant == 'ref2va' else align_conditioning_timeline
    conditioning = align(request.get('conditioning', []), request.get('duration', 5), frame_count=video_request_frames(request))
    refs = render_conditioning_inputs(conditioning, request.get('references', []), variant)
    # Timeline inputs are generated-region conditions; panel inputs are references.
    condition_count=len(conditioning) if variant=='ref2va' else len(refs)
    for number,ref in enumerate(refs,1):
        embedded=ref.get('kind','image')=='image' and str(ref.get('image','')).startswith('data:image/')
        if ref.get('path') and not Path(ref['path']).is_file() and not embedded:
            raise ValueError(f'Conditioning source is missing: {ref.get("name") or Path(ref["path"]).name}')
        source=f'timeline at {ref["timeline_time"]:g}s' if 'timeline_time' in ref else 'Reference panel'
        progress(f'Conditioning {number}: {ref.get("kind","image")} · {ref.get("name","media")} · {source}')
    import copy
    import torch
    from diffsynth.utils.data.audio_video import write_video_audio
    from .local_generation import validate_profile,validate_video_limits,align_h3_frames,resolve_video_seed,video_request_frames
    from .local_lora import generation_prompt
    from .local_model_cache import model,job_scope
    profile=request['profile'];validate_profile(profile,'video');dtype=torch.bfloat16
    width, height = int(request['width']), int(request['height'])
    validate_video_limits(profile, width, height, request['duration'],frame_count=request.get('frame_count'))
    with job_scope(model(request,lambda:_load_video_pipeline(request)),request) as pipe:
        project_size = (width, height)
        height, width = pipe.check_resize_height_width(height, width)
        render_size = (width, height)
        crop_aspect = project_size if variant == 'fl2va' else None
        pipe.scheduler=copy.deepcopy(pipe.scheduler)
        pipe.scheduler_audio=copy.deepcopy(pipe.scheduler_audio)
        if profile.get('video_sampler', 'res_multistep') == 'res_multistep':
            from .local_h3_sampling import H3ResMultistepScheduler
            pipe.scheduler = H3ResMultistepScheduler()
            pipe.scheduler_audio = H3ResMultistepScheduler(audio=True)
            progress('Sampler: RES multistep · simple schedule · guidance 1')
        current_step = [0]
        def denoiser_progress(number, total):
            emit('log', message=f'H3 sampling network · layer {number}/{total}')
            steps = int(request.get('steps', profile.get('video_steps', 20)))
            fraction = current_step[0] + (number - 1) / total
            eta = (time.monotonic() - started[0]) / fraction * max(0, steps - fraction) if fraction >= 1 and started[0] else None
            progress(f'Rendering video and audio · step {current_step[0] + 1}/{steps} · network layer {number}/{total}',
                     fraction / steps * 94, eta, step=current_step[0]+1, sampling_steps=steps)
        for index, block in enumerate(pipe.dit.blocks):
            block.register_forward_pre_hook(lambda module, inputs, number=index + 1, total=len(pipe.dit.blocks):
                denoiser_progress(number, total))
        sampling_finished = [False]
        def trace_decode(method, stage, percent):
            def decode(*args, **kwargs):
                if sampling_finished[0]:
                    last_video[0]=None;preview.clean=None;preview.fast=None
                    from .local_memory import snapshot
                    snapshot(vae_stages.STAGES[stage][1])
                if vae_stages.PREVIEW.get():
                    vae_stages.report('video_preview')
                else:
                    vae_stages.report(stage, percent)
                return method(*args, **kwargs)
            return decode
        pipe.video_vae.decode_video = trace_decode(pipe.video_vae.decode_video, 'video_decode', 95)
        pipe.audio_vae.decode_audio = trace_decode(pipe.audio_vae.decode_audio, 'audio_decode', 96)
        run_unit = pipe.unit_runner
        placements = []
        def unit_runner(unit, *args, **kwargs):
            from .local_memory import snapshot
            snapshot('H3 stage: '+type(unit).__name__)
            progress('H3 stage: ' + type(unit).__name__.replace('MiniMaxH3Unit_', ''))
            previous_placements = len(placements)
            result = run_unit(unit, *args, **kwargs)
            if len(placements) != previous_placements:
                publish_tracks(encoding=True)
            if type(unit).__name__ == 'MiniMaxH3Unit_PackedSequenceBuilder':
                publish_tracks(encoded=True)
                try:
                    from .local_latent_timing import report
                    report(root, emit, unit, pipe.audio_vae, result[0], variant, count,
                           image_conditions, video_conditions, placements)

                except Exception as exc:
                    emit('log', message=f'H3 latent timing unavailable ({type(exc).__name__})')
            if variant == 'ref2va' and type(unit).__name__ == 'MiniMaxH3Unit_ReferenceEncoder':
                for block in result[0].get('ref_blocks') or ():
                    prepared = block.get('prepared_image')
                    if prepared is not None:
                        emit('log', message=f"Ref2VA reference image: {prepared.width} × {prepared.height} px before VAE"
                             f" · native grid {block['latent_w']} × {block['latent_h']}")
            return result
        pipe.unit_runner = unit_runner
        from .local_conditioning import install_timeline_positions, configure_video_conditioning_encoder
        if variant == 'ref2va':
            configure_video_conditioning_encoder(pipe, refs[condition_count:])
        references = []
        video_conditions = []
        image_conditions = []
        audio_conditions = []
        track_previews = {}

        def publish_tracks(encoded=False, loading=False, encoding=False):
            try:
                from .conditioning_tracks import worker_tracks, describe
                tracks = worker_tracks(request, variant, video_request_frames(request),
                                       image_conditions, video_conditions, audio_conditions,
                                       placements if encoded or encoding else None, track_previews, partial=encoding)
                if loading:
                    tracks['phase'] = 'Loading'
                    pending = describe(request, refs[:condition_count], 'Submitted')
                    loaded = {(r['kind'],r['role'],r['segment']) for r in tracks['rows']}
                    tracks['rows'].extend(dict(r,pending=True) for r in pending['rows']
                                          if (r['kind'],r['role'],r['segment']) not in loaded)
                if encoding:
                    tracks['phase'] = 'Encoding'
                emit('conditioning', tracks=tracks)
            except Exception as exc:
                emit('log', message=f'Conditioning timeline unavailable ({type(exc).__name__})')

        for ref_index,ref in enumerate(refs):
            is_condition=ref_index<condition_count
            if ref.get('kind') == 'video':
                blend_window = is_condition and ref.get('boundary') in {'incoming', 'outgoing'}
                video_ref = ref2va_video_window(ref) if blend_window and variant == 'ref2va' else ref
                frames = []
                if video_ref.get('duration', 15) > 0:
                    pixel_size = project_size if is_condition and variant == 'ref2va' else render_size
                    frames = read_reference_video(video_ref['path'], height=pixel_size[1], width=pixel_size[0],
                        start=video_ref.get('start', 0), duration=video_ref.get('duration', 15), fps=24,
                        fill_tail=not blend_window, crop_matte=blend_window and variant in ('fl2va', 'ref2va'),
                        video_crop=video_ref.get('video_crop'),
                        crop_aspect=crop_aspect, frame_locked=blend_window,
                        blend_frames=video_ref.get('blend_frames') if blend_window and variant == 'ref2va' else None)
                if blend_window and not frames:
                    progress(f'No stored blend frames for {ref.get("name", "the edge")}; leaving it unconditioned.')
                    continue
                minimum=1 if 'timeline_time' in ref else 48
                if len(frames)<minimum:
                    raise ValueError('Video conditioning has no frames in the selected trim.' if minimum==1 else 'H3 video references need at least two seconds of source footage.')
                progress(f'Video conditioning: {ref.get("name","video")} · {len(frames)} frames · source trim {video_ref.get("start",0):g}s')
                if is_condition:
                    if blend_window and variant == 'ref2va':
                        video_ref['duration'] = len(frames) / 24
                    video_conditions.append((video_ref, frames))
                    audio_path = ref['path'] if ref.get('embedded_audio') else ref.get('audio_path')
                    if variant == 'ref2va' and audio_path:
                        audio, rate = read_reference_audio(
                            audio_path, start=video_ref.get('start', 0),
                            duration=video_ref.get('duration', 15), blend_frames=len(frames) if blend_window else None)
                        if audio.shape[-1] and (blend_window or float(abs(audio).max()) > 1e-7):
                            audio_conditions.append((video_ref, torch.from_numpy(audio), rate))
                    if blend_window:
                        publish_tracks(loading=True)
                    continue
                reference = {'type': 'video', 'video': frames}
                if ref.get('audio_path'):
                    audio, rate = read_reference_audio(ref['audio_path'], start=ref.get('start', 0), duration=ref.get('duration', 15))
                    if audio.shape[-1] / rate < 2 and not ref.get('continuation'): raise ValueError('H3 audio references need at least two seconds of source audio.')
                    reference.update(type='video_audio', audio=torch.from_numpy(audio), sample_rate=rate)
                references.append(reference)
            elif ref.get('kind') == 'audio':
                audio, rate = read_reference_audio(ref['path'], start=ref.get('start', 0), duration=ref.get('duration', 15))
                if is_condition:
                    if 'regeneration' in ref:
                        audio *= 10 ** (ref.get('gain_db', 0) / 20)
                    if audio.shape[-1] and ('regeneration' in ref or float(abs(audio).max()) > 1e-7):
                        audio_conditions.append((ref, torch.from_numpy(audio), rate))
                    continue
                if audio.shape[-1] / rate < 2 and not ref.get('continuation'): raise ValueError('H3 audio references need at least two seconds of source audio.')
                references.append({'type': 'audio', 'audio': torch.from_numpy(audio), 'sample_rate': rate})
            else:
                image = _pil_reference(ref)
                if image is None:raise ValueError(f'Cannot load conditioning image: {ref.get("name","image")}')
                if 'timeline_time' in ref:
                    image = _fit_timeline_image(image, render_size, project_size)
                if is_condition:
                    image_conditions.append((ref, image))
                else:
                    references.append({'type': 'image', 'image': image})
        if variant == 'fl2va':
            from .local_conditioning import keep_uncovered_images
            image_conditions = keep_uncovered_images(image_conditions, video_conditions)
        steps = int(request.get('steps', profile.get('video_steps', 20)))
        diagnostic_steps = max(0, int(request.get('diagnostic_steps', 0)))
        completed_steps = [0]
        root = Path(request['job_dir']); started = [None]
        from .local_previews import H3VideoPreview
        preview = H3VideoPreview(pipe, profile, root, width, height, steps, dtype, emit)
        progress('Preview: TinyVAE · H3' if preview.use_tiny else 'Preview: ' + ('live predicted latent · reuses sampler prediction · no VAE decoding during sampling' if profile.get('video_preview_mode', 'noisy') == 'noisy'
                                  else f'denoised estimate · every {profile.get("video_preview_every", 5)} steps'))
        last_video = [None]; original_step = pipe.step
        def step(scheduler, latents, progress_id, **kwargs):
            if scheduler is pipe.scheduler:
                preview.capture_clean(scheduler, latents, progress_id, kwargs['noise_pred'],
                                      kwargs.get('input_latents'), kwargs.get('inpaint_mask'))
            output = original_step(scheduler, latents, progress_id, **kwargs)
            if scheduler is pipe.scheduler:
                last_video[0] = output.detach()
            return output
        pipe.step = step
        streamed_batches = None

        def publish_frames():
            nonlocal streamed_batches
            if request.get('stream_conditioning_frames') and streamed_batches != len(artifacts.batches):
                emit('artifact', conditioning_archive=artifacts.frame_archive())
                streamed_batches = len(artifacts.batches)

        def iterate(values):
            publish_frames()
            total = len(values); started[0] = time.monotonic()
            for index, value in enumerate(values):
                from .local_memory import sampling_boundary
                sampling_boundary(pipe)
                current_step[0] = index
                progress(f'Rendering video and audio · step {index + 1}/{total}', index / total * 94, step=index+1, sampling_steps=total)
                yield value
                done = index + 1
                completed_steps[0] = done
                eta = (time.monotonic() - started[0]) / done * max(0, total - done)
                progress('Rendering video and audio', done / total * 94, eta, step=done, sampling_steps=total)
                diagnostic_end = diagnostic_steps and done >= diagnostic_steps
                if last_video[0] is not None: preview.finish_step(last_video[0], done)
                if diagnostic_end:
                    progress(f'Diagnostic check: decoding after {done}/{total} sampling steps. Output is unfinished.')
                    break
            preview.tiny = None
            sampling_finished[0] = True
        progress('VAE precision: video FP16 · audio FP32 · normal encoding and tiled video decoding')
        count = video_request_frames(request)
        emit('log', message=f"H3 duration · requested {round(request['duration'] * 24)} frames "
             f"· aligned {count} frames (F0–{count-1}) · {count/24:.6f}s including blends")
        try:
            from .local_latent_timing import blend_summary
            publish_tracks()
            emit("log", message=blend_summary(variant, count, image_conditions, video_conditions, audio_conditions))
        except Exception as exc:
            emit("log", message=f"H3 blend summary unavailable ({type(exc).__name__})")
        seed = resolve_video_seed(request.get('seed', profile.get('video_seed', -1)))
        progress(f'MiniMax seed: {seed}')
        args = dict(prompt=generation_prompt(request['prompt'], profile, 'video'), height=height, width=width,
            num_frames=count, num_inference_steps=steps, seed=seed, progress_bar_cmd=iterate,
            ref_image_short_edge=min(768, height, width),
            ref_video_short_edge=min(480, height, width),
            ref_video_max_pixels=height * width)
        if variant == 'ref2va':
            args['references'] = references
            from .local_conditioning import install_ref2va_conditioning
            install_ref2va_conditioning(pipe,video_conditions,emit,image_conditions=image_conditions,audio_conditions=audio_conditions,timing=placements,preview_cache=track_previews)
        else:
            from .local_conditioning import install_fl2va_video_conditioning
            install_fl2va_video_conditioning(pipe, video_conditions, emit, image_conditions=image_conditions)
        from .local_memory import snapshot,observe
        initial=snapshot('conditioning and sampling')
        from .local_video_artifacts import VideoArtifacts
        def latent_ready(path):
            emit('artifact', starting_latent=str(path))

        artifacts = VideoArtifacts(root, latent_ready if request.get('transport_video_artifacts') else None)
        with artifacts.capture(pipe), vae_stages.h3_inputs(pipe), \
                vae_stages.precision(pipe.video_vae,('encode_video','decode_video'),torch.float16), \
                vae_stages.precision(pipe.audio_vae,('encode_audio','decode_audio'),torch.float32):
            try:
                video, audio = pipe(**args)
            finally:
                preview.tiny = None
                publish_frames()
        observe(request,'video/audio decoded',initial['allocated'] if initial else 0)
        progress('Encoding finished video…', 97)
        path = root / 'video.mp4'
        if variant == 'fl2va' and len(video) != count:
            raise ValueError(f'MiniMax decoded {len(video)} frames for a {count}-frame Keyframes render.')
        if video[0].size != project_size:
            from PIL import Image
            for index, frame in enumerate(video):
                video[index] = frame.resize(project_size, Image.Resampling.LANCZOS)
        retained = round(request['duration'] * 24) if variant == 'ref2va' else count
        if variant == 'ref2va' and not 0 < retained <= len(video):
            raise ValueError(f'Ref2VA decoded {len(video)} frames for a {retained}-frame timeline.')
        trim = variant == 'ref2va' and retained < len(video)
        source = root / 'video-full.mp4' if trim else path
        # Keep decode and display order identical for frame-exact packet cuts.
        options = {'ffmpeg_options': {'bf': '0'}} if trim else {}
        write_video_audio(video=video, audio=audio, output_path=str(source), fps=24, audio_sample_rate=32000, **options)
        if trim:
            emit('log', message=f'Ref2VA full render {len(video)} frames · FFmpeg stream copy F0–{retained-1} including blends')
            trim_reference_output(source, path, retained)
            count = retained
        files = {}
        if request.get('transport_video_artifacts'):
            files['starting_latent'] = str(artifacts.latent)
            if not request.get('stream_conditioning_frames'):
                files['conditioning_archive'] = artifacts.frame_archive()
        emit('result', path=str(path), media='video', duration=count / 24, seed=seed, **files,
             completed_steps=completed_steps[0], sampling_steps=steps, diagnostic=bool(diagnostic_steps))


def _load_text_model(profile):
    progress('Starting native writing runtime…')
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer
    import threading
    model_dir = profile['llm_model']
    if not Path(model_dir).is_dir() or not (Path(model_dir) / 'config.json').is_file():
        raise ValueError('Choose a complete instruction-model folder containing config, tokenizer and safetensors weights. Encoder-only image checkpoints cannot refine prompts.')
    progress('Loading local writing model…')
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True, trust_remote_code=False)
    model = AutoModelForCausalLM.from_pretrained(model_dir, device_map='cpu' if profile.get('device') == 'cpu' else 'auto',
        torch_dtype='auto', local_files_only=True, trust_remote_code=False)
    return tokenizer,model


def text_generation(request):
    import torch
    from transformers import TextIteratorStreamer
    import threading
    from .local_model_cache import model as cached_model
    profile=request['profile']
    tokenizer,model=cached_model(request,lambda:_load_text_model(profile))
    # Text-only models receive explicit authored context; never claim they saw media.
    contexts = [{key: item.get(key) for key in ('name', 'prompt', 'duration', 'role', 'kind') if key in item}
                for item in request.get('images', [])]
    from .local_generation import local_writing_prompt
    prompt = local_writing_prompt(request['prompt'], request['schema'], contexts)
    messages = [{'role': 'user', 'content': prompt}]
    inputs = tokenizer.apply_chat_template(messages, add_generation_prompt=True, return_tensors='pt',
                                           return_dict=True, enable_thinking=False).to(model.device)
    max_new = min(8192, int(request.get('max_new_tokens', 8192)))
    if request['prompt'].startswith('CONTEXT SNAPSHOT'):
        limits = [getattr(model.config, 'max_position_embeddings', None),
                  getattr(tokenizer, 'model_max_length', None)]
        window = min((n for n in limits if isinstance(n, int) and n > 0), default=None)
        if window:
            used = inputs['input_ids'].shape[-1]
            max_new = min(max_new, window - used)
            if max_new < min(2048, window // 4):
                raise ValueError(f'Segment edit uses {used} of {window} tokens. Shorten the draft or active instructions, or choose a larger writing model.')
    progress('Generating text…')
    streamer = TextIteratorStreamer(tokenizer, skip_prompt=True, skip_special_tokens=True, timeout=120)
    failure = []
    def generate():
        try:
            with torch.inference_mode():
                model.generate(**inputs, streamer=streamer, max_new_tokens=max_new, do_sample=False,
                               pad_token_id=tokenizer.eos_token_id)
        except BaseException as error:
            failure.append(error); streamer.end()
    thread = threading.Thread(target=generate); thread.start()
    text = ''
    for chunk in streamer:
        text += chunk; emit('text', text=chunk)
    thread.join()
    if failure: raise failure[0]
    text = text.strip()
    if text.startswith('```'): text = text.split('\n', 1)[-1].rsplit('```', 1)[0].strip()
    json.loads(text)  # The caller also validates its exact operation-specific schema.
    emit('result', text=text)


def single_request():
    request = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    # Bound CPU threads so loading and format conversion do not starve the editor.
    os.environ.setdefault('OMP_NUM_THREADS', '4')
    os.environ.setdefault('MKL_NUM_THREADS', '4')
    with contextlib.redirect_stdout(sys.stderr):
        try:
            kind = request['kind']
            if kind == 'audio':
                from .local_audio import generate_audio
                from filelock import FileLock
                from .local_generation import data_root
                with FileLock(str(data_root() / 'inference.lock')):
                    generate_audio(request)
                return
            if kind in ('install', 'download', 'assets', 'probe', 'upscale_probe'):
                from .local_setup import setup_request
                setup_request(request); return
            from .local_generation import gpu_memory, data_root
            from filelock import FileLock
            progress('Waiting for the local engine…')
            with FileLock(str(data_root() / 'inference.lock')):
                if request['profile'].get('device', 'cuda') == 'cuda':
                    memory = gpu_memory()
                    if memory['total_gb'] and memory['free_gb'] < .5:
                        raise RuntimeError('The GPU is busy with another application. Free GPU memory before starting local generation; Director has not stopped any other process.')
                try:
                    {'image': image_generation, 'video': video_generation, 'text': text_generation}[kind](request)
                finally:
                    import gc
                    gc.collect()
                    torch = sys.modules.get('torch')
                    if torch is not None and torch.cuda.is_available(): torch.cuda.empty_cache()
        except Exception as error:
            import traceback
            traceback.print_exc(file=sys.stderr)
            message = str(error)[:1400]
            if request.get('hf_token'): message = message.replace(request['hf_token'], '[redacted]')
            emit('error', message=f'{type(error).__name__}: {message}',memory_pressure=isinstance(error,RuntimeError) and ('out of memory' in message.lower() or 'cuda_error_out_of_memory' in message.lower()))
            raise SystemExit(1)


def serve_requests(first_path):
    from . import local_model_cache as cache
    from .local_protocol import capture_terminal, set_job_id
    from .local_generation import gpu_memory, data_root
    from filelock import FileLock
    import gc
    cache.enable()
    pending=first_path
    while pending:
        request=json.loads(Path(pending).read_text(encoding='utf-8'))
        set_job_id(request.get('worker_job_id'))
        with capture_terminal() as terminal:
            with contextlib.redirect_stdout(sys.stderr):
                try:
                    progress('Waiting for the local engine…')
                    with FileLock(str(data_root()/'inference.lock')):
                        if not cache.has_model() and request['profile'].get('device','cuda')=='cuda':
                            memory=gpu_memory()
                            if memory['total_gb'] and memory['free_gb']<.5:
                                raise RuntimeError('The GPU is busy with another application. Free GPU memory before starting local generation.')
                        if request['kind']=='audio':
                            from .local_audio import generate_audio
                            generate_audio(request)
                        else:{'image':image_generation,'video':video_generation,'text':text_generation}[request['kind']](request)
                except Exception as error:
                    import traceback
                    traceback.print_exc(file=sys.stderr)
                    message=str(error)[:1400]
                    if request.get('hf_token'):message=message.replace(request['hf_token'],'[redacted]')
                    pressure=isinstance(error,RuntimeError) and ('out of memory' in message.lower() or 'cuda_error_out_of_memory' in message.lower())
                    emit('error',message=type(error).__name__+': '+message,memory_pressure=pressure,
                         recoverable=isinstance(error,ValueError) and request['kind']!='text')
        request=None
        try:cache.finish_job()
        except Exception as cleanup_error:
            terminal.append(dict(kind='error',message='GPU cleanup failed: '+str(cleanup_error)[:500],memory_pressure=True))
        gc.collect()
        for event in terminal:emit(event.pop('kind'),**event)
        emit('ready')
        set_job_id(None)
        pending=sys.stdin.readline().strip()
    cache.clear()


def main():
    os.environ.setdefault('OMP_NUM_THREADS','4');os.environ.setdefault('MKL_NUM_THREADS','4')
    if '--resident' in sys.argv:serve_requests(sys.argv[1])
    else:single_request()


if __name__ == '__main__': main()
