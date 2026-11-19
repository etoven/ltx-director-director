from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QSplitter

from ltx_prompt_director.models import Segment
from ltx_prompt_director.workspaces import FACTORY_IDS
from test_video_extension_ui import APP, window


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
            director.segments = [Segment('Opening', '', '', 'text', 'text', 'Hold at the ridge.', 4)]
            director.refresh_timeline(0)
            APP.processEvents()
            assert not sections.frame.findChildren(QSplitter)
            assert director.timeline_height_handle.isHidden()
            assert audio.handle.isHidden() and audio.play.isHidden()
            preview = director.project_preview_panel
            assert studio.transport.isAncestorOf(preview.play)
            assert studio.transport.isAncestorOf(preview.stop)
            assert preview.seek.isHidden()
            assert preview.isAncestorOf(preview.export)
            assert preview.isAncestorOf(preview.fullscreen)
            if mode == 'shot_sequence':
                assert audio.canvas.parentWidget() is shots.canvas
                assert audio.canvas.y() == shots.source_lanes_height
                assert director.ruler.isHidden() and director.ruler_spacer.isHidden()
                assert director.shot_sequence_panel.preview is director.project_preview_panel
            elif director.prompt_only_workspace:
                assert director.timeline_dock.isHidden()
            else:
                assert studio.dialogue.parentWidget() is sections.tracks
                assert audio.scroll.parentWidget() is sections.tracks
                assert studio.dialogue.y() == director.timeline_shell.height()
                assert not director.ruler.isHidden()
                if not audio.scroll.isHidden():
                    assert audio.scroll.y() == studio.dialogue.y() + studio.dialogue.height()
                    origin = director.timeline.viewport().mapTo(director.editor_root, QPoint()).x()
                    audio_origin = audio.scroll.viewport().mapTo(director.editor_root, QPoint()).x()
                    assert abs(origin - audio_origin - audio.left) <= 1
