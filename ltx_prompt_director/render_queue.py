"""A GUI-thread FIFO per render destination, with cooperative cancellation."""
from dataclasses import dataclass, field
import threading
import math
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4
from PySide6.QtCore import QObject, QTimer, Signal

ACTIVE_STATES={'Waiting','Rendering','Cancelling'}


def render_destination(source, target):
    if source != 'network':
        return source, ''
    # Discovery IDs and listening ports change when the host restarts.
    host = urlsplit(target.get('url') or '').hostname
    return source, host or target.get('id') or target.get('name', '')


@dataclass
class RenderJob:
    title: str
    project_id: str
    source: str
    model: str
    kind: str
    details: str = ''
    id: str = field(default_factory=lambda:uuid4().hex)
    workspace_key: tuple = ()
    generation_number: int = 0
    portable: dict = field(default_factory=dict,repr=False)
    recipe: dict = field(default_factory=dict,repr=False)
    force_render: bool = False
    render_group: str | None = None
    group_id: str = ''
    group_title: str = ''
    dependencies: tuple = ()
    output_path: str = ''
    intermediate: bool = False
    state: str = 'Waiting'
    percent: float | None = None
    message: str = ''
    error: str = ''
    detach: threading.Event = field(default_factory=threading.Event,repr=False)
    cancel: threading.Event = field(default_factory=threading.Event,repr=False)
    operation: object = field(default=None,repr=False)
    args: tuple = field(default_factory=tuple,repr=False)
    finished: object = field(default=None,repr=False)
    failed: object = field(default=None,repr=False)
    progress: object = field(default=None,repr=False)
    conditioning_tracks: dict = field(default_factory=dict, repr=False)
    preview_event: dict = field(default_factory=dict, repr=False)
    latest_progress_event: dict = field(default_factory=dict, repr=False)
    verbose_lines: list = field(default_factory=list, repr=False)
    started: object = field(default=None,repr=False)
    cancelled: object = field(default=None,repr=False)
    mode: str = ''
    eta_seconds: float | None = None
    queue_run_id: str = ''
    sampling_step: int = 0
    sampling_steps: int = 0
    group_badge: str = field(default='', repr=False)
    network_layer: str = ''
    eta_updated_at: float | None = None
    expected_seconds: float | None = None
    started_at: float | None = None
    elapsed_seconds: float | None = None
    packing_inputs: bool = field(default=False, repr=False)
    reused: bool = False
    remote_target: dict = field(default_factory=dict,repr=False)

    status_tag: str = ''
    return_to_pending: bool = False
    render_stage: tuple = ('prepare', 'Preparing inputs')

    @property
    def destination(self):
        return render_destination(self.source, self.remote_target)

    @property
    def progress_event(self):
        if self.state=='Waiting':
            return dict(percent=None,eta_seconds=None,message=self.message or 'Pending')
        return dict(percent=self.percent,
                    eta_seconds=self.eta_seconds if self.state=='Rendering' else None,
                    message=self.message or 'Preparing…')

    @property
    def display_group(self):
        if self.render_group is None:
            return None
        return self.portable.get('display_group') or int(self.render_group) + 1

    @property
    def model_label(self):
        mode={'fl2va':'FL2VA','ref2va':'Ref2VA'}.get(self.mode,'')
        return f'{mode} · {self.model}' if mode else self.model


def estimated_remaining(jobs, now=None):
    """Estimate wall time using destination availability and producer finish times."""
    available = {}
    finish = {}
    # A Render Now job can be running below waiting tiles in visual order.
    for job in sorted(jobs, key=lambda entry: entry.state == 'Waiting'):
        duration = job.eta_seconds if job.eta_seconds is not None else job.expected_seconds
        if duration is None:
            return None
        if now is not None and job.state == 'Rendering' and job.eta_seconds is not None and job.eta_updated_at is not None:
            duration = max(0, duration - max(0, now - job.eta_updated_at))
        start = max((finish.get(parent, 0) for parent in job.dependencies), default=0)
        end = max(start, available.get(job.destination, 0)) + duration
        available[job.destination] = finish[job.id] = end
    return max(available.values(), default=0)


class RenderQueue(QObject):
    changed=Signal()
    job_event=Signal(object,object)
    _gpu_checked=Signal(str,object)

    def __init__(self,executor,parent=None):
        super().__init__(parent);self.executor=executor;self.jobs=[]
        self._running = {}
        self.callback_job = None
        self._priorities = {}
        self.snapshot_video = None
        self.prepare_video = None
        self.stage_video = None
        self.paused=False;self.closing=False
        self.dismissed_ids = set()
        self._removed_states = {}
        self._removed_outputs = {}
        self._remove_when_finished = set()
        self._notify=QTimer(self);self._notify.setSingleShot(True);self._notify.setInterval(60)
        self._notify.timeout.connect(self.changed)
        self.changed.connect(self.update_estimates)
        from .gpu_queue import GpuLease
        self._gpu_lease=GpuLease();self._gpu_check_pending=False
        self._gpu_checked.connect(self._gpu_ready)
        self._gpu_retry=QTimer(self);self._gpu_retry.setSingleShot(True);self._gpu_retry.setInterval(1500)
        self._gpu_retry.timeout.connect(self._advance)
        self._image_model_warm=False

    @property
    def running_jobs(self):
        return tuple(self._running.values())

    @property
    def active(self):
        return self.callback_job or next(iter(self._running.values()), None)

    def is_running(self, job):
        return self._running.get(job.destination) is job

    def destination_busy(self, job):
        return job.destination in self._running

    def _callback(self, job, callback, *args):
        previous = self.callback_job
        self.callback_job = job
        try:
            return callback(*args)
        finally:
            self.callback_job = previous

    @property
    def remaining_video_jobs(self):
        return [job for job in self.jobs if job.kind=='Video' and job.state in {'Waiting','Rendering'}]

    @property
    def estimated_video_seconds(self):
        return estimated_remaining(self.remaining_video_jobs)

    def update_estimates(self):
        jobs=[job for job in self.jobs if job.state in {'Waiting','Rendering'}]
        now=time.monotonic()
        for job in jobs:
            current = self._running.get(job.destination)
            fallback = current.eta_seconds if current and current.kind == job.kind else None
            if fallback is not None and current.started_at is not None:
                fallback += max(0, (current.eta_updated_at or now) - current.started_at)
            completed=[other for other in self.jobs if other.state=='Complete' and other.kind==job.kind
                       and other.model==job.model and other.destination==job.destination and not other.reused
                       and other.elapsed_seconds is not None and other.elapsed_seconds>0]
            batch=[other for other in completed if job.group_id and other.group_id==job.group_id]
            history=batch or completed
            average=sum(other.elapsed_seconds for other in history)/len(history) if history else None
            if job.state=='Rendering' and job.eta_seconds is not None:
                estimate=job.eta_seconds
            elif average is not None:
                elapsed=max(0,now-job.started_at) if job.state=='Rendering' and job.started_at is not None else 0
                estimate=max(0,average-elapsed)
            else:estimate=fallback
            job.expected_seconds=estimate

    def enqueue(self,operation,args,finished,failed,*,title,project_id='',source='local',model='',kind='Image',details='',progress=None,cancel=None,started=None,cancelled=None,group_id='',group_title='',dependencies=(),intermediate=False,workspace_key=(),generation_number=0,mode='',remote_target=None,render_group=None,replay_factory=None,force_render=False,portable=None,bundle_source=None,join_project_group=False):
        if self.closing:raise RuntimeError('Render queue is closing')
        job=RenderJob(title,str(project_id or ''),source,model,kind,details,
                      operation=operation,args=args,finished=finished,failed=failed,
                      progress=progress,started=started,cancelled=cancelled,
                      group_id=group_id,group_title=group_title,dependencies=tuple(dependencies),intermediate=intermediate,
                      workspace_key=workspace_key,generation_number=generation_number,mode=mode,remote_target=dict(remote_target or {}),
                      render_group=str(render_group) if render_group is not None else None)
        job.portable=dict(portable or {})
        if source=="network" and job.portable:job.portable.setdefault("remote_request_id",uuid4().hex)
        job.force_render=force_render
        job.recipe=dict(operation=operation,args=args,finished=finished,failed=failed,progress=progress,
            started=started,cancelled=cancelled,factory=replay_factory)
        if cancel is not None:job.cancel=cancel
        job.queue_run_id = next((other.queue_run_id for other in self.jobs
                                 if other.state in ACTIVE_STATES and other.queue_run_id), job.id)
        position = self._project_group_position(job) if join_project_group else len(self.jobs)
        self.jobs.insert(position, job)
        if self.snapshot_video and job.portable.get('type') == 'video':
            self.snapshot_video(job, bundle_source)
        self.changed.emit();self._advance()
        return job

    def _project_group_position(self, job):
        if not job.project_id or job.kind != 'Video' or job.render_group is None or job.group_id:
            return len(self.jobs)
        earliest = max((i + 1 for i, entry in enumerate(self.jobs) if entry.id in job.dependencies), default=0)
        batches = {}
        for i, entry in enumerate(self.jobs):
            if entry.group_id and entry.project_id == job.project_id:
                batches.setdefault(entry.group_id, []).append((i, entry))
        eligible = [members for members in batches.values() if members[-1][0] + 1 >= earliest]
        if not eligible:
            return len(self.jobs)
        # Prefer the latest batch containing this timeline group, then the latest project batch.
        members = max(eligible, key=lambda rows: (any(entry.render_group == job.render_group for _, entry in rows),
                                                  rows[-1][0]))
        job.group_id, job.group_title = members[-1][1].group_id, members[-1][1].group_title
        same = [i for i, entry in members if entry.render_group == job.render_group]
        if same:
            return max(earliest, same[-1] + 1)
        return next((i for i, entry in members if i >= earliest and entry.display_group is not None
                     and entry.display_group > job.display_group), members[-1][0] + 1)

    def set_paused(self,paused):
        self.paused=bool(paused);self.changed.emit()
        QTimer.singleShot(0,self._advance)

    def waiting_positions(self):
        candidates = self._candidates()
        counts = {}
        positions = {}
        # Prioritized candidates have the first position on their destination.
        for destination, job in candidates.items():
            if job.state == 'Waiting' and job.destination == destination:
                positions[job.id] = 1
                counts[destination] = 1
        for job in self.jobs:
            if job.state == 'Waiting' and job.id not in positions:
                position = counts.get(job.destination, 0) + 1
                positions[job.id] = position
                counts[job.destination] = position
        return positions

    def position(self, job):
        return self.waiting_positions().get(job.id, 0)

    def for_project(self,project_id):
        if not project_id:return None
        jobs=[j for j in self.jobs if j.project_id==str(project_id) and j.state in ACTIVE_STATES]
        return next((j for j in jobs if j.state!='Waiting'),jobs[0] if jobs else None)

    def schedule_next(self, job):
        self._priorities[job.destination] = (job, False)
        self.changed.emit()
        QTimer.singleShot(0, self._advance)

    def _reset_attempt(self, job):
        # Some local operations close over this event. Reset it only after the
        # old worker has returned, so both the operation and executor see it.
        job.cancel.clear()
        job.detach.clear()
        job.return_to_pending = False
        job.render_stage = ('prepare', 'Preparing inputs')
        job.state = 'Waiting'
        job.percent = job.started_at = job.elapsed_seconds = job.eta_seconds = job.eta_updated_at = None
        job.sampling_step = job.sampling_steps = 0
        job.message = job.error = job.network_layer = job.output_path = ''
        job.preview_event = {}
        job.latest_progress_event = {}
        job.verbose_lines.clear()
        job.conditioning_tracks = {}
        job.reused = False
        if job.source == 'network' and job.portable:
            job.portable['remote_request_id'] = uuid4().hex
            job.portable.pop('remote_attempted', None)
            job.portable.pop('remote_resume_only', None)
        for field in ('operation', 'args', 'finished', 'failed', 'progress', 'started', 'cancelled'):
            setattr(job, field, job.recipe[field])

    def requeue(self, job):
        if job not in self.jobs or job.state != 'Cancelled' or not job.recipe or self.is_running(job):
            return
        self._reset_attempt(job)
        previous = job.portable.get('previous_job')
        if previous:
            state = next((entry.state for entry in self.jobs if entry.id == previous),
                         self._removed_states.get(previous))
            if state in {None, 'Failed', 'Cancelled'}:
                self._use_timeline_predecessor(job)
        self.changed.emit()
        QTimer.singleShot(0, self._advance)

    def _interrupt_to_pending(self, job):
        active = self._running.get(job.destination)
        if active is not None and active.state == 'Rendering' and active is not job:
            # A non-video dependency may require this exact producer's output.
            parents = set(job.dependencies)
            by_id = {entry.id: entry for entry in self.jobs}
            visited = set()
            while parents:
                key = parents.pop()
                if key == active.id:
                    return
                if key not in visited and key in by_id:
                    visited.add(key)
                    parents.update(by_id[key].dependencies)
            active.return_to_pending = True
            active.state = 'Cancelling'
            active.cancel.set()
            active.message = 'Stopping to return to Pending'
            self.changed.emit()

    def render_now(self, job):
        if job not in self.jobs or self.is_running(job) or job.state == 'Cancelling':
            return
        if job.state == 'Complete':
            if job.recipe:
                fresh = self.render_again(job.id)
                if len(fresh) == 1:
                    self.refresh_completed_video(job, fresh[0], render_now=True)
                    return fresh[0]
            return
        if job.state in {'Cancelled', 'Failed'} and job.recipe:
            self._reset_attempt(job)
        if job.state != 'Waiting':
            return
        self._priorities[job.destination] = (job, True)
        self._prepare_immediate(job)
        if not job.packing_inputs:
            self._interrupt_to_pending(job)
        self.changed.emit()
        QTimer.singleShot(0, self._advance)
        return job

    def _prepare_immediate(self, job):
        # For a bundled video, dispatch resolves the current upstream timeline
        # attachment. Do not wait for a future take from the job we interrupt.
        previous = job.portable.get('previous_job')
        if job.portable.get('input_bundle') and previous:
            parent = next((entry for entry in self.jobs if entry.id == previous), None)
            if parent is not None and parent.state != 'Complete':
                self._use_timeline_predecessor(job)

    @staticmethod
    def _use_timeline_predecessor(job):
        if job.portable.get('input_bundle'):
            previous = job.portable.get('previous_job')
            job.dependencies = tuple(key for key in job.dependencies if key != previous)
            job.portable['previous_job'] = ''

    def _candidates(self):
        # One head per destination. A packing job reserves only its own slot.
        candidates = {}
        waiting = {job.id: job for job in self.jobs if job.state == 'Waiting'}
        if not self.paused:
            for job in self.jobs:
                if job.state == 'Waiting' or (job.state == 'Complete' and job.packing_inputs):
                    candidates.setdefault(job.destination, job)
        for destination, (job, immediate) in tuple(self._priorities.items()):
            if job.state != 'Waiting':
                del self._priorities[destination]
                continue
            if self.paused and not immediate:
                continue
            candidates[destination] = job
            # Required producers take precedence, including on another host.
            seen = {job.id}
            parent = job
            while True:
                parent = next((waiting[key] for key in parent.dependencies
                               if key in waiting and key not in seen), None)
                if parent is None:
                    break
                seen.add(parent.id)
                candidates[parent.destination] = parent
        return candidates

    def _dependency_states(self, job):
        states = {entry.id: entry.state for entry in self.jobs}
        # Completion callbacks attach outputs before dependents can start, even
        # if one of those callbacks re-enters the queue.
        states.update((entry.id, 'Rendering') for entry in self._running.values())
        return [states.get(key, self._removed_states.get(key)) for key in job.dependencies]

    def _advance(self):
        if self.closing:
            return
        candidates = self._candidates()
        for destination, job in candidates.items():
            if self.closing or job not in self.jobs or job.packing_inputs:
                continue
            priority, immediate = self._priorities.get(destination, (None, False))
            if immediate and priority is job:
                self._interrupt_to_pending(job)
            if self.destination_busy(job) or job.state != 'Waiting':
                continue
            if self._candidates().get(destination) is not job:
                continue
            parents = self._dependency_states(job)
            if job.cancel.is_set() or any(state in {None, 'Failed', 'Cancelled'} for state in parents):
                self.cancel_job(job.id)
            elif all(state == 'Complete' for state in parents):
                if job.source == 'local':
                    self._admit_local(job)
                else:
                    self._start_job(job)
        local = candidates.get(('local', ''))
        if (local is None or local.packing_inputs or any(state != 'Complete' for state in self._dependency_states(local))) and not self._image_model_warm:
            self._release_gpu()

    def _admit_local(self,job):
        self._image_model_warm=False
        if self._gpu_check_pending or self._gpu_retry.isActive():return
        if not self._gpu_lease.acquire():
            self._wait_gpu(job);return
        self._gpu_check_pending=True
        def check():
            from .gpu_queue import director_workers
            try:result=director_workers()
            except Exception:result=None
            try:self._gpu_checked.emit(job.id,result)
            except RuntimeError:pass  # Window was closed while scanning.
        threading.Thread(target=check,daemon=True).start()

    def _release_gpu(self):
        self._image_model_warm=False
        if self._gpu_lease.stream is None or self._gpu_check_pending or ('local', '') in self._running:return
        from .local_session import MANAGER
        self._gpu_check_pending=True
        def release():
            try:
                with MANAGER.lock:MANAGER.close()
            finally:
                self._gpu_lease.release()
                try:self._gpu_checked.emit('',())
                except RuntimeError:pass
        threading.Thread(target=release,daemon=True).start()

    def _wait_gpu(self,job):
        self._release_gpu()
        job.message='Waiting for GPU · another Prompt Director instance holds the local engine'
        self.changed.emit();self._gpu_retry.start()

    def _gpu_ready(self,job_id,workers):
        self._gpu_check_pending=False
        job=next((j for j in self.jobs if j.id==job_id),None)
        first=self._candidates().get(('local', ''))
        if self.closing or job is None or job is not first or self.destination_busy(job) or job.cancel.is_set() or job.packing_inputs or any(state != 'Complete' for state in self._dependency_states(job)):
            self._release_gpu();QTimer.singleShot(0,self._advance);return
        if workers is None:
            self._gpu_lease.release();job.message='Waiting for GPU · checking local render processes'
            self.changed.emit();self._gpu_retry.start();return
        if workers:self._wait_gpu(job);return
        job.message=''
        self._start_job(job)

    def record_job_event(self, job, event):
        kind = event.get('kind')
        line = str(event.get('message') or '') if kind in ('log','progress','error') else ''
        if kind == 'result' and event.get('path'):
            line = 'Saved ' + str(event['path'])
        if line:
            job.verbose_lines.append(line)
            if len(job.verbose_lines) > 1500:
                del job.verbose_lines[:-1500]
        self.job_event.emit(job,event)

    def _start_job(self,job):
        destination = job.destination
        if self.closing or destination in self._running or job.state != 'Waiting':
            return
        if self._priorities.get(destination, (None,))[0] is job:
            del self._priorities[destination]
        if job.source=='network' and job.portable:job.portable['remote_attempted']=True
        self._running[destination]=job;job.state='Rendering';job.started_at=time.monotonic();self.changed.emit()
        settled = False
        def progress(event):
            if settled or self._running.get(destination) is not job or job.cancel.is_set():return
            if event.get('kind') == 'conditioning' and isinstance(event.get('tracks'), dict):
                job.conditioning_tracks = event['tracks']
                self.changed.emit()
            if event.get('kind') == 'preview':
                job.preview_event = dict(event)
            if isinstance(event.get('step'), int):
                job.sampling_step = event['step']
                job.sampling_steps = event.get('sampling_steps', job.sampling_steps)
            if event.get('kind')=='progress':
                message = str(event.get('message') or '')
                from .render_stages import progress_stage
                stage = progress_stage(message or str(event.get('stage', '')), event.get('vae_stage'))
                if stage:
                    job.render_stage = stage
                layer = re.search(r'\bnetwork layer\s+(\d+/\d+)', message, re.I)
                job.network_layer = layer.group(1) if layer else ''
                if 'step' not in event:
                    # Older rendering hosts report the sampler step in the progress message.
                    step = re.search(r'\bstep\s+(\d+)\s*/\s*(\d+)', message, re.I)
                    if step:
                        job.sampling_step, job.sampling_steps = map(int, step.groups())
                value=event.get('percent')
                if value is not None:
                    try:job.percent=max(0,min(100,float(value)))
                    except (TypeError,ValueError):pass
                if 'eta_seconds' in event:
                    job.eta_updated_at = time.monotonic()
                    eta=event.get('eta_seconds')
                    job.eta_seconds=float(eta) if isinstance(eta,(int,float)) and math.isfinite(eta) and eta>0 else None
                job.message=str(event.get('message') or event.get('stage') or '')[:500]
                if not self._notify.isActive():self._notify.start()
            if event.get('kind') == 'progress':
                job.latest_progress_event = dict(event)
            self.record_job_event(job,event)
            if job.progress and not job.cancel.is_set():self._callback(job, job.progress, event)
        def finish(result=None,error=None):
            nonlocal settled
            if settled or self._running.get(destination) is not job:return
            settled = True
            retry = job.return_to_pending and not self.closing and job.id not in self.dismissed_ids
            callback=None;value=None;job.eta_seconds=None
            if job.cancel.is_set():
                job.state='Cancelled';callback=None if retry else job.cancelled
            elif error is not None:
                job.state='Failed';job.error=str(error);callback=job.failed;value=error
            else:
                job.state='Complete';job.percent=100;callback=job.finished;value=result
                job.elapsed_seconds=max(0,time.monotonic()-job.started_at) if job.started_at is not None else None
                job.reused=isinstance(result,dict) and bool(result.get('reused'))
                if isinstance(result,dict):
                    path=result.get('path')
                    if not path and job.kind=='Image':path=next((value for value in result.values() if isinstance(value,str)), '')
                    job.output_path=str(path or '')
                    if '_timeline_attachment_revision' in result:
                        job.portable['attachment_revision'] = result['_timeline_attachment_revision']
            if job.state == 'Failed':
                self.record_job_event(job,dict(kind='error',message=job.error))
            elif job.state == 'Complete' and job.output_path:
                self.record_job_event(job,dict(kind='result',path=job.output_path))
            elif job.state == 'Cancelled':
                self.record_job_event(job,dict(kind='log',message='Render cancelled'))
            try:
                if callback:
                    if job.state=='Cancelled':self._callback(job, callback)
                    else:self._callback(job, callback, value)
            finally:
                self._running.pop(destination)
                if retry:
                    self._reset_attempt(job)
                next_job=self._candidates().get(destination)
                if job.source=='local' and (self.paused or next_job is None or next_job.source!='local' or self.closing):
                    # Retain the model and GPU lease until another job needs
                    # the worker, or the application closes.
                    if (not self.closing and job.state == 'Complete'
                            and job.kind == 'Image' and any(name in job.model.lower() for name in ('flux','pony','h3-image','h3_image'))):
                        self._image_model_warm=True
                    else:
                        self._release_gpu()
                # Release request snapshots and credentials after the worker has ended.
                if not retry:
                    job.operation=job.finished=job.failed=job.progress=job.started=job.cancelled=None;job.args=()
                if job.id in self._remove_when_finished:
                    self._remove_entries({job.id})
                terminal=[j for j in self.jobs if j.state not in ACTIVE_STATES]
                if len(terminal)>100:
                    protected={j.group_id for j in self.jobs if j.state in ACTIVE_STATES and j.group_id}
                    stale={j.id for j in terminal[:-100] if not j.group_id or j.group_id not in protected}
                    self._remove_entries(stale)
                self.changed.emit();QTimer.singleShot(0,self._advance)
        try:
            if job.started:self._callback(job, job.started)
            # A restored job may resolve an old network address during startup.
            if job.destination != destination:
                self._running.pop(destination)
                destination = job.destination
                if destination in self._running:
                    job.state = 'Waiting'
                    job.started_at = None
                    self.changed.emit()
                    QTimer.singleShot(0, self._advance)
                    return
                self._running[destination] = job
            if self.prepare_video and job.kind == 'Video' and job.portable.get('type') == 'video' and not job.portable.get('remote_resume_only'):
                job.operation = self.prepare_video(job)
                job.args = ()
            def operation(*args):
                from .local_generation import LOCAL_KEEP_LOADED
                from .network_render import REMOTE_TARGET,REMOTE_JOB_RECORD,REMOTE_DETACH
                from .queue_persistence import clean,_FIELDS
                record=clean({key:getattr(job,key) for key in _FIELDS}) if job.source=="network" else None
                remote_record=REMOTE_JOB_RECORD.set(record);detach=REMOTE_DETACH.set(job.detach)
                from .render_cache import FORCE_RENDER
                forced=FORCE_RENDER.set(job.force_render)
                token=LOCAL_KEEP_LOADED.set(job.source=='local');destination=REMOTE_TARGET.set(job.remote_target or None)
                from .project_paths import CURRENT_JOB
                record = dict(id=job.id,project_id=job.project_id,kind=job.kind,render_group=job.render_group)
                if job.kind=='Image':
                    if job.portable.get('type') in ('image_edit','upscale'):
                        from .image_upscale_ui import saved_edit
                        record['edit']=clean(saved_edit(job.portable))
                        record['operation']='Image Edit' if job.portable.get('type')=='image_edit' else 'Upscale'
                    record['prompt']=job.portable.get('instruction') or (job.portable.get('record') or {}).get('artworkPrompt','')
                job_token = CURRENT_JOB.set(record)
                try:
                    result = job.operation(*args)
                    if (self.stage_video and job.kind == 'Video' and job.portable.get('type') == 'video'
                            and not job.cancel.is_set()):
                        from .local_generation import LOCAL_PROGRESS
                        notify = LOCAL_PROGRESS.get()
                        if notify:
                            notify(dict(kind='progress', message='Saving output…'))
                        result = self.stage_video(job, result)
                    if job.kind in ('Image','Audio','Video') and not job.detach.is_set():
                        from .group_storage import finish_media
                        result = finish_media(record,result,'Cancelled' if job.cancel.is_set() else 'Complete')
                    return result
                except Exception:
                    if not job.detach.is_set() and not job.return_to_pending:
                        from .group_storage import finish_media
                        finish_media(record,None,'Cancelled' if job.cancel.is_set() else 'Failed')
                    raise
                finally:CURRENT_JOB.reset(job_token);LOCAL_KEEP_LOADED.reset(token);REMOTE_TARGET.reset(destination);FORCE_RENDER.reset(forced);REMOTE_JOB_RECORD.reset(remote_record);REMOTE_DETACH.reset(detach)
            self.executor(operation,job.args,lambda result:finish(result),lambda error:finish(error=error),progress=progress,cancel=job.cancel)
        except Exception as error:finish(error=str(error))

    def keep_submission(self,job):
        from .group_storage import finish_media
        owner=self.parent()
        if owner is not None and hasattr(owner,'start_disk_job'):
            owner.start_disk_job(finish_media,({'id':job.id},None,job.state),lambda _:None,
                                 lambda message:owner.statusBar().showMessage(str(message),15000),
                                 serialized=True,activity=('Projects','Retain submitted inputs'))

    def cancel_job(self,job_id):
        job=next((j for j in self.jobs if j.id==job_id),None)
        if job is None or job.state not in ACTIVE_STATES:return
        job.return_to_pending = False
        job.cancel.set()
        if self.is_running(job):job.state='Cancelling'
        else:
            job.state='Cancelled'
            if job.portable.get('input_bundle') and not job.packing_inputs:
                self.keep_submission(job)
            try:
                if job.cancelled:self._callback(job, job.cancelled)
            finally:
                job.operation=job.finished=job.failed=job.progress=job.started=job.cancelled=None;job.args=()
        self.changed.emit()
        QTimer.singleShot(0, self._advance)

    def _remove_entries(self, ids):
        self.dismissed_ids.update(ids)
        for job in self.jobs:
            if job.id in ids:
                self._removed_states[job.id] = job.state
                if job.output_path:self._removed_outputs[job.id]=job.output_path
        self.jobs[:] = [job for job in self.jobs if job.id not in ids]
        self._remove_when_finished.difference_update(ids)
        needed = {key for job in self.jobs if job.state in ACTIVE_STATES for key in job.dependencies}
        self._removed_states = {key: state for key, state in self._removed_states.items() if key in needed}
        self._removed_outputs = {key: path for key,path in self._removed_outputs.items() if key in needed}

    def sweep(self):
        self._remove_entries({job.id for job in self.jobs if job.state not in ACTIVE_STATES})
        self.changed.emit()
        QTimer.singleShot(0, self._advance)

    def delete_job(self, job_id):
        ids = {job.id for job in self.jobs if job.id == job_id or job.group_id == job_id}
        while True:
            dependents = {job.id for job in self.jobs if ids.intersection(job.dependencies)}
            if dependents <= ids:
                break
            ids.update(dependents)
        self.dismissed_ids.update(ids)
        self._remove_when_finished.update(ids)
        for job in tuple(self.jobs):
            if job.id in ids:
                self.cancel_job(job.id)
        self._remove_entries({job.id for job in self.jobs if job.id in ids and not self.is_running(job)})
        self.changed.emit()
        QTimer.singleShot(0, self._advance)

    def move_job(self, job_id, before_id=None, *, destination_group=None, dry_run=False):
        moving = [job for job in self.jobs if job.id == job_id or job.group_id == job_id]
        if not moving:
            return False
        batch = moving[0].group_id == job_id
        target = next((job for job in self.jobs if job.group_id == destination_group), None) if destination_group else None
        if destination_group and (batch or not target or not moving[0].project_id or target.project_id != moving[0].project_id):
            return False
        ids = {job.id for job in moving}
        if before_id in ids:
            if batch or destination_group is None or destination_group == moving[0].group_id:
                return False
            index = self.jobs.index(moving[0]) + 1
            before_id = self.jobs[index].id if index < len(self.jobs) else None
        remaining = [job for job in self.jobs if job.id not in ids]
        position = next((index for index, job in enumerate(remaining)
                         if job.id == before_id or job.group_id == before_id), len(remaining))
        candidate = remaining[:position] + moving + remaining[position:]
        positions = {job.id: index for index, job in enumerate(candidate)}
        if destination_group is None and any(positions[entry.id] != self.jobs.index(entry) for entry in self.running_jobs):
            return False
        for job in candidate:
            if job.state == 'Waiting' and any(positions.get(key, -1) >= positions[job.id]
                                               for key in job.dependencies):
                return False
        # Generation cards stay contiguous when moving their individual blocks.
        groups = {}
        for index, job in enumerate(candidate):
            group = destination_group if job.id in ids and not batch and destination_group is not None else job.group_id
            if group:
                groups.setdefault(group, []).append(index)
        if any(indices != list(range(indices[0], indices[-1] + 1)) for indices in groups.values()):
            return False
        if dry_run:return True
        if not batch and destination_group is not None:
            moving[0].group_id = destination_group
            moving[0].group_title = target.group_title if target else ''
        self.jobs[:] = candidate
        self.changed.emit()
        QTimer.singleShot(0, self._advance)
        return True

    def can_refresh_active_video(self, job):
        return (self.is_running(job) and job.state == 'Rendering' and job.kind == 'Video'
                and job.portable.get('type') == 'video' and job.render_group is not None)

    def refresh_completed_video(self, original, fresh, render_now, *, render_next=False):
        # Pack outside the visible queue. The completed tile remains usable if
        # saving edited inputs fails or the user removes it before the swap.
        self.jobs.remove(fresh)
        if fresh.state != 'Waiting':
            self.changed.emit()
            return
        if render_now or render_next:
            self._priorities[fresh.destination] = (fresh, render_now)

        original_state = original.state

        def commit():
            if fresh.packing_inputs or (render_next and self.is_running(original)):
                return
            if original.packing_inputs:
                self.changed.disconnect(commit)
                original.packing_inputs = False
            priority = self._priorities.get(fresh.destination, (None,))[0] is fresh
            cancelled = original_state in {'Waiting', 'Rendering'} and original.state == 'Cancelled'
            if original in self.jobs and original.id not in self.dismissed_ids and fresh.state == 'Waiting' and not (cancelled or self.closing):
                self.jobs.append(fresh)
                self.replace_waiting(original, fresh, rebuilt=render_next or original.state == 'Complete')
                if priority and render_now:
                    self._prepare_immediate(fresh)
                    self._interrupt_to_pending(fresh)
            elif priority:
                self._priorities.pop(fresh.destination, None)
            self.changed.emit()
            QTimer.singleShot(0, self._advance)

        if fresh.packing_inputs or (render_next and self.is_running(original)):
            original.packing_inputs = True
            self.changed.connect(commit)
            self.changed.emit()
        else:
            commit()

    def replace_waiting(self, original, fresh, *, rebuilt=False):
        """Keep the queue slot, group and dependency edges when replacing inputs."""
        active = self.can_refresh_active_video(original)
        completed = original.state == 'Complete' and original.kind == 'Video'
        if (not rebuilt and not active and not completed and original.state != 'Waiting') or fresh.state != 'Waiting':
            return False
        position = self.jobs.index(original)
        self.jobs.remove(fresh)
        if active:
            # Keep ownership of the worker until it acknowledges cancellation.
            # The replacement holds the next slot even while its inputs are saved.
            self.jobs.insert(position + 1, fresh)
            self._remove_when_finished.add(original.id)
        else:
            self.jobs[position] = fresh
            if original.state == 'Waiting':
                original.cancel.set()
                original.state = 'Cancelled'
        if self._priorities.get(original.destination, (None,))[0] is original:
            _, immediate = self._priorities.pop(original.destination)
            self._priorities[fresh.destination] = (fresh, immediate)
        self.dismissed_ids.add(original.id)
        fresh.title, fresh.group_id, fresh.group_title = original.title, original.group_id, original.group_title
        fresh.status_tag = original.status_tag
        fresh.queue_run_id = original.queue_run_id
        fresh.intermediate = original.intermediate
        if not completed and not rebuilt:
            fresh.dependencies = original.dependencies
            if original.portable.get('previous_job'):
                fresh.portable['previous_job'] = original.portable['previous_job']
        for entry in self.jobs:
            entry.dependencies = tuple(fresh.id if parent == original.id else parent for parent in entry.dependencies)
            if entry.portable.get('previous_job') == original.id:
                entry.portable['previous_job'] = fresh.id
        if active:
            self.cancel_job(original.id)
        else:
            self.changed.emit()
        return True

    def render_again(self,ident):
        selected=[job for job in self.jobs if job.id==ident or job.group_id==ident]
        if not selected:return []
        mapping={};groups={};created=[];paused=self.paused
        self.set_paused(True)
        try:
            for original in selected:
                recipe=original.recipe
                if not recipe:continue
                cancel=threading.Event()
                portable=dict(original.portable);portable.pop("remote_request_id",None);portable.pop("remote_resume_only",None);portable.pop("remote_attempted",None)
                dependencies = list(original.dependencies)
                if portable.get('type') == 'video':
                    previous = portable.get('previous_job')
                    if previous in mapping:
                        portable['previous_job'] = mapping[previous].id
                    elif previous and not any(j.id == previous and j.state in ACTIVE_STATES for j in self.jobs):
                        # A single-group replay resolves the current upstream attachment.
                        # Only a live dependency or a parent in this replay owns the take.
                        portable['previous_job'] = ''
                        dependencies = [key for key in dependencies if key != previous]
                operation=(recipe['factory'](cancel,mapping) if recipe.get('factory') else recipe['operation'])
                group=groups.setdefault(original.group_id,uuid4().hex) if original.group_id else ''
                job=self.enqueue(operation,recipe['args'],recipe['finished'],recipe['failed'],
                    title=original.title,project_id=original.project_id,source=original.source,model=original.model,
                    kind=original.kind,details=original.details,progress=recipe['progress'],cancel=cancel,
                    started=recipe['started'],cancelled=recipe['cancelled'],group_id=group,group_title=original.group_title,
                    dependencies=tuple(mapping[key].id if key in mapping else key for key in dependencies),
                    intermediate=original.intermediate,workspace_key=original.workspace_key,generation_number=original.generation_number,
                    mode=original.mode,remote_target=original.remote_target,render_group=original.render_group,
                    replay_factory=recipe.get('factory'),force_render=True,portable=portable,
                    bundle_source=original if original.portable.get('input_bundle') else None)
                job.status_tag = original.status_tag
                if recipe.get("rebind"):recipe["rebind"](job)
                root=recipe.get("origin_id",original.id)
                job.recipe["origin_id"]=root
                mapping[original.id]=job;mapping[root]=job;created.append(job)
        finally:self.set_paused(paused)
        return created

    def shutdown(self):
        self.closing=True;self._gpu_retry.stop()
        self._release_gpu()
        for job in tuple(self.jobs):
            if self.is_running(job) and job.source=="network" and not job.cancel.is_set():job.detach.set()
            self.cancel_job(job.id)
        from .local_session import MANAGER
        MANAGER.release_async()
