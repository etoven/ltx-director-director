"""Detached host mailboxes and durable, credential-free client job receipts."""
from collections import deque
import json
import copy
from pathlib import Path
import threading

FEATURE='detached-jobs-v1'


class DetachedJob:
    def __init__(self,request_id):
        self.request_id=request_id;self.job_id=None;self.sequence=0;self.acknowledged=False
        self.condition=threading.Condition();self.logs=deque(maxlen=32)
        self.preview=None;self.progress=None;self.artifacts={};self.terminal=None
    def put(self,item):
        kind,value=item
        with self.condition:
            self.sequence+=1;event=(self.sequence,kind,value)
            if kind=='event' and value.get('kind')=='preview':self.preview=event
            elif kind=='event' and value.get('kind')=='progress':self.progress=event
            elif kind=='event' and value.get('kind')=='artifact':
                self.artifacts[tuple(sorted(value))]=event
            elif kind in {'result','error','retry'}:self.terminal=event
            else:self.logs.append(event)
            self.condition.notify_all()
    def updates(self,after):
        with self.condition:
            self.condition.wait_for(lambda:self.sequence>after,timeout=.05)
            events=[*self.logs,self.progress,self.preview,*self.artifacts.values(),self.terminal]
            return sorted((event for event in events if event and event[0]>after),key=lambda event:event[0])


def legacy_receipts():
    from .local_generation import data_root
    return data_root() / 'remote-sessions'


def has_receipts():
    from .project_paths import library
    return (library() / 'JobIndex.sqlite').exists() or any(legacy_receipts().glob('*.json'))


def receipt_path(request_id):
    from .project_paths import library,lookup,component
    remote = lookup(library(),'remote',request_id)
    current = remote / 'Session.json' if remote else None
    if current and current.is_file():
        return current
    return legacy_receipts() / (component(request_id) + '.json')


def read_receipt(request_id):
    try:return json.loads(receipt_path(request_id).read_text(encoding='utf-8'))
    except (OSError,ValueError):return None


def save_receipt(request_id,value):
    from .queue_persistence import write_snapshot,clean
    from .project_paths import remote_directory
    path = remote_directory(request_id,value.get('record')) / 'Session.json'
    write_snapshot(path, clean(value))


def load_queue_with_receipts(path):
    path=Path(path)
    value=json.loads(path.read_text(encoding='utf-8')) if path.is_file() else dict(version=1,jobs=[],paused=True)
    from .queue_persistence import dismissed_jobs
    removed = dismissed_jobs(path) | set(value.get('removedStates', {}))
    value['jobs'] = [row for row in value.get('jobs', []) if row.get('id') not in removed]
    by_id={row['id']:row for row in value['jobs']}
    receipts={}
    from .project_paths import locations,resolve_saved
    sessions = locations(path.parent,'remote')
    sources = list(legacy_receipts().glob('*.json'))
    sources.extend(folder/'Session.json' for folder in sessions.values() if (folder/'Session.json').is_file())
    for source in sources:
        try:receipt=json.loads(source.read_text(encoding='utf-8'))
        except (OSError,ValueError):continue
        record=receipt.get('record')
        if not isinstance(record,dict) or not record.get('id') or record['id'] in removed:continue
        # Queue recovery is independent of the project library. A missing
        # archive/metadata file must not hide an accepted remote render.
        if receipt.get('status') in {'failed','cancelled'}:
            if record['id'] not in by_id:
                row=copy.deepcopy(record);row['state']='Failed' if receipt['status']=='failed' else 'Cancelled'
                row['error']=receipt.get('message','');value.setdefault('jobs',[]).append(row);by_id[row['id']]=row
        if receipt.get('status') in {'created','submitted','downloaded','cancel_requested'} and receipt.get('request_id'):
            row=by_id.get(record['id'])
            if row is None:
                row=copy.deepcopy(record)
                value.setdefault('jobs',[]).append(row);by_id[record['id']]=row
            row.setdefault('portable',{}).setdefault('remote_request_id',receipt['request_id'])
            receipts[receipt['request_id']]=receipt
    # The queue snapshot is itself a durable receipt. A separate receipt may
    # be absent after interrupted writes, migration or restoring a backup.
    for row in value.get('jobs',[]):
        request_id=row.get('portable',{}).get('remote_request_id')
        attempted=row.get('state') in {'Rendering','Cancelling'} or row.get('portable',{}).get('remote_attempted') or row.get('portable',{}).get('remote_resume_only')
        if row.get('source')=='network' and request_id and attempted and row.get('state') in {'Waiting','Rendering','Cancelling'}:
            row['portable']['remote_attempted']=True
            receipts.setdefault(request_id,dict(request_id=request_id,record=copy.deepcopy(row),
                target=copy.deepcopy(row.get('remote_target',{})),status='submitted'))
    value['remote_receipts']=receipts
    return resolve_saved(value,path.parent)


def prune_receipts(snapshot):
    """Only discard receipts after their terminal queue state is durable."""
    for row in snapshot.get('jobs',[]):
        request_id=row.get('portable',{}).get('remote_request_id')
        if not request_id:continue
        receipt=read_receipt(request_id)
        if receipt and ((row.get('state')=='Complete' and receipt.get('status')=='downloaded') or
                        (row.get('state')=='Cancelled' and receipt.get('status')=='cancelled')):
            receipt_path(request_id).unlink(missing_ok=True)
