"""Physical library paths. A project's identity survives collection and name edits."""
import hashlib
from pathlib import Path
import re
import sqlite3
from contextlib import closing

MARKER = '.director-collection'
PROJECT = re.compile(r' \[([a-f0-9]{32})\]$')


def library_root(folder):
    parent = Path(folder).parent
    while parent != parent.parent and (parent / MARKER).is_file():
        parent = parent.parent
    return parent


def projects(root):
    """Walk only library levels. Never descend into jobs, media or other libraries."""
    pending = [Path(root)]
    while pending:
        parent = pending.pop()
        try:
            entries = list(parent.iterdir())
        except FileNotFoundError:
            continue
        for path in entries:
            if path.is_symlink() or not path.is_dir():
                continue
            if PROJECT.search(path.name) or (parent == root and path.name == 'Unassigned'):
                yield path
            elif (path / MARKER).is_file():
                pending.append(path)


def title(value, fallback='Project'):
    value = str(value or '').strip()
    text = re.sub(r'[\\/\x00-\x1f]', '_', value).strip('. ') or fallback
    # Leave space for the permanent ID even with multibyte titles.
    return text.encode()[:205].decode(errors='ignore').rstrip()


def location(root, meta):
    from .revision_store import identity, atomic, read
    from .project_transfer import COLLECTION_SEPARATOR
    root = Path(root)
    parent = root
    levels = [('archives', 'archive')] if meta.get('archived') else []
    collection = str(meta.get('collection') or '').strip()
    if collection:
        levels.append(('collections','container'))
    for part in collection.split(COLLECTION_SEPARATOR):
        if part.strip():
            levels.append((part.strip(), 'collection'))
    for label, kind in levels:
        name = title(label, 'Collection')
        if kind == 'collection' and (name.casefold() in {'collections','archives','network','unassigned','media','previews','workflows'}
                                      or name != label or PROJECT.search(name)):
            name += ' (' + hashlib.sha256(label.encode()).hexdigest()[:10] + ')'
        dest = parent / name
        if dest.is_symlink() or (dest/MARKER).is_symlink():
            raise ValueError('Unexpected link in library hierarchy')
        marker = dict(kind=kind, name=label)
        if not dest.exists():
            dest.mkdir(parents=True)
        if not (dest/MARKER).exists():
            if any(dest.iterdir()):
                raise FileExistsError(f'Unmanaged collection folder {dest}')
            atomic(dest/MARKER, marker)
        elif read(dest/MARKER) != marker:
            raise FileExistsError(f'Collection name conflict at {dest}')
        parent = dest
    return parent / f"{title(meta.get('name') or meta['id'])} [{identity(meta['id'])}]"


def prune(root, parent):
    while parent != root and (parent/MARKER).is_file() and parent.name != 'archives':
        marker = parent/MARKER
        if any(p != marker for p in parent.iterdir()):
            break
        data = marker.read_bytes()
        marker.unlink()
        try:
            parent.rmdir()
        except OSError:
            from .revision_store import atomic
            atomic(marker, data)
            break
        parent = parent.parent


def reindex(root, old, new):
    for filename, table, fields in [('JobIndex.sqlite','locations',('path',)),
                                     ('VideoIndex.sqlite','videos',('run','path'))]:
        if not (root/filename).is_file():
            continue
        before, after = old, new
        if table == 'locations':
            before, after = old.relative_to(root), new.relative_to(root)
        prefix = str(before) + '/'
        with closing(sqlite3.connect(root/filename, timeout=30)) as db, db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                continue
            for field in fields:
                db.execute(f'UPDATE OR REPLACE {table} SET {field}=? || substr({field},?) '
                           f'WHERE substr({field},1,?)=?', (str(after)+'/',len(prefix)+1,len(prefix),prefix))


def sync(root, key, active=()):
    """Move the whole tree together. Never edit hashed historical states."""
    from .revision_store import folder_for, identity, lock, read, atomic, _FOLDERS
    from .group_storage import translate
    from .project_paths import component
    key = component(key)
    root = Path(root)
    with lock(root/key), lock(root/'.collections'):
        old = folder_for(root,key)
        with lock(old):
            meta = read(old/'Project.meta.json')
            if not meta or key in active:
                return
            if str(meta['id']) != key or (old/'Project.meta.json').is_symlink():
                raise ValueError('Project identity mismatch')
            if any(old.glob('*/.pending/*')):
                return
            new = location(root,meta)
            if new != old:
                if new.exists() or new.is_symlink():
                    raise FileExistsError(new)
                old.rename(new)
                _FOLDERS[root,identity(key)] = new
            previous = Path(meta.get('projectPath') or '').parent
            if new == old and previous == new:
                return
            origin = old
            if (old == new and previous.is_relative_to(root) and '..' not in previous.parts
                    and previous.name.endswith(' ['+identity(key)+']')):
                origin = previous
            if origin != new:
                meta = translate(meta,origin,new)
                reindex(root,origin,new)
            meta['projectPath'] = str(new/'Project.LTXD')
            atomic(new/'Project.meta.json',meta)
            if old != new:
                prune(root,old.parent)
            return origin,new


def sync_library(root, active, stop):
    from .revision_store import read, lock, _FOLDERS
    from .local_generation import LOCAL_PROGRESS
    from .task_progress import report_progress
    folders = list(projects(root))
    for folder in folders:
        if PROJECT.search(folder.name):
            _FOLDERS[root,folder.name[-33:-1]] = folder
    errors, deferred, count = [], [], 0
    for i, folder in enumerate(folders):
        if stop():
            break
        if i % 20 == 0:
            report_progress(None, f'Checking project folders · {i+1} of {len(folders)}')
        try:
            path = folder/'Project.meta.json'
            if path.is_symlink():
                raise ValueError('Unexpected metadata link')
            meta = read(path)
            if not meta:
                continue
            key = str(meta['id'])
            from .revision_store import identity
            if not PROJECT.search(folder.name) or folder.name[-33:-1] != identity(key):
                raise ValueError('Project identity mismatch')
            if key in active:
                deferred.append(key)
                continue
            if meta.get('mergedInto'):
                # An interrupted merge never hides a source whose registration
                # was not committed. Keep its archive intact and visible.
                from .revision_store import folder_for,atomic
                owner = folder_for(root,meta['mergedInto'])
                if key not in read(owner/'Backups'/'Merged.json',{}) or not (owner/'Project.LTXD').is_file():
                    with lock(root/'.collections'):
                        if key not in read(owner/'Backups'/'Merged.json',{}) or not (owner/'Project.LTXD').is_file():
                            latest = read(path)
                            if latest.get('mergedInto')==meta['mergedInto']:
                                latest.pop('mergedInto')
                                atomic(path,latest)
            converted = (folder/'Backups').is_dir()
            if converted:
                from .group_storage import migrate_backups
                with lock(folder):
                    migrate_backups(folder,lambda:stop() or key in active)
            result = sync(root, key, active)
            if result or converted:
                count += 1
            if result:
                old, new = result
                if LOCAL_PROGRESS.get():
                    LOCAL_PROGRESS.get()(dict(kind='storageMoved',folder=str(old),destination=str(new),moves={}))
        except InterruptedError:
            if stop():
                break
            deferred.append(key)
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
            errors.append([str(folder.relative_to(root)),str(exc)])
    return count,errors,deferred
