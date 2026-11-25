"""Separately submitted groups resolve queued predecessors only after completion."""
from pathlib import Path
from unittest.mock import patch
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from ltx_prompt_director import local_generation, ui
from ltx_prompt_director.models import Segment

APP=QApplication.instance() or QApplication([])


def wait_until(predicate):
    for _ in range(500):
        if predicate():
            return
        QTest.qWait(10)
    assert predicate()


@pytest.mark.parametrize('outcome', ['Complete','Failed','Cancelled'])
def test_text_only_head_and_queued_group_chain(tmp_path, monkeypatch, outcome):
    import shutil
    from test_group_prompt_context import owner_fixture

    _, _, movie = owner_fixture(tmp_path)
    monkeypatch.setattr(ui, 'project_library_path', lambda: tmp_path / 'projects')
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
            for condition in request['conditioning']:
                assert Path(condition['path']).read_bytes() == movie.read_bytes()
            path=tmp_path/f'completed-{len(requests)}.mp4';shutil.copyfile(movie, path)
            return {'path':str(path)}
        def reference(path,marked,overlap,**kwargs):
            tails.append(path)
            return dict(kind='video',path=path,audio_path=path,timeline_time=0,start=(marked or 4)-overlap,duration=overlap)
        with patch('ltx_prompt_director.ui.run_request',side_effect=render),patch('ltx_prompt_director.video_extensions.continuation_reference',side_effect=reference),patch.object(w,'attach_group_video'),patch.object(w.project_preview_panel,'set_project'):
            for group in range(3):
                w.render_scope.setCurrentIndex(w.render_scope.findData(group))
                w.local_video_generate.click()
            jobs=w.render_queue.jobs
            assert len(jobs)==3 and [job.render_group for job in jobs]==['0','1','2']
            assert jobs[0].dependencies==()  # Text-only sequence head needs no start image.
            assert jobs[1].dependencies==(jobs[0].id,) and jobs[2].dependencies==(jobs[1].id,)
            assert all(job.state=='Waiting' for job in jobs) and not runs and not tails
            w.render_queue.set_paused(False);wait_until(lambda:len(runs)==1)
            assert len(runs)==1 and jobs[1].state=='Waiting'
            if outcome=='Complete':
                for index in range(3):
                    wait_until(lambda: len(runs) > index)
                    op,args,ready,failed=runs[index]
                    ready(op(*args));APP.processEvents()
                assert all(job.state=='Complete' for job in jobs)
                assert requests[0]['conditioning']==[] and requests[0]['references']==[]
                assert tails == [request['conditioning'][0]['path'] for request in requests[1:]]
                for index in (1,2):
                    condition=requests[index]['conditioning'][0]
                    from zipfile import ZipFile
                    directory = Path(requests[index]['job_dir'])
                    assert not Path(condition['path']).exists()
                    assert not (directory / 'dependency-media').exists()
                    with ZipFile(directory / 'inputs/project.ltxd') as project:
                        member, = [name for name in project.namelist() if name.startswith('render-inputs/predecessor-')]
                        assert project.read(member) == Path(jobs[index-1].output_path).read_bytes()
                    assert condition['timeline_time']==0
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
    import shutil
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
        window.current_project_name = 'Queued project backup'
        library_root = tmp_path / 'projects'
        library_root.mkdir(exist_ok=True)
        workflow = tmp_path / 'workflow.json'
        workflow.write_text('{"nodes": []}', encoding='utf-8')
        (library_root / 'extension-fixture.meta.json').write_text(json.dumps({
            'id': window.current_project_id, 'name': window.current_project_name,
            'previewVideoPath': str(movie), 'previewVideoName': movie.name,
            'projectFiles': [{'name': workflow.name, 'path': str(workflow)}],
        }), encoding='utf-8')
        window.output_width.setValue(1280)
        window.output_height.setValue(704)
        window.requested_length.setValue(4)
        window.segments = [
            Segment('Attached extension', '', '', 'text', 'text', 'Opening', 2, render_group=0),
            Segment('Closing image', str(end_path), str(end_path), 'image', 'end', 'End', 4, render_group=1),
        ]
        window.minimax_prompt_text = 'Continue from the attached clip and reach the closing image.'
        from ltx_prompt_director.media import data_url
        reference = tmp_path / 'unused-reference.png'
        Image.new('RGB', (20, 12), 'red').save(reference)
        window.minimax_reference_images = [
            dict(kind='image', role='identity', name='Still reference', path=str(reference), image=data_url(str(reference)))
        ]
        context = window.capture_render_group()
        window.render_group_options = {
            '0': dict(requestedLength=4, context=context, clip=dict(path=str(movie), duration=3.5, trim_start=12)),
            '1': dict(requestedLength=4, context=context, blend='perceptual_crossfade', blendLength=22/24),
        }
        window.refresh_timeline(1)
        window.render_scope.setCurrentIndex(window.render_scope.findData(1))
        window.render_queue.set_paused(True)
        window.local_video_generate.click()
        original_image = end_path.read_bytes()
        job, = window.render_queue.jobs
        Image.new('RGB', (64, 64), 'green').save(end_path)
        assert job.render_group == '1' and not job.dependencies

        from ltx_prompt_director.video_job_bundle import job_directory
        from ltx_prompt_director.project_archive import materialize_source, project_segments, read_project
        wait_until(lambda: not job.packing_inputs)
        assert job.state == 'Waiting', job.error
        directory = job_directory(job.id)
        from ltx_prompt_director.project_transfer import import_library_archives

        standalone = tmp_path / 'standalone.ltxd'
        shutil.copyfile(directory / 'inputs/project.ltxd', standalone)
        keyframe = directory / 'inputs/keyframes/001-end.png'
        assert Image.open(keyframe).size == (960, 544)
        assert Image.open(keyframe).getpixel((0, 0)) == (0, 0, 255)
        reference_data = data_url(str(reference))
        end_path.unlink()
        reference.unlink()
        workflow.unlink()
        archived = read_project(standalone)
        archived_segments = project_segments(archived, 'queued-bundle')
        assert [item.prompt for item in archived_segments] == ['Opening', 'End']
        assert archived['minimaxH3']['prompt'].startswith('Continue from the attached clip and reach the closing image.')
        assert archived['minimaxH3']['referenceImages'][0]['image'] == reference_data
        assert not (directory / 'inputs/media').exists()
        assert Path(materialize_source(archived_segments[1])).read_bytes() == original_image
        assert Path(archived['renderGroupOptions']['0']['clip']['path']).read_bytes() == movie.read_bytes()
        restored = tmp_path / 'restored-library'
        restored.mkdir()
        assert import_library_archives([standalone], restored, '') == (1, {}, [])
        restored_meta = json.loads(next(restored.glob('*.meta.json')).read_text())
        assert restored_meta['name'] == window.current_project_name
        assert Path(restored_meta['projectFiles'][0]['path']).read_text() == '{"nodes": []}'
        assert Path(restored_meta['previewVideoPath']).read_bytes() == movie.read_bytes()
        window.segments[1].prompt = 'An edit made after queuing'
        window.minimax_prompt_text = 'A different prompt'
        records = json.loads((directory / 'inputs/segments.json').read_text())
        assert [row['prompt'] for row in records] == ['End']
        assert records[0]['media_path'].startswith('media/')

        saved_prompt = (directory / 'inputs/prompt.txt').read_text()
        assert 'Continue from the attached clip and reach the closing image.' in saved_prompt
        requests = []
        def capture(request, **kwargs):
            requests.append(request)
            incoming, ending = align_conditioning_timeline(request['conditioning'], request['duration'])
            assert Path(incoming['path']).read_bytes() == movie.read_bytes()
            assert Path(ending['path']) == keyframe
            frames = read_reference_video(incoming['path'], start=incoming['start'],
                                          duration=incoming['duration'], width=64, height=64)
            assert len(frames) == 11 and all(frame.getpixel((32, 32))[0] > 150 for frame in frames)
            return {'path': str(movie)}

        with patch.object(ui, 'run_request', side_effect=capture):
            window.prepare_queued_video(job)()
            job.portable = json.loads(json.dumps(job.portable))
            window.queue_store.bind(job)
            window.prepare_queued_video(job)()

        assert len(requests) == 2
        for request in requests:
            assert request['references'] == []
            assert request['prompt'] == saved_prompt
            assert request['seed'] == requests[0]['seed'] >= 0
            assert (request['width'], request['height']) == (960, 544)
            assert 'conditioning_aspect' not in request
            incoming, ending = align_conditioning_timeline(request['conditioning'], request['duration'])
            assert not Path(incoming['path']).exists()
            assert incoming['boundary'] == 'incoming'
            assert incoming['timeline_time'] == 0 and incoming['blend_frames'] == 11
            assert incoming['start'] == pytest.approx(.5 + 3.5 - 22/24)
            assert 'audio_path' not in incoming
            assert Path(ending['path']) == keyframe and ending['role'] == 'end'
            assert ending['timeline_time'] * 24 == local_generation.align_h3_frames(4) - 1

        manifest = json.loads((directory / 'render.json').read_text())
        assert manifest['prompt_file'] == 'inputs/prompt.txt'
        assert manifest['segments_file'] == 'inputs/segments.json'
        assert manifest['starting_latent_file'] == 'starting-latent.safetensors'
        from zipfile import ZipFile
        with ZipFile(directory / 'inputs/project.ltxd') as archive:
            assert manifest['conditioning'][-1]['path'] == 'inputs/keyframes/001-end.png'
            for ref in manifest['conditioning'][:-1]:
                project_file, member = ref['path'].split('#', 1)
                assert project_file == 'inputs/project.ltxd'
                assert archive.getinfo(member).file_size > 0
        replay, = window.render_queue.render_again(job.id)
        wait_until(lambda: not replay.packing_inputs)
        replay_directory = job_directory(replay.id)
        assert (replay_directory / 'inputs/prompt.txt').read_bytes() == (directory / 'inputs/prompt.txt').read_bytes()

        assert (replay_directory / 'inputs/keyframes/001-end.png').read_bytes() == keyframe.read_bytes()
        end_path.write_bytes(original_image)
        window.set_extension_transition(1, 0, 'cut')
        window.local_video_generate.click()
        assert window.render_queue.jobs[-1].portable['continuation'] is None
        window.set_extension_transition(1, 22/24, 'perceptual_crossfade')
        Image.new('RGB', (64, 64), 'red').save(end_path)
        window.segments[1].role = 'start'
        window.local_video_generate.click()
        latest = window.render_queue.jobs[-1]
        assert latest.portable['continuation'] is None
        wait_until(lambda: not latest.packing_inputs)
        assert latest.state == 'Waiting', latest.error
        assert Image.open(job_directory(latest.id) / 'inputs/keyframes/001-start.png').getpixel((0, 0)) == (255, 0, 0)
        assert Image.open(keyframe).getpixel((0, 0)) == (0, 0, 255)
    finally:
        window.queue_store.frozen = True
        window.grouped_sequence.timer.stop()
        window.render_queue.shutdown()
        window.close()
