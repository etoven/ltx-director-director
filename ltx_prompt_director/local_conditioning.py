"""Native video media inventory; timeline checkpoints retain their target times."""
from __future__ import annotations

import copy
import math

from .local_video_artifacts import conditioning_frame_window


def center_crop_box(source_size, aspect):
    """Return the largest centered, whole-pixel crop for an output aspect."""
    width, height = source_size
    aspect_width, aspect_height = aspect
    divisor = math.gcd(aspect_width, aspect_height)
    unit_width, unit_height = aspect_width // divisor, aspect_height // divisor
    multiple = min(width // unit_width, height // unit_height)
    if multiple < 1:
        raise ValueError('Conditioning image is too small for an exact project aspect crop.')
    crop_width, crop_height = unit_width * multiple, unit_height * multiple
    left, top = (width - crop_width) // 2, (height - crop_height) // 2
    return left, top, left + crop_width, top + crop_height


def pad_video_conditioning_frames(frames):
    """Keep every input frame; repeat only the tail to reach H3's 17n+5 grid."""
    frames=list(frames)
    if not frames:raise ValueError('Video conditioning has no frames in the selected trim.')
    count=max(5,len(frames));count+=(5-count)%17
    return frames+[frames[-1]]*(count-len(frames))


def outgoing_conditioning_grid(segment):
    """Start encoding outgoing media on the same temporal cycle as the output."""
    start = round(float(segment['timeline_time']) * 24)
    prefix = start % 17
    return start - prefix, prefix


def blend_token_window(times, first, count, scale):
    """Select token starts within real frames, including a very short final trim."""
    start = first * scale
    end = (first + count) * scale
    # Keep the token spanning the first real frame, even when its start
    # lies in prefix padding. Dropping it loses the opening blend frames.
    left = max(0, int((times <= start + 1e-6).sum()) - 1)
    right = int((times < end - 1e-6).sum())
    return slice(left if right > left else max(0, left - 1), right)



def h3_checkpoint_frame(frame, output_frames):
    """Nearest real H3 temporal-token position, bounded by the output."""
    frame=max(0,min(output_frames-1,float(frame)))
    base=math.floor(frame/17)*17
    candidates=[base+shift+offset for shift in (-17,0,17) for offset in (0,1,5,9,13)]
    return min((n for n in candidates if 0<=n<output_frames),key=lambda n:(abs(n-frame),n))


def align_conditioning_timeline(conditioning, duration, *, frame_count=None):
    """Use the generated grid for saved, remote and new timeline conditions."""
    from .local_generation import align_h3_frames
    count=frame_count if frame_count is not None else align_h3_frames(duration)
    result=copy.deepcopy(conditioning)
    for ref in result:
        if 'timeline_time' not in ref or 'regeneration' in ref:continue
        time=float(ref['timeline_time'])
        if ref.get('kind', 'image') != 'image' and ref.get('boundary') == 'outgoing':
            from .blend_timing import blend_frames
            length = ref.get('blend_frames')
            length = min(count, int(length)) if length is not None else blend_frames(ref.get('duration', 0), count / 24)
            if length:
                ref.update(timeline_time=(count-length)/24,timeline_start=(count-length)/24,
                           timeline_end=count/24,duration=length/24,blend_frames=length)
            continue
        if ref.get('kind','image')=='image':
            terminal = (ref.get('boundary') == 'outgoing'
                        or ref.get('role') == 'end' and abs(time - float(duration)) <= 1 / 24 + 1e-6)
            ref['timeline_time']=((count-1) if terminal else h3_checkpoint_frame(time*24,count))/24
        else:
            ref['timeline_time']=h3_checkpoint_frame(time*24,count)/24
    return result


def ref2va_submission_grid(conditioning, duration, frame_count):
    """Resolve each request from its authored times, including on remote replay."""
    original = []
    for item in conditioning:
        if 'timeline_time' in item:
            time = item.get('authored_time', item['timeline_time'])
            item = dict(item, authored_time=time, timeline_time=time)
        original.append(item)
    # Model padding is disposable. End stills and both blend tracks belong
    # to the last retained frame, even when replaying a packed request.
    retained = min(frame_count, round(duration * 24))
    return align_conditioning_timeline(original, duration, frame_count=retained)


def keep_uncovered_images(images, clips):
    """Let actual blend frames own their positions on the output timeline."""
    windows = []
    for ref, frames in clips:
        if not frames or ref.get('boundary') not in {'incoming', 'outgoing'}:
            continue
        first = round(ref['timeline_time'] * 24)
        windows.append((first, first + len(frames)))

    def uncovered(ref):
        if 'timeline_time' not in ref:
            return True
        position = round(ref['timeline_time'] * 24)
        return not any(first <= position < last for first, last in windows)

    return [(ref, image) for ref, image in images if uncovered(ref)]


def video_references(segments, references, duration):
    result=[];cursor=0.0
    for index,segment in enumerate(segments):
        end=cursor+segment.duration
        if segment.kind in ('image','video'):
            checkpoint=end if segment.kind=='image' and segment.role=='end' else cursor
            if checkpoint>duration+1/24 or segment.kind=='video' and end>duration+1/24:
                raise ValueError(f'Timeline conditioning "{segment.name}" extends beyond the {duration:g}s local video. Adjust its timing or the group duration on the timeline.')
            result.append(dict(kind=segment.kind,name=segment.name,path=segment.media_path,role=segment.role,
                timeline_index=index,timeline_time=checkpoint,timeline_start=cursor,timeline_end=end,
                start=max(0,segment.trim_start or 0)/24,duration=segment.duration))
        cursor=end
    for reference in copy.deepcopy(references):
        if reference.get('audio_only'):
            reference['kind']='audio'
            reference['path']=reference.get('audio_path') or reference.get('path')
        result.append(reference)
    return result


def render_conditioning_inputs(conditioning, references, variant):
    """Keep Standard's visual conditioning separate from Ref2VA references."""
    if variant == 'ref2va':
        return copy.deepcopy([*conditioning, *references])
    return [{k: copy.deepcopy(v) for k, v in ref.items() if k != 'audio_path'}
            for ref in conditioning if ref.get('kind', 'image') in ('image', 'video')]


def ref2va_video_window(ref):
    """Split legacy full windows once, keeping source and target slots paired."""
    from .blend_timing import FPS, blend_frames, conditioning_edge_frames

    boundary = ref.get('boundary')
    if ref.get('blend_clip') or ref.get('edge_window') or boundary not in {'incoming', 'outgoing'}:
        return ref
    frames = conditioning_edge_frames(ref['duration'], boundary, ref.get('blend_side', 'source'),
                                      variant='ref2va')
    offset = (blend_frames(ref['duration']) - frames) / FPS if boundary == 'outgoing' else 0
    start = float(ref.get('timeline_time', 0)) + offset
    source = float(ref.get('start', 0)) + offset
    return {
        **ref,
        'edge_window': True,
        'start': source,
        'timeline_time': start,
        'timeline_start': start,
        'timeline_end': start + frames / FPS,
        'duration': frames / FPS,
        'blend_frames': frames,
    }


def resize_keyframe_pixels(image, video_latents):
    """Resize project-aspect image pixels to the model-aligned output grid."""
    from PIL import Image
    target_size = (int(video_latents.shape[-1]) * 16, int(video_latents.shape[-2]) * 16)
    return image.convert('RGB').resize(target_size, Image.Resampling.LANCZOS)


def encode_native_keyframes(pipe, images, video_latents, rand_device, seed):
    """Resize cropped image pixels to the render grid before VAE encoding."""
    import torch
    from diffsynth.pipelines.minimax_h3_audio_video import patchify_video
    from .local_condition_grid import patchable_latents

    pipe.load_models_to_device(('video_vae',))
    rows,grids=[],[]
    for image in images:
        resized=resize_keyframe_pixels(image, video_latents)
        pixels=pipe.preprocess_image(resized,torch_dtype=torch.float32,min_value=0)
        encoded=pipe.video_vae.encode_video(pixels,dtype=pipe.torch_dtype,process_image=True)
        encoded=patchable_latents(encoded)
        clean=patchify_video(encoded).to(device=pipe.device,dtype=pipe.torch_dtype)
        if pipe.imgvid_cond_noise_aug!=1.0:
            noise=pipe.generate_noise(tuple(encoded.shape),seed,rand_device,pipe.torch_dtype)
            clean=pipe.imgvid_cond_noise_aug*clean+(1-pipe.imgvid_cond_noise_aug)*patchify_video(noise).to(clean)
        rows.append(clean);grids.append(tuple(int(n) for n in encoded.shape[-2:]))
    return {'keyframe_cond_anchor':torch.cat(rows,dim=0).contiguous(),'keyframe_cond_grids':grids}


def install_fl2va_video_conditioning(pipe, clips, emit, *, image_conditions=()):
    """Encode timed video segments into FL2VA's existing visual condition lane."""
    import torch
    from PIL import Image
    from diffsynth.pipelines.minimax_h3_audio_video import patchify_video

    encoder = next(unit for unit in pipe.units if type(unit).__name__ == 'MiniMaxH3Unit_KeyframeEncoder')
    builder = next(unit for unit in pipe.units if type(unit).__name__ == 'MiniMaxH3Unit_PackedSequenceBuilder')
    encode_images = encoder.process
    build_sequence = builder.process
    condition_times = []
    condition_grids = []

    def encode(pipe, keyframes, keyframe_indices, video_latents, rand_device, seed, height, width):
        result = (encode_native_keyframes(pipe, keyframes, video_latents, rand_device, seed) if keyframes else
                  encode_images(pipe, keyframes, keyframe_indices, video_latents, rand_device, seed, height, width))
        condition_times.clear();condition_grids.clear()
        condition_grids.extend(result.pop('keyframe_cond_grids',[]))
        indices = list(keyframe_indices or [])
        condition_times.extend(None for _ in indices)
        anchors = [result['keyframe_cond_anchor']] if 'keyframe_cond_anchor' in result else []
        for segment, image in image_conditions:
            encoded = encode_native_keyframes(pipe, [image], video_latents, rand_device, seed)
            anchors.append(encoded['keyframe_cond_anchor'])
            condition_grids.extend(encoded['keyframe_cond_grids'])
            emit('log',message=f"FL2VA source image condition: {image.width} × {image.height} px · latent grid {encoded['keyframe_cond_grids'][0]}")
            # Untimed End keeps the model's native last-frame placement. Timed
            # checkpoints use their authored local timestamp, irrespective of role.
            time = segment.get('timeline_time')
            indices.append(-1 if time is None and segment.get('role') == 'end' else 0)
            condition_times.append(None if time is None else float(time) * 24 * builder._FRAME_RESCALE)
            emit('log', message=f"FL2VA image conditioning: {segment.get('name', 'image')} · "
                 f"{time if time is not None else segment.get('role', 'start')}s")
        pipe.load_models_to_device(encoder.onload_model_names)
        for segment, frames in clips:
            # Keep full-size video conditions on their own spatial grid too.
            model_frames = frames
            boundary = segment.get('boundary')
            origin = float(segment.get('timeline_time', 0)) * 24
            prefix = 0
            if boundary == 'outgoing':
                # Anchor the complete overlap to the actual generated grid,
                # including its native block rounding. Next frame 0 starts
                # the final N-frame window; next frame N-1 ends it.
                output_frames = round(builder._temporal_position_span(
                    int(video_latents.shape[2])) / builder._FRAME_RESCALE)
                start = max(0, output_frames - len(model_frames))
                prefix = start % 17
                origin = start - prefix
            padded = pad_video_conditioning_frames([model_frames[0]] * prefix + model_frames)
            with conditioning_frame_window(prefix, len(model_frames), segment):
                tensor = pipe.preprocess_video(padded, torch_dtype=torch.float32, min_value=0, device=pipe.device)
            latents = pipe.video_vae.encode_video(tensor, dtype=pipe.torch_dtype,
                                                  tiled=True, tile_size=128, tile_overlap=64)
            from .local_condition_grid import patchable_latents
            latents = patchable_latents(latents.to(device=pipe.device, dtype=pipe.torch_dtype))
            rows = patchify_video(latents)
            if pipe.imgvid_cond_noise_aug != 1.0:
                noise = pipe.generate_noise(latents.shape, seed, rand_device, pipe.torch_dtype)
                amount = pipe.imgvid_cond_noise_aug
                rows = amount * rows + (1.0 - amount) * patchify_video(noise)
            anchors.append(rows)
            times = builder._video_t_grid(int(latents.shape[2]), 0)
            last_time = (len(frames) - 1) * builder._FRAME_RESCALE
            if boundary in {'incoming', 'outgoing'}:
                # Padding supplies the VAE's temporal phase without adding
                # anchor tokens beyond the authored blend window.
                real = blend_token_window(times, prefix, len(model_frames), builder._FRAME_RESCALE)
                times = times[real]
                frame_rows = (latents.shape[3] // 2) * (latents.shape[4] // 2)
                anchors[-1] = rows[real.start * frame_rows:real.stop * frame_rows]
            else:
                times.clamp_(max=last_time)
            times += origin * builder._FRAME_RESCALE
            condition_times.extend(times.tolist())
            condition_grids.extend([tuple(int(n) for n in latents.shape[-2:])]*len(times))
            indices.extend([0] * len(times))
            emit('log', message=f"FL2VA video conditioning: {segment.get('name', 'video')} · "
                 f"{len(frames)} frames at {segment.get('timeline_time', 0):g}s")
        result['keyframe_cond_anchor'] = torch.cat(anchors, dim=0).contiguous() if anchors else None
        result['keyframe_indices'] = indices
        return result

    def pack(pipe, prompt_embeds, video_latents, audio_latents, **kwargs):
        # Build target audio/video at the requested output size, then insert
        # full-resolution conditions with their own position grids and row counts.
        from .local_condition_grid import pack_conditions
        target={**kwargs,'keyframe_cond_anchor':None,'keyframe_indices':[]}
        result=build_sequence(pipe,prompt_embeds,video_latents,audio_latents,**target)
        anchor=kwargs.get('keyframe_cond_anchor')
        if anchor is not None and sum((h//2)*(w//2) for h,w in condition_grids)!=anchor.shape[0]:
            raise ValueError('Conditioning rows do not match their native spatial grids.')
        result['packed']=pack_conditions(builder,pipe,result['packed'],condition_grids,
            condition_times,kwargs.get('keyframe_indices') or [],int(prompt_embeds.shape[0]),video_latents)
        return result

    encoder.process = encode
    builder.process = pack


def configure_video_conditioning_encoder(pipe, references):
    if not any(ref.get('kind')=='video' for ref in references):return
    original=pipe.video_vae.encode_video
    def encode(video,*args,**kwargs):
        if not kwargs.get('process_image',False):
            kwargs.update(tiled=True,tile_size=128,tile_overlap=64)
        return original(video,*args,**kwargs)
    pipe.video_vae.encode_video=encode
    encoder=next(unit for unit in pipe.units if type(unit).__name__=='MiniMaxH3Unit_ReferenceEncoder')
    encode_ref=encoder._encode_video_ref
    def encode_reference(pipe,frames,target_frame_count,short_edge,max_pixels):
        padded=pad_video_conditioning_frames(frames)
        with conditioning_frame_window(0, len(frames)):
            result=encode_ref(pipe,padded,max(target_frame_count,len(padded)),short_edge,max_pixels)
        # The VAE sees the padded full clip. Vision/text preparation sees only
        # real frames, and timed guide positions can clamp the artificial tail.
        return (*result[:4],result[4][:len(frames)])
    encoder._encode_video_ref=encode_reference
    def trim(pipe,count):
        if count<5 or count%17!=5:raise ValueError('Video conditioning must be padded to the H3 frame grid.')
        return count
    encoder._trim_reference_video_length=trim


def reference_token_budget(references,width,height,output_frames, *, incoming_images=False):
    """Conservative reference allowance, including full video temporal rows."""
    scale=min(1,480/min(width,height))
    rows=max(1,round(width*scale/32))*max(1,round(height*scale/32))
    total=0
    for ref in references:
        tokens=4096
        if ref.get('kind')=='video':
            frames=max(5,math.ceil(min(15,float(ref.get('duration',15)))*24))
            if 'timeline_time' in ref:frames=min(output_frames,frames)
            temporal=math.ceil((frames-5)/17)*5+2
            tokens=max(tokens,temporal*rows)
            if incoming_images and ref.get('boundary') == 'incoming':
                count = int(ref.get('blend_frames') or round(ref.get('duration', 0)*24))
                tokens = max(tokens, count * math.ceil(width/32) * math.ceil(height/32))
        total+=tokens
    return total


def install_timeline_positions(pipe, references, emit):
    """Position Ref2VA timeline anchors on the target's existing rotary grid.

    Reuse the encoded reference rows: no duplicate VAE encode or condition rows.
    Untimed reference-panel inputs keep their original positions and ordering.
    """
    if not any('timeline_time' in ref for ref in references):return
    builder=next(unit for unit in pipe.units if type(unit).__name__=='MiniMaxH3Unit_PackedSequenceBuilder')
    original=builder.process
    def process(pipe,prompt_embeds,video_latents,audio_latents,**kwargs):
        result=original(pipe,prompt_embeds,video_latents,audio_latents,**kwargs)
        blocks=kwargs.get('ref_blocks')
        if not blocks:return result
        if len(blocks)!=len(references):raise ValueError('H3 conditioning inventory changed while encoding.')
        packed=result['packed'];positions=packed['img_position_ids']
        target_rows=video_latents.shape[2]*(video_latents.shape[3]//2)*(video_latents.shape[4]//2)
        origin=positions[0,packed['img_pos'][-target_rows],0].clone()
        visual_cursor=0
        for ref,block in zip(references,blocks):
            if block['kind'] not in ('image','video','video_audio'):continue
            temporal=int(block['latent_t']);frame_rows=(int(block['latent_h'])//2)*(int(block['latent_w'])//2)
            count=temporal*frame_rows
            if 'timeline_time' in ref:
                indices=packed['img_pos'][visual_cursor:visual_cursor+count]
                frame_index=round(float(ref['timeline_time'])*24)
                times=builder._video_t_grid(temporal,0).to(positions)
                if block['kind'] in ('video','video_audio') and block.get('prepared_frames'):
                    times.clamp_(max=(len(block['prepared_frames'])-1)*builder._FRAME_RESCALE)
                positions[0,indices,0]=origin+frame_index*builder._FRAME_RESCALE+times.repeat_interleave(frame_rows)
                emit('log',message=f'Timeline conditioning: {ref.get("name", "media")} · frame {frame_index} · {count} encoded visual rows')
            visual_cursor+=count
        return result
    builder.process=process


def ref2va_conditioning_pixels(image, target):
    """Center-crop and scale RGB pixels without stretching either axis."""
    from PIL import Image, ImageOps

    if image.mode != 'RGB':
        image = image.convert('RGB')
    if image.size == target:
        return image
    return ImageOps.fit(image, target, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))


def _install_ref2va_images(pipe, builder, groups, emit, timing, preview_cache):
    """Chain image anchors ahead of panel references, outside the decoded video."""
    import torch
    from .local_condition_grid import pack_conditions
    keyframes = next(u for u in pipe.units if type(u).__name__ == 'MiniMaxH3Unit_KeyframeEncoder')
    references = next(u for u in pipe.units if type(u).__name__ == 'MiniMaxH3Unit_ReferenceEncoder')
    encode_refs, build = references.process, builder.process
    grids, frames = [], []
    anchors = []

    def encode(pipe, video_latents, rand_device, seed, **kwargs):
        grids.clear()
        frames.clear()
        anchors.clear()
        for ref, images in groups:
            first = round(ref.get('timeline_time', 0) * 24)
            pairs = []
            for offset, image in enumerate(images):
                with conditioning_frame_window(0, 1, ref):
                    result = encode_native_keyframes(pipe, [image], video_latents, rand_device, seed)
                pairs.append((first + offset, len(frames)))
                frames.append(first + offset)
                grids.extend(result['keyframe_cond_grids'])
                anchors.append(result['keyframe_cond_anchor'])
            if timing is not None:
                timing.append(('image', ref, pairs))
            h, w = grids[-1]
            emit('log', message=f"Ref2VA timeline image: {w*16} × {h*16} px before VAE · "
                 f"{ref.get('boundary') or ref.get('role', 'still')} · {len(images)} independent image anchors "
                 f"at F{first}–{frames[-1]}")
            if preview_cache is not None:
                try:
                    from .conditioning_tracks import capture_image_anchors
                    capture_image_anchors(anchors, pairs, h, w, ref, preview_cache)
                except Exception as exc:
                    emit('log', message=f'Image latent preview unavailable ({type(exc).__name__})')
        return {}

    def chain(pipe, *args, **kwargs):
        result = encode_refs(pipe, *args, **kwargs)
        panel = result.get('ref_visual_anchor')
        if not anchors:
            raise ValueError('Missing Ref2VA timeline image anchors.')
        # H3 chooses one visual anchor input. Preserve the native panel block
        # list for text embedding, and match the row order used below.
        result['ref_visual_anchor'] = torch.cat(anchors + ([panel] if panel is not None else []), dim=0)
        anchors.clear()
        return result

    def pack(pipe, prompt_embeds, video_latents, audio_latents, **kwargs):
        result = build(pipe, prompt_embeds, video_latents, audio_latents, **kwargs)
        packed = result['packed']
        text = int(prompt_embeds.shape[0])
        t, h, w = video_latents.shape[2:]
        target = packed['img_pos'][-(t*(h//2)*(w//2))]
        # The native target origin can follow untimed video, audio and image
        # references. Keep their coordinates and put stills on the target clock.
        origin = float(packed['img_position_ids'][0, target, 0])
        times = [origin - text + f * builder._FRAME_RESCALE for f in frames]
        result['packed'] = pack_conditions(builder, pipe, packed, grids, times,
                                            [0]*len(times), text, video_latents)
        return result

    keyframes.process = encode
    references.process = chain
    builder.process = pack


def install_ref2va_conditioning(pipe, clips, emit, *, image_conditions=(), audio_conditions=(), timing=None, preview_cache=None):
    """Use timed image anchors, temporal video windows and independent audio masks."""
    if not clips and not image_conditions and not audio_conditions:return
    import torch
    builder=next(unit for unit in pipe.units if type(unit).__name__=='MiniMaxH3Unit_PackedSequenceBuilder')
    video_unit=next(unit for unit in pipe.units if type(unit).__name__=='MiniMaxH3Unit_VideoRetakeEmbedder')
    audio_unit=next(unit for unit in pipe.units if type(unit).__name__=='MiniMaxH3Unit_AudioRetakeEmbedder')
    original_video,original_audio=video_unit.process,audio_unit.process

    stills = keep_uncovered_images(image_conditions, clips)
    images = [(ref, values) for ref, values in clips if ref.get('boundary') == 'incoming' and values]
    images.extend((ref, [image]) for ref, image in stills)
    clips = [(ref, values) for ref, values in clips if ref.get('boundary') != 'incoming']
    if images:
        _install_ref2va_images(pipe, builder, images, emit, timing, preview_cache)

    def video(pipe,retake_video,frame_regions_to_retake,video_latents,height,width,num_frames,tiled,tile_size,tile_overlap):
        result=original_video(pipe,retake_video,frame_regions_to_retake,video_latents,height,width,num_frames,tiled,tile_size,tile_overlap)
        if not clips:return result
        anchor=result.get('input_latents_video',torch.zeros_like(video_latents))
        mask=result.get('denoise_mask_video',torch.ones_like(video_latents))
        times=builder._video_t_grid(video_latents.shape[2],0)/builder._FRAME_RESCALE/24
        pipe.load_models_to_device(video_unit.onload_model_names)
        grid_size = (int(video_latents.shape[-1])*16, int(video_latents.shape[-2])*16)
        for ref, frames in clips:
            prefix = 0
            if ref.get('boundary') == 'outgoing':
                _, prefix = outgoing_conditioning_grid(ref)
            pixels = [ref2va_conditioning_pixels(frame, grid_size) for frame in frames]
            source_frames = pad_video_conditioning_frames([pixels[0]] * prefix + pixels)
            with conditioning_frame_window(prefix, len(frames), ref):
                tensor = pipe.preprocess_video(source_frames, torch_dtype=torch.float32, min_value=0, device=pipe.device)
            encoded = pipe.video_vae.encode_video(tensor, dtype=pipe.torch_dtype, tiled=True,
                                                  tile_size=128, tile_overlap=64).to(video_latents)
            if encoded.shape[-2:] != video_latents.shape[-2:]:
                raise ValueError(f'Ref2VA conditioning grid {tuple(encoded.shape[-2:])} does not match '
                                 f'output grid {tuple(video_latents.shape[-2:])}. Check the pre-VAE pixel dimensions.')
            start=float(ref.get('timeline_time',0));length=float(ref.get('duration',len(frames)/24))
            if ref.get('boundary') in {'incoming', 'outgoing'}:
                # Include the token spanning the first real frame. H3 tokens
                # cover 1,4,4,4,4 frames per cycle, so nearest-time lookup on
                # an unaligned clip can reuse one source token twice.
                first = round(start * 24)
                real = blend_token_window(times, first, len(frames), 1 / 24)
                base = (first - prefix) // sum(builder._FRAME_PER_TOKEN) * len(builder._FRAME_PER_TOKEN)
                pairs = [(target, target - base) for target in range(real.start, real.stop)]
                if any(not 0 <= source < encoded.shape[2] for _, source in pairs):
                    raise ValueError('Ref2VA boundary positions exceed the encoded video window.')
            else:
                indices=torch.where((times>=start-1e-7)&(times<start+length-1e-7))[0]
                source_times=builder._video_t_grid(encoded.shape[2],0)/builder._FRAME_RESCALE/24
                pairs = [(target, int(torch.argmin(abs(source_times-max(0,float(times[target])-start)))))
                         for target in indices.tolist()]
            if timing is not None:
                timing.append(('video', ref, pairs))
            for target, source in pairs:
                anchor[:,:,target]=encoded[:,:,source]
                mask[:,:,target]=0
            emit('log',message=f'Conditional video latents: {ref.get("name","timeline")} · {len(pairs)} temporal tokens'
                 f' · grid {encoded.shape[-1]} × {encoded.shape[-2]} · phase prefix {prefix}')
            del tensor,encoded
        result.update(input_latents_video=anchor,denoise_mask_video=mask)
        if preview_cache is not None and timing:
            try:
                from .conditioning_tracks import capture_visual_slots
                capture_visual_slots(anchor, timing, builder._FRAME_PER_TOKEN, preview_cache)
            except Exception as exc:
                emit('log', message=f'Conditioning latent preview unavailable ({type(exc).__name__})')
        return result

    def audio(pipe,retake_audio,seconds_regions_to_retake,audio_latents):
        result=original_audio(pipe,retake_audio,seconds_regions_to_retake,audio_latents)
        if not audio_conditions:return result
        from diffsynth.utils.data.audio import convert_to_stereo,resample_waveform
        anchor=result.get('input_latents_audio',torch.zeros_like(audio_latents))
        mask=result.get('denoise_mask_audio',torch.ones_like(audio_latents))
        fps=pipe.audio_vae.sample_rate/pipe.audio_vae.hop_length
        pipe.load_models_to_device(audio_unit.onload_model_names)
        # Accumulate overlapping custom tracks independently of their lane order.
        # Existing video audio and real blend windows retain their original priority.
        weights = torch.zeros_like(mask, dtype=torch.float32)
        for ref,waveform,rate in sorted(audio_conditions, key=lambda item: 'regeneration' not in item[0]):
            waveform=resample_waveform(convert_to_stereo(waveform).float(),rate,pipe.audio_vae.sample_rate)
            encoded=pipe.audio_vae.encode_audio(waveform[:2].to(pipe.device),dtype=pipe.torch_dtype).to(audio_latents)
            start=max(0,round(float(ref.get('timeline_time',0))*fps))
            count=min(encoded.shape[-1],max(0,math.ceil(float(ref.get('duration',waveform.shape[-1]/pipe.audio_vae.sample_rate))*fps)),audio_latents.shape[-1]-start)
            if timing is not None:
                timing.append(('audio', ref, range(start, start + count)))
            if count>0:
                window = slice(start, start + count)
                strength = 1 - ref.get('regeneration', 0) / 100
                if 'regeneration' in ref:
                    weights[..., window] += strength
                    ratio = (strength / weights[..., window]).to(anchor)
                    anchor[..., window].lerp_(encoded[..., :count], ratio)
                    mask[..., window].clamp_(max=1-strength)
                else:
                    anchor[..., window] = encoded[..., :count]
                    mask[..., window] = 0
            emit('log',message=f'Conditional audio latents: {ref.get("name","timeline")} · {max(0,count)} temporal tokens')
            del waveform,encoded
        result.update(input_latents_audio=anchor,denoise_mask_audio=mask)
        return result
    video_unit.process=video;audio_unit.process=audio
