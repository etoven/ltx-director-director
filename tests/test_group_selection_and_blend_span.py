import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest

from ltx_prompt_director.models import Segment
from ltx_prompt_director.shot_preview_cache import make_plan
from test_video_extension_ui import window,APP
from test_timeline_join_tools import movie


def test_ctrl_click_toggles_a_group_when_only_one_of_its_roles_is_selected():
    from types import SimpleNamespace
    from PySide6.QtWidgets import QListWidget,QListWidgetItem
    from ltx_prompt_director.ui import MainWindow
    timeline=QListWidget();timeline.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
    segments=[Segment('A','','',render_group=0),Segment('B','','',render_group=0),Segment('C','','',render_group=1)]
    for segment in segments:
        item=QListWidgetItem(segment.name);item.setData(Qt.ItemDataRole.UserRole,segment.id);timeline.addItem(item)
    owner=SimpleNamespace(timeline=timeline,segments=segments,update_timeline_selection_style=lambda _:None)
    timeline.setCurrentRow(0)
    MainWindow.select_timeline_group(owner,0,Qt.KeyboardModifier.ControlModifier)
    assert not timeline.selectedItems()
    MainWindow.select_timeline_group(owner,0,Qt.KeyboardModifier.ControlModifier)
    assert {item.data(Qt.ItemDataRole.UserRole) for item in timeline.selectedItems()}=={s.id for s in segments[:2]}
    MainWindow.select_timeline_group(owner,1)
    assert [item.data(Qt.ItemDataRole.UserRole) for item in timeline.selectedItems()]==[segments[2].id]
    timeline.close()


def test_alignment_preserves_trim_bounds_and_both_side_blend_budget():
    from types import SimpleNamespace
    from PySide6.QtWidgets import QListWidget
    from ltx_prompt_director.timeline_alignment import apply_matches
    timeline=QListWidget()
    owner=SimpleNamespace(timeline=timeline,render_group_options={
        str(i):{'clip':dict(path=str(i),duration=2.5,trim_start=0,media_duration_frames=60)} for i in (0,1)},
        timeline_preview=SimpleNamespace(cancel=lambda:None),
        grouped_sequence=SimpleNamespace(timeline_active=False,refresh=lambda:None),
        refresh_timeline=lambda _:None,mark_dirty=lambda:None,update_timeline_selection_style=lambda _:None,
        position_extension_boxes=lambda:None,refresh_extension_boxes=lambda:None,
        shot_sequence_panel=SimpleNamespace(refresh=lambda:None),update_summary=lambda:None,shot_sequence_settings={})
    clips=[dict(key=i,trim_start=0,frames=60,stamp=[str(i)]) for i in (0,1)]
    inputs=dict(sequence=False,clips=clips,joins=[dict(overlap=22/24,side='source',blend='linear_blend')])
    matches=[dict(index=0,frames=6,source_end_frame=46,destination_start_frame=3)]
    with patch('ltx_prompt_director.timeline_alignment.alignment_inputs',return_value=inputs):
        assert apply_matches(owner,inputs,matches)
    source=owner.render_group_options['0']['clip'];dest=owner.render_group_options['1']['clip']
    assert source['duration']==2.5 and source['trim_start']==0
    assert source['media_duration_frames']==60
    assert dest['trim_start']==0 and dest['duration']==2.5
    assert owner.render_group_options['1']['blendLength']==12/24
    assert owner.render_group_options['1']['playbackAlignment']['frames']==6
    owner.segments=[Segment(str(i),str(i),'','video',duration=2.5,trim_start=0) for i in (0,1)]
    for clip,segment in zip(clips,owner.segments):clip['key']=segment.id
    inputs['sequence']=True
    with patch('ltx_prompt_director.timeline_alignment.alignment_inputs',return_value=inputs):
        assert apply_matches(owner,inputs,matches)
    transition=owner.shot_sequence_settings['shot_transitions'][owner.segments[0].id]
    assert transition['overlap']==12/24 and transition['playback_frames']==6
    assert owner.segments[0].duration==2.5 and owner.segments[1].trim_start==0
    timeline.close()


def test_group_selection_two_sided_blend_and_resize_scroll(tmp_path):
    from ltx_prompt_director.network_render import NetworkRenderController
    rng=np.random.default_rng(329)
    source=rng.integers(20,230,(60,36,64,3),dtype=np.uint8)
    following=np.concatenate((source[-6:],
                              rng.integers(20,230,(54,36,64,3),dtype=np.uint8)))
    a=tmp_path/'a.mkv';b=tmp_path/'b.mkv';movie(a,source);movie(b,following)
    with patch.object(NetworkRenderController,'start'),window(tmp_path) as w:
        w.set_project_type('minimax_frames');w.requested_length.setValue(2.5)
        w.segments=[Segment(str(i),'','','text','text',f'Prompt {i}',2.5,render_group=i) for i in range(3)]
        w.render_group_options={str(i):dict(requestedLength=2.5,blendLength=22/24,
            clip=dict(path=str(path),duration=2.5,trim_start=0,media_duration_frames=60,mediaDigest=str(i)))
            for i,path in enumerate((a,b,a))}
        w.refresh_timeline();w.resize(1500,950);w.show();APP.processEvents();w.autofit_timeline();APP.processEvents()
        def header(group,modifiers=Qt.KeyboardModifier.NoModifier):
            _,left,right=next(span for span in w.extension_brackets.spans() if span[0]==group)
            QTest.mouseClick(w.extension_brackets,Qt.MouseButton.LeftButton,modifiers,QPoint(round((left+right)/2),10))
            APP.processEvents()
        def selected(expected):
            assert w.timeline_selected_groups()==set(expected)
            for row,segment in enumerate(w.segments):
                assert bool(w.timeline.itemWidget(w.timeline.item(row)).property('selected'))==(segment.render_group in expected)
        header(0);header(2,Qt.KeyboardModifier.ControlModifier);selected({0,2})
        header(1);selected({1})
        header(0,Qt.KeyboardModifier.ControlModifier);selected({0,1})
        header(0,Qt.KeyboardModifier.ControlModifier);selected({1})
        # Ctrl-clicking a strip body uses the same group selection model.
        rect=w.timeline.visualItemRect(w.timeline.item(0))
        QTest.mouseClick(w.timeline.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,rect.center())
        selected({0,1})
        w.studio.align_button.click();deadline=time.monotonic()+10
        while w.studio.aligning and time.monotonic()<deadline:APP.processEvents();time.sleep(.01)
        assert not w.studio.aligning
        selected({0,1})
        join=w.extension_transition(1)
        assert join['playback_frames']==6 and join['source_end_frame']==60,w.statusBar().currentMessage()
        assert w.render_group_options['1']['clip']['trim_start']==0
        w.timeline_units.setCurrentIndex(w.timeline_units.findData('frames'))
        w.timeline_scale.setValue(200);APP.processEvents()
        box=w._extension_boxes[1]
        assert box.duration_editor.value()==12
        assert box.diagram.reference_counts==(6,6)
        seam=w.timeline.visualItemRect(w.timeline.item(1)).left()
        assert box.x()<seam<box.x()+box.width()
        assert 'source [54, 60)' in box.diagram.toolTip() and 'destination [0, 6)' in box.diagram.toolTip()
        for mode in ('linear_blend','perceptual_crossfade'):
            box.mode.setCurrentIndex(box.mode.findData(mode));APP.processEvents()
            assert w.extension_transition(1)['playback_frames']==6
            assert box.duration_editor.value()==12
        plan=make_plan(w.grouped_sequence.shots,w.shot_sequence_settings)
        blends=[frame for part in plan.parts for frame in part.frames if frame[0]=='blend'][:6]
        assert [frame[-2][-1] for frame in blends]==list(range(54,60))
        assert [frame[-1][-1] for frame in blends]==list(range(0,6))
        artifacts=Path('/tmp/director-nla-a329');artifacts.mkdir(exist_ok=True)
        w.extension_brackets.grab().save(str(artifacts/'selection.png'))
        box.grab().save(str(artifacts/'blend.png'))

        # Resize a group whose first tile is offscreen: selecting it must not
        # scroll that first tile into view, on press or throughout the gesture.
        w._loading=True;w.grouped_sequence.data={};w._active_render_group=0
        w.segments=[Segment(str(i),'','','text','text',f'Long {i}',15,render_group=i) for i in range(3)]
        w.render_group_options={str(i):dict(requestedLength=15) for i in range(3)}
        w.requested_length.setValue(15);w._loading=False;w.refresh_timeline()
        w.timeline_scale.setValue(100);APP.processEvents()
        bar=w.timeline.horizontalScrollBar();span=w.extension_brackets.spans()[1]
        bar.setValue(round(span[2]-w.timeline.viewport().width()/2));APP.processEvents()
        offset=bar.value();assert offset>100
        _,left,right=w.extension_brackets.spans()[1]
        point=QPoint(round(right-3),10)
        QTest.mousePress(w.extension_brackets,Qt.MouseButton.LeftButton,pos=point);APP.processEvents()
        assert bar.value()==offset
        QTest.mouseMove(w.extension_brackets,point-QPoint(24,0));APP.processEvents()
        assert bar.value()==offset
        QTest.mouseRelease(w.extension_brackets,Qt.MouseButton.LeftButton,pos=point-QPoint(24,0));APP.processEvents()
        assert bar.value()==offset
        assert w.render_group_duration(1)<15
