"""Portable, queue-time inputs for MiniMax video jobs."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
from io import BytesIO

from .models import Segment
from .project_archive import localize_project_media, materialize_source, reference_image_bytes, save_project_archive
from .media import MEDIA_SUFFIXES, store_project_media, store_project_media_stream
from .queue_persistence import clean

_PATHS = {'path', 'audio_path', 'media_path', 'preview_path'}


def job_directory(job_id):
    from .local_generation import data_root

    return data_root() / 'jobs' / job_id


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


def snapshot(directory, spec, project, segments, source, metadata_path, project_name):
    """Publish the input directory only after the project and all inputs are packed."""
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = directory / 'inputs'
    with tempfile.TemporaryDirectory(dir=directory, prefix='.packing-') as work:
        root = Path(work) / 'inputs'
        if source is not None:
            shutil.copytree(source / 'inputs', root)
            latent = source / 'starting-latent.safetensors'
            if latent.is_file():
                shutil.copyfile(latent, directory / latent.name)
        else:
            if isinstance(project, Path):
                from .project_archive import project_segments, read_project

                project = read_project(project)
                segments = project_segments(project, directory.name)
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
            _pack(root, spec, project, segments, library)
        root.rename(target)


def _pack(root, spec, project, segments, library):
    from .local_generation import resolve_video_seed

    project.pop('videoRenderCache', None)
    if project.get('library'):
        project['library'].pop('videoRenderCache', None)
    media = root / 'media'
    paths = localize_project_media(project, media, segments)

    def copy_media(path):
        if path in paths:
            return paths[path]
        source = Path(path)
        if source.is_file():
            paths[path] = str(source if source.is_relative_to(root) else store_project_media(source, media))
        return paths.get(path, path)

    for audio in project.get('conditioningAudio', {}).get('clips', []):
        if audio.get('media_path'):
            audio['media_path'] = copy_media(audio['media_path'])
    for segment in segments:
        if segment.preview_path:
            segment.preview_path = copy_media(segment.preview_path)
    save_project_archive(root / 'project.ltxd', project, segments, library_record=library)

    spec = copy.deepcopy(spec)
    request = spec['request']
    request['seed'] = resolve_video_seed(request.get('seed', -1))
    (root / 'prompt.txt').write_text(request.pop('prompt'), encoding='utf-8')
    request['prompt_file'] = 'prompt.txt'

    def resolve_segment(row, archive):
        if archive:
            segment = Segment.from_dict(row)
            segment._archive_source = tuple(archive)
            row['media_path'] = copy_media(materialize_source(segment))

    records = spec.pop('segments', [])
    for row in records:
        resolve_segment(row, row.pop('_archive_source', None))
    outgoing = spec.get('outgoing')
    if outgoing and outgoing.get('archive_source'):
        row = outgoing.pop('segment')
        resolve_segment(row, outgoing.pop('archive_source'))
        outgoing['path'] = row['media_path']
    for ref in spec.get('references', []):
        image = ref.get('image', '')
        if ref.get('kind', 'image') == 'image' and not Path(ref.get('path') or '').is_file() and image.startswith('data:image/'):
            mime, data = reference_image_bytes(ref)
            suffix = MEDIA_SUFFIXES.get(mime, '.png')
            ref['path'] = str(store_project_media_stream(BytesIO(data), media, f'reference{suffix}'))
        if ref.get('path') and Path(ref['path']).is_file():
            ref.pop('image', None)

    def relative(path):
        local = Path(copy_media(path))
        if local.is_relative_to(root):
            return local.relative_to(root).as_posix()
        return ''  # The source was already missing when the job was queued.

    write_json(root / 'segments.json', _map_media(records, relative))
    spec['segments_file'] = 'segments.json'
    spec['project_file'] = 'project.ltxd'
    write_json(root / 'job.json', _map_media(spec, relative))


def load_inputs(directory):
    root = directory / 'inputs'
    spec = json.loads((root / 'job.json').read_text(encoding='utf-8'))
    records = json.loads((root / spec.pop('segments_file')).read_text(encoding='utf-8'))
    spec['segments'] = records
    request = spec['request']
    request['prompt'] = (root / request.pop('prompt_file')).read_text(encoding='utf-8')
    return _map_media(spec, lambda path: str(root / path))


def render_inputs(directory, profile, predecessor, cancel):
    from .blend_conditioning import append_incoming, append_outgoing
    from .local_conditioning import video_references

    spec = load_inputs(directory)
    request = spec['request']
    request['profile'] = {**profile, **request.get('profile', {})}
    records = [Segment.from_dict(row) for row in spec['segments']]
    duration = request['duration']
    variant = request['profile']['video_variant']
    conditioning = video_references(records, [], duration)
    continuation = spec.get('continuation')
    if continuation:
        path = continuation.get('path')
        length = continuation['duration']
        trim = continuation['trim_start']
        if predecessor:
            if cancel.is_set():
                raise InterruptedError('Video render cancelled.')
            path = str(store_project_media(predecessor, directory / 'dependency-media'))
            length, trim = None, 0
        if not path:
            raise FileNotFoundError('The queued blend source is missing.')
        append_incoming(conditioning, path, length, continuation['overlap'], variant, trim, continuation['side'])
    append_outgoing(conditioning, spec.get('outgoing'), duration, variant)
    request.update(conditioning=conditioning, references=spec.get('references', []), job_dir=str(directory))
    manifest = {key: value for key, value in request.items() if key not in {'prompt', 'job_dir'}}
    manifest['prompt_file'] = 'inputs/prompt.txt'
    manifest['segments_file'] = 'inputs/segments.json'
    manifest['project_file'] = 'inputs/project.ltxd'
    manifest['starting_latent_file'] = 'starting-latent.safetensors'
    manifest['conditioning_frames'] = 'conditioning-frames'
    manifest = _map_media(manifest, lambda path: Path(path).relative_to(directory).as_posix())
    write_json(directory / 'render.json', clean(manifest))
    return request, records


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
                shutil.copyfile(source, temporary)
                temporary.replace(target)
            result[key] = str(target)
    if archive := result.pop('conditioning_archive', None):
        with tempfile.TemporaryDirectory(dir=directory, prefix='.frames-') as work:
            frames = Path(work) / 'conditioning-frames'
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
    return result


def reuse_video_artifacts(directory, result):
    from .render_cache import file_identity

    source = Path(result['path']).parent
    for name in ('video.mp4', 'starting-latent.safetensors'):
        temporary = directory / (name + '.tmp')
        shutil.copyfile(source / name, temporary)
        temporary.replace(directory / name)
    with tempfile.TemporaryDirectory(dir=directory, prefix='.frames-') as work:
        frames = Path(work) / 'conditioning-frames'
        shutil.copytree(source / frames.name, frames)
        target = directory / frames.name
        shutil.rmtree(target, ignore_errors=True)
        frames.rename(target)
    path = str(directory / 'video.mp4')
    record = result['_cache_record']
    stored = {**record['result'], 'path': path}
    if stored.get('starting_latent'):
        stored['starting_latent'] = str(directory / 'starting-latent.safetensors')
    return {**result, **stored, '_cache_record': {**record, 'identity': file_identity(path), 'result': stored}}
