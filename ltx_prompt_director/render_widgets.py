"""Compact queue cards and transient rendering overlays for project thumbnails."""
from math import cos, sin, pi
from pathlib import Path
import sys
import time
import base64
from html import escape
from functools import lru_cache
from PySide6.QtCore import Qt, QRect, QRectF, QSize, QTimer, QProcess, QMimeData, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPen, QPainter, QPixmap, QDrag, QDesktopServices
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QStyledItemDelegate, QStyle, QVBoxLayout, QWidget, QMessageBox, QMenu, QInputDialog, QLineEdit, QSlider, QStyleOptionSlider)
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


@lru_cache(maxsize=1)
def stage_sheet():
    return QPixmap(str(Path(__file__).parent / 'assets' / 'render-stages.png'))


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
    file_action = Signal(object, str)
    delete_requested = Signal(str)
    reorder_requested = Signal(str, object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ui_scale = 1
        self.drop_y=None;self.drop_before=None;self.drop_valid=False;self.validate_drop=None
        self.setDragEnabled(True);self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)

    def mouseMoveEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        if item:
            job=item.data(Qt.ItemDataRole.UserRole)
            tooltip=job.title+'\n'+job.state+'\n'+job.model_label
            if job.group_badge:
                tooltip = (f'<img src="{job.group_badge}" width="120" height="72"><br>'
                           + escape(tooltip).replace('\n','<br>'))
            if QueueJobDelegate.delete_button(self.visualItemRect(item), self.ui_scale).contains(event.position().toPoint()):
                tooltip = 'Delete job and cancel dependent work'
            for area,label in QueueJobDelegate.file_buttons(self.visualItemRect(item), self.ui_scale):
                if job.output_path and area.contains(event.position().toPoint()):tooltip='Open containing folder' if label=='Folder' else 'Export file…'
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
        if item is None:
            visible = [self.item(i) for i in range(self.count()) if not self.item(i).isHidden()]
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

    def paintEvent(self,event):
        super().paintEvent(event)
        if self.drop_y is None:return
        painter=QPainter(self.viewport())
        painter.setPen(QPen(QColor('#67d9ec' if self.drop_valid else '#d47b69'),3))
        painter.drawLine(4,self.drop_y,max(4,self.viewport().width()-4),self.drop_y)
        painter.end()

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
        values = [('group', job.display_group),
                  ('model', job.model)]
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

    def sizeHint(self,option,index):
        job=index.data(Qt.ItemDataRole.UserRole)
        scale=self.parent().ui_scale
        extra=30 if job and job.state in ACTIVE_STATES and job.kind!='Group' else 0
        group = job and job.kind=='Group'
        width = self.parent().viewport().width() - (15 if job and job.group_id else 1) - 11 - round(43*scale)
        rows = len(self.metric_rows(job, option.fontMetrics, width)) if job and not group else 1
        height = option.fontMetrics.height()+20 if group else (option.fontMetrics.height()+4)*(2+rows)+20+extra
        return QSize(160, max(height, round((32 if group else 82)*scale)))

    def paint(self,painter,option,index):
        job=index.data(Qt.ItemDataRole.UserRole)
        if job is None:return
        scale=self.parent().ui_scale
        painter.save();painter.setClipRect(option.rect);painter.setRenderHint(painter.RenderHint.Antialiasing)
        card=option.rect.adjusted(15 if job.group_id and job.kind!='Group' else 1,2,-1,-2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        colors = index.data(Qt.ItemDataRole.UserRole + 2) or []
        if job.kind != 'Group':
            color = QColor(colors[0]) if colors else QColor()
            fill = color.darker(240) if color.isValid() else QColor('#213f4b' if selected else '#1d2b36')
            border = QColor('#67b5c7') if selected else color if color.isValid() else QColor('#354858')
            painter.setPen(border)
            painter.setBrush(fill)
            painter.drawRoundedRect(card, 4, 4)
        if job.kind=='Group':
            painter.setPen(QColor('#e2ebf1' if colors else '#abd8dc'))
            painter.drawText(card.adjusted(5,0,-34,0), Qt.AlignmentFlag.AlignVCenter,
                             option.fontMetrics.elidedText(job.title, Qt.TextElideMode.ElideRight, max(0,card.width()-39)))
            self.paint_delete(painter, option.rect, scale)
            painter.restore();return
        font=QFont(option.font);painter.setFont(font);fm=painter.fontMetrics();line=fm.height()+4
        text=card.adjusted(10,7,-round(43*scale),-7)
        # Both source text and icon are laid out against viewport-bounded card,
        # with a separate gutter after them before the scrollbar.
        source=job.remote_target.get('name','Network') if job.source=='network' else 'Cloud' if job.source=='cloud' else 'Local'
        source=fm.elidedText(source,Qt.TextElideMode.ElideRight,max(35,text.width()//2));source_width=fm.horizontalAdvance(source)+23
        source_rect=QRect(text.right()-source_width+1,text.y(),source_width,line)
        render_icon('local' if job.source=='network' else job.source).paint(painter,QRect(source_rect.x(),source_rect.y()+2,16,16))
        painter.setPen(QColor('#b7cbd9'));painter.drawText(source_rect.adjusted(21,0,0,0),Qt.AlignmentFlag.AlignVCenter,source)
        status=('Pending' if job.state=='Waiting' else job.state)+(' · #'+str(index.data(Qt.ItemDataRole.UserRole+1)) if job.state=='Waiting' else '')
        state_rect=QRect(text.x(),text.y(),max(0,source_rect.x()-text.x()-12),line)
        render_icon('waiting' if job.state=='Waiting' else 'rendering').paint(painter,QRect(state_rect.x(),state_rect.y()+2,16,16))
        painter.setPen(QColor('#e5b866' if job.state=='Waiting' else '#77d4e5'))
        label=state_rect.adjusted(23,0,0,0);painter.drawText(label,Qt.AlignmentFlag.AlignVCenter,fm.elidedText(status,Qt.TextElideMode.ElideRight,max(0,label.width())))
        painter.setPen(QColor('#e2ebf1'))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QRect(text.x(),text.y()+line+(line-18)//2,18,18),metric_image('shot'))
        title = QRect(text.x()+22,text.y()+line,max(1,text.width()-22),line)
        group = job.display_group
        title_text = f'Group {group} · {job.title}' if group is not None else job.title
        painter.drawText(title,Qt.AlignmentFlag.AlignVCenter,
                         fm.elidedText(title_text,Qt.TextElideMode.ElideRight,title.width()))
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
        if job.output_path and Path(job.output_path).is_file():
            for area, label in self.file_buttons(option.rect, scale):
                standard=QStyle.StandardPixmap.SP_DirOpenIcon if label=='Folder' else QStyle.StandardPixmap.SP_DialogSaveButton
                padding=round(4*scale)
                QApplication.style().standardIcon(standard).paint(painter,area.adjusted(padding,padding,-padding,-padding))
        self.paint_delete(painter, option.rect, scale)
        painter.restore()

    @staticmethod
    def delete_button(rect, scale=1):
        size=round(22*scale)
        return QRect(rect.right()-round(8*scale)-size+1, rect.top()+round(6*scale), size, size)

    @classmethod
    def paint_delete(cls, painter, rect, scale=1):
        area = cls.delete_button(rect, scale)
        painter.setPen(QColor('#e6a4a4'))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, '×')

    @classmethod
    def file_buttons(cls, rect, scale=1):
        first=cls.delete_button(rect, scale)
        step=first.height()+round(3*scale)
        return [(first.translated(0,step),'Folder'),(first.translated(0,2*step),'Export…')]

    def editorEvent(self,event,model,option,index):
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
        row=QHBoxLayout();row.addWidget(QLabel('RENDER QUEUE'));row.addStretch()
        self.fold = QPushButton('Collapse all')
        self.fold.clicked.connect(self.toggle_all_groups)
        row.addWidget(self.fold)
        self.sweep=QPushButton('Sweep')
        self.sweep.setToolTip('Clear completed, cancelled and failed jobs')
        self.sweep.clicked.connect(queue.sweep);row.addWidget(self.sweep)
        self.pause=QPushButton('Pause queue');self.pause.setCheckable(True);self.pause.toggled.connect(queue.set_paused);row.addWidget(self.pause);layout.addLayout(row)
        self.job_name = QLineEdit()
        self.job_name.setPlaceholderText('Job name (optional)')
        self.job_name.setAccessibleName('Job name for new renders')
        layout.addWidget(self.job_name)
        self.summary=QLabel();self.summary.setWordWrap(True);layout.addWidget(self.summary)
        self.collapsed_groups=set()
        self.list=JobFileList();self.list.setObjectName('renderQueueJobs');self.list.setSpacing(4)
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
        actions=QHBoxLayout();self.cancel=QPushButton('Cancel selected');self.cancel.clicked.connect(self.cancel_selected);actions.addWidget(self.cancel);actions.addStretch();actions.addWidget(QLabel('Local + Cloud'));layout.addLayout(actions)
        self.cleanup=QPushButton('Clean up block videos')
        self.cleanup.setToolTip('Delete intermediate blocks for the selected completed group; keep its blended video.')
        self.cleanup.clicked.connect(self.cleanup_selected)
        layout.addWidget(self.cleanup)
        self.file_status=QLabel();self.file_status.setWordWrap(True);layout.addWidget(self.file_status)
        note=QLabel('Local, Cloud and each network host render independently. Pause holds waiting jobs while active renders continue.');note.setWordWrap(True);note.setMinimumWidth(0);layout.addWidget(note)
        self.setStyleSheet('''#renderQueuePanel{background:#292929} #renderQueueJobs{background:#202020;border:1px solid #444;border-radius:4px;padding:5px} #renderJobDetails{background:#303030;border:1px solid #484848;border-radius:4px} #renderJobDetails QLabel{background:transparent;border:0}''')
        self.reload_status_tags()
        queue.changed.connect(self.refresh);self.refresh()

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
        item=self.list.itemAt(point)
        if item is None:return
        job=item.data(Qt.ItemDataRole.UserRole)
        menu=QMenu(self.list)
        if job.kind=='Image':
            action=menu.addAction('Edit Image…')
            action.setToolTip('Reopen this generated image in Flux to change the prompt, mask, crop and output settings.')
            spec=job.portable or {}
            source=spec.get('segment',{}).get('media_path') or spec.get('record',{}).get('sourceImage','')
            action.setEnabled(bool(job.output_path and Path(job.output_path).is_file()) or bool(source))
            def edit_image():
                from .image_upscale_ui import edit_job
                edit_job(self.owner,job)
            action.triggered.connect(edit_image)
            menu.addSeparator()
        members = [entry for entry in self.queue.jobs if entry.group_id == job.id] if job.kind == 'Group' else [job]
        target = next((entry for entry in members if entry.state == 'Waiting'),
                      next((entry for entry in members if entry.state not in ACTIVE_STATES and entry.recipe), None))
        immediate = menu.addAction('Render Now')
        immediate.setEnabled(target is not None)
        immediate.triggered.connect(lambda: self.queue.render_now(target))
        menu.addAction('Render Next', lambda: self.render_next_requested.emit(job))
        action=menu.addAction('Render Again')
        action.setEnabled(any(candidate.recipe for candidate in self.queue.jobs if candidate.id==job.id or candidate.group_id==job.id))
        action.triggered.connect(lambda:self.queue.render_again(job.id))
        cancelled = [entry for entry in members if entry.state == 'Cancelled' and entry.recipe]
        requeue = menu.addAction('Re-cue')
        requeue.setEnabled(bool(cancelled))
        def requeue_cancelled():
            for entry in cancelled:
                self.queue.requeue(entry)
        requeue.triggered.connect(requeue_cancelled)
        menu.addSeparator()
        if job.state == 'Complete' and job.kind == 'Video' and job.render_group is not None:
            for label, render_now in (('Refresh', False), ('Refresh and Render Now', True)):
                action = menu.addAction(label)
                action.setEnabled(not job.packing_inputs)
                action.triggered.connect(lambda checked=False, now=render_now: self.refresh_requested.emit(job, now))
        elif (job.state == 'Waiting' and job.kind != 'Group') or self.queue.can_refresh_active_video(job):
            refresh = menu.addAction('Refresh job from current edits')
            refresh.setEnabled(not job.packing_inputs)
            refresh.triggered.connect(lambda: self.refresh_requested.emit(job, False))
        menu.addSeparator()
        if job.group_id:
            collapsed = job.group_id in self.collapsed_groups
            menu.addAction('Expand group' if collapsed else 'Collapse group', lambda: self.toggle_group(job.group_id))
        cast = getattr(self.owner, 'cast_preview', None)
        if cast is not None:
            menu.addAction('Open in Browser', cast.open_in_browser)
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
        menu.addAction('Rename job…', rename)
        from .video_job_bundle import job_directory
        backups = (job_directory(member.id) / 'inputs/project.ltxd' for member in members
                   if member.portable.get('input_bundle') and not member.packing_inputs)
        backup = next((path for path in backups if path.is_file()), None)
        load = menu.addAction('Load backup project')
        load.setEnabled(backup is not None)
        load.triggered.connect(lambda: self.backup_requested.emit(str(backup), job.title.lstrip('▾▸ ')))
        if job.portable.get('input_bundle'):
            folder = job_directory(job.id)
            open_folder = menu.addAction('Open Job Folder')
            open_folder.setEnabled(not job.packing_inputs and (folder / 'inputs').is_dir())
            open_folder.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
        menu.exec(self.list.viewport().mapToGlobal(point))

    def selected_job(self):
        item=self.list.currentItem();return item.data(Qt.ItemDataRole.UserRole) if item else None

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
        super().hideEvent(event)

    def refresh(self):
        selected=self.selected_job();key=selected.id if selected else None
        self.list.blockSignals(True)
        scroll=self.list.verticalScrollBar().value()
        top = next((self.list.item(row) for row in range(self.list.count())
                    if not self.list.item(row).isHidden() and self.list.visualItemRect(self.list.item(row)).bottom() >= 0), None)
        top_key = top.data(Qt.ItemDataRole.UserRole).id if top else None
        top_offset = self.list.visualItemRect(top).top() if top else 0
        entries = []
        seen=set()
        for job in self.queue.jobs:
            if job.group_id and job.group_id not in seen:
                seen.add(job.group_id)
                group_jobs=[candidate for candidate in self.queue.jobs if candidate.group_id==job.group_id]
                state=next((candidate.state for candidate in group_jobs if candidate.state in ACTIVE_STATES), 'Complete' if all(candidate.state=='Complete' for candidate in group_jobs) else 'Failed' if any(candidate.state=='Failed' for candidate in group_jobs) else 'Cancelled')
                header=RenderJob(('▸ ' if job.group_id in self.collapsed_groups else '▾ ')+job.group_title,
                                 job.project_id,job.source,'','Group',id=job.group_id,group_id=job.group_id,state=state)
                entries.append(header)
            entries.append(job)
        self.fold.setEnabled(bool(seen))
        self.fold.setText('Expand all' if seen and seen <= self.collapsed_groups else 'Collapse all')
        existing_ids = [self.list.item(row).data(Qt.ItemDataRole.UserRole).id for row in range(self.list.count())]
        rebuild = existing_ids != [job.id for job in entries]
        if rebuild:
            self.list.clear()
        for row, job in enumerate(entries):
            item = QListWidgetItem() if rebuild else self.list.item(row)
            item.setData(Qt.ItemDataRole.UserRole,job)
            if job.project_id and job.render_group is not None and hasattr(self.owner, 'timeline_group_status'):
                job.status_tag = self.owner.timeline_group_status(job.project_id, job.render_group, job.status_tag)
            color = self.status_colors.get(job.status_tag.casefold())
            item.setData(Qt.ItemDataRole.UserRole + 2, [color] if color else [])
            if rebuild:
                self.list.addItem(item)
            item.setHidden(job.kind != 'Group' and job.group_id in self.collapsed_groups)
            item.setData(Qt.ItemDataRole.UserRole+1,self.queue.position(job))
            group = f'\nGroup {job.display_group}' if job.display_group is not None else ''
            item.setToolTip(job.title+group+'\n'+job.state+' · '+job.source.title()+'\n'+job.model_label+'\n'+job.error+
                            ('\nDrag this tile to copy the output file.' if job.output_path else ''))
            if rebuild and job.id==key:self.list.setCurrentItem(item)
        if rebuild and key is None and self.list.count():self.list.setCurrentRow(0)
        self.list.doItemsLayout()
        anchor = next((self.list.item(row) for row in range(self.list.count())
                       if self.list.item(row).data(Qt.ItemDataRole.UserRole).id == top_key), None)
        if anchor is not None:
            self.list.verticalScrollBar().setValue(
                self.list.verticalScrollBar().value() + self.list.visualItemRect(anchor).top() - top_offset)
        else:
            self.list.verticalScrollBar().setValue(scroll)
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
            self.file_status.setText('')
        else:
            self.file_status.setText('Drop into a group from the same project and keep jobs after their required inputs.')

    def update_details(self):
        job=self.selected_job();self.cancel.setEnabled(bool(job and (job.state in ACTIVE_STATES if job.kind!='Group' else any(j.group_id==job.group_id and j.state in ACTIVE_STATES for j in self.queue.jobs))))
        self.cleanup.setEnabled(self.can_cleanup(job))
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
            self.file_status.setText(error or 'Intermediate block videos removed. Blended video kept.')
            self.queue.changed.emit()
        self.queue.executor(remove,(),ready,lambda error:self.file_status.setText(str(error)))

    def file_action(self,job,action):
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
