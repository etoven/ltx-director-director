"""Discover possible versions and register verified, preserved project histories."""
from contextlib import ExitStack
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path
import re

from . import project_paths as paths
from .revision_store import atomic, folder_for, lock, master, read, reconstruct, records
from .task_progress import report_progress


def features(folder, groups):
    from .group_storage import checksum, child
    images, prompts, phrases = set(), [], set()
    for group in groups:
        if not group.get('current'):
            continue
        directory = child(folder,group['name'])
        for filename,info in group['files'].items():
            if (filename.startswith('Segment ') and Path(filename).suffix.lower() in
                    {'.png','.jpg','.jpeg','.webp','.bmp','.tif','.tiff','.avif','.heic','.gif','.jxl'}):
                path = child(directory,filename)
                if path.is_file():
                    cached = info.get('digest') if info.get('modified')==path.stat().st_mtime_ns else None
                    images.add(cached or checksum(path))
        grams = set()
        for name in ('Prompt.txt','Group Prompt.txt','Unified Prompt.txt'):
            file = child(directory,name)
            if file.is_file():
                words = re.findall(r'[^\W_]+',file.read_text(encoding='utf8',errors='replace').casefold())
                grams.update(zip(words,words[1:],words[2:],words[3:]))
        if grams:
            prompts.append((group['name'],len(group['segments']),grams))
            phrases.update(grams)
    return images,prompts,phrases


def prompt_reason(a,b):
    if a['phrases'].isdisjoint(b['phrases']):
        return
    for label,n,tokens in a['prompts']:
        for other,m,words in b['prompts']:
            if tokens.isdisjoint(words):
                continue
            small = min(len(tokens),len(words))
            common = len(tokens & words)
            if common < min(3,small) or common < min(12,small*.22):
                continue
            if not re.fullmatch(r'Group \d+',label) and SequenceMatcher(None,label.casefold(),other.casefold()).ratio()>=.76:
                return f'Similar prompts and group names · {label} / {other}'
            if n and m and abs(n-m)<=max(n,m)*.2:
                return f'Similar prompts and group sizes · {label} ({n}) / {other} ({m})'


def compare(a, b):
    reasons = []
    score = 0
    if a['hashes'] & b['hashes']:
        score = 100
        reasons.append('Identical output')
    images = len(a['images'] & b['images'])
    if images:
        score = max(score,85)
        reasons.append(f'{images} shared segment image'+('s' if images!=1 else ''))
    prompt = prompt_reason(a,b)
    if prompt:
        score = max(score,75)
        reasons.append(prompt)
    shared = len(a['segments'] & b['segments'])
    if shared:
        score = max(score, 90)
        reasons.append(f'{shared} shared segment IDs')
    x,y = sorted([a['words'],b['words']],key=len)
    if x and x == y:
        score = max(score,80)
        reasons.append('Same base name')
    elif len(x)>=5 and x in y:
        score = max(score,72)
        reasons.append('Partial name')
    elif x and y and (len(set(x.split()) & set(y.split()))>=2 or
                       (len(x)>=6 and SequenceMatcher(None,x,y).ratio()>=.76)):
        score = max(score,60)
        reasons.append('Similar names')
    if a['collection'] and a['collection']==b['collection']:
        reasons.append('Same collection')
    if a['count'] and a['count']==b['count'] and a['duration'] and a['duration']==b['duration']:
        reasons.append('Same length and segment count')
        if a['collection'] and a['collection']==b['collection']:
            score = max(score,35)
    if score:
        score += min(9,len(reasons)-1)
    return score,' · '.join(reasons)


def scan(root, selected, busy):
    from .group_storage import catalog
    rows = {}
    skipped = 0
    for path in paths.metadata_files(root):
        if path.name != 'Project.meta.json':
            continue
        try:
            m = read(path)
            key = paths.component(m['id'])
            if m.get('mergedInto') or (selected and key not in selected):
                continue
            folder = path.parent
            if key in busy or any(folder.glob('*/.pending/*')) or not (folder/'Project.LTXD').is_file():
                skipped += 1
                continue
            groups = catalog(folder)['groups'].values()
            name = str(m.get('name') or key)
            if len(rows)%10 == 0:
                report_progress(None,f'Checking segments and prompts · {len(rows)+1}')
            words = re.sub(r'\b(copy|version|take|backup|untitled|project|v?\d+)\b',' ',name.casefold())
            images,prompts,phrases = features(folder,groups)
            rows[key] = dict(images=images,prompts=prompts,phrases=phrases,name=name, words=' '.join(re.findall(r'\w+',words)),
                             collection=m.get('collection') or '', archived=bool(m.get('archived')),
                             date=str(m.get('savedAt') or '')[:16].replace('T',' '),
                             count=m.get('segmentCount'), duration=m.get('duration'),
                             hashes={v['sha256'] for v in m.get('outputVideos',[]) if v.get('sha256')},
                             segments={s for g in groups for s in g.get('segments',[]) if s},
                             stamp=stamp(folder))
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            skipped += 1
    pairs = {}
    for i,(a,b) in enumerate(combinations(rows,2)):
        if i%1000==0:
            report_progress(None,f'Comparing saved projects · {i:,} pairs')
        score,reason = compare(rows[a],rows[b])
        if score or selected:
            for first,second in ((a,b),(b,a)):
                pairs.setdefault(first, {})[second] = score,reason or 'Manually selected'
    for item in rows.values():
        for field in ('images','prompts','phrases','hashes','segments'):
            del item[field]
    return rows,pairs,skipped


def stamp(folder):
    return tuple((s.st_size,s.st_mtime_ns) for s in
                 ((folder/name).stat() for name in ('Project.LTXD','Project.meta.json')))


def merge(root, target, approved):
    """Verify saved state and move independent runs into the chosen master."""
    keys = sorted(approved)
    if target not in keys or len(keys)<2:
        raise ValueError('Select a master and at least one other project.')
    with ExitStack() as stack:
        for key in keys:
            stack.enter_context(lock(root/paths.component(key)))
        stack.enter_context(lock(root/'.collections'))
        folders = {key:folder_for(root,key) for key in keys}
        sources = {}
        for key,folder in folders.items():
            stack.enter_context(lock(folder))
            meta = read(folder/'Project.meta.json')
            if ((folder/'Project.meta.json').is_symlink() or (folder/'Project.LTXD').is_symlink()
                    or (folder/'Backups').is_symlink() or not meta or meta.get('id') != key or meta.get('mergedInto') or stamp(folder)!=approved[key]
                    or any(folder.glob('*/.pending/*'))):
                raise ValueError('A project changed or has pending work. Scan again.')
            report_progress(None,'Verifying '+str(meta.get('name',key)))
            head = master(folder).get('historyHead')
            if not head:
                raise ValueError('Project history is not ready. Finish project organization and scan again.')
            reconstruct(folder,head)
            if key != target:
                sources[key] = meta,head,list(records(folder))
        from .merge_runs import integrate
        return integrate(root,target,folders,sources)


def group_mapping(source, target):
    """Match historical groups to the master without changing authored group keys."""
    from .group_storage import catalog
    left = [g for g in catalog(source)['groups'].values() if g.get('current')]
    right = [g for g in catalog(target)['groups'].values() if g.get('current')]
    mapping = {}
    for group in left:
        for test in (
            lambda g: group.get('sequence') and g.get('sequence')==group['sequence'],
            lambda g: bool(set(group['segments']).intersection(g['segments'])),
            lambda g: g['name'].casefold()==group['name'].casefold(),
            lambda g: g['key']==group['key'],
            lambda g: len(left)==len(right)==1,
        ):
            candidates = [g for g in right if test(g)]
            if len(candidates)==1:
                mapping[group['key']] = candidates[0]['key']
                break
    return mapping


def show_jobs(queue,target,title,jobs):
    """Show preserved results in the master's queue without dispatching work."""
    from .render_queue import RenderJob,ACTIVE_STATES
    from .revision_store import uid
    members = [job for job in queue.jobs if job.project_id==target and job.group_id]
    batch = members[-1].group_id if members else uid()
    label = members[-1].group_title if members else title
    by_id = {job.id:job for job in queue.jobs}
    added = []
    for row in jobs:
        ident = row['id']
        if ident in queue.dismissed_ids:
            continue
        job = by_id.get(ident)
        if job and job.state in ACTIVE_STATES:
            continue
        if job:
            queue.jobs.remove(job)
        else:
            job = RenderJob(row['title'],target,'local','',row['kind'],id=ident,state=row['state'],
                            percent=100 if row['state']=='Complete' else None)
        job.group_id,job.group_title = batch,label
        job.project_id,job.render_group = target,row['group']
        job.output_path = row['path'] or job.output_path
        job.portable.pop('display_group',None)
        if job.portable.get('type')=='video' and row['group'] is not None:
            job.portable['source_group']=int(row['group'])
        added.append(job)
    pos = max((i+1 for i,j in enumerate(queue.jobs) if j.group_id==batch),default=len(queue.jobs))
    queue.jobs[pos:pos] = added
    queue.changed.emit()
