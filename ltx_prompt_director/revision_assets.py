"""Shared media members in managed LTXD files. Portable exports expand these members."""

import json
import os
from pathlib import Path
import tempfile
import zipfile

from .revision_store import encode, VIDEO

LINKS = "shared-members.json"


def project_root(path):
    for parent in Path(path).resolve().parents:
        if parent.name.endswith("]") and (parent / "Assets").is_dir() and ((parent/"Project.LTXD").exists() or (parent/"Project.meta.json").exists() or (parent/".GroupStorage.json").exists() or (parent/"Runs").is_dir()):
            return parent
    return None


class ProjectZip(zipfile.ZipFile):
    def __init__(self, file, mode="r", *args, **kw):
        super().__init__(file, mode, *args, **kw)
        self.shared = {}
        if mode == "r" and LINKS in self.NameToInfo:
            folder = project_root(file)
            if folder is None:
                raise ValueError("This managed project needs its original Assets folder.")
            from .group_storage import catalog,resolve
            data = catalog(folder)
            moves = data['moves']
            base = folder
            if data.get('imports') and Path(file).name in ('Original.LTXD','Group.LTXD'):
                from .revision_store import read
                guid = read(Path(file).parent/'Revision.json',{}).get('projectGuid')
                if not guid:
                    guid = json.loads(self.read('project.json')).get('projectGuid')
                if guid in data['imports']:
                    base = folder/'.sources'/guid
            for name, (relative, size, crc) in json.loads(self.read(LINKS)).items():
                path = resolve(folder,base / relative,moves).resolve()
                if not path.is_relative_to(folder) or not (path.is_relative_to(folder / "Assets") or path.is_relative_to(folder/'Runs') or
                        (len(path.relative_to(folder).parts)>=4 and path.relative_to(folder).parts[1] in ('Runs','.pending','Incomplete Jobs'))):
                    raise ValueError("Invalid project asset reference")
                if name not in self.NameToInfo:
                    info = zipfile.ZipInfo(name)
                    info.file_size = info.compress_size = size
                    info.CRC = crc
                    self.shared[name] = (path, info)

    def getinfo(self, name):
        return self.shared[name][1] if name in self.shared else super().getinfo(name)

    def namelist(self):
        return [n for n in super().namelist() if n != LINKS] + list(self.shared)

    def open(self, name, mode="r", *args, **kw):
        key = getattr(name, "filename", name)
        if mode == "r" and key in self.shared:
            source, info = self.shared[key]
            if not source.is_file() or source.stat().st_size != info.file_size:
                raise KeyError(key)
            return source.open("rb")
        return super().open(name, mode, *args, **kw)


def member_paths(payload):
    from .project_archive import _reference_records, _grouped_media

    for frame in payload.get("frames", []):
        yield frame, "media_path", frame.get("archiveSource")
        yield frame, "preview_path", frame.get("archivePreview")
    for clip in payload.get("conditioningAudio", {}).get("clips", []):
        yield clip, "media_path", clip.get("archiveSource")
    for ref in _reference_records(payload):
        yield ref, "path", ref.get("archiveMedia") or ref.get("archiveImage")
        yield ref, "audio_path", ref.get("archiveAudio")
    for item, key in _grouped_media(payload):
        yield item, key, item.get("groupArchive_" + key)
    for entry in payload.get("combinedSources", []):
        yield entry, "projectPath", entry.get("archiveProject")


def store_member(folder, archive, member, known=None):
    if isinstance(archive, ProjectZip) and member in archive.shared:
        return archive.shared[member][0]
    from .media import store_project_media_stream

    info = archive.getinfo(member)
    suffix = Path(member).suffix.lower()
    category = (
        "Projects"
        if suffix == ".ltxd"
        else "References"
        if member.startswith("references/")
        else "Video"
        if suffix in VIDEO
        else "Audio"
        if suffix in {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".opus"}
        else "Artwork"
        if member.startswith("previews/")
        else "Images"
    )
    if known:
        source = Path(known).resolve()
        if source.is_relative_to(folder) and source.is_file() and source.stat().st_size == info.file_size:
            with source.open("rb") as a, archive.open(member) as b:
                while True:
                    chunk = a.read(1024 * 1024)
                    if chunk != b.read(1024 * 1024):
                        break
                    if not chunk:
                        return source
    with archive.open(member) as stream:
        return store_project_media_stream(stream, folder / "Assets" / category, "asset" + suffix)


def resolve_members(path, folder, payload):
    with ProjectZip(path) as archive:
        for record, key, name in member_paths(payload):
            if name:
                record[key] = str(store_member(folder, archive, name, record.get(key)))


def compact(path, folder, payload=None, checkpoint=None, keep=None, *, destination=None):
    """Publish only after every referenced member has a verified durable source."""
    path = Path(path)
    with ProjectZip(path) as archive:
        if payload is None:
            payload = json.loads(archive.read("project.json"))
        links = {}

        def link(name, known=None):
            if name not in links:
                source = store_member(folder, archive, name, known)
                info = archive.getinfo(name)
                links[name] = (source.relative_to(folder).as_posix(), info.file_size, info.CRC)
            return str(folder / links[name][0])

        for record, key, name in member_paths(payload):
            if name:
                record[key] = link(name, record.get(key))
        for name in archive.namelist():
            if name != "project.json" and (keep is None or name in keep):
                link(name)
    if checkpoint:
        checkpoint(payload)
    write_managed(destination or path, payload, links)


def write_managed(path, payload, links):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as out:
            out.writestr("project.json", encode(payload))
            out.writestr(LINKS, encode(links))
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def rewrite_manifest(path, payload):
    with zipfile.ZipFile(path) as archive:
        if LINKS in archive.namelist() and len(archive.namelist()) == 2:
            links = json.loads(archive.read(LINKS))
        else:
            links = None
    if links is not None:
        write_managed(path, payload, links)
    else:
        compact(path, path.parent, payload)


def externalize_inline(folder, payload):
    """Save narrative pictures, score audio and draft references once per content hash."""
    from .media import store_project_media_stream
    from io import BytesIO
    import base64
    import mimetypes

    def visit(record):
        if isinstance(record, list):
            for item in record:
                visit(item)
        if not isinstance(record, dict):
            return
        for key, raw in list(record.items()):
            if isinstance(raw, (list, dict)):
                visit(raw)
            elif isinstance(raw, str) and (
                raw.startswith(("data:image/", "data:audio/")) or key == "thumbnail" and record.get("image")
            ):
                if key == "thumbnail" and not raw.startswith("data:"):
                    prefix, body = "", raw
                else:
                    prefix, sep, body = raw.partition(",")
                    if not sep or ";base64" not in prefix:
                        continue
                try:
                    binary = base64.b64decode(body, validate=True)
                except ValueError:
                    continue
                mime = prefix[5:].split(";")[0] if prefix else "image/png"
                filename = "asset" + (mimetypes.guess_extension(mime) or ".bin")
                category = "Audio" if mime.startswith("audio/") else "References"
                path = store_project_media_stream(BytesIO(binary), folder / "Assets" / category, filename)
                record.setdefault("inlineAssets", {})[key] = [mime if prefix else "", str(path)]

    visit(payload)


def hydrate_inline(payload):
    import base64

    if isinstance(payload, list):
        for value in payload:
            hydrate_inline(value)
    if not isinstance(payload, dict):
        return
    for key, (prefix, source) in payload.pop("inlineAssets", {}).items():
        if key not in ("image", "thumbnail", "audio", "previewData", "sourceData") or key in payload:
            continue
        file = Path(source)
        if (
            not file.is_file()
            or not file.is_absolute()
            or file.suffix.lower()
            not in (
                ".jpg",
                ".jpeg",
                ".webp",
                ".png",
                ".bmp",
                ".gif",
                ".tiff",
                ".mp3",
                ".wav",
                ".ogg",
                ".flac",
            )
        ):
            if key == "thumbnail":
                payload[key] = ""
            continue
        data = base64.b64encode(file.read_bytes()).decode()
        payload[key] = ("data:" + prefix + ";base64," if prefix else "") + data
    for value in payload.values():
        hydrate_inline(value)
