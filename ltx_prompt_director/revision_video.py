"""Director metadata and cached movie fingerprints. All media I/O runs on disk workers."""

import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import RLock

from .revision_store import atomic, encode, VIDEO

TAG = "director_project"
ATTR = "user.director.video_hash"
_LOCK = RLock()


def clean(value):
    if isinstance(value, dict):
        return {
            k: clean(v)
            for k, v in value.items()
            if not re.search(
                r"(password|secret|authorization|api_?key|access_?token|hf_token|credential|^token$)", k, re.I
            )
            and k not in value.get("inlineAssets", {})
            and k not in ("thumbnailData", "thumbnail")
            and not (isinstance(v, str) and v.startswith("data:") and ";base64," in v[:128])
        }
    if isinstance(value, list):
        return [clean(item) for item in value]
    return value


def stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_dev, stat.st_ino]


def fingerprint(path, directory=None):
    path = Path(path).resolve()
    identity = stamp(path)
    directory = Path(directory or path.parent)
    side = directory / "VideoHash.md5"
    with _LOCK:
        try:
            fallback = json.loads(side.read_text())
            if not isinstance(fallback, dict):
                fallback = {}
        except (ValueError, OSError):
            fallback = {}
        try:
            attr = json.loads(os.getxattr(path, ATTR))
        except (AttributeError, OSError, ValueError):
            attr = {}
        for entry in (attr, fallback.get(str(path))):
            if (
                isinstance(entry, dict)
                and entry.get("stamp") == identity
                and entry.get("version") == 1
                and entry.get("sha256")
                and entry.get("quick")
            ):
                return {**entry, "path": str(path)}
    size = identity[0]
    quick = hashlib.md5(str(size).encode(), usedforsecurity=False)
    full = hashlib.sha256()
    with path.open("rb") as stream:
        for offset in (0, max(0, (size - 65536) // 2), max(0, size - 65536)):
            stream.seek(offset)
            quick.update(stream.read(65536))
        stream.seek(0)
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            full.update(block)
    if stamp(path) != identity:
        raise OSError("Video changed while hashing")
    entry = dict(stamp=identity, version=1, quick=quick.hexdigest(), sha256=full.hexdigest())
    try:
        os.setxattr(path, ATTR, encode(entry))
    except (AttributeError, OSError):
        with _LOCK:
            try:
                try:
                    values = json.loads(side.read_text())
                except (OSError, ValueError):
                    values = {}
                atomic(side, {**(values if isinstance(values, dict) else {}), str(path): entry})
            except OSError:
                pass
    return {**entry, "path": str(path)}


def find_outputs(payload, folder, key):
    known = {}

    def add(path, group=None):
        if path and Path(path).suffix.lower() in VIDEO and path not in known:
            try:
                known[path] = dict(fingerprint(path, folder), group=group)
            except OSError:
                pass

    for group, opts in payload.get("renderGroupOptions", {}).items():
        add((opts.get("clip") or {}).get("path"), group)
    for group, item in payload.get("videoRenderCache", {}).items():
        if isinstance(item, dict):
            add((item.get("result") or {}).get("path"), group)
    library = payload.get("library", {})
    add(library.get("previewVideoPath"))
    for group, item in library.get("groupAttachments", {}).items():
        add((item.get("clip") or {}).get("path"), group)
    return list(known.values())


def embedded(path):
    import av

    try:
        with av.open(
            str(path), options={"protocol_whitelist": "file", "format_whitelist": "mov,matroska,webm,avi"}
        ) as source:
            raw = next((v for k, v in source.metadata.items() if k.lower() == TAG), "")
        if not raw or len(raw) > 32 * 1024**2:
            return None
        data = json.loads(raw)
        if data.get("format") != "director-project-v1":
            return None
        payload = data["project"]
        if payload.get("app") != "ltx-director-director" or not isinstance(payload["frames"], list):
            return None
        return data
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def embed(source, dest, payload, guid, revision, group, job_id):
    from .bake_export import ffmpeg_path

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    data = dict(
        format="director-project-v1",
        projectGuid=guid,
        revisionGuid=revision,
        group=group,
        job=job_id,
        project=clean(payload),
    )
    cursor = 0
    data["authoredFrames"] = []
    for segment in payload.get("frames", []):
        count = max(1, round(float(segment.get("duration") or 0) * 24))
        data["authoredFrames"].append(
            dict(
                id=segment.get("id"),
                group=segment.get("render_group", 0),
                start=cursor,
                endExclusive=cursor + count,
            )
        )
        cursor += count
    raw = encode(data)
    if len(raw) > 32 * 1024**2:
        raise ValueError("Project metadata exceeds 32 MiB.")
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        tag = Path(temp) / "tags.txt"
        tag.write_bytes(b";FFMETADATA1\ndirector_project=" + re.sub(rb"([\\;#=])", rb"\\\1", raw) + b"\n")
        out = Path(temp) / dest.name
        args = [
            ffmpeg_path(),
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(source),
            "-f",
            "ffmetadata",
            "-i",
            str(tag),
            "-map",
            "0",
            "-c",
            "copy",
            "-map_metadata",
            "1",
        ]
        if dest.suffix.lower() in (".mov", ".mp4", ".m4v"):
            args += ["-movflags", "use_metadata_tags+faststart"]
        subprocess.run(args + [str(out)], check=True, capture_output=True)
        if embedded(out) != data:
            raise ValueError("Video project metadata verification failed")
        os.replace(out, dest)


def attach(payload, path, group):
    if group is None:
        payload.setdefault("library", {})["previewVideoPath"] = str(path)
        return
    opts = payload.setdefault("renderGroupOptions", {}).setdefault(str(group), {})
    previous = opts.get("clip") or {}
    if previous.get("path") != str(path) and Path(path).is_file():
        from .shot_sequence import probe

        info = probe(path)
        previous = dict(
            duration=info["frames"] / 24,
            source_duration=info["frames"] / 24,
            media_duration_frames=info["frames"],
            trim_start=0,
        )
    opts["clip"] = {**previous, "path": str(path), "name": Path(path).name}
    payload.setdefault("library", {}).setdefault("groupAttachments", {})[str(group)] = dict(
        clip=copy.deepcopy(opts["clip"]), revision=opts.get("attachmentRevision", 0)
    )


def movie_project(path):
    data = embedded(path)
    if not data:
        raise ValueError("No readable Director project in this video")
    payload = data["project"]
    payload.update(projectGuid=data["projectGuid"], revisionGuid=data["revisionGuid"])
    attach(payload, path, data.get("group"))
    return payload
