from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])


def test_flux_queue_retains_lease_between_jobs(monkeypatch):
    from ltx_prompt_director.render_queue import RenderQueue
    from ltx_prompt_director import local_model_cache
    runs=[]; releases=[]
    queue=RenderQueue(lambda operation,args,ready,failed,**kwargs:runs.append(ready))
    monkeypatch.setattr(queue,'_admit_local',lambda job: (setattr(queue,'_image_model_warm',False),queue._start_job(job)))
    monkeypatch.setattr(queue,'_release_gpu',lambda: (setattr(queue,'_image_model_warm',False),releases.append(True)))
    monkeypatch.setattr('ltx_prompt_director.local_session.MANAGER.release_async',lambda:None)
    def submit():
        return queue.enqueue(lambda:None,(),lambda _:None,lambda _:None,title='Flux',source='local',model='Flux 2 Klein',kind='Image')
    first=submit();runs[0]({'path':'first.png'});APP.processEvents()
    assert first.state=='Complete' and queue._image_model_warm and not releases
    second=submit();assert not queue._image_model_warm
    runs[1]({'path':'second.png'});APP.processEvents()
    assert second.state=='Complete' and queue._image_model_warm and not releases
    queue.set_paused(True);APP.processEvents();assert queue._image_model_warm and not releases
    queue.shutdown()
    # A matching resident request retains the very same pipeline, checkpoint and VAE.
    class Pipeline: pass
    pipe=Pipeline();pipe.transformer=object();pipe.vae=object();loads=[]
    monkeypatch.setattr(local_model_cache,'_ENABLED',True)
    monkeypatch.setattr(local_model_cache,'_MODEL',None);monkeypatch.setattr(local_model_cache,'_KEY',None)
    request={'kind':'image','profile':{'image_model':'base.safetensors','image_vae':'vae.safetensors'}}
    def load():loads.append(True);return pipe
    assert local_model_cache.model(request,load) is pipe
    assert local_model_cache.model(request,load) is pipe and len(loads)==1


def test_selecting_image_render_opens_image_generation(tmp_path):
    from types import SimpleNamespace, MethodType
    from PySide6.QtWidgets import QMainWindow, QDockWidget, QListWidget, QListWidgetItem
    from PySide6.QtGui import QImage
    from ltx_prompt_director.ui import MainWindow
    from ltx_prompt_director.local_widgets import ImageGenerationPanel
    from ltx_prompt_director.render_queue import RenderJob
    image=tmp_path/'render.png';data=QImage(30,20,QImage.Format.Format_RGB32);data.fill(Qt.GlobalColor.red);assert data.save(str(image))
    job=RenderJob('Image result','','local','Flux 2 Klein','Image',state='Complete',output_path=str(image))
    window=QMainWindow();queue_dock=QDockWidget('Queue',window);tiles=QListWidget();queue_dock.setWidget(tiles)
    image_dock=QDockWidget('Image',window);panel=ImageGenerationPanel();image_dock.setWidget(panel)
    video_dock=QDockWidget('Video',window)
    window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,queue_dock)
    window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,image_dock)
    window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,video_dock)
    noop=lambda *args:None
    owner=SimpleNamespace(render_queue_dock=queue_dock,image_generation_dock=image_dock,image_generation_panel=panel,
        project_preview_dock=video_dock,project_preview_panel=SimpleNamespace(set_export_bake=noop),
        render_queue_panel=SimpleNamespace(selected_job=lambda:tiles.currentItem().data(Qt.ItemDataRole.UserRole) if tiles.currentItem() else None),
        timeline_preview=SimpleNamespace(cancel=noop),grouped_sequence=SimpleNamespace(timeline_active=False),
        shot_sequence_panel=SimpleNamespace(leave_player=noop),audio_panel=SimpleNamespace(transport=SimpleNamespace(pause=noop)),
        prompt_only_workspace=False)
    for name in ('open_selected_render_preview','reveal_selected_render_preview','refresh_selected_render_preview'):
        setattr(owner,name,MethodType(getattr(MainWindow,name),owner))
    tiles.itemClicked.connect(lambda _:owner.open_selected_render_preview())
    item=QListWidgetItem('Image result');item.setData(Qt.ItemDataRole.UserRole,job);tiles.addItem(item)
    window.show();queue_dock.show();image_dock.hide();video_dock.hide();APP.processEvents()
    tiles.setCurrentItem(item);tiles.itemClicked.emit(item);APP.processEvents()
    assert image_dock.isVisible() and not video_dock.isVisible()
    assert not panel.pixmap.isNull() and panel.caption.text()=='Local image ready'
    window.close()
