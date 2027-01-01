"""Upgrade old Director storage without following or creating directory links."""
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import json
import re

from . import project_paths as paths
from .revision_store import atomic, identity, lock, read
from .task_progress import report_progress

VERSION = 3


def running_requests():
    """Only inspect local worker command lines. Never log their contents."""
    import os
    busy=set()
    for path in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            if path.stat().st_uid != os.getuid():
                continue
            for raw in path.read_bytes().split(b'\0'):
                if raw.endswith(b'/request.json'):
                    busy.add(Path(os.fsdecode(raw)).parent.name)
        except OSError:
            continue
    return busy


def remove_alias(path, target):
    if (path.is_symlink() and target.exists() and not target.is_symlink()
            and path.resolve() == target.resolve()):
        path.unlink()


def rebuild_index(root, stop=None, unresolved=None):
    """Keep the writer transaction short so queued jobs can still publish."""
    if not root.is_dir():
        return
    import sqlite3
    from contextlib import closing
    from .group_storage import jobs_in
    entries=[]
    count=0
    from .library_folders import projects
    for project in projects(root):
        if not project.is_dir() or project.is_symlink():
            continue
        for job in jobs_in(project):
            if stop and stop():
                return
            count+=1
            if count==1 or count%25==0:
                report_progress(None,f'Indexing job folders · {count:,}')
            try:
                manifest=read(job/'Job.json',{})
                if not isinstance(manifest,dict):
                    raise ValueError('Invalid job manifest')
                ident=paths.component(manifest.get('storageJobId') or paths.job_id(job))
            except (OSError, ValueError, AttributeError) as error:
                if unresolved is not None:
                    unresolved.append([str(job.relative_to(root)),type(error).__name__])
                continue
            if re.fullmatch('[0-9a-f]{32}',ident):
                fallback={'Network':'network-inputs','Remote':'remote'}.get(job.name.split(' [')[0],'jobs')
                category=manifest.get('storageCategory',fallback)
                entries.append((category,ident,job))
            entries.extend(('remote',remote.name,remote) for remote in job.glob('Remote/*')
                           if remote.is_dir() and not remote.is_symlink())
    with closing(sqlite3.connect(root/'JobIndex.sqlite',timeout=30)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS locations (kind TEXT,id TEXT,path TEXT,PRIMARY KEY(kind,id))')
        db.executemany('INSERT OR REPLACE INTO locations VALUES(?,?,?)',
                       ((kind,ident,str(path.relative_to(root))) for kind,ident,path in entries if path.exists()))


def upgrade_project(root, folder, key, data, active):
    if folder.name[-33:-1] != identity(key) or folder.is_symlink():
        raise ValueError('Unverified project folder')
    with lock(folder):
        meta_path = folder / 'Project.meta.json'
        meta = read(meta_path)
        if meta.get('id') != key or not (folder/'Project.LTXD').is_file():
            raise ValueError('Project identity mismatch')
        meta['projectPath'] = str(folder / 'Project.LTXD')
        atomic(meta_path,paths.resolve_saved(meta,root,data))
        for src,dst in [(root/(key+'.LTXD'),folder/'Project.LTXD'),
                        (root/(key+'.meta.json'),meta_path),(root/'media'/key,folder/'Assets')]:
            remove_alias(src,dst)
        for job in folder.glob('Runs/*/Jobs/*'):
            if job.is_symlink() or not job.is_dir() or not job.resolve().is_relative_to(folder.resolve()):
                continue
            ident = paths.job_id(job)
            if ident in active:
                continue
            if paths.lookup(root,'jobs',ident) == job:
                remove_alias(data/'jobs'/ident,job)
            from .revision_migration import organize
            organize(job)
            remove_alias(job/'inputs/job.json',job/'Job.json')
            remove_alias(job/'inputs/prompt.txt',job/'Prompt.txt')
            remove_alias(job/'video.mp4',job/'Outputs/Output.mp4')
            for item in (job/'Previews').glob('*'):
                remove_alias(job/item.name,item)


def ownership(root, data):
    owners = defaultdict(set)
    queue = read(root/'render-queue.json',{}).get('jobs',[])
    prefixes = {str(data/base)+'/':base for base in ('jobs','remote','network-inputs','editor-sources')}
    def collect(value, key):
        if not key:
            return
        if isinstance(value,dict):
            for item in value.values():collect(item,key)
        elif isinstance(value,list):
            for item in value:collect(item,key)
        elif isinstance(value,str) and value.startswith('/'):
            for prefix,base in prefixes.items():
                if value.startswith(prefix):
                    owners[base,value[len(prefix):].split('/')[0]].add(key)
    for row in queue:
        collect(row,row.get('project_id'))
        if row.get('project_id'):
            owners['jobs',row.get('id')].add(row['project_id'])
    for path in paths.metadata_files(root):
        try:
            meta = read(path)
            collect(meta,meta.get('id'))
        except (ValueError,OSError,AttributeError):
            continue
    return owners


def finish_cleanup(root, data, active, stats):
    owners = ownership(root,data)
    workers = running_requests()
    def failure(path,error):
        stats['unresolved'].append([path.name,type(error).__name__])
    for old in (data/'network-projects').glob('*'):
        if old.is_symlink() or not old.is_dir() or not re.fullmatch(r'Network \[[0-9a-f]{32}\]',old.name):
            continue
        try:
            if active:
                stats['deferred'].append(old.name)
                continue
            dest = root / 'Network' / old.name
            dest.parent.mkdir(exist_ok=True)
            if dest.exists():raise FileExistsError(dest)
            old.rename(dest)
            paths.index(root,'network-projects',old.name,dest)
            for revision in dest.glob('Runs/*/Revision.json'):
                row = read(revision)
                for item in [row.get('output'), *row.get('outputs',[])]:
                    if item and item.get('path'):
                        item['path'] = paths.resolve_saved(item['path'],root,data)
                atomic(revision,row)
        except OSError as exc:
            failure(old,exc)
    for receipt in (data/'remote-sessions').glob('*.json'):
        try:
            if receipt.is_symlink():continue
            value = read(receipt)
            record = value['record']
            ident = paths.component(value['request_id'])
            if receipt.stem != ident or not record.get('id'):raise ValueError('Invalid session')
            if record['id'] in active or record.get('project_id') in active:
                stats['deferred'].append(ident)
                continue
            job = paths.media_job(record,root=root)
            dest = job / 'Remote' / ident
            dest.parent.mkdir(exist_ok=True)
            old = data/'remote'/ident
            if old.is_dir() and not old.is_symlink() and not dest.exists():
                old.rename(dest)
            dest.mkdir(exist_ok=True)
            paths.index(root,'remote',ident,dest)
            session = dest/'Session.json'
            if session.exists():
                if read(session)!=value:raise FileExistsError(session)
                receipt.unlink()
            else:
                receipt.rename(session)
        except (ValueError,KeyError,TypeError,OSError,AttributeError) as exc:
            failure(receipt,exc)
    pending = [path for name in ('jobs','network-inputs','remote','editor-sources')
               for path in (data/name).glob('*') if not path.is_symlink()]
    for i,source in enumerate(pending,1):
        if i==1 or i%10==0:
            report_progress(None,f'Organizing remaining media · {i:,} of {len(pending):,}')
        category = source.parent.name
        ident = source.name
        try:
            keys = owners[category,ident]
            key = next(iter(keys)) if len(keys)==1 else None
            if ident in active or keys.intersection(active) or ident in workers:
                stats['deferred'].append(ident)
                continue
            if category == 'editor-sources':
                base = paths.assets(root,key) if key else root/'Unassigned'/'Assets'
                target = base/'Editor Sources'/ident
                target.parent.mkdir(parents=True,exist_ok=True)
                if target.exists():raise FileExistsError(target)
                source.rename(target)
                paths.index(root,category,ident,target)
                continue
            if ident.startswith('decoder-validation-') and source.is_dir():
                dest=data/'Diagnostics'/ident
                dest.parent.mkdir(exist_ok=True)
                if dest.exists():
                    raise FileExistsError(dest)
                source.rename(dest)
                continue
            if not source.is_dir() or not re.fullmatch('[0-9a-f]{32}',ident):
                stats['unresolved'].append(ident)
                continue
            if not any(source.iterdir()):
                source.rmdir()
                continue
            request=source/'request.json'
            if request.is_file() and not request.is_symlink():
                from .queue_persistence import clean
                original=read(request)
                sanitized=clean(original)
                if original!=sanitized:
                    atomic(request,sanitized)
            if (source/'inputs/project.ltxd').exists():
                stats['unresolved'].append(ident)
                continue
            if paths.lookup(root,category,ident):
                raise FileExistsError(ident)
            kind = {'jobs':'Local','network-inputs':'Network','remote':'Remote'}[category]
            when = datetime.fromtimestamp(source.stat().st_mtime)
            folder = paths.media_job(dict(id=ident,kind=kind,project_id=key),root=root,
                                     category=category,source=source,when=when)
            from .revision_migration import organize
            organize(folder)
            info=read(folder/'Job.json',{})
            info['legacyImport']=True
            atomic(folder/'Job.json',info)
            if not key:
                stats['review']+=1
                info=read(folder/'Job.json',{})
                info['reviewReason']='No verified project owner'
                atomic(folder/'Job.json',info)
            stats['jobs']+=1
        except (OSError,ValueError) as exc:
            failure(source,exc)
    for path in [root/'media',root/'.pending',*(data/name for name in
            ('jobs','remote','remote-sessions','network-inputs','editor-sources','network-projects'))]:
        try:path.rmdir()
        except OSError:pass
    stats['storageVersion'] = VERSION
