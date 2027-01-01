"""Detect abrupt edits on the same source frames used for sequence playback."""
import copy
from uuid import uuid4

import numpy as np

from .shot_sequence import FPS, _frames, independent_transitions
from .project_archive import materialize_source
from .task_progress import report_progress


def detect_cuts(shot, crop=None):
    total = round(shot.duration * FPS)
    clip = dict(path=str(materialize_source(shot)), trim_start=int(shot.trim_start or 0), frames=total, video_crop=crop)
    previous = older = None
    scores = [0.]
    flashes = set()
    for i, pixels in enumerate(_frames(clip, 96, 54, None, seek=True, fill_sample=True)):
        image = pixels.astype(np.float32)
        if previous is not None:
            change = np.abs(image - previous).mean()
            scores.append(float(change))
            # Ignore a flash or a single corrupt frame that immediately reverts.
            if older is not None and change > 18 and np.abs(image - older).mean() < change * .35:
                flashes.update((i-1, i))
        older, previous = previous, image
        if i % FPS == 0:
            report_progress(100*i/total, 'Detecting shots')
    cuts = []
    for i, score in enumerate(scores):
        if score < 19 or i in flashes:
            continue
        nearby = scores[max(0,i-6):i] + scores[i+1:i+7]
        if score < 3 * np.median(nearby) + 8:
            continue
        if cuts and i-cuts[-1] < 3:
            if score > scores[cuts[-1]]:
                cuts[-1] = i
        else:
            cuts.append(i)
    return cuts


def split_groups(panel, index, cuts):
    owner = panel.owner
    shots = panel.sequence_shots
    source = shots[index]
    bounds = [0, *cuts, round(source.duration * FPS)]
    opts = independent_transitions([s.id for s in shots], owner.shot_sequence_settings)
    joins = opts['shot_transitions']
    outgoing = joins[source.id]
    statuses = opts.get('shot_statuses', {})
    mixes = copy.deepcopy(opts.get('source_audio', {}))
    original_mix = mixes.get(source.id, {})
    pieces = []
    # In grouped projects from_sequence assigns fresh groups and copies the
    # original authoring rows. Standalone sequences need their own IDs now.
    standalone = not owner.grouped_sequence.data.get('authoring')
    shared = any(s is not source and s.render_group == source.render_group for s in shots)
    next_group = max([s.render_group for s in shots] + [int(k) for k in owner.render_group_options] + [0])+1
    for n, (start, end) in enumerate(zip(bounds, bounds[1:])):
        part = copy.deepcopy(source)
        if n:
            from .local_sequence_crop import inherit_crop
            part.id = str(uuid4())
            inherit_crop(opts, source.id, part.id)
        if standalone and (n or shared):
            part.render_group = next_group
            next_group += 1
        part.name = f'{source.name} · Shot {n+1}'
        part.trim_start = int(source.trim_start or 0)+start
        part.duration = (end-start)/FPS
        part.shot_trimmed = True
        joins[part.id] = outgoing if end == bounds[-1] else dict(blend='cut', overlap=0., side='source')
        if source.id in statuses:
            statuses[part.id] = statuses[source.id]
        if original_mix:
            mix = dict(original_mix)
            if n:
                mix['offset_frames'] = mix.get('offset_frames',0)-mix.pop('in_delta',0)
            if end != bounds[-1]:
                mix.pop('out_delta',None)
            mixes[part.id] = mix
        pieces.append(part)
    panel.pause_for_edit()
    shots[index:index+1] = pieces
    owner.shot_sequence_settings = dict(opts, source_audio=mixes)
    owner.refresh_timeline()
    panel.shots.setCurrentRow(index)
    owner.mark_dirty()


def scan(panel, ident):
    owner = panel.owner
    def current():
        if owner.workspace_engine == 'shot_sequence':
            return next((s for s in panel.sequence_shots if s.id == ident), None)
    shot = current()
    if not shot or owner.linked_group(shot.render_group):
        return
    key = (owner.current_project_id, owner.workspace_revision, ident)
    if key in panel.shot_scans:
        return
    panel.shot_scans.add(key)
    from .local_sequence_crop import crop_for
    crop = crop_for(owner.shot_sequence_settings, ident)
    snapshot = copy.deepcopy(shot)
    def valid():
        return (key[:2] == (owner.current_project_id, owner.workspace_revision)
                and crop == crop_for(owner.shot_sequence_settings, ident) and current() is shot and not owner.linked_group(shot.render_group)
                and all(getattr(shot,k,None) == getattr(snapshot,k,None) for k in
                        ('media_path','trim_start','duration','_archive_source','_media_digest')))
    def done(cuts):
        panel.shot_scans.discard(key)
        if not valid():
            return
        index = panel.sequence_shots.index(shot)
        clips = panel.shots.clips
        left = round(clips[index]['overlap']*FPS)
        right = round(clips[index+1]['overlap']*FPS) if index+1<len(clips) else 0
        usable = [i for i in cuts if left <= i <= round(shot.duration*FPS)-right]
        if usable:
            split_groups(panel,index,usable)
            message = f'Created {len(usable)+1} shot groups.'
        else:
            message = 'No shot cuts detected outside existing blends.'
        owner.statusBar().showMessage(message, 6500)
    def failed(message):
        panel.shot_scans.discard(key)
        if valid():
            owner.statusBar().showMessage(f'Shot detection failed · {message}', 10000)
    owner.start_disk_job(detect_cuts, (snapshot, crop), done, failed, activity=('Detecting shots', shot.name))
