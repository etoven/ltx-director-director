"""Top-aligned NLA lanes with one visible time navigation surface."""
from PySide6.QtCore import QObject, QEvent, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from .studio_ui import paint_timeline_grid, paint_track_grip


class PromptTrackGrip(QWidget):
    def paintEvent(self, event):
        painter = QPainter(self)
        paint_track_grip(painter, self.width() // 2, self.height())


class TimelineGrid(QWidget):
    def __init__(self, owner, parent):
        super().__init__(parent)
        self.owner = owner
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

    def paintEvent(self, event):
        owner = self.owner
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor('#141e23'))
        gutter = owner.studio.dialogue.label_width()
        painter.fillRect(0, 0, gutter, self.height(), QColor('#142027'))
        origin = gutter - owner.timeline.horizontalScrollBar().value()
        bounds = QRectF(gutter, 0, self.width() - gutter, self.height())
        scale = owner.pixels_per_second
        paint_timeline_grid(painter, bounds, origin, scale)
        if owner.ruler.playhead is not None:
            x = self.mapFromGlobal(owner.ruler.mapToGlobal(QPoint(round(owner.ruler.x_at(owner.ruler.playhead)), 0))).x()
            if gutter <= x < self.width():
                painter.setPen(QColor('#f2c96b'))
                painter.drawLine(x, 0, x, self.height())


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
        self.heights = {}
        self.resize_start = None
        self.hover_grip = None
        self.workspace = None
        label = owner.main_track_label
        label_layout = QVBoxLayout(label)
        label_layout.setContentsMargins(0, 0, 4, 0)
        label_layout.addStretch()
        from .sequence_crop import track_button
        label_layout.setSpacing(0)
        owner.track_crop_button = track_button(owner, label)
        label_layout.addWidget(owner.track_crop_button, 0, Qt.AlignmentFlag.AlignRight)
        self.prompts_grip = PromptTrackGrip(label)
        self.prompts_grip.setCursor(Qt.CursorShape.SizeVerCursor)
        self.prompts_grip.setToolTip('Drag to change the Prompts track height')
        self.prompts_grip.setAccessibleName('Resize Prompts track')
        label_layout.addWidget(self.prompts_grip, 0, Qt.AlignmentFlag.AlignRight)

        self.tracks = QWidget(stack)
        self.tracks.setObjectName('nlaLanes')
        self.tracks.setStyleSheet('#nlaLanes{background:#19262d;}')
        lanes = QVBoxLayout(self.tracks)
        lanes.setContentsMargins(0, 0, 0, 0)
        lanes.setSpacing(0)
        audio = owner.audio_panel
        lanes.addWidget(owner.timeline_shell)
        lanes.addWidget(owner.studio.dialogue)
        lanes.addWidget(audio.scroll, 1)
        self.empty_lane_space = TimelineGrid(owner, self.tracks)
        lanes.addWidget(self.empty_lane_space, 1)
        audio.scroll.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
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
        self.viewport.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.viewport.setMinimumHeight(80)
        layout.addWidget(self.viewport, 1)
        layout.addWidget(owner.timeline_bottom_scroll)
        outer.insertWidget(2,owner.timeline_cache_coverage)
        workspace.setObjectName('timelineSharedPanel')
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
        self.scale = scale
        owner.main_track_label.setFixedWidth(round(216 * scale))
        self.prompts_grip.setFixedSize(round(22 * scale), round(10 * scale))
        owner.timeline.setFixedHeight(self.track_height('prompts', 148))
        owner.extension_brackets.track_scale = scale
        owner.extension_brackets.update_tracks()
        owner.conditioning_guide.setFixedHeight(round(144 * scale))
        owner.studio.dialogue.update_metrics(scale)
        shots = owner.shot_sequence_panel.shots
        for tool in (owner.track_crop_button, shots.crop_tool):
            tool.setFixedSize(round(26*scale),round(24*scale))
            tool.setIconSize(tool.size() * .74)
        shots.track_sections = self
        shots.LEFT = round(216 * scale)
        shots.TRACK = round(56 * scale)
        shots.AUDIO_TRACK = round(32 * scale)
        owner.audio_panel.canvas.ROW = round(32 * scale)
        shots.resize_canvas()
        owner.audio_panel.update_extent()
        self.update_lane_geometry()

    def track_height(self, key, default):
        return round(self.heights.get(key, default) * self.scale)

    def track_grip_at(self, widget, point):
        owner = self.owner
        if widget is self.prompts_grip:
            return 'prompts', 148
        dialogue = owner.studio.dialogue
        audio = owner.audio_panel.canvas
        shots = owner.shot_sequence_panel.shots
        if widget is dialogue and point.x() < dialogue.label_width():
            candidates = ((f'cue{lane}', 32, dialogue.lane_y(lane + 1)) for lane in range(2))
        elif widget is audio and point.x() - audio.panel.timeline_scroll.horizontalScrollBar().value() < audio.panel.left:
            candidates = ((f'audio{audio.lane_key(lane)}', 32, audio.lane_y(lane) + audio.lane_height(lane)) for lane in range(audio.panel.lane_count))
        elif widget is shots.canvas and point.x() - shots.horizontalScrollBar().value() < shots.LEFT:
            candidates = ((f'shot{lane}', 56 if lane < 2 else 32, shots.lane_y(lane + 1)) for lane in range(2))
        else:
            return None
        return next(((key, default) for key, default, bottom in candidates
                     if bottom - round(9 * self.scale) <= point.y() < bottom), None)

    def resize_track(self, widget, event):
        kind = event.type()
        if self.resize_start is not None:
            key, default, original, anchor = self.resize_start
            if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self.owner.settings.setValue('timeline/tracks/' + self.workspace, self.heights)
                self.resize_start = None
                return True
            if kind == QEvent.Type.MouseMove:
                if not event.buttons() & Qt.MouseButton.LeftButton:
                    self.resize_start = None
                    return False
                delta = (event.globalPosition().y() - anchor) / self.scale
                self.heights[key] = max(default, min(default + 128, round(original + delta)))
                self.update_metrics(self.scale)
                return True
        match = self.track_grip_at(widget, event.position())
        if (kind == QEvent.Type.MouseMove and self.hover_grip is not None
                and (widget is not self.hover_grip or match is None)):
            self.hover_grip.unsetCursor()
            self.hover_grip = None
        if match is None:
            return False
        if kind == QEvent.Type.MouseMove and not event.buttons():
            if widget is not self.prompts_grip:
                widget.setCursor(Qt.CursorShape.SizeVerCursor)
                self.hover_grip = widget
            return True
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            key, default = match
            self.resize_start = key, default, self.heights.get(key, default), event.globalPosition().y()
            return True
        return False

    def update_lane_geometry(self):
        audio = self.owner.audio_panel
        if self.owner.workspace_engine != 'shot_sequence':
            show_audio = (self.owner.studio.supports_conditioning_audio()
                          or (bool(audio.display_clips) and not self.owner.prompt_only_workspace))
            audio.scroll.setVisible(show_audio)
            self.empty_lane_space.setVisible(not show_audio)
        height = audio.canvas.content_height()
        if audio.scroll.minimumHeight() != height:
            audio.scroll.setMinimumHeight(height)

    def sync_workspace(self):
        owner = self.owner
        if self.workspace != owner.project_type:
            self.workspace = owner.project_type
            saved = owner.settings.value('timeline/tracks/' + self.workspace, {})
            self.heights = saved if isinstance(saved, dict) else {}
            self.update_metrics(self.scale)
        sequence = owner.workspace_engine == 'shot_sequence'
        owner.track_crop_button.setVisible(owner.workspace_engine.startswith('minimax') or bool(getattr(owner,'grouped_sequence',None) and owner.grouped_sequence.enabled))
        audio = owner.audio_panel
        if sequence:
            owner.shot_sequence_panel.shots.attach_audio(audio)
        else:
            owner.shot_sequence_panel.shots.detach_audio()
        if sequence:
            audio.scroll.hide()
            self.empty_lane_space.hide()
        audio.body.show()
        self.frame.setVisible(not sequence and not owner.prompt_only_workspace)
        coverage=owner.timeline_cache_coverage
        if self.outer.indexOf(coverage)<0:self.outer.insertWidget(2,coverage)
        coverage.show()
        bottom=owner.timeline_bottom_scroll
        footer=owner.shot_sequence_panel.lane_footer if sequence else self.layout
        if footer.indexOf(bottom)<0:footer.addWidget(bottom)
        owner.studio._sync_scrollbar()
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
        size = owner.timeline.viewport().size()
        dimensions = (size.height(), size.width() if owner.timeline_fit_mode else None)
        if dimensions != getattr(self, '_last_track_dimensions', None):
            self._last_track_dimensions = dimensions
            owner.update_timeline_layout(geometry_only=True)
        else:
            owner.sync_audio_timeline()
            owner.studio.update_playhead()
