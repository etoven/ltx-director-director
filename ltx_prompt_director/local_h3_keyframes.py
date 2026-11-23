"""Native H3 Keyframes inference with visual conditions and a video-only target."""


def _predict_video(dit, video, anchors, packed, prompt, timestep, condition_noise):
    import torch
    from diffsynth.models.minimax_h3_dit import (
        MINIMAX_H3_ADALN_MODALITY_NUM, _modulate_scale_shift, patchify_video, unpatchify_video,
    )

    image_positions = packed['img_pos']
    text_positions = packed['text_pos']
    anchor_count = 0 if anchors is None else anchors.shape[0]
    target_positions = image_positions[anchor_count:]
    target_rows = patchify_video(video)
    image_rows = target_rows if anchors is None else torch.cat((anchors, target_rows))
    sequence_length = packed['seq_len']
    text_length = len(text_positions)
    text_cu = torch.tensor([0, text_length, text_length], dtype=torch.int32, device=video.device)
    text = dit.token_refiner(dit.condition_proj(prompt), cu_seqlens=text_cu, max_seqlen=text_length)
    visual = dit.video_patch_proj(image_rows.to(prompt.dtype))
    hidden = visual.new_zeros((sequence_length, dit.hidden_size))
    hidden.index_copy_(0, text_positions, text.to(hidden.dtype))
    hidden.index_copy_(0, image_positions, visual.to(hidden.dtype))

    time = 1.0 - float(timestep) / 1000
    times = torch.full((sequence_length,), time, dtype=torch.float32, device=video.device)
    times[image_positions[:anchor_count]] = max(time, condition_noise)
    unique, inverse = torch.unique(times, sorted=True, return_inverse=True)
    embedding = dit.time_embedder(unique, dtype=prompt.dtype)
    indices = inverse * MINIMAX_H3_ADALN_MODALITY_NUM + packed['token_tags'].clamp(min=0)
    frequencies = dit.rope(packed['img_position_ids']).to(video.device)
    cu = packed['cu_seqlens']
    max_seqlen = int(cu[1])
    for block in dit.blocks:
        hidden = block(hidden, t_emb=embedding, combined_indices=indices, rope_freqs=frequencies,
                       cu_seqlens=cu, max_seqlen=max_seqlen)

    final = dit.final_layer
    shift, scale = final.adaln_proj(embedding)
    target = _modulate_scale_shift(final.norm(hidden.index_select(0, target_positions)),
                                   shift, scale, inverse.index_select(0, target_positions))
    return -unpatchify_video(final.video_out(target), *video.shape[2:])


def generate_keyframes(pipe, *, prompt, height, width, num_frames, steps, seed, iterate, images, clips, emit):
    import torch
    from diffsynth.pipelines.minimax_h3_audio_video import (
        MiniMaxH3Unit_KeyframeEncoder, MiniMaxH3Unit_PackedSequenceBuilder, MiniMaxH3Unit_PromptEmbedder,
    )

    from .local_conditioning import encode_fl2va_clip

    units = {type(unit): unit for unit in pipe.units}
    encoder = units[MiniMaxH3Unit_KeyframeEncoder]
    builder = units[MiniMaxH3Unit_PackedSequenceBuilder]
    prompt_encoder = units[MiniMaxH3Unit_PromptEmbedder]
    latent_time = (num_frames - 5) // 17 * 5 + 2
    latent_h, latent_w = height // 16, width // 16
    with torch.no_grad():
        pipe.scheduler.set_timesteps(steps, shift=12.0)
        video = pipe.generate_noise((1, 24, latent_time, latent_h, latent_w),
                                    seed=seed, rand_device='cpu', rand_torch_dtype=pipe.torch_dtype)
        frames = [image for _, image in images]
        indices = [0] * len(frames)
        encoded = encoder.process(pipe, frames or None, indices, video, 'cpu', seed, height, width)
        image_rows = encoded.get('keyframe_cond_anchor')
        anchor_parts = [image_rows] if image_rows is not None else []
        anchor_times = [
            float(ref.get('timeline_time', (num_frames - 1) / 24 if ref.get('role') == 'end' else 0))
            * 24 * builder._FRAME_RESCALE for ref, _ in images
        ]
        if clips:
            pipe.load_models_to_device(encoder.onload_model_names)
            for reference, clip_frames in clips:
                clip_rows, times = encode_fl2va_clip(pipe, builder, reference, clip_frames, seed, 'cpu', emit)
                anchor_parts.append(clip_rows)
                anchor_times.extend(times)
        anchors = torch.cat(anchor_parts) if anchor_parts else None
        # Timeline images are supplied to the visual VAE. Keep the text context
        # independent of the same images, as in Director's timed Keyframes path.
        pipe.load_models_to_device(prompt_encoder.onload_model_names)
        text = prompt_encoder.process(pipe, prompt, height=height, width=width)
        prompt_embeds = text['prompt_embeds']
        packed = builder._build_packed_fl2va(pipe, len(prompt_embeds), latent_time,
                                              latent_h, latent_w, 0, [0] * len(anchor_times))
        packed['token_tags'][packed['text_pos']] = text['text_token_tags'].cpu()
        rows = (latent_h // 2) * (latent_w // 2)
        for index, time in enumerate(anchor_times):
            position = packed['img_pos'][index * rows:(index + 1) * rows]
            packed['img_position_ids'][0, position, 0] = len(prompt_embeds) + time
        packed = builder._to_device(packed, pipe.device)
        pipe.load_models_to_device(['dit'])
        for index, timestep in enumerate(iterate(pipe.scheduler.timesteps)):
            predicted = _predict_video(pipe.dit, video, anchors, packed, prompt_embeds,
                                       timestep, pipe.imgvid_cond_noise_aug)
            video = pipe.step(pipe.scheduler, video, index, noise_pred=predicted)
        pipe.load_models_to_device(['video_vae'])
        frames = pipe.video_vae.decode_video(video, dtype=pipe.torch_dtype, tiled=True, tile_size=256, tile_overlap=64)
        return pipe.vae_output_to_video(frames, min_value=0, max_value=1)
