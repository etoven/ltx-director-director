"""Import and export saved library projects and collections."""

from __future__ import annotations

import io
import json
import os
import shutil
import tarfile
import tempfile
import zipfile
from contextlib import nullcontext
from pathlib import Path
from uuid import uuid4

from .media import safe_media_filename
from .project_archive import (
    MANIFEST, _copy_to_archive, project_audio_clips, project_segments, read_project, save_project_archive,
)
from .project_data import normalize_notes, normalize_project_labels
from .render_cache import render_cache_from

COLLECTION_SEPARATOR = " › "
COLLECTION_MANIFEST = "director-collection.json"
LIBRARY_FIELDS = (
    "id", "name", "description", "collection", "savedAt", "status", "color", "tag", "tags",
    "archived", "notes", "thumbnailData", "thumbnailSource", "duration", "segmentCount",
    "previewGroupStamps", "previewBlendSettings", "nameOrigin", "nameRevision",
)


def _read_manifest(path, archive):
    payload = json.loads(archive.read(MANIFEST) if archive else path.read_bytes())
    if not isinstance(payload, dict) or payload.get("app") not in {
        "ltx-director-director", "ltx-prompt-director-python",
    }:
        raise ValueError(f"{path.name} is not a Prompt Director project.")
    return payload


def _project_files(record, preview):
    attachments = record.get("projectFiles", record.get("workflowFiles")) or []
    files = [file for file in attachments if isinstance(file, dict) and file.get("path")]
    seen = {Path(file["path"]).resolve() for file in files}
    if preview:
        seen.add(Path(preview).resolve())
    for group, entry in render_cache_from(record.get("videoRenderCache")).items():
        for field, label in (("path", "render"), ("first_frame", "first frame"), ("last_frame", "last frame")):
            value = entry.get("result", {}).get(field)
            if not value:
                continue
            source = Path(value).resolve()
            if source.is_file() and source not in seen:
                files.append({"name": f"Group {group} {label}{source.suffix}", "path": str(source)})
                seen.add(source)
    return files


def _pack_group_attachments(portable, payload, attachments):
    """Carry forward the latest group clips, including changes recorded in the library."""
    for group, entry in attachments.items():
        options = payload.setdefault("renderGroupOptions", {}).setdefault(group, {})
        revision = entry.get("revision", 0)
        if revision < options.get("attachmentRevision", 0):
            continue
        previous_clip = options.get("clip") or {}
        clip = dict(entry.get("clip") or {})
        for key in ("path", "preview_path"):
            if not clip.get(key):
                continue
            source = Path(clip[key])
            archive_key = "groupArchive_" + key
            member = previous_clip.get(archive_key)
            if clip[key] != previous_clip.get(key) or member not in portable.namelist():
                member = f"grouped-assets/transfer-{uuid4().hex}{source.suffix.lower()}"
                portable.write(source, member)
            clip[key] = member
            clip[archive_key] = member
        options.update(clip=clip, attachmentRevision=revision)


def _write_portable_project(target, record):
    source = Path(record["projectPath"])
    if not zipfile.is_zipfile(source):
        with tempfile.TemporaryDirectory(prefix=".legacy-project-", dir=target.parent) as folder:
            temporary = Path(folder)
            _read_manifest(source, None)
            payload = read_project(source)
            segments = project_segments(payload, "legacy", temporary)
            payload["frames"] = [segment.to_dict() for segment in segments]
            if payload.get("conditioningAudio"):
                audio = payload["conditioningAudio"]
                audio["clips"] = project_audio_clips(audio, "legacy", temporary)
            normalized = temporary / "normalized.LTXD"
            save_project_archive(normalized, payload, segments)
            _write_portable_project(target, {**record, "projectPath": str(normalized)})
        return
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(target, "w") as portable:
        payload = _read_manifest(source, original)
        for member in dict.fromkeys(original.namelist()):
            if member != MANIFEST and not member.startswith("library-transfer/"):
                with original.open(member) as stream:
                    _copy_to_archive(portable, member, stream)

        _pack_group_attachments(portable, payload, record.get("groupAttachments") or {})
        library = {key: record[key] for key in LIBRARY_FIELDS if key in record}
        preview = record.get("previewVideoPath")
        if preview:
            name = record.get("previewVideoName") or Path(preview).name
            member = "library-transfer/preview/" + safe_media_filename(name, "Preview", suffix=Path(preview).suffix)
            portable.write(preview, member)
            library.update(previewVideoName=name, archivePreviewVideo=member)
        library["projectFiles"] = []
        for index, file in enumerate(_project_files(record, preview)):
            source_file = Path(file["path"])
            name = file.get("name") or source_file.name
            member = f"library-transfer/files/{index}/" + safe_media_filename(name, "Attachment", suffix=source_file.suffix)
            portable.write(source_file, member)
            library["projectFiles"].append({"name": name, "archiveFile": member})
        payload["library"] = library
        payload.pop("downloadDirectory", None)
        payload.pop("videoRenderCache", None)
        portable.writestr(MANIFEST, json.dumps(payload, ensure_ascii=False), compress_type=zipfile.ZIP_DEFLATED)


def export_library_archive(target: Path, records: list[dict], collection: str, orders: dict[str, list[str]]) -> None:
    """Write a portable project or collection atomically."""
    with tempfile.TemporaryDirectory(prefix=".director-export-", dir=target.parent) as folder:
        temporary = Path(folder)
        output = temporary / target.name
        if collection or len(records) > 1:
            with tarfile.open(output, "w") as bundle:
                members = []
                for index, record in enumerate(records):
                    name = safe_media_filename(record["name"] + ".LTXD", "Project")
                    project = temporary / f"{index + 1:04d}-{name}"
                    _write_portable_project(project, record)
                    member = "projects/" + project.name
                    entry = tarfile.TarInfo(member)
                    entry.size = project.stat().st_size
                    with project.open("rb") as stream:
                        bundle.addfile(entry, stream)
                    members.append(member)
                    project.unlink()
                manifest = json.dumps({
                    "collection": collection, "projects": members, "orders": orders,
                }).encode("utf-8")
                entry = tarfile.TarInfo(COLLECTION_MANIFEST)
                entry.size = len(manifest)
                bundle.addfile(entry, io.BytesIO(manifest))
        else:
            _write_portable_project(output, records[0])
        os.replace(output, target)


def _import_project(source, staging, root, destination_collection, *, source_collection="", collections=None, name=None):
    project_id = uuid4().hex
    filename = f"{project_id}.LTXD"
    staged = staging / filename
    if source.parent == staging:
        source.rename(staged)
    else:
        shutil.copyfile(source, staged)
    with zipfile.ZipFile(staged) if zipfile.is_zipfile(staged) else nullcontext() as archive:
        payload = _read_manifest(staged, archive)
        library = payload.get("library") or {}
        collection = destination_collection
        if source_collection:
            original = library.get("collection") or ""
            if original != source_collection and not original.startswith(source_collection + COLLECTION_SEPARATOR):
                raise ValueError("The project is outside the exported collection.")
            for child in original[len(source_collection):].split(COLLECTION_SEPARATOR)[1:]:
                collection = _merge_collection(collection, child, collections)
        record = {key: library[key] for key in LIBRARY_FIELDS if key in library}
        record.update(id=project_id, name=library.get("name") or name or source.stem,
                      collection=collection, projectPath=str(root / filename),
                      projectType=payload.get("projectType", ""), downloadDirectory="")
        normalize_project_labels(record)
        record["notes"] = normalize_notes(record.get("notes", []))
        record.setdefault("archived", False)
        record.setdefault("segmentCount", len(payload.get("frames", [])))

        def restore_attachment(member, folder, name):
            destination = Path(folder) / (project_id + "_" + uuid4().hex[:8] + "_" +
                                           safe_media_filename(name, "Attachment", suffix=Path(member).suffix))
            (staging / destination.parent).mkdir(exist_ok=True)
            with archive.open(member) as incoming, (staging / destination).open("wb") as outgoing:
                shutil.copyfileobj(incoming, outgoing, length=1024 * 1024)
            return str(root / destination)

        if archive and library.get("archivePreviewVideo"):
            member = library["archivePreviewVideo"]
            name = library.get("previewVideoName") or Path(member).name
            record.update(previewVideoName=name, previewVideoPath=restore_attachment(member, "previews", name))
        record["projectFiles"] = []
        if archive:
            for file in library.get("projectFiles") or []:
                if isinstance(file, dict) and file.get("archiveFile"):
                    member = file["archiveFile"]
                    name = file.get("name") or Path(member).name
                    record["projectFiles"].append({"name": name, "path": restore_attachment(member, "project_files", name)})
        (staging / f"{project_id}.meta.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return str(library.get("id") or ""), project_id


def _existing_collections(root: Path) -> dict[str, str]:
    collections = {}
    for path in root.glob("*.meta.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            parts = str(record.get("collection") or "").split(COLLECTION_SEPARATOR)
            for depth in range(1, len(parts) + 1):
                collection = COLLECTION_SEPARATOR.join(parts[:depth])
                collections[collection.casefold()] = collection
        except (OSError, ValueError, AttributeError):
            continue
    return collections


def _merge_collection(parent: str, name: str, collections: dict[str, str]) -> str:
    path = COLLECTION_SEPARATOR.join(part for part in (parent, name) if part)
    return collections.setdefault(path.casefold(), path)


def _tar_entry(bundle, member):
    entry = bundle.getmember(member)
    if not entry.isfile():
        raise ValueError(f"Expected a file in the project tarball: {entry.name}")
    return bundle.extractfile(entry)


def import_library_archive(source: Path, root: Path, collection: str) -> tuple[int, dict[str, list[str]]]:
    """Give imported projects new identities and commit the transfer as a unit."""
    with tempfile.TemporaryDirectory(prefix=".director-import-", dir=root) as folder:
        staging = Path(folder)
        orders = {}
        if source.suffix.casefold() != ".ltxd":
            with tarfile.open(source, "r:*") as bundle:
                entries = bundle.getmembers()
                manifest = {}
                if any(entry.name == COLLECTION_MANIFEST for entry in entries):
                    with _tar_entry(bundle, COLLECTION_MANIFEST) as stream:
                        manifest = json.load(stream)
                original = manifest.get("collection", "")
                members = manifest.get("projects", [
                    entry.name for entry in entries if entry.isfile() and entry.name.casefold().endswith(".ltxd")
                ])
                if not isinstance(original, str) or not isinstance(members, list) or not members:
                    raise ValueError("The tarball contains no Prompt Director projects.")
                collections = _existing_collections(root) if original else {}
                if original:
                    collection = _merge_collection(collection, original.split(COLLECTION_SEPARATOR)[-1], collections)
                project_keys = {}
                for member in members:
                    if not isinstance(member, str) or not member.casefold().endswith(".ltxd"):
                        raise ValueError("The tarball contains an invalid project entry.")
                    incoming_file = staging / "incoming.LTXD"
                    with _tar_entry(bundle, member) as incoming, incoming_file.open("wb") as outgoing:
                        shutil.copyfileobj(incoming, outgoing, length=1024 * 1024)
                    old_id, new_id = _import_project(
                        incoming_file, staging, root, collection, source_collection=original, collections=collections,
                        name=Path(member).stem,
                    )
                    project_keys[f"project:{old_id}"] = f"project:{new_id}"

                def rebase(path):
                    if path != original and not path.startswith(original + COLLECTION_SEPARATOR):
                        return None
                    target = collection + path[len(original):]
                    return collections.get(target.casefold())

                for path, entries in manifest.get("orders", {}).items():
                    target = rebase(path)
                    if not target:
                        continue
                    orders[target] = []
                    for entry in entries:
                        key = project_keys.get(entry)
                        if entry.startswith("collection:"):
                            child = rebase(entry.removeprefix("collection:"))
                            key = f"collection:{child}" if child else None
                        if key:
                            orders[target].append(key)
        else:
            members = [source]
            _import_project(source, staging, root, collection)

        installed = []
        try:
            for file in sorted(staging.rglob("*"), key=lambda path: path.name.endswith(".meta.json")):
                if file.is_file():
                    destination = root / file.relative_to(staging)
                    destination.parent.mkdir(exist_ok=True)
                    os.replace(file, destination)
                    installed.append(destination)
        except OSError:
            for file in installed:
                file.unlink(missing_ok=True)
            raise
    return len(members), orders


def import_library_archives(sources: list[Path], root: Path, collection: str):
    """Import mixed selections, retaining successful transfers if a file fails."""
    count, orders, errors = 0, {}, []
    for source in sources:
        try:
            imported, positions = import_library_archive(source, root, collection)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, tarfile.TarError, zipfile.BadZipFile) as error:
            errors.append(f"{source.name}: {error}")
            continue
        count += imported
        for path, entries in positions.items():
            orders.setdefault(path, []).extend(entries)
    return count, orders, errors
