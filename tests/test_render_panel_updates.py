"""Focused native controls and model-independent LAN acceptance checks."""
from pathlib import Path
from unittest.mock import patch
import threading

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPlainTextEdit
from ltx_prompt_director import local_generation, ui
from ltx_prompt_director.audio_generation import generate_audio
from ltx_prompt_director.cast_preview import cast_job_status
from ltx_prompt_director.models import Segment
from ltx_prompt_director.network_render import NetworkRenderController, REMOTE_TARGET
from ltx_prompt_director.project_archive import save_project_archive
from ltx_prompt_director.project_saves import payload_from_state
from ltx_prompt_director.render_queue import RenderJob
from ltx_prompt_director.video_job_bundle import job_directory
from test_network_render import Window, loopback_start, wait_for


def test_named_job_backup_and_segment_intent(tmp_path, monkeypatch):
    monkeypatch.setattr(local_generation, 'data_root', lambda: tmp_path)
    with patch.object(ui.MainWindow, 'restore_startup_workspace'):
        window = ui.MainWindow()
    window._close_saves_queued = True
    try:
        window.set_project_type('minimax_frames')
        window.segments = [Segment('First', '', '', 'text', 'text', 'First beat.', 2),
                           Segment('Second', '', '', 'text', 'text', 'Second beat.', 2)]
        window.refresh_timeline()
        window.timeline.setCurrentRow(1)
        window.show()
        def fill_dialog():
            dialog = QApplication.activeModalWidget()
            dialog.findChild(QPlainTextEdit).setPlainText('Add rain.')
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
        with patch.object(window, 'ai_credentials', return_value=('local', 'writer', {})), patch.object(window, 'start_ai_worker') as worker:
            QTimer.singleShot(0, fill_dialog)
            window.prompt_surface.actions['segment'][2].menu().actions()[0].trigger()
            args = worker.call_args.args[1]
            assert args[1] == 1 and args[5].endswith('Add rain.')
            assert window.segments[0].prompt == 'First beat.'
        panel = window.render_queue_panel
        panel.job_name.setText('Rain take')
        window.render_queue.set_paused(True)
        job = window.start_render_job(lambda: None, (), None, None, title='Default', source='local', model='H3', kind='Video')
        assert job.title == 'Rain take'
        job.portable['input_bundle'] = True
        path = job_directory(job.id) / 'inputs/project.ltxd'
        path.parent.mkdir(parents=True)
        save_project_archive(path, payload_from_state(window.capture_workspace_state()), window.segments)
        window.segments[0].prompt = 'Newer draft.'
        def choose_backup():
            menu = QApplication.activePopupWidget()
            menu.close()
            next(action for action in menu.actions() if action.text() == 'Load backup project').trigger()
        QTimer.singleShot(0, choose_backup)
        panel.list.customContextMenuRequested.emit(panel.list.visualItemRect(panel.list.item(0)).center())
        wait_for(lambda: window.current_project_name == 'Rain take')
        assert window.segments[0].prompt == 'First beat.'
        job.group_id = 'batch'
        job.group_title = 'Rain batch'
        job.sampling_step, job.sampling_steps, job.eta_seconds = 3, 8, 90
        previous = RenderJob('First', '', 'local', 'H3', 'Video', group_id='batch', state='Complete', elapsed_seconds=60)
        status = cast_job_status(job, [previous, job])
        assert (status['name'], status['sequence'], status['step'], status['remaining'], status['total']) == ('Rain batch', '2/2', '3/8', 90, 150)
    finally:
        window.render_queue.shutdown()
        window.close()


def test_remote_audio_and_writer(tmp_path, monkeypatch):
    from ltx_prompt_director import audio_generation
    monkeypatch.setattr(NetworkRenderController, 'start', loopback_start)
    monkeypatch.setattr(audio_generation, 'load_audio_settings', lambda _: {
        kind: dict(python=__file__, source=str(tmp_path), model=__file__, encoder=__file__, vae=__file__)
        for kind in audio_generation.NAMES})
    monkeypatch.setattr(local_generation, 'validate_profile', lambda *_: None)
    host = Window()
    monkeypatch.setattr(host.render_queue, "_admit_local", host.render_queue._start_job)
    controller = NetworkRenderController(host)
    target = dict(name='Host', url=f'ws://127.0.0.1:{controller.server.socket.getsockname()[1]}', token=controller.token)
    voice = tmp_path / 'voice.opus'
    voice.write_bytes(b'voice reference')
    def inference(request, cancel):
        if request['kind'] == 'text':
            assert request['schema'] == {'type': 'object'}
            return dict(text='{"ok":true}')
        assert request['audio_config']['python'] == __file__
        if request['audio_kind'] == 'dialog':
            assert Path(request['sample']) != voice and Path(request['sample']).read_bytes() == voice.read_bytes()
            assert request['speed'] == 1.2
        if request['audio_kind'] == 'music':
            assert request['lyrics'] == 'Keep these words'
        result = tmp_path / 'output.wav'
        result.write_bytes(request['audio_kind'].encode())
        return dict(path=str(result))
    monkeypatch.setattr(controller, '_run_host_request', inference)
    errors, results = [], []
    def submit():
        token = REMOTE_TARGET.set(target)
        try:
            for kind in audio_generation.NAMES:
                result = generate_audio(dict(audio_kind=kind, audio_config={}, prompt='Authored words', duration=2,
                    lyrics='Keep these words', sample=str(voice) if kind=='dialog' else '', speed=1.2))
                results.append(Path(result['path']).read_text())
            results.append(local_generation.generate_text([], 'Write', {'remote_writer': target}, {'type':'object'}, 20))
        except Exception as error:
            errors.append(error)
        finally:
            REMOTE_TARGET.reset(token)
    thread = threading.Thread(target=submit, daemon=True)
    thread.start()
    try:
        wait_for(lambda: not thread.is_alive())
        assert not errors, errors
        assert results == ['dialog', 'foley', 'music', '{"ok":true}']
    finally:
        controller.close()
        host.render_queue.shutdown()
        host.close()
