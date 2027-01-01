"""Physical project paths. The queue stores IDs, never directory aliases."""
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
import re
import sqlite3
from contextlib import closing
from uuid import uuid4

CURRENT_JOB = ContextVar('director_current_job', default=None)


def library():
    from PySide6.QtCore import QStandardPaths
    root = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)) / 'projects'
    root.mkdir(parents=True, exist_ok=True)
    return root


def component(value):
    value = str(value)
    if not value or value in ('.', '..') or Path(value).name != value or '\\' in value:
        raise ValueError('Invalid storage identifier')
    return value


def metadata(root, ident):
    from .revision_store import folder_for
    key = component(ident or "unsaved")
    path = folder_for(root, key) / 'Project.meta.json'
    return path if path.exists() else Path(root) / (key + '.meta.json')


def archive(root, ident):
    from .revision_store import folder_for
    key = component(ident or 'unsaved')
    path = folder_for(root, key) / 'Project.LTXD'
    return path if path.exists() else Path(root) / (key + '.LTXD')


def assets(root, ident):
    from .revision_store import folder_for
    key = component(ident)
    path = folder_for(root, key) / 'Assets'
    old = Path(root) / 'media' / key
    return old if not path.exists() and old.is_dir() else path


def metadata_files(root):
    from .library_folders import projects
    for folder in projects(Path(root)):
        path = folder/'Project.meta.json'
        if path.is_file() and not path.is_symlink():
            from .revision_store import _FOLDERS
            if folder.name.endswith(']'):
                _FOLDERS[Path(root),folder.name[-33:-1]] = folder
            yield path
    yield from (p for p in Path(root).glob('*.meta.json') if not p.is_symlink())


def library_parent(path):
    from .library_folders import library_root
    return library_root(path.parent) if path.name == 'Project.meta.json' and path.parent.name.endswith(']') else path.parent


def job_id(directory):
    if directory.parent.name in ('Runs','.pending','Incomplete Jobs') and (directory/'Revision.json').is_file():
        from .revision_store import read
        ident = read(directory/'Revision.json').get('jobId')
        if ident:
            return component(ident)
    match = re.search(r'\[([a-fA-F0-9]{32})\]$', directory.name)
    return match[1] if match else component(directory.name)


def index(root, category, ident, path):
    relative = Path(path).relative_to(root)
    with closing(sqlite3.connect(root / 'JobIndex.sqlite', timeout=30)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS locations (kind TEXT,id TEXT,path TEXT,PRIMARY KEY(kind,id))')
        db.execute('INSERT OR REPLACE INTO locations VALUES(?,?,?)',(category,component(ident),str(relative)))


def locations(root, category, ident=None):
    db_path = root / 'JobIndex.sqlite'
    if not db_path.is_file():
        return {}
    with closing(sqlite3.connect(db_path,timeout=5)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='locations'").fetchone():
            return {}
        rows = db.execute('SELECT id,path FROM locations WHERE kind=?' +
                          (' AND id=?' if ident is not None else ''),
                          (category, str(ident)) if ident is not None else (category,))
        return {key:root/path for key,path in rows if not Path(path).is_absolute()
                and '..' not in Path(path).parts}


def lookup(root, category, ident):
    path = locations(root, category, ident).get(str(ident))
    if path and not path.exists():
        path = Path(resolve_saved(str(path),root))
    if path and path.exists() and path.resolve().is_relative_to(root.resolve()):
        return path


def job_path(ident):
    from .local_generation import data_root
    ident = component(ident)
    root = library()
    path = lookup(root, 'jobs', ident)
    if path:
        return path
    old = data_root() / 'jobs' / ident
    if old.exists():
        return old.resolve()
    # A restored library can be opened before the background index rebuild.
    if not (root/'JobIndex.sqlite').exists() and re.fullmatch('[a-f0-9]{32}',ident):
        from .library_folders import projects
        found = next((job for project in projects(root)
                      for job in project.glob('Runs/*/Jobs/* [[]'+ident+']')),None)
        if found:
            return found
    return root / '.pending' / ident


def media_job(record=None, *, root=None, category='jobs', when=None, source=None):
    """Create a job for media work without inventing a video revision."""
    from .revision_store import atomic, folder_for, lock, safe_title
    record = record or CURRENT_JOB.get() or {}
    root = root or library()
    ident = component(record.get('id') or uuid4().hex)
    project = record.get('project_id')
    kind = safe_title(record.get('operation') or record.get('kind') or 'Media')
    with lock(root / ident):
        existing = lookup(root, category, ident)
        if existing:
            return existing
        if project:
            folder = folder_for(root, component(project), 'Network' if root.name == 'Network' else None)
        else:
            folder = root / 'Unassigned'
        stamp = when or datetime.now()
        from .group_storage import group_folder, STAGE
        from .revision_store import master
        group = record.get('render_group')
        if group is not None and (folder/'Project.LTXD').is_file():
            base = group_folder(folder,group,master(folder))
        else:
            from .group_storage import child
            base = child(folder, 'Project Media' if project else kind)
        job = base / STAGE / (stamp.strftime('%Y-%m-%d_%H%M%S') + ' - ' + kind + ' [' + ident + ']')
        job.parent.mkdir(parents=True, exist_ok=True)
        if source:
            source.rename(job)
        else:
            job.mkdir(exist_ok=True)
        if not (job / 'Job.json').exists() and not (job / 'inputs/job.json').exists():
            atomic(job / 'Job.json',dict(id=ident,project_id=project,kind=kind,render_group=group,storageCategory=category,created=stamp.isoformat()))
        if record.get('edit'):
            from .revision_store import read
            atomic(job/'Job.json',dict(read(job/'Job.json',{}),edit=record['edit']))
        if record.get('prompt'):
            atomic(job/'Prompt.txt',record['prompt'].encode())
        index(root, category, ident, job)
        return job


def work_directory(kind):
    record = CURRENT_JOB.get()
    if not record and kind not in ('image','audio','video'):
        from tempfile import mkdtemp
        return Path(mkdtemp(prefix='director-worker-'))
    job = media_job(record or dict(kind=kind.title()))
    output = job / 'Outputs'
    output.mkdir(exist_ok=True)
    return output


def remote_directory(request_id, record):
    root = library()
    existing = lookup(root, 'remote', request_id)
    if existing:
        return existing
    job = media_job(record or dict(id=request_id,kind='Remote'))
    path = job / 'Remote' / component(request_id)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    index(root, 'remote', request_id, path)
    return path


def resolve_saved(value, root=None, data=None):
    """Translate old absolute paths when opening a saved document or queue."""
    from .local_generation import data_root
    root = root or library()
    data = data or data_root()
    prefixes = {str(data / name) + '/': name for name in
                ('jobs','remote','network-inputs','editor-sources','network-projects')}
    prefixes[str(root / 'media') + '/'] = 'media'
    cache = {}
    moves = {}
    def moved(v):
        from .group_storage import catalog,resolve
        path=Path(v)
        if path.is_relative_to(root) and '..' not in path.parts:
            parts=path.relative_to(root).parts
            from .library_folders import PROJECT
            from .revision_store import folder_for
            start = int(bool(parts and parts[0]=='Network'))
            for i,part in enumerate(parts[start:],start):
                match = PROJECT.search(part)
                if not match and part != 'Unassigned':
                    continue
                folder = root.joinpath(*parts[:i+1])
                if match:
                    if folder not in cache:
                        cache[folder] = folder_for(root/'Network' if start else root,match[1])
                    current = cache[folder]
                    if not current.is_dir() and not start:
                        if 'merged' not in cache:
                            from .revision_store import read
                            cache['merged'] = read(root/'.MergedProjects.json',{})
                        owner = cache['merged'].get(match[1])
                        if owner:
                            current = folder_for(root,owner)
                            path = current/'.sources'/match[1]/Path(*parts[i+1:])
                            folder = current
                    if current != folder and current.is_dir():
                        path = current.joinpath(*parts[i+1:])
                        folder = current
                if folder not in moves:
                    moves[folder]=catalog(folder)['moves']
                return str(resolve(folder,path,moves[folder]))
        return v
    def visit(v):
        if isinstance(v, dict):
            return {k:visit(item) for k,item in v.items()}
        if isinstance(v, list):
            return [visit(item) for item in v]
        if not isinstance(v,str) or not v.startswith('/'):
            return v
        for prefix, kind in prefixes.items():
            if not v.startswith(prefix):
                continue
            ident, _, rest = v[len(prefix):].partition('/')
            if not ident or ident in ('.','..') or '..' in Path(rest).parts or rest.startswith('/'):
                return v
            if (kind,ident) not in cache:
                cache[kind,ident] = assets(root,ident) if kind == 'media' else lookup(root,kind,ident)
            base = cache[kind,ident]
            if base:
                dest = base / rest
                renamed = {'inputs/prompt.txt':'Prompt.txt', 'inputs/job.json':'Job.json',
                           'inputs/project.ltxd':'Group.LTXD'}
                if rest in renamed and (base / renamed[rest]).is_file():
                    dest = base / renamed[rest]
                if not dest.exists() and (base / 'Previews' / rest).is_file():
                    dest = base / 'Previews' / rest
                if rest.startswith('conditioning-frames/') and (base/'Conditioning').is_dir():
                    dest = base/'Conditioning'/rest.split('/',1)[1]
                if rest == 'video.mp4' and (base/'Outputs/Output.mp4').exists():
                    dest = base/'Outputs/Output.mp4'
                return moved(str(dest))
        if v.startswith(str(root) + '/') and Path(v).parent == root and v.endswith('.LTXD'):
            return str(archive(root,Path(v).stem))
        return moved(v)
    return visit(value)
