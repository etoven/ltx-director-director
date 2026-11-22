from PySide6.QtCore import QPoint, QPointF, QRect, QEvent, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QSplitter

from ltx_prompt_director.models import Segment
from ltx_prompt_director.workspaces import FACTORY_IDS
from test_video_extension_ui import APP, window


def ctrl_wheel(widget):
    point = widget.rect().center()
    event = QWheelEvent(QPointF(point), QPointF(widget.mapToGlobal(point)),
                        QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
    APP.sendEvent(widget, event)


def middle_drag(widget):
    start = widget.rect().center()
    end = start - QPoint(100, 0)
    middle = Qt.MouseButton.MiddleButton
    for kind, point, button, buttons in (
        (QEvent.Type.MouseButtonPress, start, middle, middle),
        (QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton, middle),
        (QEvent.Type.MouseButtonRelease, end, middle, Qt.MouseButton.NoButton),
    ):
        event = QMouseEvent(kind, QPointF(point), QPointF(widget.mapToGlobal(point)),
                            button, buttons, Qt.KeyboardModifier.NoModifier)
        APP.sendEvent(widget, event)


def test_stock_modes_share_top_aligned_nla_without_inner_handles(tmp_path):
    with window(tmp_path) as director:
        director.resize(1280, 850)
        director.show()
        studio = director.studio
        sections = director.timeline_sections
        audio = director.audio_panel
        shots = director.shot_sequence_panel.shots
        for mode in sorted(FACTORY_IDS):
            director.set_project_type(mode)
            director.segments = [Segment('Opening', '', '', 'text', 'text', 'Hold at the ridge.', 45)]
            director.refresh_timeline(0)
            APP.processEvents()
            assert not sections.frame.findChildren(QSplitter)
            assert director.timeline_height_handle.isHidden()
            assert audio.handle.isHidden() and audio.play.isHidden()
            preview = director.project_preview_panel
            assert studio.transport.isAncestorOf(preview.play)
            assert studio.transport.isAncestorOf(preview.stop)
            assert preview.seek.isHidden()
            actions = (preview.choose, preview.export, preview.fullscreen)
            assert all(preview.preview_header.isAncestorOf(action) and not action.icon().isNull()
                       for action in actions)
            assert preview.preview_header.layout().itemAt(0).widget() is director.cast_preview.button
            timeline_actions = (studio.add, *studio.frame_buttons, preview.play, preview.stop,
                                director.studio_snap, director.timeline_fit_button, studio.tools,
                                studio.audio_options, studio.shot_options,
                                *director.shot_sequence_panel.navigation_buttons)
            for button in timeline_actions:
                assert button.size() == preview.play.size() and not button.icon().isNull(), (
                    mode, button.accessibleName(), button.toolTip(), button.size(), preview.play.size(),
                    button.icon().isNull(),
                )
            if mode == 'shot_sequence':
                assert audio.canvas.parentWidget() is shots.canvas
                assert audio.canvas.y() == shots.source_lanes_height
                assert director.ruler.isHidden() and director.ruler_spacer.isHidden()
                assert director.shot_sequence_panel.preview is director.project_preview_panel
                scale = shots.scale
                ctrl_wheel(shots.canvas)
                assert shots.scale > scale
            elif director.prompt_only_workspace:
                assert director.timeline_dock.isHidden()
            else:
                assert studio.dialogue.parentWidget() is sections.tracks
                assert audio.scroll.parentWidget() is sections.tracks
                assert studio.dialogue.y() == director.timeline_shell.height()
                assert not director.ruler.isHidden()
                director.timeline_scale.setValue(40)
                card = director.timeline.itemWidget(director.timeline.item(0))
                ctrl_wheel(card.preview)
                assert director.pixels_per_second > 40
                scale = director.pixels_per_second
                ctrl_wheel(sections.viewport.viewport())
                assert director.pixels_per_second > scale
                scroll = director.timeline.horizontalScrollBar()
                scroll.setValue(0)
                playhead = director.ruler.playhead
                middle_drag(card.preview)
                assert scroll.value() == 100 and director.ruler.playhead == playhead
                assert director.timeline_bottom_scroll.value() == scroll.value()
                scale = director.pixels_per_second
                ctrl_wheel(preview.title)
                assert director.pixels_per_second == scale
                if not audio.scroll.isHidden():
                    assert audio.scroll.y() == studio.dialogue.y() + studio.dialogue.height()
                    origin = director.timeline.viewport().mapTo(director.editor_root, QPoint()).x()
                    audio_origin = audio.scroll.viewport().mapTo(director.editor_root, QPoint()).x()
                    assert abs(origin - audio_origin - audio.left) <= 1

        director.project_preview_dock.show()
        director.project_preview_dock.raise_()
        log = director.local_video_log
        log.toggle.setChecked(True)
        APP.processEvents()
        assert director.preview_log_split.handle(1).isVisible()
        assert log.toggle.y() < log.output.y()
        assert log.output.geometry().bottom() == log.height() - 1
        assert log.isAncestorOf(log.copy_button)
        log.toggle.setChecked(False)
        APP.processEvents()
        assert not director.preview_log_split.handle(1).isEnabled()
        assert director.preview_log_split.handleWidth() == 0
        assert log.height() == log.minimumSizeHint().height()
        for rendering in (True, False):
            preview.set_rendering(rendering)
            assert all(action.isHidden() == rendering for action in actions)
            assert not director.cast_preview.button.isHidden()
            assert not preview.play.isHidden()

        director.set_project_type('minimax_references')
        director.timeline_dock.show()
        director.segment_prompt_dock.show()
        director.segment_prompt_dock.raise_()
        for scale in (80, 100, 150):
            director.set_ui_text_scale(scale)
            QTest.qWait(20)
            area = director.sequence_options_scroll.viewport()
            assert director.segment_prompt_dock.isAncestorOf(area)
            controls = director.sequence_controls
            for index in range(controls.count()):
                control = controls.itemAt(index).widget()
                if control is not None and control.isVisible():
                    assert area.rect().contains(QRect(control.mapTo(area, QPoint()), control.size()))
            assert director.requested_length.isVisible()
            visible = [controls.itemAt(index).widget() for index in range(controls.count())
                       if not controls.itemAt(index).isEmpty()]
            assert len({widget.y() for widget in visible}) == 1
            assert len({widget.height() for widget in visible}) == 1
            assert len({(button.width(), button.height()) for button in director.prompt_surface.segment_commands}) == 1
        studio.populate_tools_menu()
        has_guide = any(action.text() == 'Conditioning frames' for action in studio.tools_menu.actions())
        assert has_guide == (not director.conditioning_guide.isHidden())
