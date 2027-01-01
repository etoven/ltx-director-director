"""Request-scoped conditioning from neighboring group clips."""
import math
from pathlib import Path
from .blend_timing import FPS, blend_frames, conditioning_edge_frames


def stored_group_clip(options, group):
    clip = options.get(str(group), {}).get('clip') or {}
    path = clip.get('path')
    return clip if path and Path(path).is_file() else {}


def incoming_clip_duration(clip, authored, variant):
    """Bound older untrimmed renders by their project window."""
    length = float(clip.get('duration') or authored)
    return min(length, authored) if variant == 'ref2va' and authored else length


def accepts_incoming_tail(segments):
    if not segments:
        return False
    first = segments[0]
    # An end image supplies a later checkpoint and leaves the opening unanchored.
    return first.kind == 'text' or (first.kind == 'image' and first.role == 'end')


def group_crop(owner, group):
    from .local_sequence_crop import crop_for
    ident = owner.render_group_options.get(str(group), {}).get('sequenceId')
    return crop_for(getattr(owner, 'shot_sequence_settings', {}) or {}, ident)


def append_incoming(conditioning, path, duration, overlap, variant, trim_start, side, video_crop=None):
    from .video_extensions import continuation_reference

    if variant == 'ref2va' and (not overlap or overlap <= 0):
        return
    if not path or not Path(path).is_file():
        return
    if variant in ('fl2va', 'ref2va'):
        frames = conditioning_edge_frames(overlap, 'incoming', side, variant=variant)
        # Start at the first shared frame, not at the start of the last
        # incoming-sized slice. Only the incoming share is read from there.
        ref = continuation_reference(path, duration, overlap, trim_start=trim_start, frame_limit=frames,
                                     incoming_side=side if variant == 'ref2va' else None)
        if not ref:
            return
    else:
        ref = continuation_reference(path, duration, overlap, trim_start=trim_start)
    if variant != 'ref2va':
        ref.pop('audio_path', None)
    if variant == 'ref2va':ref['edge_window'] = True
    if video_crop:
        ref['video_crop'] = video_crop
    ref['blend_side'] = side
    conditioning.insert(0, ref)


def outgoing_spec(owner, group, segments, variant=None):
    if not segments:
        return None
    final = segments[-1]
    keyframes = variant in ('fl2va', 'ref2va')
    if final.kind != 'text' and not (keyframes and final.kind == 'image'):
        return None
    groups = list(owner.render_groups().items())
    position = next(index for index, (key, _) in enumerate(groups) if key == group)
    if position + 1 == len(groups):
        return None
    following, following_segments = groups[position + 1]
    join = owner.extension_transition(following)
    if join.get('blend') == 'cut' or join.get('overlap', 0) <= 0:
        return None
    options = owner.render_group_options.get(str(following), {})
    clip = stored_group_clip(owner.render_group_options, following)
    side = join.get('side', 'source')
    join_fields = dict(overlap=join['overlap'], side=side,
                       source_group=following, attachment_revision=options.get('attachmentRevision', 0))
    crop = group_crop(owner, following)
    if crop and (clip or (following_segments and following_segments[0].kind == 'video')):
        join_fields['video_crop'] = crop
    if keyframes and final.kind == 'image':
        if final.role == 'end':
            join_fields['replace_end_index'] = len(segments) - 1
    if clip:
        return dict(path=clip['path'], duration=incoming_clip_duration(clip, owner.render_group_duration(following), variant),
                    trim_start=int(clip.get('trim_start') or 0), **join_fields)

    if variant not in ('ref2va', 'fl2va') or not following_segments:
        return None
    opening = following_segments[0]
    if opening.kind != 'video' and not (keyframes and opening.kind == 'image' and opening.role == 'start'):
        return None
    archive = getattr(opening, '_archive_source', None)
    if not archive and not (opening.media_path and Path(opening.media_path).is_file()):
        return None
    spec = dict(kind=opening.kind, path=opening.media_path, duration=opening.duration,
                trim_start=int(opening.trim_start or 0), **join_fields)
    if archive:
        spec['segment'] = opening.to_dict()
        spec['archive_source'] = list(archive)
    return spec


def available_join_reference_counts(owner, following):
    """Show the planned split for text joins and available anchors for media joins."""
    groups = list(owner.render_groups().items())
    index = next(i for i, (group, _) in enumerate(groups) if group == following)
    setting = owner.extension_transition(following)
    overlap = setting['overlap']
    if not index or not overlap or setting['blend'] == 'cut':
        return 0, 0

    previous, source_segments = groups[index - 1]
    destination_segments = groups[index][1]
    side = setting.get('side', 'source')

    def variant(group):
        engine = owner.render_group_definition(group).get('engine', owner.workspace_engine)
        return 'ref2va' if engine == 'minimax_references' else 'fl2va'

    def count_video(boundary, mode, length):
        window = blend_frames(overlap, length) / FPS if mode == 'ref2va' else overlap
        return min(conditioning_edge_frames(window, boundary, side, variant=mode),
                   max(0, math.floor(length * FPS + 1e-4)))

    def clip_length(clip, fallback):
        length = float(clip.get('duration') or fallback)
        total = clip.get('media_duration_frames')
        if total:
            length = min(length, (total - (clip.get('trim_start') or 0)) / FPS)
        return max(0.0, length)

    outgoing = incoming = 0
    source_mode, destination_mode = variant(previous), variant(following)
    spec = outgoing_spec(owner, previous, source_segments, source_mode)
    if spec:
        if spec.get('kind') == 'image':
            outgoing = int(bool(conditioning_edge_frames(overlap, 'outgoing', side, variant=source_mode)))
        else:
            clip = owner.render_group_options.get(str(following), {}).get('clip') or {}
            if clip.get('path') != spec.get('path'):
                opening = destination_segments[0]
                clip = {'media_duration_frames': opening.media_duration_frames,
                        'trim_start': opening.trim_start}
            outgoing = count_video('outgoing', source_mode, clip_length(clip, spec['duration']))

    clip = stored_group_clip(owner.render_group_options, previous)
    if clip and accepts_incoming_tail(destination_segments):
        incoming = count_video('incoming', destination_mode, clip_length(clip, owner.render_group_duration(previous)))
    if source_segments[-1].kind == 'text' and destination_segments[0].kind == 'text':
        if not spec:
            outgoing = count_video('outgoing', source_mode, owner.render_group_duration(following))
        if not clip:
            incoming = count_video('incoming', destination_mode, owner.render_group_duration(previous))
    return outgoing, incoming


def outgoing_reference(spec, target_duration, variant=None):
    from .local_generation import align_h3_frames

    count = round(target_duration * FPS) if variant == 'ref2va' else align_h3_frames(target_duration)
    target_duration = count / FPS
    path = spec['path']
    if spec.get('archive_source'):
        from .models import Segment
        from .project_archive import materialize_source
        segment = Segment.from_dict(spec['segment'])
        segment._archive_source = tuple(spec['archive_source'])
        path = materialize_source(segment)
    fields = dict(path=path, boundary='outgoing', blend_side=spec.get('side', 'source'),
                  source_group=spec.get('source_group'), attachment_revision=spec.get('attachment_revision', 0))
    if not path or not Path(path).is_file():
        return None
    if spec.get('kind') == 'image':
        if variant in ('fl2va', 'ref2va') and not conditioning_edge_frames(spec['overlap'], 'outgoing', fields['blend_side'], variant=variant):
            return None
        return dict(kind='image', name='Outgoing blend keyframe', role='end',
                    timeline_time=(count - 1) / FPS, **fields)

    import av
    from .video_extensions import duration

    source_start = spec.get('trim_start', 0) / FPS
    available = max(0, duration(path) - source_start)
    limit = min(available, spec['duration'], target_duration)
    if variant in ('fl2va', 'ref2va'):
        window_frames = blend_frames(spec['overlap'], limit)
        budget = conditioning_edge_frames(window_frames / FPS if variant == 'ref2va' else spec['overlap'],
                                          'outgoing', fields['blend_side'], variant=variant)
        frames = min(budget, window_frames)
        if variant == 'ref2va':
            # Pair the last outgoing slots with the same positions in the
            # successor. Its first slots belong to the incoming share.
            source_start += (window_frames - frames) / FPS
    else:
        frames = blend_frames(spec['overlap'], limit)
    if not frames:
        return None
    length = frames / FPS
    start = (count - frames) / FPS
    result = dict(kind='video', name='Outgoing blend conditioning', start=source_start, duration=length,
                  timeline_time=start, timeline_start=start, timeline_end=target_duration,
                  continuation=True, blend_frames=frames, **fields)
    if spec.get('video_crop'):
        result['video_crop'] = spec['video_crop']
    if variant == 'ref2va':result['edge_window'] = True
    with av.open(str(path)) as media:
        if media.streams.audio:
            result['audio_path'] = str(path)
    return result


def append_outgoing(conditioning,spec,target_duration,variant):
    if not spec:return conditioning
    if variant == 'ref2va' and (spec.get('blend') == 'cut' or not (spec.get('overlap') or 0) > 0):
        return conditioning
    reference=outgoing_reference(spec,target_duration,variant)
    if reference:
        if variant!='ref2va':reference.pop('audio_path',None)
        replace_end_index = spec.get('replace_end_index')
        if reference['kind'] == 'image' and replace_end_index is not None:
            conditioning[:] = [item for item in conditioning if not (
                item.get('kind') == 'image' and item.get('role') == 'end'
                and item.get('timeline_index') == replace_end_index)]
        conditioning.append(reference)
    return conditioning
