import copy
import threading
import time
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest

from ltx_prompt_director.models import Segment
from ltx_prompt_director.timeline_alignment import find_overlap,alignment_inputs
from ltx_prompt_director.shot_preview_cache import PreviewCache,make_plan
from test_video_extension_ui import window,APP
from test_timeline_join_tools import movie


def test_overlap_checks_the_complete_shared_window_without_skipping_frames():
    rng=np.random.default_rng(331)
    source=rng.integers(20,230,(120,36,64,3),dtype=np.uint8)
    head=np.concatenate((source[-80:],rng.integers(20,230,(20,36,64,3),dtype=np.uint8)))
    noisy=np.clip(head.astype(int)+rng.integers(-3,4,head.shape),0,255).astype(np.uint8)
    assert find_overlap(source,noisy)['frames']==80
    damaged=noisy.copy();damaged[40]=255
    assert find_overlap(source,damaged) is None
    interior=np.concatenate((source[20:80],rng.integers(20,230,(40,36,64,3),dtype=np.uint8)))
    assert find_overlap(source,interior) is None


def test_selected_overlap_preserves_all_trims_in_all_three_modes(tmp_path):
    from ltx_prompt_director.network_render import NetworkRenderController
    rng=np.random.default_rng(331)
    source=rng.integers(20,230,(120,36,64,3),dtype=np.uint8)
    head=np.concatenate((source[-80:],rng.integers(20,230,(20,36,64,3),dtype=np.uint8)))
    a=tmp_path/'a.mkv';b=tmp_path/'b.mkv';movie(a,source);movie(b,head)
    with patch.object(NetworkRenderController,'start'),patch.object(PreviewCache,'build',return_value=None),window(tmp_path) as w:
        for mode in ('shot_sequence','minimax_frames','minimax_references'):
            w.set_project_type(mode)
            if w.workspace_engine=='shot_sequence':
                w.segments=[Segment(str(i),str(path),'','video','start',f'Keep {i}',count/24,
                    trim_start=0,media_duration_frames=count,shot_trimmed=True,render_group=i)
                    for i,path,count in ((0,a,120),(1,b,100))]
            else:
                w.segments=[Segment(str(i),'','','text','text',f'Keep {i}',count/24,render_group=i)
                    for i,count in ((0,120),(1,100))]
            w.render_group_options={str(i):dict(requestedLength=count/24,requestedFrames=count,
                clip=dict(path=str(path),duration=count/24,trim_start=0,media_duration_frames=count,mediaDigest=str(i)))
                for i,path,count in ((0,a,120),(1,b,100))}
            w.shot_sequence_settings={'overlap':22/24}
            w.grouped_sequence.data={}
            w.refresh_timeline();APP.processEvents()
            timeline=w.shot_sequence_panel.shots if w.workspace_engine=='shot_sequence' else w.timeline
            timeline.item(0).setSelected(True);timeline.item(1).setSelected(True)
            segments=[s.to_dict() for s in w.segments]
            clips=copy.deepcopy({key:value['clip'] for key,value in w.render_group_options.items()})
            w.studio.align_button.click();deadline=time.monotonic()+10
            while w.studio.aligning and time.monotonic()<deadline:APP.processEvents();time.sleep(.01)
            assert not w.studio.aligning
            assert [s.to_dict() for s in w.segments]==segments
            assert {key:value['clip'] for key,value in w.render_group_options.items()}==clips
            if w.workspace_engine=='shot_sequence':
                assert round(w.shot_sequence_panel.shots.clips[1]['overlap']*24)==80,w.statusBar().currentMessage()
            else:
                assert w.extension_transition(1)['playback_frames']==80,w.statusBar().currentMessage()
                assert w.render_group_options['1']['clip']['trim_start']==0


def test_drag_renders_playhead_first_and_discards_stale_frames(tmp_path):
    from ltx_prompt_director.network_render import NetworkRenderController
    import ltx_prompt_director.shot_preview_cache as cache_module
    rng=np.random.default_rng(332)
    data=rng.integers(20,230,(120,36,64,3),dtype=np.uint8)
    a=tmp_path/'a.mkv';b=tmp_path/'b.mkv';movie(a,data);movie(b,data[::-1])
    with patch.object(NetworkRenderController,'start'),patch.object(PreviewCache,'build',return_value=None),window(tmp_path) as w:
        w.set_project_type('shot_sequence')
        w.segments=[Segment(str(i),str(path),'','video','start','',80/24,trim_start=start,
                    media_duration_frames=120,shot_trimmed=True) for i,path,start in ((0,a,5),(1,b,7))]
        w.refresh_timeline();w.resize(1500,950);w.show();APP.processEvents()
        panel=w.shot_sequence_panel;t=panel.shots;t._fit=False;t.scale=150;t.resize_canvas()
        panel._build_timer.stop()
        deadline=time.monotonic()+5
        while panel._worker_running and time.monotonic()<deadline:APP.processEvents();time.sleep(.005)
        panel.seek_sequence(round(65/24*1000));panel._build_timer.stop();APP.processEvents()
        original=panel.cache.preview_frame;entered=threading.Event();release=threading.Event();order=[]
        def focus(plan,frame,cancel):
            order.append(('frame',frame))
            if not entered.is_set():entered.set();release.wait(5)
            return original(plan,frame,cancel)
        def rest(*args):order.append(('rest',));return None
        def wait(check):
            deadline=time.monotonic()+7
            while time.monotonic()<deadline:
                APP.processEvents()
                if check():return
                time.sleep(.005)
            assert check(),(order,panel._pending_overlay,panel._drag_epoch,panel._revision,t.playhead,panel.playback_panel.play.toolTip(),panel._dragging,panel._playhead_first,[call.args[1] for call in drawn.call_args_list])
        rect=t.clip_rect(1,False);point=QPoint(round(rect.left()+80),round(rect.top()+35))
        with patch.object(panel.cache,'preview_frame',side_effect=focus),patch.object(panel.cache,'build',side_effect=rest),\
             patch.object(panel,'draw_pending_preview',wraps=panel.draw_pending_preview) as drawn,\
             patch.object(cache_module,'_frames',wraps=cache_module._frames) as reads:
            try:
                QTest.mousePress(t.canvas,Qt.MouseButton.LeftButton,pos=point)
                QTest.mouseMove(t.canvas,point-QPoint(20,0));wait(entered.is_set)
                QTest.mouseMove(t.canvas,point-QPoint(40,0));APP.processEvents()
                latest=panel._drag_epoch;release.set()
                wait(lambda:panel._pending_overlay==('strip-move',latest,65))
                tokens=[call.args[1] for call in drawn.call_args_list if call.args[1][0]=='strip-move']
                assert tokens==[('strip-move',latest,65)]
                assert not any(item[0]=='rest' for item in order)
                assert reads.call_args_list and all(call.args[0]['frames']==1 for call in reads.call_args_list)
                assert not panel.preview.current_frame.isNull()
                order.clear()
                QTest.mouseRelease(t.canvas,Qt.MouseButton.LeftButton,pos=point-QPoint(40,0))
                wait(lambda:any(item[0]=='rest' for item in order))
                assert order[0]==('frame',65)
                assert round(t.playhead*24)==65
            finally:release.set()
