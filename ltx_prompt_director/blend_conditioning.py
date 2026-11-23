"""Request-scoped conditioning from neighboring group clips."""
import math
from pathlib import Path
from .blend_timing import FPS, blend_frames, blend_frame_halves, conditioning_edge_frames


def borrows_neighbor_frames(options, previous, following, variant=None):
    # In Keyframes a detached clip is absent as a source. Its former attachment
    # must not disable a real video or authored keyframe on the opposite group.
    return variant == 'fl2va' or not any(options.get(str(group), {}).get('skipNeighborFrames')
                   for group in (previous, following))


def accepts_incoming_tail(segments):
    if not segments:
        return False
    first = segments[0]
    # An end image supplies a later checkpoint and leaves the opening unanchored.
    return first.kind == 'text' or (first.kind == 'image' and first.role == 'end')


def append_incoming(conditioning, path, duration, overlap, variant, trim_start, side):
    from .video_extensions import continuation_reference

    if variant == 'fl2va':
        if not path or not Path(path).is_file():
            return
        frames = conditioning_edge_frames(overlap, 'incoming', side)
        ref = continuation_reference(path, duration, overlap, trim_start=trim_start, frame_limit=frames)
        if not ref:
            return
    else:
        ref = continuation_reference(path, duration, overlap, trim_start=trim_start)
    if variant != 'ref2va':
        ref.pop('audio_path', None)
    ref['blend_side'] = side
    conditioning.insert(0, ref)


def outgoing_spec(owner, group, segments, variant=None):
    if not segments:
        return None
    final = segments[-1]
    keyframes = variant == 'fl2va'
    if final.kind != 'text' and not (keyframes and final.kind == 'image'):
        return None
    groups = list(owner.render_groups().items())
    position = next(index for index, (key, _) in enumerate(groups) if key == group)
    if position + 1 == len(groups):
        return None
    following, following_segments = groups[position + 1]
    if not borrows_neighbor_frames(owner.render_group_options, group, following, variant):
        return None
    join = owner.extension_transition(following)
    if join.get('blend') == 'cut' or join.get('overlap', 0) <= 0:
        return None
    options = owner.render_group_options.get(str(following), {})
    clip = options.get('clip', {})
    side = join.get('side', 'source')
    join_fields = dict(overlap=join['overlap'], side=side,
                       source_group=following, attachment_revision=options.get('attachmentRevision', 0))
    if keyframes and final.kind == 'image':
        if final.role == 'end':
            join_fields['replace_end_index'] = len(segments) - 1
    if clip.get('path') and Path(clip['path']).is_file():
        return dict(path=clip['path'], duration=float(clip.get('duration') or owner.render_group_duration(following)),
                    trim_start=int(clip.get('trim_start') or 0), **join_fields)

    if not keyframes or not following_segments:
        return None
    opening = following_segments[0]
    if opening.kind != 'video' and not (opening.kind == 'image' and opening.role == 'start'):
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
    """Count references for this join from sources currently attached to its groups."""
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
        if mode == 'fl2va':
            return min(conditioning_edge_frames(overlap, boundary, side),
                       max(0, math.floor(length * FPS + 1e-4)))
        frames = blend_frames(overlap, length)
        outgoing, incoming = blend_frame_halves(frames / FPS, side)
        return outgoing if boundary == 'outgoing' else incoming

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
            outgoing = int(bool(conditioning_edge_frames(overlap, 'outgoing', side)))
        else:
            clip = owner.render_group_options.get(str(following), {}).get('clip') or {}
            if clip.get('path') != spec.get('path'):
                opening = destination_segments[0]
                clip = {'media_duration_frames': opening.media_duration_frames,
                        'trim_start': opening.trim_start}
            outgoing = count_video('outgoing', source_mode, clip_length(clip, spec['duration']))

    clip = owner.render_group_options.get(str(previous), {}).get('clip') or {}
    if (accepts_incoming_tail(destination_segments)
            and borrows_neighbor_frames(owner.render_group_options, previous, following, destination_mode)
            and clip.get('path') and Path(clip['path']).is_file()):
        incoming = count_video('incoming', destination_mode, clip_length(clip, owner.render_group_duration(previous)))
    return outgoing, incoming


def outgoing_reference(spec, target_duration, variant=None):
    from .local_generation import align_h3_frames

    count = align_h3_frames(target_duration)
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
        if variant == 'fl2va' and not conditioning_edge_frames(spec['overlap'], 'outgoing', fields['blend_side']):
            return None
        return dict(kind='image', name='Outgoing blend keyframe', role='end',
                    timeline_time=(count - 1) / FPS, **fields)

    import av
    from .video_extensions import duration

    source_start = spec.get('trim_start', 0) / FPS
    available = max(0, duration(path) - source_start)
    limit = min(available, spec['duration'], target_duration)
    if variant == 'fl2va':
        budget = conditioning_edge_frames(spec['overlap'], 'outgoing', fields['blend_side'])
        window_frames = min(round(spec['overlap'] * FPS), math.floor(limit * FPS + 1e-4))
        frames = min(budget, window_frames)
        # The outgoing target slice is at the end of the join, so sample the
        # corresponding part of the following clip's opening window.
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
    with av.open(str(path)) as media:
        if media.streams.audio:
            result['audio_path'] = str(path)
    return result


def append_outgoing(conditioning,spec,target_duration,variant):
    if not spec:return conditioning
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
