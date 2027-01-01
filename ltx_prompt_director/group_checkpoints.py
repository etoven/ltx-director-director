"""Each saved timeline group is independently readable from its own run."""
from copy import deepcopy
from datetime import datetime
import json
import zipfile

from . import revision_store as store
from .group_storage import child,catalog,group_keys


def snapshot(state,key):
    from .revision_jobs import group_only
    # Do not copy unrelated frame payloads or gallery metadata into a group.
    group = str(key)
    source = {k:v for k,v in state.items() if k not in
              ('library','outputVideos','videoRenderCache','frames','renderGroupOptions')}
    source['frames'] = [f if str(f.get('render_group',0))==group else
                        {'render_group':f.get('render_group',0),'duration':f.get('duration',0)}
                        for f in state.get('frames',[])]
    source['renderGroupOptions'] = {group:state.get('renderGroupOptions',{}).get(group,{})}
    value = group_only(deepcopy(source),key)
    options = value['renderGroupOptions']['0']
    entry = state.get('library',{}).get('groupAttachments',{}).get(group,{})
    if 'clip' in entry and entry.get('revision',0)>=options.get('attachmentRevision',0):
        options['clip'] = deepcopy(entry['clip'])
    return value


def write_group(run,row,state):
    from .revision_assets import write_managed
    value = snapshot(state,row['group'])
    run.mkdir(parents=True,exist_ok=True)
    row['groupHash'] = store.digest(value)
    write_managed(run/'Group.LTXD',value,{})
    store.write_record(run,row)


def load_group(run,row):
    with zipfile.ZipFile(run/'Group.LTXD') as z:
        value = json.loads(z.read('project.json'))
    if store.digest(value)!=row['groupHash']:
        raise ValueError('The saved group snapshot could not be verified.')
    return value


def publish(folder,state,row,outputs=()):
    """The project revision is private bookkeeping, never a visible run."""
    groups = list(catalog(folder)['groups'].values())
    date = datetime.fromisoformat(row['date']).astimezone().strftime('%Y-%m-%d_%H%M%S')
    for key in group_keys(state):
        options = state.get('renderGroupOptions',{}).get(key,{})
        seq = options.get('sequenceId')
        ids = {f.get('id') for f in state['frames'] if str(f.get('render_group',0))==key and f.get('id')}
        g = next((g for g in groups if seq and g.get('sequence')==seq),None)
        g = g or next((g for g in groups if ids.intersection(g['segments'])),None)
        g = g or next((g for g in groups if g.get('current') and g['key']==key),None)
        label = g['name'] if g else store.safe_title(options.get('groupName') or f'Group {int(key)+1:02d}')
        ident = store.identity(row['backupGuid']+'-'+key)
        run = child(folder,label)/'Runs'/(date+' ['+ident+']')
        if run.exists():
            saved = store.read(run/'Revision.json',{})
            if saved.get('parent')==row['backupGuid'] and saved.get('groupHash'):
                load_group(run,saved)
                continue
            if saved or any(p.name not in ('Backup.txt','Group.LTXD') for p in run.iterdir()):
                raise FileExistsError(run)
        record = dict(row,backupGuid=ident,parent=row['backupGuid'],changes=[],
                      group=int(key),groupName=label)
        record.pop('outputs',None)
        matches = [item for item in outputs if str(item.get('group'))==key]
        if matches:
            record['outputs']=matches
        write_group(run,record,state)
        for item in matches:
            store.index_output(folder,run,item)
