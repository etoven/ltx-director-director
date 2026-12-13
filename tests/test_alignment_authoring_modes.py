import copy
import time
from unittest.mock import patch

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from ltx_prompt_director.blend_timing import playback_overlap
from ltx_prompt_director.models import Segment
from ltx_prompt_director.timeline_alignment import alignment_inputs
from ltx_prompt_director.shot_preview_cache import make_plan
from test_video_extension_ui import window, APP
from test_timeline_join_tools import movie


def test_aligned_blend_geometry_uses_the_visible_ruler_scale():
    from types import SimpleNamespace
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QWidget
    from ltx_prompt_director.ui import MainWindow
    viewport=QWidget();viewport.resize(1000,300)
    box=QWidget(viewport);box.diagram=SimpleNamespace(update_details=lambda:None)
    offset=[0]
    timeline=SimpleNamespace(item=lambda row:row,viewport=lambda:viewport,itemWidget=lambda _:None,
        visualItemRect=lambda row:QRect(200*row-offset[0],0,200,250))
    owner=SimpleNamespace(_extension_boxes={1:box},segments=[Segment('A','','',render_group=0),Segment('B','','',render_group=1)],
        workspace_engine='minimax_frames',video_extensions=1,timeline=timeline,pixels_per_second=100,
        ruler=SimpleNamespace(tile_times=[0,1,2],x_at=lambda seconds:seconds*200-offset[0]),
        extension_transition=lambda _:dict(blend='linear_blend',overlap=22/24,playback_frames=11),
        extension_brackets=SimpleNamespace(update=lambda:None))
    MainWindow.position_extension_boxes(owner)
    assert box.x()==108 and box.width()==round(22/24*200)
    offset[0]=47
    MainWindow.position_extension_boxes(owner,scrolling=True)
    assert box.x()==61 and box.width()==round(22/24*200)
    viewport.close()


def test_align_keyframes_and_reference_groups_updates_both_blend_windows(tmp_path):
    from ltx_prompt_director.network_render import NetworkRenderController
    rng=np.random.default_rng(345)
    source=rng.integers(20,230,(60,36,64,3),dtype=np.uint8)
    following=np.concatenate((source[-11:],
                              rng.integers(20,230,(49,36,64,3),dtype=np.uint8)))
    a=tmp_path/'source.mkv';b=tmp_path/'next.mkv';movie(a,source);movie(b,following)
    start=tmp_path/'start.png';end=tmp_path/'end.png'
    Image.fromarray(source[0]).save(start);Image.fromarray(source[-1]).save(end)
    with patch.object(NetworkRenderController,'start'),window(tmp_path) as w:
        for mode in ('minimax_frames','minimax_references'):
            w.set_project_type(mode)
            w.requested_length.setValue(2.5)
            w.segments=[Segment('Start',str(start),'','image','start','Start wording',.5,render_group=0),
                Segment('Text','','','text','text','Keep original segment',1.5,render_group=0),
                Segment('End',str(end),'','image','end','End wording',.5,render_group=0),
                Segment('Next','','','text','text','Next wording',2.5,render_group=1),
                Segment('Unselected','','','text','text','Unselected wording',2.5,render_group=2)]
            w.render_group_options={str(i):dict(requestedLength=2.5,blendLength=22/24,
                clip=dict(path=str(path),duration=2.5,trim_start=0,media_duration_frames=60,mediaDigest=str(i)))
                for i,path in enumerate((a,b,a))}
            w.refresh_timeline();w.resize(1500,950);w.show();APP.processEvents();w.autofit_timeline();APP.processEvents()
            authored=[(s.id,s.kind,s.role,s.media_path,s.prompt,s.duration) for s in w.segments]
            other=copy.deepcopy(w.render_group_options['2']['clip'])
            brackets=w.extension_brackets
            spans=brackets.spans()
            QTest.mouseClick(brackets,Qt.MouseButton.LeftButton,pos=QPoint(round((spans[0][1]+spans[0][2])/2),10))
            spans=brackets.spans()
            QTest.mouseClick(brackets,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,
                             QPoint(round((spans[1][1]+spans[1][2])/2),10))
            assert alignment_inputs(w)['pairs']==[0],mode
            w.studio.align_button.click()
            deadline=time.monotonic()+10
            while w.studio.aligning and time.monotonic()<deadline:
                APP.processEvents();time.sleep(.01)
            assert not w.studio.aligning
            join=w.extension_transition(1)
            assert (join.get('source_end_frame'),join.get('playback_frames'))==(60,11),(mode,w.statusBar().currentMessage())
            assert w.render_group_options['1']['clip']['trim_start']==0
            assert w.render_group_options['2']['clip']==other
            assert [(s.id,s.kind,s.role,s.media_path,s.prompt,s.duration) for s in w.segments]==authored
            box=w._extension_boxes[1]
            assert box.diagram.reference_counts==(11,11)
            assert round(box.duration_editor.value()*24)==22
            assert playback_overlap(join)==11/24
            row=next(i for i,s in enumerate(w.segments) if s.render_group==1)
            assert box.x()<w.timeline.visualItemRect(w.timeline.item(row)).left()<box.x()+box.width()
            assert 'source [49, 60)' in box.diagram.toolTip()
            assert 'destination [0, 11)' in box.diagram.toolTip()
            for blend in ('linear_blend','cut','perceptual_crossfade'):
                box.mode.setCurrentIndex(box.mode.findData(blend));APP.processEvents()
                assert w.extension_transition(1)['source_end_frame']==60
                assert box.diagram.reference_counts==((0,0) if blend=='cut' else (11,11))
            assert round(w.extension_transition(1)['overlap']*24)==22
            assert round(playback_overlap(w.extension_transition(1))*24)==11
            # The playback/export plan uses those same two source-frame ranges.
            plan=make_plan(w.grouped_sequence.shots,w.shot_sequence_settings)
            blends=[frame for part in plan.parts for frame in part.frames if frame[0]=='blend'][:11]
            assert [frame[-2][-1] for frame in blends]==list(range(49,60))
            assert [frame[-1][-1] for frame in blends]==list(range(0,11))
            saved=w.project_payload(False);w.load_project_payload(copy.deepcopy(saved));APP.processEvents()
            assert w.extension_transition(1)['playback_frames']==11
            w.set_project_type('shot_sequence');APP.processEvents()
            assert round(w.shot_sequence_panel.shots.clips[1]['overlap']*24)==11
            w.set_project_type(mode);APP.processEvents()
            assert w.extension_transition(1)['playback_frames']==11
            assert w._extension_boxes[1].diagram.reference_counts==(11,11)
