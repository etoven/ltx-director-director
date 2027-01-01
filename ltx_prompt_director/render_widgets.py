"""Compact queue cards and transient rendering overlays for project thumbnails."""
from .menu_strings import MENU_TEXT, REFRESH
from math import cos, sin, pi
from pathlib import Path
import sys
import time
import base64
from html import escape
from functools import lru_cache
from PySide6.QtCore import (QEasingCurve, Qt, QRect, QRectF, QSize, QTimer, QProcess,
                            QMimeData, QUrl, Signal)
from PySide6.QtGui import QColor, QFont, QIcon, QPen, QPainter, QPainterPath, QPixmap, QDrag, QDesktopServices
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QStyledItemDelegate, QStyleOptionViewItem, QStyle, QVBoxLayout, QWidget, QMessageBox, QMenu, QInputDialog, QLineEdit, QSlider, QStyleOptionSlider)
from .motion import Motion
from .preview_reveal import loading_shimmer
from .render_queue import ACTIVE_STATES, RenderJob
from .local_widgets import progress_text
from .render_stages import display_stage, ROWS, FRAMES, FRAME_MS
from .file_dialogs import choose_document_save


def render_icon(name):
    return QIcon(str(Path(__file__).parent/'assets'/('render-'+name+'.svg')))


@lru_cache(maxsize=16)
def metric_image(name):
    cast = ('sequence', 'step', 'layer', 'percent', 'remaining', 'total')
    art = ('shot', 'group', 'fl2va', 'ref2va', 'model', 'image', 'video', 'audio')
    sheet, names, cols, rows = ('cast-metrics.png', cast, 6, 1) if name in cast else ('render-metrics.png', art, 4, 2)
    pix = QPixmap(str(Path(__file__).parent / 'assets' / sheet))
    index = names.index(name)
    w, h = pix.width() // cols, pix.height() // rows
    return pix.copy((index % cols)*w, (index // cols)*h, w, h)


@lru_cache(maxsize=24)
def tile_symbol(name, color='#aab2c0'):
    """Draw the small outline symbols on a high-resolution transparent surface."""
    image = QPixmap(72, 72)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(3, 3)
    painter.setPen(QPen(QColor(color), 1.65, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if name == 'timeline':
        painter.drawLine(2, 4, 22, 4)
        painter.drawRoundedRect(QRectF(3, 8, 11, 4), 1, 1)
        painter.drawRoundedRect(QRectF(10, 16, 11, 4), 1, 1)
        painter.drawLine(7, 2, 7, 21)
    elif name == 'model':
        painter.drawRoundedRect(QRectF(5,5,14,14), 2, 2)
        painter.drawRect(9,9,6,6)
        for i in (8,12,16):
            for edge, start in ((5,2),(19,22)):
                painter.drawLine(i,start,i,edge)
                painter.drawLine(start,i,edge,i)
    elif name in ('video','shot'):
        painter.drawRoundedRect(QRectF(3,9,18,11),2,2)
        painter.drawLine(3,8,20,3)
        for x in (5,11,17):
            painter.drawLine(x,10,x-2,13)
    elif name in ('total','percent'):
        if name == 'total':
            painter.drawEllipse(4,6,16,16)
            painter.drawLine(9,2,15,2)
            painter.drawLine(12,6,12,2)
            painter.drawLine(12,14,12,9)
        else:
            painter.drawArc(3,4,18,18,-35*16,250*16)
            painter.drawLine(12,14,17,9)
    elif name == 'step':
        for x, height in ((5,5),(10,11),(15,8),(20,16)):
            painter.drawLine(x,20,x,20-height)
    else:
        painter.drawRoundedRect(QRectF(3,4,18,16),2,2)
        painter.drawEllipse(6,7,4,4)
        painter.drawLine(4,18,13,11)
        painter.drawLine(13,11,20,17)
        if name in ('fl2va','ref2va'):
            painter.drawLine(15,20,18,23)
            painter.drawLine(18,23,23,17)
    painter.end()
    return image


@lru_cache(maxsize=1)
def stage_sheet():
    return QPixmap(str(Path(__file__).parent / 'assets' / 'render-stages.png'))


def video_details(request):
    from .local_generation import video_request_frames
    return (f"{request['width']} × {request['height']} · "
            f"{request['duration']:.2f}s ({video_request_frames(request)}f) · {request['steps']} steps")


def clock_text(seconds):
    minutes, seconds = divmod(max(0, round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours}:{minutes:02}:{seconds:02}' if hours else f'{minutes}:{seconds:02}'


def paint_render_overlay(painter,image,job,position,phase,font,scale):
    s=lambda n:max(1,round(n*scale))
    painter.save();painter.setRenderHint(painter.RenderHint.Antialiasing);painter.setClipRect(image)
    painter.fillRect(image,QColor(5,14,22,135))
    color=QColor('#e5b866' if job.state=='Waiting' else '#77d4e5')
    center=image.center();center.setY(center.y()-s(8));radius=s(12)
    for i in range(12):
        fade=QColor(color);fade.setAlpha(45+int(210*((i-phase)%12)/11))
        pen=QPen(fade,s(2));pen.setCapStyle(Qt.PenCapStyle.RoundCap);painter.setPen(pen)
        angle=i*pi/6
        painter.drawLine(center.x()+int(cos(angle)*radius*.6),center.y()+int(sin(angle)*radius*.6),center.x()+int(cos(angle)*radius),center.y()+int(sin(angle)*radius))
    source=QRect(image.right()-s(25),image.y()+s(4),s(21),s(21))
    painter.setBrush(QColor('#152532'));painter.setPen(QColor('#405768'));painter.drawRoundedRect(source,s(4),s(4))
    render_icon('local' if job.source=='network' else job.source).paint(painter,source.adjusted(s(2),s(2),-s(2),-s(2)))
    label=job.state+(' · '+str(position) if job.state=='Waiting' else '')
    font=QFont(font);font.setPixelSize(s(12));painter.setFont(font)
    width=min(image.width()-s(6),painter.fontMetrics().horizontalAdvance(label)+s(28))
    badge=QRect(image.center().x()-width//2,image.bottom()-s(25),width,s(22))
    painter.setPen(QPen(color.darker(190),1));painter.setBrush(QColor('#10212d'));painter.drawRoundedRect(badge,s(5),s(5))
    render_icon('waiting' if job.state=='Waiting' else 'rendering').paint(painter,QRect(badge.x()+s(4),badge.y()+s(3),s(16),s(16)))
    painter.setPen(color);area=badge.adjusted(s(24),0,-s(3),0)
    painter.drawText(area,Qt.AlignmentFlag.AlignVCenter,painter.fontMetrics().elidedText(label,Qt.TextElideMode.ElideRight,max(1,area.width())))
    painter.restore()


class JobFileList(QListWidget):
    tiny_requested = Signal(object)
    file_action = Signal(object, str)
    delete_requested = Signal(str)
    reorder_requested = Signal(str, object, str)
    scroll_interrupted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ui_scale = 1
        self.arrivals = {}
        self.departures = {}
        self.exit_motion = Motion(self, 900)
        self.exit_motion.value_changed.connect(self.advance_departures)
        self.row_sizes = {}
        self.entrance = Motion(self, 900)
        self.entrance.value_changed.connect(self.advance_arrivals)
        self.pulse_item = None
        self.pulse_strength = 0.0
        self.drop_y=None;self.drop_before=None;self.drop_valid=False;self.validate_drop=None
        self.setDragEnabled(True);self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)

    def retire_rows(self, live_ids):
        """Keep only visible, inert rows for the exit. Queue ownership ends immediately."""
        animate = self.isVisible() and Motion.enabled(self)
        now = self.exit_motion.value if self.departures else 0.
        added = False
        for row in reversed(range(self.count())):
            item = self.item(row)
            ident = item.data(Qt.ItemDataRole.UserRole).id
            if ident in live_ids:
                if self.departures.pop(ident, None):
                    item.setFlags(QListWidgetItem().flags())
                continue
            if ident in self.departures:
                continue
            rect = self.visualItemRect(item)
            self.arrivals.pop(ident, None)
            if self.pulse_item is item:
                self.pulse_item = None
            if not animate or item.isHidden() or not rect.intersects(self.viewport().rect()):
                self.takeItem(row)
                continue
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            item.setToolTip('')
            self.departures[ident] = (now, item, rect.height())
            added = True
        if added:
            self.exit_motion.start(start=now, end=now + 1.)

    def advance_departures(self, now):
        resizing = False
        for ident, (start, item, _) in tuple(self.departures.items()):
            phase = now - start
            if phase >= .999:
                del self.departures[ident]
                self.takeItem(self.row(item))
            resizing |= phase >= .32
        if resizing:
            self.doItemsLayout()
        if not self.departures and not self.arrivals:
            self.row_sizes.clear()
        self.viewport().update()

    def start_arrivals(self, ids):
        if not ids:
            return
        # A single clock drives a batch. Later inserts preserve earlier phases.
        now = self.entrance.value if self.arrivals else 0.
        self.arrivals.update(dict.fromkeys(ids, now))
        self.entrance.start(start=now, end=now + 1.)
        self.doItemsLayout()

    def arrival_phase(self, ident):
        return self.entrance.value - self.arrivals[ident] if ident in self.arrivals else 1.

    def advance_arrivals(self, now):
        resizing = False
        for ident, start in tuple(self.arrivals.items()):
            phase = now - start
            resizing |= .12 <= phase <= .62
            if phase >= .999:
                del self.arrivals[ident]
        if resizing:
            self.doItemsLayout()
        if not self.arrivals:
            self.row_sizes.clear()
        self.viewport().update()

    def hideEvent(self, event):
        if self.departures:
            self.exit_motion.stop()
            self.advance_departures(self.exit_motion.last)
        if self.arrivals:
            self.entrance.stop()
            self.arrivals.clear()
            self.row_sizes.clear()
            self.doItemsLayout()
        super().hideEvent(event)

    def wheelEvent(self, event):
        self.scroll_interrupted.emit()
        super().wheelEvent(event)

    def tiny_hit(self, event):
        point = event.position().toPoint()
        item = self.itemAt(point)
        if item and item.flags() & Qt.ItemIsEnabled:
            job = item.data(Qt.UserRole)
            if (job and job.portable.get('type') == 'video' and
                    QueueJobDelegate.tiny_button(self.visualItemRect(item), self.ui_scale).contains(point)):
                return job

    def timeline_hit(self, event):
        point = event.position().toPoint()
        item = self.itemAt(point)
        if item and item.flags() & Qt.ItemFlag.ItemIsEnabled:
            job = item.data(Qt.ItemDataRole.UserRole)
            if job and job.kind == 'Video' and QueueJobDelegate.timeline_button(self.visualItemRect(item), self.ui_scale).contains(point):
                return job

    def mousePressEvent(self, event):
        self.tiny_press = self.tiny_hit(event) if event.button() == Qt.LeftButton else None
        if self.tiny_press:
            return
        self.timeline_press = self.timeline_hit(event) if event.button() == Qt.MouseButton.LeftButton else None
        if self.timeline_press is None:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        tiny = getattr(self, 'tiny_press', None)
        self.tiny_press = None
        if tiny:
            if tiny is self.tiny_hit(event):
                self.tiny_requested.emit(tiny)
            return
        pressed = getattr(self, 'timeline_press', None)
        self.timeline_press = None
        if pressed is None:
            super().mouseReleaseEvent(event)
        elif pressed is self.timeline_hit(event):
            self.file_action.emit(pressed, 'Timeline')

    def mouseMoveEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        if item and item.flags() & Qt.ItemFlag.ItemIsEnabled:
            job=item.data(Qt.ItemDataRole.UserRole)
            tooltip=job.title+'\n'+job.state+'\n'+job.model_label
            if job.group_badge:
                tooltip = (f'<img src="{job.group_badge}" width="120" height="72"><br>'
                           + escape(tooltip).replace('\n','<br>'))
            if QueueJobDelegate.delete_button(self.visualItemRect(item), self.ui_scale).contains(event.position().toPoint()):
                tooltip = 'Delete job and cancel dependent work'
            for area,label in QueueJobDelegate.file_buttons(self.visualItemRect(item), self.ui_scale):
                if job.output_path and area.contains(event.position().toPoint()):tooltip='Open containing folder' if label=='Folder' else 'Export file…'
            if job.kind == 'Video' and QueueJobDelegate.timeline_button(self.visualItemRect(item), self.ui_scale).contains(event.position().toPoint()):
                tooltip = 'View conditioning timeline'
            if self.tiny_hit(event):
                from .preview_controls import can_toggle
                tooltip = 'TinyVAE preview · ' + ('On' if job.portable.get('tiny_preview') else 'Off')
                tooltip += ' · Click to toggle' if can_toggle(job) else ' · Locked'
            item.setToolTip(tooltip)
        super().mouseMoveEvent(event)

    def startDrag(self, actions):
        item = self.currentItem()
        job = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not job:
            return
        mime = QMimeData()
        mime.setData('application/x-director-render-job', job.id.encode())
        actions = Qt.DropAction.MoveAction
        if job.output_path and Path(job.output_path).is_file():
            mime.setUrls([QUrl.fromLocalFile(job.output_path)])
            actions |= Qt.DropAction.CopyAction
        drag = QDrag(self)
        drag.setMimeData(mime)
        default = Qt.DropAction.CopyAction if mime.hasUrls() else Qt.DropAction.MoveAction
        drag.exec(actions, default)

    def dragEnterEvent(self, event):
        if event.source() is self and event.mimeData().hasFormat('application/x-director-render-job'):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def drop_target(self, position, ident):
        item = self.itemAt(position)
        if item is None or not item.flags() & Qt.ItemFlag.ItemIsEnabled:
            visible = [self.item(i) for i in range(self.count())
                       if not self.item(i).isHidden() and self.item(i).flags() & Qt.ItemFlag.ItemIsEnabled]
            item = next((entry for entry in visible if self.visualItemRect(entry).top() >= position.y()), None)
            if item is None:
                return None, '', self.visualItemRect(visible[-1]).bottom()+2 if visible else 2
        job = item.data(Qt.ItemDataRole.UserRole)
        rect = self.visualItemRect(item)
        row = self.row(item)
        after = position.y() > rect.center().y()
        batch = any(entry.group_id == ident for entry in self.queue.jobs)
        group = job.group_id
        if job.kind == 'Group' or (batch and group):
            # A header's middle accepts a single tile, including while collapsed.
            # Its top and bottom edges move a tile or an entire batch alongside it.
            join = job.kind == 'Group' and not batch and rect.top()+5 <= position.y() <= rect.bottom()-5
            if join or after:
                while row+1 < self.count() and self.item(row+1).data(Qt.ItemDataRole.UserRole).group_id == group:
                    row += 1
                row += 1
            else:
                while row and self.item(row-1).data(Qt.ItemDataRole.UserRole).group_id == group:
                    row -= 1
            group = group if join else ''
        elif after:
            row += 1
        while row < self.count() and not self.item(row).flags() & Qt.ItemFlag.ItemIsEnabled:
            row += 1
        before = self.item(row)
        y = self.visualItemRect(before).top() if before else rect.bottom()+2
        return before.data(Qt.ItemDataRole.UserRole).id if before else None, group, y

    def clear_drop(self):
        self.drop_y=None;self.drop_before=None;self.drop_valid=False;self.viewport().update()

    def dragMoveEvent(self,event):
        self.dragEnterEvent(event)
        if not event.isAccepted():self.clear_drop();return
        super().dragMoveEvent(event)
        ident=bytes(event.mimeData().data('application/x-director-render-job')).decode()
        self.drop_before,group,self.drop_y=self.drop_target(event.position().toPoint(),ident)
        self.drop_valid=self.validate_drop(ident,self.drop_before,group) if self.validate_drop else True
        self.viewport().update()
        if self.drop_valid:event.setDropAction(Qt.DropAction.MoveAction);event.accept()
        else:event.ignore()

    def dragLeaveEvent(self,event):
        self.clear_drop();super().dragLeaveEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.drop_y is None and not self.pulse_strength:
            return
        painter = QPainter(self.viewport())
        if self.drop_y is not None:
            painter.setPen(QPen(QColor('#67d9ec' if self.drop_valid else '#d47b69'), 3))
            painter.drawLine(4, self.drop_y, max(4, self.viewport().width() - 4), self.drop_y)
        if self.pulse_item is not None and self.pulse_strength:
            rect = self.visualItemRect(self.pulse_item).adjusted(3, 3, -3, -3)
            if rect.intersects(event.rect()):
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                color = QColor('#91dce8')
                color.setAlphaF(self.pulse_strength)
                painter.setPen(QPen(color, 2))
                painter.drawRoundedRect(rect, 4, 4)

    def dropEvent(self,event):
        if event.source() is not self or not event.mimeData().hasFormat('application/x-director-render-job'):
            self.clear_drop();event.ignore();return
        ident=bytes(event.mimeData().data('application/x-director-render-job')).decode()
        before,group,_=self.drop_target(event.position().toPoint(),ident)
        self.reorder_requested.emit(ident,before,group)
        self.clear_drop();event.setDropAction(Qt.DropAction.MoveAction);event.accept()


class QueueJobDelegate(QStyledItemDelegate):
    """Paint only inside the list viewport; no oversized row widgets by the scrollbar."""
    def metric_rows(self, job, fm, width):
        values = [('model', job.model)]
        if job.mode in ('fl2va', 'ref2va'):
            values.append((job.mode, job.mode.upper()))
        values.append((job.kind.lower() if job.kind.lower() in ('image','video','audio') else 'model', job.kind))
        counters = []
        if job.state in ('Rendering', 'Cancelling'):
            from .cast_preview import cast_job_status
            status = cast_job_status(job, self.parent().queue.jobs)
            now = time.monotonic()
            elapsed = max(0, now-job.started_at) if job.started_at is not None else 0
            eta = job.eta_seconds
            if eta is not None and job.eta_updated_at is not None:
                eta -= now-job.eta_updated_at
            counters = [('sequence', status['sequence']), ('step', status['step'])]
            values.extend([('layer', job.network_layer), ('percent', status['percent']),
                           ('remaining', clock_text(eta) if eta is not None else '—'),
                           ('total', clock_text(elapsed) + ' elapsed')])
            if status['total'] is not None:
                values.append(('total', clock_text(status['total']) + ' total'))
        elif job.elapsed_seconds is not None:
            values.append(('total', clock_text(job.elapsed_seconds)))
        rows = [[]]
        used = 0
        for icon, value in values:
            if value is None or value == '':
                continue
            label = fm.elidedText(str(value), Qt.TextElideMode.ElideRight, max(1,width-25))
            if icon == 'group' and job.group_badge:
                label, size = '', 30
            else:
                size = 24 + fm.horizontalAdvance(label)
            if rows[-1] and used + size > width:
                rows.append([])
                used = 0
            rows[-1].append((icon, label, used))
            used += size + 6
        if counters:
            row = []
            offset = 0
            for icon, value in counters:
                label = fm.elidedText(str(value), Qt.TextElideMode.ElideRight, max(1, width // 2 - 26))
                row.append((icon, label, offset))
                offset += 30 + fm.horizontalAdvance(label)
            rows.append(row)
        # Reserve the second metrics line at every dock width. The counter pair
        # stays together on the bottom line when model details wrap.
        if len(rows) == 1:
            rows.append([])
        stage_label = display_stage(job)[1]
        second = rows[1]
        start = 0
        if second:
            last_icon, last_label, last_x = second[-1]
            start = last_x + (36 if last_icon == 'group' and job.group_badge else fm.horizontalAdvance(last_label) + 30)
            if width - start < 22 + fm.horizontalAdvance(stage_label):
                rows.insert(1, [])
                second, start = rows[1], 0
        label = fm.elidedText(stage_label, Qt.TextElideMode.ElideRight, max(1, width-start-22))
        second.append(('stage', label, start))
        return rows

    def sizeHint(self, option, index):
        view = self.parent()
        job = index.data(Qt.ItemDataRole.UserRole)
        if job and job.id in view.departures:
            start, _, height = view.departures[job.id]
            t = min(1., max(0., (view.exit_motion.value - start - .32) / .68))
            return QSize(160, round(6 + (height - 6)*(1 - t*t*(3 - 2*t))))
        if not (view.arrivals or view.departures) or job is None:
            return self.full_size(option, job)
        key = (job.id, view.viewport().width(), option.fontMetrics.height(), view.ui_scale)
        if key not in view.row_sizes:
            view.row_sizes[key] = self.full_size(option, job)
        size = view.row_sizes[key]
        phase = view.arrival_phase(job.id)
        if phase >= .58:
            return size
        t = max(0., (phase - .12) / .46)
        growth = t*t*(3 - 2*t)
        return QSize(size.width(), round(10 + (size.height() - 10)*growth))

    def full_size(self, option, job):
        scale=self.parent().ui_scale
        extra=30 if job and job.state in ACTIVE_STATES and job.kind!='Group' else 0
        group = job and job.kind=='Group'
        width = self.parent().viewport().width() - (15 if job and job.group_id else 1) - 11 - round(43*scale)
        if job and job.kind == 'Video':
            return QSize(160, (option.fontMetrics.height()+5)*6 + 28)
        rows = len(self.metric_rows(job, option.fontMetrics, width)) if job and not group else 1
        height = option.fontMetrics.height()+20 if group else (option.fontMetrics.height()+4)*(2+rows)+20+extra
        return QSize(160, max(height, round((32 if group else 82)*scale)))

    def paint(self, painter, option, index):
        job = index.data(Qt.ItemDataRole.UserRole)
        if job is None:
            return
        phase = self.parent().arrival_phase(job.id)
        departure = self.parent().departures.get(job.id)
        if departure:
            elapsed = self.parent().exit_motion.value - departure[0]
            phase = 1. - elapsed
        elif phase >= 1:
            self.paint_card(painter, option, index, job)
            return
        # Reveal a full-size card through a growing clip so text never squashes.
        bounds = option.rect.adjusted(15 if job.group_id and job.kind != 'Group' else 1, 2, -1, -2)
        path = QPainterPath()
        path.addRoundedRect(QRectF(bounds), 9, 9)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(path)
        if phase > .12:
            full = QStyleOptionViewItem(option)
            rect = QRect(full.rect)
            rect.setHeight(self.full_size(option, job).height())
            full.rect = rect
            painter.save()
            painter.setOpacity(min(1., (phase - .12) / (.75 if departure else .32)))
            self.paint_card(painter, full, index, job)
            painter.restore()
        if phase > .3 and job.kind != 'Group':
            loading_shimmer(painter, bounds, (phase - .3) / .7, sweep=True)
        painter.restore()
        if departure or phase < .64:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            glow = QColor('#8ef5ee')
            if departure:
                glow.setAlphaF(min(1., .35 + elapsed*6, phase/.88))
            else:
                glow.setAlphaF(min(1., .35 + phase*6, (.64 - phase)/.52))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(glow, 1.8))
            painter.drawPath(path)
            painter.restore()

    def paint_card(self, painter, option, index, job):
        scale=self.parent().ui_scale
        painter.save();painter.setClipRect(option.rect, Qt.ClipOperation.IntersectClip);painter.setRenderHint(painter.RenderHint.Antialiasing)
        card=option.rect.adjusted(15 if job.group_id and job.kind!='Group' else 1,2,-1,-2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        colors = index.data(Qt.ItemDataRole.UserRole + 2) or []
        if job.kind != 'Group':
            color = QColor(colors[0]) if colors else QColor()
            fill = color.darker(240) if color.isValid() else QColor('#202128' if selected else '#1e1f26')
            border = QColor('#515a65') if selected else color if color.isValid() else QColor('#34353e')
            painter.setPen(border)
            painter.setBrush(fill)
            painter.drawRoundedRect(card, 9, 9)
        if selected or option.state & QStyle.StateFlag.State_HasFocus:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor('#659ff1'), 2))
            painter.drawRoundedRect(QRectF(card).adjusted(1, 1, -1, -1), 8, 8)
        if job.kind=='Group':
            painter.setPen(QColor('#e2ebf1' if colors else '#abd8dc'))
            painter.drawText(card.adjusted(5,0,-34,0), Qt.AlignmentFlag.AlignVCenter,
                             option.fontMetrics.elidedText(job.title, Qt.TextElideMode.ElideRight, max(0,card.width()-39)))
            self.paint_delete(painter, option.rect, scale)
            painter.restore();return
        font=QFont(option.font);painter.setFont(font);fm=painter.fontMetrics();line=fm.height()+4
        text=card.adjusted(13,10,-round(43*scale),-9)
        # Both source text and icon are laid out against viewport-bounded card,
        # with a separate gutter after them before the scrollbar.
        source=job.remote_target.get('name','Network') if job.source=='network' else 'Cloud' if job.source=='cloud' else 'Local'
        first = self.delete_button(option.rect, scale)
        if job.kind == 'Video':
            area = self.timeline_button(option.rect, scale)
            first = area
            painter.setPen(QColor('#40616e'))
            painter.setBrush(QColor('#20333f'))
            painter.drawRoundedRect(area, 5, 5)
            painter.drawPixmap(area.adjusted(3,3,-3,-3), tile_symbol('timeline', '#8adcea'))
            if job.portable.get('type') == 'video':
                tiny = self.tiny_button(option.rect, scale)
                first = tiny
                enabled = job.portable.get('tiny_preview', False)
                painter.setPen(QColor('#5edcff' if enabled else '#8393a6'))
                painter.setBrush(QColor('#12435c' if enabled else '#172331'))
                painter.drawRoundedRect(tiny, 5, 5)
                painter.drawText(tiny, Qt.AlignCenter, 'T')
        # All controls share the same height, baseline and gutter at every UI scale.
        side = first.height()
        pad = max(2, round(3*scale))
        right = first.left() - pad
        icon = max(10, side - 2*pad)
        available = max(0, right - text.left() - round(94*scale))
        source = fm.elidedText(source, Qt.TextElideMode.ElideRight, max(0, available-icon-4*pad))
        width = icon + 2*pad + (fm.horizontalAdvance(source)+2*pad if source else 0)
        source_rect = QRect(right-width, first.top(), width, side)
        painter.setBrush(QColor('#272a32'))
        painter.setPen(QColor('#414650'))
        painter.drawRoundedRect(source_rect, 5, 5)
        render_icon('local' if job.source=='network' else job.source).paint(
            painter, QRect(source_rect.x()+pad, source_rect.y()+pad, icon, icon))
        painter.setPen(QColor('#afb3c0'))
        painter.drawText(source_rect.adjusted(icon+3*pad,0,-pad,0),Qt.AlignmentFlag.AlignVCenter,source)
        status = 'Pending' if job.state == 'Waiting' else job.state
        if job.state == 'Waiting' and job.id not in self.parent().departures:
            status += ' · #' + str(index.data(Qt.ItemDataRole.UserRole + 1))
        state_rect=QRect(text.x(),first.y(),max(0,source_rect.x()-text.x()-8),side)
        render_icon('waiting' if job.state=='Waiting' else 'rendering').paint(painter,QRect(state_rect.x(),state_rect.center().y()-7,16,16))
        heading = QFont(font)
        heading.setBold(True)
        heading.setPixelSize(max(14, fm.height()))
        painter.setFont(heading)
        painter.setPen(QColor('#f3f5f8'))
        label = state_rect.adjusted(23, 0, -17, 0)
        caption = painter.fontMetrics().elidedText(status, Qt.TextElideMode.ElideRight, max(0, label.width()))
        painter.drawText(label, Qt.AlignmentFlag.AlignVCenter, caption)
        if job.state in ACTIVE_STATES:
            dot = label.x() + painter.fontMetrics().horizontalAdvance(caption) + 9
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(96,198,213,40))
            painter.drawEllipse(dot - 4, label.center().y() - 7, 15, 15)
            painter.setBrush(QColor('#37616c'))
            painter.drawEllipse(dot - 2, label.center().y() - 5, 11, 11)
            painter.setBrush(QColor('#75cbd7'))
            painter.drawEllipse(dot, label.center().y() - 3, 7, 7)
        painter.setFont(font)
        painter.setPen(QColor('#e2ebf1'))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QRect(text.x(),text.y()+line+(line-16)//2,16,16),tile_symbol('shot'))
        title = QRect(text.x()+22,text.y()+line,max(1,text.width()-22),line)
        group = job.display_group
        group_label = job.portable.get('group_name') or f'Group {group}'
        title_text = f'{group_label} · {job.title}' if group is not None else job.title
        painter.drawText(title,Qt.AlignmentFlag.AlignVCenter,
                         fm.elidedText(title_text,Qt.TextElideMode.ElideRight,title.width()))
        if job.kind == 'Video':
            body = text if job.output_path else text.adjusted(0, 0, round(43*scale)-10, 0)
            self.paint_video_details(painter, body, job, fm, line + 1)
        else:
            rows = self.metric_rows(job, fm, text.width())
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setPen(QColor('#c3d5e1'))
            for r, metrics in enumerate(rows, 2):
                y = text.y()+r*line
                if metrics and metrics[0][0] == 'sequence':
                    y += 30
                for icon, label, offset in metrics:
                    x = text.x()+offset
                    if icon == 'stage':
                        sheet = stage_sheet()
                        frame = int(time.monotonic()*1000/FRAME_MS) % FRAMES if job.state in ACTIVE_STATES else 0
                        cell = sheet.width() // FRAMES
                        source = QRect(frame*cell, ROWS.index(display_stage(job)[0])*cell, cell, cell)
                        painter.drawPixmap(QRect(x,y+(line-18)//2,18,18), sheet, source)
                        painter.drawText(QRect(x+22,y,max(1,text.right()-x-21),line),Qt.AlignmentFlag.AlignVCenter,label)
                        continue
                    if icon == 'group' and job.group_badge:
                        painter.drawPixmap(QRect(x,y+(line-18)//2,30,18),job._group_pixmap)
                        continue
                    painter.drawPixmap(QRect(x,y+(line-18)//2,18,18),metric_image(icon))
                    painter.drawText(QRect(x+22,y,max(1,text.right()-x-21),line),Qt.AlignmentFlag.AlignVCenter,label)
            if job.state in ACTIVE_STATES:
                # Match Video Preview's pill using this paint device. Grabbing a
                # child widget here reenters QWidget painting and can crash Qt's
                # backing store before the first remote preview arrives.
                pill_font=QFont(option.font);pill_font.setPixelSize(11)
                painter.setFont(pill_font);pill_metrics=painter.fontMetrics()
                label=pill_metrics.elidedText(progress_text(job.progress_event),Qt.TextElideMode.ElideRight,max(1,text.width()-20))
                width=min(max(1,text.width()),pill_metrics.horizontalAdvance(label)+20)
                pill_row = 1 + len(rows) if rows[-1] and rows[-1][0][0] == 'sequence' else 2 + len(rows)
                pill=QRect(text.right()-width+1,text.y()+pill_row*line+2,width,pill_metrics.height()+10)
                painter.setPen(QPen(QColor('#497f8a'),1));painter.setBrush(QColor(12,28,40,230))
                painter.drawRoundedRect(QRectF(pill).adjusted(.5,.5,-.5,-.5),10,10)
                painter.setPen(QColor('#d5f9f0'))
                painter.drawText(pill.adjusted(10,5,-10,-5),Qt.AlignmentFlag.AlignVCenter,label)
        if job.output_path:
            for area, label in self.file_buttons(option.rect, scale):
                standard=QStyle.StandardPixmap.SP_DirOpenIcon if label=='Folder' else QStyle.StandardPixmap.SP_DialogSaveButton
                padding=round(4*scale)
                QApplication.style().standardIcon(standard).paint(painter,area.adjusted(padding,padding,-padding,-padding))
        self.paint_delete(painter, option.rect, scale)
        painter.restore()

    def paint_video_details(self, painter, text, job, fm, line):
        width = min(158, round(text.width() * .24))
        thumb = QRect(text.x(), text.y() + 2 * line + 4, width, 4 * line)
        pixmap = getattr(job, '_group_pixmap', None)
        image_rect = thumb.adjusted(0, 11, 0, 0)
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(image_rect), 6, 6)
        painter.setClipPath(clip, Qt.ClipOperation.IntersectClip)
        painter.fillRect(image_rect, QColor('#14161d'))
        if pixmap and not pixmap.isNull():
            # The shared 300x180 timeline badge includes a bracket and a footer.
            # Draw the frame region alone so the group label stays sharp at dock size.
            painter.drawPixmap(image_rect, pixmap, QRect(0, 66, 300, 108))
        else:
            painter.drawPixmap(QRect(image_rect.center().x()-12, image_rect.center().y()-12,
                                     24, 24), tile_symbol('video'))
        painter.restore()
        if job.display_group is not None:
            number = str(job.display_group)
            painter.save()
            heading = QFont(painter.font())
            heading.setPixelSize(line-3)
            heading.setBold(True)
            painter.setFont(heading)
            gap = painter.fontMetrics().horizontalAdvance(number) // 2 + 5
            painter.setPen(QPen(QColor('#8bdcca'), 2))
            for edge, offset in ((thumb.left(), -gap), (thumb.right(), gap)):
                painter.drawLine(edge, thumb.top()+5, edge, thumb.top()+14)
                painter.drawLine(edge, thumb.top()+5, thumb.center().x()+offset, thumb.top()+5)
            painter.setPen(QColor('#e1f8f4'))
            painter.drawText(QRect(thumb.x(),thumb.y()+5-line//2,thumb.width(),line),
                             Qt.AlignmentFlag.AlignCenter, number)
            painter.restore()
        left = thumb.right() + 12
        available = text.right() - left
        from .cast_preview import cast_job_status
        elapsed = job.elapsed_seconds
        if job.started_at is not None and job.state in ACTIVE_STATES:
            elapsed = max(0, time.monotonic() - job.started_at)
        x = left
        icon_size = max(12, line - 5)
        chips = [('model', job.model), (job.mode, (job.mode or '').upper()),
                 ('video', 'Video'), ('percent', job.state)]
        chips = [(icon, label) for icon, label in chips if label]
        duration = clock_text(elapsed) + ' elapsed' if elapsed is not None else ''
        duration_width = fm.horizontalAdvance(duration) + icon_size + 6 if duration else 0
        chip_width = sum(fm.horizontalAdvance(label) + icon_size + 20 for _, label in chips)
        wrap = chip_width > available
        if available - duration_width < chip_width:
            duration_width = 0
        chip_y = thumb.top() if wrap else thumb.top() + 4
        for i, (icon, label) in enumerate(chips):
            if wrap and i == 2:
                x = left
                chip_y += line + 2
            remaining = (2 if wrap and i < 2 else len(chips)) - i - 1
            budget = text.right() - x - duration_width - remaining * (icon_size + 29)
            width = min(fm.horizontalAdvance(label) + icon_size + 15, budget)
            if width < icon_size + 12:
                continue
            chip = QRect(x, chip_y, width, line)
            painter.setPen(QColor('#42515c' if icon == 'percent' else '#373b47'))
            painter.setBrush(QColor('#263840' if icon == 'percent' else '#21242c'))
            painter.drawRoundedRect(chip, 5, 5)
            asset = icon if icon in ('model','fl2va','ref2va','video','percent') else 'model'
            painter.drawPixmap(QRect(x+5, chip.top()+2, icon_size, icon_size), tile_symbol(asset))
            painter.setPen(QColor('#dce2e9'))
            area = chip.adjusted(icon_size+9, 0, -4, 0)
            painter.drawText(area, Qt.AlignmentFlag.AlignVCenter,
                             fm.elidedText(label, Qt.TextElideMode.ElideRight, area.width()))
            x += width + 5
        if duration_width:
            painter.drawPixmap(QRect(x, thumb.top()+6, icon_size, icon_size), tile_symbol('total'))
            painter.drawText(QRect(x+icon_size+4, thumb.top()+4, duration_width, line),
                             Qt.AlignmentFlag.AlignVCenter, duration)
        info = job.message if 'conditioning' in job.message.lower() else job.details or job.message
        # Restored jobs can still carry the old unrounded duration string.
        if info == job.details and ' s · ' in info and info.endswith(' steps'):
            request = (job.portable or {}).get('request', {})
            if all(request.get(k) for k in ('width', 'height', 'duration', 'steps')):
                info = video_details(request)
        if info:
            strip = QRect(left, chip_y + line + 2 if wrap else thumb.center().y()-line//2,
                          available, line if wrap else line+2)
            painter.setPen(QColor('#34363f'))
            painter.setBrush(QColor('#171a21'))
            painter.drawRoundedRect(strip, line/2, line/2)
            painter.setPen(QColor('#b4bac4'))
            painter.drawText(strip.adjusted(9,0,-9,0), Qt.AlignmentFlag.AlignVCenter,
                             fm.elidedText(info, Qt.TextElideMode.ElideRight, available-18))
        x = left
        y = thumb.bottom()-line + (5 if wrap else 0)
        if job.state in ACTIVE_STATES:
            status = cast_job_status(job, self.parent().queue.jobs)
            for icon, value in [('sequence', status['sequence']), ('step', status['step'])]:
                painter.drawPixmap(QRect(x,y+2,icon_size,icon_size),tile_symbol(icon, '#8ac5c9'))
                painter.drawText(QRect(x+icon_size+4,y,available,line),Qt.AlignmentFlag.AlignVCenter,str(value))
                x += icon_size + 16 + fm.horizontalAdvance(str(value))
        stage, caption = display_stage(job)
        if duration and not duration_width:
            caption += ' · ' + duration
        sheet = stage_sheet()
        cell = sheet.width() // FRAMES
        frame = int(time.monotonic()*1000/FRAME_MS) % FRAMES if job.state in ACTIVE_STATES else 0
        painter.drawPixmap(QRect(x,y+2,icon_size,icon_size),sheet,
                           QRect(frame*cell, ROWS.index(stage)*cell, cell, cell))
        area = QRect(x+icon_size+4,y,max(0,text.right()-x-icon_size-4),line)
        painter.setPen(QColor('#90c1c6'))
        painter.drawText(area,Qt.AlignmentFlag.AlignVCenter,fm.elidedText(caption,Qt.TextElideMode.ElideRight,area.width()))

    @staticmethod
    def delete_button(rect, scale=1):
        size=round(22*scale)
        return QRect(rect.right()-round(8*scale)-size+1, rect.top()+round(6*scale), size, size)

    @classmethod
    def paint_delete(cls, painter, rect, scale=1):
        area = cls.delete_button(rect, scale)
        painter.setBrush(QColor('#272a32'))
        painter.setPen(QColor('#414650'))
        painter.drawRoundedRect(area, 5, 5)
        painter.setPen(QColor('#c8d1db'))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, '×')

    @classmethod
    def timeline_button(cls, rect, scale=1):
        area = cls.delete_button(rect, scale)
        return area.translated(-area.width()-max(2,round(3*scale)), 0)

    @classmethod
    def tiny_button(cls, rect, scale=1):
        area = cls.timeline_button(rect, scale)
        return area.translated(-area.width()-max(2,round(3*scale)), 0)

    @classmethod
    def file_buttons(cls, rect, scale=1):
        first=cls.delete_button(rect, scale)
        step=first.height()+round(3*scale)
        return [(first.translated(0,step),'Folder'),(first.translated(0,2*step),'Export…')]

    def editorEvent(self,event,model,option,index):
        if not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            return False
        if event.type()==event.Type.MouseButtonRelease and event.button()==Qt.MouseButton.LeftButton:
            job=index.data(Qt.ItemDataRole.UserRole)
            scale=self.parent().ui_scale
            if job and self.delete_button(option.rect, scale).contains(event.position().toPoint()):
                self.parent().delete_requested.emit(job.id)
                return True
            if job and job.output_path and Path(job.output_path).is_file():
                for area,label in self.file_buttons(option.rect, scale):
                    if area.contains(event.position().toPoint()):
                        self.parent().file_action.emit(job,label);return True
        return super().editorEvent(event,model,option,index)


from .canvas_selector import ValueBarSlider


class RenderQualitySlider(ValueBarSlider):
    """Compact common step range, with explicitly named quality landmarks."""
    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setRange(4, 30)
        self.setFixedHeight(28)
        self.setStyleSheet("""
            QSlider {background:transparent; border:0; padding:0; margin:0;}
            QSlider::groove:horizontal {height:14px; margin:0 28px 12px 6px;
                border-radius:3px; background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
                stop:0 #438bad,stop:0.35 #48c0af,stop:0.62 #8dbd63,
                stop:0.82 #d2af64,stop:1 #bf84d9);}
            QSlider::sub-page:horizontal, QSlider::add-page:horizontal {background:transparent; border:0;}
            QSlider::handle:horizontal {width:12px; margin:-4px 0;
                border-radius:6px; background:#e0eef4; border:1px solid #507889;}
        """)
        self.setAccessibleName('Video render quality in sampling steps')
        self.setToolTip('Sampling steps for new or refreshed video jobs. '
                        '8: Turbo LoRA; 20: Good; 25: High; 30: Cinematic. '
                        'Turbo requires an enabled compatible LoRA. Set advanced step counts in Settings.')

    def paintEvent(self, event):
        super().paintEvent(event)
        painter=QPainter(self)
        option=QStyleOptionSlider();self.initStyleOption(option)
        handle=self.style().subControlRect(QStyle.ComplexControl.CC_Slider,option,
                                          QStyle.SubControl.SC_SliderHandle,self)
        font=painter.font();font.setPointSizeF(max(7,font.pointSizeF()-2));painter.setFont(font)
        painter.setPen(QColor('#b9c8cf'))
        metrics=painter.fontMetrics()
        for value,label in ((8,'Turbo LoRA'),(20,'Good'),(25,'High'),(30,'Cinematic')):
            option.sliderPosition=value;option.sliderValue=value
            marker=self.style().subControlRect(QStyle.ComplexControl.CC_Slider,option,
                                              QStyle.SubControl.SC_SliderHandle,self)
            x=marker.center().x()
            painter.drawLine(round(x),self.height()-14,round(x),self.height()-11)
            width=metrics.horizontalAdvance(label)
            painter.drawText(round(max(0,min(self.width()-width,x-width/2))),self.height()-2,label)
        painter.end()


class RenderQualityControl(QWidget):
    sampling_steps_changed=Signal(int)

    def __init__(self,parent=None):
        super().__init__(parent)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.quality_slider=RenderQualitySlider(self);self.quality_slider.setFixedWidth(300)
        layout.addWidget(self.quality_slider)
        self.steps_label=self.quality_slider.value_label
        self.steps_label.setAccessibleName('Current video sampling steps')
        self.setFixedSize(300,28)
        self.quality_slider.valueChanged.connect(self._sampling_steps_changed)
        self.set_sampling_steps(20)

    def set_sampling_steps(self, steps):
        steps=max(4,min(100,int(steps)))
        blocked=self.quality_slider.blockSignals(True)
        self.quality_slider.setMaximum(max(30,steps))
        self.quality_slider.setValue(steps)
        self.quality_slider.blockSignals(blocked)
        self.steps_label.setText(f'{steps} steps')

    def _sampling_steps_changed(self, steps):
        self.steps_label.setText(f'{steps} steps')
        self.sampling_steps_changed.emit(steps)


class RenderQueuePanel(QWidget):
    project_requested=Signal(str,object)
    export_requested=Signal(object)
    backup_requested=Signal(str,str)
    refresh_requested=Signal(object,bool)
    render_next_requested=Signal(object)
    def __init__(self,queue,parent=None):
        super().__init__(parent);self.queue=queue;self.owner=parent;self.setObjectName('renderQueuePanel')
        self.setMinimumWidth(0);self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        layout=QVBoxLayout(self);layout.setContentsMargins(10,10,10,10);layout.setSpacing(8)
        row=QHBoxLayout();self.preview_toggle = QPushButton()
        self.preview_toggle.setIcon(QIcon(str(Path(__file__).parent/'assets/toolbar-preview.svg')))
        self.preview_toggle.setCheckable(True)
        self.preview_toggle.setFixedSize(32, 30)
        row.addWidget(self.preview_toggle)
        row.addStretch()
        self.fold = QPushButton('Collapse all')
        self.fold.clicked.connect(self.toggle_all_groups)
        row.addWidget(self.fold)
        self.sweep=QPushButton('Sweep')
        self.sweep.setToolTip('Clear completed, cancelled and failed jobs')
        self.sweep.clicked.connect(queue.sweep);row.addWidget(self.sweep)
        self.pause=QPushButton('Pause queue');self.pause.setCheckable(True);self.pause.toggled.connect(queue.set_paused);row.addWidget(self.pause);layout.addLayout(row)
        self.controls = QWidget()
        layout.addWidget(self.controls, 1)
        layout = QVBoxLayout(self.controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.job_name = QLineEdit()
        self.job_name.setPlaceholderText('Job name (optional)')
        self.job_name.setAccessibleName('Job name for new renders')
        layout.addWidget(self.job_name)
        self.summary=QLabel();self.summary.setWordWrap(True);layout.addWidget(self.summary)
        self.summary.setStyleSheet('background:#182b39; color:#cae6f5; padding:6px; border-radius:5px;')
        self.collapsed_groups=set()
        self.list=JobFileList();self.list.setObjectName('renderQueueJobs');self.list.setSpacing(4)
        self.list.setMinimumHeight(165)
        self.list.queue = queue
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.stage_timer = QTimer(self)
        self.stage_timer.setInterval(FRAME_MS)
        self.stage_timer.timeout.connect(self.list.viewport().update)
        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self._badge_states = {}
        self._badge_busy = False
        self.clock.timeout.connect(self.update_group_badges)
        self.clock.timeout.connect(self.list.viewport().update)
        self.clock.start()
        self.list.setItemDelegate(QueueJobDelegate(self.list));self.list.setMinimumWidth(0)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.list.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
        self.list.file_action.connect(self.file_action)
        self.list.delete_requested.connect(queue.delete_job)
        self.list.reorder_requested.connect(self.reorder_jobs)
        self.list.validate_drop=lambda ident,before,group:queue.move_job(ident,before,destination_group=group,dry_run=True)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.context_menu)
        self.list.itemClicked.connect(self.activate_tile)
        self.list.currentItemChanged.connect(lambda *_:self.update_details());layout.addWidget(self.list,1)
        details=QFrame();details.setObjectName('renderJobDetails');body=QVBoxLayout(details);body.setContentsMargins(9,8,9,8);body.setSpacing(5)
        body.addWidget(QLabel('SELECTED RENDER'))
        self.details=QLabel();self.details.setWordWrap(True);self.details.setMinimumWidth(0);body.addWidget(self.details)
        self.progress=QLabel();self.progress.setWordWrap(True);body.addWidget(self.progress);layout.addWidget(details)
        self.action_row = QHBoxLayout()
        self.action_row.setSpacing(5)
        layout.insertLayout(layout.indexOf(self.list), self.action_row)
        self.cancel = QPushButton()
        self.cancel.setIcon(QApplication.style().standardIcon(QStyle.StandardPixmap.SP_DialogCancelButton))
        self.cancel.setAccessibleName('Cancel selected')
        self.cancel.setToolTip('Cancel the selected render or group')
        self.cancel.clicked.connect(self.cancel_selected)
        self.cleanup = QPushButton()
        self.cleanup.setAccessibleName('Clean up block videos')
        self.cleanup.setIcon(QIcon(str(Path(__file__).parent / 'assets/toolbar-delete.svg')))
        self.cleanup.setToolTip('Delete intermediate blocks for the selected completed group; keep its blended video.')
        self.cleanup.clicked.connect(self.cleanup_selected)
        for button in (self.cancel, self.cleanup):
            button.setFixedSize(32, 30)
            button.setIconSize(QSize(16, 16))
            self.action_row.addWidget(button)
        self.file_status=QLabel();self.file_status.setWordWrap(True);layout.addWidget(self.file_status)
        self.file_status.hide()
        self.pause.setToolTip('Pause waiting jobs while active renders continue.')
        self.setStyleSheet('''#renderQueuePanel{background:#292929} #renderQueueJobs{background:#202020;border:1px solid #444;border-radius:4px;padding:5px} #renderJobDetails{background:#303030;border:1px solid #484848;border-radius:4px} #renderJobDetails QLabel{background:transparent;border:0}''')
        self.reload_status_tags()
        self.refresh_timer = QTimer(self, interval=50, singleShot=True)
        self.refresh_timer.timeout.connect(self.refresh)
        self._queue_items = {}
        self._render_focus = None
        self._focus_tile_id = None
        self.list.scroll_interrupted.connect(self.cancel_render_focus)
        self.list.verticalScrollBar().sliderPressed.connect(self.cancel_render_focus)
        queue.changed.connect(self.schedule_refresh)
        self.refresh()

    def update_group_badges(self):
        from .group_badge import updated_badges
        owner = self.owner or self.window()
        if self._badge_busy or not hasattr(owner, 'start_disk_job'):
            return
        jobs = {j.id:j for j in self.queue.jobs if j.display_group is not None and not j.packing_inputs
                and j.portable.get('input_bundle')}
        entries = []
        for ident in self._badge_states.keys() - jobs.keys():
            del self._badge_states[ident]
        for ident, job in jobs.items():
            state, stamp = self._badge_states.get(ident, (None, None))
            if state != job.state or job.state in ('Rendering', 'Cancelling'):
                entries.append((ident,job.display_group,stamp))
        if not entries:
            return
        states = {ident:jobs[ident].state for ident,_,_ in entries}
        self._badge_busy = True
        def done(changes):
            self._badge_busy = False
            live = {j.id:j for j in self.queue.jobs}
            for ident, number, stamp in entries:
                if ident in live:
                    self._badge_states[ident] = (states[ident], stamp)
            for ident, stamp, data in changes:
                job = live.get(ident)
                if job is None:
                    continue
                self._badge_states[ident] = (states[ident],stamp)
                if data:
                    pixmap = QPixmap()
                    if pixmap.loadFromData(data):
                        job._group_pixmap = pixmap
                        job.group_badge = 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
            if changes:
                self.list.doItemsLayout()
                self.list.viewport().update()
        owner.start_disk_job(updated_badges,(entries,),done,
                             lambda _:setattr(self, '_badge_busy', False),activity=False)

    def reload_status_tags(self):
        definitions = getattr(self.owner, 'project_status_tags', lambda: [])()
        self.status_colors = {tag['name'].casefold(): tag['color'] for tag in definitions}

    def set_job_status(self, job, name):
        if job.project_id and job.render_group is not None:
            self.owner.set_timeline_group_status(job.project_id, job.render_group, name)
        else:
            job.status_tag = name
            self.queue.changed.emit()

    def context_menu(self,point):
        menu = self.job_menu(self.list.itemAt(point))
        if menu:
            menu.exec(self.list.viewport().mapToGlobal(point))
            menu.deleteLater()

    def job_menu(self, item):
        if item is None or not item.flags() & Qt.ItemFlag.ItemIsEnabled:return
        job=item.data(Qt.ItemDataRole.UserRole)
        menu=QMenu(self.list)
        menu.setProperty("directorScope", "Render queue")
        if job.kind == 'Video':
            menu.addAction(QIcon(tile_symbol('timeline')), MENU_TEXT['render_queue_conditioning_timeline'],
                           lambda: self.file_action(job, 'Timeline'))
        if job.kind=='Image':
            action=menu.addAction(MENU_TEXT['render_queue_edit_image'])
            action.setToolTip('Reopen the image editor with the saved prompt, mask, crop and output settings.')
            spec=job.portable or {}
            source=spec.get('editor_source_path') or spec.get('input_segment',{}).get('media_path') or spec.get('segment',{}).get('media_path') or spec.get('record',{}).get('sourceImage','')
            action.setEnabled(bool(job.output_path and Path(job.output_path).is_file()) or bool(source))
            def edit_image():
                from .image_upscale_ui import edit_job
                try:
                    edit_job(self.owner,job)
                except Exception as error:
                    QMessageBox.warning(self,'Edit Image',f'Unable to reopen the saved image edit: {error}')
            action.triggered.connect(edit_image)
            menu.addSeparator()
        members = [entry for entry in self.queue.jobs if entry.group_id == job.id] if job.kind == 'Group' else [job]
        target = next((entry for entry in members if entry.state == 'Waiting'),
                      next((entry for entry in members if entry.state not in ACTIVE_STATES and entry.recipe), None))
        immediate = menu.addAction(MENU_TEXT['render_queue_render_now'])
        immediate.setEnabled(target is not None)
        immediate.triggered.connect(lambda: self.render_now_with_focus(
            target, tile_id=job.id if job.kind == 'Group' else None))
        menu.addAction(MENU_TEXT['render_queue_render_next'], lambda: self.render_next_requested.emit(job))
        action=menu.addAction(MENU_TEXT['render_queue_render_again'])
        action.setEnabled(any(candidate.recipe for candidate in self.queue.jobs if candidate.id==job.id or candidate.group_id==job.id))
        action.triggered.connect(lambda:self.queue.render_again(job.id))
        cancelled = [entry for entry in members if entry.state == 'Cancelled' and entry.recipe]
        requeue = menu.addAction(MENU_TEXT['render_queue_re_cue'])
        requeue.setEnabled(bool(cancelled))
        def requeue_cancelled():
            for entry in cancelled:
                self.queue.requeue(entry)
        requeue.triggered.connect(requeue_cancelled)
        menu.addSeparator()
        if job.state == 'Complete' and job.kind == 'Video' and job.render_group is not None:
            for label, render_now in REFRESH:
                action = menu.addAction(label)
                action.setEnabled(not job.packing_inputs)
                action.triggered.connect(lambda checked=False, now=render_now: self.refresh_requested.emit(job, now))
        elif (job.state == 'Waiting' and job.kind != 'Group') or self.queue.can_refresh_active_video(job):
            refresh = menu.addAction(MENU_TEXT['render_queue_refresh_job_from_current_edits'])
            refresh.setEnabled(not job.packing_inputs)
            refresh.triggered.connect(lambda: self.refresh_requested.emit(job, False))
        menu.addSeparator()
        if job.group_id:
            collapsed = job.group_id in self.collapsed_groups
            menu.addAction(MENU_TEXT['render_queue_expand_group'] if collapsed else MENU_TEXT['render_queue_collapse_group'], lambda: self.toggle_group(job.group_id))
        cast = getattr(self.owner, 'cast_preview', None)
        if cast is not None:
            menu.addAction(MENU_TEXT['render_queue_open_in_browser'], cast.open_in_browser)
        if job.kind != 'Group':
            from .panel_design import add_status_menu
            definitions = getattr(self.owner, 'project_status_tags', lambda: [])()
            add_status_menu(menu, 'Status', definitions, job.status_tag,
                            lambda name: self.set_job_status(job, name))
        def rename():
            name, accepted = QInputDialog.getText(self, 'Rename job', 'Job name', text=job.group_title if job.kind == 'Group' else job.title)
            if accepted and name.strip():
                for member in members:
                    if job.kind == 'Group':
                        member.group_title = name.strip()
                    else:
                        member.title = name.strip()
                self.queue.changed.emit()
        menu.addAction(MENU_TEXT['render_queue_rename_job'], rename)
        from .video_job_bundle import job_directory
        from .revision_jobs import archive_for
        backups = (archive_for(job_directory(member.id) / 'inputs') for member in members
                   if member.portable.get('input_bundle') and not member.packing_inputs)
        backup = next((path for path in backups if path.is_file()), None)
        load = menu.addAction(MENU_TEXT['render_queue_load_backup_project'])
        load.setEnabled(backup is not None)
        load.triggered.connect(lambda: self.backup_requested.emit(str(backup), job.title.lstrip('▾▸ ')))
        folder = job_directory(job.id)
        if job.portable.get('input_bundle') or folder.is_dir():
            open_folder = menu.addAction(MENU_TEXT['render_queue_open_job_folder'])
            open_folder.setEnabled(not job.packing_inputs and folder.is_dir())
            open_folder.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
        return menu

    def selected_job(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item and item.flags() & Qt.ItemFlag.ItemIsEnabled else None

    def update_stage_animation(self):
        animate = self.isVisible() and any(job.state in ACTIVE_STATES and
            job.group_id not in self.collapsed_groups for job in self.queue.jobs)
        if animate and not self.stage_timer.isActive():
            self.stage_timer.start()
        elif not animate:
            self.stage_timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self.update_stage_animation()

    def hideEvent(self, event):
        self.stage_timer.stop()
        self.cancel_render_focus()
        super().hideEvent(event)

    def render_now_with_focus(self, job, *, tile_id=None):
        requested = self.queue.render_now(job)
        if requested is None or tile_id is None or not self.isVisible():
            return
        self.cancel_render_focus()
        if requested is not job:
            tile_id = (requested.group_id or requested.id) if tile_id == job.group_id else requested.id
        self._focus_tile_id = tile_id
        QTimer.singleShot(0, self, self.start_render_focus)

    def cancel_render_focus(self):
        self._focus_tile_id = None
        if self._render_focus is not None:
            self._render_focus.stop()
            self._render_focus.deleteLater()
            self._render_focus = None
        self.list.pulse_item = None
        self.list.pulse_strength = 0.0
        self.list.viewport().update()

    def start_render_focus(self):
        if not self.isVisible() or self._focus_tile_id is None:
            return
        self.refresh()
        item = self.focus_tile()
        if item is None:
            self.cancel_render_focus()
            return
        if not Motion.enabled(self):
            self.list.scrollToItem(item, QListWidget.ScrollHint.PositionAtTop)
            self.cancel_render_focus()
            return
        viewport = self.list.viewport().rect()
        if viewport.contains(self.list.visualItemRect(item)):
            self.pulse_render_focus()
        else:
            self.scroll_render_focus(center=True, finished=self.pulse_render_focus)

    def focus_tile(self):
        item = self._queue_items.get(self._focus_tile_id)
        if item is not None and item.isHidden():
            job = item.data(Qt.ItemDataRole.UserRole)
            item = self._queue_items.get(job.group_id)
        return item

    def animate_render_focus(self, duration, update, finished, *, easing):
        animation = Motion(self, duration, easing=easing)
        animation.value_changed.connect(update)

        def complete():
            self._render_focus = None
            animation.deleteLater()
            if self._focus_tile_id is not None:
                finished()

        self._render_focus = animation
        animation.finished.connect(complete)
        animation.start()

    def scroll_render_focus(self, *, center, finished):
        bar = self.list.verticalScrollBar()
        initial = bar.value()

        def scroll(fraction):
            item = self.focus_tile()
            if item is None:
                self.cancel_render_focus()
                return
            rect = self.list.visualItemRect(item)
            offset = (self.list.viewport().height() - rect.height()) // 2 if center else 0
            target = min(bar.maximum(), max(bar.minimum(), bar.value() + rect.top() - offset))
            bar.setValue(round(initial + (target - initial) * fraction))

        self.animate_render_focus(260 if center else 340, scroll, finished,
                                  easing=QEasingCurve.Type.InOutCubic)

    def pulse_render_focus(self):
        def pulse(fraction):
            self.list.pulse_item = self.focus_tile()
            self.list.pulse_strength = .85 * sin(2 * pi * fraction) ** 2
            self.list.viewport().update()

        def slide():
            self.list.pulse_strength = 0.0
            self.scroll_render_focus(center=False, finished=self.cancel_render_focus)

        self.animate_render_focus(440, pulse, slide, easing=QEasingCurve.Type.Linear)

    def schedule_refresh(self):
        if not self.refresh_timer.isActive():
            self.refresh_timer.start()

    def refresh(self):
        selected=self.selected_job();key=selected.id if selected else None
        self.list.blockSignals(True)
        scroll=self.list.verticalScrollBar().value()
        top = next((self.list.item(row) for row in range(self.list.count())
                    if not self.list.item(row).isHidden() and self.list.visualItemRect(self.list.item(row)).bottom() >= 0), None)
        top_key = top.data(Qt.ItemDataRole.UserRole).id if top else None
        top_offset = self.list.visualItemRect(top).top() if top else 0
        entries = []
        seen = set()
        groups = {}
        for job in self.queue.jobs:
            if job.group_id:
                groups.setdefault(job.group_id, []).append(job)
        positions = self.queue.waiting_positions()
        for job in self.queue.jobs:
            if job.group_id and job.group_id not in seen:
                seen.add(job.group_id)
                group_jobs = groups[job.group_id]
                state=next((candidate.state for candidate in group_jobs if candidate.state in ACTIVE_STATES), 'Complete' if all(candidate.state=='Complete' for candidate in group_jobs) else 'Failed' if any(candidate.state=='Failed' for candidate in group_jobs) else 'Cancelled')
                header=RenderJob(('▸ ' if job.group_id in self.collapsed_groups else '▾ ')+job.group_title,
                                 job.project_id,job.source,'','Group',id=job.group_id,group_id=job.group_id,state=state)
                entries.append(header)
            entries.append(job)
        self.fold.setEnabled(bool(seen))
        self.fold.setText('Expand all' if seen and seen <= self.collapsed_groups else 'Collapse all')
        existing_ids = [self.list.item(row).data(Qt.ItemDataRole.UserRole).id for row in range(self.list.count())]
        old = set(existing_ids)
        live = {job.id for job in entries}
        rebuild = [key_id for key_id in existing_ids if key_id in live] != [job.id for job in entries if job.id in old]
        self.list.row_sizes.clear()
        added = []
        if rebuild:
            self.list.pulse_item = None
            self.list.exit_motion.stop()
            self.list.departures.clear()
            self.list.clear()
        elif old - live or self.list.departures:
            self.list.retire_rows(live)
        self._queue_items = {}
        row = 0
        for job in entries:
            while row < self.list.count() and self.list.item(row).data(Qt.ItemDataRole.UserRole).id in self.list.departures:
                row += 1
            new = job.id not in old
            item = QListWidgetItem() if rebuild or new else self.list.item(row)
            item.setData(Qt.ItemDataRole.UserRole,job)
            if job.project_id and job.render_group is not None and hasattr(self.owner, 'timeline_group_status'):
                job.status_tag = self.owner.timeline_group_status(job.project_id, job.render_group, job.status_tag)
            color = self.status_colors.get(job.status_tag.casefold())
            item.setData(Qt.ItemDataRole.UserRole + 2, [color] if color else [])
            if rebuild:
                self.list.addItem(item)
            elif new:
                self.list.insertItem(row, item)
            if new and job.state in ACTIVE_STATES:
                added.append(item)
            item.setHidden(job.kind != 'Group' and job.group_id in self.collapsed_groups)
            self._queue_items[job.id] = item
            item.setData(Qt.ItemDataRole.UserRole+1,positions.get(job.id, 0))
            group = f'\nGroup {job.display_group}' if job.display_group is not None else ''
            item.setToolTip(job.title+group+'\n'+job.state+' · '+job.source.title()+'\n'+job.model_label+'\n'+job.error+
                            ('\nDrag this tile to copy the output file.' if job.output_path else ''))
            if rebuild and job.id==key:self.list.setCurrentItem(item)
            row += 1
        if key not in live:
            self.list.setCurrentItem(next((item for item in self._queue_items.values() if not item.isHidden()), None))
        self.list.doItemsLayout()
        anchor = next((self.list.item(row) for row in range(self.list.count())
                       if self.list.item(row).data(Qt.ItemDataRole.UserRole).id == top_key), None)
        if anchor is not None and top_key in live:
            self.list.verticalScrollBar().setValue(
                self.list.verticalScrollBar().value() + self.list.visualItemRect(anchor).top() - top_offset)
        else:
            self.list.verticalScrollBar().setValue(scroll)
        if added and self.list.isVisible() and Motion.enabled(self.list):
            viewport = self.list.viewport().rect()
            self.list.start_arrivals([item.data(Qt.ItemDataRole.UserRole).id for item in added
                                      if not item.isHidden() and self.list.visualItemRect(item).intersects(viewport)])
        self.list.pulse_item = self.focus_tile()
        self.list.blockSignals(False);self.list.viewport().update()
        self.update_stage_animation()
        self.summary.setText(f"{sum(j.state in ('Rendering','Cancelling') for j in self.queue.jobs)} rendering · {sum(j.state=='Waiting' for j in self.queue.jobs)} waiting")
        remaining=len(self.queue.remaining_video_jobs)
        if remaining:
            estimate=self.queue.estimated_video_seconds
            guide=progress_text(dict(message='Video queue guide',eta_seconds=estimate)) if estimate is not None else 'Video queue guide · estimating…'
            self.summary.setText(self.summary.text()+'\n'+guide+f' · {remaining} remaining'+(' (rendering time; queue paused)' if self.queue.paused else ''))
        waiting_gpu=next((job for job in self.queue.jobs if job.state=='Waiting' and job.message.startswith('Waiting for GPU')),None)
        if waiting_gpu:self.summary.setText(self.summary.text()+'\n'+waiting_gpu.message)
        self.pause.blockSignals(True);self.pause.setChecked(self.queue.paused);self.pause.blockSignals(False)
        self.pause.setText('Resume queue' if self.queue.paused else 'Pause queue');self.update_details()
        self.sweep.setEnabled(any(job.state not in ACTIVE_STATES for job in self.queue.jobs))

    def reorder_jobs(self, job_id, before_id, group):
        if self.queue.move_job(job_id, before_id, destination_group=group):
            self.file_status.hide()
        else:
            self.file_status.show()
            self.file_status.setText('Drop into a group from the same project and keep jobs after their required inputs.')

    def update_details(self):
        job=self.selected_job();self.cancel.setEnabled(bool(job and (job.state in ACTIVE_STATES if job.kind!='Group' else any(j.group_id==job.group_id and j.state in ACTIVE_STATES for j in self.queue.jobs))))
        self.cleanup.setEnabled(self.can_cleanup(job))
        self.details.parentWidget().setVisible(bool(job and (job.error or job.kind != 'Video')))
        if job is None:self.details.setText('No queued renders');self.progress.clear();return
        self.details.setText(job.title+'\n'+job.model_label+' · '+job.kind+('\n'+job.details if job.details else ''))
        text=job.state+(' · '+f'{job.percent:.0f}%' if job.percent is not None else '')
        self.progress.setText(text+(' · '+job.message if job.message else '')+('\n'+job.error if job.error else ''))

    def cancel_selected(self):
        job=self.selected_job()
        if job:
            if job.group_id:
                for child in tuple(self.queue.jobs):
                    if child.group_id==job.group_id:self.queue.cancel_job(child.id)
            else:self.queue.cancel_job(job.id)

    def activate_tile(self,item):
        job=item.data(Qt.ItemDataRole.UserRole)
        if job.project_id:
            self.project_requested.emit(job.project_id, job.render_group)
        if job.kind != 'Group':
            return
        self.toggle_group(job.group_id)

    def toggle_all_groups(self):
        groups = {job.group_id for job in self.queue.jobs if job.group_id}
        if groups <= self.collapsed_groups:
            self.collapsed_groups.difference_update(groups)
        else:
            self.collapsed_groups.update(groups)
        self.queue.changed.emit()

    def toggle_group(self, group):
        if group in self.collapsed_groups:
            self.collapsed_groups.remove(group)
        else:
            self.collapsed_groups.add(group)
        self.queue.changed.emit()

    def can_cleanup(self,job):
        if not job or not job.group_id:return False
        jobs=[j for j in self.queue.jobs if j.group_id==job.group_id]
        paths={j.output_path for j in jobs if j.intermediate and j.output_path}
        by_id={j.id:j for j in self.queue.jobs}
        for active in self.queue.jobs:
            if active.state not in ACTIVE_STATES:continue
            required={by_id[key].output_path for key in active.dependencies if key in by_id}
            if paths & required:return False
        return (not any(j.state in ACTIVE_STATES and j.kind=='Video' and j.project_id==job.project_id for j in self.queue.jobs)
                and any(not j.intermediate and j.state=='Complete' and j.output_path and Path(j.output_path).is_file() for j in jobs)
                and any(j.intermediate and j.output_path and Path(j.output_path).is_file() for j in jobs))

    def cleanup_selected(self):
        job=self.selected_job()
        if not self.can_cleanup(job):return
        blocks=[j for j in self.queue.jobs if j.group_id==job.group_id and j.intermediate and j.output_path]
        finals={Path(j.output_path).resolve() for j in self.queue.jobs if not j.intermediate and j.output_path}
        paths=[j.output_path for j in blocks if Path(j.output_path).resolve() not in finals]
        if QMessageBox.question(self,'Clean up block videos',
            f'Delete {len(paths)} intermediate block video(s)? The final blended video will be kept. Deleted blocks must be rendered again on the next build.')!=QMessageBox.StandardButton.Yes:return
        self.cleanup.setEnabled(False)
        def remove():
            removed=[]
            for path in paths:
                try:Path(path).unlink(missing_ok=True);removed.append(path)
                except OSError as error:return removed,str(error)
            return removed,''
        def ready(result):
            removed,error=result
            for block in blocks:
                if block.output_path in removed:block.output_path='';block.message='Intermediate video cleaned up'
            self.file_status.show()
            self.file_status.setText(error or 'Intermediate block videos removed. Blended video kept.')
            self.queue.changed.emit()
        self.queue.executor(remove,(),ready,lambda error:self.file_status.setText(str(error)))

    def file_action(self,job,action):
        if action == 'Timeline':
            from .conditioning_view import ConditioningView
            ConditioningView(self, job).open()
            return
        path=Path(job.output_path)
        if not path.is_file():return
        if action=='Folder':
            if sys.platform in {'win32','darwin'}:
                program,args=('explorer.exe',['/select,',str(path)]) if sys.platform=='win32' else ('/usr/bin/open',['-R',str(path)])
                result=QProcess.startDetached(program,args)
                opened=result[0] if isinstance(result,tuple) else result
                if not opened:QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
                return
            try:
                from PySide6.QtDBus import QDBusConnection,QDBusMessage
                message=QDBusMessage.createMethodCall('org.freedesktop.FileManager1','/org/freedesktop/FileManager1','org.freedesktop.FileManager1','ShowItems')
                message.setArguments([[QUrl.fromLocalFile(str(path)).toString()], ''])
                reply=QDBusConnection.sessionBus().call(message,timeout=1000)
                if reply.type()!=QDBusMessage.MessageType.ErrorMessage:return
            except ImportError:pass
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
            return
        self.export_requested.emit(job)
