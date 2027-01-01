"""Read-only H3 timing diagnostics. Never materialize model tensors for logging."""
from collections import defaultdict
from itertools import cycle, accumulate

from .blend_timing import FPS


def _label(ref):
    parts = [ref.get('boundary', ''), ref.get('kind', 'image'), ref.get('role', '')]
    if 'timeline_index' in ref:
        parts.append(f"segment {ref['timeline_index'] + 1}")
    return ' '.join(str(part) for part in parts if part)


def _clock(start, end):
    return f'{start:.6f}–{end:.6f}s'


def _rows(video_count, audio_count, spans, rate, frames, visual, sound):
    start = 0
    for index, span in zip(range(video_count), cycle(spans)):
        end = start + span
        detail = ' | '.join(visual.get(index, ()))
        yield f'V{index:04} F{start}–{end-1} {_clock(start/FPS, end/FPS)} {detail}'.rstrip()
        start = end
    if start != frames:
        yield f'Grid spans {start} frames for {frames} requested'
    for index in range(audio_count):
        detail = ' | '.join(sound.get(index, ()))
        yield f'A{index:04} {_clock(index/rate, (index+1)/rate)} {detail}'.rstrip()


def _clip_span(ref, values, variant, frames):
    first = round(ref.get('timeline_time', 0) * FPS)
    if variant == 'fl2va' and ref.get('boundary') == 'outgoing':
        first = max(0, frames - len(values))
    last = first + len(values)
    source = ref.get('source_frame', round(ref.get('start', 0) * FPS))
    description = (f'{_label(ref)} F{first}–{last-1} {_clock(first/FPS,last/FPS)}'
                 f' · input F{source}–{source + len(values) - 1}')
    return first, last, source, description


def blend_summary(variant, frames, images, clips, audio):
    """Describe resolved inputs before VAE work, without reading media again."""
    lines = []
    for ref, values in clips:
        if ref.get('boundary'):
            description = _clip_span(ref, values, variant, frames)[3]
            lines.append(f'Blend · {description} · {len(values)}f')
    for ref, _ in images:
        if ref.get('boundary'):
            frame = round(ref.get('timeline_time', (frames-1)/FPS if ref.get('role') == 'end' else 0) * FPS)
            lines.append(f'Blend · {_label(ref)} F{frame}')
    for ref, samples, rate in audio:
        if ref.get('boundary'):
            start = ref.get('timeline_time', 0)
            lines.append(f"Blend · {ref['boundary']} audio {_clock(start, start + samples.shape[-1]/rate)}"
                         f" · {samples.shape[-1]} samples at {rate} Hz")
    return '\n'.join(lines) or 'Blend · no boundary inputs'


def report(root, emit, builder, codec, shared, variant, frames, images, clips, placements):
    """Report temporal slots, including untouched slots, once before sampling."""
    spans = tuple(builder._FRAME_PER_TOKEN)
    rate = codec.sample_rate / codec.hop_length
    nv = int(shared['video_latents'].shape[2])
    na = int(shared['audio_latents'].shape[-1])
    visual, sound = defaultdict(list), defaultdict(list)
    lines = [f'H3 latent timing · {variant} · {frames} frames at {FPS} fps · {nv} video · {na} audio at {rate:g} Hz',
             'Zero-based indices · inclusive frames · end-exclusive seconds']
    for ref, values in clips:
        first, last, source, description = _clip_span(ref, values, variant, frames)
        lines.append(description)
        if ref.get('boundary'):
            for offset in range(len(values)):
                frame = first + offset
                lines.append(f"{ref['boundary']} F{frame} {frame/FPS:.6f}s from input F{source+offset}")
        if variant == 'fl2va':
            for i, end in zip(range(nv), accumulate(cycle(spans))):
                if end > first and end - spans[i % len(spans)] < last:
                    visual[i].append(_label(ref))
    if variant == 'fl2va':
        for ref, _ in images:
            frame = round(ref.get('timeline_time', (frames-1)/FPS if ref.get('role') == 'end' else 0) * FPS)
            for i, end in zip(range(nv), accumulate(cycle(spans))):
                if frame < end:
                    visual[i].append(f'{_label(ref)} F{frame}')
                    break
    for lane, ref, positions in placements:
        label = _label(ref)
        if lane == 'image':
            for frame, index in positions:
                lines.append(f'I{index:04} · {label} F{frame} · separate image anchor')
        elif lane == 'video':
            if ref.get('kind', 'image') == 'image':
                target_frame = round(ref.get('timeline_time', 0) * FPS)
                label += f' F{target_frame} (frame {target_frame + 1} of {frames})'
                if 'authored_time' in ref:
                    label += f" · authored {ref['authored_time']:.6f}s"
            for target, source in positions:
                visual[target].append(f'{label} from V{source}')
        else:
            for source, target in enumerate(positions):
                sound[target].append(f'{label} from A{source}')
    lines.extend(_rows(nv, na, spans, rate, frames, visual, sound))
    for number, block in enumerate(shared.get('ref_blocks') or (), 1):
        kind = block.get('kind', 'image')
        lines.append(f'Reference {number} · {kind} · source-local timing')
        if kind == 'image':
            lines.append('V0000 still')
        else:
            length = int(block.get('latent_t', 0))
            lines.extend(_rows(length, int(block.get('ref_audio_t', 0)), spans, rate,
                               sum(s for _, s in zip(range(length), cycle(spans))), {}, {}))
    try:
        (root / 'latent-timing.log').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    except OSError as exc:
        lines.append(f'Timing file unavailable ({exc.strerror})')
    for index in range(0, len(lines), 24):
        emit('log', message='\n'.join(lines[index:index+24]))
