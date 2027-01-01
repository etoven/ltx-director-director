"""Physical group directories. All operations run on a disk or render worker."""
import hashlib
import os
from pathlib import Path
from .library_folders import library_root
import shutil
import tempfile
from uuid import uuid4

from .revision_store import atomic, lock, read, safe_title

INDEX = '.GroupStorage.json'
RESERVED = {'assets', 'runs', 'backups', 'final sequence', 'unassigned', 'incomplete jobs', 'project media'}
STAGE = '.pending'


def catalog(folder):
    return read(folder / INDEX, {'groups': {}, 'moves': {}})


def child(folder, name):
    if not name or name in ('.', '..') or Path(name).name != name or (folder/name).is_symlink():
        raise ValueError('Unsafe project directory')
    return folder / name


def resolve(folder, path, table=None):
    """Resolve historical paths without changing hashed revision contents."""
    path = Path(path)
    if folder.name.endswith("]") and not path.is_relative_to(folder):
        for i,part in enumerate(path.parts):
            if part.endswith(folder.name[-35:]):
                path = folder.joinpath(*path.parts[i+1:])
                break
    table = catalog(folder)['moves'] if table is None else table
    if not path.is_relative_to(folder):
        for i,part in enumerate(path.parts):
            if part.endswith(']') and '.sources/'+part[-33:-1] in table:
                path = folder/'.sources'/part[-33:-1]/Path(*path.parts[i+1:])
                break
    if not path.is_relative_to(folder) or ".." in path.parts:
        return path
    seen = set()
    while path not in seen:
        seen.add(path)
        for prefix in (path, *path.parents):
            if prefix == folder:
                return path
            target = table.get(str(prefix.relative_to(folder)))
            if target:
                if Path(target).is_absolute() or '..' in Path(target).parts:
                    raise ValueError('Invalid project relocation')
                dest = folder/target/path.relative_to(prefix)
                if path.exists() and not dest.exists():
                    return path
                path = dest
                break
        else:
            break
    return path


def translate(value, old, new):
    if isinstance(value, dict):
        return {k:translate(v, old, new) for k,v in value.items()}
    if isinstance(value, list):
        return [translate(v, old, new) for v in value]
    if isinstance(value, str) and (value == str(old) or value.startswith(str(old)+'/')):
        return str(new) + value[len(str(old)):]
    return value


def relocate(folder, source, target):
    """Write ahead of each same-filesystem rename. A retry can finish either side."""
    if source == target:
        return
    if source.is_symlink() or target.is_symlink() or target.exists():
        raise FileExistsError(target)
    for p in (source, target):
        if p.resolve() != p or not p.is_relative_to(folder):
            raise ValueError('Unexpected storage link')
    target.parent.mkdir(parents=True, exist_ok=True)
    data = catalog(folder)
    moves = data['moves']
    old, new = (str(p.relative_to(folder)) for p in (source,target))
    moves.pop(new, None)
    for key, value in list(moves.items()):
        if value == old or value.startswith(old+'/'):
            moves[key] = new + value[len(old):]
    moves[old] = new
    atomic(folder/INDEX, data)
    source.rename(target)


def group_keys(payload):
    return list(dict.fromkeys(str(f.get('render_group',0)) for f in payload.get('frames',[])))


def bind(folder, payload, *, rename=False):
    """Match sequence identities first, then surviving segment IDs across edits."""
    with lock(folder):
        data = catalog(folder)
        groups = data['groups']
        opts = payload.get('renderGroupOptions') or {}
        result = {}
        used = set()
        for number, key in enumerate(group_keys(payload),1):
            option = opts.get(key,{})
            seq = option.get('sequenceId')
            ids = [f['id'] for f in payload['frames'] if str(f.get('render_group',0))==key and f.get('id')]
            guid = next((g for g,v in groups.items() if g not in used and seq and v.get('sequence')==seq), None)
            if not guid:
                guid = next((g for g,v in groups.items() if g not in used and set(ids).intersection(v['segments'])),None)
            if not guid and not seq and not ids:
                guid = next((g for g,v in groups.items() if g not in used and v['key']==key and v.get('current')),None)
            guid = guid or uuid4().hex
            used.add(guid)
            entry = groups.setdefault(guid, {'files':{}})
            title = safe_title(option.get('groupName') or f'Group {number:02d}')
            result[key] = guid
            entry.update(key=key, sequence=seq, segments=ids, title=title)
        # Reserve non-managed files, removed groups and live staging areas.
        taken = {p.name.casefold() for p in folder.iterdir()} | RESERVED
        changing = []
        # Reserve a name for each in-progress two-phase rename after a crash.
        if any('destination' in v for v in groups.values()):
            rename=False
        can_rename = rename and not any(folder.glob("*/.pending/*"))
        if can_rename:
            for guid in result.values():
                entry = groups[guid]
                if 'name' in entry:
                    taken.discard(entry['name'].casefold())
        for guid in result.values():
            entry = groups[guid]
            old = entry.get('name')
            if old and not can_rename:
                continue
            title = name = entry['title']
            n = 1
            while name.casefold() in taken:
                n += 1
                name = f'{title} ({n})'
            taken.add(name.casefold())
            if old and old != name:
                changing.append((guid,old,name))
            else:
                entry['name'] = name
        for guid, entry in groups.items():
            entry['current'] = guid in used
        atomic(folder/INDEX,data)
        for guid,old,name in changing:
            source = child(folder,old)
            if source.is_dir():
                tmp = child(folder,'.moving-'+guid)
                data['groups'][guid].update(name=tmp.name, destination=name, origin=old)
                atomic(folder/INDEX,data)
                source.rename(tmp)
        for guid, entry in groups.items():
            if 'destination' not in entry:
                continue
            tmp = child(folder,entry['name'])
            old = child(folder,entry['origin'])
            dest = child(folder,entry['destination'])
            if not tmp.exists() and old.exists() and not dest.exists():
                old.rename(tmp)
            if tmp.exists():
                if dest.exists():
                    raise FileExistsError(dest)
                tmp.rename(dest)
            if not dest.is_dir():
                raise FileNotFoundError(dest)
            for section in ('Runs','Incomplete Jobs'):
                for path in (dest/section).glob('*'):
                    suffix = path.relative_to(dest)
                    before, after = str(old.name/suffix), str(dest.name/suffix)
                    data['moves'].pop(after,None)
                    data['moves'][before] = after
            entry['name'] = dest.name
            del entry['origin'],entry['destination']
            atomic(folder/INDEX,data)
        for guid in result.values():
            child(folder, groups[guid]['name']).mkdir(exist_ok=True)
        if changing:
            from .project_paths import index,job_id
            for guid,old,name in changing:
                for section in ('Runs','Incomplete Jobs'):
                    for job in (folder/name/section).glob('*'):
                        if job.is_dir() and not job.is_symlink() and (job/'Job.json').exists():
                            info=read(job/'Job.json',{})
                            index(library_root(folder),info.get('storageCategory','jobs'),job_id(job),job)
                            for remote in job.glob('Remote/*'):
                                index(library_root(folder),'remote',remote.name,remote)
        return {key:groups[g] for key,g in result.items()}


def group_folder(folder, key, payload=None):
    if key is None:
        return child(folder,'Final Sequence')
    if payload:
        mapping = bind(folder,payload)
        if str(key) in mapping:
            return child(folder,mapping[str(key)]['name'])
    for entry in catalog(folder)['groups'].values():
        if entry['key']==str(key) and entry['current']:
            return child(folder,entry['name'])
    return child(folder,'Unassigned')


def checksum(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1048576),b''):
            h.update(block)
    return h.hexdigest()


def copy_file(source, target):
    """Independent copy, using a filesystem clone where available."""
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as stream:
        temp = Path(stream.name)
        try:
            with source.open('rb') as src:
                try:
                    import fcntl
                    fcntl.ioctl(stream,0x40049409,src.fileno())
                except (ImportError,OSError):
                    shutil.copyfileobj(src,stream,1048576)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)


def working(folder, payload, *, rename=False):
    """Publish a readable working set, never use these mutable files as history."""
    with lock(folder):
        mapping = bind(folder,payload,rename=rename)
        data = catalog(folder)
        moves = data['moves']
        for key, item in mapping.items():
            entry = next(v for v in data['groups'].values() if v['name']==item['name'])
            directory = child(folder,entry['name'])
            options = payload.get('renderGroupOptions',{}).get(key,{})
            frames = [f for f in payload['frames'] if str(f.get('render_group',0))==key]
            desired = {}
            unavailable = set()
            def add(label, value):
                if not value or not isinstance(value,str) or not value.startswith('/') or len(value)>4096:
                    return
                path = resolve(folder,value,moves)
                if path.is_file() and path.resolve().is_relative_to(folder):
                    desired[label+path.suffix.lower()] = path
                elif not path.is_file():
                    unavailable.add(label+path.suffix.lower())
            refs = []
            for n,frame in enumerate(frames,1):
                add(f'Segment {n:02d}',frame.get('media_path'))
                edit = frame.get('image_edit_state') or {}
                add(f'Mask {n:02d}', edit.get('painted_mask_path') or edit.get('mask_path'))
                refs.extend(r.get('path') for r in edit.get('references',[]))
            context = options.get('context',{})
            for ref in context.get('minimaxH3',{}).get('referenceImages',[]):
                if ref:
                    refs.extend(path for path in (ref.get('path'),ref.get('audio_path')) if path)
            for n,ref in enumerate(dict.fromkeys(refs),1):
                add(f'Reference {n:02d}',ref)
            begin=round(sum(f.get('duration',0) for f in payload['frames'][:payload['frames'].index(frames[0])])*24)
            end=begin+round(sum(f.get('duration',0) for f in frames)*24)
            for n,clip in enumerate(payload.get('conditioningAudio',{}).get('clips',[]),1):
                offset=clip.get('start_frame',0)
                if str(clip.get('render_group',clip.get('group')))==key or (begin<=offset<end and offset+clip.get('duration_frames',0)<=end):
                    add(f'Audio {n:02d}',clip.get('media_path'))
            clip = options.get('clip') or {}
            attachment = payload.get('library',{}).get('groupAttachments',{}).get(key,{})
            if attachment.get('revision',-1)>=options.get('attachmentRevision',0):
                clip=attachment.get('clip') or {}
            add('Output',clip.get('path'))
            for edge in ('first_frame','last_frame'):
                edge_path=clip.get(edge)
                if not edge_path and clip.get('path'):
                    output=Path(clip['path'])
                    edge_path=str(output.with_name(output.stem+'-'+edge+'.jpg'))
                add('Output-'+edge,edge_path)
            prompt = '\n\n'.join(str(f.get('prompt') or '') for f in frames).strip()
            if prompt:
                desired['Prompt.txt'] = prompt.encode()
            for text,label in [(context.get('minimaxH3',{}).get('prompt'),'Unified Prompt'),
                               (context.get('globalPrompt'),'Group Prompt')]:
                if isinstance(text,str) and text.strip():
                    desired[label+'.txt']=text.encode()
            tracked = entry['files']
            for name in (set(tracked) - unavailable) | set(desired):
                target = child(directory,name)
                source = desired.get(name)
                previous = tracked.get(name,{})
                stamp = [str(source),source.stat().st_size,source.stat().st_mtime_ns] if isinstance(source,Path) else None
                if target.exists():
                    if stamp and previous.get('source')==stamp and previous.get('modified')==target.stat().st_mtime_ns:
                        continue
                    if not target.is_file():
                        raise FileExistsError(target)
                    current = checksum(target)
                    if isinstance(source,bytes) and current==hashlib.sha256(source).hexdigest():
                        continue
                    if current != previous.get('digest'):
                        saved = folder/'Assets'/'External edits'/uuid4().hex/name
                        copy_file(target,saved)
                if source is None:
                    target.unlink(missing_ok=True)
                    tracked.pop(name,None)
                    continue
                if isinstance(source,bytes):
                    atomic(target,source)
                else:
                    copy_file(source,target)
                tracked[name] = dict(source=stamp,modified=target.stat().st_mtime_ns,digest=checksum(target))
        atomic(folder/INDEX,data)
        return {guid:dict(name=v['name'],group=v['key']) for guid,v in data['groups'].items() if v['current']}


def revision_files(folder):
    for pattern in ('Runs/*/Revision.json','Backups/*/*/Revision.json','*/Runs/*/Revision.json',
                    '*/.pending/*/Revision.json','*/Incomplete Jobs/*/Revision.json',
                    'Backups/.Details/*.json','.Details/*.json'):
        yield from folder.glob(pattern)


def migrate_backups(folder,stop=None):
    """Move each verified checkpoint once, retaining IDs and the original bytes."""
    from .revision_store import master
    old = child(folder,'Backups')
    if not old.is_dir():
        return
    state = master(folder)
    paths = list(old.glob('*/*/Revision.json'))
    legacy = {p.parent.name[-33:-1] for p in paths}
    if paths:
        from .group_migration import verify_tree
        from .group_checkpoints import publish
        def save_group(key,row,value):
            if key in legacy:
                publish(folder,value,row,row.get('outputs',()))
        verify_tree(folder,state,stats={'stop':stop},checkpoint=save_group)
    for path in paths:
        if stop and stop():
            raise InterruptedError('Organization paused')
        row = read(path)
        run = path.parent
        if not row or row.get('backupGuid')!=run.name[-33:-1] or run.resolve()!=run:
            raise ValueError('Unrecognized restore point '+run.name)
        target = folder/'.Details'/(row['backupGuid']+'.json')
        details = dict(row,kind='details')
        if target.exists() and read(target)!=details:
            raise FileExistsError(target)
        atomic(target,details)
        if read(target)==details:
            path.unlink()
            (run/'Backup.txt').unlink(missing_ok=True)
            if not any(run.iterdir()):
                run.rmdir()
    for name,directory in [('.Details',folder/'.Details'),('External edits',folder/'Assets'/'External edits')]:
        source = child(old,name)
        if source.is_dir():
            for file in list(source.iterdir()):
                relocate(folder,file,directory/file.name)
    for directory in list(old.iterdir()):
        if directory.is_dir() and not directory.is_symlink() and not any(directory.iterdir()):
            directory.rmdir()
    if not any(old.iterdir()):
        old.rmdir()


def run_for(job):
    return job.parent.parent if job.parent.name=='Jobs' else job


def input_dir(job):
    if (job/'Inputs').exists() or not (job/'inputs').exists():
        return job/'Inputs'
    return job/'inputs'


def jobs_in(folder):
    for pattern in ('Runs/*/Jobs/*','*/Runs/*','*/.pending/*','*/Incomplete Jobs/*'):
        for job in folder.glob(pattern):
            if job.is_dir() and not job.is_symlink() and job.resolve().is_relative_to(folder.resolve()):
                if job.parent.name=='Runs' and (job/'Revision.json').is_file() and not any(
                        (job/name).exists() for name in ('Job.json','Outputs')):
                    continue
                yield job


def finalize(folder, job, ident, status='Complete', category='jobs'):
    from .project_paths import index
    if job.parent.name != STAGE:
        return job
    with lock(folder):
        section = 'Runs' if status=='Complete' else 'Incomplete Jobs'
        target = job.parent.parent/section/job.name
        manifest = read(job/'Job.json',{})
        manifest.update(storageJobId=ident, storageCategory=category, storageState=status)
        if manifest.get('edit'):
            edit=manifest['edit']
            source=next((job/'Inputs').glob('source-input.*'),None)
            if source:
                edit['editor_source_path']=str(source)
            for n,ref in enumerate(edit.get('references',[])):
                saved=next((job/'Inputs').glob(f'edit-reference-{n}.*'),None)
                if saved:
                    ref['path']=str(saved)
            for field in ('mask_path','painted_mask_path'):
                mask=edit.get(field)
                if mask and Path(mask).is_file():
                    retained=job/'Inputs'/('original-mask'+Path(mask).suffix)
                    if not retained.exists():
                        copy_file(Path(mask),retained)
                    edit[field]=str(retained)
        atomic(job/'Job.json',translate(manifest,job,target))
        relocate(folder,job,target)
        index(library_root(folder),category,ident,target)
        for remote in target.glob('Remote/*'):
            index(library_root(folder),'remote',remote.name,remote)
        try:
            job.parent.rmdir()
        except OSError:
            pass
        return target


def finish_media(record, result, status='Complete'):
    from .project_paths import library,lookup
    job = lookup(library(),'jobs',record['id'])
    if not job or job.parent.name!=STAGE or not job.name.endswith(']'):
        return result
    folder = job.parents[2]
    if status=='Complete' and (job/'Group.LTXD').exists():
        return result
    result_path = result.get('path') if isinstance(result,dict) else None
    if not result_path and isinstance(result,dict):
        result_path=next((v for v in result.values() if isinstance(v,str) and v.startswith(str(job/'Outputs')+'/') and Path(v).is_file()),None)
    if status=='Complete' and (not result_path or not Path(result_path).is_file()):
        status='Interrupted'
    if status=='Complete':
        path=Path(result_path)
        if not path.is_relative_to(job/'Outputs'):
            dest=job/'Outputs'/path.name
            copy_file(path,dest)
            result=translate(result,path,dest)
        for file in list((job/'Outputs').glob('*')):
            if not file.is_file() or str(file)==result.get('path'):
                continue
            if file.name.startswith(('source-input.', 'crop.', 'inpaint-mask.', 'edit-reference-')):
                section='Inputs'
            elif file.name.startswith(('h3-image-', 'step-', 'latent-preview-')):
                section='Previews'
            else:
                continue
            dest=job/section/file.name
            dest.parent.mkdir(exist_ok=True)
            if not dest.exists():
                file.rename(dest)
                result=translate(result,file,dest)
        manifest=read(job/'Job.json',{})
        manifest['output']=result.get('path',result_path)
        atomic(job/'Job.json',manifest)
    dest=finalize(folder,job,record['id'],status)
    return translate(result,job,dest)


def snapshot_inputs(job,folder):
    """Freeze every linked group member in the run; shared members keep one local copy."""
    from .revision_assets import LINKS, write_managed
    import json,zipfile
    archive=job/'Group.LTXD'
    if not archive.exists():
        return
    with zipfile.ZipFile(archive) as z:
        if set(z.namelist())!={LINKS,'project.json'}:
            return
        payload=json.loads(z.read('project.json'))
        links=json.loads(z.read(LINKS))
    copies={}
    moves=catalog(folder)['moves']
    for name,entry in links.items():
        source=resolve(folder,folder/entry[0],moves).resolve()
        if not source.is_relative_to(folder) or not source.is_file() or source.stat().st_size!=entry[1]:
            raise ValueError('Missing submitted asset '+name)
        if name.startswith(('grouped-assets/','previews/','references/')) and source.is_relative_to(folder/'Assets'):
            continue
        if source.is_relative_to(job):
            continue
        if source not in copies:
            dest=job/'Inputs'/'Media'/f'{len(copies)+1:03d}-{safe_title(source.stem)}{source.suffix}'
            if not dest.exists():
                copy_file(source,dest)
            if checksum(dest)!=checksum(source):
                raise ValueError('Submitted asset verification failed')
            copies[source]=dest
        entry[0]=str(copies[source].relative_to(folder))
    if copies:
        write_managed(archive,payload,links)


def remap_live(owner, folder, moves, destination=None):
    """Update only exact path prefixes. No filesystem work on the GUI thread."""
    from .models import Segment
    prefix=str(folder)+'/'
    def visit(value):
        if isinstance(value,str) and value.startswith(prefix):
            relative=value[len(prefix):]
            seen=set()
            while relative not in seen:
                seen.add(relative)
                candidate=relative
                while candidate and candidate not in moves:
                    candidate=candidate.rpartition('/')[0]
                if not candidate:
                    break
                relative=moves[candidate]+relative[len(candidate):]
            return str(destination or folder)+'/'+relative
        if isinstance(value,Segment):
            original = getattr(value,'_archive_source',None)
            if original:
                value._archive_source = (visit(original[0]),original[1])
            for key in ('media_path','preview_path','image_original_path','image_edit_state','crop_original_path'):
                if hasattr(value,key):
                    setattr(value,key,visit(getattr(value,key)))
        elif isinstance(value,dict):
            for k,v in value.items():
                value[k]=visit(v)
        elif isinstance(value,list):
            for i,v in enumerate(value):
                value[i]=visit(v)
        return value
    ident=folder.name[-33:-1]
    if owner.current_project_id==ident:
        for name in ('segments','render_group_options','video_render_cache','minimax_reference_images','minimax_drafts'):
            visit(getattr(owner,name,None))
        if hasattr(owner,'grouped_sequence'):
            visit(owner.grouped_sequence.data)
    visit(owner.project_sessions.get(ident))
    for job in owner.render_queue.jobs:
        if job.state in ('Complete','Failed','Cancelled'):
            job.output_path=visit(job.output_path)
            visit(job.portable)
            visit(job.preview_event)
