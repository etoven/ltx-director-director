import copy
import time
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from ltx_prompt_director.models import Segment
from ltx_prompt_director.timeline_alignment import alignment_inputs
from test_video_extension_ui import window, APP
from test_timeline_join_tools import movie


def test_actual_strip_body_moves_overlap_and_alignment_only_changes_selected_clips(tmp_path):
    from ltx_prompt_director.network_render import NetworkRenderController
    rng=np.random.default_rng(212)
    source=rng.integers(20,230,(60,36,64,3),dtype=np.uint8)
    head=np.concatenate((source[-11:],rng.integers(20,230,(49,36,64,3),dtype=np.uint8)))
    a=tmp_path/'source.mkv';b=tmp_path/'next.mkv';movie(a,source);movie(b,head)
    with patch.object(NetworkRenderController,'start'),window(tmp_path) as w:
        w.set_project_type('shot_sequence')
        w.segments=[Segment(str(i),str(path),'','video','start',f'Keep {i}',2.5,
                            render_group=i,media_duration_frames=60,trim_start=0,shot_trimmed=True)
                    for i,path in enumerate((a,b,b))]
        w.refresh_timeline();w.resize(1500,950);w.show();APP.processEvents()
        t=w.shot_sequence_panel.shots;t._fit=False;t.scale=100;t.resize_canvas();APP.processEvents()
        w.studio_snap.setChecked(True);w.settings.setValue('timeline_snap_frames',4)
        before=t.clips[1]['start'];order=[s.id for s in w.segments]
        rectangle=t.clip_rect(1,False);point=QPoint(round(rectangle.left()+60),round(rectangle.top()+35))
        QTest.mousePress(t.canvas,Qt.MouseButton.LeftButton,pos=point)
        QTest.mouseMove(t.canvas,point-QPoint(20,0))
        assert t.clips[1]['start']<before
        assert round(t.clips[1]['start']*24)%4==0
        moving=t.clips[1]['start']
        QTest.mouseRelease(t.canvas,Qt.MouseButton.LeftButton,pos=point-QPoint(20,0));APP.processEvents()
        assert t.clips[1]['start']==moving
        assert [s.id for s in w.segments]==order
        assert [s.duration for s in w.segments]==[2.5]*3
        assert [s.prompt for s in w.segments]==['Keep 0','Keep 1','Keep 2']

        # The title header retains reorder behavior instead of sliding.
        rect=t.clip_rect(1,False);point=QPoint(round(rect.center().x()),round(rect.top()+8))
        destination=QPoint(round(t.clips[-1]['end']*t.scale+t.LEFT+20),point.y())
        QTest.mousePress(t.canvas,Qt.MouseButton.LeftButton,pos=point)
        QTest.mouseMove(t.canvas,destination)
        QTest.mouseRelease(t.canvas,Qt.MouseButton.LeftButton,pos=destination);APP.processEvents()
        assert [s.id for s in w.segments]==[order[0],order[2],order[1]]
        t.reorder([2],1);APP.processEvents()
        w.shot_sequence_settings['shot_transitions']={}
        w.shot_sequence_panel.refresh();APP.processEvents()

        t.items.clearSelection()
        unchanged=[s.to_dict() for s in w.segments]
        w.studio.align_button.click()
        assert [s.to_dict() for s in w.segments]==unchanged
        assert not getattr(w.studio,'aligning',False)
        t.item(0).setSelected(True);t.item(2).setSelected(True)
        assert alignment_inputs(w)['pairs']==[]
        t.items.clearSelection();t.item(0).setSelected(True);t.item(1).setSelected(True)
        assert alignment_inputs(w)['pairs']==[0]
        unselected=copy.deepcopy(w.segments[2].to_dict())
        w.studio.align_button.click()
        deadline=time.monotonic()+10
        while w.studio.aligning and time.monotonic()<deadline:
            APP.processEvents();time.sleep(.01)
        assert not w.studio.aligning
        assert round(w.segments[0].duration*24)==60,w.statusBar().currentMessage()
        assert round(t.clips[1]['start']*24)==49
        assert round(t.clips[1]['overlap']*24)==11
        assert w.segments[2].to_dict()==unselected
        saved=w.project_payload(False);w.load_project_payload(copy.deepcopy(saved));APP.processEvents()
        assert round(w.shot_sequence_panel.shots.clips[1]['start']*24)==49
