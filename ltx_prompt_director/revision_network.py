"""Incremental client-authored backups on the existing Director render connection."""

import copy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID
import zipfile

from .revision_store import (
    apply,
    atomic,
    database,
    diff,
    digest,
    encode,
    lock,
    master,
    new_record,
    read,
    reconstruct,
    records,
    state_from,
    write_record,
    index_output,
)
from .group_storage import bind,run_for,finalize,input_dir,resolve,snapshot_inputs
from .revision_assets import compact, project_root, write_managed, ProjectZip
from .revision_video import fingerprint, clean
from .network_render import CHUNK, MAX_FILE, json_message, receive_json

FEATURE = "project-revisions-v1"


def put(connection, value):
    raw = encode(value)
    if len(raw) > 32 * 1024**2:
        raise ValueError("Project metadata too large")
    json_message(connection, dict(length=len(raw)))
    for start in range(0, len(raw), CHUNK):
        connection.send(raw[start : start + CHUNK])


def get(connection):
    left = receive_json(connection, 180).get("length", 0)
    if not 0 < left <= 32 * 1024**2:
        raise ValueError("Missing project metadata")
    raw = bytearray()
    while left:
        block = connection.recv(timeout=60)
        if not isinstance(block, bytes) or not 0 < len(block) <= left:
            raise ValueError("Invalid project metadata")
        raw.extend(block)
        left -= len(block)
    return json.loads(raw)


def file_hash(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(CHUNK), b""):
            result.update(chunk)
    return result.hexdigest()


def send_backup(connection, directory, cancel, uploads=None):
    from .project_paths import job_id
    folder = project_root(directory)
    run = run_for(directory.resolve())
    row = read(run / "Revision.json")
    target = row["backupGuid"]
    state = reconstruct(folder, target)
    hello = receive_json(connection, 120)
    if hello.get("type") != "backup":
        raise ValueError(hello.get("message", "Host cannot verify the project backup"))
    base = hello.get("base")
    previous = reconstruct(folder, base) if base else None
    if base and digest(previous) != hello.get("hash"):
        raise ValueError("Client and host revision anchors differ")
    objects = {}

    def asset(path):
        path = Path(path).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            raise ValueError("Invalid backup asset")
        key = file_hash(path) + path.suffix.lower()
        objects[key] = path
        return key

    def walk(value):
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, str) and value.startswith(str(folder) + "/") and len(value) < 4096:
            path = resolve(folder,Path(value))
            if path.is_file() and path.resolve().is_relative_to(folder):
                files[value] = asset(path)

    files = {}
    walk(state)
    with lock(folder):
        group_file = directory / "Group.LTXD"
        compact(group_file, folder)
        with zipfile.ZipFile(group_file) as z:
            group = json.loads(z.read("project.json"))
            links = json.loads(z.read("shared-members.json"))
            for entry in links.values():
                entry[0] = "Assets/" + asset(resolve(folder,folder / entry[0]))
    # Dispatch media may also be archived project originals. Reuse the same
    # verified host file without transmitting another copy.
    shared = {}
    for upload, source in (uploads or {}).items():
        path = Path(source)
        key = file_hash(path) + path.suffix.lower()
        if key in objects:
            shared[upload] = key
    put(
        connection,
        dict(
            shared=shared,
            target=target,
            group=row["group"],
            revision=row["revisionGuid"],
            job=job_id(directory),
            seed=state if not base else None,
            edits=list(diff(previous, state)) if base else [],
            stateHash=digest(state),
            files=files,
            objects=list(objects),
            groupPayload=clean(group),
            links=links,
            spec=clean(read(directory / "Job.json")),
            prompt=(directory / "Prompt.txt").read_text(),
            segments=clean(read(input_dir(directory)/"segments.json")),
        ),
    )
    needed = get(connection)
    for key in needed:
        path = objects[key]
        size = path.stat().st_size
        json_message(connection, dict(size=size))
        with path.open("rb") as stream:
            while chunk := stream.read(CHUNK):
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Network render cancelled.")
                connection.send(chunk)
    if receive_json(connection, 180).get("verified") != target:
        raise ValueError("Network backup could not be verified")
    return shared


def receive_backup(connection, root, guid):
    guid = UUID(guid).hex
    folder = root / ("Network [" + guid + "]")
    assets = folder / "Assets"
    assets.mkdir(parents=True, exist_ok=True)
    with lock(folder):
        current = master(folder) if (folder / "Project.LTXD").exists() else {}
        base = current.get("historyHead")
        old = state_from(current) if base else None
        json_message(connection, dict(type="backup", base=base, hash=digest(old)))
        data = get(connection)
        target = UUID(data["target"]).hex
        group = int(data["group"])
        job_id = UUID(data["job"]).hex
        state = apply(copy.deepcopy(old), data["edits"]) if base else data["seed"]
        if digest(state) != data["stateHash"] or state_from(state) != state:
            raise ValueError("Invalid client revision")
        needed = []
        if len(data["objects"]) > 16384:
            raise ValueError("Too many project files")
        for name in data["objects"]:
            if not re.fullmatch(r"[0-9a-f]{64}(?:\.[a-z0-9]{1,12})?", name):
                raise ValueError("Invalid asset identifier")
            path = assets / name
            if not path.exists() or file_hash(path) != name[:64]:
                needed.append(name)
        put(connection, needed)
        for name in needed:
            left = receive_json(connection, 60)["size"]
            if not 0 <= left <= MAX_FILE:
                raise ValueError("Invalid backup size")
            with tempfile.NamedTemporaryFile(dir=assets, delete=False) as out:
                temp = Path(out.name)
                try:
                    while left:
                        block = connection.recv(timeout=90)
                        if not isinstance(block, bytes) or not 0 < len(block) <= min(CHUNK, left):
                            raise ValueError("Invalid asset block")
                        out.write(block)
                        left -= len(block)
                    out.flush()
                    os.fsync(out.fileno())
                    out.close()
                    if file_hash(temp) != name[:64]:
                        raise ValueError("Damaged project asset")
                    temp.replace(assets / name)
                finally:
                    temp.unlink(missing_ok=True)
        allowed = set(data["objects"])
        if any(v not in allowed for v in data["files"].values()):
            raise ValueError("Missing project media")
        for name, (relative, size, crc) in data["links"].items():
            if relative not in {"Assets/" + v for v in allowed} or (folder / relative).stat().st_size != size:
                raise ValueError("Invalid group media")
        bind(folder,state)
        existing = records(folder).get(target)
        if existing:
            run = existing.parent
            if read(existing)["stateHash"] != digest(state):
                raise ValueError("Conflicting client submission")
        else:
            run, row = new_record(
                folder,
                state,
                base,
                old,
                "Network submission",
                "submission",
                key=target,
                group=group,
                revision=UUID(data["revision"]).hex,
            )
        if not base:
            write_managed(
                folder / "Project.LTXD",
                dict(state, historyHead=target, projectGuid=guid, revisionGuid=data["revision"]),
                {},
            )
        if existing and run.parent.name!='.pending':
            raise ValueError('This submission already has a retained job. Submit a new revision.')
        job = run
        row = read(run/'Revision.json')
        row['jobId'] = job_id
        write_record(run,row)
        job.mkdir(parents=True, exist_ok=True)
        write_managed(job / "Group.LTXD", data["groupPayload"], data["links"])
        atomic(job / "Job.json", data["spec"])
        atomic(job / "Prompt.txt", data["prompt"].encode())
        atomic(job / "Inputs/segments.json", data["segments"])
        atomic(job / "AssetMap.json", data["files"])
        with ProjectZip(job / "Group.LTXD") as archive:
            for name in data["links"]:
                with archive.open(name) as f:
                    f.read(1)
        if digest(reconstruct(folder, target)) != data["stateHash"]:
            raise ValueError("Host could not reconstruct submitted project")
        from .network_render import MEDIA

        shared = data.get("shared", {})
        if any(name not in allowed or Path(name).suffix not in MEDIA for name in shared.values()):
            raise ValueError("Invalid shared network input")
        atomic(job / "SharedInputs.json", shared)
        snapshot_inputs(job,folder)
        json_message(connection, dict(verified=target))
        return job


def host_result(job, result):
    from .revision_jobs import prepare_output

    output = prepare_output(job, result["path"])
    from .project_paths import job_id
    folder=project_root(job)
    run = finalize(folder,job,job_id(job),category='network-inputs')
    output = run/output.relative_to(job)
    row = read(run / "Revision.json")
    from datetime import datetime, timezone
    from .revision_migration import organize

    organize(run)
    row.update(
        kind="render",
        title="Network render",
        revisionGuid=row["backupGuid"],
        date=datetime.now(timezone.utc).isoformat(),
        output=fingerprint(output, run),
    )
    write_record(run, row)
    index_output(folder, run, row["output"])
    from .group_storage import translate
    source = Path(translate(result["path"],job,run))
    if source.parent == run and source != output:
        source.unlink(missing_ok=True)
    return {**translate(result,job,run), "path": str(output)}


def send_matches(connection, root, message):
    from .ui import project_library_path

    rows = []
    for base in (root, project_library_path()):
        if not (base / "VideoIndex.sqlite").exists():
            continue
        with database(base) as db:
            for run, path in db.execute(
                "SELECT run,path FROM videos WHERE quick=? AND full=?", (message["quick"], message["sha256"])
            ):
                run = Path(run)
                row = read(run / "Revision.json")
                if (
                    not row
                    or not Path(path).is_file()
                    or fingerprint(path, run)["sha256"] != message["sha256"]
                ):
                    continue
                row.pop("changes", None)
                row.update(remoteProject=reconstruct(project_root(run), row["backupGuid"]))
                rows.append(row)
    put(connection, rows)


def remote_matches(peers, token, path):
    from websockets.sync.client import connect
    from websockets.exceptions import WebSocketException

    for peer in peers:
        if FEATURE not in peer.get("features", []):
            continue
        try:
            with connect(
                peer["url"], open_timeout=3, close_timeout=1, max_size=CHUNK * 2, proxy=None
            ) as connection:
                json_message(
                    connection,
                    dict(
                        type="find-revision",
                        token=peer["token"],
                        quick=token["quick"],
                        sha256=token["sha256"],
                    ),
                )
                for row in get(connection):
                    row.update(projectName=peer["name"], output={"path": path})
                    yield row
        except (ConnectionError, OSError, ValueError, KeyError, TimeoutError, WebSocketException):
            continue
