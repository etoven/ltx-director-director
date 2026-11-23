"""Reference-led timeline appearance with current widgets and behavior intact."""
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QSettings,Qt,QPoint
from PySide6.QtGui import QImage,QColor
from PySide6.QtWidgets import QApplication,QLabel
from PySide6.QtTest import QTest
from ltx_prompt_director.ui import MainWindow
from ltx_prompt_director.models import Segment
from ltx_prompt_director.grouped_sequence import GroupedSequence
APP=QApplication.instance() or QApplication([])


def test_reference_look_preserves_current_timeline_controls(tmp_path):
    settings=QSettings(str(tmp_path/'settings.ini'),QSettings.Format.IniFormat)
    with patch('ltx_prompt_director.ui.QSettings',return_value=settings),patch.object(MainWindow,'restore_startup_workspace'),patch.object(GroupedSequence,'changed'):
        w=MainWindow();w._close_saves_queued=True
        try:
            w.set_project_type('minimax_references')
            text='Continue the same shot without a cut or change of viewpoint. Keep the established composition and lighting. '
            w.segments=[Segment('First','','','text','text',text*4,15,render_group=0),Segment('Second','','','text','text','Enter text prompt…',15,render_group=1)]
            w.video_extensions=1;w.requested_length.setValue(15)
            w.render_group_options={str(g):dict(requestedLength=15,context=w.capture_render_group()) for g in (0,1)}
            w.refresh_timeline();w.resize(1500,1250);w.show();w.resizeDocks([w.timeline_dock],[1000],Qt.Orientation.Vertical)
            w.timeline_scale.setValue(24)
            for _ in range(8):APP.processEvents()
            sections=w.timeline_sections
            QTest.qWait(50)
            card=w.timeline.itemWidget(w.timeline.item(0));body=card.content.layout()
            assert body.itemAt(1).widget() is card.preview
            badge=card.content.findChild(QLabel,'mediaBadge')
            assert badge and badge.y()<card.preview.y()
            assert card.preview.x()<12 and card.preview.width()>card.width()*.75
            assert not getattr(card,'studio_ready',False)
            assert w.main_track_label.isVisible()
            assert abs(w.ruler.mapTo(w.editor_root,QPoint(0,0)).x()-w.timeline.viewport().mapTo(w.editor_root,QPoint(0,0)).x())<=2
            assert abs(w.extension_brackets.mapTo(w.editor_root,QPoint(0,0)).x()-w.timeline.viewport().mapTo(w.editor_root,QPoint(0,0)).x())<=2
            assert w.studio.transport.isVisible() and w.studio_snap.isVisible()
            assert w.timeline_cache_coverage.isVisible() and w.timeline_bottom_scroll.isVisible()
            assert not w.audio_panel.play.isVisible() and not w.audio_panel.time.isVisible()
            assert w.studio.transport.isAncestorOf(w.project_preview_panel.play)
            assert w.audio_panel.enabled.text()=='Conditioning audio' and w.audio_panel.edit_controls.isHidden()
            assert w.audio_panel.canvas.TOP==0
            from PySide6.QtWidgets import QComboBox
            assert w.audio_panel.findChild(QComboBox, 'studioFilter').count() == 4
            assert w.timeline.findChildren(__import__('PySide6.QtWidgets',fromlist=['QWidget']).QWidget,'extensionBlendDiagram')
            w.timeline_cache_coverage.set_coverage([(0,12,True),(12,29.08,False)])
            assert w.studio.dialogue.parentWidget() is sections.tracks
            assert w.audio_panel.scroll.y() == w.studio.dialogue.y() + w.studio.dialogue.height()
            assert [item.prompt for item in w.segments]==[text*4,'Enter text prompt…']
            w.timeline_dock.widget().grab().save(str(tmp_path/'reference-timeline.png'))
            w.set_project_type('minimax_frames');APP.processEvents()
            assert not w.studio.audio_options.isVisible() and w.studio.dialogue.isVisible()
            assert w.timeline_shell.y() == 0
            assert w.studio.dialogue.y() == w.timeline_shell.height()
            assert w.timeline_sections.empty_lane_space.height() > 0
            w.timeline_dock.widget().grab().save(str(tmp_path/'reference-keyframes.png'))
        finally:
            w.grouped_sequence.timer.stop();w.shot_sequence_panel.deactivate();w.render_queue.shutdown();w.close()


def test_group_length_resizes_authoring_cards_at_fixed_zoom(tmp_path):
    settings = QSettings(str(tmp_path/'group-length.ini'), QSettings.Format.IniFormat)
    with (patch('ltx_prompt_director.ui.QSettings', return_value=settings),
          patch.object(MainWindow, 'restore_startup_workspace'), patch.object(GroupedSequence, 'changed')):
        w = MainWindow()
        w._close_saves_queued = True
        try:
            w.resize(1250, 800)
            w.show()
            for mode in ('minimax_references', 'minimax_frames'):
                w.set_project_type(mode)
                w.requested_length.setValue(0)
                w._active_render_group = 0
                w.render_group_options = {}
                w.segments = [Segment('First', '', '', 'text', 'text', 'First group.', 4, subtitle='Keep this cue.')]
                w.refresh_timeline()
                w.requested_length.setValue(6)
                assert w.segments[0].duration == 6
                w.add_video_extension()
                assert len(w.segments) == 2
                original_clip = {'path': 'existing-render.mp4', 'duration': 6, 'trim_start': 0}
                w.render_group_options['1']['clip'] = original_clip.copy()
                w.autofit_timeline()
                APP.processEvents()
                scale = w.pixels_per_second
                spans_before = w.extension_brackets.spans()
                w.requested_length.setValue(11)
                spans_after = w.extension_brackets.spans()
                assert w.pixels_per_second == scale
                assert not w.timeline_fit_mode
                assert spans_after[0] == spans_before[0]
                assert spans_after[1][2] > spans_before[1][2]
                assert w.segments[0].subtitle == 'Keep this cue.'
                assert w.segments[1].duration == 11
                assert w.render_group_options['1']['clip'] == original_clip
                assert w.grouped_sequence.project_shots()[1].duration == 11
                w.requested_length.setValue(8)
                assert w.extension_brackets.spans()[1][2] < spans_after[1][2]
                assert w.project_payload(False)['renderGroupOptions']['1']['requestedLength'] == 8
                # An individual edit updates its group without retiming adjacent clips.
                w.add_text_segment()
                peer = w.segments[1]
                original_peer_length = peer.duration
                first_span = w.extension_brackets.spans()[0]
                w.render_group_options['1'].pop('timelineLengthEdited', None)
                w.duration_spin.setValue(4)
                assert w.segments[2].duration == 4 and peer.duration == original_peer_length
                assert w.requested_length.value() == original_peer_length + 4
                assert w.render_group_duration(1) == original_peer_length + 4
                _, left, right = w.extension_brackets.spans()[0]
                assert right - left == first_span[2] - first_span[1]
                assert w.grouped_sequence.project_shots()[1].duration == original_peer_length + 4
                assert w.render_group_options['1']['clip'] == original_clip

                w.begin_timeline_edge_drag(w.segments[2].id)
                w.resize_timeline_edge(w.segments[2].id, 5)
                w.finish_resize(w.segments[2].id)
                assert w.render_group_duration(1) == original_peer_length + 5
                assert w.requested_length.value() == original_peer_length + 5
                payload = w.project_payload(False)
                w.load_project_payload(payload)
                assert w.render_group_duration(1) == original_peer_length + 5
                assert w.segments[1].duration == original_peer_length
        finally:
            w.grouped_sequence.timer.stop()
            w.shot_sequence_panel.deactivate()
            w.render_queue.shutdown()
            w.close()


def test_project_drop_inserts_one_group_at_middle_boundary_and_opens_at_top(tmp_path):
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
    from ltx_prompt_director.project_archive import save_project_archive
    import time

    source = tmp_path / 'source.LTXD'
    clips = [
        Segment('Source A', '', '', 'text', 'text', 'First source prompt.', 2, render_group=0),
        Segment('Source B', '', '', 'text', 'text', 'Second source prompt.', 3, render_group=1),
        Segment('Source C', '', '', 'text', 'text', 'Third source prompt.', 4, render_group=1),
    ]
    save_project_archive(source, {'app': 'ltx-director-director',
                                  'frames': [clip.to_dict() for clip in clips]}, clips)
    settings = QSettings(str(tmp_path / 'drop.ini'), QSettings.Format.IniFormat)
    with (patch('ltx_prompt_director.ui.QSettings', return_value=settings),
          patch.object(MainWindow, 'restore_startup_workspace'), patch.object(GroupedSequence, 'changed')):
        window = MainWindow()
    window._close_saves_queued = True
    try:
        window.set_project_type('minimax_frames')
        window.segments = [
            Segment('Keep A', '', '', 'text', 'text', 'Keep A.', 2, render_group=0),
            Segment('Keep B', '', '', 'text', 'text', 'Keep B.', 2, render_group=0),
            Segment('Keep C', '', '', 'text', 'text', 'Keep C.', 3, render_group=1),
        ]
        existing = [clip.to_dict() for clip in window.segments]
        window.refresh_timeline()
        window.resize(1200, 760)
        window.show()
        window.timeline_dock.raise_()
        APP.processEvents()
        window.autofit_timeline()
        APP.processEvents()

        area = window.timeline_dock.widget()
        timeline = window.timeline
        boundary_x = timeline.visualItemRect(timeline.item(2)).left()
        boundary = timeline.viewport().mapTo(area, QPoint(boundary_x, 10))
        below_cards = window.studio.dialogue.mapTo(area, QPoint(0, 10)).y()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source))])
        args = (Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)

        def drag_to(point, expected_index):
            enter = QDragEnterEvent(point, *args)
            APP.sendEvent(area, enter)
            assert enter.isAccepted()
            move = QDragMoveEvent(point, *args)
            APP.sendEvent(area, move)
            assert move.isAccepted()
            opens = expected_index == -1
            assert window.studio.project_open_zone.isVisible() == opens
            assert window.studio.project_drop_line.isVisible() != opens
            if not opens:
                line = window.studio.project_drop_line.geometry()
                expected_x = timeline.viewport().mapTo(area, QPoint(timeline.drop_indicator_x(expected_index), 0)).x()
                assert abs(line.center().x() - expected_x) <= 1
            drop = QDropEvent(QPointF(point), *args)
            APP.sendEvent(area, drop)
            assert drop.isAccepted()
            assert window.studio.project_drop_line.isHidden() and window.studio.project_open_zone.isHidden()

        with patch.object(window, 'open_project') as opened:
            drag_to(QPoint(boundary.x(), below_cards), 2)
            opened.assert_not_called()
            deadline = time.monotonic() + 8
            while len(window.segments) != 6 and time.monotonic() < deadline:
                APP.processEvents()
                time.sleep(.01)
            assert [clip.name for clip in window.segments] == [
                'Keep A', 'Keep B', 'Source A', 'Source B', 'Source C', 'Keep C']
            assert [clip.render_group for clip in window.segments] == [0, 0, 2, 2, 2, 1]
            assert [clip.to_dict() for clip in (window.segments[0], window.segments[1], window.segments[-1])] == existing
            assert [clip.prompt for clip in window.segments[2:5]] == [clip.prompt for clip in clips]
            assert window.render_group_duration(2) == 9

            top_edge = window.extension_brackets.mapTo(area, QPoint(0, 6)).y()
            drag_to(QPoint(boundary.x(), top_edge), -1)
            opened.assert_called_once_with(path=str(source))
            assert len(window.segments) == 6
    finally:
        window.queue_store.frozen = True
        window.grouped_sequence.timer.stop()
        window.render_queue.shutdown()
        window.close()
