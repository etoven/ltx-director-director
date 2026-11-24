"""Compact queue cards and transient rendering overlays for project thumbnails."""
from math import cos, sin, pi
from pathlib import Path
import sys
from PySide6.QtCore import Qt, QRect, QRectF, QSize, QTimer, QProcess, QMimeData, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPen, QPainter, QDrag, QDesktopServices
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QStyledItemDelegate, QStyle, QVBoxLayout, QWidget, QMessageBox, QMenu)
from .render_queue import ACTIVE_STATES, RenderJob
from .local_widgets import progress_text
from .file_dialogs import choose_document_save


def render_icon(name):
    return QIcon(str(Path(__file__).parent/'assets'/('render-'+name+'.svg')))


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
    reorder_requested = Signal(str, object)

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
        if job.state == 'Waiting':
            mime.setData('application/x-director-render-job', job.id.encode())
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.MoveAction)
            return
        if not job.output_path or not Path(job.output_path).is_file():
            return
        mime.setUrls([QUrl.fromLocalFile(job.output_path)])
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, event):
        if event.source() is self and event.mimeData().hasFormat('application/x-director-render-job'):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def drop_target(self,position):
        target=self.itemAt(position)
        if target and position.y()>self.visualItemRect(target).center().y():
            row=self.row(target)+1;job=target.data(Qt.ItemDataRole.UserRole)
            if job.kind=='Group':
                while row<self.count() and self.item(row).data(Qt.ItemDataRole.UserRole).group_id==job.group_id:row+=1
            target=self.item(row)
        before=target.data(Qt.ItemDataRole.UserRole).id if target else None
        y=self.visualItemRect(target).top() if target else self.visualItemRect(self.item(self.count()-1)).bottom()+2 if self.count() else 2
        return before,y

    def clear_drop(self):
        self.drop_y=None;self.drop_before=None;self.drop_valid=False;self.viewport().update()

    def dragMoveEvent(self,event):
        self.dragEnterEvent(event)
        if not event.isAccepted():self.clear_drop();return
        super().dragMoveEvent(event)
        ident=bytes(event.mimeData().data('application/x-director-render-job')).decode()
        self.drop_before,self.drop_y=self.drop_target(event.position().toPoint())
        self.drop_valid=self.validate_drop(ident,self.drop_before) if self.validate_drop else True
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
        before,_=self.drop_target(event.position().toPoint())
        ident=bytes(event.mimeData().data('application/x-director-render-job')).decode()
        self.reorder_requested.emit(ident,before)
        self.clear_drop();event.setDropAction(Qt.DropAction.MoveAction);event.accept()


class QueueJobDelegate(QStyledItemDelegate):
    """Paint only inside the list viewport; no oversized row widgets by the scrollbar."""
    def sizeHint(self,option,index):
        job=index.data(Qt.ItemDataRole.UserRole)
        scale=self.parent().ui_scale
        extra=30 if job and job.state in ACTIVE_STATES and job.kind!='Group' else 0
        group = job and job.kind=='Group'
        height = option.fontMetrics.height()+20 if group else option.fontMetrics.height()*3+26+extra
        return QSize(160, max(height, round((32 if group else 82)*scale)))

    def paint(self,painter,option,index):
        job=index.data(Qt.ItemDataRole.UserRole)
        if job is None:return
        scale=self.parent().ui_scale
        painter.save();painter.setClipRect(option.rect);painter.setRenderHint(painter.RenderHint.Antialiasing)
        card=option.rect.adjusted(15 if job.group_id and job.kind!='Group' else 1,2,-1,-2)
        if job.kind=='Group':
            painter.setPen(QColor('#abd8dc'))
            painter.drawText(card.adjusted(5,0,-34,0), Qt.AlignmentFlag.AlignVCenter,
                             option.fontMetrics.elidedText(job.title, Qt.TextElideMode.ElideRight, max(0,card.width()-39)))
            self.paint_delete(painter, option.rect, scale)
            painter.restore();return
        selected=bool(option.state & QStyle.StateFlag.State_Selected)
        painter.setPen(QColor('#67b5c7' if selected else '#354858'));painter.setBrush(QColor('#213f4b' if selected else '#1d2b36'))
        painter.drawRoundedRect(card,4,4)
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
        for offset,value,color in ((1,job.title,'#e2ebf1'),(2,job.model_label+' · '+job.kind,'#aabac7')):
            painter.setPen(QColor(color));area=QRect(text.x(),text.y()+offset*line,text.width(),line)
            painter.drawText(area,Qt.AlignmentFlag.AlignVCenter,fm.elidedText(value,Qt.TextElideMode.ElideRight,max(0,area.width())))
        if job.state in ACTIVE_STATES:
            # Match Video Preview's pill using this paint device. Grabbing a
            # child widget here reenters QWidget painting and can crash Qt's
            # backing store before the first remote preview arrives.
            pill_font=QFont(option.font);pill_font.setPixelSize(11)
            painter.setFont(pill_font);pill_metrics=painter.fontMetrics()
            label=pill_metrics.elidedText(progress_text(job.progress_event),Qt.TextElideMode.ElideRight,max(1,text.width()-20))
            width=min(max(1,text.width()),pill_metrics.horizontalAdvance(label)+20)
            pill=QRect(text.right()-width+1,text.y()+3*line+2,width,pill_metrics.height()+10)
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


class RenderQueuePanel(QWidget):
    project_requested=Signal(str)
    export_requested=Signal(object)
    def __init__(self,queue,parent=None):
        super().__init__(parent);self.queue=queue;self.setObjectName('renderQueuePanel')
        self.setMinimumWidth(0);self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        layout=QVBoxLayout(self);layout.setContentsMargins(10,10,10,10);layout.setSpacing(8)
        row=QHBoxLayout();row.addWidget(QLabel('RENDER QUEUE'));row.addStretch()
        self.sweep=QPushButton('Sweep')
        self.sweep.setToolTip('Clear completed, cancelled and failed jobs')
        self.sweep.clicked.connect(queue.sweep);row.addWidget(self.sweep)
        self.pause=QPushButton('Pause queue');self.pause.setCheckable(True);self.pause.toggled.connect(queue.set_paused);row.addWidget(self.pause);layout.addLayout(row)
        self.summary=QLabel();self.summary.setWordWrap(True);layout.addWidget(self.summary)
        self.collapsed_groups=set()
        self.list=JobFileList();self.list.setObjectName('renderQueueJobs');self.list.setSpacing(4)
        self.list.setItemDelegate(QueueJobDelegate(self.list));self.list.setMinimumWidth(0)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.list.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
        self.list.file_action.connect(self.file_action)
        self.list.delete_requested.connect(queue.delete_job)
        self.list.reorder_requested.connect(self.reorder_jobs)
        self.list.validate_drop=lambda ident,before:queue.move_job(ident,before,dry_run=True)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.context_menu)
        self.list.itemClicked.connect(self.toggle_group)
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
        note=QLabel('Jobs render in order. Pausing holds waiting jobs; the active render continues.');note.setWordWrap(True);note.setMinimumWidth(0);layout.addWidget(note)
        self.setStyleSheet('''#renderQueuePanel{background:#292929} #renderQueueJobs{background:#202020;border:1px solid #444;border-radius:4px;padding:5px} #renderJobDetails{background:#303030;border:1px solid #484848;border-radius:4px} #renderJobDetails QLabel{background:transparent;border:0}''')
        queue.changed.connect(self.refresh);self.refresh()

    def context_menu(self,point):
        item=self.list.itemAt(point)
        if item is None:return
        job=item.data(Qt.ItemDataRole.UserRole)
        menu=QMenu(self.list)
        action=menu.addAction('Render Again')
        action.setEnabled(any(candidate.recipe for candidate in self.queue.jobs if candidate.id==job.id or candidate.group_id==job.id))
        action.triggered.connect(lambda:self.queue.render_again(job.id))
        if job.portable.get('input_bundle'):
            from .video_job_bundle import job_directory

            folder = job_directory(job.id)
            open_folder = menu.addAction('Open Job Folder')
            open_folder.setEnabled(not job.packing_inputs and (folder / 'inputs').is_dir())
            open_folder.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))))
        menu.exec(self.list.viewport().mapToGlobal(point))

    def selected_job(self):
        item=self.list.currentItem();return item.data(Qt.ItemDataRole.UserRole) if item else None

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
        existing_ids = [self.list.item(row).data(Qt.ItemDataRole.UserRole).id for row in range(self.list.count())]
        rebuild = existing_ids != [job.id for job in entries]
        if rebuild:
            self.list.clear()
        for row, job in enumerate(entries):
            item = QListWidgetItem() if rebuild else self.list.item(row)
            item.setData(Qt.ItemDataRole.UserRole,job)
            if rebuild:
                self.list.addItem(item)
            item.setHidden(job.kind != 'Group' and job.group_id in self.collapsed_groups)
            item.setData(Qt.ItemDataRole.UserRole+1,self.queue.position(job))
            item.setToolTip(job.title+'\n'+job.state+' · '+job.source.title()+'\n'+job.model_label+'\n'+job.error+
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

    def reorder_jobs(self, job_id, before_id):
        if self.queue.move_job(job_id, before_id):
            self.file_status.setText('')
        else:
            self.file_status.setText('Keep waiting jobs after their dependencies and each generation together.')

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

    def toggle_group(self,item):
        job=item.data(Qt.ItemDataRole.UserRole)
        if job.project_id:self.project_requested.emit(job.project_id)
        if job.kind!='Group':return
        if job.group_id in self.collapsed_groups:self.collapsed_groups.remove(job.group_id)
        else:self.collapsed_groups.add(job.group_id)
        self.refresh()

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
