import copy
import time
from unittest.mock import patch

import av
import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from ltx_prompt_director.models import Segment
from ltx_prompt_director.audio_tracks import AudioClip
from ltx_prompt_director.timeline_alignment import find_overlap
from test_video_extension_ui import window, APP


def test_matching_tolerates_compression_and_rejects_unrelated_frames():
    rng=np.random.default_rng(76)
    source=rng.integers(20,230,(60,36,64,3),dtype=np.uint8)
    head=np.concatenate((source[-11:],rng.integers(20,230,(11,36,64,3),dtype=np.uint8)))
    head=np.clip(head.astype(int)+rng.integers(-3,4,head.shape),0,255).astype(np.uint8)
    result=find_overlap(source,head,22)
    assert (result['end'],result['frames'])==(60,11)
    assert find_overlap(source,255-head,22) is None
    assert find_overlap(np.zeros_like(source),np.zeros_like(head),22)['frames']==22


def movie(path,frames):
    with av.open(str(path),'w') as container:
        video=container.add_stream('ffv1',rate=24)
        video.width=64;video.height=36;video.pix_fmt='bgr0'
        for pixels in frames:
            container.mux(video.encode(av.VideoFrame.from_ndarray(pixels,format='rgb24')))
        container.mux(video.encode(None))


def test_alignment_tracks_sources_across_archive_relocation():
    from ltx_prompt_director.timeline_alignment import alignment_sources_current
    saved=dict(sourceGroup=4,sourceStamp=['old-a'],destinationStamp=['old-b'],
               sourceDigest='a',destinationDigest='b',sourceTrim=0,destinationTrim=2)
    source=dict(path='relocated-a',mediaDigest='a',trim_start=0)
    destination=dict(path='relocated-b',mediaDigest='b',trim_start=2)
    assert alignment_sources_current(saved,source,destination,4)
    assert not alignment_sources_current(saved,source,destination,8)
    assert not alignment_sources_current(saved,source,{**destination,'trim_start':3},4)
    assert not alignment_sources_current(saved,{**source,'mediaDigest':'new-render'},destination,4)


def test_native_overlap_drag_header_order_alignment_and_audio_scroll(tmp_path):
    from ltx_prompt_director.network_render import NetworkRenderController
    rng=np.random.default_rng(76)
    source=rng.integers(20,230,(60,36,64,3),dtype=np.uint8)
    destination=np.concatenate((source[-11:],rng.integers(20,230,(49,36,64,3),dtype=np.uint8)))
    a=tmp_path/'a.mkv';b=tmp_path/'b.mkv';movie(a,source);movie(b,destination)
    with patch.object(NetworkRenderController,'start'),window(tmp_path) as w:
        w.set_project_type('minimax_frames')
        w.segments=[Segment(f'Group {i}','','','text','text',f'Preserve prompt {i}',2.5,render_group=i) for i in range(3)]
        w.render_group_options={str(i):{'clip':dict(path=str(path),duration=2.5,media_duration_frames=60,mediaDigest=f'clip-{i}')} for i,path in enumerate((a,b))}
        w.refresh_timeline();w.resize(1500,950);w.show();APP.processEvents();w.autofit_timeline();APP.processEvents()
        original=[(s.id,s.render_group,s.prompt,s.media_path) for s in w.segments]
        w.studio_snap.setChecked(True);w.settings.setValue('timeline_snap_frames',4)
        diagram=w._extension_boxes[1].diagram
        point=diagram.rect().center()
        QTest.mousePress(diagram,Qt.MouseButton.LeftButton,pos=point)
        QTest.mouseMove(diagram,point+QPoint(20,0))
        QTest.mouseRelease(diagram,Qt.MouseButton.LeftButton,pos=point+QPoint(20,0))
        assert round(w.extension_transition(1)['overlap']*24)%4==0
        assert round(w.extension_transition(1)['overlap']*24)!=22
        w.set_extension_transition(1,22/24,'perceptual_crossfade');APP.processEvents()

        brackets=w.extension_brackets;spans=brackets.spans()
        start=QPoint(round((spans[2][1]+spans[2][2])/2),10)
        end=QPoint(round(spans[0][1]+12),10)
        QTest.mousePress(brackets,Qt.MouseButton.LeftButton,pos=start)
        QTest.mouseMove(brackets,end)
        QTest.mouseRelease(brackets,Qt.MouseButton.LeftButton,pos=end)
        assert list(w.render_groups())==[2,0,1]
        assert sorted((s.id,s.render_group,s.prompt,s.media_path) for s in w.segments)==sorted(original)
        w.timeline_groups.reorder(2,None)
        assert list(w.render_groups())==[0,1,2]



def test_native_alignment_persistence_and_audio_scroll(tmp_path):
    from ltx_prompt_director.network_render import NetworkRenderController
    rng=np.random.default_rng(76)
    source=rng.integers(20,230,(60,36,64,3),dtype=np.uint8)
    destination=np.concatenate((source[-11:],rng.integers(20,230,(49,36,64,3),dtype=np.uint8)))
    a=tmp_path/'a.mkv';b=tmp_path/'b.mkv';movie(a,source);movie(b,destination)
    with patch.object(NetworkRenderController,'start'),window(tmp_path) as w:
        w.set_project_type('minimax_frames')
        w.segments=[Segment(f'Group {i}','','','text','text',f'Preserve prompt {i}',2.5,render_group=i) for i in range(3)]
        w.render_group_options={str(i):{'clip':dict(path=str(path),duration=2.5,media_duration_frames=60,mediaDigest=f'clip-{i}')} for i,path in enumerate((a,b))}
        w.refresh_timeline();w.resize(1500,950);w.show();APP.processEvents();w.autofit_timeline();APP.processEvents()
        w.timeline.item(0).setSelected(True);w.timeline.item(1).setSelected(True)
        w.studio.align_button.click()
        deadline=time.monotonic()+10
        while w.studio.aligning and time.monotonic()<deadline:
            APP.processEvents();time.sleep(.01)
        assert not w.studio.aligning
        join=w.extension_transition(1)
        assert (join.get('source_end_frame'),join.get('playback_frames'))==(60,11),w.statusBar().currentMessage()
        assert 'playbackAlignment' not in w.render_group_options.get('2',{})
        assert w.render_group_options['0']['clip']['duration']==60/24
        assert w.render_group_options['1']['clip']['path']==str(b)
        payload=w.project_payload(False)
        w.load_project_payload(copy.deepcopy(payload));APP.processEvents()
        assert w.extension_transition(1)['source_end_frame']==60

        # A replaced render must invalidate this join's recovered alignment.
        w.render_group_options['0']['clip']['mediaDigest']='new-render'
        assert 'source_end_frame' not in w.extension_transition(1)
        w.render_group_options['0']['clip']['mediaDigest']='clip-0'
        w.audio_panel.clips=[AudioClip('SFX','',10,start_frame=24,duration_frames=120,peaks=[.2,.8]*40)]
        w.audio_panel.update_extent()
        w.timeline_scale.setValue(300);APP.processEvents();w.sync_audio_timeline()
        for value in (0,120,260,0):
            w.timeline.horizontalScrollBar().setValue(value);APP.processEvents()
            canvas=w.audio_panel.canvas
            for seconds in (1,2):
                audio_x=canvas.mapToGlobal(QPoint(round(canvas.x_at(seconds)),0)).x()
                ruler_x=w.ruler.mapToGlobal(QPoint(round(w.ruler.x_at(seconds)),0)).x()
                assert abs(audio_x-ruler_x)<=1
            assert not canvas.grab().isNull()
        w.set_project_type('shot_sequence');APP.processEvents()
        assert w.audio_panel.canvas.parentWidget() is w.shot_sequence_panel.shots.canvas
        w.set_project_type('minimax_frames');APP.processEvents();w.sync_audio_timeline()
        assert w.audio_panel.canvas.parentWidget() is w.audio_panel.scroll.viewport()
        assert not w.audio_panel.canvas.grab().isNull()
