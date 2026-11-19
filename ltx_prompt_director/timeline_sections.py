"""Top-aligned NLA lanes with one visible time navigation surface."""
from PySide6.QtCore import QObject, QEvent, QPoint, Qt, QTimer
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget


class TimelineSections(QObject):
    def __init__(self, owner, outer, workspace, stack, layout):
        super().__init__(owner)
        self.owner = owner
        self.outer = outer
        self.frame = workspace
        self.layout = layout
        self.parking = QWidget(owner)
        self.parking.hide()

        owner.timeline_shell.layout().removeWidget(owner.timeline_height_handle)
        outer.removeWidget(owner.conditioning_height_handle)
        for handle in (owner.timeline_height_handle, owner.conditioning_height_handle):
            handle.setParent(self.parking)
            handle.hide()

        self.tracks = QWidget(stack)
        self.tracks.setObjectName('nlaLanes')
        self.tracks.setStyleSheet('#nlaLanes{background:#19262d;}')
        lanes = QVBoxLayout(self.tracks)
        lanes.setContentsMargins(0, 0, 0, 0)
        lanes.setSpacing(0)
        lanes.setAlignment(Qt.AlignmentFlag.AlignTop)
        audio = owner.audio_panel
        for widget in (owner.timeline_shell, owner.studio.dialogue, audio.scroll):
            lanes.addWidget(widget)
        audio.handle.hide()
        audio.collapse.hide()
        audio.body.setMinimumHeight(0)
        audio.body.setMaximumHeight(16777215)
        audio.body.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        audio.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.viewport = QScrollArea(stack)
        self.viewport.setObjectName('promptNlaViewport')
        self.viewport.setFrameShape(QFrame.Shape.NoFrame)
        self.viewport.setWidgetResizable(True)
        self.viewport.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport.setWidget(self.tracks)
        self.viewport.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
        self.viewport.setMinimumHeight(80)
        layout.addWidget(self.viewport)
        for widget in (owner.timeline_cache_coverage, owner.timeline_bottom_scroll,
                       audio, owner.sequence_options_scroll, owner.conditioning_guide):
            layout.addWidget(widget)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        outer.setAlignment(Qt.AlignmentFlag.AlignTop)
        workspace.setObjectName('timelineSharedPanel')
        workspace.layout().setAlignment(Qt.AlignmentFlag.AlignTop)
        workspace.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        owner.timeline.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        owner.timeline_shell.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.brackets_layout = next(
            (item.layout() for index in range(owner.timeline_shell.layout().count())
             if (item := owner.timeline_shell.layout().itemAt(index)).layout() is not None
             and item.layout().indexOf(owner.extension_brackets) >= 0), None)

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.adapt)
        self.viewport.viewport().installEventFilter(self)
        owner.timeline.installEventFilter(self)
        self.update_metrics(owner.settings.value('ui_text_scale', 100, int) / 100)
        QTimer.singleShot(0, self.sync_workspace)

    def update_metrics(self, scale):
        owner = self.owner
        owner.timeline.setFixedHeight(round(148 * scale))
        owner.conditioning_guide.setFixedHeight(round(144 * scale))
        shots = owner.shot_sequence_panel.shots
        shots.TRACK = round(56 * scale)
        shots.AUDIO_TRACK = round(32 * scale)
        shots.resize_canvas()
        self.update_lane_geometry()

    def update_lane_geometry(self):
        audio = self.owner.audio_panel
        height = audio.lane_count * audio.canvas.ROW
        if audio.scroll.height() != height:
            audio.scroll.setFixedHeight(height)
        self.viewport.setMaximumHeight(self.tracks.sizeHint().height())

    def sync_workspace(self):
        owner = self.owner
        sequence = owner.workspace_engine == 'shot_sequence'
        audio = owner.audio_panel
        if sequence:
            owner.shot_sequence_panel.shots.attach_audio(audio)
            owner.shot_sequence_panel.audio_layout.addWidget(audio)
        else:
            owner.shot_sequence_panel.shots.detach_audio()
        audio.scroll.setVisible(not sequence and owner.workspace_engine != 'minimax_frames')
        audio.body.show()
        audio.setVisible(owner.workspace_engine != 'minimax_frames')
        self.frame.setVisible(not sequence and not owner.prompt_only_workspace)
        for index, widget in enumerate((owner.timeline_cache_coverage, owner.timeline_bottom_scroll), 1):
            if sequence:
                footer = owner.shot_sequence_panel.lane_footer
                if footer.indexOf(widget) < 0:
                    footer.addWidget(widget)
            elif self.layout.indexOf(widget) < 0:
                self.layout.insertWidget(self.layout.indexOf(self.viewport) + index, widget)
            widget.show()
        if not sequence and self.layout.indexOf(audio) != self.layout.indexOf(owner.timeline_bottom_scroll) + 1:
            self.layout.removeWidget(audio)
            self.layout.insertWidget(self.layout.indexOf(owner.timeline_bottom_scroll) + 1, audio)
        self.update_lane_geometry()
        self.timer.start()

    def eventFilter(self, widget, event):
        if event.type() == QEvent.Type.Resize:
            self.timer.start()
        return False

    def adapt(self):
        owner = self.owner
        if self.frame.isHidden():
            return
        origin = owner.timeline.viewport().mapTo(owner.editor_root, QPoint()).x()
        ruler_origin = owner.ruler_spacer.mapTo(owner.editor_root, QPoint()).x()
        owner.ruler_spacer.setFixedWidth(max(0, origin - ruler_origin))
        if self.brackets_layout is not None:
            self.brackets_layout.setContentsMargins(owner.main_track_label.width(), 0, 0, 0)
        owner.timeline_height = owner.timeline.height()
        owner.conditioning_height = 0 if owner.conditioning_guide.isHidden() else owner.conditioning_guide.height()
        owner.studio.update_playhead()
        owner.update_timeline_layout()
