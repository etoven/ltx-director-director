"""Deterministic queue scheduling checks; no model or provider requests."""
import pytest
from PySide6.QtWidgets import QApplication
from ltx_prompt_director.render_queue import RenderQueue

APP=QApplication.instance() or QApplication([])


def setup():
    runs=[]
    def execute(operation,args,ready,failed,**options):runs.append((operation,args,ready,failed,options))
    return RenderQueue(execute),runs


def tick():
    for _ in range(4):APP.processEvents()


def submit(queue,name,source='local',**callbacks):
    return queue.enqueue(lambda:name,(),callbacks.pop('finished',lambda _:None),callbacks.pop('failed',lambda _:None),title=name,source=source,model=name,**callbacks)


def test_four_destinations_overlap_in_real_workers_and_hold_dependencies():
    import threading
    from PySide6.QtCore import QObject, QThreadPool
    from PySide6.QtTest import QTest
    from ltx_prompt_director.ui import MainWindow
    from ltx_prompt_director.network_render import REMOTE_TARGET

    class Owner(QObject):
        start_disk_job = MainWindow.start_disk_job
        start_render_worker = MainWindow.start_render_worker
        def update_closing_progress(self):
            pass

    owner = Owner()
    owner._reserved_exports = set()
    owner._pending_disk_jobs = 0
    owner._close_after_jobs = False
    owner.render_pool = QThreadPool(owner)
    owner.render_pool.setMaxThreadCount(2)
    queue = owner.render_queue = RenderQueue(owner.start_render_worker, owner)
    gates, entered, applied = {}, {}, {}
    def add(name, source, kind, host='', dependencies=(), finished=None):
        gate = gates[name] = threading.Event()
        signal = entered[name] = threading.Event()
        def work():
            signal.set()
            assert gate.wait(5)
            return (REMOTE_TARGET.get() or {}).get('url', source)
        def ready(result):
            assert queue.callback_job.title == name
            applied[name] = result
            if finished:
                finished()
        return queue.enqueue(work, (), ready, lambda error: None, title=name, source=source, kind=kind,
                             remote_target={'url': host} if host else None, dependencies=dependencies)

    def wait_for(condition):
        for _ in range(200):
            if condition():
                return
            QTest.qWait(10)
        assert condition()

    try:
        local = add('local', 'local', 'Video', finished=queue._advance)
        cloud = add('cloud', 'cloud', 'Image')
        host_a = add('host A', 'network', 'Audio', 'ws://machine-a:2010')
        host_b = add('host B', 'network', 'Video', 'ws://machine-b:2010')
        consumer = add('consumer', 'network', 'Video', 'ws://machine-a:2020', (local.id,))
        later = add('later', 'local', 'Audio')
        wait_for(lambda: all(entered[j.title].is_set() for j in (local, cloud, host_a, host_b)))
        assert len(queue.running_jobs) == 4
        assert consumer.state == later.state == 'Waiting'
        gates['host A'].set()
        wait_for(lambda: host_a.state == 'Complete')
        assert consumer.state == 'Waiting'
        gates['local'].set()
        wait_for(lambda: entered['consumer'].is_set() and entered['later'].is_set())
        assert applied['local'] == 'local' and applied['host A'] == 'ws://machine-a:2010'
        queue.cancel_job(host_b.id)
        assert host_b.state == 'Cancelling' and cloud.state == 'Rendering'
    finally:
        for gate in gates.values():
            gate.set()
        wait_for(lambda: not owner._pending_disk_jobs)
        queue.shutdown()
    assert set(applied) == {'host A', 'local', 'later', 'consumer', 'cloud'}
    assert not queue.running_jobs and consumer.operation is None


def test_pause_waiting_cancel_and_active_cancel_wait_for_worker_ack():
    queue,runs=setup();cancelled=[];applied=[]
    queue.set_paused(True)
    first=submit(queue,'first',finished=applied.append,cancelled=lambda:cancelled.append('first'))
    second=submit(queue,'second',cancelled=lambda:cancelled.append('second'))
    third=submit(queue,'third')
    tick();assert not runs
    queue.cancel_job(second.id);assert second.state=='Cancelled' and cancelled==['second']
    queue.set_paused(False);tick();assert len(runs)==1
    queue.cancel_job(first.id);tick();assert first.state=='Cancelling' and len(runs)==1
    runs[0][2]('discarded.png');tick()
    assert not applied and cancelled==['second','first'] and third.state=='Rendering'
    queue.shutdown();runs[1][2]('discarded.png');tick();assert queue.active is None


def test_worker_failure_advances_and_shutdown_cancels_waiting_without_starting():
    queue,runs=setup();errors=[]
    first=submit(queue,'first',failed=errors.append);second=submit(queue,'second');third=submit(queue,'third')
    tick();runs[0][3]('Model failed');tick()
    assert first.state=='Failed' and errors==['Model failed'] and second.state=='Rendering'
    queue.shutdown();assert third.state=='Cancelled' and second.state=='Cancelling'
    runs[1][3]('Cancelled');tick();assert len(runs)==2 and queue.active is None
    with pytest.raises(RuntimeError):submit(queue,'late')


def test_progress_and_synchronous_executor_failure_are_reported():
    queue,runs=setup();events=[]
    job=submit(queue,'image',progress=events.append);tick()
    runs[0][4]['progress']({'kind':'progress','percent':42,'message':'Sampling'})
    assert job.percent==42 and job.message=='Sampling' and len(events)==1
    queue.cancel_job(job.id);runs[0][4]['progress']({'kind':'preview','path':'obsolete.png'})
    assert len(events)==1
    runs[0][2]('ignored');tick()
    failures=[]
    def broken(*args,**kwargs):raise ValueError('launch failed')
    queue.executor=broken;job=submit(queue,'broken',failed=failures.append);tick()
    assert job.state=='Failed' and failures==['launch failed'] and queue.active is None


def test_cloud_cancel_checks_before_request_and_before_writing_output(tmp_path,monkeypatch):
    import threading
    from unittest.mock import Mock
    from ltx_prompt_director import artwork_tools as artwork
    from ltx_prompt_director.local_generation import LOCAL_CANCEL
    monkeypatch.setenv('XDG_DATA_HOME',str(tmp_path))
    cancel=threading.Event();cancel.set();request=Mock()
    monkeypatch.setattr(artwork,'_gemini_image',request)
    token=LOCAL_CANCEL.set(cancel)
    try:
        with pytest.raises(RuntimeError,match='cancelled'):
            artwork.render_artwork([{'id':'one','artworkPrompt':'A mountain'}],artwork.ArtworkTool('gemini','test','unused'))
        request.assert_not_called()
        cancel.clear()
        def response(*args,**kwargs):cancel.set();return b'provider result'
        monkeypatch.setattr(artwork,'_gemini_image',response)
        with pytest.raises(RuntimeError,match='cancelled'):
            artwork.render_artwork([{'id':'one','artworkPrompt':'A mountain'}],artwork.ArtworkTool('gemini','test','unused'))
        assert not list(tmp_path.rglob('*.png'))
    finally:LOCAL_CANCEL.reset(token)
