"""Read-only conditioning snapshots. Keep worker events independent of Qt and media paths."""
import json
from contextlib import contextmanager
from pathlib import Path
from .blend_timing import FPS


def track(ref, kind, length, variant, frames):
    edge = ref.get('boundary', '')
    first = round(ref.get('timeline_time', (frames-1)/FPS if ref.get('role') == 'end' else 0)*FPS)
    if edge == 'outgoing' and variant == 'fl2va' and kind == 'video':
        first = max(0, frames-length)
    source = ref.get('source_frame', round(ref.get('start', 0)*FPS))
    role = edge or (ref.get('role', '') if kind == 'image' else '')
    name = ref.get('name') or kind.title()
    extra = {}
    if kind == 'video' and ref.get('video_crop'):
        extra['video_crop'] = ref['video_crop']
    if 'regeneration' in ref:
        extra.update(audio_lane=ref['lane'], regeneration=ref['regeneration'])
    return dict(**extra, kind=kind, first=first, count=length, source=source, role=role,
                name=str(name)[:96], segment=ref.get('track_id', ref.get('timeline_index')))


def snapshot(request, variant, frames, rows, phase):
    if variant == 'ref2va' and request.get('width') and request.get('height'):
        for row in rows:
            if row['kind'] != 'audio':
                row['project_size'] = (int(request['width']), int(request['height']))
    return dict(phase=phase, frames=frames, variant=variant, rows=rows,
                retained=round(request['duration']*FPS) if variant == 'ref2va' else frames)


def preview_size(row, limit):
    width, height = row.get('project_size', (16,9))
    scale = limit/max(width,height)
    return max(1,round(width*scale)), max(1,round(height*scale))


def preview(kind, media):
    """Bounded previews of already loaded CPU inputs. Never transfer latent tensors."""
    if kind == 'audio':
        import numpy as np
        if hasattr(media, 'numpy'):
            media = media.numpy()
        if not isinstance(media, np.ndarray) or not media.size:
            return {}
        samples = media.reshape(-1, media.shape[-1])
        bins = min(128, samples.shape[-1])
        stride = samples.shape[-1] // bins
        peaks = np.abs(samples[:, :bins*stride]).reshape(-1, bins, stride).max(axis=(0,2))
        return {'peaks': (peaks * (100/max(.001, float(peaks.max())))).astype(int).tolist()}
    from base64 import b64encode
    from io import BytesIO
    if not hasattr(media, 'resize'):
        return {}
    from PIL import ImageOps
    buffer = BytesIO()
    ImageOps.contain(media, (96,96)).convert('RGB').save(buffer, 'JPEG', quality=72)
    return {'thumb': b64encode(buffer.getvalue()).decode('ascii')}


def video_preview(values, edge):
    if not edge or not hasattr(values[0], 'resize'):
        return preview('video', values[0])
    strip = [preview('video', image)['thumb'] for image in values]
    return dict(strip=strip, thumb=strip[-1 if edge == 'outgoing' else 0])


@contextmanager
def planned_source(directory, source):
    """Resolve the captured neighbour only when the live resolver has no path."""
    from tempfile import TemporaryDirectory
    from .revision_assets import ProjectZip as ZipFile
    from .revision_jobs import archive_for
    from shutil import copyfileobj
    if not source or not source.get('path') or Path(source['path']).is_absolute():
        yield source
        return
    with ZipFile(archive_for(directory/'inputs')) as archive, TemporaryDirectory() as tmp:
        member = source['path']
        path = Path(tmp)/('clip'+Path(member).suffix)
        with archive.open(member) as src, path.open('wb') as dest:
            copyfileobj(src,dest)
        yield dict(source,path=str(path))


def capture_visual_slots(anchor, placements, spans, cache):
    """Record only the final masked video slots. Do not retain worker tensors."""
    from base64 import b64encode
    from io import BytesIO
    from itertools import accumulate, cycle, islice
    from PIL import Image
    import torch
    from .local_previews import latent_rgb

    owners = {int(target):id(ref) for lane,ref,pairs in placements if lane=='video'
              for target,_ in pairs}
    if not owners:
        return
    slots = sorted(owners)
    indices = torch.tensor(slots, device=anchor.device, dtype=torch.long)
    pixels = latent_rgb(anchor.detach().index_select(2,indices))
    ends = list(accumulate(islice(cycle(spans),slots[-1]+1)))
    for slot, frame in zip(slots,pixels):
        buffer = BytesIO()
        Image.fromarray(frame).save(buffer,'PNG',compress_level=1)
        first = ends[slot-1] if slot else 0
        cache.setdefault(('latent',owners[slot]),[]).append(
            (int(slot),int(first),int(ends[slot]),b64encode(buffer.getvalue()).decode('ascii')))


def capture_image_anchors(anchors, pairs, height, width, ref, cache):
    """Preview separate image rows without treating them as decoded video slots."""
    from base64 import b64encode
    from io import BytesIO
    from PIL import Image
    from diffsynth.pipelines.minimax_h3_audio_video import unpatchify_video
    from .local_previews import latent_rgb

    samples = []
    for frame, index in pairs:
        latent = unpatchify_video(anchors[index], 1, height, width)
        buffer = BytesIO()
        Image.fromarray(latent_rgb(latent)[0]).save(buffer, 'PNG', compress_level=1)
        samples.append((index, frame, frame+1, b64encode(buffer.getvalue()).decode('ascii')))
    cache['latent', id(ref)] = samples


def worker_tracks(request, variant, frames, images, videos, audio, placements=None, cache=None, partial=False):
    from .local_conditioning import keep_uncovered_images
    rows = []
    slots = {(lane, id(ref)): indices for lane, ref, indices in placements or ()}
    if cache is None:
        cache = {}

    def add(ref, kind, count, media):
        row = track(ref, kind, count, variant, frames)
        lane = 'audio' if kind == 'audio' else 'video'
        if placements is not None and variant == 'ref2va':
            if lane == 'video' and ('image', id(ref)) in slots:
                lane = 'image'
                row['image_anchors'] = True
            indices = slots.get((lane, id(ref)))
            if indices:
                start, end = indices[0], indices[-1]
                if lane == 'video':
                    start, end = start[0], end[0]
                elif lane == 'image':
                    start, end = start[1], end[1]
                row['slots'] = f'{lane[0].upper()}{start}–{end}'
            elif not partial or indices is not None:
                return
            else:
                row['pending'] = True
        key = (kind, id(ref))
        if key not in cache and len(cache) < 32:
            try:
                cache[key] = (video_preview(media, ref.get('boundary')) if kind == 'video'
                              else preview(kind, media))
            except (ValueError, OSError, TypeError, RuntimeError):
                cache[key] = {}
        samples = cache.get(('latent',id(ref))) if lane != 'audio' else None
        if samples and placements is not None:
            row['latent_samples'] = samples
        else:
            row.update(cache.get(key, {}))
        rows.append(row)
    for ref, image in keep_uncovered_images(images, videos):
        add(ref, 'image', 1, image)
    for ref, values in videos:
        add(ref, 'video', len(values), values)
    for ref, samples, rate in audio:
        add(ref, 'audio', max(1, round(samples.shape[-1]*FPS/rate)), samples)
    return snapshot(request, variant, frames, rows, 'Encoded' if placements is not None else 'Loaded')


def inspect_inputs(job_id, spec, timeline, group, parents, terminal, running=False, paused=False):
    """Runs on the disk pool. Never stage a render or modify its bundle."""
    from .video_job_bundle import job_directory, load_inputs, _keyframes
    from .local_generation import apply_ref2va_segment_duration
    from .local_conditioning import video_references
    from .models import Segment
    from .render_groups import queued_timeline_inputs
    from .blend_conditioning import append_incoming, append_outgoing
    directory = job_directory(job_id)
    manifest = directory/'render.json'
    if terminal or (running and manifest.is_file()):
        request = json.loads(manifest.read_text(encoding='utf-8'))
        refs = request.get('conditioning', [])
        phase = 'Submitted'
    else:
        if not spec.get('request'):
            try:
                spec = load_inputs(directory)
            except (OSError, ValueError, KeyError):
                if not paused or not manifest.is_file():
                    raise
                last = inspect_inputs(job_id, spec, None, group, parents, True)
                last['phase'] = 'Last submission'
                return last
        request = spec['request']
        from .group_storage import input_dir
        stills = {row.get('id'):f'{input_dir(directory).name}/keyframes/{label}.png'
                  for label,row,_ in _keyframes(spec['segments'], None) if row.get('id')}
        records = [Segment.from_dict(row) for row in spec['segments']]
        apply_ref2va_segment_duration(request, records)
        duration = request['duration']
        refs = video_references(records, [], duration)
        incoming, outgoing = spec.get('continuation'), spec.get('outgoing')
        if timeline and timeline.get('project') and timeline['project'].is_file():
            from .project_archive import read_project, project_segments
            project = timeline['project']
            payload = read_project(project)
            options = payload.get('renderGroupOptions', {})
            try:
                library = json.loads(project.with_suffix('.meta.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                library = payload.get('library') or {}
            for key, entry in library.get('groupAttachments', {}).items():
                option = options.setdefault(key, {})
                if 'clip' in entry and entry.get('revision',0) >= option.get('attachmentRevision',0):
                    option.update(clip=entry['clip'],attachmentRevision=entry.get('revision',0))
            timeline = dict(shotSequence=payload.get('shotSequence', {}), conditioningAudio=payload.get('conditioningAudio', {}), segments=project_segments(payload, job_id), renderGroupOptions=options,
                            groupedSequence=payload.get('groupedSequence'), workspaceDefinition=payload.get('workspaceDefinition'))
        if timeline and timeline.get('segments'):
            timeline.setdefault('shotSequenceMode', (timeline.get('workspaceDefinition') or {}).get('engine') == 'shot_sequence')
            try:
                _, _, incoming, outgoing, _ = queued_timeline_inputs(timeline, group, request, parents)
            except (ValueError, OSError, KeyError):
                # A missing neighbour must not suppress the queued group's own strips.
                incoming, outgoing = spec.get('continuation'), spec.get('outgoing')
        variant = request['profile']['video_variant']
        from contextlib import suppress
        from zipfile import BadZipFile
        for edge, source in (('incoming',incoming),('outgoing',outgoing)):
            if not source or not source.get('path'):
                continue
            with suppress(OSError, ValueError, KeyError, BadZipFile), planned_source(directory,source) as clip:
                if edge == 'incoming':
                    append_incoming(refs, clip['path'], clip['duration'], clip['overlap'],
                                    variant, clip.get('trim_start',0), clip['side'], clip.get('video_crop'))
                else:
                    append_outgoing(refs, clip, duration, variant)
                for ref in refs:
                    if ref.get('boundary') == edge and ref.get('path') == clip['path']:
                        ref['preview_source'] = source['path']
        for track_input in request.pop('_track_audio', []):
            refs.append(dict(track_input, preview_source=track_input['path'], boundary=''))
        phase = 'Planned'
    data = describe(request, refs, phase)
    if phase == 'Planned':
        data['media'] = [(stills[r.id], 'image', '', i, 0, 0, False)
                         for i,r in enumerate(records) if r.id in stills]
        data['media'].extend((r['preview_source'],r['kind'],r['boundary'],r.get('track_id', r.get('timeline_index')),
                              r.get('start',0),r.get('duration',0),bool(r.get('audio_path')))
                             for r in refs if r.get('preview_source'))
    else:
        data['media'] = [(r.get('path',''),r.get('kind','image'),r.get('boundary',''),
                          r.get('track_id', r.get('timeline_index')),r.get('start',0),r.get('duration',0),
                          r.get('embedded_audio',False)) for r in refs]
    return data


def initial_plan(segments, group, mode):
    from .local_conditioning import video_references
    items = [s for s in segments if s.render_group == group]
    duration = sum(s.duration for s in items)
    if not duration or mode not in ('ref2va','fl2va'):
        return None
    request = dict(duration=duration,profile=dict(video_variant=mode))
    return describe(request, video_references(items, [], duration), 'Planned')


def describe(request, refs, phase):
    from .local_generation import video_request_frames
    from .local_conditioning import (ref2va_submission_grid, align_conditioning_timeline,
                                     render_conditioning_inputs)
    variant = request['profile']['video_variant']
    frames = video_request_frames(request)
    align = ref2va_submission_grid if variant == 'ref2va' else align_conditioning_timeline
    refs = align(refs, request['duration'], frame_count=frames)
    rows = []
    for ref in render_conditioning_inputs(refs, [], variant):
        kind = ref.get('kind', 'image')
        count = 1 if kind == 'image' else round(ref.get('duration', 0)*FPS)
        if count <= 0:
            continue
        rows.append(track(ref, kind, count, variant, frames))
        if kind == 'video' and variant == 'ref2va' and (ref.get('audio_path') or ref.get('embedded_audio')):
            rows.append(track(ref, 'audio', count, variant, frames))
    windows = [(r['first'], r['first']+r['count']) for r in rows
               if r['kind']=='video' and r['role'] in ('incoming','outgoing')]
    rows = [r for r in rows if r['kind']!='image' or not any(a<=r['first']<b for a,b in windows)]
    return snapshot(request, variant, frames, rows, phase)


def submitted_previews(job_id, media, rows, planned=False):
    """Read small previews from the job's own saved inputs on the disk pool."""
    from .video_job_bundle import job_directory
    from .local_worker import read_reference_audio
    from PIL import Image
    from .local_worker import read_reference_video
    from zipfile import BadZipFile
    root = job_directory(job_id).resolve()
    result = [dict(r) for r in rows]
    for rel, kind, edge, index, start, duration, embedded in media:
        if not rel:
            continue
        path = (root/rel).resolve()
        if path.is_relative_to(root) and path.is_file():
            rel = str(path)
        elif kind == 'audio' and rel.startswith(('Group.LTXD#render-inputs/audio-', 'Group.LTXD#audio/', 'inputs/project.ltxd#render-inputs/audio-', 'inputs/project.ltxd#audio/')):
            rel = rel.split('#', 1)[1]
        elif not planned:
            continue
        try:
            with planned_source(root,dict(path=rel)) as source:
                path = source['path']
                for row in result:
                    if row['segment'] != index or (edge and row['role'] != edge):
                        continue
                    if row['kind'] == 'audio' and (kind == 'audio' or embedded):
                        samples, _ = read_reference_audio(path, start=start, duration=duration)
                        row.update(preview('audio', samples))
                    elif row['kind'] == kind == 'image':
                        with Image.open(path) as image:
                            if row.get('project_size'):
                                from .local_conditioning import ref2va_conditioning_pixels
                                image = ref2va_conditioning_pixels(image,tuple(row['project_size']))
                            row.update(preview(kind,image))
                    elif row['kind'] == kind == 'video':
                        width, height = preview_size(row,192)
                        frames = read_reference_video(path, start=start, duration=duration if edge else 1/FPS,
                                                      width=width,height=height,frame_locked=True,fill_tail=False,
                                                      video_crop=row.get('video_crop'), crop_matte=bool(edge and row.get('project_size')))
                        if frames:
                            row.update(video_preview(frames,edge))
        except (OSError, ValueError, RuntimeError, KeyError, BadZipFile):
            continue
    return result
