"""Join source history branches and move their files without copying media."""
from datetime import datetime
from pathlib import Path
import re
import shutil

from . import revision_store as store
from .group_storage import catalog, child, group_folder, migrate_backups, INDEX
from .group_migration import verify_tree
from .library_folders import reindex, prune
from .task_progress import report_progress


class Moves:
    """Record inverse renames before touching originals, including replaced JSON."""
    def __init__(self,root):
        self.root = root
        self.work = root/('.merge-'+store.uid())
        self.work.mkdir(mode=0o700)
        self.log = self.work/'moves.jsonl'
        self.steps = []

    def move(self,source,dest):
        import os
        if (source.resolve()!=source or dest.resolve()!=dest or dest.exists()
                or not source.is_relative_to(self.root) or not dest.is_relative_to(self.root)):
            raise ValueError('Unsafe or occupied merge path '+str(dest))
        dest.parent.mkdir(parents=True,exist_ok=True)
        with self.log.open('ab') as stream:
            stream.write(store.encode([str(p.relative_to(self.root)) for p in (source,dest)]) + b'\n')
            stream.flush()
            os.fsync(stream.fileno())
        self.steps.append((source,dest))
        if dest.parent==self.work and source.is_dir() and any(source.iterdir()):
            raise ValueError('A source folder changed while merging')
        source.rename(dest)

    def replace(self,path,value):
        if path.exists():
            self.move(path,self.work/store.uid())
        temp = self.work/store.uid()
        store.atomic(temp,value)
        self.move(temp,path)

    def rollback(self):
        for old,new in reversed(self.steps):
            if new.exists():
                if old.exists():
                    raise FileExistsError('Merge recovery needs review at '+str(old))
                old.parent.mkdir(parents=True,exist_ok=True)
                new.rename(old)
            parent = new.parent
            while parent != self.root and parent != self.work and parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
                parent = parent.parent
        shutil.rmtree(self.work)


def recover(root):
    """Undo a stopped merge before project discovery."""
    import json
    for work in root.glob('.merge-*'):
        if not re.fullmatch(r'\.merge-[0-9a-f]{32}',work.name) or work.is_symlink():
            continue
        log = work/'moves.jsonl'
        if not log.is_file() or log.is_symlink() or (work/'committed').exists():
            continue
        moves = Moves.__new__(Moves)
        moves.root,moves.work,moves.steps = root,work,[]
        for line in log.read_bytes().splitlines(keepends=True):
            if not line.endswith(b'\n'):
                break
            pair = tuple(root/p for p in json.loads(line))
            if len(pair)!=2 or any('..' in p.parts or p.resolve()!=p or not p.is_relative_to(root)
                                   or p==root for p in pair):
                raise ValueError('Invalid merge recovery path')
            moves.steps.append(pair)
        moves.rollback()


def integrate(root,target,folders,sources):
    from .library_merge import group_mapping
    from .revision_store import master, records, read, reconstruct
    from .project_paths import job_id
    main = folders[target]
    anchor = master(main)
    base = store.state_from(anchor)
    data = catalog(main)
    redirects = read(root/'.MergedProjects.json',{})
    existing = set(records(main))
    jobs = []
    relocations = []
    tx = Moves(root)
    try:
        for key,(meta,head,_) in sources.items():
            source = folders[key]
            report_progress(None,'Verifying runs · '+meta['name'])
            original = master(source)
            migrate_backups(source)
            verify_tree(source,original)
            paths = records(source)
            if existing.intersection(paths):
                raise ValueError('The projects already share revision IDs. No projects merged.')
            existing.update(paths)
            groups = catalog(source)
            mapping = group_mapping(source,main)
            active = [g for g in groups['groups'].values() if g.get('current')]
            if not active or any(g['key'] not in mapping for g in active):
                raise ValueError('No matching master group for every group in '+meta['name'])
            # Attach the root to the master with one reversible delta. All
            # descendant changes and the archived source manifest stay intact.
            for ident,path in paths.items():
                row = read(path)
                if not row['parent']:
                    prior = reconstruct(source,ident)
                    row.update(parent=anchor['historyHead'],changes=list(store.diff(base,prior)))
                    tx.replace(path,row)
            stamp = datetime.fromisoformat(read(paths[head])['date']).astimezone().strftime('%Y-%m-%d_%H%M%S')
            guid = source.name[-33:-1]
            prefix = Path('.sources')/guid
            moves = data['moves']
            def register(old,new):
                moves[str(prefix/old.relative_to(source))] = str(new.relative_to(main))
                relocations.append((old,new))
            for old,new in groups['moves'].items():
                moves[str(prefix/old)] = str(prefix/new)
            for prior,item in groups.get('imports',{}).items():
                moves[str(Path('.sources')/prior)] = str(prefix/'.sources'/prior)
                data.setdefault('imports',{})[prior] = dict(item,mapping={
                    k:mapping[v] for k,v in item['mapping'].items() if v in mapping})
                redirects[prior] = target
            data.setdefault('imports',{})[guid] = dict(name=meta['name'],mapping=mapping)
            redirects[guid] = target
            for group in active:
                number = group['key']
                dest = group_folder(main,mapping[number])
                src = child(source,group['name'])
                ident = store.uid()
                run = dest/'Runs'/(stamp+' ['+ident+']')
                snapshot = dict(read(paths[head]),parent=head,changes=[],kind='merged',
                                backupGuid=ident,jobId=ident,group=int(number),groupName=group['name'],
                                title='Merged version · '+meta['name'],projectGuid=guid,output=None)
                temp = tx.work/ident
                from .group_checkpoints import write_group
                write_group(temp,snapshot,store.state_from(original))
                store.atomic(temp/'Job.json',dict(id=ident,kind='Merged group',project_id=target,
                             sourceProject=key,title=meta['name'],render_group=mapping[number],
                             storageJobId=ident,storageState='Complete',created=snapshot['date']))
                tx.move(temp,run)
                for file in list(src.iterdir()):
                    if not file.is_file() or file.name.startswith('.'):
                        continue
                    section = 'Outputs' if file.name.startswith('Output') else 'Inputs'
                    destfile = run/file.name if file.name.endswith('Prompt.txt') else run/section/file.name
                    tx.move(file,destfile)
                    register(file,destfile)
                jobs.append((key,ident,mapping[number],meta['name'],run))
            # Preserve original job IDs, all submitted inputs, and unfinished attempts.
            by_name = {g['name']:g['key'] for g in active}
            for section in ('Runs','Incomplete Jobs'):
                for job in list(source.glob('*/'+section+'/*')):
                    if not job.is_dir():
                        continue
                    previous = job.parents[1].name
                    number = mapping.get(by_name.get(previous))
                    dest = group_folder(main,number) if number is not None else child(main,previous)
                    relocated = dest/section/job.name
                    tx.move(job,relocated)
                    register(job,relocated)
                    if (relocated/'Job.json').is_file() or (relocated/'Outputs').exists():
                        jobs.append((key,job_id(relocated),number,meta['name'],relocated))
            for detail in list((source/'.Details').glob('*.json')):
                tx.move(detail,main/'.Details'/detail.name)
            for directory in list(source.glob('*/Runs'))+list(source.glob('*/Incomplete Jobs')):
                if not any(directory.iterdir()):
                    tx.move(directory,tx.work/store.uid())
            for g in active:
                directory = child(source,g['name'])
                if not any(directory.iterdir()):
                    tx.move(directory,tx.work/store.uid())
            original_dir = main/'Assets'/'Projects'/guid
            tx.move(source/'Project.LTXD',original_dir/'Original.LTXD')
            register(source/'Project.LTXD',original_dir/'Original.LTXD')
            for part in list(source.iterdir()):
                tx.move(part,original_dir/part.name)
            tx.move(source,tx.work/store.uid())
            register(source,original_dir)
        tx.replace(main/INDEX,data)
        tx.replace(root/'.MergedProjects.json',redirects)
        report_progress(None,'Checking merged history')
        verify_tree(main,anchor)
        for old,new in relocations:
            if new.is_dir():
                reindex(root,old,new)
        from .project_paths import index
        results = []
        for _,ident,number,name,path in jobs:
            manifest = read(path/'Job.json',{})
            index(root,manifest.get('storageCategory','jobs'),ident,path)
            output = next((p for p in (path/'Outputs').glob('*') if p.is_file() and
                           p.suffix.lower() in ('.mp4','.mov','.webm','.mkv','.png','.jpg','.webp','.wav','.flac')
                           and not p.name.startswith(('Output-first','Output-last'))),None)
            kind = 'Video' if output and output.suffix.lower() in store.VIDEO else 'Image' if output else 'History'
            results.append(dict(id=ident,title=name+' · '+path.name[:17],group=number,kind=kind,
                                path=str(output or ''),state='Complete' if path.parent.name=='Runs' else 'Failed'))
        store.atomic(tx.work/'committed',True)
    except Exception:
        tx.rollback()
        for old,new in reversed(relocations):
            if old.is_dir():
                reindex(root,new,old)
        raise
    shutil.rmtree(tx.work)
    for key in sources:
        prune(root,folders[key].parent)
    return results
