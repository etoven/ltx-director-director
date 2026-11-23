"""Separately submitted groups resolve queued predecessors only after completion."""
from unittest.mock import patch
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from ltx_prompt_director import local_generation, ui
from ltx_prompt_director.models import Segment

APP=QApplication.instance() or QApplication([])


@pytest.mark.parametrize('outcome', ['Complete','Failed','Cancelled'])
def test_text_only_head_and_queued_group_chain(tmp_path, monkeypatch, outcome):
    model=tmp_path/'minimax_fl2va_pruned.safetensors';model.touch()
    profile=local_generation.default_profile()
    profile.update(video_model=str(model),video_variant='fl2va',video_duration=4)
    monkeypatch.setattr(ui,'load_profile',lambda settings:dict(profile))
    monkeypatch.setattr(ui,'validate_profile',lambda *args:None)
    settings=QSettings(str(tmp_path/'settings.ini'),QSettings.Format.IniFormat)
    with patch('ltx_prompt_director.ui.QSettings',return_value=settings),patch.object(ui.MainWindow,'restore_startup_workspace'):
        w=ui.MainWindow();w._close_saves_queued=True
    runs=[];requests=[];tails=[]
    try:
        w.set_project_type('minimax_frames');w.current_project_id='queued-project'
        w.segments=[Segment(f'Group {group+1}','','','text','text',f'Keep prompt {group}.',4,render_group=group) for group in range(3)]
        w.video_extensions=2;w._group_video_revision=w.workspace_revision
        w.requested_length.setValue(4);w.minimax_prompt_text='Production prose.'
        w.render_group_options={str(group):{'requestedLength':4,'context':w.capture_render_group()} for group in range(3)}
        w.refresh_timeline();w.show();APP.processEvents()
        w.render_queue.executor=lambda op,args,ready,failed,**kw:runs.append((op,args,ready,failed))
        w.render_queue.set_paused(True)
        def render(request, **kwargs):
            requests.append(request)
            path=tmp_path/f'completed-{len(requests)}.mp4';path.write_bytes(b'fixture')
            return {'path':str(path)}
        def reference(path,marked,overlap,**kwargs):
            tails.append(path)
            return dict(kind='video',path=path,audio_path=path,timeline_time=0,start=marked-overlap,duration=overlap)
        with patch('ltx_prompt_director.ui.run_request',side_effect=render),patch('ltx_prompt_director.video_extensions.continuation_reference',side_effect=reference),patch.object(w,'attach_group_video'),patch.object(w.project_preview_panel,'set_project'):
            for group in range(3):
                w.render_scope.setCurrentIndex(w.render_scope.findData(group))
                w.local_video_generate.click()
            jobs=w.render_queue.jobs
            assert len(jobs)==3 and [job.render_group for job in jobs]==['0','1','2']
            assert jobs[0].dependencies==()  # Text-only sequence head needs no start image.
            assert jobs[1].dependencies==(jobs[0].id,) and jobs[2].dependencies==(jobs[1].id,)
            assert all(job.state=='Waiting' for job in jobs) and not runs and not tails
            w.render_queue.set_paused(False);APP.processEvents()
            assert len(runs)==1 and jobs[1].state=='Waiting'
            if outcome=='Complete':
                for index in range(3):
                    op,args,ready,failed=runs[index]
                    ready(op(*args));APP.processEvents()
                assert all(job.state=='Complete' for job in jobs)
                assert requests[0]['conditioning']==[] and requests[0]['references']==[]
                assert tails==[jobs[0].output_path,jobs[1].output_path]
                for index in (1,2):
                    condition=requests[index]['conditioning'][0]
                    assert condition['path']==jobs[index-1].output_path and condition['timeline_time']==0
                    assert 'audio_path' not in condition
                assert all(request['profile']['video_variant']=='fl2va' for request in requests)
            else:
                if outcome=='Cancelled':w.render_queue.cancel_job(jobs[0].id)
                runs[0][3]('Upstream fixture failure');APP.processEvents();APP.processEvents()
                assert jobs[0].state==outcome
                assert jobs[1].state==jobs[2].state=='Cancelled'
                assert not requests and not tails and len(runs)==1
    finally:
        w.grouped_sequence.timer.stop();w.shot_sequence_panel.deactivate();w.render_queue.shutdown();w.close()


def test_attached_group_tail_and_end_image_reach_render_and_restored_queue(tmp_path, monkeypatch):
    import json
    from PIL import Image
    from ltx_prompt_director.local_conditioning import align_conditioning_timeline
    from ltx_prompt_director.local_worker import read_reference_video
    from test_group_prompt_context import owner_fixture

    _, _, movie = owner_fixture(tmp_path)
    end_path = tmp_path / 'end.png'
    Image.new('RGB', (64, 64), 'blue').save(end_path)
    profile = local_generation.default_profile()
    profile.update(video_variant='fl2va', video_duration=4,
                   video_model=str(tmp_path / 'minimax_fl2va_pruned.safetensors'))
    def reject_dialog(parent, title, message):
        pytest.fail(f'{title}: {message}')
    monkeypatch.setattr(ui.QMessageBox, 'information', reject_dialog)
    monkeypatch.setattr(ui, 'load_profile', lambda settings: dict(profile))
    monkeypatch.setattr(ui, 'validate_profile', lambda *args: None)
    monkeypatch.setattr(ui, 'project_library_path', lambda: tmp_path / 'projects')
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    with patch.object(ui, 'QSettings', return_value=settings), patch.object(ui.MainWindow, 'restore_startup_workspace'):
        window = ui.MainWindow()
    window._close_saves_queued = True
    try:
        window.set_project_type('minimax_frames')
        window.current_project_id = 'extension-fixture'
        window.output_width.setValue(1280)
        window.output_height.setValue(704)
        window.requested_length.setValue(4)
        window.segments = [
            Segment('Attached extension', '', '', 'text', 'text', 'Opening', 2, render_group=0),
            Segment('Closing image', str(end_path), str(end_path), 'image', 'end', 'End', 4, render_group=1),
        ]
        window.minimax_prompt_text = 'Continue from the attached clip and reach the closing image.'
        context = window.capture_render_group()
        window.render_group_options = {
            '0': dict(requestedLength=4, context=context, clip=dict(path=str(movie), duration=3.5, trim_start=12)),
            '1': dict(requestedLength=4, context=context, blend='perceptual_crossfade', blendLength=22/24),
        }
        window.refresh_timeline(1)
        window.render_scope.setCurrentIndex(window.render_scope.findData(1))
        window.render_queue.set_paused(True)
        window.local_video_generate.click()
        job, = window.render_queue.jobs
        assert job.render_group == '1' and not job.dependencies

        requests = []
        def capture(request, **kwargs):
            requests.append(request)
            return {'path': str(movie)}

        with patch.object(ui, 'run_request', side_effect=capture):
            job.operation(*job.args)
        job.portable = json.loads(json.dumps(job.portable))
        window.queue_store.bind(job)
        with patch.object(local_generation, 'run_request', side_effect=capture):
            job.operation(*job.args)

        assert len(requests) == 2
        for request in requests:
            assert request['references'] == []
            assert (request['width'], request['height']) == (1280, 704)
            assert request['conditioning_aspect'] == [1280, 704]
            incoming, ending = align_conditioning_timeline(request['conditioning'], request['duration'])
            assert incoming['path'] == str(movie) and incoming['boundary'] == 'incoming'
            assert incoming['timeline_time'] == 0 and incoming['blend_frames'] == 11
            assert incoming['start'] == pytest.approx(.5 + 3.5 - 22/24)
            frames = read_reference_video(incoming['path'], start=incoming['start'],
                                          duration=incoming['duration'], width=64, height=64)
            assert len(frames) == 11 and all(frame.getpixel((32, 32))[0] > 150 for frame in frames)
            assert 'audio_path' not in incoming
            assert ending['path'] == str(end_path) and ending['role'] == 'end'
            assert ending['timeline_time'] * 24 == local_generation.align_h3_frames(4) - 1

        window.set_extension_transition(1, 0, 'cut')
        window.local_video_generate.click()
        assert window.render_queue.jobs[-1].portable['continuation'] is None
        window.set_extension_transition(1, 22/24, 'perceptual_crossfade')
        window.segments[1].role = 'start'
        window.local_video_generate.click()
        assert window.render_queue.jobs[-1].portable['continuation'] is None
    finally:
        window.queue_store.frozen = True
        window.grouped_sequence.timer.stop()
        window.render_queue.shutdown()
        window.close()
