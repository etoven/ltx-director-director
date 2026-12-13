"""Full-window, compression-tolerant overlap matching without changing trims."""
import copy
from pathlib import Path

import numpy as np


def media_stamp(path):
    try:
        stat=Path(path).stat()
        return [str(Path(path).resolve()),stat.st_size,stat.st_mtime_ns]
    except OSError:
        return None


def alignment_sources_current(alignment,source,destination,source_group):
    if 'sourceStamp' not in alignment:return True
    if alignment.get('sourceGroup')!=source_group:return False
    for prefix,clip in (('source',source),('destination',destination)):
        digest=alignment.get(prefix+'Digest')
        # Render digests survive archive relocation. For imported clips without
        # one, the file stamp prevents reuse against a replaced source.
        if digest:
            if digest!=clip.get('mediaDigest'):return False
        elif alignment.get(prefix+'Stamp')!=media_stamp(clip.get('path','')):
            return False
        if alignment.get(prefix+'Trim',0)!=int(clip.get('trim_start') or 0):return False
    return True


def frame_descriptor(frame):
    values=np.asarray(frame,dtype=np.float32)
    h,w,c=values.shape
    if h%9==0 and w%16==0:
        values=values.reshape(9,h//9,16,w//16,c).mean(axis=(1,3))
    return values.reshape(-1)


def find_overlap(tail,head,maximum=None,cancel=None):
    """Check complete source-suffix / destination-prefix windows, longest first.

    The incoming In point and the source Out point are fixed. Every frame in
    a candidate window contributes; an interior anchor never implies a trim.
    """
    maximum=min(len(tail),len(head),maximum if maximum is not None else min(len(tail),len(head)))
    if not maximum:return None
    def descriptors(frames):
        if isinstance(frames,np.ndarray) and frames.ndim==2:return frames
        return np.asarray([frame_descriptor(frame) for frame in frames],dtype=np.float32)
    left=descriptors(tail);right=descriptors(head)
    starts=np.abs(left[-maximum:]-right[0]).mean(axis=1)
    ends=np.abs(right[:maximum]-left[-1]).mean(axis=1)
    for length in range(maximum,0,-1):
        if cancel is not None and cancel.is_set():raise InterruptedError('Frame alignment cancelled.')
        if starts[maximum-length]>12 or ends[length-1]>12:continue
        errors=np.abs(left[-length:]-right[:length]).mean(axis=1)
        # Check every frame, including both edges. No discarded outliers and
        # no search for an easier match after skipping the leading frames.
        if errors.mean()<=6 and errors.max()<=12:
            return dict(end=len(left),frames=length,error=float(errors.mean()))
    return None


def alignment_inputs(owner):
    sequence=owner.workspace_engine=='shot_sequence'
    from .shot_sequence import transitions
    shots=owner.segments if sequence else owner.grouped_sequence.project_shots()
    groups=list(owner.render_groups())
    joins=transitions([shot.id for shot in shots],owner.shot_sequence_settings) if sequence else [owner.extension_transition(group) for group in groups[1:]]
    clips=[dict(key=shot.id if sequence else groups[index],path=shot.media_path,
                trim_start=int(shot.trim_start or 0),frames=max(1,round(shot.duration*24)),
                stamp=media_stamp(shot.media_path) if shot.media_path else None)
           for index,shot in enumerate(shots)]
    from PySide6.QtCore import Qt
    selected={item.data(Qt.ItemDataRole.UserRole) for item in
              (owner.shot_sequence_panel.shots.selectedItems() if sequence else owner.timeline.selectedItems())}
    if not sequence:
        selected={segment.render_group for segment in owner.segments if segment.id in selected}
    pairs=[index for index in range(len(clips)-1)
           if clips[index]['key'] in selected and clips[index+1]['key'] in selected]
    return dict(sequence=sequence,project=str(owner.current_project_id),clips=clips,joins=joins,pairs=pairs)


def match_joins(inputs):
    from .shot_sequence import _frames
    from .local_generation import LOCAL_CANCEL
    cancel=LOCAL_CANCEL.get()
    matches=[]
    for index,(source,destination,join) in enumerate(zip(inputs['clips'],inputs['clips'][1:],inputs['joins'])):
        if index not in inputs['pairs']:continue
        if join['blend']=='cut' or not source['stamp'] or not destination['stamp']:continue
        def read(clip):
            return np.asarray([frame_descriptor(frame) for frame in _frames(
                dict(path=clip['path'],trim_start=clip['trim_start'],frames=clip['frames']),
                64,36,cancel,seek=True)],dtype=np.float32)
        # Stream every frame inside the existing In/Out interval into compact
        # descriptors. Keep no full-resolution frame list or truncated sample.
        tail=read(source);head=read(destination)
        match=find_overlap(tail,head,cancel=cancel)
        if match:
            matches.append(dict(index=index,source_end_frame=source['trim_start']+source['frames'],**match))

    return matches


def apply_matches(owner,inputs,matches):
    """Only apply to the same project, order, sources, trims and blend settings."""
    if alignment_inputs(owner)!=inputs:return False
    for match in matches:
        index=match['index'];source=inputs['clips'][index];destination=inputs['clips'][index+1]
        join=inputs['joins'][index]
        if inputs['sequence']:
            transition=copy.deepcopy(join);transition['playback_frames']=match['frames']
            transition['overlap']=2*match['frames']/24
            settings=copy.deepcopy(owner.shot_sequence_settings)
            settings.setdefault('shot_transitions',{})[source['key']]=transition
            owner.shot_sequence_settings=settings
        else:
            before=owner.render_group_options.get(str(source['key']),{}).get('clip',{})
            after=owner.render_group_options.setdefault(str(destination['key']),{})
            after['blendLength']=2*match['frames']/24
            after['playbackAlignment']=dict(frames=match['frames'],source_end_frame=source['trim_start']+source['frames'],
                sourceGroup=source['key'],sourceStamp=source['stamp'],destinationStamp=destination['stamp'],
                sourceTrim=int(before.get('trim_start') or 0),destinationTrim=destination['trim_start'],
                destinationOriginalTrim=after.get('playbackAlignment',{}).get('destinationOriginalTrim',destination['trim_start']),
                sourceDigest=before.get('mediaDigest'),destinationDigest=after.get('clip',{}).get('mediaDigest'),
                blendLength=after['blendLength'],blendSide=join['side'])
    if matches:
        owner.timeline_preview.cancel();owner.grouped_sequence.timeline_active=False
        if inputs['sequence']:
            owner.shot_sequence_panel.refresh()
            owner.update_summary()
        else:
            owner.grouped_sequence.refresh()
            owner.refresh_extension_boxes()
            owner.update_timeline_selection_style(owner.timeline.currentRow())
            owner.position_extension_boxes()
        owner.mark_dirty()
    return True


def start_alignment(studio):
    owner=studio.owner
    if getattr(studio,'aligning',False):return
    inputs=alignment_inputs(owner)
    if not inputs['pairs']:
        message='Select at least two neighboring clips to align. Only selected clips are scanned.'
        studio.align_button.setToolTip(message)
        owner.statusBar().showMessage(message,9000);return
    studio.aligning=True;studio.align_button.setEnabled(False)
    def finished(matches):
        studio.aligning=False;studio.align_button.setEnabled(True)
        applied=apply_matches(owner,inputs,matches)
        message=((f'Aligned {len(matches)} selected joins.' if matches else
            'No reliable matching overlap found; timing unchanged.') if applied else
            'Timeline changed during matching; alignment discarded.')
        studio.align_button.setToolTip(message)
        owner.statusBar().showMessage(message,9000)
    def failed(error):
        studio.aligning=False;studio.align_button.setEnabled(True)
        owner.statusBar().showMessage('Frame alignment failed: '+str(error),9000)
    owner.start_disk_job(match_joins,(inputs,),finished,failed,
                         activity=('Timeline','Align matching clip frames'))
