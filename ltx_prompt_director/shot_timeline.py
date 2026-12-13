"""Time-scaled NLA tracks for completed movies and their linked source audio."""
from pathlib import Path
from collections import OrderedDict
import copy
import math
from PySide6.QtCore import QObject, QEvent, Qt, Signal, QRectF, QPoint, QItemSelectionModel
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPainterPath, QIcon, QActionGroup, QKeySequence
from PySide6.QtWidgets import QScrollArea, QWidget, QListWidget, QAbstractItemView, QMenu
from .media import TIMELINE_VIDEO_SUFFIXES
from .studio_ui import paint_track_grip, paint_trim_labels, paint_frame_positions, timeline_frames, snap
from .shot_sequence import shot_layout, settings, transitions, FPS, MODES, bake_frame_range


def paint_blend_count(painter,fade,frames):
    """Label the actual overlap window without covering the strip's time labels."""
    painter.save()
    font=painter.font();font.setPixelSize(11);font.setBold(True);painter.setFont(font)
    text=f'{frames}f';metrics=painter.fontMetrics()
    width=metrics.horizontalAdvance(text)+10
    badge=QRectF(fade.left()+max(3,(fade.width()-width)/2),fade.top()+21,width,metrics.height()+4)
    painter.fillRect(badge,QColor(12,21,31,235));painter.setPen(QColor('#f5cd89'))
    painter.drawText(badge,Qt.AlignmentFlag.AlignCenter,text)
    painter.restore()


def bake_marker_menu(parent, options, frame, count, apply):
    menu = QMenu(parent)
    frame = max(0, min(count - 1, frame))
    keys = ('bake_start_frame', 'bake_end_frame')
    saved = {key: options[key] for key in keys if key in options}
    start, end = bake_frame_range(saved, count)
    for label, key, enabled in [('start', keys[0], frame <= end), ('end', keys[1], frame >= start)]:
        action = menu.addAction(f'Set bake {label} at frame {frame + 1}')
        action.setEnabled(enabled)
        action.triggered.connect(lambda checked=False, key=key: apply({**saved, key: frame}))
    menu.addSeparator()
    menu.addAction('Reset to full project', lambda: apply({})).setEnabled(bool(saved))
    return menu


class BakeMarkerDrag(QObject):
    """Drag either inclusive bake boundary on a ruler's own time scale."""
    moved = Signal(str, int)

    def __init__(self, widget, options, count, x_at, time_at, height):
        super().__init__(widget)
        self.options = options
        self.count = count
        self.x_at = x_at
        self.time_at = time_at
        self.height = height
        self.key = None
        self.offset = 0.
        self.frame = 0
        widget.setMouseTracking(True)
        widget.installEventFilter(self)

    def preview(self, options):
        return {**options, self.key: self.frame} if self.key else options

    def handle(self, point):
        options = self.options()
        count = self.count()
        if options is None or count <= 0 or not 0 <= point.y() < self.height():
            return None
        start, end = bake_frame_range(options, count)
        hits = []
        for key, frame, edge, direction in (('bake_start_frame', start, start, 1),
                                           ('bake_end_frame', end, end + 1, -1)):
            offset = point.x() - self.x_at(edge / FPS)
            if abs(offset) <= 4 or (point.y() <= 10 and 0 <= offset * direction <= 10):
                hits.append((abs(offset), key, frame, offset))
        return min(hits)[1:] if hits else None

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind in (QEvent.Type.Hide, QEvent.Type.UngrabMouse):
            self.key = None
            return False
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            hit = self.handle(event.position())
            if hit:
                self.key, self.frame, self.offset = hit
                widget.setCursor(Qt.CursorShape.SizeHorCursor)
                return True
        if kind == QEvent.Type.MouseMove and not self.key and not event.buttons():
            if self.handle(event.position()):
                widget.setCursor(Qt.CursorShape.SizeHorCursor)
                return True
            if widget.cursor().shape() == Qt.CursorShape.SizeHorCursor:
                widget.unsetCursor()
        releasing = kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton
        if not self.key or not (kind == QEvent.Type.MouseMove or releasing):
            return False
        count = self.count()
        options = self.options()
        if count > 0 and options is not None:
            start, end = bake_frame_range(options, count)
            seconds = self.time_at(event.position().x() - self.offset)
            owner = widget.window()
            if hasattr(owner, 'studio_snap'):
                seconds = snap(owner, seconds)
            edge = round(seconds * FPS)
            if self.key == 'bake_start_frame':
                self.frame = max(0, min(end, edge))
                original = start
            else:
                self.frame = max(start, min(count - 1, edge - 1))
                original = end
            if releasing and self.frame != original:
                self.moved.emit(self.key, self.frame)
        if releasing:
            self.key = None
            widget.unsetCursor()
        widget.update()
        return True


def paint_bake_markers(painter, options, count, x_at, height):
    if count <= 0:
        return
    first, last = bake_frame_range(options, count)
    painter.save()
    for frame, direction, color in [(first, 1, '#68d6ab'), (last + 1, -1, '#eb9979')]:
        x = round(x_at(frame / FPS))
        painter.setPen(QPen(QColor(color), 2))
        painter.drawLine(x, 1, x, height - 1)
        painter.drawLine(x, 2, x + direction * 8, 2)
        label = f'In {frame}f' if direction == 1 else f'Out {count-frame}f'
        width = painter.fontMetrics().horizontalAdvance(label) + 4
        painter.drawText(QRectF(x+4 if direction == 1 else x-width-4, 3, width, 15),
                         Qt.AlignmentFlag.AlignVCenter, label)
    painter.restore()


class ShotTimeline(QScrollArea):
    view_changed = Signal()
    movies_dropped = Signal(list,int)
    movies_replaced = Signal(list,str)
    status_requested = Signal(list,str)
    side_requested = Signal(list,str)
    blend_requested = Signal(list,str)
    remove_requested = Signal()
    order_changed = Signal()
    itemDoubleClicked = Signal(object)
    seek_requested = Signal(int)
    frame_seek_requested = Signal(int)
    scrub_started = Signal()
    scrub_finished = Signal()
    export_requested = Signal(str)
    bake_marker_requested = Signal(QPoint, float, int)
    trim_started = Signal()
    trim_requested = Signal(str,int,int)
    overlap_requested = Signal(str,float)
    overlap_preview_requested = Signal(object,object)
    split_requested = Signal(str,int)
    LEFT = 94
    TOP = 43
    TRACK = 56
    AUDIO_TRACK = 32

    def __init__(self, parent=None):
        super().__init__(parent)
        self.track_sections = None
        self.setObjectName('shotTimeline');self.setProperty('dropActive',False)
        self.items = QListWidget(self)
        self.items.hide()
        self.items.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.canvas = TimelineCanvas(self)
        self.setWidget(self.canvas)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(150)
        self.scale = 38.0
        self.total = 0.0
        self.clips = []
        self.playhead = 0.0
        self.coverage=[]
        self.conditioning_audio = None
        self.replace_target=None
        self.drop_target=None
        self.status_tags=[];self.statuses={}
        self._thumbnails=OrderedDict();self._waveforms={}
        self._fit = True
        self.items.itemSelectionChanged.connect(self.canvas.update)

    # Keep ordering/selection in a Qt model, without displaying a second shot list.
    def clear(self):self.items.clear()
    def addItem(self, item):self.items.addItem(item)
    def item(self, index):return self.items.item(index)
    def count(self):return self.items.count()
    def selectedItems(self):return self.items.selectedItems()
    def currentRow(self):return self.items.currentRow()
    def setCurrentRow(self, row):
        self.items.setCurrentRow(row,QItemSelectionModel.SelectionFlag.ClearAndSelect);self.canvas.update()
    def takeItem(self, row):return self.items.takeItem(row)
    def insertItem(self, row, item):self.items.insertItem(row,item)

    def set_shots(self, shots, overlap):
        options=settings(overlap if isinstance(overlap,dict) else {'overlap':overlap})
        self._shots=[copy.copy(shot) for shot in shots];self._options=options
        from .shot_preview_cache import source_identity
        spans = {shot.id: (source_identity(shot), shot.trim_start, shot.duration) for shot in shots}
        previous = getattr(self, '_source_spans', {})
        ids = {ident for ident, span in spans.items() if previous.get(ident) == span}
        self._source_spans = spans
        self._full_waveforms={key:value for key,value in getattr(self,'_full_waveforms',{}).items() if key in ids}
        self._waveforms={key:value for key,value in self._waveforms.items() if key in ids}
        self._thumbnails=OrderedDict((key,value) for key,value in self._thumbnails.items() if key in ids)
        joins,count=shot_layout(shots,options)
        outgoing=transitions([shot.id for shot in shots],options)
        self.total = count/FPS
        posters = {(clip['id'],clip.get('preview_path')):clip['preview'] for clip in self.clips if clip['id'] in ids}
        self.clips=[]
        end=0.0
        for index,shot in enumerate(shots):
            amount=joins[index-1]/FPS if index else 0.0
            start=end-amount
            self.clips.append(dict(start=start,end=start+shot.duration,overlap=amount,
                                   source_start=int(shot.trim_start or 0),source_end=int(shot.trim_start or 0)+max(1,round(shot.duration*FPS)),
                                   source_frames=shot.media_duration_frames or int(shot.trim_start or 0)+max(1,round(shot.duration*FPS)),
                                   name=shot.name,preview=posters.get((shot.id,shot.preview_path),QPixmap()),preview_path=shot.preview_path,id=shot.id,thumbs=self._thumbnails.get(shot.id,[]),peaks=self._waveforms.get(shot.id,[]),source_peaks=self._full_waveforms.get(shot.id,[]),
                                   transition=outgoing[index] if index<len(outgoing) else None,
                                   custom_transition=shot.id in options.get('shot_transitions',{})))
            end=start+shot.duration
        owner = self.window()
        paths = {clip['preview_path'] for clip in self.clips if clip['preview_path'] and clip['preview'].isNull()}
        if paths and hasattr(owner, 'start_disk_job'):
            from .ui import read_tile_image
            def install(images):
                if self._source_spans is not spans:
                    return
                for clip in self.clips:
                    if clip['preview_path'] in images:
                        clip['preview'] = QPixmap.fromImage(images[clip['preview_path']])
                self.canvas.update()
            owner.start_disk_job(lambda: {path:read_tile_image(path) for path in paths}, (),
                                 install, lambda _:None, activity=False)
        self.sync_source_audio()
        self.resize_canvas()

    def sync_source_audio(self):
        owner=getattr(self,'source_owner',None) or self.window()
        panel=self.conditioning_audio or getattr(owner,'audio_panel',None)
        if panel is not None and (getattr(owner,'workspace_engine','')=='shot_sequence' or bool(getattr(owner,'grouped_sequence',None) and owner.grouped_sequence.enabled)):
            from .source_audio import sync_source_strips
            sync_source_strips(panel,self)

    def set_thumbnails(self,shot_id,images):
        if len(images)>64:images=[images[round(i*(len(images)-1)/63)] for i in range(64)]
        thumbs=[]
        for data in images:
            image=QPixmap();image.loadFromData(data);thumbs.append(image)
        self._thumbnails[shot_id]=thumbs
        # Bound decoded filmstrips independently of the compressed preview cache.
        while sum(sum(p.width()*p.height()*4 for p in images) for images in self._thumbnails.values())>24*1024*1024:
            removed,_=self._thumbnails.popitem(last=False)
            for clip in self.clips:
                if clip['id']==removed:clip['thumbs']=[]
        for clip in self.clips:
            if clip['id']==shot_id:clip['thumbs']=thumbs
        self.canvas.update()

    def set_statuses(self,statuses,tags):
        self.statuses=dict(statuses) if isinstance(statuses,dict) else {}
        self.status_tags=list(tags)
        colors={tag['name'].casefold():tag['color'] for tag in tags}
        for clip in self.clips:
            clip['status']=self.statuses.get(clip['id'],'')
            clip['status_color']=colors.get(clip['status'].casefold(),'#56616a' if clip['status'] else '')
        self.canvas.update()

    def status_menu(self,index):
        self.setCurrentRow(index)
        owner = self.window()
        if hasattr(owner, 'select_render_group'):
            if owner.workspace_engine == 'shot_sequence':
                owner._active_render_group = self._shots[index].render_group
            else:
                owner.select_render_group(self._shots[index].render_group)
        ids=[item.data(Qt.ItemDataRole.UserRole) for item in self.selectedItems()]
        menu=QMenu(self);menu.setToolTipsVisible(True);menu.addSection('Side')
        sides={self._options.get('shot_transitions',{}).get(ident,{}).get('side',self._options['side']) for ident in ids}
        group=QActionGroup(menu);group.setExclusive(True)
        for side,label in (('source','Source side'),('destination','Destination side')):
            action=menu.addAction(label);action.setCheckable(True)
            action.setChecked(sides=={side});group.addAction(action)
            action.triggered.connect(lambda checked=False,side=side:self.side_requested.emit(ids,side))
        menu.addSeparator()
        menu.addSection('Blend mode')
        blends={self._options.get('shot_transitions',{}).get(ident,{}).get('blend',self._options['blend']) for ident in ids}
        group=QActionGroup(menu);group.setExclusive(True)
        labels={'cut':'Cut','linear_blend':'Linear blend','filmic_crossfade':'Filmic crossfade','perceptual_crossfade':'Perceptual crossfade'}
        for mode in MODES:
            action=menu.addAction(labels.get(mode,mode.replace('_',' ').title()));action.setCheckable(True)
            action.setChecked(blends=={mode});group.addAction(action)
            action.triggered.connect(lambda checked=False,mode=mode:self.blend_requested.emit(ids,mode))
        menu.addSeparator()
        selected={self.statuses.get(ident,'').casefold() for ident in ids}
        menu.addSection('Shot status')
        group=QActionGroup(menu);group.setExclusive(True)
        for name,color in [('',None)]+[(t['name'],t['color']) for t in self.status_tags]:
            action=menu.addAction(name or 'No status');action.setCheckable(True)
            action.setChecked(selected=={name.casefold()});group.addAction(action)
            if color:
                swatch=QPixmap(16,16);swatch.fill(QColor(color));action.setIcon(QIcon(swatch))
            action.triggered.connect(lambda checked=False,name=name:self.status_requested.emit(ids,name))
        menu.addSeparator()
        ident=self.item(index).data(Qt.ItemDataRole.UserRole)
        clip=self.clips[index]
        frame=round((self.playhead-clip['start'])*FPS)
        split=menu.addAction('Split at playhead',lambda:self.split_requested.emit(ident,frame))
        split.setEnabled(0<frame<clip['source_end']-clip['source_start'])
        export=menu.addAction('Export segment video',lambda:self.export_requested.emit(ident))
        export.setToolTip('Export the trimmed source with original video/audio codecs. Stream-copy cuts depend on source keyframes.')
        owner = self.window()
        if hasattr(owner, 'timeline_groups'):
            project_group = self._shots[index].render_group
            menu.addAction('Export…', lambda: owner.timeline_groups.export_group(project_group))
            menu.addAction('Replace…', lambda: owner.timeline_groups.replace_group(project_group))
        menu.addSeparator()
        delete = menu.addAction('Delete', self.remove_requested.emit)
        delete.setShortcut(QKeySequence(Qt.Key.Key_Delete))
        delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        delete.setShortcutVisibleInContextMenu(True)
        delete.setToolTip('Delete shot (' + delete.shortcut().toString() + ')')
        return menu

    def set_waveform(self,shot_id,peaks,source_peaks=None):
        self._waveforms[shot_id]=list(peaks)
        if source_peaks is not None:self._full_waveforms[shot_id]=list(source_peaks)
        for clip in self.clips:
            if clip['id']==shot_id:
                clip['peaks']=self._waveforms[shot_id]
                clip['source_peaks']=self._full_waveforms.get(shot_id,[])
        self.sync_source_audio()
        self.canvas.update()

    def set_coverage(self,ranges):
        self.coverage=list(ranges);self.canvas.update()

    def scrub(self,x):
        value = max(0,min(self.total,(x-self.LEFT)/self.scale))
        owner = self.window()
        if hasattr(owner, 'studio_snap'):
            value = snap(owner, value, self.scale)
        position=round(min(self.total,value)*1000)
        self.set_playhead(position);self.seek_requested.emit(position)

    def lane_y(self,lane):
        return self.TOP + sum(self.lane_height(index) for index in range(lane))

    def lane_height(self, lane):
        if self.track_sections is not None:
            return self.track_sections.track_height(f'shot{lane}', 56 if lane < 2 else 32)
        return self.TRACK if lane < 2 else self.AUDIO_TRACK

    def clip_rect(self, index, audio=False):
        clip=self.clips[index]
        lane=index%2+(2 if audio else 0)
        return QRectF(self.LEFT+clip['start']*self.scale,self.lane_y(lane)+5,
                      max(1,(clip['end']-clip['start'])*self.scale),self.lane_height(lane)-10)

    @property
    def source_lanes_height(self):
        return self.lane_y(2)

    def attach_audio(self, panel):
        if self.conditioning_audio is panel:
            return
        self.conditioning_audio = panel
        panel.scroll.takeWidget()
        panel.canvas.setParent(self.canvas)
        panel.canvas.show()
        panel.timeline_scroll = self
        self.sync_source_audio()
        self.horizontalScrollBar().valueChanged.connect(panel.canvas.scroll_changed)
        self.resize_canvas()

    def detach_audio(self):
        panel = self.conditioning_audio
        if panel is None:
            return
        self.conditioning_audio = None
        self.horizontalScrollBar().valueChanged.disconnect(panel.canvas.scroll_changed)
        panel.timeline_scroll = panel.scroll
        self.sync_source_audio()
        panel.scroll.setWidget(panel.canvas)
        self.resize_canvas()

    def resize_canvas(self):
        if self._fit:self.scale=max(.2,(self.viewport().width()-self.LEFT-28)/max(1,self.total,self.conditioning_audio.audio_extent if self.conditioning_audio else 0))
        panel = self.conditioning_audio
        duration = max(self.total, panel.audio_extent if panel else 0)
        width = max(self.viewport().width(), round(self.LEFT + duration * self.scale + 28))
        height = self.source_lanes_height
        if panel is not None:
            audio_height = max(panel.canvas.lane_y(panel.lane_count), self.viewport().height() - height)
            panel.canvas.setGeometry(0, height, width, audio_height)
            height += audio_height
        self.canvas.resize(width, max(self.viewport().height(), height))
        self.canvas.update()
        self.view_changed.emit()

    def resizeEvent(self,event):
        super().resizeEvent(event);self.resize_canvas()

    def fit(self):self._fit=True;self.resize_canvas()
    def zoom(self, factor):
        self._fit=False;self.scale=max(.2,min(500,self.scale*factor));self.resize_canvas()

    def set_playhead(self, milliseconds, follow=False):
        previous = self.playhead
        self.playhead = milliseconds / 1000
        if previous != self.playhead:
            for seconds in (previous, self.playhead):
                x = round(self.LEFT + min(self.total, seconds)*self.scale)
                self.canvas.update(x-6, 0, 13, self.canvas.height())
        audio_scrub = self.conditioning_audio and self.conditioning_audio.canvas.scrubbing
        if follow and not self.canvas.scrubbing and not audio_scrub:
            bar = self.horizontalScrollBar()
            x = self.LEFT + self.playhead * self.scale - bar.value()
            width = self.viewport().width()
            if width > self.LEFT and not self.LEFT <= x < width:
                bar.setValue(round(bar.value() + x - self.LEFT - (width - self.LEFT) / 4))

    def reorder(self, indices, target):
        indices=sorted(set(indices))
        if not indices:return
        target=max(0,min(self.count(),target))
        destination=target-sum(i<target for i in indices)
        moving=[self.takeItem(i) for i in reversed(indices)][::-1]
        for offset,item in enumerate(moving):self.insertItem(destination+offset,item)
        self.order_changed.emit()
        for index in range(destination,destination+len(moving)):
            if self.item(index):self.item(index).setSelected(True)
        self.canvas.update()

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right) and event.modifiers()==Qt.KeyboardModifier.NoModifier:
            self.step_frame(-1 if event.key()==Qt.Key.Key_Left else 1);event.accept()
        elif event.key()==Qt.Key.Key_Escape and self.canvas.trimming is not None:
            self.canvas.cancel_trim();event.accept()
        elif event.key()==Qt.Key.Key_Delete:self.remove_requested.emit();event.accept()
        else:super().keyPressEvent(event)

    def step_frame(self,direction):
        if not self.clips or self.canvas.trimming is not None:return
        frame=max(0,min(max(0,round(self.total*FPS)-1),round(self.playhead*FPS)+direction))
        position=round(frame*1000/FPS)
        self.set_playhead(position,follow=True)
        self.frame_seek_requested.emit(position)

    def movie_paths(self,event):
        return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()
                and Path(url.toLocalFile()).suffix.lower() in TIMELINE_VIDEO_SUFFIXES]
    def dragEnterEvent(self,event):
        if self.movie_paths(event):
            self.set_drop_active(True);self.update_drop_target(event);event.acceptProposedAction()
        else:event.ignore()

    def set_drop_active(self,active):
        if self.property('dropActive')==active:return
        self.setProperty('dropActive',active);self.style().unpolish(self);self.style().polish(self)

    def update_drop_target(self,event):
        self.replace_target=self.replacement_target(event)
        point=self.canvas.mapFrom(self.viewport(),event.position().toPoint())
        self.drop_target=None if self.replace_target is not None else self.canvas.insertion(point.x())
        self.canvas.update()

    def clear_drop_target(self):
        self.replace_target=None;self.drop_target=None;self.set_drop_active(False);self.canvas.update()
    def replacement_target(self,event):
        if not event.modifiers()&Qt.KeyboardModifier.ControlModifier:return None
        point=self.canvas.mapFrom(self.viewport(),event.position().toPoint())
        return self.canvas.hit(point)

    def dragMoveEvent(self,event):
        if self.movie_paths(event):
            self.set_drop_active(True);self.update_drop_target(event);event.acceptProposedAction()
        else:self.clear_drop_target();event.ignore()

    def dragLeaveEvent(self,event):
        self.clear_drop_target();event.accept()

    def dropEvent(self,event):
        paths=self.movie_paths(event);target=self.replacement_target(event)
        point=self.canvas.mapFrom(self.viewport(),event.position().toPoint())
        insertion=self.canvas.insertion(point.x())
        self.clear_drop_target()
        if paths:
            if target is not None:self.movies_replaced.emit(paths,self.item(target).data(Qt.ItemDataRole.UserRole))
            else:self.movies_dropped.emit(paths,insertion)
            event.acceptProposedAction()
        else:event.ignore()


class TimelineCanvas(QWidget):
    def __init__(self,timeline):
        super().__init__();self.timeline=timeline;self.press=None;self.dragging=False;self.target=None
        self.setMouseTracking(True)
        self.setToolTip('Drag a strip body left/right to set overlap · drag its title header to reorder · drag edges to trim linked video/audio · right-click to split at the playhead · Left/Right steps one frame · Ctrl-click selects multiple · drag ruler to seek · Ctrl-drop replaces a shot')
        self.interaction_tip = self.toolTip()
        self.scrubbing=False;self.trimming=None;self.sliding=None;self.header_drag=False
        self.bake_drag = BakeMarkerDrag(self, lambda: getattr(timeline, '_options', {}),
            lambda: round(timeline.total * FPS), lambda seconds: timeline.LEFT + seconds * timeline.scale,
            lambda x: (x - timeline.LEFT) / timeline.scale, lambda: timeline.TOP)

    def trim_handle(self,point):
        index=self.hit(point)
        if index is None:return None
        audio=self.timeline.clip_rect(index,True).contains(point)
        rect=self.timeline.clip_rect(index,audio)
        band=min(8,max(2,rect.width()/3))
        if abs(point.x()-rect.left())<=band:return index,'start'
        if abs(point.x()-rect.right())<=band:return index,'end'
        return None

    def cancel_trim(self):
        if self.trimming is None:return
        edit=self.trimming;self.trimming=None;t=self.timeline;t._fit=edit['fit']
        t.set_shots(edit['shots'],edit['options']);t.set_statuses(t.statuses,t.status_tags)
        self.unsetCursor()

    def hit(self,point):
        for i in range(len(self.timeline.clips)-1,-1,-1):
            if any(self.timeline.clip_rect(i,audio).contains(point) for audio in (False,)):return i
        return None

    def insertion(self,x):
        t=self.timeline
        boundaries=[clip['start'] for clip in t.clips]+[t.total]
        return min(range(len(boundaries)),key=lambda index:abs(x-(t.LEFT+boundaries[index]*t.scale)))

    def paintEvent(self,event):
        t=self.timeline;p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(),QColor('#161c23'))
        scroll = t.horizontalScrollBar().value()
        for lane,label in enumerate(('Video A','Video B')):
            y=t.lane_y(lane);height=t.lane_height(lane)
            p.fillRect(0,y,self.width(),height,QColor('#202933' if lane%2==0 else '#1a232d'))
        p.setPen(QColor('#8492a6'))
        # Ruler and vertical grid keep useful spacing at any zoom.
        step=next((v for v in (.25,.5,1,2,5,10,15,30,60,120,300,600) if v*t.scale>=65),1200)
        at=0.0
        while at<=t.total+step:
            x=t.LEFT+at*t.scale
            p.setPen(QColor('#354251'));p.drawLine(int(x),t.TOP,int(x),self.height())
            p.setPen(QColor('#b1c1d3'));p.drawLine(int(x),t.TOP-7,int(x),t.TOP)
            label=f'{round(at*FPS)}f' if timeline_frames(t.window()) else f'{int(at)//60:02d}:{at%60:05.2f}'
            p.drawText(QRectF(x+4,8,100,24),label);at+=step
        # Coverage follows the actual cached timeline regions, above the strips.
        for start,end,ready in t.coverage:
            p.fillRect(QRectF(t.LEFT+start*t.scale,t.TOP-8,max(1,(end-start)*t.scale),5),QColor("#54d88d" if ready else "#e65c64"))
        for index,clip in enumerate(t.clips):
            selected=t.item(index) is not None and t.item(index).isSelected()
            for audio in (False,):
                rect=t.clip_rect(index,audio)
                if not rect.intersects(QRectF(event.rect())):continue
                status_color=QColor(clip.get('status_color',''))
                color=status_color.darker(160) if status_color.isValid() else QColor('#29645f' if audio else '#36587b')
                if clip.get('linked'):
                    color = QColor('#565656')
                p.setBrush(color);p.setPen(QPen(QColor('#68b9ee' if t.replace_target==index else '#efbc65' if selected else '#62778b'),2 if selected or t.replace_target==index else 1))
                if status_color.isValid() and not selected and t.replace_target!=index:p.setPen(QPen(status_color.lighter(145),1.4))
                p.drawRoundedRect(rect,4,4)
                p.save();p.setClipRect(rect.adjusted(3,2,-3,-2))
                label=(f'{index+1:02d} · Audio · {clip["end"]-clip["start"]:.2f}s' if audio else f'{index+1:02d} · {clip["name"]}')
                if not audio and clip.get('reference_review'):
                    label = '⚑ ' + label
                if not audio:
                    # Filmstrip tiles represent different moments from the source.
                    images=clip['thumbs'] or [clip['preview']]
                    tile_width=76
                    first_tile = max(0, math.floor((event.rect().left()-rect.left()) / tile_width))
                    last_tile = min(math.ceil(rect.width()/tile_width), math.ceil((event.rect().right()-rect.left()+1)/tile_width))
                    for offset in range(first_tile * tile_width, last_tile * tile_width, tile_width):
                        time_fraction=min(1,(offset+tile_width/2)/max(1,rect.width()))
                        thumb=images[min(len(images)-1,int(time_fraction*len(images)))]
                        if not thumb.isNull():
                            image=thumb.scaled(tile_width,rect.height()-18,Qt.AspectRatioMode.KeepAspectRatioByExpanding,Qt.TransformationMode.SmoothTransformation)
                            p.drawPixmap(int(rect.x()+offset),int(rect.y()+18),image)
                    if status_color.isValid():
                        tint=QColor(status_color);tint.setAlpha(85);p.fillRect(rect,tint)
                    p.fillRect(QRectF(rect.x(),rect.y(),rect.width(),18),QColor(15,25,38,210))
                if audio:
                    area=rect.adjusted(3,1,-3,-1);center=area.center().y()
                    p.setPen(QPen(QColor('#79c4b7'),.7));p.drawLine(area.left(),center,area.right(),center)
                    peaks=clip['peaks']
                    if peaks:
                        wave=QPainterPath()
                        gain=1/max(.02,max(peaks))
                        def amplitude(value):return min(.5*area.height(),value*gain*.48*area.height())
                        wave.moveTo(area.left(),center)
                        for i,peak in enumerate(peaks):wave.lineTo(area.left()+i*area.width()/max(1,len(peaks)-1),center-amplitude(peak))
                        for i in range(len(peaks)-1,-1,-1):wave.lineTo(area.left()+i*area.width()/max(1,len(peaks)-1),center+amplitude(peaks[i]))
                        wave.closeSubpath();p.setBrush(QColor('#a3e0cf'));p.setPen(QPen(QColor('#86cbb9'),.6));p.drawPath(wave)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QColor('#edf3fa'));p.drawText(QRectF(rect.x()+7,rect.y()+1,max(1,rect.width()-12),18),label)
                else:
                    p.setPen(QColor('#edf3fa'));p.drawText(QRectF(rect.x()+7,rect.y()+1,max(1,rect.width()-12),18),label)
                    join=clip['transition']
                    if join and clip['custom_transition'] and rect.width()>120:
                        from .blend_timing import playback_overlap
                        text=f'→ {join["blend"]} · {playback_overlap(join):.2f}s'
                        badge=QRectF(rect.x()+3,rect.bottom()-17,rect.width()-6,15)
                        p.fillRect(badge,QColor(15,25,38,220));p.drawText(badge,Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,text)
                if clip['overlap']:
                    fade=QRectF(rect.x(),rect.y(),clip['overlap']*t.scale,rect.height())
                    p.fillRect(fade,QColor(234,185,101,40));p.setPen(QPen(QColor('#e7b46c'),1))
                    p.drawLine(fade.bottomLeft(),fade.topRight())
                    if rect.height()>=44:paint_blend_count(p,fade,round(clip['overlap']*FPS))
                p.restore()
                if clip.get('linked'):
                    p.fillRect(rect, QColor(105, 105, 105, 100))
                paint_frame_positions(p, rect, round(clip['start']*FPS), round(clip['end']*FPS), clip['name'])
                paint_trim_labels(p, rect, clip['source_start'], clip['source_end'], clip['source_frames'])
                # Video and audio edges edit one linked source interval.
                grip=min(6,max(2,rect.width()/4))
                for edge in (rect.left(),rect.right()-grip):
                    p.fillRect(QRectF(edge,rect.top()+3,grip,rect.height()-6),QColor('#c1d6e8' if selected else '#8299ae'))
        if not t.clips:
            p.setPen(QColor('#acbacb'));p.drawText(QRectF(t.LEFT+20,t.TOP+25,self.width()-t.LEFT-40,100),Qt.AlignmentFlag.AlignCenter,'Drop completed movies here to build your sequence')
        x=t.LEFT+min(t.total,t.playhead)*t.scale
        p.setPen(QPen(QColor('#f3c476'),2));p.drawLine(int(x),0,int(x),self.height())
        p.setBrush(QColor('#f3c476'));p.drawRect(QRectF(x-5,0,10,8))
        target=t.drop_target if t.drop_target is not None else self.target
        if target is not None:
            x=t.LEFT+(t.clips[target]['start'] if target<len(t.clips) else t.total)*t.scale
            p.setPen(QPen(QColor('#68b9ee'),4));p.drawLine(int(x),4,int(x),self.height()-4)
        for lane,label in enumerate(('Video A','Video B')):
            y=t.lane_y(lane);height=t.lane_height(lane)
            p.fillRect(scroll,y,t.LEFT,height,QColor('#172129' if lane%2==0 else '#141e24'))
            p.setPen(QColor('#8293a7'))
            p.drawText(QRectF(scroll+9,y,t.LEFT-16,height),Qt.AlignmentFlag.AlignVCenter,label)
            paint_track_grip(p, scroll + t.LEFT - 13, y + height)
        paint_bake_markers(p, self.bake_drag.preview(getattr(t, '_options', {})), round(t.total * FPS),
                           lambda seconds: t.LEFT + seconds * t.scale, t.TOP)
        p.end()

    def contextMenuEvent(self,event):
        t = self.timeline
        if event.pos().y() < t.TOP:
            t.bake_marker_requested.emit(event.globalPos(), (event.pos().x() - t.LEFT) / t.scale, round(t.total * FPS))
            return
        index=self.hit(event.pos())
        if index is None:return
        menu=self.timeline.status_menu(index)
        menu.exec(event.globalPos());menu.deleteLater()

    def mousePressEvent(self,event):
        t=self.timeline;t.setFocus()
        if event.button()!=Qt.MouseButton.LeftButton:return
        point=event.position()
        if point.y() >= t.TOP and point.x() - t.horizontalScrollBar().value() < t.LEFT:
            return
        handle=self.trim_handle(point) if not event.modifiers()&Qt.KeyboardModifier.ControlModifier else None
        if handle is not None:
            index,edge=handle;t.setCurrentRow(index)
            clip=t.clips[index]
            self.trimming=dict(index=index,edge=edge,x=point.x(),scale=t.scale,fit=t._fit,
                               start=clip['source_start'],end=clip['source_end'],limit=clip['source_frames'],
                               shots=[copy.copy(s) for s in t._shots],options=t._options,values=None)
            t._fit=False;t.trim_started.emit();self.setCursor(Qt.CursorShape.SizeHorCursor);return
        head=t.LEFT+t.playhead*t.scale
        if point.y()<t.TOP or abs(point.x()-head)<5:
            self.scrubbing=True;t.scrub_started.emit();t.scrub(point.x());return
        index=self.hit(point)
        if index is None:
            t.items.clearSelection();return
        item=t.item(index)
        if event.modifiers()&Qt.KeyboardModifier.ControlModifier:
            selected=item.isSelected()
            t.items.setCurrentItem(item,QItemSelectionModel.SelectionFlag.NoUpdate)
            item.setSelected(not selected)
        elif not item.isSelected():t.setCurrentRow(index)
        else:t.items.setCurrentItem(item,QItemSelectionModel.SelectionFlag.NoUpdate)
        if not event.modifiers():
            shot=t._shots[index];owner=t.window()
            if hasattr(owner,'select_render_group') and shot.render_group in owner.render_groups():
                if owner.workspace_engine == 'shot_sequence':
                    owner._active_render_group = shot.render_group
                else:
                    owner.select_render_group(shot.render_group)
            if shot.kind=='video' and hasattr(owner,'open_clip_preview'):
                owner.open_clip_preview(shot.media_path,shot.name)
        self.press=point;self.dragging=False;self.update()
        rect=t.clip_rect(index,False)
        header=rect.top()<=point.y()<rect.top()+18
        self.header_drag=header
        if index>0 and not header and not event.modifiers():
            self.sliding=dict(index=index,x=point.x(),scale=t.scale,fit=t._fit,
                start=t.clips[index]['start'],previous_end=t.clips[index-1]['end'],
                shots=[copy.copy(s) for s in t._shots],options=copy.deepcopy(t._options),value=None)

    def mouseMoveEvent(self,event):
        if self.sliding is not None:
            edit=self.sliding;t=self.timeline
            if abs(event.position().x()-edit['x'])<=6 and edit['value'] is None:return
            if edit['value'] is None:t.trim_started.emit()
            t._fit=False
            desired=edit['start']+(event.position().x()-edit['x'])/edit['scale']
            owner=t.window()
            if hasattr(owner,'studio_snap'):desired=snap(owner,desired,edit['scale'])
            index=edit['index'];maximum=min(edit['shots'][index-1].duration,edit['shots'][index].duration)
            frames=max(0,min(round(maximum*FPS),round((edit['previous_end']-desired)*FPS)))
            if edit['value']==frames/FPS:event.accept();return
            opts=copy.deepcopy(edit['options']);ident=edit['shots'][index-1].id
            join=dict(opts.get('shot_transitions',{}).get(ident,{}))
            join.pop('playback_frames',None)
            join.update(overlap=frames/FPS)
            if join.get('blend',opts['blend'])=='cut' and frames:join['blend']='perceptual_crossfade'
            opts.setdefault('shot_transitions',{})[ident]=join
            edit['value']=frames/FPS
            t.set_shots(edit['shots'],opts);t.set_statuses(t.statuses,t.status_tags)
            t.overlap_preview_requested.emit(edit['shots'],opts)
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            self.setToolTip(f'Overlap {frames} frames · {frames/FPS:.6f} s')
            event.accept();return
        if self.trimming is not None:
            edit=self.trimming;t=self.timeline
            delta=round((event.position().x()-edit['x'])/edit['scale']*FPS)
            owner = t.window()
            if hasattr(owner, 'studio_snap'):
                anchor = edit['start'] if edit['edge'] == 'start' else edit['end']
                delta = round(snap(owner, (anchor+delta)/FPS, edit['scale'])*FPS)-anchor
            start,end=edit['start'],edit['end']
            if edit['edge']=='start':start=max(0,min(end-1,start+delta))
            else:end=max(start+1,min(edit['limit'],end+delta))
            shots=[copy.copy(s) for s in edit['shots']];shot=shots[edit['index']]
            shot.trim_start=start;shot.duration=(end-start)/FPS
            edit['values']=(shot.id,start,end)
            t.set_shots(shots,edit['options']);t.set_statuses(t.statuses,t.status_tags)
            self.setToolTip(f'Source in {start/FPS:.3f}s · out {end/FPS:.3f}s · {(end-start)/FPS:.3f}s')
            return
        if self.scrubbing:self.timeline.scrub(event.position().x());return
        if self.press is not None and self.header_drag and (event.position()-self.press).manhattanLength()>6:
            self.dragging=True;self.timeline.set_drop_active(True);self.target=self.insertion(event.position().x());self.update()
        elif self.press is None:
            from .render_groups import REFERENCE_REVIEW_NOTE
            index = self.hit(event.position())
            flagged = index is not None and self.timeline.clips[index].get('reference_review')
            self.setToolTip(REFERENCE_REVIEW_NOTE if flagged else self.interaction_tip)
            self.setCursor(Qt.CursorShape.SizeHorCursor if self.trim_handle(event.position()) else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self,event):
        t=self.timeline
        if self.sliding is not None:
            edit=self.sliding;self.sliding=None;self.press=None;self.dragging=False
            t._fit=edit['fit'];self.unsetCursor()
            if edit['value'] is not None:
                t.overlap_requested.emit(edit['shots'][edit['index']].id,edit['value'])
            else:t.scrub(event.position().x())
            event.accept();return
        if self.trimming is not None:
            values=self.trimming['values'];self.cancel_trim()
            if values:t.trim_requested.emit(*values)
            self.unsetCursor();return
        if self.scrubbing:t.scrub_finished.emit()
        if self.press is not None and not self.dragging and event.button() == Qt.MouseButton.LeftButton and not event.modifiers():
            t.scrub(event.position().x())
        if self.dragging and self.target is not None:
            indices=[i for i in range(t.count()) if t.item(i).isSelected()]
            t.reorder(indices,self.target)
        t.set_drop_active(False)
        self.press=None;self.target=None;self.dragging=False;self.scrubbing=False;self.update()

    def mouseDoubleClickEvent(self,event):
        index=self.hit(event.position())
        if index is not None:
            self.timeline.setCurrentRow(index)
            self.timeline.scrub(event.position().x())
        self.press=None
