from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QPoint,QRect,Qt
from PySide6.QtTest import QTest

from ltx_prompt_director.models import Segment
from ltx_prompt_director.shot_timeline import paint_blend_count
from test_video_extension_ui import window,APP
from test_timeline_join_tools import movie


def test_live_overlap_frame_marker_and_mode_switch_keeps_view(tmp_path):
    from ltx_prompt_director.network_render import NetworkRenderController
    pixels=np.zeros((360,36,64,3),dtype=np.uint8)
    pixels[:,:,:,0]=np.arange(360,dtype=np.uint16)[:,None,None]%230
    path=tmp_path/'clip.mkv';movie(path,pixels)
    with patch.object(NetworkRenderController,'start'),window(tmp_path) as w:
        w.set_project_type('minimax_frames');w.requested_length.setValue(15)
        w.segments=[Segment(str(i),'','','text','text',f'Original {i}',15,render_group=i) for i in range(3)]
        w.render_group_options={str(i):dict(requestedLength=15,
            clip=dict(path=str(path),duration=15,trim_start=0,media_duration_frames=360)) for i in range(3)}
        w.refresh_timeline();w.resize(1500,950);w.show();APP.processEvents()
        w.timeline_scale.setValue(150);w.timeline.horizontalScrollBar().setValue(2000);APP.processEvents()
        def settle():
            for _ in range(3):APP.processEvents();QTest.qWait(20)
        def same_view(expected):
            actual=w.studio.capture_timeline_view()
            assert actual['scale']==expected['scale'],(actual,expected,w.workspace_engine)
            assert abs(actual['left']-expected['left'])<=1/24,(actual,expected,w.workspace_engine)
        view=w.studio.capture_timeline_view();assert view['left']>1
        w.set_project_type('shot_sequence');settle();same_view(view)
        t=w.shot_sequence_panel.shots
        rect=t.clip_rect(1,False);point=QPoint(round(rect.left()+80),round(rect.top()+35))
        w.studio_snap.setChecked(True);w.settings.setValue('timeline_snap_frames',1)
        before=round(t.clips[1]['overlap']*24)
        with patch('ltx_prompt_director.shot_timeline.paint_blend_count',wraps=paint_blend_count) as drawn:
            QTest.mousePress(t.canvas,Qt.MouseButton.LeftButton,pos=point)
            QTest.mouseMove(t.canvas,point-QPoint(36,0));APP.processEvents()
            live=round(t.clips[1]['overlap']*24);assert live!=before
            area=t.clip_rect(1,False)
            image=t.canvas.grab(QRect(round(area.left()),round(area.top()),round(live/24*t.scale)+90,round(area.height())))
            assert live in [call.args[2] for call in drawn.call_args_list]
            target=Path('/tmp/director-marker-a330');target.mkdir(exist_ok=True)
            image.save(str(target/'marker.png'))
            QTest.mouseRelease(t.canvas,Qt.MouseButton.LeftButton,pos=point-QPoint(36,0));settle()
            assert round(t.clips[1]['overlap']*24)==live
        t.zoom(1.125);settle()
        view=w.studio.capture_timeline_view();assert view['scale']==168.75
        for mode in ('minimax_references','minimax_frames','shot_sequence'):
            w.set_project_type(mode);settle();same_view(view)
        assert round(w.shot_sequence_panel.shots.clips[1]['overlap']*24)==live
