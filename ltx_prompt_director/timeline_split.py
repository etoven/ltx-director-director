"""Frame-accurate group cuts on the shared playback clock."""
import copy
from uuid import uuid4

from .blend_timing import FPS
from .models import Segment, split_segment
from .timeline_strings import SPLIT_HINT
from .shot_sequence import overlaps, shot_layout


def position(owner, group, shot_id=None):
    """Return row, local frame and length. Protect both existing blend windows."""
    if owner.ai_busy or getattr(owner, 'timeline_review_pending', None) or owner.linked_group(group):
        return
    if owner.workspace_engine == 'shot_sequence':
        shots = owner.segments
        index = next((i for i, s in enumerate(shots) if s.id == shot_id), None)
        if index is None:
            return
        joins, _ = shot_layout(shots, owner.shot_sequence_settings)
        lengths = [round(s.duration * FPS) for s in shots]
        clock = owner.shot_sequence_panel.shots.playhead
    else:
        groups = owner.render_groups()
        if not groups.get(group) or any(s.artwork_status == 'generating' for s in groups[group]):
            return
        index = list(groups).index(group)
        lengths = []
        for key, items in groups.items():
            options = owner.render_group_options.get(str(key), {})
            clip = options.get('clip', owner.video_render_cache.get(str(key), {}).get('result', {})) or {}
            lengths.append(round(owner.grouped_sequence.clip_length(key, items, clip) * FPS))
        joins, _ = overlaps([dict(frames=n) for n in lengths],
                            [owner.extension_transition(k) for k in list(groups)[1:]])
        clock = owner.ruler.playhead
    start = sum(lengths[:index]) - sum(joins[:index])
    frame = round((clock or 0) * FPS) - start
    incoming = joins[index-1] if index else 0
    outgoing = joins[index] if index < len(joins) else 0
    if max(1, incoming) <= frame <= lengths[index] - max(1, outgoing):
        return index, frame, lengths[index]


def partition(items, frame, total):
    """Move whole beats, splitting just the beat crossed by the playhead."""
    left, right = [], []
    elapsed = 0.
    scale = total / sum(s.duration for s in items)
    for item in items:
        start = round(elapsed * scale)
        elapsed += item.duration
        end = round(elapsed * scale)
        if end <= frame:
            left.append(item)
        elif start >= frame:
            right.append(item)
        else:
            a, b = split_segment(item, (frame-start) / scale)
            left.append(a)
            right.append(b)
    return left, right


def split_group(owner, group, shot_id=None):
    point = position(owner, group, shot_id)
    if not point:
        owner.statusBar().showMessage(SPLIT_HINT, 5000)
        return
    index, frame, total = point
    sequence = owner.workspace_engine == 'shot_sequence'
    owner.finish_prompt_reviews()
    if sequence:
        owner.grouped_sequence.ensure_authoring()
        group = owner.segments[index].render_group
        rows = owner.grouped_sequence.data['authoring']
        items = []
        for raw in rows:
            if raw.get('render_group', 0) == group:
                item = Segment.from_dict(raw)
                if raw.get('archiveOriginal'):
                    item._archive_source = tuple(raw['archiveOriginal'])
                items.append(item)
    else:
        owner.store_render_group()
        items = owner.render_groups()[group]
    try:
        left, right = partition(items, frame, total)
    except ValueError as error:
        owner.statusBar().showMessage(str(error), 5000)
        return
    new = max([*owner.render_groups(), *map(int, owner.render_group_options)]) + 1
    for item in right:
        item.render_group = new
    original = owner.render_group_options.setdefault(str(group), {})
    source = original.setdefault('sequenceId', str(uuid4()))
    target = str(uuid4())
    second = copy.deepcopy(original)
    second.update(sequenceId=target, blend='cut', blendLength=0., blendSide='source')
    second.pop('playbackAlignment', None)
    owner.render_group_options[str(new)] = second
    clip = original.get('clip', owner.video_render_cache.get(str(group), {}).get('result', {})) or {}
    trim = int(clip.get('trim_start') or 0)
    for opts, offset, count in ((original, 0, frame), (second, frame, total-frame)):
        opts.pop('authoringOriginal', None)
        opts.update(requestedLength=count/FPS, requestedFrames=count)
        context = opts.get('context')
        if context:
            context.setdefault('directionOptions', {})['requestedLength'] = count/FPS
        if clip.get('path'):
            opts['clip'] = dict(clip, trim_start=trim+offset, duration=count/FPS, explicitTrim=True)
    from .local_sequence_crop import inherit_crop
    settings = owner.shot_sequence_settings
    inherit_crop(settings, source, target)
    for field in ('shot_statuses', 'source_audio', 'shot_transitions'):
        records = settings.get(field, {})
        if source in records:
            records[target] = copy.deepcopy(records[source])
    mix = settings.get('source_audio', {})
    if source in mix:
        mix[target]['offset_frames'] = mix[target].get('offset_frames', 0) - mix[target].pop('in_delta', 0)
        mix[source].pop('out_delta', None)
    settings.setdefault('shot_transitions', {})[source] = dict(blend='cut', overlap=0., side='source')
    if sequence:
        panel = owner.shot_sequence_panel
        panel.pause_for_edit()
        shot = owner.segments[index]
        following = copy.deepcopy(shot)
        following.id, following.render_group = target, new
        following.trim_start = int(shot.trim_start or 0) + frame
        shot.duration, following.duration = frame/FPS, (total-frame)/FPS
        shot.shot_trimmed = following.shot_trimmed = True
        owner.segments.insert(index+1, following)
        rows[:] = [r for r in rows if r.get('render_group', 0) != group]
        for item in left + right:
            raw = item.to_dict()
            if getattr(item, '_archive_source', None):
                raw['archiveOriginal'] = list(item._archive_source)
            rows.append(raw)
        owner.refresh_timeline()
        panel.shots.setCurrentRow(index+1)
    else:
        first = owner.segments.index(items[0])
        owner.segments[first:first+len(items)] = left + right
        owner.video_extensions = len(owner.render_groups()) - 1
        if owner._active_render_group == group:
            from PySide6.QtCore import QSignalBlocker
            with QSignalBlocker(owner.requested_length):
                owner.requested_length.setValue(frame/FPS)
        owner.refresh_timeline(first+len(left))
    owner.mark_dirty()
