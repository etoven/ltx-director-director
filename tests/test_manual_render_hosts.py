import json
import socket
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout

from ltx_prompt_director.network_render import NetworkRenderController, probe_remote
from ltx_prompt_director.network_settings import NetworkSettingsPanel, HOSTS_KEY, saved_hosts
from ltx_prompt_director.queue_persistence import clean


def test_saved_ip_names_offline_visibility_and_job_resume(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])

    class Queue(QObject):
        changed = Signal()
        def cancel_job(self, *args): pass

    class Window(QMainWindow):
        def __init__(self, name):
            super().__init__()
            self.settings = QSettings(str(tmp_path / (name + '.ini')), QSettings.Format.IniFormat)
            self.render_queue = Queue(self)
            self.project_preview_panel = QWidget(); QVBoxLayout(self.project_preview_panel)
            self.setCentralWidget(self.project_preview_panel)
            self.update_render_controls = lambda: None
            self.mark_dirty = lambda: None
            self.current_project_id = ''

    def start(controller):
        from websockets.sync.server import serve
        controller.server = serve(controller._connection, '127.0.0.1', 0)
        threading.Thread(target=controller.server.serve_forever, daemon=True).start()

    def profile(controller, message):
        message['response'].put(dict(video_model='fixture.safetensors'))

    monkeypatch.setattr(NetworkRenderController, 'start', start)
    monkeypatch.setattr(NetworkRenderController, '_submit', profile)

    def wait_for(check):
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            app.processEvents()
            if check(): return
            time.sleep(.005)
        assert check()

    host_owner = Window('host'); host = NetworkRenderController(host_owner)
    client_owner = Window('client'); client = NetworkRenderController(client_owner)
    unavailable = socket.socket(); unavailable.bind(('127.0.0.1', 0))
    panel = NetworkSettingsPanel(client_owner.settings)
    try:
        port = host.server.socket.getsockname()[1]
        panel.add_host(dict(name='Upstairs GPU', address='127.0.0.1', port=port))
        panel.add_host(dict(name='Offline GPU', address='127.0.0.1', port=unavailable.getsockname()[1]))
        panel.save(panel.value()); client.reload_manual_hosts()
        wait_for(lambda: not client._manual_busy and client.combo.count() == 2)
        assert client.combo.itemText(1) == 'Generate on Upstairs GPU'
        assert len(saved_hosts(client_owner.settings)) == 2
        client.combo.setCurrentIndex(1)
        saved = clean(client.target)
        assert 'token' not in saved and saved['manual_endpoint']
        assert saved['url'] == f'ws://127.0.0.1:{port}'

        # Settings can change, and session tokens can rotate. The restored job
        # must still reconnect to its own endpoint and original request GUID.
        panel.hosts.selectAll(); panel.remove_selected(); panel.save(panel.value())
        client.reload_manual_hosts()
        assert client.combo.count() == 1
        assert json.loads(client_owner.settings.value(HOSTS_KEY)) == []
        host.token = 'new-session-token'
        request_id = uuid4().hex
        host.detached[request_id] = SimpleNamespace(job_id='original-host-job')
        result = []
        def resume():
            result.append(probe_remote(saved, request_id))
        threading.Thread(target=resume, daemon=True).start()
        wait_for(lambda: bool(result))
        assert result == [True]
        assert saved['token'] == host.token and saved['name'] == 'Upstairs GPU'
        assert saved['url'] == f'ws://127.0.0.1:{port}'

        # A previously reachable, selected manual host disappears on failure;
        # its saved configuration remains available for future reconnection.
        panel.add_host(dict(name='Upstairs GPU', address='127.0.0.1', port=port))
        panel.save(panel.value())
        client.reload_manual_hosts()
        wait_for(lambda: not client._manual_busy and client.combo.count() == 2)
        client.combo.setCurrentIndex(1)
        host.close()
        client._poll_manual()
        wait_for(lambda: not client._manual_busy and client.combo.count() == 1)
        assert saved_hosts(client_owner.settings)[0]['name'] == 'Upstairs GPU'
    finally:
        client.close()
        if not host.closed.is_set(): host.close()
        unavailable.close(); panel.close(); host_owner.close(); client_owner.close()
