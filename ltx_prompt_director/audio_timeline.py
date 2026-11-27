"""Shared native audio strip editor and live overlapping audio audition."""
from __future__ import annotations

import copy
import math
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QObject, QTimer, QElapsedTimer, QPointF, QRectF, QSize, QUrl
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (QWidget, QFrame, QScrollArea, QVBoxLayout, QHBoxLayout,
                              QLabel, QPushButton, QCheckBox, QDoubleSpinBox, QSpinBox,
                              QSizePolicy)

from .audio_tracks import AudioClip, AUDIO_SUFFIXES, FPS, prepare_audio
from .file_dialogs import choose_files
from .responsive_layout import ControlRow


class AudioTransport(QObject):
    position_changed = Signal(int)
    playing_changed = Signal(bool)
    error = Signal(str)

    def __init__(self, parent=None, player_factory=QMediaPlayer, output_factory=QAudioOutput):
        super().__init__(parent)
        self.player_factory, self.output_factory = player_factory, output_factory
        self.clips = []
        self.players = {}
        self.pending_seek=set()
        self.audition_requested=False
        self.enabled = True
        self.playing = False
        self.position = 0
        self.duration = 0
        self.volume = .8
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.audition = QTimer(self)
        self.audition.setSingleShot(True)
        self.audition.setInterval(130)
        self.audition.timeout.connect(self.finish_scrub)

    def set_clips(self, clips):
        self.pause()
        self.clips = list(clips)
        ids = {clip.id for clip in clips}
        for ident in list(self.players):
            if ident not in ids:
                player, output = self.players.pop(ident)
                self.pending_seek.discard(ident)
                player.stop(); player.deleteLater(); output.deleteLater()
        # QMediaPlayer owns streaming decoders; no complete audio buffer is
        # held on the GUI thread, and each overlapping strip can sound at once.
        for clip in clips:
            if clip.id not in self.players:
                output = self.output_factory(self)
                output.setVolume(self.volume)
                player = self.player_factory(self)
                player.setAudioOutput(output)
                self.players[clip.id] = player, output
                # A backend can emit LoadedMedia inside setSource. Defer
                # transport calls until that Qt multimedia callback returns.
                player.mediaStatusChanged.connect(
                    lambda status, p=player: QTimer.singleShot(0, self, lambda: self.media_ready(p, status)))
                player.errorOccurred.connect(lambda code, message: self.error.emit(message))
                player.setSource(QUrl.fromLocalFile(clip.media_path))
            else:
                player = self.players[clip.id][0]
                source = QUrl.fromLocalFile(clip.media_path)
                if player.source() != source:
                    player.setSource(source)
        self.seek(self.position)

    def media_ready(self, player, status):
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            for clip in self.clips:
                if self.players[clip.id][0] is player:
                    pending=clip.id in self.pending_seek
                    self.sync_clip(clip,self.playing or self.audition_requested,force=pending)
                    if self.audition_requested and not self.playing and clip.id not in self.pending_seek:self.audition.start()
                    break

    def sync_clip(self, clip, audible, force=False):
        player = self.players[clip.id][0]
        frame = self.position * FPS / 1000
        active = not getattr(self, "suppressed", False) and self.enabled and not clip.muted and (not any(c.solo for c in self.clips) or clip.solo) and clip.start_frame <= frame < clip.end_frame
        playing = hasattr(player, 'playbackState') and player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        if active:
            target = round((clip.trim_start + frame - clip.start_frame) * 1000 / FPS)
            ready=not hasattr(player,'mediaStatus') or player.mediaStatus() in (QMediaPlayer.MediaStatus.LoadedMedia,QMediaPlayer.MediaStatus.BufferedMedia,QMediaPlayer.MediaStatus.BufferingMedia)
            if not ready:
                self.pending_seek.add(clip.id)
                if audible and not playing:player.play()
                return
            pending=clip.id in self.pending_seek;self.pending_seek.discard(clip.id)
            if force or pending or abs(player.position() - target) > 110:
                player.setPosition(target)
            if audible:
                if not playing:
                    player.play()
            elif not hasattr(player, 'playbackState') or playing:
                player.pause()
        else:
            self.pending_seek.discard(clip.id)
            if not hasattr(player, 'playbackState') or playing:
                player.pause()

    def sync(self, audible=False, force=False):
        for clip in self.clips:
            self.sync_clip(clip, audible, force)

    def set_volume(self, value):
        self.volume = max(0., min(1., value))
        for player, output in self.players.values():
            output.setVolume(self.volume)

    def seek(self, position, audible=False):
        self.position = max(0, min(int(position), self.duration))
        self.anchor = self.position
        if self.playing:
            self.clock.restart()
        self.audition_requested=bool(audible and not self.playing)
        self.audition.stop()
        self.sync(self.playing or audible, force=True)
        if self.audition_requested and not self.pending_seek:self.audition.start()
        self.position_changed.emit(self.position)

    def finish_scrub(self):
        self.audition_requested=False
        if not self.playing:
            self.sync(False, force=True)

    def play(self):
        if self.position >= self.duration:
            self.seek(0)
        self.audition.stop();self.audition_requested=False
        self.playing = True
        self.anchor = self.position
        self.clock.start(); self.timer.start()
        self.sync(True, force=True)
        self.playing_changed.emit(True)

    def pause(self):
        self.timer.stop(); self.audition.stop();self.audition_requested=False
        self.playing = False
        self.sync(False)
        self.playing_changed.emit(False)

    def tick(self):
        self.position = min(self.duration, self.anchor + self.clock.elapsed())
        self.sync(True)
        self.position_changed.emit(self.position)
        if self.position >= self.duration:
            self.pause()


class AudioHeightHandle(QFrame):
    height_changed = Signal(int)
    finished = Signal()

    def __init__(self, height, parent=None):
        super().__init__(parent)
        self.current_height = height
        self.last_height = height or 170
        self.start_y = None
        self.setFixedHeight(12)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setAccessibleName('Resize or collapse audio timeline')
        self.setToolTip('Drag to resize; drag up to collapse. Double-click to collapse or restore.')

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(QPen(QColor('#657b88'), 3, Qt.PenStyle.DotLine))
        p.drawLine(self.width() // 2 - 24, 6, self.width() // 2 + 24, 6)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_y = event.globalPosition().y()
            self.start_height = self.current_height
            self.grabMouse()

    def mouseMoveEvent(self, event):
        if self.start_y is not None:
            raw = int(self.start_height + event.globalPosition().y() - self.start_y)
            self.height_changed.emit(0 if raw < 45 else max(90, min(360, raw)))

    def mouseReleaseEvent(self, event):
        if self.start_y is not None:
            self.start_y = None; self.releaseMouse(); self.finished.emit()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.height_changed.emit(0 if self.current_height else self.last_height)
            self.finished.emit()


class AudioCanvas(QWidget):
    TOP = 26
    ROW = 52

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.drag = None
        self.scrubbing = False
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('Audio waveform timeline')
        self.setToolTip('Drop audio anywhere. Drag a strip to move; drag its edges to trim. Drag the ruler to scrub.')

    def frame_at(self, x):
        return max(0, round((x - self.panel.left) / self.panel.scale * FPS))

    def snap_frame(self, frame, exclude=None):
        if hasattr(self.panel.owner, 'studio'):
            from .studio_ui import snap
            return round(snap(self.panel.owner, frame / FPS, self.panel.scale, exclude) * FPS)
        return frame

    def lane_at(self, y):
        for lane in range(self.panel.lane_count):
            if y < self.lane_y(lane + 1):
                return lane
        return self.panel.lane_count + max(0, int((y - self.lane_y(self.panel.lane_count)) // self.ROW))

    def lane_height(self, lane):
        sections = getattr(self.panel.owner, 'timeline_sections', None)
        return sections.track_height(f'audio{lane}', 32) if sections else self.ROW

    def lane_y(self, lane):
        return self.TOP + sum(self.lane_height(index) for index in range(lane))

    def header_buttons(self, lane):
        scale = self.ROW / 32
        size = round(17 * scale)
        gap = max(3, round(4 * scale))
        left = self.panel.left - 2 * size - 2 * gap
        y = self.lane_y(lane) + (self.lane_height(lane) - size) // 2
        return tuple(QRectF(left + index * (size + gap), y, size, size)
                     for index in range(2))

    def clip_rect(self, clip):
        return QRectF(self.panel.left + clip.start_frame / FPS * self.panel.scale,
                      self.lane_y(clip.lane) + 4,
                      max(2, clip.duration_frames / FPS * self.panel.scale), self.lane_height(clip.lane) - 8)

    def hit(self, point):
        selected_filter = getattr(self.panel, 'studio_filter', None)
        return next((c for c in reversed(self.panel.clips) if (selected_filter is None or c.lane % 3 == selected_filter) and self.clip_rect(c).contains(point)), None)

    def paintEvent(self, event):
        from .studio_ui import paint_audio
        paint_audio(self, event)

    def scrub(self, event):
        self.panel.seek(round(self.snap_frame(self.frame_at(event.position().x())) / FPS * 1000), audible=True)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        header_x = event.position().x() - self.panel.timeline_scroll.horizontalScrollBar().value()
        if header_x < self.panel.left:
            lane = self.lane_at(event.position().y())
            if lane < self.panel.lane_count:
                local = QPointF(header_x, event.position().y())
                for rect, key in zip(self.header_buttons(lane), ('muted', 'solo')):
                    if rect.contains(local):
                        clips = [clip for clip in self.panel.clips if clip.lane == lane and not self.panel.linked_clip(clip)]
                        value = not any(getattr(clip, key) for clip in clips)
                        for clip in clips:
                            setattr(clip, key, value)
                        self.panel.transport.sync(self.panel.transport.playing, force=True)
                        self.panel.update_fields();self.panel.changed.emit();self.update()
                        break
            return
        self.setFocus()
        clip = self.hit(event.position()) if event.position().y() >= self.TOP else None
        if clip:
            self.panel.transport.pause()
            self.panel.select(clip.id)
            if self.panel.linked_clip(clip):
                return
            rect = self.clip_rect(clip)
            edge = 'left' if event.position().x() - rect.left() < 7 else 'right' if rect.right() - event.position().x() < 7 else 'move'
            self.drag = (clip, copy.deepcopy(clip), self.frame_at(event.position().x()), edge)
        else:
            self.scrubbing = True; self.scrub(event)
        self.grabMouse()

    def mouseMoveEvent(self, event):
        if self.scrubbing:
            self.scrub(event)
        elif self.drag:
            clip, before, anchor, edge = self.drag
            clip.start_frame, clip.trim_start, clip.duration_frames, clip.lane = before.start_frame, before.trim_start, before.duration_frames, before.lane
            delta = self.frame_at(event.position().x()) - anchor
            if edge == 'left':
                clip.trim_left(self.snap_frame(before.start_frame + delta, clip.id))
            elif edge == 'right':
                clip.trim_right(self.snap_frame(before.end_frame + delta, clip.id))
            else:
                clip.move(self.snap_frame(before.start_frame + delta, clip.id), self.lane_at(event.position().y()))
            self.panel.update_fields(); self.panel.update_extent()
        else:
            clip = self.hit(event.position())
            if clip:
                self.setToolTip(f'{clip.name}\nStart {clip.start_frame / FPS:.3f}s · End {clip.end_frame / FPS:.3f}s\n'
                                f'Source in {clip.trim_start / FPS:.3f}s · Track {clip.lane + 1}')
            edge = clip and min(abs(event.position().x() - self.clip_rect(clip).left()),
                                abs(event.position().x() - self.clip_rect(clip).right())) < 7
            self.setCursor(Qt.CursorShape.SizeHorCursor if edge else Qt.CursorShape.OpenHandCursor if clip else Qt.CursorShape.CrossCursor)

    def mouseReleaseEvent(self, event):
        if self.drag:
            clip, before, _, _ = self.drag
            if clip != before:
                self.panel.edited()
        self.drag = None; self.scrubbing = False; self.releaseMouse()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.panel.remove_selected()
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            delta = -1 if event.key() == Qt.Key.Key_Left else 1
            frame = round(self.panel.transport.position * FPS / 1000) + delta
            self.panel.seek(round(max(0, frame) * 1000 / FPS), audible=True)
        elif event.key() == Qt.Key.Key_Space:
            self.panel.toggle_play()
        else:
            super().keyPressEvent(event)

    def drop_paths(self, event):
        return [u.toLocalFile() for u in event.mimeData().urls()
                if u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in AUDIO_SUFFIXES]

    def dragEnterEvent(self, event):
        if self.drop_paths(event):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if self.drop_paths(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = self.drop_paths(event)
        if paths:
            self.panel.add_paths(paths, self.frame_at(event.position().x()), self.lane_at(event.position().y()))
            event.acceptProposedAction()


class AudioTimelinePanel(QFrame):
    changed = Signal()
    seek_requested = Signal(int, bool)

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setObjectName('audioTimelinePanel')
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.clips = []; self.selected = None; self.scale = 65.; self.left = 38
        self.sequence_duration = 0
        self._generation = 0
        self.transport = AudioTransport(self)
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(0)
        header = QWidget(); row = QHBoxLayout(header); row.setContentsMargins(6, 2, 6, 2); row.setSpacing(7)
        self.collapse = QPushButton('▾'); self.collapse.setFixedWidth(24)
        self.collapse.setToolTip('Collapse or reopen audio timeline'); self.collapse.clicked.connect(self.toggle_collapse)
        row.addWidget(self.collapse)
        title = QLabel('AUDIO'); title.setStyleSheet('color:#8edbce;font-weight:700;letter-spacing:1px;')
        row.addWidget(title)
        self.enabled = QCheckBox('Conditioning'); self.enabled.setChecked(True)
        self.enabled.setToolTip('Include independent audio in audition and LTX timeline export')
        self.enabled.toggled.connect(self.enabled_changed); row.addWidget(self.enabled)
        self.add = QPushButton('＋ Audio'); self.add.clicked.connect(self.choose); row.addWidget(self.add)
        self.play = QPushButton('▶'); self.play.setFixedWidth(30); self.play.setToolTip('Play / pause audio (Space on timeline)')
        self.play.clicked.connect(self.toggle_play); row.addWidget(self.play)
        self.time = QLabel('00:00.000'); self.time.setMinimumWidth(85); row.addWidget(self.time)
        self.summary = QLabel('Drop audio · gaps and overlaps allowed')
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.summary, 1)
        layout.addWidget(header)
        self.body = QWidget(); column = QVBoxLayout(self.body); column.setContentsMargins(0, 0, 0, 0); column.setSpacing(0)
        self.edit_controls = QWidget()
        controls = ControlRow(self.edit_controls); controls.setContentsMargins(6, 0, 6, 2)
        self.start, self.end, self.source_in = [QDoubleSpinBox() for _ in range(3)]
        for label, widget in (('Start', self.start), ('End', self.end), ('Source in', self.source_in)):
            widget.setRange(0, 86400); widget.setDecimals(3); widget.setSingleStep(1 / FPS); widget.setSuffix(' s')
            widget.setMaximumWidth(108); widget.setKeyboardTracking(False)
            widget.setAccessibleName('Audio ' + label.lower())
            controls.addWidget(QLabel(label)); controls.addWidget(widget)
            widget.editingFinished.connect(self.fields_edited)
        self.lane = QSpinBox(); self.lane.setRange(1, 999); self.lane.setMaximumWidth(60)
        self.lane.setKeyboardTracking(False); self.lane.editingFinished.connect(self.fields_edited)
        controls.addWidget(QLabel('Track')); controls.addWidget(self.lane)
        self.mute = QCheckBox('Mute'); self.mute.toggled.connect(self.mute_selected); controls.addWidget(self.mute)
        self.remove = QPushButton('×'); self.remove.setFixedWidth(26); self.remove.setToolTip('Remove selected audio strip')
        self.remove.clicked.connect(self.remove_selected); controls.addWidget(self.remove); controls.addStretch()
        self.scroll = QScrollArea(); self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setMinimumHeight(0); self.scroll.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.canvas = AudioCanvas(self); self.scroll.setWidget(self.canvas); column.addWidget(self.scroll, 1)
        self.timeline_scroll = self.scroll
        column.addWidget(self.edit_controls)
        layout.addWidget(self.body)
        height = max(0, min(360, owner.settings.value('audio_panel_height', 0, int)))
        self.handle = AudioHeightHandle(height, self)
        self.handle.last_height = max(90, min(360, owner.settings.value('audio_panel_last_height', 170, int)))
        self.handle.height_changed.connect(self.set_body_height); self.handle.finished.connect(self.save_height)
        layout.addWidget(self.handle); self.set_body_height(height)
        self.transport.position_changed.connect(self.show_position)
        self.transport.playing_changed.connect(lambda playing: self.play.setText('Ⅱ' if playing else '▶'))
        self.transport.error.connect(lambda message: self.owner.statusBar().showMessage('Audio preview: ' + message, 8000))
        self.update_fields()
        from .studio_ui import style_audio
        style_audio(self, header, row)

    def sizeHint(self):
        return QSize(400, super().sizeHint().height())

    def choose(self):
        paths = choose_files(self, 'Add conditioning audio', self.owner.settings.value('audio_import_dir', ''),
                             'Audio (*.wav *.mp3 *.flac *.ogg *.opus *.m4a *.aac *.aif *.aiff *.webm *.mp4)')
        if paths:
            self.owner.settings.setValue('audio_import_dir', str(Path(paths[0]).parent))
            lane = max((c.lane for c in self.clips), default=-1) + 1
            self.add_paths(paths, round(self.transport.position * FPS / 1000), lane)

    def add_paths(self, paths, frame=0, lane=0):
        generation = self._generation
        # Project changes invalidate imports, while workspace-view changes keep
        # the same project audio and are safe to finish in the new view.
        self.summary.setText('Reading audio and drawing waveforms…')
        def ready(result):
            if generation != self._generation:
                return
            clips, errors = result
            for index, clip in enumerate(clips):
                clip.move(frame, lane + index); self.clips.append(clip)
            if clips:
                self.select(clips[-1].id); self.edited()
                if not self.handle.current_height:
                    self.set_body_height(self.handle.last_height)
            else:
                self.update_extent()
            if errors:
                self.owner.statusBar().showMessage('; '.join(errors), 12000)
        self.owner.start_disk_job(prepare_audio, (list(paths),), ready,
            lambda message: self.owner.statusBar().showMessage(message, 8000) if generation == self._generation else None)

    def set_project(self, records, enabled=True):
        self._generation += 1
        self.transport.pause()
        self.clips = [AudioClip.from_dict(r) for r in records]
        self.selected = None
        self.enabled.blockSignals(True); self.enabled.setChecked(enabled); self.enabled.blockSignals(False)
        self.transport.enabled = enabled
        self.transport.position = 0
        self.update_extent(); self.transport.set_clips(self.clips); self.update_fields()

    def import_ltx(self, records, fps, input_directory):
        self.set_project([])
        generation = self._generation
        paths, timing = [], []
        for record in records:
            path = Path(str(record.get('audioFile') or record.get('fileName') or ''))
            if not path.is_absolute() and input_directory:
                path = input_directory / path
            paths.append(str(path)); timing.append(record)
        def ready(result):
            if generation != self._generation:
                return
            clips, errors = result
            self.clips = clips
            self.select(clips[0].id if clips else None); self.edited()
            if errors:
                self.owner.statusBar().showMessage('; '.join(errors), 12000)
        if paths:
            self.owner.start_disk_job(prepare_ltx_audio, (paths, timing, fps), ready,
                lambda message: self.owner.statusBar().showMessage(message, 8000) if generation == self._generation else None)

    def records(self):
        return [c.to_dict() for c in self.clips]

    def enabled_changed(self, enabled):
        self.transport.enabled = enabled; self.transport.sync(self.transport.playing)
        self.canvas.update(); self.changed.emit()

    def select(self, ident):
        self.selected = ident; self.update_fields(); self.canvas.update()

    def current(self):
        return next((c for c in self.clips if c.id == self.selected), None)

    def linked_clip(self, clip):
        return clip and any(clip.id in opt.get('projectLink', {}).get('audioIds', ())
                            for opt in self.owner.render_group_options.values())

    def update_fields(self):
        clip = self.current()
        properties = getattr(self, 'properties_button', None)
        if properties:
            properties.setEnabled(clip is not None and not self.linked_clip(clip))
        for field in (self.start, self.end, self.source_in, self.lane, self.mute, self.remove):
            field.setEnabled(clip is not None and not self.linked_clip(clip))
        if clip:
            for field, value in ((self.start, clip.start_frame / FPS), (self.end, clip.end_frame / FPS),
                                 (self.source_in, clip.trim_start / FPS), (self.lane, clip.lane + 1), (self.mute, clip.muted)):
                field.blockSignals(True)
                field.setChecked(value) if field is self.mute else field.setValue(value)
                field.blockSignals(False)

    def show_clip_properties(self):
        clip = self.current()
        if clip is None:
            return
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        dialog = QDialog(self.owner)
        dialog.setWindowTitle('Conditioning audio · ' + clip.name)
        dialog.setMinimumWidth(470)
        layout = QVBoxLayout(dialog)
        controls = self.edit_controls
        original_layout = self.body.layout()
        layout.addWidget(controls)
        controls.show()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        controls.hide()
        original_layout.addWidget(controls)
        dialog.deleteLater()

    def fields_edited(self):
        clip = self.current()
        if not clip or self.linked_clip(clip):
            return
        before = clip.to_dict()
        start, end = round(self.start.value() * FPS), round(self.end.value() * FPS)
        source = round(self.source_in.value() * FPS)
        # Start moves the strip while preserving its duration. End trims the
        # source out; Source in slips the source while retaining the placement.
        if start != clip.start_frame:
            clip.move(start)
        if end != before['start_frame'] + before['duration_frames']:
            clip.trim_right(end)
        clip.trim_start = max(0, min(clip.source_frames - 1, source))
        clip.duration_frames = min(clip.duration_frames, clip.source_frames - clip.trim_start)
        clip.lane = self.lane.value() - 1
        self.update_fields()
        if before != clip.to_dict():
            self.edited()

    def mute_selected(self, value):
        clip = self.current()
        if clip and not self.linked_clip(clip):
            clip.muted = value
            self.edited()

    def remove_selected(self):
        clip = self.current()
        if clip and not self.linked_clip(clip):
            self.clips.remove(clip); self.select(None); self.edited()

    def edited(self):
        self.update_extent()
        if self.timeline_scroll is not self.scroll:
            self.timeline_scroll.resize_canvas()
        self.transport.set_clips(self.clips)
        self.changed.emit()

    @property
    def audio_extent(self):
        return max((clip.end_frame / FPS for clip in self.clips), default=0)

    @property
    def lane_count(self):
        return max(3, max((clip.lane + 1 for clip in self.clips), default=0))

    def update_extent(self):
        total = max(self.sequence_duration, self.audio_extent, 1)
        self.transport.duration = round(total * 1000)
        if self.timeline_scroll is self.scroll:
            width = max(self.scroll.viewport().width(), round(self.left + total * self.scale + 48))
            self.canvas.resize(width, max(self.scroll.viewport().height(), self.canvas.lane_y(self.lane_count)))
        self.canvas.update()
        sections = getattr(self.owner, 'timeline_sections', None)
        if sections is not None and self.timeline_scroll is self.scroll:
            sections.update_lane_geometry()
        self.summary.setText(f'{len(self.clips)} strips · {total:.2f}s' if self.clips else 'Drop audio · overlaps and gaps allowed')

    def set_timeline(self, duration, scale, left=38):
        self.sequence_duration = duration
        self.scale = max(.1, scale)
        self.left = left
        self.update_extent()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'canvas'):
            self.update_extent()

    def set_body_height(self, height):
        if hasattr(self.owner, 'timeline_sections'):
            self.body.show()
            return
        height = 0 if height < 45 else max(90, min(360, height))
        self.handle.current_height = height
        if height:
            self.handle.last_height = height
        self.body.setFixedHeight(height); self.body.setVisible(bool(height))
        self.collapse.setText('▾' if height else '▸')

    def save_height(self):
        self.owner.settings.setValue('audio_panel_height', self.handle.current_height)
        self.owner.settings.setValue('audio_panel_last_height', self.handle.last_height)

    def toggle_collapse(self):
        self.set_body_height(0 if self.handle.current_height else self.handle.last_height); self.save_height()

    def toggle_play(self):
        if self.owner.workspace_engine=='shot_sequence':
            sequence=self.owner.shot_sequence_panel
            if sequence._desired_playing or sequence.preview.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState:
                sequence._desired_playing=False;sequence.preview.player.pause();self.transport.pause()
            else:
                sequence.seek_sequence(self.transport.position)
                self.transport.play();sequence.build_preview()
            return
        self.transport.pause() if self.transport.playing else self.transport.play()

    def seek(self, position, audible=False):
        self.transport.seek(position, audible); self.seek_requested.emit(self.transport.position, audible)

    def show_position(self, position):
        old = getattr(self, '_painted_position', position)
        self._painted_position = position
        for milliseconds in (old, position):
            x = round(self.left + milliseconds/1000 * self.scale)
            self.canvas.update(x-2, 0, 5, self.canvas.height())


def prepare_ltx_audio(paths, records, fps):
    clips, errors = [], []
    for path, record in zip(paths, records):
        prepared, failed = prepare_audio([path])
        errors.extend(failed)
        for clip in prepared:
            clip.id = str(record.get('id') or clip.id)
            clip.move(round(float(record.get('start', 0)) / fps * FPS), record.get('lane', 0))
            clip.trim_start = max(0, min(clip.source_frames - 1, round(float(record.get('trimStart', 0)) / fps * FPS)))
            clip.duration_frames = max(1, min(clip.source_frames - clip.trim_start,
                round(float(record.get('length', clip.source_frames)) / fps * FPS)))
            clips.append(clip)
    return clips, errors
