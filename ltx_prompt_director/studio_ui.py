"""V3 studio presentation over Aurora's existing timeline and audio controllers."""
from __future__ import annotations
from .director_controls import DirectorButtonBox
from .menu_strings import MENU_TEXT
import math
from bisect import bisect_left
import re
from importlib.resources import files
from PySide6.QtCore import Qt, QPoint, QRectF, QSize, QObject, QTimer, QEvent, QLocale
from PySide6.QtGui import QColor, QPainter, QPen, QIcon, QKeySequence, QShortcut, QDoubleValidator
from PySide6.QtWidgets import (QApplication, QWidget, QFrame, QLabel, QPushButton, QSizePolicy,
    QHBoxLayout, QVBoxLayout, QScrollArea, QDialog, QFormLayout,
    QDialogButtonBox, QPlainTextEdit, QLayout, QScrollBar, QMenu, QToolButton, QLineEdit, QComboBox, QWidgetAction)

def icon(name, family='studio'):
    return QIcon(str(files('ltx_prompt_director').joinpath(f'assets/{family}-{name}.svg')))


def dialogue_span(prompt):
    tagged=re.search(r'<d\b[^>]*>(.*?)</d\s*>',prompt,re.I|re.S)
    if tagged:return tagged
    start = re.search(r'(?:Spoken Dialog(?:ue)?|Dialogue|Speaker[^:]*):', prompt, re.I)
    if not start and not prompt.lstrip().startswith(('"', '“')):
        return None
    return re.search(r'["“]([^"”]*)["”]', prompt[start.end():] if start else prompt)


def dialogue(prompt):
    match = dialogue_span(prompt)
    return match.group(1) if match else ''


class SnapGuide(QWidget):
    """A mouse-transparent destination line shared by the timeline lanes."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.hide()

    def place(self, surface, x, frame, label=''):
        parent = self.parentWidget()
        x = parent.mapFromGlobal(surface.mapToGlobal(QPoint(round(x), 0))).x()
        if x < 0 or x >= parent.width():
            self.hide()
            return
        self.frame = frame
        self.text = label or f'F{frame}'
        width = self.fontMetrics().horizontalAdvance(self.text) + 18
        left = min(x - 3, parent.width() - width)
        self.line = x - left
        self.setGeometry(left, 0, width, parent.height())
        self.raise_()
        self.show()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor('#69f3db')
        painter.setPen(QPen(QColor(22, 185, 166, 70), 5))
        painter.drawLine(self.line, 0, self.line, self.height())
        painter.setPen(QPen(color, 2))
        painter.drawLine(self.line, 0, self.line, self.height())
        badge = QRectF(0, 1, self.width(), self.fontMetrics().height() + 6)
        painter.setPen(QPen(color, 1))
        painter.setBrush(QColor('#103937'))
        painter.drawRoundedRect(badge.adjusted(.5, 0, -.5, 0), 4, 4)
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, self.text)


def snap(owner, value, scale=None, exclude_audio=None, *, span=0, canvas=None, guide=False):
    marker = owner.studio.snap_guide if guide else None
    value = max(0., value)
    if not hasattr(owner, 'studio_snap') or not owner.studio_snap.isChecked():
        if marker:
            marker.hide()
        return round(value * 24) / 24
    grid = round(value * 24) / 24
    targets = []
    if owner.settings.value('timeline_snap_edges', True, bool):
        targets.append(0.)
        if canvas and canvas.panel.timeline_scroll is not canvas.panel.scroll:
            for shot in canvas.panel.timeline_scroll.clips:
                targets.extend((shot['start'], shot['end']))
        else:
            cursor = 0.
            for duration in owner.grouped_sequence.display_durations():
                cursor += duration
                targets.append(cursor)
        for clip in owner.audio_panel.display_clips:
            if clip.id != exclude_audio:
                targets.extend((clip.start_frame / 24, clip.end_frame / 24))
    if owner.settings.value('timeline_snap_blends', True, bool):
        if owner.workspace_engine == 'shot_sequence':
            # Shot Sequence draws the entire fade inside the incoming shot.
            for shot in owner.shot_sequence_panel.shots.clips:
                if shot['overlap'] > 0:
                    targets.extend((shot['start'], shot['start'] + shot['overlap']))
        else:
            for box in owner._extension_boxes.values():
                targets.extend(getattr(box, 'snap_boundaries', ()))
    if owner.settings.value('timeline_snap_playhead', True, bool):
        targets.append(canvas.playhead_seconds() if canvas else owner.audio_panel.transport.position / 1000)
    match = None
    best = 8.000001
    for edge in (0, span) if span else (0,):
        position = value + edge
        for target in targets:
            if target < edge:
                continue
            distance = abs(position - target) * max(.001, scale or owner.pixels_per_second)
            if distance < best:
                best = distance
                grid = round((target - edge) * 24) / 24
                match = round((grid + edge) * 24)
    if marker:
        if match is None:
            marker.hide()
        else:
            surface = canvas or owner.ruler
            marker.place(surface, surface.x_at(match / 24), match)
    return grid


def trim_labels(first, end, total):
    return f'In {max(0, first)}f', f'Out {max(0, total-end)}f'


def paint_trim_labels(painter, rect, first, end, total):
    left, right = trim_labels(first, end, total)
    painter.save()
    height = min(14, max(8, (rect.height()-2)/2))
    footer = QRectF(rect.left()+7, rect.bottom()-height, max(0, rect.width()-14), height)
    font = painter.font()
    font.setPixelSize(min(11, max(8, round(height-2))))
    painter.setFont(font)
    painter.setClipRect(rect)
    painter.fillRect(footer, QColor(15,25,38,215))
    painter.setPen(QColor('#cbdce7'))
    painter.drawText(footer, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, left)
    painter.drawText(footer, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, right)
    painter.restore()


def paint_frame_positions(painter, rect, start, end, name=''):
    painter.save()
    height = min(15, max(8, (rect.height()-2)/2))
    area = QRectF(rect.left()+7, rect.top()+1, max(0, rect.width()-14), height)
    font = painter.font()
    font.setPixelSize(min(11, max(8, round(height-2))))
    painter.setFont(font)
    painter.setClipRect(rect)
    painter.fillRect(area, QColor(15,25,38,225))
    painter.setPen(QColor('#d0e3ee'))
    left, right = f'Start {start}f', f'End {max(start, end-1)}f'
    metrics = painter.fontMetrics()
    half = max(0, int(area.width()/2))
    painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                     metrics.elidedText(left, Qt.TextElideMode.ElideRight, half))
    painter.drawText(area, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                     metrics.elidedText(right, Qt.TextElideMode.ElideLeft, half))
    center = area.adjusted(metrics.horizontalAdvance(left)+6, 0,
                           -metrics.horizontalAdvance(right)-6, 0)
    if name and center.width() > 30:
        painter.drawText(center, Qt.AlignmentFlag.AlignCenter,
                         metrics.elidedText(name, Qt.TextElideMode.ElideRight, int(center.width())))
    painter.restore()


def timeline_frames(owner):
    return hasattr(owner, 'settings') and owner.settings.value('timeline_units', 'seconds') == 'frames'


STUDIO_STYLE = """
QWidget{background:#131517;font:12px Arial}
QMainWindow,#directorWorkspace{background:#131517;color:#d7dce8}
#mainToolbar{background:#1e1f27;border-bottom:1px solid #30313d;padding:3px}
#studioBrand{color:#818cf8;font-weight:bold;font-size:13px;background:transparent;padding:0 8px}
#studioProject{color:#9daec9;background:transparent;padding:0 10px}
#studioToolbarSpacer{background:transparent}
#studioWorkspace,#studioStack{background:#131517}
#studioScroll{background:#131517;border:0}
#studioTransport{background:#1c1d25;border-bottom:1px solid #30313d}
#studioTransport QLabel{background:transparent;color:#8190ad}
#studioTransport QToolButton,#studioTransport QPushButton{padding:0;min-height:0}
#studioTransport QToolButton::menu-indicator{image:none}
#studioTransport QSlider::groove:horizontal{height:3px;background:#d1d5db;border:0;border-radius:1px}
#studioTransport QSlider::sub-page:horizontal{background:#6366f1;border:0;border-radius:1px}
#studioTransport QSlider::handle:horizontal{width:12px;margin:-5px 0;background:#6366f1;border:0;border-radius:6px}
#studioPlay{background:#5546e8;color:white;border:0;border-radius:14px;min-width:26px;min-height:26px;padding:0}
#studioTransportButton{background:transparent;border:0;color:#96a8c4;min-width:20px;padding:0}
#studioSnap{background:#181a20;border:1px solid #343544;color:#a5b4fc}
#studioSnap:checked{background:#24233e;color:#b8c2ff;border-color:#635bf2}
#studioActionRail{background:#1c1e26;border-left:1px solid #303444}
#studioActionButton{background:#102a3b;border:1px solid #0ea5e9;color:#7dd3fc;border-radius:5px;padding:0;font-weight:bold}
#studioActionButton:hover{background:#164363;border-color:#7dd3fc;color:white}
#studioActionButton:disabled{color:#4a5d6a;border-color:#334155;background:#1b222a}
#studioPrimary{background:#5142e8;border:1px solid #6e64ff;color:white;font-weight:bold}
#studioAudioButton{background:#113337;border:1px solid #176264;color:#67e8dd}
#studioVisualButton{background:#282b37;border:1px solid #3b3e4e;color:#cbd5ed}
#timelineShell,#studioVisualPanel{background:#1b1d23;border:1px solid #303343;border-radius:8px}
#studioTrackHeader{background:#202229;border-bottom:1px solid #303343}
#studioTrackTitle{color:#34d399;background:transparent;font-weight:bold}
#studioTrackRange{background:#0b302a;border:1px solid #12634e;color:#6ee7b7;padding:2px 7px;border-radius:3px}
#studioTrackToggle{background:transparent;border:0;padding:0;min-height:16px;min-width:16px;max-width:22px;color:#94a3b8}
#studioTrackToggle:checked{background:#263344}
#timeline{background:#1b1d23;border:0;padding:0;outline:0}
#timeline::item,#timeline::item:selected,#timeline::item:focus{background:transparent;border:0;outline:0}
#segmentCard{background:#22252d;border:2px solid #10b981;border-radius:6px}
#segmentCard[kind="text"]{border-color:#0ea5e9}
#segmentCard[selected="true"]{background:#252a34;border:2px solid #6ee7b7}
#segmentCard[kind="text"][selected="true"]{border-color:#7dd3fc}
#segmentCardBody{background:transparent;border:0}
#studioClipName{background:transparent;color:#d7e4ee;font-weight:bold}
#studioClipPrompt{background:#181b20;border:0;border-radius:3px;color:#c9d8ed;padding:7px}
#segmentCard[kind="text"] #studioClipPrompt{font-style:italic}
#studioClipQuote{background:transparent;color:#96a9c3;font-style:italic}
#segmentPreview{background:#15171c;border:0;border-radius:4px;color:#78bddb}
#studioClipTime,#roleBadge{background:#0c2b28;border:1px solid #0e5e49;color:#6ee7b7;border-radius:3px;padding:2px 5px;font-size:9px}
#segmentCard[kind="text"] #studioClipTime{background:#102d44;border-color:#075985;color:#7dd3fc}
#tileDuration,#tileStartTime{background:transparent;color:#7dd3fc;font-size:9px}
#tileDelete{background:transparent;color:#8190a3;min-height:0;padding:0;border:0}
#resizeHandle{background:transparent;border:0}
#studioDialoguePanel{background:#1b1d24;border:1px solid #3c3565;border-radius:8px}
#studioDialogueTitle{color:#818cf8;background:transparent;font-weight:bold}
#studioDialogueBadge,#studioSpeaker{background:#282344;color:#a5b4fc;border:1px solid #443879;border-radius:3px;padding:2px 6px;font-size:10px}
#studioDialogueCue{background:#22242d;border:1px solid #3f3b66;border-radius:5px}
#studioDialogueText{background:transparent;color:#c5d3ed;font-style:italic}
#studioTime{background:transparent;color:#94a3b8;font-size:9px}
#studioAudioPanel{background:#191d22;border:1px solid #185755;border-radius:8px}
#studioAudioTitle{background:transparent;color:#2dd4bf;font-weight:bold}
#studioAudioBadge{background:#153a38;border:1px solid #176360;color:#5eead4;border-radius:3px;padding:2px 6px;font-size:9px}
#studioAudioBody,#studioAudioRow,#studioWaveform,#studioDialoguePanel QScrollArea,#studioDialoguePanel QScrollArea>QWidget>QWidget{background:transparent}
#studioFilter{background:#282b37;border:1px solid #343846;border-radius:3px;color:#8f9cb7;padding:2px 7px;font-size:10px;min-height:17px}
#studioFilter:checked{background:#153a38;color:#5eead4;border-color:#187b73}
#studioMuteSolo{background:#2b303c;border:0;border-radius:3px;color:#94a3b8;padding:0;min-height:0;font-size:9px}
#studioMuteSolo:checked{background:#155e59;color:#99f6e4}
#studioSubtleButton{background:transparent;border:0;color:#94a3b8;padding:2px 4px;min-height:15px}
#studioEmpty{color:#78859d;background:transparent}
"""


def style_card(card):
    """Keep the original stacked card controls and all their editing signals."""
    card.setProperty('kind',card.segment.kind)
    card.outer_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
    card.content.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
    card.content.layout().setContentsMargins(2,2,2,2)
    card.content.layout().setSpacing(1)
    card.setMinimumWidth(0);card.content.setMinimumWidth(0)


class DialoguePanel(QFrame):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setObjectName('studioDialoguePanel')
        self.setMouseTracking(True)
        self.update_metrics(owner.settings.value('ui_text_scale', 100, int) / 100)
        self.setToolTip('Double-click a dialogue or subtitle lane to edit its cue')

    def update_metrics(self, scale):
        self.row_height = round(32 * max(.75, min(2, scale)))
        self.setFixedHeight(self.lane_y(2))

    def lane_height(self, lane):
        sections = getattr(self.owner, 'timeline_sections', None)
        return sections.track_height(f'cue{lane}', 32) if sections else self.row_height

    def lane_y(self, lane):
        return sum(self.lane_height(index) for index in range(lane))

    def refresh(self):
        self.update()

    def label_width(self):
        root = self.owner.editor_root
        origin = self.owner.timeline.viewport().mapTo(root, QPoint()).x()
        return max(0, origin - self.mapTo(root, QPoint()).x())

    def spans(self, left=None, right=None):
        timeline = self.owner.timeline
        origin = self.label_width()
        count = min(timeline.count(), len(self.owner.segments))
        first = 0 if left is None else bisect_left(range(count), left-origin,
            key=lambda i: timeline.visualItemRect(timeline.item(i)).right())
        for row in range(first, count):
            segment = self.owner.segments[row]
            item = timeline.item(row)
            if item is not None:
                rect = timeline.visualItemRect(item)
                if right is not None and origin + rect.left() > right:
                    break
                yield segment, origin + rect.left(), rect.width()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        label_width = self.label_width()
        spans = list(self.spans(max(label_width, event.rect().left()), event.rect().right()))
        for index, title, color in ((0, 'Dialogue', '#c1a4f2'), (1, 'Subtitles', '#7ad8c7')):
            y, height = self.lane_y(index), self.lane_height(index)
            painter.fillRect(0, y, self.width(), height - 1, QColor('#19262d'))
            painter.save()
            painter.setClipRect(label_width, y, max(0, self.width()-label_width), height)
            for segment, x, width in spans:
                text = segment.subtitle if index else dialogue(segment.prompt)
                if not text or x + width <= label_width or x >= self.width():
                    continue
                rect = QRectF(x+2, y+4, max(2, width-4), height-8)
                fill = QColor(color)
                fill.setAlpha(32)
                painter.setBrush(fill)
                painter.setPen(QColor(color))
                painter.drawRoundedRect(rect, 5, 5)
                duration = segment.duration
                label = painter.fontMetrics().elidedText(text,
                    Qt.TextElideMode.ElideRight, max(0, int(rect.width()-12)))
                painter.drawText(rect.adjusted(6, 0, -6, -12), Qt.AlignmentFlag.AlignVCenter, label)
                start = round(self.owner.ruler.time_at(x - self.label_width() + self.owner.ruler._origin())*24)
                paint_frame_positions(painter, rect, start, start+round(duration*24), text)
                paint_trim_labels(painter, rect, 0, round(duration*24), round(duration*24))
            painter.restore()
            painter.setPen(QColor(color))
            painter.drawText(QRectF(7, y, label_width-7, height), Qt.AlignmentFlag.AlignVCenter, title)
            paint_track_grip(painter, label_width - 13, y + height)
        ruler = self.owner.ruler
        x = self.mapFromGlobal(ruler.mapToGlobal(QPoint(round(ruler.x_at(ruler.playhead or 0)), 0))).x()
        if label_width <= x < self.width():
            painter.setPen(QColor('#f2c96b'))
            painter.drawLine(x, 0, x, self.height())

    def mouseDoubleClickEvent(self, event):
        if event.position().x() >= self.label_width():
            for segment, x, width in self.spans():
                if x <= event.position().x() < x + width:
                    self.edit(segment.id, subtitle=event.position().y() >= self.lane_y(1))
                    return
        super().mouseDoubleClickEvent(event)

    def add_cue(self, subtitle=False):
        if not self.owner.segments:
            self.owner.add_text_segment()
        if self.owner.segments:
            self.edit((self.owner.current_segment() or self.owner.segments[0]).id, subtitle)

    def edit(self, ident, subtitle=False):
        owner=self.owner;segment=next((s for s in owner.segments if s.id==ident),None)
        if not segment or owner.ai_busy:return
        if self.owner.linked_group(segment.render_group):
            return
        dialog=QDialog(self);dialog.setWindowTitle('Edit subtitle cue' if subtitle else 'Edit dialogue cue');dialog.resize(560,230)
        form=QFormLayout(dialog)
        form.setContentsMargins(24, 24, 24, 24);text=QPlainTextEdit(segment.subtitle if subtitle else dialogue(segment.prompt));form.addRow('Text',text)
        buttons=DirectorButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
        if dialog.exec()==QDialog.DialogCode.Accepted:
            original=segment.prompt;start=re.search(r'(?:Spoken Dialog(?:ue)?|Dialogue|Speaker[^:]*):',original,re.I)
            match=dialogue_span(original);offset=0 if match and match.re.pattern.startswith('<d') else start.end() if start else 0
            words=text.toPlainText().strip()
            if subtitle:
                segment.subtitle = words
            elif match:segment.prompt=original[:offset+match.start(1)]+words+original[offset+match.end(1):]
            elif words:segment.prompt=original+'\nSpoken Dialog: "'+words+'"'
            owner.mark_dirty();owner.refresh_timeline(owner.segments.index(segment))
            owner.refresh_segment_prompt_box(owner.timeline.currentRow())


def h3_snap_enabled(owner, group):
    return (owner.studio_snap.isChecked() and owner.settings.value('timeline_snap_h3', True, bool)
            and owner.workspace_engine != 'shot_sequence'
            and owner.render_group_definition(group).get('engine') == 'minimax_references')


def h3_target(frames, minimum, maximum):
    """Choose a valid group size within the editable range."""
    from .local_generation import align_h3_count, ref2va_model_frames
    low = ref2va_model_frames(max(1, minimum))
    high = 5 + 17 * ((maximum - 5) // 17)
    if high >= low:
        return min(high, max(low, align_h3_count(max(1, frames))))
    return None


class FrameWarning(QFrame):
    def __init__(self, owner):
        from .motion import Motion
        super().__init__()
        self.owner = owner
        self.setObjectName('referenceFrameWarning')
        self.setStyleSheet('#referenceFrameWarning{background:#4b401c;border:0;} #referenceFrameWarning QLabel{color:#ffe6a1;background:transparent;}')
        row = QHBoxLayout(self)
        row.setContentsMargins(7, 2, 7, 2)
        self.message = QLabel()
        self.message.setWordWrap(True)
        row.addWidget(self.message, 1)
        self.fix = QPushButton(icon('retime', 'toolbar'), '')
        self.fix.clicked.connect(self.correct)
        row.addWidget(self.fix)
        self.dismiss = QPushButton('×')
        self.dismiss.setAccessibleName('Dismiss frame warning')
        self.dismiss.setToolTip('Keep this frame count and dismiss the warning')
        self.dismiss.setFixedWidth(24)
        self.dismiss.clicked.connect(self.ignore)
        row.addWidget(self.dismiss)
        self.reveal = Motion(self, 150)
        self.reveal.value_changed.connect(lambda value: self.setMaximumHeight(round(value)))
        self.reveal.finished.connect(lambda: self.setMaximumHeight(16777215))
        self.hide()

    def proposal(self):
        o = self.owner
        selected = o.current_segment()
        if selected is None or o.workspace_engine == 'shot_sequence':
            return
        group = selected.render_group
        if group != o._active_render_group or group not in o.timeline_selected_groups():
            return
        opts = o.render_group_options.get(str(group), {})
        if (o.render_group_definition(group).get('engine') != 'minimax_references'
                or opts.get('projectLink') or opts.get('attachedVideoOnly')):
            return
        items = o.render_groups()[group]
        frames = round(sum(s.duration for s in items) * 24)
        # A dismissal lasts only while this group's frame count stays unchanged.
        if opts.get('dismissedH3Frames') == frames:
            return
        opts.pop('dismissedH3Frames', None)
        if frames <= 0 or frames % 17 == 5:
            return
        prefix = sum(s.duration for s in items[:-1])
        maximum = math.floor((o.render_group_limit(group) or 0) * 24 + 1e-6)
        target = h3_target(frames, round(prefix * 24) + 1, maximum)
        return group, frames, target, items[-1], prefix

    def refresh(self):
        plan = self.proposal()
        if not plan:
            self.hide()
            return
        group, frames, target, tail, prefix = plan
        self.message.setText(f'Group {list(self.owner.render_groups()).index(group)+1} · {frames} frames · MiniMax H3 will render extra frames and trim them.')
        self.fix.setVisible(target is not None)
        if target is not None:
            self.fix.setText(f'Adjust to {target} frames')
            self.fix.setToolTip(f'Change only the last segment by {target-frames:+d} frames')
        if self.isHidden():
            self.show()
            self.reveal.start(end=self.sizeHint().height())

    def ignore(self):
        plan = self.proposal()
        if plan:
            group, frames = plan[:2]
            self.owner.render_group_options.setdefault(str(group), {})['dismissedH3Frames'] = frames
            self.owner.mark_dirty()
        self.hide()

    def correct(self):
        plan = self.proposal()
        if not plan or plan[2] is None:
            return
        group, frames, target, tail, prefix = plan
        self.owner.change_duration(tail.id, target / 24 - prefix, exact=True)
        self.owner.store_render_group()
        self.owner.update_timeline_layout()


class StudioController(QObject):
    def __init__(self, owner, root, outer, timeline_layout, ruler_row, track_row):
        super().__init__(owner);self.owner=owner
        owner.studio=self
        self.transport=QFrame();self.transport.setObjectName('studioTransport');self.transport.setFixedHeight(38);bar=QHBoxLayout(self.transport);bar.setContentsMargins(4,4,8,4);bar.setSpacing(6)
        self.preview = owner.project_preview_panel
        self.preview.use_timeline_transport()
        self.frame_buttons = []
        for name, direction in (('previous', -1), ('next', 1)):
            button = QToolButton()
            button.setIcon(icon(name))
            button.setAccessibleName(f'{name.title()} frame')
            button.setToolTip(button.accessibleName())
            button.clicked.connect(lambda checked=False, step=direction: self.step_frame(step))
            self.frame_buttons.append(button)
        self.time = QLineEdit('0.000')
        self.time.setAlignment(Qt.AlignmentFlag.AlignCenter)
        time_validator = QDoubleValidator(0, 86400, 3, self.time)
        time_validator.setLocale(QLocale.c())
        self.time.setValidator(time_validator)
        self.time.setAccessibleName('Playhead time in seconds')
        self.time.setStyleSheet(
            'QLineEdit {padding:0 4px;color:#e5ebf3;background:#292e37;border:1px solid #46516a;}')
        self.time.editingFinished.connect(self.seek_time_field)
        self.display_position = 0
        for control in (self.frame_buttons[0], self.preview.play, self.preview.stop, self.frame_buttons[1], self.time):
            bar.addWidget(control)
        owner.audio_panel.transport.position_changed.connect(self.update_editing_time)
        self.preview.transport_position_changed.connect(self.update_preview_time)
        self.preview.fullscreen_seek_requested.connect(self.seek_fullscreen)
        shortcut = QShortcut(QKeySequence('Space'), root)
        shortcut.setProperty('hotkey', 'play')
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.preview.play.click)
        bar.addStretch()
        self.align_button=QToolButton()
        self.align_button.setIcon(icon('rewrite-timeline','toolbar'))
        self.align_button.setAccessibleName('Align matching clip frames')
        self.align_button.setToolTip('Align selected neighboring clips using matching tail and leading frames · tolerates compression differences')
        from .timeline_alignment import start_alignment
        self.align_button.clicked.connect(lambda: start_alignment(self))
        bar.addWidget(self.align_button)
        owner.studio_snap=QToolButton();owner.studio_snap.setObjectName('studioSnap');owner.studio_snap.setIcon(icon('snap'));owner.studio_snap.setCheckable(True)
        owner.studio_snap.setAccessibleName('Timeline snapping')
        owner.studio_snap.setChecked(owner.settings.value('timeline_snap', True, bool))
        owner.studio_snap.toggled.connect(self.set_snap)
        bar.addWidget(owner.studio_snap)
        units = QComboBox()
        units.setAccessibleName('Timeline display units')
        units.addItem('Seconds', 'seconds')
        units.addItem('Frames', 'frames')
        units.setCurrentIndex(max(0, units.findData(owner.settings.value('timeline_units', 'seconds'))))
        def change_units():
            owner.settings.setValue('timeline_units', units.currentData())
            owner.ruler.update()
            owner.extension_brackets.update()
            for blend in owner._extension_boxes.values():
                blend.update_duration_label()
            owner.shot_sequence_panel.shots.canvas.update()
            owner.audio_panel.canvas.update()
        units.currentIndexChanged.connect(change_units)
        bar.addWidget(units)
        owner.timeline_units = units
        menu = QMenu(owner.studio_snap)
        from PySide6.QtWidgets import QCheckBox
        settings = QWidget()
        form = QFormLayout(settings)
        for label, key in [('Clip edges', 'timeline_snap_edges'), ('Playhead', 'timeline_snap_playhead'),
                           ('Frame boundary', 'timeline_snap_h3'), ('Blend boundary', 'timeline_snap_blends')]:
            box = QCheckBox(label)
            if key == 'timeline_snap_h3':
                box.setToolTip('Snap Ref2VA group lengths to valid MiniMax H3 frame counts.')
            elif key == 'timeline_snap_blends':
                box.setToolTip('Snap to the two outer edges of the blend box.')
            box.setChecked(owner.settings.value(key, True, bool))
            box.toggled.connect(lambda value, key=key: self.save_snap_setting(key, value))
            form.addRow(box)
        action = QWidgetAction(menu)
        action.setDefaultWidget(settings)
        menu.addAction(action)
        owner.studio_snap.setMenu(menu)
        owner.studio_snap.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        owner.ruler.snapper=lambda value:snap(owner,value)
        # Move the existing, tested zoom and fit controls into the transport row.
        ruler_row.removeWidget(owner.timeline_navigation);bar.addWidget(owner.timeline_navigation);owner.timeline_navigation.show()
        owner.timeline_navigation.setFixedWidth(220)
        timeline_layout.removeItem(ruler_row);outer.insertWidget(0,self.transport);outer.insertLayout(1,ruler_row)
        owner.ruler_spacer.setFixedWidth(20);ruler_row.setSpacing(0)
        owner.main_track_label.show();track_row.setContentsMargins(0,1,0,1)
        header=QFrame();header.setObjectName('studioTrackHeader');header_row=QHBoxLayout(header);header_row.setContentsMargins(12,7,12,7)
        title=QLabel('▦  TRACK V1: VISUAL & PROMPTS');title.setObjectName('studioTrackTitle');header_row.addWidget(title);header_row.addStretch();self.range=QLabel('0.00s – 0.00s');self.range.setObjectName('studioTrackRange');header_row.addWidget(self.range)
        timeline_layout.insertWidget(0,header);header.hide()
        self.dialogue=DialoguePanel(owner)
        self.add = QToolButton()
        self.add.setIcon(icon('add', 'shot'))
        self.add.setAccessibleName('Add to timeline')
        self.add.setToolTip('Add to timeline')
        self.add.setFixedHeight(28)
        self.add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_menu = QMenu(self.add)
        self.add_menu.aboutToShow.connect(self.populate_add_menu)
        self.add.setMenu(self.add_menu)
        bar.insertWidget(0, self.add)
        stack=QWidget();stack.setObjectName('studioStack');stack_layout=QVBoxLayout(stack);stack_layout.setContentsMargins(0,0,0,0);stack_layout.setSpacing(0)
        stack_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        stack.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
        owner.timeline_shell.layout().setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        for widget in (owner.timeline_shell,owner.audio_panel):outer.removeWidget(widget)
        stack_layout.addWidget(owner.timeline_shell);stack_layout.addWidget(self.dialogue);stack_layout.addWidget(owner.audio_panel)
        owner.audio_main_layout=stack_layout
        from .grouped_sequence import CacheCoverage
        warning=QFrame();warning.setObjectName('keyframesAudioWarning')
        warning.setStyleSheet('#keyframesAudioWarning{background:#4b401c;color:#ffe6a1;border:0;border-radius:0;}')
        warning_row=QHBoxLayout(warning);warning_row.setContentsMargins(7,1,7,1)
        warning_text = QLabel('Audio will not extend properly between groups in keyframes mode.')
        warning_text.setWordWrap(True)
        warning_row.addWidget(warning_text)
        dismiss=QPushButton('×');dismiss.setFixedWidth(24)
        def dismiss_warning():
            owner.grouped_sequence.data['audioWarningDismissed']=True
            warning.hide();owner.mark_dirty()
        dismiss.clicked.connect(dismiss_warning);warning_row.addWidget(dismiss)
        owner.keyframes_audio_warning = warning
        warning.hide()
        # One bottom scrollbar owns horizontal navigation for all lanes.
        owner.project_preview_panel.timeline_owner=owner
        owner.timeline_cache_coverage=CacheCoverage(owner,root);outer.addWidget(owner.timeline_cache_coverage)
        owner.timeline_bottom_scroll=QScrollBar(Qt.Orientation.Horizontal,root);outer.addWidget(owner.timeline_bottom_scroll)
        self.sync_scrollbar=lambda: self._sync_scrollbar()
        for scroll_bar in (owner.timeline.horizontalScrollBar(),owner.shot_sequence_panel.shots.horizontalScrollBar()):
            scroll_bar.rangeChanged.connect(lambda *_: owner.timeline_cache_coverage.update())
            scroll_bar.rangeChanged.connect(lambda *args:self._sync_scrollbar())
            scroll_bar.valueChanged.connect(lambda _: owner.timeline_cache_coverage.update())
            scroll_bar.valueChanged.connect(lambda value:self._sync_scrollbar())
        def scroll(value):
            bar=owner.shot_sequence_panel.shots.horizontalScrollBar() if owner.workspace_engine=='shot_sequence' else owner.timeline.horizontalScrollBar()
            bar.setValue(value)
            if owner.workspace_engine != 'shot_sequence':
                owner.audio_panel.scroll.horizontalScrollBar().setValue(value)
            owner.conditioning_guide.horizontalScrollBar().setValue(value)
            self.dialogue.update()
        owner.timeline_bottom_scroll.valueChanged.connect(scroll)
        owner.audio_panel.scroll.horizontalScrollBar().rangeChanged.connect(lambda *_: self._sync_scrollbar())
        owner.shot_sequence_panel.shots.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        owner.timeline.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        owner.timeline.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        owner.conditioning_guide.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        owner.audio_panel.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for panel in (owner.timeline_shell,self.dialogue,owner.audio_panel,owner.conditioning_guide):
            panel.setStyleSheet(panel.styleSheet()+'\n'+ '#'+panel.objectName()+'{border:0;border-radius:0;padding:0;margin:0;}')

        workspace=QWidget();workspace.setObjectName('studioWorkspace');row=QHBoxLayout(workspace);row.setContentsMargins(7,1,0,1);row.setSpacing(12);row.addWidget(stack,1)
        row.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        workspace.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
        track_row.removeWidget(owner.add_tile_wrap)
        owner.add_tile_wrap.hide()
        self.tools = QToolButton()
        self.tools.setIcon(icon('more'))
        self.tools.setFixedSize(28, 28)
        self.tools.setToolTip('More timeline actions')
        self.tools.setAccessibleName('More timeline actions')
        self.tools.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tools_menu = QMenu(self.tools)
        self.tools_menu.aboutToShow.connect(self.populate_tools_menu)
        self.tools.setMenu(self.tools_menu)
        bar.addWidget(self.tools)
        bar.addWidget(owner.shot_sequence_panel.navigation)
        self.audio_options = self.options_button(bar, icon('audio'), 'Conditioning audio controls', owner.audio_panel)
        settings = QWidget()
        settings_layout = QVBoxLayout(settings)
        settings_layout.addWidget(owner.conditioning_guide)
        self.timeline_settings_scroll = QScrollArea()
        self.timeline_settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.timeline_settings_scroll.setWidgetResizable(True)
        self.timeline_settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.timeline_settings_scroll.setWidget(settings)
        self.conditioning_menu = QMenu('Conditioning frames', self.tools_menu)
        guide_action = QWidgetAction(self.conditioning_menu)
        guide_action.setDefaultWidget(self.timeline_settings_scroll)
        self.conditioning_menu.addAction(guide_action)
        self.conditioning_menu.aboutToShow.connect(self.fit_timeline_settings)
        self.shot_options = self.options_button(bar, icon('settings', 'toolbar'), 'Shot properties', owner.shot_sequence_panel.inspector)
        shot_actions = owner.shot_sequence_panel.actions_menu
        self.shot_frame_actions = (
            shot_actions.addAction(icon('previous'), MENU_TEXT['studiocontroller_previous_frame'], lambda: self.step_frame(-1)),
            shot_actions.addAction(icon('next'), MENU_TEXT['studiocontroller_next_frame'], lambda: self.step_frame(1)),
        )
        owner.main_track_label.setFixedWidth(216)
        owner.main_track_label.setMinimumWidth(216)
        owner.main_track_label.setMaximumWidth(216)
        owner.main_track_label.setText('Prompts')
        owner.timeline_navigation.setFixedWidth(138)
        for button in (owner.add_tile,owner.add_text_tile,owner.sync_timeline_button,owner.retime_all_button,owner.add_extension_tile):button.setObjectName('studioActionButton')
        outer.insertWidget(2, warning)
        self.snap_guide = SnapGuide(workspace)
        self.frame_warning = FrameWarning(owner)
        outer.insertWidget(3, self.frame_warning)
        outer.insertWidget(4,workspace,1);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        self.playhead = QFrame(owner.timeline.viewport())
        self.playhead.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.playhead.setStyleSheet('background:#f2c96b;border:0')
        self.playhead.hide()
        owner.timeline.horizontalScrollBar().valueChanged.connect(lambda _: self.update_playhead())
        owner.audio_panel.transport.position_changed.connect(lambda _: self.update_playhead(clock_tick=True))
        from .timeline_sections import TimelineSections
        owner.timeline_sections=TimelineSections(owner,outer,workspace,stack,stack_layout)
        self.transport.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.pan_start = None
        self.project_drop_line = QFrame(root)
        self.project_drop_line.setStyleSheet('background:#68b9ee;border:0')
        self.project_open_zone = QFrame(root)
        self.project_open_zone.setStyleSheet('background:rgba(104,185,238,45);border:2px solid #68b9ee')
        for feedback in (self.project_drop_line, self.project_open_zone):
            feedback.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            feedback.hide()
        QApplication.instance().installEventFilter(self)
        self.update_metrics(owner.settings.value('ui_text_scale', 100, int) / 100)
        self.refresh()

    def options_button(self, toolbar, action_icon, description, content):
        button = QToolButton()
        button.setIcon(action_icon)
        button.setAccessibleName(description)
        button.setToolTip(description)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        action = QWidgetAction(menu)
        action.setDefaultWidget(content)
        menu.addAction(action)
        button.setMenu(menu)
        toolbar.addWidget(button)
        return button

    def supports_conditioning_audio(self):
        return self.owner.workspace_engine != 'minimax_frames' and not self.owner.prompt_only_workspace

    def fit_timeline_settings(self):
        scroll = self.timeline_settings_scroll
        content = scroll.widget()
        content.ensurePolished()
        available = self.tools.screen().availableGeometry()
        width = max(1, min(round(460 * self.scale), available.width() - 16))
        max_height = max(1, available.height() - 16)
        height = content.sizeHint().height()
        scroll.setFixedSize(width, min(max_height, height))

    def update_metrics(self, scale):
        self.scale = scale
        size = round(28 * scale)
        self.transport.setFixedHeight(round(38 * scale))
        self.transport.layout().setContentsMargins(round(4 * scale), 0, round(8 * scale), 0)
        shots = self.owner.shot_sequence_panel
        shots.navigation.setFixedHeight(size)
        shots.navigation.layout().setSpacing(round(4 * scale))
        for button in (*self.frame_buttons, self.preview.play, self.preview.stop, self.add, self.tools,
                       self.audio_options, self.shot_options, self.align_button,
                       self.owner.studio_snap, self.owner.timeline_fit_button, *shots.navigation_buttons):
            button.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
            button.setFixedSize(size, size)
            button.setIconSize(QSize(round(17 * scale), round(17 * scale)))
        self.owner.studio_snap.setFixedWidth(round(42*scale))
        self.owner.studio_snap.setStyleSheet('QToolButton#studioSnap{padding:0 13px 0 2px;} QToolButton#studioSnap::menu-button{width:12px;}')
        self.owner.keyframes_audio_warning.layout().setContentsMargins(round(7 * scale), 1, round(7 * scale), 1)
        dismiss = self.owner.keyframes_audio_warning.findChild(QPushButton)
        dismiss.setFixedSize(size, size)
        self.time.setFixedSize(round(79 * scale), size)
        self.fit_toolbar()

    def eventFilter(self, widget, event):
        kind = event.type()
        command = (self.owner.timeline_keys.keys.get(QKeySequence(event.keyCombination()).toString())
                   if kind == QEvent.Type.KeyPress and hasattr(self.owner, 'timeline_keys') else None)
        if (command in ('back', 'forward')
                and isinstance(widget, QWidget) and widget is QApplication.focusWidget()
                and not QApplication.activeModalWidget() and not QApplication.activePopupWidget()):
            from PySide6.QtWidgets import QAbstractSlider, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit
            owner = self.owner
            dock = owner.timeline_dock
            if ((widget is dock or dock.isAncestorOf(widget) or widget is owner)
                    and not isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit, QComboBox,
                                                QAbstractSpinBox, QAbstractSlider))
                    and dock.isVisible() and not owner.prompt_only_workspace):
                direction = -1 if command == 'back' else 1
                sequence = owner.shot_sequence_panel
                audio = owner.audio_panel.transport
                if sequence.owns_preview:
                    sequence.shots.step_frame(direction)
                    if owner.workspace_engine != "shot_sequence":
                        owner.show_audio_playhead(sequence._pending_position, stepping=True)
                else:
                    if audio.playing:
                        audio.pause()
                    target = max(0, round(audio.position * 24 / 1000) + direction)
                    position = round(min(target, max(0, round(audio.duration * 24 / 1000)-1)) * 1000 / 24)
                    owner.audio_panel.seek(position)
                    owner.show_audio_playhead(position, stepping=True)
                event.accept()
                return True
        if widget is self.transport and kind == QEvent.Type.Resize:
            self.fit_toolbar()
        if kind == QEvent.Type.Resize and widget is self.owner.sequence_options_scroll.viewport():
            self.owner.fit_sequence_options()
        if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.DragLeave, QEvent.Type.Drop):
            return self.project_timeline_drop(widget, event)
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
            if self.owner.timeline_sections.resize_track(widget, event):
                return True
            return self.pan_timeline(widget, event)
        if kind != QEvent.Type.Wheel or not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return False
        dock = self.owner.timeline_dock
        if not isinstance(widget, QWidget) or (widget is not dock and not dock.isAncestorOf(widget)):
            return False
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta:
            self.zoom_at(event.globalPosition().toPoint(), 1.25 ** (delta / 120))
            event.accept()
            return True
        return False

    def clear_project_drop_feedback(self):
        self.project_drop_line.hide()
        self.project_open_zone.hide()

    def project_timeline_drop(self, widget, event):
        owner = self.owner
        area = owner.timeline_dock.widget()
        timeline = owner.timeline
        if (not isinstance(widget, QWidget) or (widget is not area and not area.isAncestorOf(widget))
                or owner.workspace_engine == 'shot_sequence' or owner.prompt_only_workspace):
            return False
        if event.type() == QEvent.Type.DragLeave:
            self.clear_project_drop_feedback()
            self._probe_movie = None
            timeline._clear_drop_state()
            return False
        paths = timeline._project_paths(event)
        position = widget.mapToGlobal(event.position().toPoint())
        viewport = timeline.viewport()
        point = viewport.mapFromGlobal(position)
        movies = timeline._media_paths(event)
        if not paths and len(movies)==1:
            from .revision_store import VIDEO
            from pathlib import Path
            if Path(movies[0]).suffix.lower() not in VIDEO:
                return False
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier and timeline.itemAt(point):
                self.clear_project_drop_feedback()
                return False
            from .revision_video import embedded
            path = movies[0]
            if getattr(self,'_probe_movie',None) != path:
                self._probe_movie = path
                self._movie_known = None
                def probed(valid):
                    if self._probe_movie == path:
                        self._movie_known = valid
                owner.start_disk_job(lambda: bool(embedded(path)),(),probed,lambda _:probed(False),activity=False)
            if self._movie_known is False:
                self.clear_project_drop_feedback()
                return False
            if self._movie_known is None and event.type()!=QEvent.Type.Drop:
                event.acceptProposedAction()
                return True
            paths = movies
        elif not paths or not all(path.casefold().endswith('.ltxd') for path in paths):
            return False
        brackets = owner.extension_brackets
        ruler_bottom = owner.ruler.mapToGlobal(QPoint(0, owner.ruler.height())).y()
        lane_top = brackets.mapToGlobal(QPoint(0, round(16 * self.scale))).y() if brackets.isVisible() else (
            timeline.viewport().mapToGlobal(QPoint()).y())
        top_edge = max(ruler_bottom, lane_top)
        edge = area.mapFromGlobal(QPoint(position.x(), top_edge)).y()
        opens_project = not timeline.count() or position.y() < top_edge
        if event.type() == QEvent.Type.Drop:
            self.clear_project_drop_feedback()
            timeline._clear_drop_state()
            index = timeline.project_insertion_index(point) if timeline.count() else 0
            insert, target = timeline.drop_target(point)
            target_group = target.data(Qt.UserRole + 1) if target else None
            scope = owner.workspace_revision,owner.current_project_id,owner._edit_serial
            def route(valid):
                if scope != (owner.workspace_revision,owner.current_project_id,owner._edit_serial):
                    return
                if not valid:
                    timeline.files_dropped.emit(paths, insert, target_group, None)
                elif opens_project:
                    owner.project_files_dropped(paths)
                else:
                    timeline.project_groups_dropped.emit(paths,index)
            if movies and self._movie_known is None:
                owner.start_disk_job(lambda: bool(embedded(paths[0])),(),route,lambda _:route(False),activity=False)
            else:
                route(True)
            self._probe_movie = None
        elif opens_project:
            timeline._clear_drop_state()
            self.project_drop_line.hide()
            self.project_open_zone.setGeometry(0, 0, area.width(), max(1, edge))
            self.project_open_zone.show()
            self.project_open_zone.raise_()
        else:
            self.project_open_zone.hide()
            viewport = timeline.viewport()
            index = timeline.project_insertion_index(viewport.mapFromGlobal(position))
            x = viewport.mapTo(area, QPoint(timeline.drop_indicator_x(index), 0)).x()
            width = max(2, round(3 * self.scale))
            bottom = owner.timeline_sections.viewport.mapTo(area, QPoint(0, owner.timeline_sections.viewport.height())).y()
            self.project_drop_line.setGeometry(x - width // 2, edge, width, max(1, bottom - edge))
            self.project_drop_line.show()
            self.project_drop_line.raise_()
        event.acceptProposedAction()
        return True

    def pan_timeline(self, widget, event):
        kind = event.type()
        middle = Qt.MouseButton.MiddleButton
        if self.pan_start is not None:
            if kind == QEvent.Type.MouseButtonRelease and event.button() == middle:
                self.pan_start = None
                return True
            if kind == QEvent.Type.MouseMove:
                if not event.buttons() & middle:
                    self.pan_start = None
                    return False
                origin, horizontal, vertical, left, top = self.pan_start
                delta = event.globalPosition().toPoint() - origin
                horizontal.setValue(left - delta.x())
                vertical.setValue(top - delta.y())
                return True
        if kind != QEvent.Type.MouseButtonPress or event.button() != middle or not isinstance(widget, QWidget):
            return False
        owner = self.owner
        if owner.workspace_engine == 'shot_sequence':
            timeline = lanes = owner.shot_sequence_panel.shots
        else:
            timeline, lanes = owner.timeline, owner.timeline_sections.viewport
        if widget not in (owner.ruler, lanes) and not lanes.isAncestorOf(widget):
            return False
        horizontal, vertical = timeline.horizontalScrollBar(), lanes.verticalScrollBar()
        self.pan_start = (event.globalPosition().toPoint(), horizontal, vertical,
                          horizontal.value(), vertical.value())
        return True

    def zoom_at(self, pointer, factor):
        o = self.owner
        sequence = o.workspace_engine == 'shot_sequence'
        timeline = o.shot_sequence_panel.shots if sequence else o.timeline
        viewport = timeline.viewport()
        gutter = timeline.LEFT if sequence else 0
        x = max(0, min(viewport.width() - gutter, viewport.mapFromGlobal(pointer).x() - gutter))
        bar = timeline.horizontalScrollBar()
        scale = timeline.scale if sequence else o.pixels_per_second
        time = max(0, (bar.value() + x) / max(.1, scale))
        self.adjust_zoom(factor)
        updated_scale = timeline.scale if sequence else o.pixels_per_second
        bar.setValue(round(time * updated_scale - x))

    def capture_timeline_view(self):
        owner=self.owner
        if owner.workspace_engine=='shot_sequence':
            timeline=owner.shot_sequence_panel.shots
            return dict(scale=timeline.scale,left=timeline.horizontalScrollBar().value()/max(.001,timeline.scale))
        viewport=owner.timeline.viewport()
        x=owner.ruler.mapFromGlobal(viewport.mapToGlobal(QPoint())).x()
        return dict(scale=owner.pixels_per_second,left=owner.ruler.time_at(x))

    def restore_timeline_view(self,state):
        owner=self.owner;scale=float(state['scale'])
        # Freeze the visible zoom during a mode change; the user can request
        # Auto fit again explicitly after choosing the new representation.
        if owner.workspace_engine=='shot_sequence':
            timeline=owner.shot_sequence_panel.shots
            timeline._fit=False;timeline.scale=scale;timeline.resize_canvas()
            timeline.horizontalScrollBar().setValue(round(state['left']*scale))
        else:
            owner.timeline_fit_mode=False;owner.pixels_per_second=scale
            previous=owner.timeline_scale.blockSignals(True)
            owner.timeline_scale.setMaximum(max(owner.timeline_scale.maximum(),math.ceil(scale)))
            owner.timeline_scale.setValue(round(scale));owner.timeline_scale.blockSignals(previous)
            owner.ruler.set_scale(scale);owner.update_timeline_layout(geometry_only=True)
            timeline=owner.timeline
            x=timeline.viewport().mapFromGlobal(owner.ruler.mapToGlobal(QPoint(round(owner.ruler.x_at(state['left'])),0))).x()
            timeline.horizontalScrollBar().setValue(timeline.horizontalScrollBar().value()+x)
        owner.sync_audio_timeline()

    def fit_toolbar(self):
        compact = self.transport.width() < round(550 * self.scale)
        owner = self.owner
        narrow = self.transport.width() < round(430 * self.scale)
        self.transport.layout().setSpacing(round((3 if narrow else 6) * self.scale))
        self.time.setFixedWidth(round((57 if narrow else 79) * self.scale))
        for button in self.frame_buttons:
            button.setVisible(not narrow)
        for action in self.shot_frame_actions:
            action.setVisible(narrow)
        for button, action in owner.shot_sequence_panel.zoom_menu_actions:
            button.setVisible(not narrow)
            action.setVisible(narrow)
        owner.studio_snap.setToolTip('Timeline snapping · ' + ('On' if owner.studio_snap.isChecked() else 'Off · individual frames') + ' · arrow opens snap settings')
        owner.timeline_scale.setVisible(not compact)
        for label in owner.timeline_navigation.findChildren(QLabel):
            label.setVisible(not compact)
        owner.timeline_navigation.setFixedWidth(round((28 if compact else 178) * self.scale))

    def in_editing_preview(self):
        return getattr(self.owner, '_editing_preview', False) or self.owner.shot_sequence_panel.owns_preview

    def update_editing_time(self, position):
        if self.in_editing_preview():
            self.set_time(position)
            self.preview.update_embedded_position(position, self.owner.audio_panel.transport.duration)
        if self.preview.fullscreen_window.isVisible() and self.owner.shot_sequence_panel.owns_preview:
            self.update_fullscreen_sequence(position)

    def update_preview_time(self, position, duration):
        if self.preview._rendering:return
        if getattr(self.owner, '_queue_preview', False) or getattr(self.owner,'_clip_preview',False):
            self.set_time(position)
            self.preview.update_embedded_position(position, duration)
            if self.preview.fullscreen_window.isVisible():
                self.preview.fullscreen_window.update_position(position, duration)
            return
        if not self.in_editing_preview():
            span = self.owner.completed_preview_timeline_span()
            if span is not None:
                mapped = min(span[0] + position, span[1])
                self.owner.audio_panel.transport.position = mapped
                self.owner.audio_panel.transport.position_changed.emit(mapped)
                self.set_time(mapped)
            else:
                self.set_time(position)
            self.preview.update_embedded_position(position, duration)
        else:
            audio = self.owner.audio_panel.transport
            self.preview.update_embedded_position(audio.position, audio.duration)
        if self.preview.fullscreen_window.isVisible():
            if self.owner.shot_sequence_panel.owns_preview:
                self.update_fullscreen_sequence(self.owner.audio_panel.transport.position)
            else:
                self.preview.fullscreen_window.update_position(position, duration)

    def update_fullscreen_sequence(self, position):
        sequence = self.owner.shot_sequence_panel
        duration = sequence._plan.count / 24 if sequence._plan else sequence.shots.total
        self.preview.fullscreen_window.update_position(position, round(duration * 1000))

    def seek_fullscreen(self, position):
        owner = self.owner
        cast = getattr(owner, 'cast_preview', None)
        if cast and cast.command('seek', position / 1000):
            return
        if self.in_editing_preview():
            owner.audio_panel.seek(owner.cast_display_position(position), audible=True)
        else:
            self.preview.seek_to(position)

    def set_time(self, milliseconds):
        self.display_position = milliseconds
        if not self.time.hasFocus() or not self.time.isModified():
            self.time.setText(f'{milliseconds / 1000:.3f}')
        self.time.setToolTip('Editing playhead (seconds)' if self.in_editing_preview() else 'Current video position (seconds)')

    def seek_time_field(self):
        if not self.time.hasAcceptableInput():
            self.time.setText(f'{self.display_position / 1000:.3f}')
            return
        position = round(float(self.time.text()) * 1000)
        self.time.setModified(False)
        if position != self.display_position:
            self.seek_transport(position)

    def seek_transport(self, position):
        owner = self.owner
        if self.preview._rendering:
            owner.activate_editing_preview();owner.audio_panel.seek(position);return
        if getattr(owner, '_queue_preview', False) or getattr(owner,'_clip_preview',False):
            owner.timeline_preview.seek_player(position)
            return
        span = owner.completed_preview_timeline_span()
        if span is not None and not self.in_editing_preview():
            owner.timeline_preview.seek_player(max(0, min(position, span[1]) - span[0]))
            return
        cast = getattr(owner, 'cast_preview', None)
        cast_position = position - owner.cast_display_position(0)
        if cast and cast_position >= 0 and cast.command('seek', cast_position / 1000):
            return
        if self.in_editing_preview() or not self.preview.pending_preview_path:
            owner.audio_panel.seek(position)
        else:
            owner.timeline_preview.seek_player(position)

    def step_frame(self, direction):
        position = round(self.display_position * 24 / 1000)
        target = round(max(0, position + direction) / 24 * 1000)
        if self.owner.shot_sequence_panel.owns_preview:
            self.owner.shot_sequence_panel.step_sequence(target)
        else:
            self.seek_transport(target)

    def _sync_scrollbar(self):
        owner=self.owner
        bar=owner.shot_sequence_panel.shots.horizontalScrollBar() if owner.workspace_engine=='shot_sequence' else owner.timeline.horizontalScrollBar()
        bottom=owner.timeline_bottom_scroll
        if owner.workspace_engine != 'shot_sequence' and not owner.audio_panel.scroll.isHidden() and not owner.timeline_fit_mode:
            maximum = owner.audio_panel.scroll.horizontalScrollBar().maximum()
            if maximum > bar.maximum():
                bar.setMaximum(maximum)
        bottom.blockSignals(True)
        bottom.setRange(bar.minimum(),bar.maximum());bottom.setPageStep(bar.pageStep());bottom.setValue(bar.value())
        bottom.blockSignals(False)
        bottom.setVisible(bar.maximum()>bar.minimum())

    def save_snap_setting(self, key, enabled):
        self.owner.settings.setValue(key, enabled)
        self.owner.queue_settings_sync()

    def set_snap(self, enabled):
        self.save_snap_setting('timeline_snap', enabled)
        if not enabled and hasattr(self, 'snap_guide'):
            self.snap_guide.hide()
        if hasattr(self, 'scale'):
            self.fit_toolbar()

    def jump(self, previous):
        owner=self.owner;position=owner.audio_panel.transport.position/1000;boundaries=[0.]
        for segment in owner.segments:boundaries.append(boundaries[-1]+segment.duration)
        candidates=[x for x in boundaries if x<position-.01] if previous else [x for x in boundaries if x>position+.01]
        value=(max(candidates) if previous else min(candidates)) if candidates else (0 if previous else boundaries[-1])
        owner.audio_panel.seek(round(value*1000))

    def update_playhead(self, *, clock_tick=False):
        o = self.owner
        if not hasattr(self, 'playhead'):
            return
        point = o.ruler.mapToGlobal(QPoint(round(o.ruler.x_at(o.ruler.playhead or 0)), 0))
        viewport = o.timeline.viewport()
        x = viewport.mapFromGlobal(point).x()
        visible = o.ruler.playhead is not None and 0 <= x < viewport.width()
        self.playhead.setGeometry(x, 0, 1, viewport.height())
        self.playhead.setVisible(visible)
        if not clock_tick:
            self.playhead.raise_()
        lanes = [self.dialogue]
        if hasattr(o, 'timeline_sections'):
            lanes.append(o.timeline_sections.empty_lane_space)
        for lane in lanes:
            if not lane.isVisible():
                continue
            position = lane.mapFromGlobal(point).x()
            previous = getattr(lane, '_painted_head_x', None)
            lane._painted_head_x = position
            if not clock_tick or previous is None:
                lane.update()
            elif previous != position:
                lane.update(previous-1, 0, 3, lane.height())
                lane.update(position-1, 0, 3, lane.height())

    def populate_add_menu(self):
        o = self.owner
        menu = self.add_menu
        menu.clear()
        if not o.prompt_only_workspace and (o.workspace_engine.startswith('minimax') or o.video_extensions
                                            or (o.workspace_engine == 'shot_sequence' and o.segments)):
            from .timeline_commands import execute
            from .timeline_keys import hint
            action = menu.addAction('Add empty group', lambda: execute(o, 'insert'))
            hint(action, o, 'insert').setEnabled(not o.ai_busy)
        if o.workspace_engine == 'shot_sequence':
            menu.addAction(MENU_TEXT['studiocontroller_add_shots'], o.shot_sequence_panel.choose)
            menu.addAction(MENU_TEXT['studiocontroller_add_collection_previews'], o.shot_sequence_panel.add_collection_movies)
        else:
            kinds = o.timeline_media_kinds()
            if kinds:
                label = 'Add image or video…'
                if kinds == {'video'}:
                    label = 'Add video…'
                elif kinds == {'image'}:
                    label = 'Add image…'
                menu.addAction(label, o.add_media)
            menu.addAction(MENU_TEXT['studiocontroller_add_text_segment'], o.add_text_segment)
            if not o.prompt_only_workspace:
                menu.addAction(MENU_TEXT['studiocontroller_add_linked_project_group'], lambda: o.timeline_groups.choose_link())
            if not o.add_extension_tile.isHidden():
                menu.addAction(MENU_TEXT['studiocontroller_add_video_extension'], o.add_video_extension)
            menu.addAction(MENU_TEXT['studiocontroller_add_dialogue_cue'], lambda: self.dialogue.add_cue())
            menu.addAction(MENU_TEXT['studiocontroller_add_subtitle_cue'], lambda: self.dialogue.add_cue(True))
        if not o.prompt_only_workspace:
            menu.addAction(MENU_TEXT['studiocontroller_add_audio'], o.audio_panel.choose)

    def populate_tools_menu(self):
        menu = self.tools_menu
        menu.clear()
        owner = self.owner
        menu.addAction(MENU_TEXT['studiocontroller_previous_frame'], lambda: self.step_frame(-1))
        menu.addAction(MENU_TEXT['studiocontroller_next_frame'], lambda: self.step_frame(1))
        menu.addAction(MENU_TEXT['studiocontroller_zoom_in'], lambda: self.adjust_zoom(1.25))
        menu.addAction(MENU_TEXT['studiocontroller_zoom_out'], lambda: self.adjust_zoom(.8))
        menu.addAction(MENU_TEXT['studiocontroller_previous_clip_boundary'], lambda: self.jump(True))
        menu.addAction(MENU_TEXT['studiocontroller_next_clip_boundary'], lambda: self.jump(False))
        for button in owner.add_tile_wrap.findChildren(QPushButton):
            if button in (owner.add_tile, owner.add_text_tile, owner.add_extension_tile) or button.isHidden():
                continue
            action = menu.addAction(button.icon(), button.accessibleName() or button.toolTip(), button.click)
            action.setEnabled(button.isEnabled())
        if not owner.conditioning_guide.isHidden():
            menu.addMenu(self.conditioning_menu)

    def adjust_zoom(self, factor):
        owner = self.owner
        if owner.workspace_engine == 'shot_sequence':
            owner.shot_sequence_panel.shots.zoom(factor)
        else:
            scale = max(1, min(500, round(owner.pixels_per_second * factor)))
            owner.timeline_scale.setMaximum(max(owner.timeline_scale.maximum(), scale))
            owner.timeline_scale.setValue(scale)

    def refresh(self):
        self.frame_warning.refresh()
        self.dialogue.setVisible(self.owner.workspace_engine!='shot_sequence' and not self.owner.prompt_only_workspace)
        length=sum(self.owner.grouped_sequence.display_durations()) if hasattr(self.owner,'grouped_sequence') and self.owner.grouped_sequence.enabled else self.owner.total_duration()
        self.range.setText(f'0.00s – {length:.2f}s')
        self.dialogue.refresh()
        sequence = self.owner.workspace_engine == 'shot_sequence'
        self.update_playhead()
        self.owner.shot_sequence_panel.navigation.setVisible(sequence)
        self.owner.ruler.setVisible(not sequence)
        self.owner.ruler_spacer.setVisible(not sequence)
        self.owner.timeline_navigation.setVisible(not sequence)
        self.owner.studio_snap.setVisible(not self.owner.prompt_only_workspace)
        self.align_button.setVisible(not self.owner.prompt_only_workspace)
        self.tools.setVisible(not sequence)
        self.audio_options.setVisible(self.supports_conditioning_audio())
        self.shot_options.setVisible(sequence)
        self.fit_toolbar()
        if hasattr(self.owner,'timeline_bottom_scroll'):self._sync_scrollbar()
        for index in range(self.owner.timeline.count()):
            card=self.owner.timeline.itemWidget(self.owner.timeline.item(index))
            if hasattr(card,'studio_prompt'):card.studio_prompt.setText(card.segment.prompt)
            if hasattr(card,'studio_quote'):card.studio_quote.setText(dialogue(card.segment.prompt))


STUDIO_STYLE += '''
#timelineShell{background:#1b1d23;border:1px solid #303343;border-radius:8px}
#studioActionRail{background:#1c1e26;border-left:1px solid #303444}
#audioTimelinePanel{background:#191d22;border:1px solid #185755;border-radius:8px}
#mainTrackLabel{background:transparent}
#studioDialoguePanel QLabel{background:transparent}
#studioDialoguePanel #studioSpeaker{background:#282344}
#studioClipTime{font-size:9px}
'''


def paint_track_grip(painter, x, bottom):
    painter.setPen(QColor('#6d8997'))
    for delta in (5, 3):
        painter.drawLine(x - 5, bottom - delta, x + 5, bottom - delta)


def paint_timeline_grid(painter, bounds, origin, scale):
    if bounds.isEmpty() or scale <= 0:
        return
    step = max(1, math.ceil(48 / scale))
    first = max(0, math.ceil((bounds.left() - origin) / scale / step) * step)
    last = math.floor((bounds.right() - origin) / scale)
    painter.setPen(QColor('#2c3d46'))
    for second in range(first, last + 1, step):
        x = origin + second * scale
        painter.drawLine(QRectF(x, bounds.y(), 0, bounds.height()).topLeft(),
                         QRectF(x, bounds.y(), 0, bounds.height()).bottomLeft())


def paint_audio(canvas, event):
    from .audio_tracks import AUDIO_TINTS, FINAL_ONLY
    panel=canvas.panel;p=QPainter(canvas);p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillRect(event.rect(),QColor('#141e23'))
    left,scale=panel.left,panel.scale;visible=panel.timeline_scroll.horizontalScrollBar().value();right=visible+panel.timeline_scroll.viewport().width()
    colors=('#2dd4bf','#c084fc','#fbbf24');lanes=panel.lane_count
    p.fillRect(QRectF(visible,0,right-visible,canvas.TOP),QColor('#111b20'))
    selected = panel.current()
    selected_row = canvas.row_for(selected) if selected else -1
    for lane in range(lanes):
        p.fillRect(QRectF(visible,canvas.lane_y(lane),right-visible,canvas.lane_height(lane)),QColor('#254353' if lane == selected_row else '#19262d' if lane%2==0 else '#142027'))
    paint_timeline_grid(p, QRectF(visible + left, canvas.TOP, right - visible - left,
                                  canvas.height() - canvas.TOP), canvas.x_at(0), scale)

    solo=panel.solo_active
    p.save()
    p.setClipRect(QRectF(visible + left, 0, max(0, right - visible - left), canvas.height()))
    for clip in panel.display_clips:
        if getattr(panel,'studio_filter',None) is not None and clip.lane%3!=panel.studio_filter:continue
        rect=canvas.clip_rect(clip)
        if not rect.intersects(QRectF(event.rect())) or rect.right()<visible or rect.left()>right:continue
        color=QColor(colors[clip.lane%3]);muted=clip.muted or (solo and not clip.solo) or (not panel.enabled.isChecked() and not hasattr(clip,'_source_shot_id'))
        custom = not hasattr(clip, '_source_shot_id')
        if custom:
            strength_display = 60 if clip.regeneration == FINAL_ONLY else clip.regeneration
            color = QColor(AUDIO_TINTS[clip.regeneration])
        if muted:color=QColor('#64748b')
        fill=QColor(color)
        fill.setAlpha(round(79 - .63 * strength_display) if custom and not muted else 24)
        if clip is selected:
            fill.setAlpha(max(105, fill.alpha()))
        p.setPen(QPen(color,1.5));p.setBrush(fill);p.drawRoundedRect(rect.adjusted(1,1,-1,-1),5,5)
        p.save()
        p.setClipRect(rect.adjusted(6, 2, -6, -2),Qt.ClipOperation.IntersectClip)
        show_name = rect.width() >= 68
        if show_name:
            label = p.fontMetrics().elidedText(clip.name, Qt.TextElideMode.ElideRight, int(rect.width()) - 16)
            p.setPen(color.lighter(145))
            p.drawText(QRectF(rect.x()+8, rect.y()+13, rect.width()-16, 16),
                       Qt.AlignmentFlag.AlignVCenter, label)
        middle = round(rect.center().y())
        p.setPen(QPen(QColor(color.red(),color.green(),color.blue(),110),1));p.drawLine(round(rect.left()),middle,round(rect.right()),middle)
        wave = QColor(color)
        if custom and not muted:
            wave.setAlpha(round(255 - 1.45 * strength_display))
        p.setPen(QPen(wave,1.5));normalizer=max(.001,max(clip.peaks,default=1))
        first = int(rect.left()) + 12
        start = first + 4 * max(0, (max(visible, event.rect().left()) - first) // 4)
        end = min(int(rect.right()) - 8, right, event.rect().right() + 2)
        pixels = range(start, end, 4)
        ruler = canvas.project_ruler()
        if ruler is not None:
            origin = canvas.ruler_origin(ruler)
            sample_times = ruler.times_at(x-origin for x in pixels)
        else:
            sample_times = ((x-left)/scale for x in pixels)
        for x, seconds in zip(pixels, sample_times):
            local = max(0., seconds - clip.start_frame/24)
            index = int((clip.trim_start/24 + local)/clip.source_duration * len(clip.peaks))
            peak=clip.peaks[min(len(clip.peaks)-1,max(0,index))] if clip.peaks else 0
            height=max(1,min(1,peak/normalizer)*(rect.height()*(.21 if show_name else .39)));p.drawLine(QRectF(x,middle-height,0,height*2).topLeft(),QRectF(x,middle-height,0,height*2).bottomLeft())
        p.restore()
        if hasattr(clip,'_source_shot_id'):
            from .shot_timeline import paint_blend_count
            for frames,incoming in ((clip._overlap_frames,True),(clip._out_overlap_frames,False)):
                if not frames:continue
                x=canvas.x_at((clip.start_frame if incoming else clip.end_frame-frames)/24)
                stop=canvas.x_at((clip.start_frame+frames if incoming else clip.end_frame)/24)
                fade=QRectF(x,rect.top(),stop-x,rect.height())
                p.fillRect(fade,QColor(234,185,101,40));p.setPen(QPen(QColor('#e7b46c'),1))
                p.drawLine(fade.bottomLeft() if incoming else fade.topLeft(),fade.topRight() if incoming else fade.bottomRight())
                paint_blend_count(p,fade,frames)
        paint_frame_positions(p, rect, clip.start_frame, clip.end_frame, clip.name)
        paint_trim_labels(p, rect, clip.trim_start, clip.trim_start+clip.duration_frames, clip.source_frames)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(color)
        p.drawRoundedRect(QRectF(rect.left(),rect.top(),6,rect.height()),3,3);p.drawRoundedRect(QRectF(rect.right()-6,rect.top(),6,rect.height()),3,3)

    if selected and (getattr(panel, 'studio_filter', None) in (None, selected.lane % 3)):
        rect = canvas.clip_rect(selected)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor('#061820'), 4))
        p.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 4, 4)
        p.setPen(QPen(QColor('#a0f6ff'), 2))
        p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 4, 4)

    position=canvas.x_at(canvas.playhead_seconds())
    p.setPen(QPen(QColor('#f2c96b'),1));p.drawLine(QRectF(position,0,0,canvas.height()).topLeft(),QRectF(position,0,0,canvas.height()).bottomLeft())

    if canvas.drop_active or (canvas.drag and canvas.drag[-1] == 'move'):
        row = len(canvas.drag_rows) if canvas.drag else lanes
        y = canvas.lane_y(row)
        tint = QColor('#48d8c2')
        tint.setAlpha(42 if canvas.drop_active else 15)
        p.fillRect(QRectF(visible+left, y, right-visible-left, canvas.ROW), tint)
        if not canvas.drop_active or not canvas.drag:
            p.setPen(QColor('#8edbce'))
            p.drawText(QRectF(visible+left+8, y, right-visible-left, canvas.ROW*.55),
                       Qt.AlignmentFlag.AlignVCenter, '+ New audio track')
    if not panel.display_clips and not canvas.drop_active:
        p.setPen(QColor('#78859d'));p.drawText(QRectF(left+12,canvas.TOP,canvas.width()-left-25,canvas.ROW),Qt.AlignmentFlag.AlignVCenter,'Add dialogue, ambience / SFX, or music to display decoded waveforms.')

    p.restore()
    p.fillRect(QRectF(visible, 0, left, canvas.height()), QColor('#142027'))
    for lane in range(lanes):
        y=canvas.lane_y(lane);height=canvas.lane_height(lane)
        if lane == selected_row:
            p.fillRect(QRectF(visible, y, left, height), QColor('#254353'))
            p.fillRect(QRectF(visible, y, 3, height), QColor('#a0f6ff'))
        color=QColor(colors[lane%3]);p.setPen(color)
        p.drawText(QRectF(visible+5,y,left-5,height),Qt.AlignmentFlag.AlignVCenter,f'A{lane+1}')
        for area,label,key in zip(canvas.header_buttons(lane),('M','S'),('muted','solo')):
            area.translate(visible, 0)
            active=any(getattr(c,key,False) for c in panel.display_clips if c.lane==canvas.lane_key(lane))
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#155e59' if active else '#2b303c'));p.drawRoundedRect(area,3,3)
            p.setPen(QColor('#a5dcd6' if active else '#94a3b8'));p.drawText(area,Qt.AlignmentFlag.AlignCenter,label)
        paint_track_grip(p, visible + left - 13, y + height)


def style_audio(panel, header, row):
    """Keep AudioTimelinePanel, AudioTransport, AudioClip and archive/export routes."""
    panel.canvas.TOP=0
    panel.canvas.ROW=round(32 * max(.75, min(2, panel.owner.settings.value("ui_text_scale", 100, int) / 100)))
    panel.studio_filter=None
    panel.play.hide();panel.time.hide();panel.add.hide();panel.summary.hide()
    panel.handle.hide();panel.collapse.hide()
    title = next((label for label in header.findChildren(QLabel) if label.text() == 'AUDIO'), None)
    if title:
        title.hide()
    panel.setMinimumWidth(315)
    panel.enabled.setText('Conditioning audio')
    row.addStretch()
    track_filter = QComboBox()
    track_filter.setObjectName('studioFilter')
    track_filter.setToolTip('Filter conditioning audio lanes')
    for label, lane in (('All tracks', None), ('Dialogue', 0), ('SFX', 1), ('Music', 2)):
        track_filter.addItem(label, lane)

    def filter_tracks():
        panel.studio_filter = track_filter.currentData()
        panel.canvas.update()

    track_filter.currentIndexChanged.connect(filter_tracks)
    row.addWidget(track_filter)

    properties = QPushButton('Clip properties')
    properties.setEnabled(False)
    properties.clicked.connect(panel.show_clip_properties)
    panel.properties_button = properties
    row.addWidget(properties)
    panel.edit_controls.hide()

    from PySide6.QtWidgets import QSlider
    monitor = QToolButton()
    monitor.setText('Volume')
    monitor.setAccessibleName('Audio monitor volume')
    monitor.setToolTip('Audio monitor volume')
    monitor.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(monitor)
    volume = QSlider(Qt.Orientation.Horizontal)
    volume.setRange(0, 100)
    volume.setValue(80)
    volume.setMinimumWidth(120)
    volume.setAccessibleName('Audio monitor volume')
    volume.valueChanged.connect(lambda value: panel.transport.set_volume(value / 100))
    action = QWidgetAction(menu)
    action.setDefaultWidget(volume)
    menu.addAction(action)
    monitor.setMenu(menu)
    row.addWidget(monitor)
    row.setContentsMargins(4, 2, 4, 2)
    row.setSpacing(4)
    panel.body.show()


# Timeline-only reference presentation. Transport/snap, caches and controllers
# retain their current styling and behavior.
STUDIO_STYLE += """
#timelineShell{background:#11191d;border:1px solid #354047;border-radius:0;padding:0}
#timeline{background:#11191d;border:0;padding:0}
#studioStack{background:#292929}
#studioActionRail{background:#192329;border-left:1px solid #354047}
#studioActionButton{background:#1b2e38;border:1px solid #385667;color:#b7dcef;border-radius:3px}
#segmentCard,#segmentCard[kind="text"]{background:#252728;border:1px solid #47545c;border-radius:0}
#segmentCard[selected="true"],#segmentCard[kind="text"][selected="true"]{background:#192a33;border:1px solid #82bacf}
#segmentCardBody{background:#252728;border:0}
#segmentPreview{background:#17191a;color:#e1e8ec;border:0;border-radius:0}
#mediaBadge{background:#e5e5e5;color:#262626;font-weight:bold;padding:1px 3px}
#roleBadge{background:#36393a;color:#eee;border:0;border-radius:0;padding:1px 4px;font-size:11px}
#tileDelete{background:#36393a;color:#eee;border:0;border-radius:0;padding:0}
#tileTitle{background:transparent;color:#b7d5e3;font-size:10px}
#tileDuration,#tileStartTime{background:transparent;color:#85acbd;font-size:9px}
#studioDialoguePanel{background:#192126;border:1px solid #354047;border-radius:0}
#studioDialogueTitle{color:#a6c9d9;background:transparent}
#studioDialogueCue{background:#1b242a;border:1px solid #3d4b54;border-radius:0}
#studioDialogueBadge,#studioDialoguePanel #studioSpeaker{background:#2b353c;color:#bfd4df;border:1px solid #47545d;border-radius:2px}
#studioDialogueText{color:#d3e0e7}
#audioTimelinePanel{background:#292929;border:0;border-radius:0}
#studioAudioTitle{background:transparent;color:#8edbce}
#studioFilter{background:#28333a;color:#b9ced9;border:1px solid #42515b;border-radius:2px;padding:1px 4px}
#studioFilter:checked{background:#24463f;color:#b6e5d6;border-color:#527d70}
#conditioningGuide{background:#141d21;border:1px solid #42525b;border-radius:0}
"""
