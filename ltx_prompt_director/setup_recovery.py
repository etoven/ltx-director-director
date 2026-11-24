"""Recover missing files referenced by setup metadata without editing the source library."""

import hashlib
from pathlib import Path

from .missing_media import orphan_file


def repair_setup_record(relative, document, available, replace):
    if not isinstance(document, dict):
        return False
    updated = False

    def repair(record, key, *, kind=None, name_key=None, frames=24, project_type=None):
        nonlocal updated
        value = record.get(key)
        if not isinstance(value, str) or not value or available(Path(value)):
            return
        target = replace(Path(value), kind=kind, frames=frames, project_type=project_type)
        record[key] = str(target)
        if name_key and record.get(name_key):
            record[name_key] = Path(record[name_key]).stem + target.suffix
        updated = True

    if relative.parts[0] == "projects" and relative.name.endswith(".meta.json"):
        repair(document, "projectPath", project_type=document.get("projectType") or "ltx")
        repair(document, "previewVideoPath", kind="video", name_key="previewVideoName")
        for entry in document.get("projectFiles", document.get("workflowFiles")) or []:
            if isinstance(entry, dict):
                repair(entry, "path", name_key="name")
        for entry in (document.get("groupAttachments") or {}).values():
            if not isinstance(entry, dict):
                continue
            clip = entry.get("clip") or {}
            frames = int(clip.get("trim_start") or 0) + round(float(clip.get("duration") or 1) * 24)
            repair(clip, "path", kind="video", frames=frames)
            repair(clip, "preview_path", kind="preview")
    elif relative.as_posix() == "media-catalog.json":
        for entry in document.get("entries", []):
            if isinstance(entry, dict):
                repair(entry, "path")
    return updated


def is_setup_record(relative):
    return (relative.parts[0] == "projects" and relative.name.endswith(".meta.json")
            or relative.as_posix() == "media-catalog.json")


def setup_placeholder(path, scratch, data_root, *, kind, frames, project_type):
    key = hashlib.sha256(str((path, kind, frames, project_type)).encode()).hexdigest()[:24]
    source = orphan_file(path, scratch, kind=kind, frames=frames, project_type=project_type)
    original = path.resolve()
    if project_type is not None and original.is_relative_to(data_root.resolve() / "projects"):
        return original.relative_to(data_root.resolve()), source
    return Path("media") / "missing-assets" / (key + source.suffix), source
