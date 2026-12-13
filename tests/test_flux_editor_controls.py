from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMainWindow
from PIL import Image
from ltx_prompt_director.models import Segment
from ltx_prompt_director.image_edit_dialog import ImageOperationDialog


def test_flux_editor_controls_queue_and_restore(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'source.png'
    Image.new('RGB', (32, 24), 'blue').save(source)
    class Owner(QMainWindow):
        def __init__(self):
            super().__init__()
            self.current_project_id='one';self.project_type='ltx'
            self.settings=QSettings(str(tmp_path/'settings.ini'),QSettings.Format.IniFormat)
        def project_output(self):return {'width': 768, 'height': 512}
        def open_settings(self):pass
        def start_disk_job(self, fn, args, ready, failed):
            try:ready(fn(*args))
            except Exception as error:failed(str(error))
    owner=Owner();segment=Segment('source',str(source),str(source))
    entry=dict(id='x',path=str(source),name='source',folder='')
    captured={}
    def queue(owner, segment, entry, instruction, **kwargs):
        captured.update(kwargs);return object()
    monkeypatch.setattr('ltx_prompt_director.image_upscale_ui.queue_catalog_edit',queue)
    dialog=ImageOperationDialog(owner,segment,catalog_entry=entry)
    dialog.show();app.processEvents()
    dialog.steps_slider.setValue(47);dialog.cfg_slider.setValue(63)
    assert dialog.steps_slider.value_label.text()=='47 steps'
    assert dialog.cfg_slider.value_label.text()=='CFG 6.3'
    dialog.editor.setPlainText('Add clouds')
    dialog.generate.click();app.processEvents()
    assert captured['steps']==47 and captured['cfg']==6.3
    dialog2=ImageOperationDialog(owner,segment,catalog_entry=entry,editor_spec={'instruction':'Add clouds','steps':47,'cfg':6.3})
    assert dialog2.steps_slider.value()==47 and dialog2.cfg_slider.value()==63
    dialog2.close();owner.close()


def test_flux_edit_request_contains_steps_and_cfg(tmp_path, monkeypatch):
    from ltx_prompt_director.image_upscale import run_image_edit
    source=tmp_path/'source.png';output=tmp_path/'output.png'
    Image.new('RGB',(32,24),'blue').save(source);Image.new('RGB',(32,24),'red').save(output)
    segment=Segment('source',str(source),str(source));captured={}
    def run(request):captured.update(request);return {'path':str(output)}
    monkeypatch.setattr('ltx_prompt_director.local_generation.run_request',run)
    run_image_edit(dict(segment=segment.to_dict(),instruction='Add clouds',steps=47,cfg=6.3,output_size=[32,24]),{})
    assert captured['steps']==47 and captured['guidance_scale']==6.3
