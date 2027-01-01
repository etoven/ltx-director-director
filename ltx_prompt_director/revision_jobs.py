"""Immutable submission snapshots and per-group run folders."""

import copy
from . import project_paths as paths
from datetime import datetime, timezone
from pathlib import Path
from .library_folders import library_root

from .group_storage import catalog, bind, run_for, input_dir, finalize, snapshot_inputs
from .revision_store import (

    atomic,
    freeze_assets,
    index_output,
    layout,
    lock,
    master,
    migrate_master,
    new_record,
    read,
    reconstruct,
    safe_title,
    save,
    state_from,
    uid,
    write_record,
)
from .revision_assets import compact, project_root, rewrite_manifest
from .revision_video import embed, fingerprint


def archive_for(inputs):
    path = inputs.parent / "Group.LTXD"
    return path if path.is_file() else inputs / "project.ltxd"


def group_only(payload, group):
    from .timeline_groups import group_audio

    group = int(group)
    frames = payload.get("frames", [])
    selected = [f for f in frames if int(f.get("render_group", 0)) == group]
    if not selected:
        raise ValueError("Cannot identify the submitted timeline group")
    start = round(sum(f.get("duration", 0) for f in frames[: frames.index(selected[0])]) * 24)
    end = start + round(sum(f.get("duration", 0) for f in selected) * 24)
    options = payload.get("renderGroupOptions", {}).get(str(group), {})
    payload.update({k: v for k, v in options.get("context", {}).items() if k != "output"})
    ids = {f.get("id") for f in selected}
    for f in selected:
        f["render_group"] = 0
    authoring = [
        f
        for f in payload.get("groupedSequence", {}).get("authoring", [])
        if f.get("render_group", 0) == group
    ]
    for f in authoring:
        f["render_group"] = 0
    payload.update(
        frames=selected,
        renderGroupOptions={"0": options},
        activeRenderGroup=0,
        sourceGroup=group,
        videoRenderCache={},
        videoExtensions=0,
        combinedSources=[v for v in payload.get("combinedSources", []) if v.get("shotId") in ids],
        groupedSequence={"authoring": authoring} if authoring else {},
        promptTemplateStates={
            key.rsplit(":", 1)[0] + ":0": v
            for key, v in payload.get("promptTemplateStates", {}).items()
            if key.endswith(":" + str(group))
        },
    )
    audio = payload.get("conditioningAudio")
    if audio and len(frames) != len(selected):
        audio["clips"] = group_audio(audio.get("clips", []), start, end)
    return payload


def submission(directory, metadata_path, project, segments, spec, source=None, when=None):
    from .project_archive import ensure_project_reference_images

    root = paths.library_parent(metadata_path)
    meta = read(metadata_path, {})
    key = meta.get("id") or metadata_path.name.removesuffix(".meta.json")
    meta.setdefault("id", key)
    meta.setdefault("name", spec.get("project_name") or "Project")
    folder = layout(root, meta)
    with lock(folder):
        if not (folder / "Project.LTXD").exists():
            save(root, meta, copy.deepcopy(project), copy.deepcopy(segments), relocate=False)
        migrate_master(folder)
        anchor = master(folder)
        group = int(spec.get("source_group") or 0)
        if source and project_root(source) == folder:
            origin = read(run_for(source.resolve()) / "Revision.json")
            state = reconstruct(folder, origin["backupGuid"])
            group = origin["group"]
        else:
            value = copy.deepcopy(project)
            value.setdefault("library", copy.deepcopy(anchor.get("library", {})))
            ensure_project_reference_images(value, folder / "Assets" / "References")
            state = freeze_assets(folder, value)
        name = (
            state.get("renderGroupOptions", {}).get(str(group), {}).get("groupName")
            or f"Group {group + 1:02d}"
        )
        bind(folder,project if project and not source else anchor)
        run, row = new_record(
            folder,
            state,
            anchor["historyHead"],
            state_from(anchor),
            "Submitted · " + name,
            "submission",
            group=group,
            revision=anchor["revisionGuid"],
            when=when,
        )
        row["groupName"] = run.parents[1].name
        write_record(run, row)
        if reconstruct(folder, row["backupGuid"]) != state:
            raise ValueError("Cannot verify submitted revision")
        ident = paths.job_id(directory)
        job = run
        row['jobId'] = ident
        row['groupGuid']=next((key for key,item in catalog(folder)['groups'].items()
                              if item['name']==run.parents[1].name),None)
        write_record(job,row)
        if directory.exists() and not (directory/'Revision.json').exists():
            for path in directory.iterdir():
                if (job/path.name).exists():
                    raise FileExistsError(job/path.name)
                path.rename(job/path.name)
            directory.rmdir()
        paths.index(root, 'jobs', ident, job)
        spec["submission"] = row["backupGuid"]
        spec["source_group"] = group
        spec["projectGuid"] = row["projectGuid"]
        return job


def publish_group(directory, folder):
    inputs = input_dir(directory)
    archive = inputs / "project.ltxd"
    from .revision_assets import ProjectZip

    with ProjectZip(archive) as group:
        import json

        payload = json.loads(group.read("project.json"))
    payload["submission"] = read(run_for(directory.resolve()) / "Revision.json")["backupGuid"]
    compact(archive, folder, payload)
    archive.replace(directory / "Group.LTXD")
    for name, dest in [("job.json", "Job.json"), ("prompt.txt", "Prompt.txt")]:
        path = inputs / name
        path.rename(directory / dest)
    spec = read(directory / "Job.json")
    spec["project_file"] = "../Group.LTXD"
    if "request" in spec:
        spec["request"]["prompt_file"] = "../Prompt.txt"
    spec['storageJobId'] = paths.job_id(directory)
    atomic(directory / "Job.json", spec)
    snapshot_inputs(directory,folder)


def video_destination(directory, source):
    return directory.resolve() / "Outputs" / ("Output" + Path(source).suffix.lower())


def prepare_output(directory, source, destination=None):
    folder = project_root(directory)
    run = run_for(directory.resolve())
    row = read(run / "Revision.json")
    state = paths.resolve_saved(reconstruct(folder, row["backupGuid"]),library_root(folder))
    job = read(directory / "Job.json", {})
    request = job.get("request", {})
    state["renderSettings"] = {
        k: request[k]
        for k in ("width", "height", "duration", "seed", "frame_count", "steps", "fps")
        if k in request
    }
    state["renderSettings"]["profile"] = {
        k: v
        for k, v in request.get("profile", {}).items()
        if k in ("video_variant", "video_steps", "video_seed", "video_sampler", "video_model")
    }
    if (directory / "Prompt.txt").is_file():
        state["renderSettings"]["prompt"] = (directory / "Prompt.txt").read_text()
    revision = row["backupGuid"]
    dest = destination or video_destination(directory, source)
    from .revision_video import embedded
    from shutil import copyfile

    dest.parent.mkdir(parents=True, exist_ok=True)
    original = embedded(source)
    if original and original["revisionGuid"] == revision and original["projectGuid"] == row["projectGuid"]:
        dest.parent.mkdir(exist_ok=True, parents=True)
        if Path(source).resolve() != dest.resolve():
            copyfile(source, dest)
    else:
        embed(source, dest, state, row["projectGuid"], revision, row["group"], paths.job_id(directory))
    return dest


def completed(directory, dest):
    folder = project_root(directory)
    run = run_for(directory.resolve())
    from .revision_migration import organize

    organize(directory)
    output = fingerprint(dest, run)
    with lock(folder):
        row = read(run / "Revision.json")
        row.update(
            output=output,
            kind="render",
            date=datetime.now(timezone.utc).isoformat(),
            title="Created automatically after render",
            revisionGuid=row["backupGuid"],
        )
        write_record(run, row)
        published = finalize(folder,directory,paths.job_id(directory))
        if published != directory:
            run = published
            output['path'] = str(published/dest.relative_to(directory))
            write_record(run,row)
        index_output(folder, run, output)
        payload = master(folder)
        meta = read(folder / "Project.meta.json", {})
        outputs = [v for v in payload.get("outputVideos", []) if str(v.get("group")) != str(row["group"])]
        outputs.append(dict(output, group=row["group"]))
        for record in (payload, meta):
            record.update(revisionGuid=row["revisionGuid"], outputVideos=outputs)
        rewrite_manifest(folder / "Project.LTXD", payload)
        atomic(folder / "Project.meta.json", meta)
    return output


def final_bake(operation, args, root, meta, payload, segments):
    """A stitched export is a project asset, not an additional group render."""
    from .group_storage import copy_file
    folder = layout(root,meta)
    with lock(folder):
        if not (folder/'Project.LTXD').is_file():
            save(root,meta,copy.deepcopy(payload),copy.deepcopy(segments),relocate=False)
        anchor = master(folder)
        state = freeze_assets(folder,copy.deepcopy(payload))
    result = operation(*args)
    source = Path(args[2])
    revision = uid()
    embed(source,source,state,anchor['projectGuid'],revision,None,revision)
    with lock(folder):
        dest = folder/'Assets'/'Exports'/revision/source.name
        copy_file(source,dest)
        output = dict(fingerprint(dest,dest.parent),group=None)
        anchor = master(folder)
        current = read(folder/'Project.meta.json')
        for record in (anchor,current):
            record.update(revisionGuid=revision,outputVideos=[
                *[v for v in record.get('outputVideos',[]) if v.get('group') is not None],output])
        rewrite_manifest(folder/'Project.LTXD',anchor)
        atomic(folder/'Project.meta.json',current)
    return result
