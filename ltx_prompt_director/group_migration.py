"""Restartable transition from per-project runs to per-group history."""
from collections import defaultdict
from pathlib import Path
from .library_folders import library_root
import re
import zipfile
import json

from .group_storage import (STAGE, bind, catalog, checksum, child, copy_file,
                            finalize, group_folder, input_dir, jobs_in, relocate, resolve,
                            snapshot_inputs, working)
from .revision_store import (apply, atomic, digest, lock, master, read, records,
                             state_from, write_record)
from .task_progress import report_progress


def check_progress(stats, label):
    if stats.get('stop') and stats['stop']():
        raise InterruptedError('Organization paused')
    report_progress(None,label)


def verify_tree(folder, anchor, stats=None, checkpoint=None):
    """Walk each revision edge in both directions without retaining all states."""
    paths = records(folder)
    head = anchor['historyHead']
    state = state_from(anchor)
    children = defaultdict(list)
    for i,(key,path) in enumerate(paths.items()):
        if i%10==0:
            check_progress(stats or {},f'Checking revision {i+1} of {len(paths)}')
        row = read(path)
        if key != row['backupGuid']:
            raise ValueError('Revision ID mismatch')
        children[row['parent']].append(key)
    current = head
    seen = set()
    while current:
        if current in seen:
            raise ValueError('History cycle')
        seen.add(current)
        row = read(paths[current])
        if row['parent']:
            apply(state,row['changes'],True)
        current = row['parent']
    stack = [(key,False) for key in children[None]]
    visited = {}
    hashes = {}
    while stack:
        key,back = stack.pop()
        row = read(paths[key])
        if back:
            apply(state,row['changes'],True)
            continue
        if row['parent']:
            apply(state,row['changes'])
            stack.append((key,True))
        if len(visited)%5==0:
            check_progress(stats or {},f'Verifying history · {len(visited)+1} of {len(paths)}')
        hashes[key] = hashes[row['parent']] if row['parent'] and not row['changes'] else digest(state)
        if hashes[key]!=row['stateHash']:
            raise ValueError('Unverified revision '+key)
        if checkpoint:
            checkpoint(key,row,state)
        group = str(row.get('group'))
        options = state.get('renderGroupOptions',{}).get(group,{})
        ids = {f.get('id') for f in state.get('frames',[]) if str(f.get('render_group',0))==group}
        visited[key] = (options.get('sequenceId'),ids-{None})
        stack.extend((k,False) for k in children[key])
    if len(visited)!=len(paths):
        raise ValueError('Disconnected history')
    return visited


def recover_pair(root,path,meta):
    """Use the internal identity only when both documents agree."""
    key = str(meta['id'])
    if path.name in (key+'.meta.json','Project.meta.json') or path.parent!=root:
        return path
    if not re.fullmatch('[0-9a-f]{32}',key):
        raise ValueError('Invalid project identity')
    old = root/(path.name.removesuffix('.meta.json')+'.LTXD')
    new = root/(key+'.LTXD')
    dest = root/(key+'.meta.json')
    if dest.exists() or any(root.glob('* [[]'+key+']')) or (old.exists() and new.exists()):
        raise FileExistsError(key)
    with zipfile.ZipFile(old if old.exists() else new) as z:
        payload=json.loads(z.read('project.json'))
        if payload.get('library',{}).get('id')!=key or payload.get('projectGuid',key)!=key:
            raise ValueError('Conflicting project identity')
    if old.exists():
        old.rename(new)
    path.rename(dest)
    return dest


def normalize_assets(folder,stats):
    base=folder/'Assets'
    for source in list(base.iterdir()):
        if source.is_symlink() or not source.is_dir():
            continue
        if re.fullmatch('[0-9a-f]{64}',source.name):
            from .media import asset_category
            category=asset_category(next((p.name for p in source.iterdir() if p.is_file()),''))
            pairs=[(source,base/category/source.name)]
        elif source.name=='Images':
            pairs=[(p,base/'Projects'/p.name) for p in source.iterdir()
                   if re.fullmatch('[0-9a-f]{64}',p.name) and p.is_dir() and not p.is_symlink()
                   and (p/'Project.LTXD').is_file() and len(list(p.iterdir()))==1]
        elif source.name in ('references','videos'):
            category='References' if source.name=='references' else 'Video'
            pairs=[(p,base/category/p.name) for p in source.iterdir()]
        else:
            continue
        for origin,dest in pairs:
            if origin.is_symlink() or dest.is_symlink():
                raise ValueError('Unexpected asset link')
            if not dest.exists():
                relocate(folder,origin,dest)
                continue
            for file in list(origin.rglob('*')) if origin.is_dir() else [origin]:
                if not file.is_file() or file.is_symlink():
                    continue
                target=dest/file.relative_to(origin) if file!=origin else dest
                if not target.exists():
                    relocate(folder,file,target)
                elif not target.is_symlink() and target.resolve().is_relative_to(base) and checksum(target)==checksum(file):
                    data=catalog(folder)
                    data['moves'][str(file.relative_to(folder))]=str(target.relative_to(folder))
                    atomic(folder/'.GroupStorage.json',data)
                    size=file.stat().st_blocks*512
                    file.unlink()
                    stats['duplicates']+=1
                    stats['reclaimed']+=size
                else:
                    raise ValueError('Asset filename conflict')
            if origin.is_dir() and not any(origin.iterdir()):
                origin.rmdir()
        if source.exists() and not any(source.iterdir()):
            source.rmdir()


def retire_video_alias(folder, job, stats):
    """Recognize an old relative alias even after moving the job broke its base."""
    alias = job/'video.mp4'
    output = job/'Outputs'/'Output.mp4'
    if not alias.is_symlink():
        return
    link = alias.readlink()
    expected = (folder.name, 'Runs', job.name, 'Jobs')
    verified = (len(link.parts) >= 7 and link.parts[-7:-3] == expected
                and link.parts[-2:] == ('Outputs','Output.mp4')
                and link.parts[-3].endswith('['+str(read(job/'Job.json',{}).get('storageJobId'))+']'))
    if (output.is_file() and output.resolve()==output and
            (alias.resolve()==output or (not alias.exists() and verified))):
        data = catalog(folder)
        data['moves'][str(alias.relative_to(folder))] = str(output.relative_to(folder))
        atomic(folder/'.GroupStorage.json',data)
        alias.unlink()
    else:
        stats['unresolved'].append([str(alias.relative_to(folder)), 'Unverified video link'])


def organize_files(folder,job):
    from .revision_migration import organize
    organize(job)
    if (job/'inputs').is_dir() and not (job/'Inputs').exists():
        relocate(folder,job/'inputs',job/'Inputs')
    for base in (job,job/'Outputs'):
        if not base.is_dir():
            continue
        for file in list(base.iterdir()):
            if not file.is_file() or file.is_symlink():
                continue
            if file.name.startswith(('source-input.','edit-reference-','crop.','inpaint-mask.')):
                target=job/'Inputs'/file.name
            elif file.name.startswith(('latent-preview-','h3-image-','latent-','step-','tiny-')) and file.suffix in ('.png','.jpg','.rgb','.mp4'):
                target=job/'Previews'/file.name
            elif base==job and file.name in ('video.mp4','image.png','audio.wav'):
                target=job/'Outputs'/('Output.mp4' if file.name=='video.mp4' else file.name)
            else:
                continue
            if not target.exists():
                relocate(folder,file,target)
    for name in ('Previews','Conditioning','Outputs','Inputs'):
        p=job/name
        if p.is_dir() and not any(p.iterdir()):
            p.rmdir()


def owner_dir(folder,row,manifest,history):
    if folder.name=='Unassigned':
        kind=str(manifest.get('kind','')).title()
        return child(folder,kind if kind in {'Local','Network','Remote','Image','Video','Audio'} else 'Media')
    if row and row.get('group') is None and row.get('groupName')=='Final sequence':
        return group_folder(folder,None)
    seq,ids=history.get(row.get('backupGuid'),(None,set()))
    groups=catalog(folder)['groups']
    matches=[g for g in groups.values() if seq and g.get('sequence')==seq]
    if not matches:
        matches=[g for g in groups.values() if ids.intersection(g['segments'])]
    if len(matches)==1:
        return child(folder,matches[0]['name'])
    if not row and manifest.get('render_group') is not None:
        return group_folder(folder,manifest['render_group'])
    return folder/'Unassigned'


def recover_video(folder,job,row,stats):
    expected=row.get('output') or {}
    if not expected.get('sha256'):
        return
    dest=job/'Outputs'/'Output.mp4'
    if dest.exists():
        return
    candidates=[resolve(folder,expected['path'])] if expected.get('path') else []
    from .revision_store import database
    with database(library_root(folder)) as db:
        candidates.extend(Path(p) for p, in db.execute('SELECT path FROM videos WHERE full=?',(expected['sha256'],)))
    for file in candidates:
        if file.is_file() and file.resolve().is_relative_to(library_root(folder)) and checksum(file)==expected['sha256']:
            copy_file(file,dest)
            stats['recovered']+=1
            return


def media_owners(payload):
    """A segment's stored source/output paths can identify a dismissed image job."""
    owners=defaultdict(set)
    def scan(obj,key):
        if isinstance(obj,dict):
            for val in obj.values():
                scan(val,key)
        elif isinstance(obj,list):
            for val in obj:
                scan(val,key)
        elif isinstance(obj,str) and obj.startswith('/') and '/Jobs/' in obj:
            match=re.search(r'/Jobs/[^/]+ \[([a-fA-F0-9]{32})\]/',obj)
            if match:
                owners[match[1]].add(key)
    for frame in payload.get('frames',[]):
        scan(frame,frame.get('render_group',0))
    for key,opts in payload.get('renderGroupOptions',{}).items():
        scan(opts,key)
    return owners


def migrate_folder(folder,stats,active,queue,network=False):
    from .project_paths import index,job_id,resolve_saved
    with lock(folder):
        anchor=master(folder) if (folder/'Project.LTXD').exists() else {}
        old=folder/'Runs'
        history={}
        if anchor:
            if old.exists():
                history=verify_tree(folder,anchor,stats)
            bind(folder,anchor)
            if not network:
                normalize_assets(folder,stats)
        media=media_owners(anchor)
        runs=list(old.glob('*'))
        for index_run,run in enumerate(runs):
            check_progress(stats,f'Organizing history · {index_run+1} of {len(runs)}')
            if folder.name[-33:-1] in active:
                stats['deferred'].append(folder.name[-33:-1])
                return
            if not run.is_dir() or run.is_symlink():
                stats['unresolved'].append([run.name,'Unexpected run entry'])
                continue
            rev=run/'Revision.json'
            row=read(rev,{})
            children=list((run/'Jobs').glob('*'))
            if not children:
                # A crash can leave the old wrapper after its job was moved.
                existing=next((p for p in folder.glob('*/*/*/Revision.json')
                               if p.parent.name==run.name and p!=rev),None) if row else None
                if existing and read(existing).get('stateHash')==row.get('stateHash'):
                    rev.unlink()
                    (run/'Backup.txt').unlink(missing_ok=True)
                elif row and row['kind']=='details':
                    dest=folder/'.Details'/(row['backupGuid']+'.json')
                    if dest.exists() and read(dest)!=row:
                        raise FileExistsError(dest)
                    atomic(dest,row)
                    if read(dest)==row:
                        rev.unlink()
                        (run/'Backup.txt').unlink(missing_ok=True)
                elif row and row['kind'] in ('original','save','backup'):
                    relocate(folder,run,folder/'Backups'/'Legacy'/run.name)
                    continue
                elif row:
                    dest=folder/'Unassigned'/'Incomplete Jobs'/run.name
                    relocate(folder,run,dest)
                    stats['unresolved'].append([run.name,'No job for revision'])
                    continue
            elif len(children)==1 and children[0].is_dir() and not children[0].is_symlink():
                job=children[0]
                ident=job_id(job)
                if ident in active:
                    stats['deferred'].append(ident)
                    continue
                manifest=read(job/'Job.json',{})
                record=queue.get(ident,{})
                for k in ('render_group','kind'):
                    if record.get(k) is not None:
                        manifest[k]=record[k]
                if not row and len(media[ident])==1:
                    manifest['render_group']=next(iter(media[ident]))
                base=owner_dir(folder,row,manifest,history)
                if base.name=='Unassigned' or folder.name=='Unassigned':
                    manifest['reviewReason']='No unique group match'
                    stats['review']+=1
                organize_files(folder,job)
                recover_video(folder,job,row,stats)
                if row:
                    row['groupGuid']=next((g for g,v in catalog(folder)['groups'].items() if v['name']==base.name),None)
                    snapshot_inputs(job,folder)
                    row['jobId']=ident
                    write_record(job,row)
                output=next((p for p in (job/'Outputs').glob('*') if p.is_file() and p.stat().st_size and p.suffix.lower() in ('.mp4','.webm','.mov','.mkv','.wav','.flac','.mp3','.ogg','.png','.jpg','.webp') and not p.name.startswith(('Output-first','Output-last'))),None)
                complete=bool(output) and (not row or row.get('kind')=='render')
                if row and row.get('kind')=='render' and not complete:
                    stats['unresolved'].append([ident,'Missing completed output'])
                category={'Network':'network-inputs','Remote':'remote'}.get(job.name.split(' [')[0],'jobs')
                status='Complete' if complete else record.get('state') if record.get('state') in ('Failed','Cancelled') else 'Interrupted'
                manifest.update(storageJobId=ident,storageState=status,storageCategory=category)
                atomic(job/'Job.json',manifest)
                target=base/('Runs' if complete else 'Incomplete Jobs')/run.name
                relocate(folder,job,target)
                index(library_root(folder),category,ident,target)
                if row:
                    rev.unlink(missing_ok=True)
                    (run/'Backup.txt').unlink(missing_ok=True)
                stats['jobs']+=1
                stats['incomplete']+=int(not complete)
            else:
                stats['unresolved'].append([run.name,'Ambiguous job ownership'])
                continue
            for path in (run/'Jobs',run):
                if path.is_dir() and not any(path.iterdir()):
                    path.rmdir()
            if run.exists():
                stats['unresolved'].append([run.name,'Remaining run files'])
        if old.is_dir() and not any(old.iterdir()):
            old.rmdir()
        for job in list(jobs_in(folder)):
            if job.parent.name!=STAGE:
                if job.parent.name in ('Runs','Incomplete Jobs') and job_id(job) not in active:
                    retire_video_alias(folder,job,stats)
                continue
            ident=job_id(job)
            recent=job.stat().st_mtime_ns>stats.get('startedNs',2**63)
            if ident in active or (recent and not read(job/'Job.json',{}).get('legacyImport')) or any(
                    read(f,{}).get('status') in ('created','submitted','cancel_requested')
                    for f in job.glob('Remote/*/Session.json')):
                stats['deferred'].append(ident)
                continue
            if not any(job.iterdir()):
                job.rmdir()
                continue
            organize_files(folder,job)
            meta=read(job/'Job.json',{})
            state=queue.get(ident,{}).get('state')
            if meta.get('legacyImport') and any(p.is_file() and p.stat().st_size for p in (job/'Outputs').glob('*')):
                state='Complete'
            if state not in ('Failed','Cancelled','Complete'):
                state='Complete' if any((job/'Outputs').glob('Output.mp4')) and read(job/'Revision.json',{}).get('kind')=='render' else 'Interrupted'
            finalize(folder,job,ident,state,meta.get('storageCategory','jobs'))
            stats['incomplete']+=int(state!='Complete')
        if anchor and not network:
            if history:
                verify_tree(folder,anchor,stats)
            meta=resolve_saved(read(folder/'Project.meta.json',{}),library_root(folder))
            meta['storageGroups']=working(folder,anchor,rename=True)
            atomic(folder/'Project.meta.json',meta)
            stats['groups']+=len(meta['storageGroups'])
            stats['assets']+=sum(len(v['files']) for v in catalog(folder)['groups'].values())
            for name in ('Images','Video','Audio','References','Artwork'):
                path=folder/'Assets'/name
                if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
                    path.rmdir()
