"""Portable, queue-time inputs for MiniMax video jobs."""
import copy
import hashlib
import json
from pathlib import Path
from .group_storage import input_dir
import shutil
import tempfile
from .revision_assets import ProjectZip as ZipFile
from .revision_jobs import archive_for
from contextlib import contextmanager

from .models import Segment
from .project_archive import _source_stream, _grouped_media, _reference_records, materialize_source, reference_image_bytes, save_project_archive
from .media import MEDIA_SUFFIXES
from .queue_persistence import clean

_PATHS = {'path', 'audio_path', 'media_path', 'preview_path'}


def job_directory(job_id):
    from .project_paths import job_path
    return job_path(job_id)


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def _map_media(value, translate):
    if isinstance(value, list):
        return [_map_media(item, translate) for item in value]
    if isinstance(value, dict):
        return {key: item if key == 'profile' else
                translate(item) if key in _PATHS and item else _map_media(item, translate)
                for key, item in value.items()}
    return value


def _keyframes(records, outgoing):
    for index, row in enumerate(records):
        if row.get('kind') == 'image':
            role = row.get('role')
            label = role if role in ('start', 'end') else 'image'
            yield f'{index + 1:03d}-{label}', row, 'media_path'
    if outgoing and outgoing.get('kind') == 'image':
        yield 'outgoing-end', outgoing, 'path'


def capture_keyframe_sources(spec, segments):
    """Pin the compressed still bytes while the editor still owns this take."""
    by_id = {segment.id: segment for segment in segments or ()}
    sources = {}
    for label, record, field in _keyframes(spec.get('segments', []), spec.get('outgoing')):
        row = record.get('segment', record)
        segment = by_id.get(row.get('id'))
        if segment is None or segment.media_path != record[field]:
            segment = Segment.from_dict(row) if 'id' in row else Segment(label, record[field], '')
            if archive := record.get('archive_source') or row.get('_archive_source'):
                segment._archive_source = tuple(archive)
        source = _source_stream(segment)
        if isinstance(source, tuple):
            archive, stream = source
            with archive, stream:
                sources[label] = stream.read()
        else:
            with source:
                sources[label] = source.read()
    return sources


def _save_keyframes(root):
    """Publish the H3 image inputs before a render or its dependencies start."""
    from PIL import Image
    from .local_worker import _fit_timeline_image

    records_path = root / 'segments.json'
    records = json.loads(records_path.read_text(encoding='utf-8'))
    spec_path = root / 'job.json'
    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    request = spec['request']
    with ZipFile(root / 'project.ltxd') as archive:
        for label, row, field in _keyframes(records, spec.get('outgoing')):
            path = root / 'keyframes' / (label + '.png')
            path.parent.mkdir(exist_ok=True)
            size = (request['width'], request['height'])
            fl2va = request['profile']['video_variant'] == 'fl2va'
            with archive.open(row[field]) as source, Image.open(source) as image:
                if request['profile']['video_variant'] == 'ref2va':
                    from PIL import ImageOps
                    frame = ImageOps.exif_transpose(image).convert('RGB')
                else:
                    frame = _fit_timeline_image(image.convert('RGB'), size, size if fl2va else None)
                frame.save(path, compress_level=1)
            row['keyframe_file'] = path.relative_to(root).as_posix()
    write_json(records_path, records)
    write_json(spec_path, spec)


def snapshot(directory, spec, project, segments, source, metadata_path, project_name, pinned=None):
    """Publish the input directory only after the project and all inputs are packed."""
    from .revision_jobs import submission, group_only, publish_group
    if isinstance(project, Path):
        from .project_archive import project_segments, read_project
        project = read_project(project)
        segments = project_segments(project, directory.name)
    spec['project_name'] = project_name
    managed = bool(metadata_path and metadata_path.name.endswith('.meta.json') and spec.get('source_group') is not None)
    if managed and source is not None:
        from .revision_assets import project_root
        from .project_archive import project_segments, read_project
        if not project_root(source):
            project = read_project(archive_for(input_dir(source)))
            segments = project_segments(project,directory.name)
    if managed:
        directory = submission(directory,metadata_path,project,segments,spec,source)
        folder = directory.parents[2]
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = input_dir(directory)
    with tempfile.TemporaryDirectory(dir=directory, prefix='.packing-') as work:
        root = Path(work) / 'inputs'
        if source is not None:
            _clone_inputs(input_dir(source), root)
            from .local_generation import apply_ref2va_segment_duration
            replay = json.loads((root / 'job.json').read_text(encoding='utf-8'))
            if managed:
                replay.update({k:spec[k] for k in ('source_group','submission','projectGuid')})
                write_json(root / 'job.json',replay)
            rows = json.loads((root / replay['segments_file']).read_text(encoding='utf-8'))
            resized = apply_ref2va_segment_duration(replay['request'], [Segment.from_dict(row) for row in rows])
            if replay['request'].get('profile', {}).get('video_variant') == 'ref2va':
                write_json(root / 'job.json', replay)
            latent = source / 'starting-latent.safetensors'
            if latent.is_file() and not resized:
                shutil.copyfile(latent, directory / latent.name)
        else:
            try:
                library = json.loads(metadata_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                library = {}
            if not isinstance(library, dict):
                library = {}
            if project_name:
                library['name'] = project_name
            library.pop('videoRenderCache', None)
            root.mkdir()
            # Use the same pinned originals for the project backup and the render.
            pinned_paths = {}
            outgoing_paths = {}
            for label, row, field in _keyframes(spec.get('segments', []), spec.get('outgoing')):
                if pinned is None or label not in pinned:
                    continue
                original = row[field]
                path = Path(work) / (label + Path(original).suffix)
                path.write_bytes(pinned[label])
                source_id = row.get('id') or row.get('segment', {}).get('id')
                if source_id:
                    pinned_paths[(source_id, original)] = str(path)
                elif original:
                    outgoing_paths[original] = str(path)
                if row.get('preview_path') == original:
                    row['preview_path'] = str(path)
                row[field] = str(path)
                row.pop('archive_source', None)
                row.pop('segment', None)
            for segment in segments:
                if path := pinned_paths.get((segment.id, segment.media_path)) or outgoing_paths.get(segment.media_path):
                    if segment.preview_path == segment.media_path:
                        segment.preview_path = path
                    segment.media_path = path
            if managed:
                group = spec['source_group']
                project = group_only(project,group)
                segments = [s for s in segments if int(s.render_group)==group]
                for segment in segments:
                    segment.render_group = 0
                project.update(projectGuid=spec['projectGuid'],submission=spec['submission'])
                library = {k:library[k] for k in ('id','name') if k in library}
            _pack(root, spec, project, segments, library)
        _save_keyframes(root)
        root.rename(target)
    if managed:
        publish_group(directory, folder)


def _clone_inputs(source, target):
    """Replay legacy jobs without bringing their loose media forward."""
    target.mkdir()
    for name in ('project.ltxd', 'job.json', 'segments.json', 'prompt.txt'):
        path = archive_for(source) if name=='project.ltxd' else source / name
        if name in ('job.json','prompt.txt') and (source.parent/name.capitalize()).is_file():
            path = source.parent/name.capitalize()
        shutil.copyfile(path, target / name)
    spec = json.loads((target / 'job.json').read_text(encoding='utf-8'))
    spec['project_file'] = 'project.ltxd'
    spec['request']['prompt_file'] = 'prompt.txt'
    if spec.get('media_in_archive'):
        write_json(target / 'job.json', spec)
        return
    import zlib

    records = json.loads((target / 'segments.json').read_text(encoding='utf-8'))
    with ZipFile(target / 'project.ltxd', 'a') as archive:
        identities = {(entry.file_size, entry.CRC): entry.filename for entry in archive.infolist()}
        resolved = {}

        def member_for(path):
            if path not in resolved:
                media = source / path
                size = media.stat().st_size
                crc = 0
                with media.open('rb') as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        crc = zlib.crc32(block, crc)
                identity = size, crc
                if identity not in identities:
                    member = f'render-inputs/legacy-{size}-{crc:08x}{media.suffix.lower()}'
                    archive.write(media, member)
                    identities[identity] = member
                resolved[path] = identities[identity]
            return resolved[path]

        write_json(target / 'segments.json', _map_media(records, member_for))
        spec['media_in_archive'] = True
        write_json(target / 'job.json', _map_media(spec, member_for))



def _pack(root, spec, project, segments, library):
    from .local_generation import resolve_video_seed

    project.pop('videoRenderCache', None)
    if project.get('library'):
        project['library'].pop('videoRenderCache', None)
    # Keep the standard project archive as the only permanent source of media.
    reference_paths = [(ref, ref.get('path'), ref.get('audio_path'), ref.get('image'))
                       for ref in _reference_records(project)]
    archive_path = root / 'project.ltxd'
    save_project_archive(archive_path, project, segments, library_record=library)
    members = {}
    for frame, segment in zip(project['frames'], segments):
        for path, field in ((segment.media_path, 'archiveSource'), (segment.preview_path, 'archivePreview')):
            if path and frame.get(field):
                members.setdefault(path, frame[field])
    for record, key in _grouped_media(project):
        members.setdefault(record[key], record['groupArchive_' + key])
    for ref, path, audio, image in reference_paths:
        for source, field in ((path, 'archiveMedia' if ref.get('kind', 'image') != 'image' else 'archiveImage'),
                              (audio, 'archiveAudio'), (image, 'archiveImage')):
            if source and ref.get(field):
                members.setdefault(source, ref[field])

    request = spec['request']
    request['seed'] = resolve_video_seed(request.get('seed', -1))
    (root / 'prompt.txt').write_text(request.pop('prompt'), encoding='utf-8')
    request['prompt_file'] = 'prompt.txt'
    records = spec.pop('segments', [])
    with ZipFile(archive_path, 'a') as archive:
        def member_for(path):
            if path in members:
                return members[path]
            source = Path(path)
            if not source.is_file():
                return ''
            member = f'render-inputs/{len(members):04d}{source.suffix.lower()}'
            archive.write(source, member)
            members[path] = member
            return member

        def resolve_segment(row, source):
            path = row.get('media_path')
            if source and path not in members:
                segment = Segment.from_dict(row)
                segment._archive_source = tuple(source)
                row['media_path'] = materialize_source(segment)

        for row in records:
            resolve_segment(row, row.pop('_archive_source', None))
        outgoing = spec.get('outgoing')
        if outgoing and outgoing.get('archive_source'):
            row = outgoing.pop('segment')
            resolve_segment(row, outgoing.pop('archive_source'))
            outgoing['path'] = row['media_path']
        for ref in spec.get('references', []):
            image = ref.pop('image', '')
            if ref.get('kind', 'image') == 'image' and ref.get('path') not in members and image.startswith('data:image/'):
                if image not in members:
                    mime, data = reference_image_bytes({**ref, 'image': image})
                    member = f'render-inputs/{len(members):04d}{MEDIA_SUFFIXES.get(mime, ".png")}'
                    archive.writestr(member, data)
                    members[image] = member
                ref['path'] = image
        write_json(root / 'segments.json', _map_media(records, member_for))
        spec['segments_file'] = 'segments.json'
        spec['project_file'] = 'project.ltxd'
        spec['media_in_archive'] = True
        write_json(root / 'job.json', _map_media(spec, member_for))


def load_inputs(directory):
    root = input_dir(directory)
    manifest = directory / 'Job.json'
    spec = json.loads((manifest if manifest.exists() else root / 'job.json').read_text(encoding='utf-8'))
    spec['segments'] = json.loads((root / spec.pop('segments_file')).read_text(encoding='utf-8'))
    request = spec['request']
    prompt = root / request.pop('prompt_file')
    request['prompt'] = (directory/'Prompt.txt' if (directory/'Prompt.txt').exists() else prompt).read_text(encoding='utf-8')
    return spec


def _archive_track_audio(archive_path, tracks):
    """Reuse matching project originals and add changed sources in one atomic copy."""
    if not tracks:
        return
    from .project_archive import MANIFEST
    with ZipFile(archive_path) as archive:
        members = set(archive.namelist())
        payload = json.loads(archive.read(MANIFEST))
        audio = payload.get('conditioningAudio', {}).get('clips', [])
        originals = {c['mediaDigest']: c['archiveSource'] for c in audio
                     if c.get('mediaDigest') and c.get('archiveSource') in members}
    resolved = {}
    additions = {}
    for track in tracks:
        path = Path(track['path'])
        if path not in resolved:
            digest = hashlib.sha256()
            with path.open('rb') as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    digest.update(chunk)
            key = digest.hexdigest()
            member = originals.get(key, 'render-inputs/audio-' + key + path.suffix.lower())
            resolved[path] = member
            if member not in members:
                additions[member] = path
        track['path'] = resolved[path]
    if additions:
        with tempfile.TemporaryDirectory(dir=archive_path.parent, prefix='.audio-') as work:
            replacement = Path(work) / archive_path.name
            shutil.copyfile(archive_path, replacement)
            with ZipFile(replacement, 'a') as archive:
                for member, path in additions.items():
                    archive.write(path, member)
            replacement.replace(archive_path)


def _archive_predecessor(archive_path, predecessor):
    prefix = 'render-inputs/predecessor-'
    with ZipFile(archive_path) as archive:
        entries = [name for name in archive.namelist() if name.startswith(prefix)]
    if not predecessor or not Path(predecessor).is_file():
        return entries[-1] if entries else ''
    digest = hashlib.sha256()
    with Path(predecessor).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    member = prefix + digest.hexdigest() + Path(predecessor).suffix.lower()
    if member in entries:
        return member
    # Commit a dependent input atomically so a failed copy leaves a valid LTXD.
    with tempfile.TemporaryDirectory(dir=archive_path.parent, prefix='.dependency-') as work:
        replacement = Path(work) / archive_path.name
        shutil.copyfile(archive_path, replacement)
        with ZipFile(replacement, 'a') as archive:
            archive.write(predecessor, member)
        replacement.replace(archive_path)
    return member


@contextmanager
def render_inputs(directory, profile, predecessor, cancel, *, resolve_edges=None):
    from .blend_conditioning import append_incoming, append_outgoing
    from .local_conditioning import video_references

    spec = load_inputs(directory)
    archive_path = archive_for(input_dir(directory))
    continuation = spec.get('continuation')
    edges = resolve_edges(spec) if resolve_edges else NotImplemented
    live = edges[0] if edges is not NotImplemented else NotImplemented
    refresh_outgoing = edges is not NotImplemented and spec['request']['profile']['video_variant'] == 'ref2va'
    if refresh_outgoing:
        # Discard the archived edge before mapping archive members. A cleared
        # neighbor is meaningful, and the live edge uses a filesystem path.
        spec['outgoing'] = None
    tracks = spec['request'].pop('_track_audio', [])
    _archive_track_audio(archive_path, tracks)
    if live is not NotImplemented:
        spec['continuation'] = None
        continuation = live
    if continuation and not continuation.get('path'):
        if cancel.is_set():
            raise InterruptedError('Video render cancelled.')
        dependency = _archive_predecessor(archive_path, predecessor)
    elif live is not NotImplemented and live:
        if not Path(live['path']).is_file():
            raise FileNotFoundError('The current blend source is unavailable.')
        dependency = _archive_predecessor(archive_path, live['path'])
    else:
        dependency = ''
    if archive_path.name=='Group.LTXD' and (tracks or dependency):
        from .revision_assets import compact, project_root
        compact(archive_path,project_root(archive_path))
    with tempfile.TemporaryDirectory(prefix='director-render-media-') as work, ZipFile(archive_path) as archive:
        scratch = Path(work)
        archived = {}
        def extract(member):
            info = archive.getinfo(member)
            path = scratch / f'{info.CRC:08x}-{info.file_size}' / Path(member).name
            if not path.is_file():
                path.parent.mkdir(exist_ok=True)
                with archive.open(info) as source, path.open('wb') as output:
                    shutil.copyfileobj(source, output)
            archived[str(path)] = f'{archive_path.relative_to(directory).as_posix()}#{member}'
            return str(path)

        keyframes = {}
        for label, row, field in _keyframes(spec['segments'], spec.get('outgoing')):
            if file := row.get('keyframe_file'):
                path = input_dir(directory) / file
                if path.resolve().parent != (input_dir(directory)/'keyframes').resolve() or not path.is_file():
                    raise FileNotFoundError(f'Queued keyframe is missing: {file}')
                keyframes[label] = str(path)
                row[field] = ''
        if spec.get('media_in_archive'):
            spec = _map_media(spec, extract)
        else:
            # Previously queued jobs retain their resolved paths.
            spec = _map_media(spec, lambda path: str(input_dir(directory) / path))
        for label, row, field in _keyframes(spec['segments'], spec.get('outgoing')):
            if label in keyframes:
                row[field] = keyframes[label]
        request = spec['request']
        from .local_generation import queued_video_profile,video_request_frames
        request['profile'] = queued_video_profile(profile, request.get('profile', {}))
        records = [Segment.from_dict(row) for row in spec['segments']]
        from .local_generation import apply_ref2va_segment_duration
        apply_ref2va_segment_duration(request, records)
        request['frame_count']=video_request_frames(request)
        duration = request['duration']
        variant = request['profile']['video_variant']
        conditioning = video_references(records, [], duration)
        continuation = spec.get('continuation') if live is NotImplemented else live
        if continuation and variant == 'ref2va':
            from .blend_conditioning import accepts_incoming_tail
            if (continuation.get('blend') == 'cut' or (continuation.get('overlap') or 0) <= 0
                    or (records and not accepts_incoming_tail(records))):
                continuation = None
        if continuation:
            path = continuation.get('path')
            length = continuation['duration']
            trim = continuation['trim_start']
            if dependency:
                path = extract(dependency)
                if live is NotImplemented:
                    length, trim = (length if variant == 'ref2va' else None), 0
            if not path:
                raise FileNotFoundError('The queued blend source is missing.')
            append_incoming(conditioning, path, length, continuation['overlap'], variant, trim, continuation['side'], continuation.get('video_crop'))
        outgoing = edges[1] if refresh_outgoing else spec.get('outgoing')
        append_outgoing(conditioning, outgoing, duration, variant)
        if refresh_outgoing and outgoing and outgoing.get('kind') == 'image':
            for ref in conditioning:
                if ref.get('boundary') == 'outgoing' and ref.get('kind') == 'image':
                    from PIL import Image, ImageOps
                    target = input_dir(directory)/'keyframes/live-outgoing-end.png'
                    target.parent.mkdir(exist_ok=True)
                    with Image.open(ref['path']) as image:
                        ImageOps.exif_transpose(image).convert('RGB').save(target, compress_level=1)
                    ref['path'] = str(target)
        if variant == 'ref2va':
            from .local_blend_clip import prepare_blend_clips
            from .local_conditioning import ref2va_submission_grid
            conditioning = prepare_blend_clips(conditioning, input_dir(directory), cancel)
            conditioning.extend(dict(track, path=extract(track['path'])) for track in tracks)
            conditioning = ref2va_submission_grid(conditioning, duration, request['frame_count'])
        request.update(conditioning=conditioning, references=spec.get('references', []), job_dir=str(directory))
        manifest = {key: value for key, value in request.items() if key not in {'prompt', 'job_dir'}}
        manifest.update(prompt_file='Prompt.txt' if (directory/'Prompt.txt').exists() else 'inputs/prompt.txt', segments_file=input_dir(directory).name+'/segments.json',
                        project_file=archive_path.relative_to(directory).as_posix(), starting_latent_file='starting-latent.safetensors',
                        conditioning_frames='Conditioning')
        manifest = _map_media(manifest, lambda path: archived[path] if path in archived
                              else Path(path).relative_to(directory).as_posix())
        write_json(directory / 'render.json', clean(manifest))
        yield request, records, scratch if spec.get('media_in_archive') else directory


def store_remote_artifacts(directory, result):
    import re
    from zipfile import ZipFile, ZIP_STORED

    result = dict(result)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    for key, name in (('starting_latent', 'starting-latent.safetensors'), ('path', 'video.mp4')):
        if result.get(key):
            source = Path(result[key])
            target = directory / name
            temporary = target.with_suffix('.tmp')
            if source != target:
                if source.parent.parent == directory/'Remote':
                    source.replace(target)
                else:
                    shutil.copyfile(source, temporary)
                    temporary.replace(target)
            result[key] = str(target)
    if archive := result.pop('conditioning_archive', None):
        with tempfile.TemporaryDirectory(dir=directory, prefix='.frames-') as work:
            frames = Path(work) / 'Conditioning'
            frames.mkdir()
            with ZipFile(archive) as bundle:
                for member in bundle.infolist():
                    valid_name = member.filename == 'index.json' or re.fullmatch(r'[0-9]{3,}/[0-9]{4,}\.png', member.filename)
                    if not valid_name or member.compress_type != ZIP_STORED:
                        raise ValueError('Unexpected file in the render conditioning archive.')
                    target = frames / member.filename
                    target.parent.mkdir(exist_ok=True)
                    with bundle.open(member) as source, target.open('wb') as output:
                        shutil.copyfileobj(source, output)
            target = directory / frames.name
            shutil.rmtree(target, ignore_errors=True)
            frames.rename(target)
            if Path(archive).parent.parent == directory/'Remote':
                Path(archive).unlink(missing_ok=True)
    return result


def reuse_video_artifacts(directory, result):
    from .render_cache import file_identity

    video = Path(result['path'])
    source = video.parent.parent if video.parent.name == 'Outputs' else video.parent
    for name in ('video.mp4', 'starting-latent.safetensors'):
        temporary = directory / (name + '.tmp')
        shutil.copyfile(video if name=='video.mp4' else source / name, temporary)
        temporary.replace(directory / name)
    with tempfile.TemporaryDirectory(dir=directory, prefix='.frames-') as work:
        frames = Path(work) / 'Conditioning'
        shutil.copytree(source / frames.name if (source / frames.name).is_dir() else source/'conditioning-frames', frames)
        target = directory / frames.name
        shutil.rmtree(target, ignore_errors=True)
        frames.rename(target)
    path = str(directory / 'video.mp4')
    record = result['_cache_record']
    stored = {**record['result'], 'path': path}
    if stored.get('starting_latent'):
        stored['starting_latent'] = str(directory / 'starting-latent.safetensors')
    return {**result, **stored, '_cache_record': {**record, 'identity': file_identity(path), 'result': stored}}
