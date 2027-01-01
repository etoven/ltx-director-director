"""Resumable, conservative library upgrade. Never guess a historical job's owner."""

import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import zipfile

from .revision_assets import ProjectZip, compact, resolve_members, member_paths
from .revision_jobs import group_only, submission, publish_group
from .revision_store import (

    atomic,
    database,
    folder_for,
    index_output,
    layout,
    lock,
    master,
    migrate_master,
    read,
    reconstruct,
    write_record,
)
from .revision_video import fingerprint
from .group_storage import revision_files, resolve, run_for
from .group_migration import migrate_folder, recover_pair
from .task_progress import report_progress


def refresh_index(root,stop=None):
    from time import monotonic
    count = 0
    last = 0
    with database(root) as db:
        for run, in db.execute('SELECT DISTINCT run FROM videos').fetchall():
            if not (Path(run)/'Revision.json').is_file():
                db.execute('DELETE FROM videos WHERE run=?',(run,))
        from .library_folders import projects
        paths = (path for folder in projects(root) if folder.is_dir() and not folder.is_symlink()
                 for path in revision_files(folder))
        for count, path in enumerate(paths, 1):
            if stop and stop():
                return count-1
            if count == 1 or monotonic() - last >= .15:
                report_progress(None, f"Updating video index · revision {count:,}")
                last = monotonic()
            try:
                row = read(path)
                for item in [row.get("output"), *row.get("outputs", [])]:
                    if not item:
                        continue
                    from .revision_assets import project_root
                    folder=project_root(path)
                    file = resolve(folder,Path(item["path"])) if folder else Path(item["path"])
                    if file.is_file():
                        item = fingerprint(file, path.parent)
                    else:
                        continue
                    db.execute(
                        "INSERT OR REPLACE INTO videos VALUES(?,?,?,?)",
                        (item["quick"], item["sha256"], str(path.parent), str(file)),
                    )
            except (ValueError, OSError, KeyError, TypeError):
                continue
    return count


def organize(job):
    old_frames = job / "conditioning-frames"
    frames = job / "Conditioning"
    if old_frames.is_dir() and not old_frames.is_symlink():
        if frames.is_dir() and not any(frames.iterdir()):
            frames.rmdir()
        if not frames.exists():
            old_frames.rename(frames)
    patterns = ("tiny-*.mp4", "step-*.png", "latent-*.rgb", "preview-*.mp4")
    for source in (p for pattern in patterns for p in job.glob(pattern)):
        if source.is_symlink():
            continue
        target = job / "Previews" / source.name
        if not target.exists():
            target.parent.mkdir(exist_ok=True)
            source.rename(target)



def convert(job, root, meta_path, group, payload, archive):
    folder = folder_for(root, read(meta_path)["id"])
    resolve_members(archive, folder, payload)
    when = datetime.fromtimestamp(archive.stat().st_mtime, timezone.utc)
    spec = {"source_group": group}
    group_payload = group_only(copy.deepcopy(payload), group)
    # Only older bundles with identifiable members can be reduced automatically.
    keep = set()
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())

        def collect(value):
            if isinstance(value, dict):
                for v in value.values():
                    collect(v)
            elif isinstance(value, list):
                for v in value:
                    collect(v)
            elif isinstance(value, str) and value in names:
                keep.add(value)

        for filename in ("job.json", "segments.json"):
            collect(read(archive.parent / filename))
        keep.update(n for n in names if n.startswith("render-inputs/"))
        keep.update(n for _, _, n in member_paths(group_payload) if n)
        if any(n.startswith("library-transfer/") for n in names):
            # Preserve library-only attachments as asset references before conversion.
            from .revision_assets import store_member

            for name in names:
                if name.startswith("library-transfer/"):
                    payload.setdefault("submittedAttachments", {})[name] = str(store_member(folder, z, name))
    job = submission(job, meta_path, payload, None, spec, when=when)
    archive = job / "inputs/project.ltxd"
    run = run_for(job.resolve())
    row = read(run / "Revision.json")
    original = archive.with_suffix(".original")
    shutil.copyfile(archive, original)
    try:
        group_payload.update(projectGuid=row["projectGuid"], submission=row["backupGuid"])
        compact(archive, folder, group_payload, keep=keep)
        with ProjectZip(archive) as check:
            for name in keep:
                with check.open(name) as stream:
                    import zlib

                    crc = 0
                    for chunk in iter(lambda: stream.read(1048576), b""):
                        crc = zlib.crc32(chunk, crc)
                    if crc != check.getinfo(name).CRC:
                        raise ValueError("Group asset verification failed")
        reconstruct(folder, row["backupGuid"])
        publish_group(job, folder)
        organize(job)
        movie = job / "video.mp4"
        if movie.is_file():
            dest = job.resolve() / "Outputs" / "Output.mp4"
            dest.parent.mkdir(exist_ok=True)
            movie.rename(dest)

            output = fingerprint(dest, run)
            row.update(output=output, kind="render", revisionGuid=row["backupGuid"], title="Recovered render")
            index_output(folder, run, output)
        else:
            row.update(kind="legacy", title="Recovered submission")
        write_record(run, row)
        original.unlink()
        from .group_storage import finalize
        finalize(folder,job,row['jobId'],'Complete' if row['kind']=='render' else 'Interrupted')
    except BaseException:
        if not (job / "Group.LTXD").is_file():
            original.replace(archive)
        raise


def migrate(root, data, active, stop=None):
    import time
    started=time.time_ns()
    from .storage_cleanup import VERSION, rebuild_index, upgrade_project, finish_cleanup
    from . import project_paths as paths

    report_progress(None, "Scanning project and job folders…")
    from .storage_cleanup import running_requests
    active.update(running_requests())
    rebuild_index(root,stop)
    queue = {j['id']:j for j in read(root/'render-queue.json',{}).get('jobs',[])}
    report_path = root / "RevisionMigration.json"
    projects = list(paths.metadata_files(root))
    jobs = [
        d
        for base in ("jobs", "network-inputs", "remote")
        for d in (data / base).glob("*")
        if d.is_dir() and not d.is_symlink()
    ]
    stats = dict(storageVersion=VERSION, projects=0, jobs=0, videos=0, unresolved=[], deferred=[], reclaimed=0,
                 groups=0,assets=0,duplicates=0,review=0,recovered=0,incomplete=0,status='Organizing',startedNs=started)
    atomic(report_path,stats)
    total = len(projects) + len(jobs)
    for i, path in enumerate(projects):
        if stop and stop():
            stats['status']='Paused'
            atomic(report_path,stats)
            return stats
        report_progress(100 * i / max(1, total), f"Organizing project {i+1:,} of {len(projects):,}")
        try:
            meta = read(path)
            key = paths.component(meta["id"])
            if key in active:
                stats["deferred"].append(key)
                continue
            path=recover_pair(root,path,meta)
            archive = paths.archive(root,key)
            if not archive.exists() and str(meta.get("id", "")) == key:
                legacy = Path(meta.get("projectPath") or "")
                if legacy.parent == root and legacy.suffix.lower() == ".json" and legacy.is_file():
                    from .project_archive import read_project, project_segments
                    from .revision_store import save

                    value = read_project(legacy)
                    segments = project_segments(value, key)
                    value["frames"] = [s.to_project_dict() for s in segments]
                    save(root, meta, value, segments, "Original project")
                    archive = paths.archive(root, key)
            if (not archive.exists() or path.name not in ("Project.meta.json",key+".meta.json")
                    or archive.is_symlink() or str(meta.get("id", "")) != key):
                stats["unresolved"].append(path.name)
                continue
            folder = layout(root, meta)
            with lock(folder):
                migrate_master(folder)
                reconstruct(folder, master(folder)["historyHead"])
                upgrade_project(root,folder,key,data,active)
                try:
                    stats['stop']=stop
                    migrate_folder(folder,stats,active,queue)
                    from .local_generation import LOCAL_PROGRESS
                    from .group_storage import catalog
                    if LOCAL_PROGRESS.get():
                        LOCAL_PROGRESS.get()(dict(kind='storageMoved',folder=str(folder),moves=catalog(folder)['moves']))
                finally:
                    stats.pop('stop',None)
            if i%10==0:
                atomic(report_path,stats)
            stats["projects"] += 1
        except Exception as e:
            stats["unresolved"].append([str(path.relative_to(root)), type(e).__name__])
    if stop and stop():
        stats['status']='Paused'
        atomic(report_path,stats)
        return stats
    jobs.sort(key=lambda path: path.stat().st_mtime if path.exists() else 0, reverse=True)
    for i, job in enumerate(jobs, len(projects)):
        if stop and stop():
            stats['status']='Paused'
            atomic(report_path,stats)
            return stats
        report_progress(100 * i / max(1, total), f"Verifying backups and videos · job {i-len(projects)+1:,} of {len(jobs):,}")
        try:
            if job.name in active:
                stats["deferred"].append(job.name)
                continue
            archive = job / "inputs/project.ltxd"
            movie = job / "video.mp4"
            if movie.is_file():
                fingerprint(movie, job)
                stats["videos"] += 1
            if not archive.is_file():
                continue
            with zipfile.ZipFile(archive) as z:
                payload = json.loads(z.read("project.json"))
            key = payload.get("library", {}).get("id")
            rows = read(job / "inputs/segments.json", [])
            groups = {int(s["render_group"]) for s in rows}
            if (
                not key
                or Path(key).name != key
                or len(groups) != 1
                or key in (".", "..")
            ):
                stats["unresolved"].append(job.name)
                continue
            if key in active:
                stats["deferred"].append(job.name)
                continue
            if not paths.archive(root,key).exists():
                # A submitted client backup may outlive its library entry. Keep
                # its master archived, separate from the active project list.
                meta = copy.deepcopy(payload["library"])
                meta.setdefault("name","Recovered project")
                meta["archived"] = True
                folder = layout(root,meta)
                with lock(folder):
                    target = folder/"Project.LTXD"
                    if not target.exists() and not (folder/"Project.meta.json").exists():
                        meta["projectPath"] = str(target)
                        restored = copy.deepcopy(payload)
                        restored["library"] = meta
                        restored.pop("historyHead",None)
                        compact(archive,folder,restored,destination=target)
                        atomic(folder/"Project.meta.json",meta)
                        migrate_master(folder)
                        stats["projects"] += 1
            folder = folder_for(root, key)
            with lock(folder):
                if not master(folder).get("historyHead"):
                    raise ValueError("Unverified master")
                convert(job, root, paths.metadata(root,key), groups.pop(), payload, archive)
                stats["jobs"] += 1
        except Exception as e:
            stats["unresolved"].append([job.name, type(e).__name__])
    from .library_folders import projects as project_folders
    finish_cleanup(root,data,active,stats)
    for base in (root,root/'Network'):
        if not base.exists():
            continue
        candidates = [base/'Unassigned',*(p for f in project_folders(base) for p in f.glob('*/.pending'))]
        if base!=root:
            candidates.extend(p.parent for p in base.glob('*/Project.LTXD'))
        seen=set()
        for path in candidates:
            if stop and stop():
                stats['status']='Paused'
                atomic(report_path,stats)
                return stats
            folder=path.parents[1] if path.name=='.pending' else path
            if not folder.is_dir() or folder in seen or folder.is_symlink():
                continue
            seen.add(folder)
            if folder.name[-33:-1] in active:
                stats['deferred'].append(folder.name[-33:-1])
                continue
            try:
                migrate_folder(folder,stats,active,queue,base!=root)
            except Exception as exc:
                stats['unresolved'].append([folder.name,type(exc).__name__])
        rebuild_index(base,stop,stats['unresolved'])
    if stop and stop():
        stats['status']='Paused'
        atomic(report_path,stats)
        return stats
    if (root/"Network").is_dir():refresh_index(root/"Network",stop)
    report_progress(None, "Updating video index…")
    stats["revisions"] = refresh_index(root,stop)
    if stop and stop():
        stats['status']='Paused'
        atomic(report_path,stats)
        return stats
    report_progress(None, "Saving reorganization report…")
    stats['review']=0
    stats['reviewItems']=[]
    stats['incomplete']=0
    for base in (root,root/'Network'):
        from .group_storage import jobs_in
        if not base.exists():
            continue
        for project in project_folders(base):
            if not project.is_dir() or project.is_symlink():
                continue
            for job in jobs_in(project):
                stats['incomplete']+=int(job.parent.name=='Incomplete Jobs')
                if job.parent.parent.name=='Unassigned' or project.name=='Unassigned':
                    stats['review']+=1
                    stats['reviewItems'].append(str(job.relative_to(root)))
    stats['deferred']=sorted(set(stats['deferred']))
    stats['status']=('Waiting for jobs' if stats['deferred'] else
                     'Needs attention' if stats['unresolved'] or stats['review'] else 'Complete')
    atomic(report_path, stats)
    return stats


def launch(owner):
    from .ui import project_library_path
    from .local_generation import data_root

    from .task_activity import ORGANIZE_PROJECTS
    if getattr(owner, "_close_after_jobs", False):
        return
    if owner.queue_store.restoring:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(2000, owner, lambda: launch(owner))
        return
    root = project_library_path()
    if getattr(owner,'_organizing_projects',False):
        return
    owner._organizing_projects=True
    import threading
    pause=threading.Event()
    owner._pause_organization=pause
    def protect():
        for j in owner.render_queue.jobs:
            if j.state not in ('Complete','Failed','Cancelled'):
                active.update((j.id,j.project_id))
    def release():
        owner.render_queue.changed.disconnect(protect)
        owner._organizing_projects=False
    def failed(message):
        release()
        owner.statusBar().showMessage("History migration · " + str(message), 20000)

    def ready(stats):
        release()
        if stats:
            owner.task_activity.organization_report(stats)
            if stats.pop('unchanged',False):
                return
            if stats['deferred'] and not getattr(owner,'_close_after_jobs',False):
                from PySide6.QtCore import QTimer
                def retry():
                    if getattr(owner,'_close_after_jobs',False):
                        return
                    if any(j.state not in ('Complete','Failed','Cancelled') for j in owner.render_queue.jobs):
                        QTimer.singleShot(10000,owner,retry)
                    else:
                        launch(owner)
                QTimer.singleShot(30000,owner,retry)
            if not getattr(owner, "_close_after_jobs", False):
                owner.refresh_project_library(owner.current_project_id)
            owner.statusBar().showMessage(
                f"{stats['status']} · {len(stats['deferred'])} deferred · {stats['projects']} projects · {stats['revisions']} revisions · "
                f"{stats['jobs']} jobs · {len(stats['unresolved'])} unresolved · "
                f"{stats['reclaimed'] / 1048576:.1f} MiB reclaimed",
                30000,
            )

    active = {
        v
        for job in owner.render_queue.jobs
        if job.state not in ("Complete", "Failed", "Cancelled")
        for v in (job.id, job.project_id)
    }

    owner.render_queue.changed.connect(protect)
    def work():
        from .library_folders import projects, sync_library
        from .merge_runs import recover
        with lock(root/'.collections'):
            recover(root)
        previous = read(root / "RevisionMigration.json")
        from .storage_cleanup import VERSION
        if (previous and previous.get("storageVersion")==VERSION and not previous.get("deferred")
                and previous.get('status') in ('Complete','Needs attention') and not previous.get('unresolved') and (root/'JobIndex.sqlite').exists()
                and not any(any(f.glob('*/.pending/*')) or (f/'Runs').is_dir() for f in projects(root))
                and not any(root.glob('*.LTXD'))
                and not any(root.glob('Network/*/*/.pending/*'))
                and not any((data_root()/k).exists() for k in ('jobs','network-inputs','remote-sessions'))):
            count,errors,deferred = sync_library(root,active,pause.is_set)
            if not (count or errors or deferred or pause.is_set()):
                return dict(previous,unchanged=True)
            stats = dict(previous)
        else:
            stats = migrate(root, data_root(), active, pause.is_set)
            if pause.is_set():
                return stats
            count,errors,deferred = sync_library(root,active,pause.is_set)
        stats['folderUpdates'] = count
        stats['unresolved'].extend(errors)
        stats['deferred'] = sorted(set(stats['deferred'] + deferred))
        stats['status'] = ('Paused' if pause.is_set() else 'Waiting for jobs' if stats['deferred']
                           else 'Needs attention' if stats['unresolved'] or stats['review'] else 'Complete')
        atomic(root/'RevisionMigration.json',stats)
        return stats

    def progress(event):
        if event.get('kind')=='storageMoved':
            from .group_storage import remap_live
            remap_live(owner,Path(event['folder']),event['moves'],event.get('destination'))

    owner.start_disk_job(
        work,
        (),
        ready,
        failed,
        activity=("Projects", ORGANIZE_PROJECTS), progress=progress,
    )


def unindexed_matches(data, token):
    """Legacy jobs without a proven parent can still carry a usable submission."""
    from .revision_store import VIDEO
    from .revision_video import embedded

    from .project_paths import library, locations
    for base in ("jobs", "remote", "network-inputs"):
        candidates = list((data/base).glob("*"))
        candidates.extend(path for path in locations(library(),base).values()
                          if path.is_dir() and not (path/'Group.LTXD').exists())
        for folder in candidates:
            if folder.is_symlink() or not folder.is_dir():
                continue
            for video in folder.iterdir():
                if video.suffix.lower() not in VIDEO or video.name.startswith(
                    ("tiny-", "step-", "video-full")
                ):
                    continue
                try:
                    cached = fingerprint(video, folder)
                    if cached["quick"] != token["quick"] or cached["sha256"] != token["sha256"]:
                        continue
                    source = folder / "inputs/project.ltxd"
                    if not source.is_file() and not embedded(video):
                        continue
                    yield dict(
                        date=datetime.fromtimestamp(video.stat().st_mtime, timezone.utc).isoformat(),
                        title="Recovered job",
                        revisionGuid=folder.name,
                        projectName=base,
                        legacy=str(source if source.is_file() else video),
                        output=cached,
                    )
                except (OSError, ValueError):
                    continue
