"""Portable .LTXD archives with streamed originals and small, eagerly loaded previews."""

from __future__ import annotations

import base64
import copy
from contextlib import ExitStack
import hashlib
from io import BytesIO
import json
import os
import shutil
import tempfile
import zipfile
from .revision_assets import ProjectZip
from pathlib import Path

from .media import (APP_CACHE, MEDIA_SUFFIXES, media_mime_from_header, media_suffix,
                    safe_media_filename, video_source_dimensions, probe_video_source_dimensions,
                    store_project_media, store_project_media_stream, thumbnail_for_image, write_data_url)

from .missing_media import audio_source, placeholder
from .models import Segment
from .task_progress import ByteProgress, ProgressReader, report_progress

MANIFEST = "project.json"


def _copy_to_archive(archive: zipfile.ZipFile, name: str, source, digest: bool = False) -> str:
    hasher = hashlib.sha256()
    with archive.open(name, "w", force_zip64=True) as output:
        while chunk := source.read(1024 * 1024):
            output.write(chunk)
            if digest:
                hasher.update(chunk)
    return hasher.hexdigest() if digest else ""


def _source_stream(segment):
    source = Path(segment.media_path)
    if source.is_file():
        return source.open("rb")
    original = getattr(segment, "_archive_source", None)
    if original:
        archive_path, member = original
        archive = ProjectZip(archive_path)
        try:
            stream = archive.open(_resolve_source_member(archive, segment, member))
        except Exception:
            archive.close()
            raise
        return archive, stream
    raise FileNotFoundError(f"Original media unavailable: {segment.name}")


def clear_archived_source(segment) -> None:
    """A replacement must never fall back to the previous image or its digest."""
    segment.image_edit_state = None
    segment.image_original_path = ""
    segment.upscale_original_path = ""
    segment.crop_original_path = ""
    segment.crop_box = None
    segment.upscale_factor = 0
    for key in ("_archive_source", "_media_digest", "_source_size", "_source_suffix", "_materialized_stat"):
        if hasattr(segment, key):
            delattr(segment, key)


def _resolve_source_member(archive: zipfile.ZipFile, segment, member: str) -> str:
    """Resolve source identity after a saved split or reorder changes ZIP indices."""
    names = set(archive.namelist())
    frames = json.loads(archive.read(MANIFEST)).get("frames", []) if MANIFEST in names else []
    digest = getattr(segment, "_media_digest", "")
    for frame in frames:
        if (frame.get("id") == segment.id and frame.get("archiveSource") in names
                and (not digest or frame.get("mediaDigest") == digest)):
            return frame["archiveSource"]
    if digest:
        for frame in frames:
            if frame.get("mediaDigest") == digest and frame.get("archiveSource") in names:
                return frame["archiveSource"]
    if member in names and (not digest or not frames or any(
            f.get("archiveSource") == member and f.get("mediaDigest") == digest for f in frames)):
        return member
    raise FileNotFoundError(
        f"Original media unavailable for {segment.name}. Reopen the project or replace this segment's media.")


def _reference_records(payload):
    contexts=[payload]+[value.get('context',{}) for value in payload.get('renderGroupOptions',{}).values()]
    seen=set()
    for context in contexts:
        for ref in context.get('minimaxH3',{}).get('referenceImages',[]):
            if ref and id(ref) not in seen:
                seen.add(id(ref));yield ref


def _image_edit_media(frame):
    if frame.get('image_original_path'):
        yield frame, 'image_original_path'
    edit = frame.get('image_edit_state') or {}
    for key in ('editor_source_path', 'mask_path', 'painted_mask_path'):
        if edit.get(key):
            yield edit, key
    for ref in edit.get('references') or []:
        if ref.get('path'):
            yield ref, 'path'


def single_group_attachment(payload):
    """Also recognize legacy header exports, which had no library preview."""
    groups = payload.get('renderGroupOptions') or {}
    if len(groups) == 1 and all(str(f.get('render_group', 0)) in groups for f in payload.get('frames', [])):
        key, options = next(iter(groups.items()))
        clip = options.get('clip') or {}
        if clip.get('groupArchive_path'):
            return key, clip
    return None, {}


def _grouped_media(payload):
    for frame in payload.get('frames', []):
        if frame.get('upscale_original_path'):yield frame, 'upscale_original_path'
        if frame.get("crop_original_path"):yield frame, "crop_original_path"
        yield from _image_edit_media(frame)
    for options in payload.get('renderGroupOptions',{}).values():
        clip=options.get('clip',{})
        for key in ('path','preview_path'):
            if clip.get(key):yield clip,key
    if payload.get('groupExport'):
        result = payload.get('videoRenderCache', {}).get('0', {}).get('result', {})
        for key in ('path', 'first_frame', 'last_frame'):
            if result.get(key):
                yield result, key
    originals=[raw for options in payload.get('renderGroupOptions',{}).values() for raw in options.get('authoringOriginal',[])]
    for raw in [*payload.get('groupedSequence',{}).get('authoring',[]),*originals]:
        for key in ('media_path','preview_path','upscale_original_path','crop_original_path'):
            if raw.get(key):yield raw,key
        yield from _image_edit_media(raw)


def reference_image_bytes(ref):
    from .media import data_url
    source = Path(ref.get('path') or '')
    if ref.get('kind', 'image') == 'image' and source.is_file():
        data = source.read_bytes()
        mime = media_mime_from_header(data[:4096], source.suffix)
        if mime.startswith('image/'):
            return mime, data
    value = ref.get('image') or data_url(str(source if source.is_file() else placeholder('image')))
    try:
        header, encoded = value.split(',', 1)
        mime = header.removeprefix('data:').split(';')[0]
        if not mime.startswith('image/'):
            raise ValueError('Invalid still reference type')
        return mime, base64.b64decode(encoded, validate=True)
    except ValueError:
        if source.is_file() and value != data_url(str(source)):
            return reference_image_bytes({'path': str(source)})
        return 'image/png', placeholder('image').read_bytes()


def ensure_project_reference_images(payload, directory):
    """Materialize embedded still references in the managed project directory."""
    for ref in _reference_records(payload):
        if ref.get('kind', 'image') != 'image':
            continue
        source = Path(ref.get('path') or '')
        if source.is_file():
            ref['path'] = str(store_project_media(source, directory))
            continue
        mime, data = reference_image_bytes(ref)
        suffix = MEDIA_SUFFIXES.get(mime, '.png')
        stem = safe_media_filename(Path(ref.get('name') or 'reference').stem, 'reference', suffix=suffix)
        destination = Path(directory) / hashlib.sha256(data).hexdigest()[:20] / stem
        if not destination.is_file():
            destination.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
                temporary = Path(output.name)
                output.write(data)
            try:
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
        ref['path'] = str(destination)


def localize_project_media(payload, directory, segments=None):
    """Resolve portable and external originals into the project's working folder."""
    directory = Path(directory)
    paths = {}
    directory = directory.resolve()

    def copy_path(file):
        if file and 'Outputs' in Path(file).parts and Path(file).resolve().is_relative_to(directory.parent):
            return file
        if file and file not in paths and Path(file).is_file():
            paths[file] = str(store_project_media(file, directory))
        return paths.get(file, file)

    def copy_segment(segment):
        original = segment.media_path
        if Path(original).is_file():
            return copy_path(original)
        if not getattr(segment, '_archive_source', None):
            return original
        try:
            original_stream = _source_stream(segment)
        except (FileNotFoundError, KeyError, zipfile.BadZipFile):
            return original
        with ExitStack() as stack:
            if isinstance(original_stream, tuple):
                archive, stream = original_stream
                stack.enter_context(archive)
            else:
                stream = original_stream
            with stack.enter_context(stream):
                return str(store_project_media_stream(stream, directory, segment.name,
                                                      getattr(segment, '_media_digest', '')))

    frames = enumerate(payload.get('frames', []))
    for index, frame in sorted(frames, key=lambda item: item[1].get('kind') == 'video'):
        if frame.get('kind') not in {'image', 'video'}:
            continue
        if segments is not None and index < len(segments):
            segment = segments[index]
        elif frame.get('_archivePath'):
            segment = Segment.from_dict(frame)
            stored = Path(frame.get('media_path') or '').resolve()
            segment.media_path = (str(stored) if stored.is_relative_to(directory) and stored.is_file()
                                  else frame['_archiveMediaPath'])
            segment._archive_source = (frame['_archivePath'], frame['archiveSource'])
            segment._media_digest = frame.get('mediaDigest', '')
        else:
            embedded = frame.get('sourceData') or (
                frame.get('previewData') if frame.get('kind') == 'image' else None)
            if embedded:
                data = base64.b64decode(embedded.split(',', 1)[1])
                suffix = MEDIA_SUFFIXES.get(media_mime_from_header(data[:4096], Path(frame.get('name', '')).suffix),
                                            '.png' if frame['kind'] == 'image' else '.webm')
                name = safe_media_filename(frame.get('name', ''), 'media', suffix=suffix)
                source = str(store_project_media_stream(BytesIO(data), directory, name))
                frame.pop('sourceData', None)
                if frame['kind'] == 'image':
                    from .media import thumbnail_for_image
                    frame['_archivePreviewPath'] = thumbnail_for_image(source)
                elif frame.get('previewData'):
                    image = base64.b64decode(frame['previewData'].split(',', 1)[1])
                    frame['_archivePreviewPath'] = str(store_project_media_stream(
                        BytesIO(image), directory / 'previews', 'preview.jpg'))
            else:
                source = frame.get('_recoveredMediaPath') or frame.get('media_path')
            if source:
                frame['_recoveredMediaPath'] = copy_path(source)
                frame.setdefault('_archivePreviewPath', frame.get('preview_path') or str(placeholder('preview')))
            continue
        original = segment.media_path
        segment.media_path = copy_segment(segment)
        if segment.media_path != original and original:
            paths[original] = segment.media_path
        frame['media_path'] = segment.media_path
        if frame.get('_archivePath'):
            frame['_archiveMediaPath'] = segment.media_path

    for record, key in _grouped_media(payload):
        if key == 'preview_path':
            continue
        record[key] = copy_path(record[key])
    for ref in _reference_records(payload):
        for key in ('path', 'audio_path'):
            file = ref.get(key)
            if file and Path(file).is_file():
                local = str(store_project_media(file, directory / 'References'))
                ref[key] = local
                paths.setdefault(file, local)
    library = payload.get('library') or {}
    if library.get('previewVideoPath'):
        library['previewVideoPath'] = copy_path(library['previewVideoPath'])
    for entry in (library.get('groupAttachments') or {}).values():
        clip = entry.get('clip') or {}
        if clip.get('path'):
            clip['path'] = copy_path(clip['path'])
    for records in (payload.get('videoRenderCache'), library.get('videoRenderCache')):
        if isinstance(records, dict):
            for entry in records.values():
                result = entry.get('result') if isinstance(entry, dict) else None
                if isinstance(result, dict) and result.get('path'):
                    result['path'] = copy_path(result['path'])
    ensure_project_reference_images(payload, directory / 'References')
    return paths


def save_project_archive(path: str | Path, payload: dict, segments: list, *, library_record=None, checkpoint=None) -> None:
    """Save atomically; no source file or base64 copy is held in memory."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(prefix=".ltxd-", suffix=".tmp", dir=target.parent, delete=False)
    temporary.close()
    try:
        with zipfile.ZipFile(temporary.name, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            for index, (frame, segment) in enumerate(zip(payload["frames"], segments)):
                if segment.kind == "text":
                    continue
                start, end = 85 * index / len(segments), 85 * (index + 1) / len(segments)
                stage = f"Packing clip {index + 1} of {len(segments)}"
                report_progress(start, stage)
                preview = Path(segment.preview_path)
                if not preview.is_file():
                    preview = placeholder('preview')
                member = f"previews/{index:04d}.jpg"
                with preview.open("rb") as stream:
                    _copy_to_archive(archive, member, stream)
                frame["archivePreview"] = member
                allowed = ({".webm", ".mp4", ".mov", ".mkv", ".avi", ".m4v"} if segment.kind == "video"
                           else {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"})
                suffix = next((value for value in (Path(segment.media_path).suffix.lower(),
                                                   Path(segment.name).suffix.lower()) if value in allowed),
                              ".webm" if segment.kind == "video" else ".png")
                member = f"media/{index:04d}{suffix}"
                try:
                    original = _source_stream(segment)
                except (FileNotFoundError, KeyError, zipfile.BadZipFile):
                    frames = int(segment.trim_start or 0) + round(segment.duration * 24)
                    original = placeholder(segment.kind, frames).open('rb')
                    frame['missingMedia'] = True
                # Older projects may use a narrative as the suffix, or label an
                # MP4 as WebM. Normalize the archive name from the actual stream.
                input_stream = original[1] if isinstance(original, tuple) else original
                header = input_stream.read(4096)
                input_stream.seek(0)
                suffix = MEDIA_SUFFIXES.get(media_mime_from_header(header, suffix), suffix)
                member = f"media/{index:04d}{suffix}"
                frame["name"] = safe_media_filename(segment.name, f"Segment_{index + 1:02d}", suffix=suffix)
                if isinstance(original, tuple):
                    input_archive, stream = original
                    try:
                        frame["mediaDigest"] = _copy_to_archive(archive, member, stream, digest=True)
                    finally:
                        stream.close()
                        input_archive.close()
                else:
                    with original:
                        meter = ByteProgress(os.fstat(original.fileno()).st_size, stage, start, end)
                        frame["mediaDigest"] = _copy_to_archive(archive, member, ProgressReader(original, meter.advance), digest=True)
                frame["archiveSource"] = member
                if segment.kind == "image":
                    # Persist original dimensions without decoding the image at each project load.
                    from PIL import Image
                    if Path(segment.media_path).is_file():
                        with Image.open(segment.media_path) as image:
                            frame["sourceSize"] = list(image.size)
                    elif getattr(segment, "_source_size", None):
                        frame["sourceSize"] = list(segment._source_size)
                elif segment.kind == "video":
                    size = video_source_dimensions(segment.media_path) or getattr(segment, "_source_size", None)
                    if size:
                        frame["sourceSize"] = list(size)
            report_progress(85, "Packing audio and references")
            for index, clip in enumerate(payload.get('conditioningAudio', {}).get('clips', [])):
                source = audio_source(clip.get('media_path'), clip.get('source_duration'))
                member = f'audio/{index:04d}{source.suffix.lower()}'
                with source.open('rb') as stream:
                    clip['mediaDigest'] = _copy_to_archive(archive, member, stream, digest=True)
                clip.pop('media_path', None)
                clip.pop('sourceData', None)
                clip['archiveSource'] = member
            refs = list(_reference_records(payload))
            for index, ref in enumerate(refs):
                if ref and ref.get('kind') in {'video','audio'}:
                    for key, archive_key in [('path','archiveMedia'),('audio_path','archiveAudio')]:
                        if ref.get(key):
                            source = Path(ref.pop(key))
                            if not source.is_file():
                                source = placeholder('audio' if key == 'audio_path' else ref['kind'],
                                                     ref.get('frame_count') or 24)
                            with source.open('rb') as stream:
                                suffix = MEDIA_SUFFIXES.get(media_mime_from_header(stream.read(4096), source.suffix), source.suffix)
                                stream.seek(0)
                                member = f'references/{index}-{key}{suffix}'
                                _copy_to_archive(archive,member,stream)
                            if key == 'path':
                                ref['name'] = safe_media_filename(ref.get('name', ''), 'Reference', suffix=suffix)
                            ref[archive_key] = member
                if ref.get('kind', 'image') == 'image':
                    mime, data = reference_image_bytes(ref)
                    ref.pop('path', None)
                    ref.pop('image', None)
                elif ref.get('image'):
                    try:
                        mime, data = reference_image_bytes(ref)
                    finally:
                        ref.pop('image', None)
                else:
                    continue
                member = f'references/{index}{MEDIA_SUFFIXES.get(mime, ".png")}'
                archive.writestr(member, data)
                ref['archiveImage'] = member
                ref['imageMime'] = mime
            report_progress(93, "Packing grouped project assets")
            for index, source in enumerate(payload.get('combinedSources', [])):
                member=f'combined-sources/{index:04d}.LTXD'
                original = Path(source.get('projectPath', ''))
                if original.is_file():
                    with original.open('rb') as stream:
                        _copy_to_archive(archive,member,stream)
                    source['archiveProject']=member
                else:
                    source.pop('archiveProject', None)
                    source['missingProject'] = True
                source.pop('projectPath',None)
            packed={}
            finished = payload['renderGroupOptions']['0'].get('clip') if payload.get('groupExport') else None
            if finished and finished.get('path'):
                movie = Path(finished['path'])
                if not movie.is_file() or not movie.stat().st_size:
                    raise FileNotFoundError(f'Finished video unavailable. Reattach it before exporting: {movie}')
                for frame, segment in zip(payload['frames'], segments):
                    if segment.kind == 'video' and segment.media_path == str(movie):
                        packed[str(movie)] = frame['archiveSource']
            for index,(record,key) in enumerate(_grouped_media(payload)):
                source=Path(record[key]);identity=str(source)
                if identity not in packed:
                    member=f'grouped-assets/{index:04d}{source.suffix.lower()}'
                    if record is finished and key == 'path':
                        member = f'media/finished-video{source.suffix.lower()}'
                    if source.is_file():
                        with source.open('rb') as incoming:_copy_to_archive(archive,member,incoming)
                    elif record.get('archiveOriginal') and key == 'media_path':
                        try:
                            original_path, original_member = record['archiveOriginal']
                            with ProjectZip(original_path) as original:
                                with original.open(original_member) as incoming:
                                    _copy_to_archive(archive, member, incoming)
                        except (FileNotFoundError, KeyError):
                            source = None
                        else:
                            packed[identity] = member
                            record['groupArchive_'+key] = member
                            continue
                    if source is None or not source.is_file():
                        if key in ('image_original_path', 'editor_source_path', 'mask_path', 'painted_mask_path') or (key=='path' and record.get('type') in ('Style Reference','Subject Reference','Composition Reference')):
                            record.pop('groupArchive_'+key,None)
                            continue
                        kind = 'preview' if key == 'preview_path' else record.get('kind', 'video')
                        frames = int(record.get('trim_start') or 0) + round(float(record.get('duration') or 1)*24)
                        replacement = placeholder(kind if kind != 'text' else 'image', frames)
                        member = f'grouped-assets/{index:04d}{replacement.suffix}'
                        with replacement.open('rb') as incoming:
                            _copy_to_archive(archive, member, incoming)
                    packed[identity]=member
                record['groupArchive_'+key]=packed[identity]
            if library_record is not None:
                from .project_transfer import pack_library_files

                report_progress(97, "Packing project files and preview")
                with tempfile.TemporaryDirectory(prefix=".ltxd-assets-", dir=target.parent) as scratch:
                    payload["library"] = pack_library_files(archive, library_record, Path(scratch))
                if finished and finished.get('groupArchive_path'):
                    member = finished['groupArchive_path']
                    payload['library'].update(archivePreviewVideo=member,
                                              previewVideoName='Finished Video' + Path(member).suffix)
            # Legacy whole-project previews remain independent of group clips.
            payload["projectVersion"] = 11
            report_progress(99, "Writing project manifest")
            archive.writestr(MANIFEST, json.dumps(payload, separators=(",", ":"), ensure_ascii=False), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
        if checkpoint:
            from .revision_assets import compact
            compact(Path(temporary.name), target.parent, payload, checkpoint)
        os.replace(temporary.name, target)
        for frame, segment in zip(payload["frames"], segments):
            if frame.get("archiveSource"):
                # A portable save remains a recovery source if an outside file disappears.
                segment._archive_source = (str(target), frame["archiveSource"])
                segment._media_digest = frame["mediaDigest"]
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def _member_suffix(archive: zipfile.ZipFile, name: str) -> str:
    with archive.open(name) as stream:
        header = stream.read(4096)
    return MEDIA_SUFFIXES.get(media_mime_from_header(header, Path(name).suffix), ".bin")


def _member_cache_path(name: str, source_path: Path, suffix: str) -> Path:
    stat = source_path.stat()
    cache_key = hashlib.sha256(f"{source_path.resolve()}:{stat.st_size}:{stat.st_mtime_ns}:{name}".encode()).hexdigest()[:24]
    return APP_CACHE / "projects" / f"{cache_key}{suffix}"


def _cached_member(archive: zipfile.ZipFile, name: str, source_path: Path) -> Path:
    if name in getattr(archive, 'shared', {}):
        return archive.shared[name][0]
    path = _member_cache_path(name, source_path, _member_suffix(archive, name))
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            with archive.open(name) as incoming, temporary.open("wb") as output:
                shutil.copyfileobj(incoming, output, length=1024 * 1024)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return path


def load_project_archive(path: str | Path, media_directory=None) -> dict:
    source = Path(path)
    with ProjectZip(source) as archive:
        payload = json.loads(archive.read(MANIFEST))
        for frame in payload.get("frames", []):
            if not frame.get("archiveSource"):
                continue
            try:
                preview = _cached_member(archive, frame["archivePreview"], source)
            except (KeyError, zipfile.BadZipFile):
                preview = placeholder('preview')
            try:
                info = archive.getinfo(frame["archiveSource"])
                suffix = _member_suffix(archive, frame["archiveSource"])
            except (KeyError, zipfile.BadZipFile):
                frames = int(frame.get('trim_start') or 0) + round(float(frame.get('duration') or 1)*24)
                frame['_recoveredMediaPath'] = str(placeholder(frame.get('kind', 'image'), frames))
                frame['_archivePreviewPath'] = str(preview)
                frame['missingMedia'] = True
                continue
            frame["_archivePath"] = str(source)
            frame["_archivePreviewPath"] = str(preview)
            # Only the small preview is extracted at project-open time.
            frame["_archiveSourceSuffix"] = suffix
            frame["name"] = safe_media_filename(frame.get("name", ""), "Segment", suffix=suffix)
            frame["_archiveMediaPath"] = str(archive.shared[frame["archiveSource"]][0] if frame["archiveSource"] in archive.shared else _member_cache_path(frame["archiveSource"], source, suffix))
            frame["_archiveSourceSize"] = info.file_size
        for entry in payload.get('combinedSources', []):
            if entry.get('archiveProject'):
                member=entry['archiveProject']
                if member not in archive.namelist():
                    entry.pop('archiveProject', None)
                    entry['missingProject'] = True
                    continue
                destination=_member_cache_path(member,source,'.LTXD')
                if not destination.is_file():
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    handle=tempfile.NamedTemporaryFile(prefix='.combined-source-',suffix='.tmp',dir=destination.parent,delete=False)
                    temporary=Path(handle.name);handle.close()
                    try:
                        with archive.open(member) as incoming,temporary.open('wb') as output:
                            shutil.copyfileobj(incoming,output,1024*1024)
                        os.replace(temporary,destination)
                    finally:temporary.unlink(missing_ok=True)
                entry['projectPath']=str(destination)
        for clip in payload.get('conditioningAudio', {}).get('clips', []):
            if clip.get('archiveSource'):
                try:
                    clip['media_path'] = str(_cached_member(archive, clip['archiveSource'], source))
                except (KeyError, zipfile.BadZipFile):
                    clip['media_path'] = str(audio_source('', clip.get('source_duration')))
        for ref in _reference_records(payload):
            if ref:
                for key, archive_key in [('path','archiveMedia'),('audio_path','archiveAudio')]:
                    if ref.get(archive_key):
                        try:
                            ref[key] = str(_cached_member(archive,ref[archive_key],source))
                        except (KeyError, zipfile.BadZipFile):
                            ref[key] = str(placeholder('audio' if key == 'audio_path' else ref['kind'],
                                                       ref.get('frame_count') or 24))
                        if key == 'path':
                            ref['name'] = safe_media_filename(ref.get('name', ''), 'Reference', suffix=Path(ref[key]).suffix)
            if ref and ref.get("archiveImage"):
                try:
                    raw = archive.read(ref["archiveImage"])
                except (KeyError, zipfile.BadZipFile):
                    raw = placeholder('image').read_bytes()
                if ref.get('kind', 'image') == 'image':
                    try:
                        ref['path'] = str(_cached_member(archive, ref['archiveImage'], source))
                    except (KeyError, zipfile.BadZipFile):
                        ref['path'] = str(placeholder('image'))
                mime = media_mime_from_header(raw[:4096], Path(ref["archiveImage"]).suffix)
                ref["imageMime"] = mime
                # A video's image is its thumbnail, not its source file. Keep
                # the source extension repaired above, including in older saves.
                if ref.get('kind', 'image') == 'image':
                    ref["name"] = safe_media_filename(ref.get("name", ""), "Reference", suffix=MEDIA_SUFFIXES.get(mime, ".png"))
                ref["image"] = f"data:{mime};base64," + base64.b64encode(raw).decode()
        for record,key in sorted(_grouped_media(payload), key=lambda pair: pair[1] != 'preview_path' and pair[0].get('kind', 'video') == 'video'):
            if record.get('groupArchive_'+key):
                if media_directory is not None and key != 'preview_path':
                    stored = Path(record.get(key) or '').resolve()
                    if stored.is_relative_to(Path(media_directory).resolve()) and stored.is_file():
                        record.pop('archiveOriginal', None)
                        continue
                try:
                    record[key]=str(_cached_member(archive,record['groupArchive_'+key],source))
                except (KeyError, zipfile.BadZipFile):
                    if key in ('image_original_path', 'editor_source_path', 'mask_path', 'painted_mask_path') or (key=='path' and record.get('type') in ('Style Reference','Subject Reference','Composition Reference')):
                        continue
                    kind = 'preview' if key == 'preview_path' else record.get('kind', 'video')
                    frames = int(record.get('trim_start') or 0) + round(float(record.get('duration') or 1)*24)
                    record[key] = str(placeholder(kind if kind != 'text' else 'image', frames))
                record.pop('archiveOriginal',None)
    return payload


def materialize_source(segment) -> str:
    """Extract an original only when a provider or export needs it."""
    source = Path(segment.media_path)
    if source.is_file():
        return str(source)
    original = getattr(segment, "_archive_source", None)
    if not original:
        return str(source)
    with ProjectZip(original[0]) as archive:
        member = _resolve_source_member(archive, segment, original[1])
        actual = _cached_member(archive, member, Path(original[0]))
    segment._archive_source = (original[0], member)
    segment.media_path = str(actual)
    stat = actual.stat()
    segment._materialized_stat = (stat.st_size, stat.st_mtime_ns)
    return str(actual)


def source_dimensions(segment):
    """Read dimensions from the original source or archived member, never its preview."""
    if segment.kind == 'video':
        try:
            return probe_video_source_dimensions(materialize_source(segment))
        except (OSError, KeyError, zipfile.BadZipFile):
            return None
    from PIL import Image

    try:
        with ExitStack() as stack:
            original = _source_stream(segment)
            if isinstance(original, tuple):
                archive, stream = original
                stack.enter_context(archive)
            else:
                stream = original
            with Image.open(stack.enter_context(stream)) as image:
                return image.size
    except (OSError, KeyError, zipfile.BadZipFile):
        return None


def opening_rows(project):
    if project.get('workspaceDefinition', {}).get('engine', project.get('projectType')) == 'shot_sequence':
        authoring = project.get('groupedSequence', {}).get('authoring')
        if authoring:
            return authoring
    return project.get('frames', [])


def opening_timeline(path):
    """Read editable text without opening any archived media members."""
    from .revision_store import VIDEO
    if Path(path).suffix.lower() in VIDEO:
        from .revision_video import movie_project
        project = movie_project(path)
    elif zipfile.is_zipfile(path):
        with ProjectZip(path) as archive:
            project = json.loads(archive.read(MANIFEST))
    else:
        project = json.loads(Path(path).read_text(encoding='utf-8'))
    rows = opening_rows(project)
    return [(row.get('name') or f'Segment {i+1}', row.get('prompt', '')) for i, row in enumerate(rows)]


def read_project(path: str | Path, media_directory=None) -> dict:
    if zipfile.is_zipfile(path):
        from .project_paths import resolve_saved
        payload = resolve_saved(load_project_archive(path, media_directory))
        if media_directory is not None:
            localize_project_media(payload, media_directory)
        return payload
    from .revision_store import VIDEO
    if Path(path).suffix.lower() in VIDEO:
        from .revision_video import movie_project
        payload = movie_project(path)
    else:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return prepare_referenced_project(payload, media_directory)


def prepare_referenced_project(payload, media_directory=None):
    from .revision_assets import hydrate_inline
    hydrate_inline(payload)
    from .media import data_url
    for frame in payload.get('frames', []):
        kind = frame.get('kind', 'image')
        if kind == 'text' or frame.get('sourceData') or kind == 'image' and frame.get('previewData'):
            continue
        source = Path(frame.get('media_path') or '')
        if not source.is_file():
            frames = int(frame.get('trim_start') or 0) + round(float(frame.get('duration') or 1)*24)
            source = placeholder(kind, frames)
        frame['_recoveredMediaPath'] = str(source)
        preview = Path(frame.get('preview_path') or '')
        frame['_archivePreviewPath'] = str(preview if preview.is_file() else placeholder('preview'))
    for clip in payload.get('conditioningAudio', {}).get('clips', []):
        if not clip.get('sourceData'):
            clip['media_path'] = str(audio_source(clip.get('media_path'), clip.get('source_duration')))
    for ref in _reference_records(payload):
        kind = ref.get('kind', 'image')
        if kind == 'image' and not ref.get('image'):
            source = Path(ref.get('path') or '')
            ref['image'] = data_url(str(source if source.is_file() else placeholder('image')))
        elif kind in {'video', 'audio'} and not Path(ref.get('path') or '').is_file():
            ref['path'] = str(placeholder(kind, ref.get('frame_count') or 24))
    if media_directory is not None:
        localize_project_media(payload, media_directory)
    return payload


def project_segments(payload, cache_key, cache_dir=APP_CACHE):
    loaded = []
    for index, original in enumerate(payload.get("frames", [])):
        raw = dict(original)
        is_text = raw.get("kind") == "text"
        preview_path = cache_dir / f"project-{cache_key}-{index}.jpg"
        if raw.get("_recoveredMediaPath"):
            media_path = Path(raw["_recoveredMediaPath"])
            preview_path = Path(raw["_archivePreviewPath"])
        elif raw.get("_archivePath"):
            preview_path = Path(raw["_archivePreviewPath"])
            media_path = Path(raw["_archiveMediaPath"])
        else:
            if raw.get("previewData"):
                write_data_url(raw["previewData"], preview_path)
            media_path = "" if is_text else preview_path
        if not raw.get("_archivePath") and raw.get("sourceData"):
            original_suffix = Path(raw.get("name", "")).suffix.lower()
            header = base64.b64decode(raw["sourceData"].split(",", 1)[1][:5464])
            suffix = MEDIA_SUFFIXES.get(media_mime_from_header(header, original_suffix),
                                        ".webm" if raw.get("kind") == "video" else ".png")
            media_path = cache_dir / f"project-source-{cache_key}-{index}{suffix}"
            write_data_url(raw["sourceData"], media_path)
        if not raw.get("_archivePath") and not is_text and preview_path.is_file():
            preview_path = Path(thumbnail_for_image(str(preview_path)))
        raw.update({"preview_path": "" if is_text else str(preview_path), "media_path": str(media_path)})
        if not is_text:
            fallback = ".webm" if raw.get("kind") == "video" else ".png"
            suffix = (raw.get("_archiveSourceSuffix", fallback) if raw.get("_archivePath") else
                      media_suffix(media_path, fallback) if Path(media_path).is_file() else fallback)
            raw["name"] = safe_media_filename(raw.get("name", ""), f"Segment_{index + 1:02d}", suffix=suffix)
        for key in ("previewData", "sourceData"):
            raw.pop(key, None)
        segment = Segment.from_dict(raw)
        if raw.get("_archivePath"):
            segment._archive_source = (raw["_archivePath"], raw["archiveSource"])
            segment._source_suffix = raw.get("_archiveSourceSuffix", "")
            segment._media_digest = raw.get("mediaDigest", "")
            segment._source_size = raw.get("sourceSize")
        loaded.append(segment)
    return loaded


def project_audio_clips(audio, cache_key, cache_dir=APP_CACHE):
    audio_clips = copy.deepcopy(audio.get('clips', []))
    for index, clip in enumerate(audio_clips):
        if clip.get('sourceData'):
            suffix = MEDIA_SUFFIXES.get(clip["sourceData"].split(";", 1)[0].removeprefix("data:"), Path(clip["name"]).suffix)
            destination = cache_dir / f"audio-{cache_key}-{index}{suffix}"
            write_data_url(clip.pop('sourceData'), destination)
            clip['media_path'] = str(destination)
    return audio_clips


def project_thumbnail_data(path: str | Path) -> list[tuple[str, str]]:
    if not zipfile.is_zipfile(path):
        project = read_project(path)
        return [(f"Segment {index + 1}", str(frame.get("previewData", "")))
                for index, frame in enumerate(project.get("frames", [])) if frame.get("previewData")]
    with ProjectZip(path) as archive:
        manifest = json.loads(archive.read(MANIFEST))
        return [(f"Segment {index + 1}", "data:image/jpeg;base64," + base64.b64encode(archive.read(frame["archivePreview"])).decode())
                for index, frame in enumerate(manifest.get("frames", [])) if frame.get("archivePreview")]
