"""Shared native audio strip editor and live overlapping audio audition."""
from __future__ import annotations

import copy
import math
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QObject, QTimer, QElapsedTimer, QPoint, QPointF, QRectF, QSize, QUrl
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (QWidget, QFrame, QScrollArea, QVBoxLayout, QHBoxLayout,
                              QLabel, QPushButton, QCheckBox, QDoubleSpinBox, QSpinBox,
                              QSizePolicy, QMenu, QToolButton)

from .audio_tracks import AUDIO_TINTS, FINAL_ONLY, AudioClip, audio_path, FPS, SPEAKERS, prepare_audio
from .menu_strings import DYNAMIC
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
        # Refreshing the monitoring mix must not stop the timeline clock.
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
        self.set_volume(self.volume)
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
        for clip in self.clips:
            if clip.id in self.players:
                self.players[clip.id][1].setVolume(min(1., self.volume * 10 ** (clip.gain_db / 20) * (.1 if clip.dimmed else 1)))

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


AUDIO_MODES = {
    0: 'Preserve existing audio latents',
    25: 'Strong source conditioning',
    50: 'Partial regeneration',
    75: 'Weak source conditioning',
    100: 'Full regeneration',
    FINAL_ONLY: 'No conditioning',
}


class FinalMixButton(QToolButton):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = min(self.width(), self.height())
        painter.setPen(QPen(QColor('#12202c' if self.isChecked() else '#c2cfda'), max(1.2, size / 11)))
        center = QRectF(self.rect()).center()
        radius = size * .32
        painter.drawEllipse(center, radius, radius)
        delta = QPointF(radius * .707, radius * .707)
        painter.drawLine(center - delta, center + delta)
        painter.end()


class AudioModePicker(QWidget):
    def __init__(self, panel, lane, parent):
        super().__init__(parent)
        from PySide6.QtWidgets import QButtonGroup
        self.panel, self.row = panel, lane
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.options = QButtonGroup(self)
        self.options.setExclusive(True)
        for value, label in AUDIO_MODES.items():
            button = FinalMixButton() if value == FINAL_ONLY else QToolButton()
            if value != FINAL_ONLY:
                button.setText(str(value))
            description = label if value == FINAL_ONLY else f'{value}% · {label}'
            button.setStyleSheet('QToolButton:checked {background:' + AUDIO_TINTS[value] + '; color:#0b1924}')
            button.setToolTip(description)
            button.setAccessibleName(f'A{lane+1} · Ref2VA · {description}')
            button.setCheckable(True)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            self.options.addButton(button, value)
            layout.addWidget(button, 1)
        self.options.idClicked.connect(self.choose)

    def refresh(self, clip):
        self.lane = self.panel.canvas.lane_key(self.row)
        self.setVisible(True)
        self.setEnabled(clip is not None or not any(c.lane == self.lane for c in self.panel.display_clips))
        value = clip.regeneration if clip else self.panel.track_modes.get(str(self.lane), 100)
        self.options.button(value).setChecked(True)

    def choose(self, value):
        changed = self.panel.track_modes.get(str(self.lane), 100) != value
        self.panel.track_modes[str(self.lane)] = value
        for clip in self.panel.clips:
            if clip.lane == self.lane and not self.panel.linked_clip(clip) and clip.regeneration != value:
                clip.regeneration = value
                changed = True
        if changed:
            self.panel.edited()


class AudioCanvas(QWidget):
    TOP = 26
    ROW = 52

    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.properties_buttons = []
        self.mode_buttons = []
        from .motion import Motion
        from PySide6.QtCore import QEasingCurve
        self.rows = []
        self.row_index = {}
        self.row_offsets = {}
        self.row_motion = Motion(self, 155, easing=QEasingCurve.Type.OutCubic)
        self.row_motion.value_changed.connect(self.slide_rows)
        self.row_progress = 1.
        self.drop_active = False
        self.edge_scroll = QTimer(self, interval=16)
        self.edge_scroll.timeout.connect(self.scroll_drag)
        self.drag = None
        self.scrubbing = False
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('Audio waveform timeline')
        self.setToolTip('Drop audio anywhere. Drag a strip to move; drag its edges to trim. Drag the ruler to scrub.')

    def project_ruler(self):
        if self.panel.timeline_scroll is self.panel.scroll:
            return getattr(self.panel.owner, 'ruler', None)
        return None

    def x_at(self, seconds):
        ruler = self.project_ruler()
        if ruler is not None:
            origin = self.ruler_origin(ruler)
            return origin + ruler.x_at(seconds)
        return self.panel.left + seconds * self.panel.scale

    def time_at(self, x):
        ruler = self.project_ruler()
        if ruler is not None:
            origin = self.ruler_origin(ruler)
            return ruler.time_at(x - origin)
        return max(0., (x - self.panel.left) / self.panel.scale)

    def ruler_origin(self,ruler):
        viewport=self.panel.scroll.viewport()
        return viewport.mapFromGlobal(ruler.mapToGlobal(QPoint())).x()+self.panel.scroll.horizontalScrollBar().value()

    def scroll_changed(self,*_):
        self.position_properties_buttons()
        self.update()

    def frame_at(self, x):
        return max(0, round(self.time_at(x) * FPS))

    def playhead_seconds(self):
        ruler = self.project_ruler()
        if ruler is not None and ruler.playhead is not None:
            return ruler.playhead
        if self.panel.timeline_scroll is not self.panel.scroll:
            return self.panel.timeline_scroll.playhead
        return self.panel.transport.position / 1000

    def snap_frame(self, frame, exclude=None, span=0):
        if hasattr(self.panel.owner, 'studio'):
            from .studio_ui import snap
            return round(snap(self.panel.owner, frame / FPS, self.panel.scale, exclude, span=span / FPS, canvas=self, guide=self.drag is not None) * FPS)
        return frame

    def lane_key(self, row):
        # Stored track IDs remain stable across project links and source refreshes.
        if 0 <= row < len(self.rows):
            return self.rows[row]
        return self.rows[-1]+1 if self.rows else 0

    def row_for(self, clip):
        return self.row_index.get(clip.lane, len(self.rows))

    def lane_at(self, y):
        for row in range(len(self.rows)):
            if y < self.lane_y(row) + self.lane_height(row):
                return row
        return len(self.rows)

    def lane_height(self, lane):
        sections = getattr(self.panel.owner, 'timeline_sections', None)
        return sections.track_height(f'audio{self.lane_key(lane)}', 32) if sections else self.ROW

    def lane_y(self, lane):
        base = self.TOP + sum(self.lane_height(i) for i in range(lane))
        return base + round(self.row_offsets.get(lane, 0) * (1-self.row_progress))

    def content_height(self):
        # A small drop target is sufficient even when there are no tracks.
        return self.lane_y(len(self.rows)) + (self.ROW if not self.rows else round(.55*self.ROW))

    def sync_rows(self, animate=True):
        occupied = {c.lane for c in self.panel.display_clips}
        if self.drag:
            occupied.update(self.drag_rows)
        rows = sorted(occupied)
        if rows == self.rows:
            return
        old = {key: self.lane_y(i) for i, key in enumerate(self.rows)}
        old_end = self.lane_y(len(self.rows))
        self.row_motion.stop()
        self.rows = rows
        self.row_index = {key: row for row, key in enumerate(rows)}
        self.row_offsets = {}
        self.row_progress = 1.
        if animate and self.isVisible() and (not self.drag or self.drop_active):
            for i, key in enumerate(rows):
                y = self.lane_y(i)
                self.row_offsets[i] = old.get(key, y + round(self.ROW*.3)) - y
            end = self.lane_y(len(rows))
            self.row_offsets[len(rows)] = max(old_end-end, 0)
            if any(self.row_offsets.values()):
                self.row_progress = 0.
                self.row_motion.start()

    def slide_rows(self, value):
        self.row_progress = value
        self.position_properties_buttons()
        panel = self.panel
        if panel.timeline_scroll is panel.scroll:
            sections = getattr(panel.owner, 'timeline_sections', None)
            if sections:
                sections.update_lane_geometry()
            self.resize(self.width(), max(panel.scroll.viewport().height(), self.content_height()))
        elif panel.timeline_scroll.conditioning_audio is panel:
            panel.timeline_scroll.resize_canvas()
        self.update()

    def settle_rows(self):
        if self.row_motion.running:
            self.row_motion.stop()
            self.slide_rows(1.)

    def header_buttons(self, lane):
        scale = self.ROW / 32
        size = round(17 * scale)
        gap = max(3, round(4 * scale))
        if self.panel.left >= 80:
            gap = max(1, round(2 * scale))
            size = min(size, (self.panel.left - round(20 * scale)) // 4 - gap)
        left = self.panel.left - 3 * (size + gap)
        y = self.lane_y(lane) + (self.lane_height(lane) - size) // 2
        return tuple(QRectF(left + index * (size + gap), y, size, size)
                     for index in range(3))

    def position_properties_buttons(self):
        offset = self.panel.timeline_scroll.horizontalScrollBar().value()
        for lane, button in enumerate(self.properties_buttons):
            area = self.header_buttons(lane)[2].translated(offset, 0).toRect()
            first = self.header_buttons(lane)[0]
            picker = self.mode_buttons[lane]
            label = round(25 * self.ROW / 32)
            picker.setGeometry(offset + label, area.y(), max(0, round(first.x()) - label - 3), area.height())
            font = max(8, round(10 * self.ROW / 32))
            if picker.property('modeFont') != font:
                picker.setProperty('modeFont', font)
                picker.setStyleSheet('QToolButton {padding:0; min-width:0; min-height:0; border:0;'
                                     f'font-size:{font}px; color:#b8cbd5; background:#2b303c; border-radius:3px}}'
                                     'QToolButton:hover {background:#405767}'
                                     )
            button.setGeometry(area)
            button.setIconSize(QSize(area.width()-2, area.height()-2))

    def sync_properties_buttons(self):
        from .studio_ui import icon
        count = self.panel.lane_count
        while len(self.properties_buttons) > count:
            picker = self.mode_buttons.pop()
            picker.hide()
            picker.deleteLater()
            button = self.properties_buttons.pop()
            button.hide()
            button.deleteLater()
        while len(self.properties_buttons) < count:
            lane = len(self.properties_buttons)
            button = QToolButton(self)
            button.setIcon(icon('settings', 'toolbar'))
            button.setAccessibleName(f'Track A{lane+1} audio strip properties')
            button.setToolTip(f'Audio strip properties · Track A{lane+1}')
            button.setStyleSheet('QToolButton {padding:0; min-width:0; min-height:0; border:0;'
                                 'border-radius:3px; background:#2b303c} QToolButton:hover {background:#405767}')
            button.clicked.connect(lambda checked=False, index=lane: self.panel.open_track_properties(index))
            self.properties_buttons.append(button)
            self.mode_buttons.append(AudioModePicker(self.panel, lane, self))
            button.show()
        editable = {clip.lane for clip in self.panel.display_clips if not self.panel.linked_clip(clip)}
        for lane, button in enumerate(self.properties_buttons):
            key = self.lane_key(lane)
            button.setEnabled(key in editable)
            self.mode_buttons[lane].refresh(next((c for c in self.panel.clips
                if c.lane == key and not self.panel.linked_clip(c)), None))
        self.position_properties_buttons()

    def clip_rect(self, clip):
        start = self.x_at(clip.start_frame / FPS)
        lane=self.row_for(clip)
        return QRectF(start,
                      self.lane_y(lane) + 4,
                      max(2, self.x_at(clip.end_frame / FPS) - start), self.lane_height(lane) - 8)

    def hit(self, point):
        selected_filter = getattr(self.panel, 'studio_filter', None)
        return next((c for c in reversed(self.panel.display_clips) if (selected_filter is None or c.lane % 3 == selected_filter) and self.clip_rect(c).contains(point)), None)

    def paintEvent(self, event):
        from .studio_ui import paint_audio
        paint_audio(self, event)

    def scrub(self, event):
        seconds = self.time_at(event.position().x())
        ruler = self.project_ruler()
        if ruler is not None:
            ruler.scrub_requested.emit(ruler.snapper(seconds))
        elif self.panel.timeline_scroll is not self.panel.scroll:
            self.panel.timeline_scroll.scrub(event.position().x())
        else:
            self.panel.seek(round(seconds * 1000), audible=True)

    def toggle_track(self, key, field):
        panel = self.panel
        clips = [c for c in panel.display_clips if c.lane == key and not panel.linked_clip(c)]
        if not clips:
            return
        value = not any(getattr(c, field) for c in clips)
        for clip in clips:
            setattr(clip, field, value)
        panel.transport.sync(panel.transport.playing, force=True)
        panel.edited()
        self.update()

    def contextMenuEvent(self, event):
        panel = self.panel
        point = event.pos()
        if point.y() < self.TOP:
            return
        self.settle_rows()
        row = self.lane_at(point.y())
        key = self.lane_key(row)
        header = point.x() - panel.timeline_scroll.horizontalScrollBar().value() < panel.left
        clip = None if header else self.hit(point)
        clips = [c for c in panel.display_clips if c.lane == key and not panel.linked_clip(c)]
        if clip:
            panel.select(clip.id)
        elif clips and panel.current() not in clips:
            panel.select(clips[0].id)
        self.setFocus()
        from .timeline_menus import audio_menu
        menu = audio_menu(self, clip, clips)
        generation = panel._generation
        picked = menu.exec(event.globalPos())
        command = picked.data() if picked else None
        menu.deleteLater()
        event.accept()
        if not command or generation != panel._generation:
            return
        if command == 'add':
            panel.choose()
        elif command == 'track' and key in self.row_index:
            panel.open_track_properties(self.row_index[key])
        elif command.startswith('track_'):
            self.toggle_track(key, command.removeprefix('track_'))
        elif clip and panel.selected == clip.id and panel.current() and not panel.linked_clip(panel.current()):
            target = panel.current()
            if command == 'properties':
                panel.show_clip_properties()
            elif command == 'remove':
                panel.remove_selected()
            elif command == 'duplicate' and target in panel.clips:
                duplicate = AudioClip.from_dict(dict(target.to_dict(), id='', start_frame=target.end_frame))
                panel.clips.append(duplicate)
                panel.select(duplicate.id)
                panel.edited()
            elif command in ('muted', 'solo'):
                panel.toggle_strip(target, command)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.settle_rows()
        header_x = event.position().x() - self.panel.timeline_scroll.horizontalScrollBar().value()
        if header_x < self.panel.left:
            lane = self.lane_at(event.position().y())
            if lane < self.panel.lane_count:
                local = QPointF(header_x, event.position().y())
                for rect, key in zip(self.header_buttons(lane), ('muted', 'solo')):
                    if rect.contains(local):
                        self.toggle_track(self.lane_key(lane), key)
                        break
            return
        self.setFocus()
        clip = self.hit(event.position()) if event.position().y() >= self.TOP else None
        if clip and abs(self.x_at(self.playhead_seconds()) - event.position().x()) <= 3:
            rect = self.clip_rect(clip)
            if rect.left() + 7 < event.position().x() < rect.right() - 7:
                clip = None
        if clip:
            self.panel.transport.pause()
            self.panel.select(clip.id)
            if self.panel.linked_clip(clip):return
            rect = self.clip_rect(clip)
            edge = 'left' if event.position().x() - rect.left() < 7 else 'right' if rect.right() - event.position().x() < 7 else 'move'
            self.drag_rows = tuple(self.rows)
            self.drag = (clip, copy.copy(clip), self.frame_at(event.position().x()), edge)
        else:
            self.scrubbing = True
            clock = self.project_ruler() or self.panel.timeline_scroll
            if hasattr(clock, 'scrub_started'):
                clock.scrub_started.emit()
            self.scrub(event)
        self.grabMouse()

    def scroll_drag(self):
        if not self.drag or self.drag[-1] != 'move':
            self.edge_scroll.stop()
            return
        panel = self.panel
        area = panel.timeline_scroll
        if area is panel.scroll and hasattr(panel.owner, 'timeline_sections'):
            area = panel.owner.timeline_sections.viewport
        viewport = area.viewport()
        point = viewport.mapFromGlobal(self.drag_position)
        margin = max(10, self.ROW // 2)
        if point.y() < margin:
            direction = -1
        elif point.y() > viewport.height()-margin:
            direction = 1
        else:
            self.edge_scroll.stop()
            return
        bar = area.verticalScrollBar()
        old = bar.value()
        bar.setValue(old + direction * max(2, self.ROW // 7))
        if old == bar.value():
            self.edge_scroll.stop()
            return
        clip = self.drag[0]
        old_lane = clip.lane
        self.move_to_row(clip, self.mapFromGlobal(self.drag_position).y())
        if clip.lane != old_lane:
            panel.update_extent()
            panel.update_fields()
            if panel.timeline_scroll is not panel.scroll:
                panel.timeline_scroll.resize_canvas()

    def move_to_row(self, clip, y):
        row = min(self.lane_at(y), len(self.drag_rows))
        clip.lane = self.lane_key(row)
        self.drop_active = row == len(self.drag_rows)

    def mouseMoveEvent(self, event):
        if self.scrubbing:
            self.scrub(event)
        elif self.drag:
            clip, before, anchor, edge = self.drag
            previous_lane = clip.lane
            clip.start_frame, clip.trim_start, clip.duration_frames, clip.lane = before.start_frame, before.trim_start, before.duration_frames, before.lane
            delta = self.frame_at(event.position().x()) - anchor
            marker = getattr(getattr(self.panel.owner, 'studio', None), 'snap_guide', None)
            if edge == 'left' and delta:
                clip.trim_left(self.snap_frame(before.start_frame + delta, clip.id))
            elif edge == 'right' and delta:
                clip.trim_right(self.snap_frame(before.end_frame + delta, clip.id))
            elif edge == 'move':
                self.drag_position = event.globalPosition().toPoint()
                if not self.edge_scroll.isActive():
                    self.edge_scroll.start()
                start = self.snap_frame(before.start_frame + delta, clip.id, before.duration_frames) if delta else before.start_frame
                clip.move(start)
                self.move_to_row(clip, event.position().y())
            if marker and not marker.isHidden():
                edges = (clip.start_frame, clip.end_frame) if edge == 'move' else (clip.start_frame if edge == 'left' else clip.end_frame,)
                if not delta or marker.frame not in edges:
                    marker.hide()
            if clip.lane != previous_lane or clip.end_frame > self.panel.sequence_duration * FPS:
                self.panel.update_extent()
                if clip.lane != previous_lane and self.panel.timeline_scroll is not self.panel.scroll:
                    self.panel.timeline_scroll.resize_canvas()
            else:
                self.update()
            self.panel.update_fields()
        else:
            clip = self.hit(event.position())
            if clip:
                self.setToolTip(f'{clip.name}\nStart {clip.start_frame / FPS:.3f}s · End {clip.end_frame / FPS:.3f}s\n'
                                f'Source in {clip.trim_start / FPS:.3f}s · Track {self.row_for(clip) + 1}')
            edge = clip and min(abs(event.position().x() - self.clip_rect(clip).left()),
                                abs(event.position().x() - self.clip_rect(clip).right())) < 7
            self.setCursor(Qt.CursorShape.SizeHorCursor if edge else Qt.CursorShape.OpenHandCursor if clip else Qt.CursorShape.CrossCursor)

    def mouseReleaseEvent(self, event):
        if self.drag:
            self.edge_scroll.stop()
            clip, before, _, _ = self.drag
            self.drop_active = False
            self.drag = None
            if hasattr(self.panel.owner, 'studio'):
                self.panel.owner.studio.snap_guide.hide()
            if clip.lane != before.lane and not hasattr(clip, '_source_shot_id'):
                self.panel.inherit_audio_mode(clip)
            if clip != before:
                self.panel.edited()
            else:
                self.panel.update_extent()
        if self.scrubbing:
            self.scrub(event)
            clock = self.project_ruler() or self.panel.timeline_scroll
            if hasattr(clock, 'scrub_finished'):
                clock.scrub_finished.emit()
        self.drag = None; self.scrubbing = False; self.releaseMouse()

    def keyPressEvent(self, event):
        if self.drag:
            if event.key() == Qt.Key.Key_Escape:
                clip, before, _, _ = self.drag
                clip.start_frame, clip.trim_start = before.start_frame, before.trim_start
                clip.duration_frames, clip.lane = before.duration_frames, before.lane
                self.mouseReleaseEvent(event)
                self.panel.update_fields()
            return
        from .hotkey_bindings import matches
        if matches(event, 'delete') or matches(event, 'remove_audio'):
            self.panel.remove_selected()
        elif matches(event,'back') or matches(event,'forward'):
            delta = -1 if matches(event,'back') else 1
            frame = round(self.panel.transport.position * FPS / 1000) + delta
            self.panel.seek(round(max(0, frame) * 1000 / FPS), audible=True)
        elif matches(event,'play'):
            self.panel.toggle_play()
        else:
            super().keyPressEvent(event)

    def drop_paths(self, event):
        return [u.toLocalFile() for u in event.mimeData().urls()
                if u.isLocalFile() and audio_path(u.toLocalFile())]

    def dragEnterEvent(self, event):
        if self.drop_paths(event):
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.drop_active = False
        self.update()
        event.accept()

    def dragMoveEvent(self, event):
        if self.drop_paths(event):
            self.drop_active = self.lane_at(event.position().y()) == len(self.rows)
            self.update()
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.drop_active = False
        self.update()
        paths = self.drop_paths(event)
        if paths:
            self.panel.add_paths(paths, self.snap_frame(self.frame_at(event.position().x())), self.lane_key(self.lane_at(event.position().y())))
            event.acceptProposedAction()


class AudioTimelinePanel(QFrame):
    changed = Signal()
    seek_requested = Signal(int, bool)

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setObjectName('audioTimelinePanel')
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.track_modes = {}
        self.clips = []; self.source_clips=[]; self.selected = None; self.scale = 65.; self.left = 38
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
        self.enabled.setToolTip('Include custom tracks in audition, Ref2VA conditioning and LTX timeline export')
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
        self.lane = QSpinBox(); self.lane.setRange(1, 1); self.lane.setMaximumWidth(60)
        self.lane.setKeyboardTracking(False); self.lane.editingFinished.connect(self.fields_edited)
        controls.addWidget(QLabel('Track')); controls.addWidget(self.lane)
        self.mute = QCheckBox('Mute'); self.mute.toggled.connect(self.mute_selected); controls.addWidget(self.mute)
        self.remove = QPushButton('×'); self.remove.setFixedWidth(26); self.remove.setToolTip('Remove selected audio strip')
        self.remove.clicked.connect(self.remove_selected); controls.addWidget(self.remove); controls.addStretch()
        self.scroll = QScrollArea(); self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setMinimumHeight(0); self.scroll.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.canvas = AudioCanvas(self); self.scroll.setWidget(self.canvas); column.addWidget(self.scroll, 1)
        self.timeline_scroll = self.scroll
        self.scroll.horizontalScrollBar().valueChanged.connect(self.canvas.scroll_changed)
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
            lane = self.canvas.lane_key(self.lane_count)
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
                clip.move(frame, lane + index)
                self.inherit_audio_mode(clip)
                self.clips.append(clip)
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

    def set_project(self, records, enabled=True, modes=None):
        self.canvas.row_motion.stop()
        self.canvas.row_offsets.clear()
        if self.canvas.drag or self.canvas.scrubbing:
            self.canvas.releaseMouse()
        self.canvas.scrubbing = False
        self.canvas.edge_scroll.stop()
        self.canvas.drag = None
        self.canvas.drop_active = False
        self.track_modes = {str(k): v for k, v in (modes or {}).items() if v in AUDIO_MODES}
        self._generation += 1
        self.transport.pause()
        self.clips = [AudioClip.from_dict(r) for r in records]
        for clip in self.clips:
            if not self.linked_clip(clip):
                clip.regeneration = self.track_modes.setdefault(str(clip.lane), clip.regeneration)
        self.selected = None
        self.enabled.blockSignals(True); self.enabled.setChecked(enabled); self.enabled.blockSignals(False)
        self.transport.enabled = enabled
        self.transport.position = 0
        self.source_clips=[]
        self.canvas.sync_rows(animate=False)
        self.update_extent(); self.transport.set_clips(self.monitoring_clips()); self.update_fields()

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

    def conditioning_records(self):
        return [dict(c.to_dict(), display_lane=self.canvas.row_for(c)) for c in self.clips]

    def records(self):
        return [c.to_dict() for c in self.clips]

    def enabled_changed(self, enabled):
        self.transport.enabled = enabled; self.transport.sync(self.transport.playing)
        if self.solo_active!=self.owner.shot_sequence_settings.get('source_audio_solo',False):self.owner.shot_sequence_panel.refresh()
        self.canvas.update(); self.changed.emit()

    def select(self, ident):
        self.selected = ident; self.update_fields(); self.canvas.update()

    def current(self):
        return next((c for c in self.display_clips if c.id == self.selected), None)

    @property
    def display_clips(self):return self.clips+self.source_clips

    @property
    def solo_active(self):
        return any(c.solo for c in self.source_clips) or (self.enabled.isChecked() and any(c.solo for c in self.clips))

    def monitoring_clips(self):
        if not any(c.solo for c in self.source_clips):return self.clips
        clips=copy.deepcopy(self.clips)
        for clip in clips:
            if not clip.solo:clip.muted=True
        return clips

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
        if clip and hasattr(clip,'_source_shot_id'):
            self.remove.setEnabled(False)
        if clip:
            for field, value in ((self.start, clip.start_frame / FPS), (self.end, clip.end_frame / FPS),
                                 (self.source_in, clip.trim_start / FPS), (self.lane, self.canvas.row_for(clip) + 1), (self.mute, clip.muted)):
                field.blockSignals(True)
                field.setChecked(value) if field is self.mute else field.setValue(value)
                field.blockSignals(False)

    def open_track_properties(self, lane):
        clips = [c for c in self.display_clips if c.lane == self.canvas.lane_key(lane) and not self.linked_clip(c)]
        if not clips:
            return
        target = self.selected
        if all(c.id != target for c in clips):
            target = clips[0].id
            if len(clips) > 1:
                button = self.canvas.properties_buttons[lane]
                menu = QMenu(button)
                for clip in sorted(clips, key=lambda c: c.start_frame):
                    action = menu.addAction(DYNAMIC['clip'].format(seconds=clip.start_frame / FPS, name=clip.name))
                    action.setData(clip.id)
                picked = menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
                target = picked.data() if picked else None
                menu.deleteLater()
                if target is None:
                    return
        self.select(target)
        self.show_clip_properties()

    def show_clip_properties(self):
        clip = self.current()
        if clip is None or self.linked_clip(clip):
            return
        from .audio_properties import AudioStripProperties
        project=self.owner.current_project_id
        dialog=AudioStripProperties(self,clip)
        if dialog.exec()==dialog.DialogCode.Accepted and self.owner.current_project_id==project:
            if hasattr(clip,'_source_shot_id'):
                # Linked strips are rebuilt as waveforms/media arrive. Apply
                # mix edits to their current identity, preserving current trims.
                target=next((c for c in self.source_clips if c.id==clip.id),None)
                if target is not None:
                    from .source_audio import MIX_FIELDS
                    for key in MIX_FIELDS:setattr(target,key,getattr(dialog.draft,key))
                    self.update_fields();self.edited()
            elif self.current() is clip and not self.linked_clip(clip):
                before=clip.to_dict()
                for key,value in dialog.draft.to_dict().items():setattr(clip,key,value)
                self.inherit_audio_mode(clip)
                if clip.to_dict()!=before:self.update_fields();self.edited()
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
        clip.lane = self.canvas.lane_key(self.lane.value() - 1)
        self.inherit_audio_mode(clip)
        self.update_fields()
        if before != clip.to_dict():
            self.edited()

    def toggle_strip(self, clip, field):
        setattr(clip, field, not getattr(clip, field))
        self.transport.sync(self.transport.playing, force=True)
        self.edited()

    def mute_selected(self, value):
        clip = self.current()
        if clip and not self.linked_clip(clip):
            clip.muted = value
            self.edited()

    def remove_selected(self):
        clip = self.current()
        if clip and not self.linked_clip(clip) and not hasattr(clip,"_source_shot_id"):
            self.clips.remove(clip); self.select(None); self.edited()

    def inherit_audio_mode(self, clip):
        for other in self.clips:
            if other is not clip and other.lane == clip.lane and not self.linked_clip(other):
                clip.regeneration = other.regeneration
                return
        clip.regeneration = self.track_modes.setdefault(str(clip.lane), clip.regeneration)

    def edited(self):
        from .source_audio import persist_source_strips
        persisted=persist_source_strips(self)
        if not persisted and self.solo_active!=self.owner.shot_sequence_settings.get('source_audio_solo',False):
            self.owner.shot_sequence_panel.refresh()
        self.update_extent()
        if self.timeline_scroll is not self.scroll:
            self.timeline_scroll.resize_canvas()
        self.update_fields()
        self.transport.set_clips(self.monitoring_clips())
        self.changed.emit()

    @property
    def audio_extent(self):
        return max((clip.end_frame / FPS for clip in self.display_clips), default=0)

    @property
    def lane_count(self):
        return len(self.canvas.rows)

    def update_extent(self):
        self.canvas.sync_rows()
        if not self.canvas.drag:
            self.track_modes = {str(c.lane): c.regeneration for c in self.clips if not self.linked_clip(c)}
        blocked = self.lane.blockSignals(True)
        self.lane.setMaximum(self.lane_count+1)
        self.lane.blockSignals(blocked)
        self.canvas.sync_properties_buttons()
        total = max(self.sequence_duration, self.audio_extent, 1)
        self.transport.duration = round(total * 1000)
        if self.timeline_scroll is self.scroll:
            width = max(self.scroll.viewport().width(), round(self.left + self.canvas.x_at(total) - self.canvas.x_at(0) + 48))
            self.canvas.resize(width, max(self.scroll.viewport().height(), self.canvas.content_height()))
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
            if not sequence._desired_playing and not sequence._at_end:
                sequence.seek_sequence(self.transport.position)
            sequence.toggle_sequence_playback()
            return
        self.transport.pause() if self.transport.playing else self.transport.play()

    def seek(self, position, audible=False):
        self.transport.seek(position, audible); self.seek_requested.emit(self.transport.position, audible)

    def show_position(self, position):
        old = getattr(self, '_painted_position', position)
        self._painted_position = position
        for milliseconds in (old, position):
            x = round(self.canvas.x_at(milliseconds/1000))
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
