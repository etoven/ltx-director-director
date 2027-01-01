"""Timeline editing operations shared by input adapters."""
from .blend_timing import FPS
from .timeline_split import split_group


def segment_offset(owner, item):
    starts = {}
    owner.grouped_sequence.display_durations(card_starts=starts)
    group = item.render_group
    segments = owner.render_groups()[group]
    opts = owner.render_group_options.get(str(group), {})
    clip = opts.get('clip', owner.video_render_cache.get(str(group), {}).get('result', {})) or {}
    length = owner.grouped_sequence.clip_length(group, segments, clip)
    local = (owner.ruler.playhead or 0) - starts.get(group, 0)/FPS
    return local * sum(s.duration for s in segments)/length - sum(s.duration for s in segments[:segments.index(item)])


def execute(owner, key, *, audio=False, shots_focused=False):
    """Dispatch a named command using the current selection at invocation time."""
    shots = owner.shot_sequence_panel.shots
    if key in ('delete', 'remove_audio'):
        if audio:
            owner.audio_panel.remove_selected()
        elif shots_focused:
            shots.remove_requested.emit()
        else:
            owner.delete_selected()
        return True
    if audio:
        panel = owner.audio_panel
        clip = panel.current()
        if clip and not panel.linked_clip(clip):
            panel.toggle_strip(clip, key)
        return True
    sequence = owner.workspace_engine == 'shot_sequence'
    row = shots.currentRow() if sequence else owner.timeline.currentRow()
    if not 0 <= row < len(owner.segments):
        if key == 'insert' and not owner.prompt_only_workspace:
            last = owner.segments[-1] if owner.segments else None
            owner.timeline_groups.insert_empty_after(last.render_group if last else 0, last.id if last else None)
        return True
    item = owner.segments[row]
    group = item.render_group
    ident = item.id if sequence else None
    if key == 'insert':
        owner.timeline_groups.insert_empty_after(group, ident)
    elif key == 'group':
        split_group(owner, group, ident)
    elif not owner.linked_group(group):
        if key == 'split':
            if sequence:
                frame = round((shots.playhead - shots.clips[row]['start']) * FPS)
                shots.split_requested.emit(ident, frame)
            else:
                owner.split_timeline_segment(item.id, segment_offset(owner, item))
        elif key == 'crop':
            if sequence and item.media_path:
                from .sequence_crop import open_crop
                open_crop(owner, ident)
            elif item.kind == 'image':
                from .segment_crop import CropDialog
                CropDialog(owner, item).open()
    return True
