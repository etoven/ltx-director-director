import json
from types import SimpleNamespace
from pathlib import Path

from PIL import Image
from PySide6.QtWidgets import QApplication, QMainWindow

from ltx_prompt_director.narrative_panel import NarrativePanel
from ltx_prompt_director import image_upscale_ui
from ltx_prompt_director.models import Segment


def test_narrative_images_add_remove_restore_and_stale(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    class Owner(QMainWindow):
        def mark_dirty(self, *args): pass
        def start_disk_job(self, fn, args, ready, failed):
            self.pending = (fn, args, ready)
    owner = Owner()
    panel = NarrativePanel(owner)
    paths = [tmp_path / f'{n}.png' for n in range(2)]
    for path in paths:
        Image.new('RGB', (10, 8), 'red').save(path)
    monkeypatch.setattr('ltx_prompt_director.file_dialogs.choose_files', lambda *a: list(map(str, paths)))
    panel.add_references.click()
    fn, args, ready = owner.pending
    ready(fn(*args))
    saved = json.loads(json.dumps(panel.settings()))
    assert len(saved['images']) == 2
    panel.reference_list.item(0).setSelected(True)
    panel.remove_references.click()
    assert [i['name'] for i in panel.settings()['images']] == [paths[1].name]
    from ltx_prompt_director.project_archive import save_project_archive, load_project_archive
    archive = tmp_path / 'narrative.ltxd'
    save_project_archive(archive, {'frames': [], 'projectNarrative': saved}, [])
    restored = load_project_archive(archive)['projectNarrative']
    panel.restore(restored)
    assert panel.reference_images == saved['images']
    panel.add_references.click()
    fn, args, ready = owner.pending
    panel.restore({})
    ready(fn(*args))
    assert not panel.reference_images
    owner.close()


def test_catalog_edit_queue_preserves_source_and_imports_output(tmp_path, monkeypatch):
    source = tmp_path/'source.png'; source.write_bytes(b'original')
    output = tmp_path/'output.png'; output.write_bytes(b'output')
    imported = []
    owner = SimpleNamespace(project_type='ltx', current_project_id='project', settings=object(),
        media_catalog=SimpleNamespace(import_paths=lambda paths, folder: imported.append((paths, folder))),
        render_queue=SimpleNamespace(callback_job=None), image_generation_dock=SimpleNamespace(show=lambda: None),
        image_generation_panel=SimpleNamespace(receive_event=lambda e: None))
    captured = {}
    def queue(fn, args, ready, failed, **kwargs):
        captured.update(spec=args[0], ready=ready)
        return object()
    owner.start_render_job = queue
    monkeypatch.setattr('ltx_prompt_director.local_generation.load_profile', lambda settings: {})
    segment = Segment('Source', str(source), str(source))
    entry = dict(id='one', path=str(source), folder='Scenes', name='Source')
    assert image_upscale_ui.queue_catalog_edit(owner, segment, entry, 'Change the sky', crop=[0,0,10,8])
    captured['ready']({'path': str(output)})
    assert imported == [([str(output)], 'Scenes')]
    assert source.read_bytes() == b'original'
    assert captured['spec']['segment']['media_path'] == str(source)
    assert captured['spec']['catalog_entry'] == entry
