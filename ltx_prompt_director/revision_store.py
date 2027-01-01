"""Versioned project state. One anchor in the library, reversible JSON edits in Runs."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from .library_folders import library_root
from uuid import uuid4, UUID, uuid5, NAMESPACE_URL

_LOCKS = {}
VIDEO = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}


def uid():
    return uuid4().hex


def lock(folder):
    return _LOCKS.setdefault(str(Path(folder).resolve()), threading.RLock())


def read(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf8"))
    except FileNotFoundError:
        return default


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(value if isinstance(value, bytes) else encode(value))
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def identity(key):
    try:
        return UUID(str(key)).hex
    except ValueError:
        return uuid5(NAMESPACE_URL, "director:" + str(key)).hex


def safe_title(name):
    return re.sub(r"[^\w .()-]", "_", str(name))[:68].strip(". ") or "Project"


_FOLDERS = {}


def folder_for(root, key, name=None):
    root = Path(root)
    guid = identity(key)
    folder = _FOLDERS.get((root,guid))
    if folder and folder.is_dir() and not folder.is_symlink():
        return folder
    from .library_folders import projects
    for candidate in projects(root):
        if candidate.name.endswith(']'):
            _FOLDERS[root,candidate.name[-33:-1]] = candidate
        if not candidate.name.endswith(' ['+guid+']'):
            continue
        if candidate.is_dir() and not candidate.is_symlink():
            _FOLDERS[root,guid] = candidate
            return candidate
    path = root / f"{safe_title(name or key)} [{guid}]"
    if path.is_symlink():
        raise ValueError("Expected a physical project directory")
    return path


def layout(root, meta):
    key = str(meta["id"])
    if Path(key).name != key or key in (".", "..", ""):
        raise ValueError("Invalid project ID")
    with lock(root / key):
        folder = folder_for(root, key, meta.get("name"))
        if not folder.exists() and root.name != 'Network':
            from .library_folders import location
            with lock(root/'.collections'):
                folder = location(root,meta)
                if folder.is_symlink():
                    raise ValueError('Unexpected project link')
        folder.mkdir(parents=True, exist_ok=True)
        for source, name in [
            (root / (key + ".LTXD"), "Project.LTXD"),
            (root / (key + ".meta.json"), "Project.meta.json"),
            (root / "media" / key, "Assets"),
        ]:
            target = folder / name
            if source.is_symlink():
                if source.resolve() != target.resolve() or target.is_symlink():
                    raise ValueError("Unexpected library link")
                continue
            if source.exists():
                if target.exists():
                    raise FileExistsError(target)
                source.rename(target)
        if (folder/'Assets').is_symlink():
            raise ValueError('Expected a physical Assets folder')
        (folder/"Assets").mkdir(exist_ok=True)
        return folder


def diff(old, new, path=()):
    if old == new and type(old) is type(new) and encode(old) == encode(new):
        return
    if isinstance(old, dict) and isinstance(new, dict):
        for k in sorted(old.keys() | new.keys()):
            if k in old and k in new:
                yield from diff(old[k], new[k], path + (k,))
            else:
                yield [path + (k,), [old[k]] if k in old else [], [new[k]] if k in new else []]
    elif isinstance(old, list) and isinstance(new, list):
        for i in range(min(len(old), len(new))):
            yield from diff(old[i], new[i], path + (i,))
        for i in reversed(range(len(new), len(old))):
            yield [path + (i,), [old[i]], []]
        for i in range(len(old), len(new)):
            yield [path + (i,), [], [new[i]]]
    else:
        yield [path, [old], [new]]


def apply(state, edits, reverse=False):
    for path, before, after in reversed(edits) if reverse else edits:
        target = state
        for key in path[:-1]:
            target = target[key]
        key = path[-1]
        if reverse:
            before, after = after, before
        if before and target[key] != before[0]:
            raise ValueError("Revision no longer matches its base")
        if after:
            if isinstance(target, list) and not before:
                target.insert(key, copy.deepcopy(after[0]))
            else:
                target[key] = copy.deepcopy(after[0])
        else:
            del target[key]
    return state


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def records(folder):
    from .group_storage import revision_files
    return {(p.parent.name[-33:-1] if p.name=='Revision.json' else p.stem):p for p in revision_files(folder)}


def master(folder):
    with zipfile.ZipFile(folder / "Project.LTXD") as z:
        payload = json.loads(z.read("project.json"))
    return payload


def state_from(payload):
    from .revision_video import clean

    def normalize(value):
        if isinstance(value, dict):
            return {
                k: normalize(v)
                for k, v in value.items()
                if not k.startswith(
                    (
                        "_archive",
                        "groupArchive_",
                        "archiveSource",
                        "archivePreview",
                        "archiveImage",
                        "archiveMedia",
                        "archiveAudio",
                        "archiveProject",
                    )
                )
                and k
                not in {
                    "_recoveredMediaPath",
                    "historyHead",
                    "savedAt",
                    "thumbnailData",
                    "mediaDigest",
                    "archiveOriginal",
                    "revisionGuid",
                    "projectGuid",
                    "outputVideos",
                }
            }
        if isinstance(value, list):
            return [normalize(v) for v in value]
        return value

    return normalize(clean(json.loads(json.dumps(payload))))


def reconstruct(folder, target):
    with lock(folder):
        anchor = master(folder)
        current = anchor["historyHead"]
        state = state_from(anchor)
        paths = records(folder)

        def chain(key):
            seen = {}
            while key:
                if key in seen:
                    raise ValueError("Circular revision history")
                row = read(paths[key])
                seen[key] = row
                key = row["parent"]
            return seen

        if current != target:
            back = chain(current)
            forward = chain(target)
            common = next(k for k in back if k in forward)
            for k, row in back.items():
                if k == common:
                    break
                apply(state, row["changes"], True)
            for k in reversed(list(forward)[: list(forward).index(common)]):
                apply(state, forward[k]["changes"])
        record = read(paths[target])
        if digest(state) != record["stateHash"]:
            raise ValueError("Could not verify project revision")
        return state


def new_record(
    folder,
    state,
    parent,
    previous,
    title,
    kind,
    *,
    revision=None,
    key=None,
    output=None,
    when=None,
    group=None,
    outputs=(),
):
    when = when or datetime.now(timezone.utc)
    key = key or uid()
    folder_name = when.astimezone().strftime("%Y-%m-%d_%H%M%S") + " [" + key + "]"
    from .group_storage import group_folder,STAGE
    if kind == "submission":
        dest = group_folder(folder,group) / STAGE / folder_name
    else:
        dest = folder/'.Details'
    changes = list(diff(previous, state)) if previous is not None else []
    if previous is not None and digest(apply(copy.deepcopy(previous), changes)) != digest(state):
        raise ValueError("Unable to verify project changes")
    row = dict(
        version=1,
        projectGuid=folder.name[-33:-1],
        revisionGuid=revision or key,
        backupGuid=key,
        parent=parent,
        title=title,
        kind=kind,
        date=when.isoformat(),
        stateHash=digest(state),
        changes=changes,
        output=output,
        group=group,
    )
    if kind == 'submission':
        if row['changes']:
            base = uid()
            atomic(folder/'.Details'/(base+'.json'),dict(row,kind='details',backupGuid=base))
            row.update(parent=base,changes=[])
        write_record(dest,row)
    else:
        atomic(dest/(key+'.json'),dict(row,kind='details'))
        if kind in ('save','backup','original'):
            from .group_checkpoints import publish
            publish(folder,state,row,outputs)
    return dest, row


def write_record(dest, row):
    atomic(
        dest / "Backup.txt",
        (
            "\n".join(
                f"{k}: {row[k]}"
                for k in (
                    "title",
                    "date",
                    "kind",
                    "projectGuid",
                    "revisionGuid",
                    "backupGuid",
                    "parent",
                    "group",
                    "output",
                )
            )
            + "\n"
        ).encode(),
    )
    atomic(dest / "Revision.json", row)


def changes_outputs(before, after):
    return any(before.get(k) != after.get(k) for k in ("renderGroupOptions", "videoRenderCache", "library"))


class SavedPaths(dict):
    """Media replacements plus directory moves for the open workspace."""


def save(root, meta, payload, segments, title=None, parent=None, *, relocate=True):
    from .project_archive import save_project_archive, localize_project_media
    from .ui import _remap_media_paths
    from .revision_video import find_outputs

    folder = layout(root, meta)
    with lock(folder):
        from .group_storage import bind
        if payload.get('frames'):
            bind(folder,payload)
        target = folder / "Project.LTXD"
        if target.exists() and not zipfile.is_zipfile(target):
            migrate_master(folder)
        old = master(folder) if target.exists() else {}
        head = old.get("historyHead")
        if old and (not head or head not in records(folder)):
            migrate_master(folder)
            old = master(folder)
            head = old["historyHead"]
        previous = state_from(old) if head else None
        before = parent or head
        if parent and parent != head:
            previous = reconstruct(folder, parent)
        paths = localize_project_media(payload, folder / "Assets", segments)
        _remap_media_paths(meta, paths)
        _remap_media_paths(payload.get("library"), paths)
        latest = read(folder / "Project.meta.json", {})
        guid = identity(meta["id"])
        rev = latest.get("revisionGuid") or old.get("revisionGuid") or uid()
        outputs = find_outputs(payload, folder, before)
        meta.update(
            projectGuid=guid,
            revisionGuid=rev,
            projectPath=str(target),
            outputVideos=outputs,
        )
        payload.update(projectGuid=guid, revisionGuid=rev, outputVideos=outputs, historyHead=uid())
        payload["library"] = copy.deepcopy(meta)

        # Publish history before atomically switching the anchor. A crash leaves
        # the preceding master readable, with a recoverable child revision.
        def checkpoint(packed):
            state = freeze_assets(folder, packed)
            dest, row = new_record(
                folder,
                state,
                before,
                previous,
                title or "Created automatically after save",
                "backup" if title else "save",
                revision=rev,
                key=packed["historyHead"],outputs=outputs,
            )

        save_project_archive(target, payload, segments, checkpoint=checkpoint)
        from .group_storage import working, catalog
        paths=SavedPaths(paths)
        paths.folder=folder
        meta['storageGroups'] = working(folder,master(folder),rename=True)
        paths.moves=catalog(folder)['moves']
        atomic(folder / "Project.meta.json", meta)
    if relocate and root.name != 'Network':
        from .library_folders import sync
        paths.relocation = sync(root,str(meta['id']))
        if paths.relocation:
            origin,paths.folder = paths.relocation
            meta.update(read(paths.folder/'Project.meta.json'))
    return paths


def freeze_assets(folder, payload):
    """Keep history independent of extract caches and mutable outside files."""
    from .media import store_project_media
    from .revision_assets import externalize_inline

    externalize_inline(folder, payload)
    assets = folder / "Assets"

    def walk(value):
        if isinstance(value, list):
            for item in value:
                walk(item)
        if not isinstance(value, dict):
            return
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                walk(item)
            elif (
                key
                in {
                    "media_path",
                    "preview_path",
                    "path",
                    "audio_path",
                    "previewVideoPath",
                    "mask_path",
                    "painted_mask_path",
                    "editor_source_path",
                    "image_original_path",
                    "imagePath",
                    "upscale_original_path",
                    "crop_original_path",
                    "first_frame",
                    "last_frame",
                }
                and isinstance(item, str)
                and item
            ):
                if len(item) > 4096 or not os.path.isabs(item):
                    continue
                source = Path(item).resolve()
                if source.is_file() and not source.is_relative_to(folder):
                    kind = (
                        "Video"
                        if source.suffix.lower() in VIDEO
                        else (
                            "Audio"
                            if source.suffix.lower() in {".wav", ".ogg", ".mp3", ".flac", ".m4a", ".opus"}
                            else "Images"
                        )
                    )
                    value[key] = str(store_project_media(source, assets / kind))

    walk(payload)
    return state_from(payload)


def migrate_master(folder):
    from .revision_video import find_outputs
    from .revision_assets import rewrite_manifest

    target = folder / "Project.LTXD"
    plain = not zipfile.is_zipfile(target)
    payload = read(target) if plain else master(folder)
    if plain and (not isinstance(payload.get("frames"),list) or not payload.get("app")):
        raise ValueError("Unrecognized legacy project")
    if not plain and payload.get("historyHead") in records(folder):
        return
    if payload.get("historyHead") and records(folder):
        raise ValueError("The current restore point is unavailable")
    meta = read(folder / "Project.meta.json", {})
    guid, rev, key = folder.name[-33:-1], uid(), uid()
    when = datetime.fromtimestamp(target.stat().st_mtime, timezone.utc)
    meta["projectPath"] = str(target)
    payload.update(projectGuid=guid, revisionGuid=rev, historyHead=key)
    payload.setdefault("library", {}).update(meta)
    from .project_paths import resolve_saved
    payload = resolve_saved(payload, library_root(folder))
    from .revision_assets import resolve_members

    if not plain:
        resolve_members(target, folder, payload)
    from .group_storage import bind
    if payload.get('frames'):
        bind(folder,payload)
    outputs = find_outputs(payload, folder, key)
    payload["outputVideos"] = outputs
    state = freeze_assets(folder, payload)
    dest, row = new_record(
        folder, state, None, None, "Original project", "original", key=key, revision=rev, when=when, outputs=outputs
    )
    # Keep a rollback copy until the new archive and reverse history have
    # been opened and checked. A failed conversion leaves the legacy data intact.
    hold = folder / ".original-project"
    if not hold.exists():
        import shutil
        shutil.copyfile(target, hold)
    try:
        if plain:
            from .revision_assets import write_managed
            write_managed(target,payload,{})
        else:
            rewrite_manifest(target, payload)
        from .revision_assets import ProjectZip

        with ProjectZip(target) as check:
            for name in check.namelist():
                with check.open(name) as stream:
                    import zlib

                    crc = 0
                    for block in iter(lambda: stream.read(1048576), b""):
                        crc = zlib.crc32(block, crc)
                    if crc != check.getinfo(name).CRC:
                        raise ValueError("Migration media checksum mismatch")
        reconstruct(folder, key)
    except BaseException:
        hold.replace(target)
        raise
    hold.unlink()
    meta.update(projectGuid=guid, revisionGuid=rev, outputVideos=outputs, projectPath=str(target))
    atomic(folder / "Project.meta.json", meta)


@contextmanager
def database(root):
    db = sqlite3.connect(root / "VideoIndex.sqlite", timeout=30)
    try:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS videos (quick TEXT, full TEXT, run TEXT, path TEXT, PRIMARY KEY(run,path))"
            )
            db.execute("CREATE INDEX IF NOT EXISTS fingerprints ON videos(quick)")
            yield db
    finally:
        db.close()


def index_output(folder, dest, output):
    with database(library_root(folder)) as db:
        db.execute(
            "INSERT OR REPLACE INTO videos VALUES(?,?,?,?)",
            (output["quick"], output["sha256"], str(dest), output["path"]),
        )


def update_library(folder, meta):
    from .revision_assets import rewrite_manifest

    with lock(folder):
        payload = master(folder)
        if "historyHead" not in payload:
            return
        previous = state_from(payload)
        library = payload.setdefault("library", {})
        library.update(
            {k: v for k, v in meta.items() if k not in ("revisionGuid", "projectGuid", "historyHead")}
        )
        state = freeze_assets(folder, payload)
        if state != previous:
            _, row = new_record(
                folder,
                state,
                payload["historyHead"],
                previous,
                "Library details",
                "details",
                revision=payload["revisionGuid"],
            )
            payload["historyHead"] = row["backupGuid"]
        rewrite_manifest(folder / "Project.LTXD", payload)
        if meta.get('groupAttachments'):
            from .group_storage import working
            working(folder,payload)


def adopt(root, meta):
    """Give imported, combined and duplicated library entries their own history."""
    folder = layout(root, meta)
    with lock(folder):
        migrate_master(folder)
    return read(folder / "Project.meta.json")


