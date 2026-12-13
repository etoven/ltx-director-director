"""Native Cast selection with a fixture receiver and real HTTP and raw canvas frames."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import time
import urllib.request
import av
import numpy as np
from PySide6.QtCore import QSettings,QTimer,Qt
from PySide6.QtGui import QImage,QColor
from PySide6.QtWidgets import QApplication,QMenu
from PySide6.QtTest import QTest
from ltx_prompt_director.ui import MainWindow
from ltx_prompt_director.render_queue import RenderJob

APP=QApplication.instance() or QApplication([])


def wait_for(condition):
    for _ in range(2000):
        APP.processEvents()
        if condition():return
        time.sleep(.005)
    assert condition()


def test_cast_video_audio_ranges_live_video_flux_and_stop(tmp_path):
    calls=[];stops=[];canvases=[];commands=[]
    status=SimpleNamespace(content_id=None, player_state="PAUSED", duration=1, adjusted_current_time=.4)
    device=SimpleNamespace(name='Living Room TV',uuid='fixture',cast_info=SimpleNamespace(host='127.0.0.1'),
        wait=lambda **kwargs:None,register_handler=lambda handler:None,quit_app=lambda:stops.append(True),
        _director_canvas_receiver=SimpleNamespace(load_url=lambda url,**kwargs:canvases.append(url)),media_controller=SimpleNamespace(play_media=lambda *args,**kwargs:calls.append((args,kwargs)),stop=lambda:stops.append(True), status=status, play=lambda:commands.append("play"),
        pause=lambda:commands.append("pause"), seek=lambda value:commands.append(("seek", value))),disconnect=lambda:None)
    settings=QSettings(str(tmp_path/'settings.ini'),QSettings.Format.IniFormat)
    with patch('ltx_prompt_director.ui.QSettings',return_value=settings),patch.object(MainWindow,'restore_startup_workspace'):
        w=MainWindow();w._close_saves_queued=True;w.resize(1300,900);w.show()
        try:
            cast=w.cast_preview;cast.found(device)
            video=tmp_path/'attached.mp4'
            with av.open(str(video),'w') as output:
                stream=output.add_stream('libx264',rate=24);stream.width=128;stream.height=96;stream.pix_fmt='yuv420p'
                for i in range(24):
                    frame=av.VideoFrame.from_ndarray(np.full((96,128,3),(30,160,80),np.uint8),format='rgb24')
                    for packet in stream.encode(frame):output.mux(packet)
                for packet in stream.encode():output.mux(packet)
            w.project_preview_dock.show()
            w.project_preview_dock.raise_()
            APP.processEvents()
            panel=w.project_preview_panel;panel.set_project('Fixture clip',str(video))
            image=QImage(128,96,QImage.Format.Format_RGB888);image.fill(QColor('#20a050'));panel.current_frame=image
            wait_for(panel.fullscreen.isEnabled)
            assert cast.button is panel.embedded_cast and cast.button.parentWidget() is panel.embedded_cast_strip
            assert cast.button.isVisible() and panel.embedded_play.isVisible()
            assert panel.fullscreen.parentWidget() is panel.embedded_transport
            assert panel.fullscreen.isVisible()
            QTest.mouseClick(panel.fullscreen, Qt.MouseButton.LeftButton)
            fullscreen = panel.fullscreen_window
            assert fullscreen.isVisible() and fullscreen.seek.isVisible()
            # Click the actual fullscreen Cast button and choose its Video Preview action.
            def choose():
                popup=APP.activePopupWidget();assert isinstance(popup,QMenu)
                action=popup.actions()[0].menu().actions()[0];action.trigger();popup.close()
            QTimer.singleShot(60,choose);fullscreen.cast.click()
            wait_for(lambda:len(calls)==1)
            url,mime=calls[0][0];assert mime=='video/mp4' and calls[0][1]['stream_type']=='BUFFERED'
            request=urllib.request.Request(url,headers={'Range':'bytes=0-63'})
            with urllib.request.urlopen(request,timeout=3) as response:
                assert response.status==206 and response.read()==video.read_bytes()[:64]
                assert response.headers['Accept-Ranges']=='bytes'
            status.content_id = url
            wait_for(lambda: cast.media_url == url and not cast.busy)
            assert panel.audio.isMuted()
            cast.sync_receiver(panel)
            assert panel.seek.value() == 400
            assert fullscreen.seek.value() == 400
            assert fullscreen.cast.accessibleName() == 'Casting to Living Room TV'
            fullscreen.play.click()
            fullscreen.seek.seek_requested.emit(600)
            fullscreen.stop.click()
            wait_for(lambda:len(commands)==5)
            assert commands == ['play', ('seek', .6), 'pause', ('seek', 0), 'pause']
            # Live sampling switches the same receiver to a streaming endpoint.
            job=RenderJob('Live MiniMax','', 'network','MiniMax H3','Video',state='Rendering',percent=37,eta_seconds=125)
            w.render_queue.jobs.append(job);panel.set_rendering(True);cast.update()
            assert fullscreen.isHidden()
            assert cast.button.isVisible() and panel.embedded_transport.isHidden() and panel.fullscreen.isHidden()
            wait_for(lambda:len(canvases)==1)
            page=canvases[0]
            with urllib.request.urlopen(page,timeout=3) as response:
                html=response.read();assert b'<canvas' in html and b'new WebSocket' in html and b'<video' not in html
            from websockets.sync.client import connect
            import json
            server=cast.server
            with connect(f'ws://127.0.0.1:{server.websocket.socket.getsockname()[1]}/{server.token}/frames',proxy=None) as receiver:
                header=json.loads(receiver.recv(timeout=3));pixels=receiver.recv(timeout=3)
                assert len(pixels)==header['width']*header['height']*4
                assert '37%' in header['caption'] and '2m 05s' in header['caption']
                receiver.send(json.dumps(dict(presented=header['sequence'])))
            assert not panel.play.isHidden() and panel.seek.isHidden()
            job.state='Complete'
            next_job=RenderJob('Next group','other','local','MiniMax H3','Video',state='Rendering')
            next_image=QImage(32,32,QImage.Format.Format_RGB888)
            next_image.fill(QColor('#16b946'))
            next_path=tmp_path/'next.png'
            assert next_image.save(str(next_path))
            next_job.preview_event=dict(media='image',path=str(next_path))
            w.render_queue.jobs.append(next_job)
            panel.set_rendering(False)
            cast.update()
            header,pixels=server.latest
            assert header['status']['name']=='Next group' and pixels[:4]==bytes((22,185,70,255))
            assert cast.signature==('live',) and cast.server is server and len(canvases)==1
            # Flux uses the same cast destination, including a live draft image.
            flux=QImage(128,96,QImage.Format.Format_RGB888);flux.fill(QColor('#c03060'))
            from PySide6.QtGui import QPixmap
            w.image_generation_panel.pixmap=QPixmap.fromImage(flux)
            prior=len(canvases);cast.start('fixture','image');cast.update();APP.processEvents()
            assert cast.source=='image' and len(canvases)==prior
            header,pixels=cast.server.latest;center=((header['height']//2)*header['width']+header['width']//2)*4
            assert pixels[center:center+4]==bytes((192,48,96,255))
            w.project_preview_dock.show();w.project_preview_dock.raise_();APP.processEvents()
            w.project_preview_panel.grab().save(str(tmp_path/'cast-preview.png'))
            server=cast.server;cast.stop();wait_for(lambda:stops and server.closed.is_set())
            assert cast.device is None and not cast.timer.isActive()
            w.render_queue.jobs.clear()
        finally:
            w.grouped_sequence.timer.stop();w.shot_sequence_panel.deactivate();w.render_queue.shutdown();w.close()


def test_slow_canvas_receiver_skips_old_frames_without_queueing(tmp_path):
    import json
    from websockets.sync.client import connect
    from ltx_prompt_director.cast_preview import PreviewMediaServer
    server=PreviewMediaServer()
    try:
        server.push(dict(width=2,height=1,caption='First',format='rgba'),bytes((20,40,60,255))*2)
        with connect(f'ws://127.0.0.1:{server.websocket.socket.getsockname()[1]}/{server.token}/frames',proxy=None) as receiver:
            first=json.loads(receiver.recv(timeout=2));receiver.recv(timeout=2)
            for index in range(100):server.push(dict(width=2,height=1,caption=f'Update {index}',format='rgba'),bytes((index,40,60,255))*2)
            try:receiver.recv(timeout=.1);assert False,'A slow canvas received queued frames before acknowledging'
            except TimeoutError:pass
            receiver.send(json.dumps(dict(presented=first['sequence'])))
            latest=json.loads(receiver.recv(timeout=2));pixels=receiver.recv(timeout=2)
            assert latest['sequence']==101 and latest['caption']=='Update 99' and pixels[0]==99
            receiver.send(json.dumps(dict(presented=latest['sequence'])))
    finally:server.close()
