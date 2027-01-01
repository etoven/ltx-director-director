"""Non-destructive NLA inspection for one queue entry."""
from . import project_paths as storage_paths
from base64 import b64decode
from copy import deepcopy
from shiboken6 import isValid
from PySide6.QtCore import Qt, QRect, QEvent, QTimer, Signal, QPoint
from PySide6.QtGui import QColor, QPainter, QImage, QPixmap, QKeySequence, QShortcut
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QSlider,
                               QStyle, QToolButton, QVBoxLayout, QWidget)
from .audio_tracks import AUDIO_TINTS
from .conditioning_tracks import inspect_inputs, initial_plan, submitted_previews
from .motion import Motion
from .render_widgets import tile_symbol

CENTER = Qt.AlignmentFlag.AlignCenter
LEFT = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
COLORS = {'image': '#9cbeff', 'video': '#58dcf2', 'audio': '#45dfc8'}


def thumbnails(rows):
    keys = {encoded for row in rows for encoded in (row.get('strip') or [row.get('thumb')]) if encoded}
    return {encoded: QImage.fromData(b64decode(encoded)) for encoded in keys}


def visual_row(row):
    samples = row.get('latent_samples')
    if not samples:
        return row
    # Keep authored frame positions. A single temporal slot can cover multiple frames.
    lookup = {f:(index, first, end, pixels) for index,first,end,pixels in samples
              for f in range(first,end)}
    strip, labels = [], []
    for frame in range(row['first'],row['first']+row['count']):
        slot = samples[0] if row['kind']=='image' else lookup.get(frame)
        if slot is None:
            strip.append(None)
            labels.append('No assigned latent')
            continue
        index,first,end,pixels = slot
        strip.append(pixels)
        prefix = 'I' if row.get('image_anchors') else 'V'
        labels.append(f'Latent {prefix}{index}  ·  {frame_text(first,end-first)}')
    return dict(row,strip=strip,thumb=strip[-1 if row['role']=='outgoing' else 0],latent_labels=labels)


def frame_text(first, count):
    return f'F{first}' if count == 1 else f'F{first}–{first+count-1}'


def hover_images(job_id, media, planned, row, offset):
    """Decode one small strip on the disk pool, never on a pointer event."""
    from PIL.ImageQt import ImageQt
    from .conditioning_tracks import planned_source, preview_size
    from .local_worker import read_reference_video
    from .video_job_bundle import job_directory

    root = job_directory(job_id).resolve()
    if not media:
        media = inspect_inputs(job_id, {}, None, None, [], True)['media']
    for path, kind, edge, index, start, duration, _ in media:
        if not path or kind != row['kind'] or index != row['segment'] or edge != (row['role'] if row['role'] in ('incoming','outgoing') else ''):
            continue
        resolved = (root/path).resolve()
        if resolved.is_relative_to(root) and resolved.is_file():
            path = str(resolved)
        elif not planned:
            continue
        with planned_source(root,dict(path=path)) as source:
            if kind == 'image':
                if row.get('project_size'):
                    from PIL import Image
                    from .local_conditioning import ref2va_conditioning_pixels
                    with Image.open(source['path']) as raw:
                        pixels = ref2va_conditioning_pixels(raw,tuple(row['project_size']))
                        pixels.thumbnail((640,640),Image.Resampling.LANCZOS)
                        return {0:QImage(ImageQt(pixels)).copy()}
                from PySide6.QtGui import QImageReader
                reader = QImageReader(str(source['path']))
                reader.setAutoTransform(True)
                reader.setScaledSize(reader.size().scaled(640,360,Qt.AspectRatioMode.KeepAspectRatio))
                return {0:reader.read()}
            first = offset//12*12
            count = min(12,row['count']-first)
            width, height = preview_size(row,480)
            frames = read_reference_video(source['path'],start=start+first/24,duration=count/24,
                                          width=width,height=height,frame_locked=True,fill_tail=False,
                                          video_crop=row.get('video_crop'), crop_matte=bool(edge and row.get('project_size')))
            return {first+i:QImage(ImageQt(image)).copy() for i,image in enumerate(frames)}
    return {}


class FramePreview(QFrame):
    """A pointer-transparent overlay shared by the overview and both joins."""
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setObjectName('framePreview')
        self.setStyleSheet('QFrame#framePreview {background:#101c25;border:1px solid #578799;border-radius:9px;} '
                           'QLabel {background:transparent;color:#bdedfa;border:none;}')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(7,7,7,5)
        self.picture = QLabel()
        self.picture.setAlignment(CENTER)
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.picture)
        layout.addWidget(self.caption)
        self.delay = QTimer(self, singleShot=True, interval=95)
        self.delay.timeout.connect(self.fetch)
        self.cache = {}
        self.current = None
        self.busy = False
        self.hide()

    def dismiss(self):
        self.current = None
        self.delay.stop()
        self.hide()

    def show_frame(self, row, offset, point):
        key = (id(row),offset)
        if self.current == key:
            return
        self.row = row
        self.current = key
        strip = row.get('strip') or [row.get('thumb')]
        image = self.cache.get(key)
        if image is None and offset < len(strip):
            image = self.view.canvas.images.get(strip[offset])
        self.picture.setFixedSize(min(448,self.view.width()-32),min(252,self.view.height()//2))
        self.caption.setText('   ·   '.join(filter(None,[
            f"Frame {row['first']+offset}", row['role'].title(),
            f"Source F{row['source']+offset}" if row['kind']=='video' else '',
            row['latent_labels'][offset] if row.get('latent_labels') else row.get('slots')])))
        self.picture.setText('Loading frame…')
        if image is not None and not image.isNull():
            self.set_image(image)
        self.adjustSize()
        pos = self.view.mapFromGlobal(point)
        x = max(6,min(pos.x()-self.width()//2,self.view.width()-self.width()-6))
        y = pos.y()-self.height()-18
        if y<6:
            y = min(pos.y()+18,self.view.height()-self.height()-6)
        self.move(x,max(6,y))
        self.show()
        self.raise_()
        self.delay.stop()
        if row.get('latent_labels'):
            if not strip[offset]:
                self.picture.setText('No assigned latent')
        elif key not in self.cache:
            self.delay.start()

    def set_image(self, image):
        self.picture.setPixmap(QPixmap.fromImage(image).scaled(self.picture.size(),
                               Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))

    def fetch(self):
        if self.busy or not self.current or self.current in self.cache or self.row.get('latent_labels'):
            return
        self.busy = True
        key = self.current
        generation = self.view.key
        def ready(images):
            if not isValid(self):
                return
            self.busy = False
            if generation is self.view.key:
                for offset,image in images.items():
                    if not image.isNull():
                        self.cache[key[0],offset] = image
                while len(self.cache)>36:
                    self.cache.pop(next(iter(self.cache)))
            if self.current in self.cache:
                self.set_image(self.cache[self.current])
            elif self.current and self.current != key:
                self.delay.start()
            elif self.current and not self.picture.pixmap():
                self.picture.setText('Preview unavailable')
        args = (self.view.job.id,self.view.media,self.view.planned,self.row,key[1])
        self.view.panel.owner.start_disk_job(hover_images,args,ready,lambda _:ready({}),activity=False)


class Tracks(QWidget):
    """Map every strip to a shared, zero-based frame axis."""
    hovered = Signal(object,int,QPoint)
    departed = Signal()

    def __init__(self, edge=None):
        super().__init__()
        self.edge = edge
        self.setMouseTracking(True)
        self.targets = []
        self.rows = []
        self.images = {}
        self.frames = self.retained = self.origin = 0
        self.cursor = None
        self.unit = max(18, self.fontMetrics().height()+3)

    def load(self, data):
        self.targets.clear()
        self.rows = sorted((r for r in data['rows'] if not self.edge or r['role']==self.edge),
                           key=lambda r: (r['kind']=='audio', r.get('audio_lane', -1), r['first']))
        self.origin = min((r['first'] for r in self.rows),default=0) if self.edge else 0
        self.frames = (max((r['first']+r['count'] for r in self.rows), default=0)-self.origin
                       if self.edge else data['frames'])
        self.retained = data['retained']
        self.lanes = []
        tracks = sorted({r['audio_lane'] for r in self.rows if 'audio_lane' in r})
        for stream in ['visual', 'audio', *tracks]:
            ends = []
            base = len(self.lanes)
            for row in self.rows:
                if row.get('audio_lane', 'audio' if row['kind']=='audio' else 'visual') != stream:
                    continue
                i = next((i for i,end in enumerate(ends) if end<=row['first']),len(ends))
                if i == len(ends):
                    ends.append(0)
                    self.lanes.append([])
                ends[i] = row['first']+row['count']
                self.lanes[base+i].append(row)
        self.setMinimumHeight((2+sum(2 if lane[0]['kind']=='audio' else 4 for lane in self.lanes))*self.unit)
        self.update()

    def mouseMoveEvent(self,event):
        if not self.frames:
            return
        self.cursor = self.origin + min(self.frames-1,max(0,int((event.position().x()-8)*self.frames/max(1,self.width()-16))))
        point = event.position().toPoint()
        for area,row,offset in reversed(self.targets):
            if area.contains(point):
                self.setToolTip('')
                self.hovered.emit(row,offset,event.globalPosition().toPoint())
                self.update()
                return
        self.departed.emit()
        details = [f'Frame {self.cursor}']
        for r in self.rows:
            if r['first']<=self.cursor<r['first']+r['count']:
                source = r['source']+self.cursor-r['first']
                label = r['name'] if r['kind']=='image' else f"{r['kind'].title()} · source F{source}"
                if 'audio_lane' in r:
                    label = f"A{r['audio_lane']+1} · {r['regeneration']}% · {r['name']} · source F{source}"
                details.append(label+'  '+r.get('slots',''))
        self.setToolTip('\n'.join(details))
        self.update()

    def leaveEvent(self,event):
        self.departed.emit()
        self.cursor = None
        self.update()

    def paintEvent(self,event):
        self.targets.clear()
        p = QPainter(self)
        p.fillRect(self.rect(),QColor('#111a21'))
        if not self.frames:
            p.end()
            return
        u = self.unit
        width = self.width()-16
        pitch = width/self.frames
        def x(f):
            return 8+round((f-self.origin)*pitch)
        def text(rect, value, color):
            p.setPen(QColor(color))
            p.drawText(rect,CENTER,value)
        bottom = self.height()-4
        if not self.edge and self.retained<self.frames:
            p.fillRect(x(self.retained),u,x(self.frames)-x(self.retained),bottom-u,QColor('#523a2a'))
        step = next((n for n in (1,2,4,6,12,24,48,96,192,384) if n*pitch>=36),768)
        for f in range(self.origin,self.origin+self.frames):
            if f%step and pitch<3:
                continue
            major = (f-self.origin)%step==0
            p.setPen(QColor('#324852' if major else '#1d2c35'))
            p.drawLine(x(f),u,x(f),bottom)
            if major:
                mid = (x(f)+x(f+1))//2 if step==1 else x(f)+14
                text(QRect(mid-22,0,44,u),str(f),'#9fb8ca')
        if not self.rows:
            text(self.rect(),'No timed conditioning inputs','#99b1c1')
        y = u+5
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for lane in self.lanes:
            audio = lane[0]['kind']=='audio'
            height = (2 if audio else 4)*u-5
            for r in lane:
                first, count, kind = r['first'],r['count'],r['kind']
                a,b = x(first),x(first+count)
                color = QColor('#8696a0' if r.get('pending') else COLORS[kind])
                box = QRect(a,y,max(1,b-a),height)
                if 'audio_lane' in r and not r.get('pending'):
                    value = r['regeneration']
                    color = QColor(AUDIO_TINTS[value])
                    fill = QColor(color)
                    fill.setAlpha(round(79 - .63 * value))
                    color.setAlpha(round(255 - 1.45 * value))
                    p.fillRect(box, fill)
                else:
                    p.fillRect(box,color.darker(370))
                if audio:
                    peaks = r.get('peaks',[])
                    p.setPen(color)
                    for pos in range(max(0,event.rect().left()-a),min(b-a,event.rect().right()-a+1)):
                        if not peaks:
                            break
                        peak = peaks[pos*len(peaks)//(b-a)]
                        amplitude = round((height-5)*peak/200)
                        p.drawLine(a+pos,box.center().y()-amplitude,a+pos,box.center().y()+amplitude)
                else:
                    for offset in range(count):
                        left,right = x(first+offset),x(first+offset+1)
                        self.targets.append((QRect(left,y,max(1,right-left),height),r,offset))
                    for offset,encoded in enumerate(r.get('strip') or [r.get('thumb')]):
                        image = self.images.get(encoded)
                        if image is None:
                            continue
                        left,right = x(first+offset),x(first+offset+1)
                        cell = QRect(left,y,max(1,right-left-1),height)
                        scaled = image.size().scaled(cell.size(),Qt.AspectRatioMode.KeepAspectRatio)
                        if scaled.height()<5 and kind=='video':
                            p.drawImage(cell,image,image.rect().adjusted(36,0,-36,0))
                        elif scaled.height() >= 5:
                            dest = QRect(cell.topLeft(),scaled)
                            dest.moveCenter(cell.center())
                            p.drawImage(dest,image)
                p.setPen(color)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(box.adjusted(0,0,-1,-1))
                if pitch>=4:
                    p.setPen(QColor(128,190,200,75))
                    for f in range(first+1,first+count):
                        p.drawLine(x(f),y,x(f),y+height-1)
                if 'audio_lane' in r:
                    title = f"A{r['audio_lane']+1} · {r['regeneration']}%"
                    width = min(box.width(), p.fontMetrics().horizontalAdvance(title)+8)
                    tag = QRect(box.x(), box.y(), width, u)
                    p.fillRect(tag, QColor('#0d1e2a'))
                    p.setPen(QColor(AUDIO_TINTS[r['regeneration']]))
                    p.drawText(tag, Qt.AlignmentFlag.AlignCenter, title)
                if not self.edge and not audio:
                    # The callout is anchored to a single exact frame, never a stretched still.
                    caption = (r['role'] or kind).title()+'  '+frame_text(first,count)
                    w = p.fontMetrics().horizontalAdvance(caption)+14
                    cx = max(8,min(self.width()-w-8,box.center().x()-w//2))
                    tag = QRect(cx,y+height-u,w,u)
                    p.fillRect(tag,QColor('#192f3e'))
                    text(tag,caption,color)
                    if kind=='image' and pitch<62 and r.get('thumb') in self.images:
                        dest = QRect(cx,y,w,height-u)
                        thumb = self.images[r['thumb']]
                        fitted = QRect(dest.topLeft(),thumb.size().scaled(dest.size(),Qt.AspectRatioMode.KeepAspectRatio))
                        fitted.moveCenter(dest.center())
                        p.drawImage(fitted,thumb)
                        self.targets.append((fitted,r,0))
            y += height+5
        if self.cursor is not None:
            pos = x(self.cursor)
            p.setPen(QColor('#ffc45f'))
            p.drawLine(pos,u,pos,bottom)
            tip = QRect(min(pos,self.width()-62),0,60,u)
            p.fillRect(tip,QColor('#704818'))
            text(tip,f'F{self.cursor}','white')
        p.end()


class ConditioningView(QWidget):
    def __init__(self, panel, job):
        super().__init__(panel.window())
        self.panel, self.job = panel, job
        self.key = None
        self.plan = None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.card = QFrame(self)
        self.card.setObjectName('conditioningView')
        self.card.setStyleSheet('QFrame#conditioningView {background:#0c1218; border:1px solid #405460; border-radius:12px;} '
                                'QLabel {color:#c9dae6;background:transparent;} QScrollArea {border:1px solid #334551;} QToolButton {padding:5px;}')
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(16,14,16,16)
        header = QHBoxLayout()
        layout.addLayout(header)
        icon = QLabel()
        icon.setPixmap(tile_symbol('timeline','#7addf0').scaled(24,24))
        header.addWidget(icon)
        group = f'Group {job.display_group}  ·  ' if job.display_group is not None else ''
        self.heading = QLabel(group+'Conditioning')
        self.heading.setStyleSheet('font-weight:bold;font-size:15px;')
        header.addWidget(self.heading,1)
        header.addWidget(QLabel('Zoom'))
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setRange(1,12)
        self.zoom.setMaximumWidth(138)
        self.zoom.valueChanged.connect(self.fit)
        header.addWidget(self.zoom)
        close = QToolButton()
        close.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarCloseButton))
        close.setToolTip('Close (Esc)')
        close.clicked.connect(self.close)
        header.addWidget(close)
        self.status = QLabel('Reading conditioning…')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.view = QScrollArea()
        self.view.setWidgetResizable(True)
        self.canvas = Tracks()
        self.view.setWidget(self.canvas)
        layout.addWidget(self.view)
        self.edges = []
        joins = QHBoxLayout()
        layout.addLayout(joins)
        for role in ('incoming','outgoing'):
            column = QVBoxLayout()
            caption = QLabel()
            caption.setStyleSheet('color:#8adcea;font-weight:bold;')
            strip = Tracks(role)
            strip.images = self.canvas.images
            column.addWidget(caption)
            column.addWidget(strip)
            joins.addLayout(column,1)
            self.edges.append((caption,strip))
        from .hotkey_bindings import shortcut
        for key, delta in (('larger',1),('smaller',-1),('reset_zoom',0)):
            QShortcut(shortcut(key),self,activated=lambda d=delta:self.zoom.setValue(self.zoom.value()+d if d else 1)).setProperty('hotkey',key)
        self.preview = FramePreview(self)
        for track in [self.canvas]+[strip for _,strip in self.edges]:
            track.hovered.connect(self.preview.show_frame)
            track.departed.connect(self.preview.dismiss)
        for bar in (self.view.horizontalScrollBar(),self.view.verticalScrollBar()):
            bar.valueChanged.connect(self.preview.dismiss)
        self.retry = QTimer(self, singleShot=True, interval=1200)
        self.retry.timeout.connect(self.retry_manifest)
        self.dim = 0
        panel.queue.changed.connect(self.refresh)
        panel.owner.audio_panel.changed.connect(self.refresh)
        self.refresh()
        self.fade = Motion(self,150)
        self.fade.value_changed.connect(self.shade)

    def open(self):
        host = self.parentWidget()
        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self.fade.start()

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(obj.rect())
        return False

    def shade(self, value):
        self.dim = round(174*value)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor(0,4,9,self.dim))
        painter.end()

    def mousePressEvent(self, event):
        if not self.card.geometry().contains(event.position().toPoint()):
            self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def retry_manifest(self):
        # Poll only for the small manifest, never re-probe all inputs on a timer.
        from .video_job_bundle import job_directory
        key = self.key
        job_id = self.job.id
        def found(available):
            if not isValid(self) or self.key is not key:
                return
            if available:
                self.key = None
                self.refresh()
            else:
                self.retry.start()
        self.panel.owner.start_disk_job(lambda: (job_directory(job_id)/'render.json').is_file(),
                                        (), found, lambda _:found(False))

    def fit(self):
        self.canvas.setMinimumWidth(max(240,self.view.viewport().width()-2)*self.zoom.value())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w, h = min(1440,round(self.width()*.86)), min(24*self.canvas.unit,round(self.height()*.86))
        self.card.setGeometry((self.width()-w)//2,(self.height()-h)//2,w,h)
        self.fit()

    def display(self, data):
        if data['phase'] in ('Planned','Submitted','Last submission'):
            self.plan = data
        elif data['phase'] == 'Loading' and self.plan:
            # Keep unresolved lanes visible until the worker finishes reading inputs.
            prior = {(r['kind'],r['role'],r['segment']):r for r in self.plan['rows']}
            rows = []
            for r in data['rows']:
                old = prior.get((r['kind'],r['role'],r['segment']))
                if r.get('pending') and old and all(old[k]==r[k] for k in ('first','source','count')):
                    r = {**old, **r}
                rows.append(r)
            keys = {(r['kind'],r['role'],r['segment']) for r in rows}
            remaining = [dict(r, pending=True) for r in self.plan['rows']
                         if (r['kind'],r['role'],r['segment']) not in keys]
            data = dict(data, rows=rows+remaining)
        self.preview.dismiss()
        self.preview.cache.clear()
        self.media = data.get('media', [])
        self.planned = data['phase']=='Planned'
        data = dict(data,rows=[visual_row(r) for r in data['rows']])
        self.canvas.load(data)
        for caption,strip in self.edges:
            strip.load(data)
            caption.setVisible(bool(strip.rows))
            strip.setVisible(bool(strip.rows))
            if strip.rows:
                row = strip.rows[0]
                source = frame_text(row['source'],row['count'])
                target = frame_text(row['first'],row['count'])
                caption.setText(f"{strip.edge.title()}   ·   {source}  →  {target}   ·   {row['count']}f")
        self.status.setToolTip('')
        key = self.key
        def apply(images):
            if isValid(self) and self.key is key:
                self.canvas.images.update(images)
                if self.preview.current and self.preview.row.get('latent_labels'):
                    encoded = self.preview.row['strip'][self.preview.current[1]]
                    if encoded in images:
                        self.preview.set_image(images[encoded])
                self.canvas.update()
                for _,strip in self.edges:
                    strip.update()
        missing = [r for r in data['rows'] if any(t and t not in self.canvas.images for t in (r.get('strip') or [r.get('thumb')]))]
        if missing:
            self.panel.owner.start_disk_job(thumbnails,(missing,),apply,lambda _:None)
        extra = data['frames']-data['retained']
        padding = f'   ·   {extra}f trimmed' if extra > 0 else ''
        if any(r.get('latent_samples') for r in data['rows']):
            padding += '   ·   VAE latents (approximate colors)'
        elif data['variant']=='ref2va':
            padding += '   ·   Input images'
        noun = 'input' if len(data['rows']) == 1 else 'inputs'
        self.status.setText(f"{data['phase']}   ·   {data['variant'].upper()}   ·   {data['frames']}f at 24 fps"
                            f"{padding}   ·   {len(data['rows'])} {noun}")

    def refresh(self):
        job, owner = self.job, self.panel.owner
        paused = self.panel.queue.paused and job.state == 'Waiting'
        if job.conditioning_tracks and (job.state != 'Waiting' or job.portable.get('remote_resume_only')):
            self.retry.stop()
            key = id(job.conditioning_tracks)
            if self.key != key:
                self.key = key
                self.display(job.conditioning_tracks)
            return
        related = [j for j in self.panel.queue.jobs if j.project_id == job.project_id and j.kind=='Video']
        audio = None
        if job.state == 'Waiting' and owner.current_project_id == job.project_id:
            panel = owner.audio_panel
            audio = (panel.enabled.isChecked(), tuple(panel.canvas.rows), tuple((c.id, c.lane, c.start_frame, c.trim_start,
                     c.duration_frames, c.muted, c.solo, c.regeneration, c.gain_db) for c in panel.clips))
        key = (audio,paused,job.packing_inputs, tuple((j.id,j.state,j.output_path) for j in related))
        if self.key == key:
            return
        self.key = key
        self.retry.stop()
        running = job.state == "Rendering"
        terminal = job.state in ('Complete','Cancelled','Failed')
        timeline = None
        if not terminal:
            if owner.current_project_id == job.project_id:
                timeline = dict(conditioningAudio=dict(enabled=owner.audio_panel.enabled.isChecked(),
                                clips=owner.audio_panel.conditioning_records()), segments=deepcopy(owner.segments), renderGroupOptions=deepcopy(owner.render_group_options),
                                groupedSequence=deepcopy(owner.grouped_sequence.data),
                                shotSequenceMode=owner.workspace_engine=='shot_sequence')
            else:
                state = owner.project_sessions.get(job.project_id,{}).get('state')
                if state:
                    timeline = {k:deepcopy(state[k]) for k in ('segments','renderGroupOptions','groupedSequence','conditioningAudio',
                                'shotSequenceMode','workspaceDefinition') if k in state}
                elif job.project_id:
                    from .ui import project_library_path
                    timeline = {'project': storage_paths.archive(project_library_path(), job.project_id)}
        if timeline and not self.plan and timeline.get('segments'):
            plan = initial_plan(timeline['segments'],job.render_group,job.mode.lower())
            if plan:
                self.display(plan)
        previous = job.portable.get('previous_job')
        if job.dependencies and previous not in job.dependencies:
            previous = job.dependencies[-1]
        parents = [(j.render_group,j.output_path,0,True) for j in related if j.id==previous and j.output_path]
        def ready(data):
            if isValid(self) and self.key is key:
                self.display(data)
                if running and data['phase']=='Planned':
                    self.retry.start()
                if data.get('media'):
                    def loaded(rows):
                        if isValid(self) and self.key is key:
                            self.display(dict(data, rows=rows))
                    owner.start_disk_job(submitted_previews,(job.id,data['media'],data['rows'],data['phase']=='Planned'),loaded,lambda _:None)
        def failed(error):
            if isValid(self) and self.key is key:
                if running:
                    self.retry.start()
                if self.plan and not terminal:
                    return
                self.status.setToolTip(str(error))
                self.status.setText('No recorded conditioning available' if terminal else 'No conditioning information available yet')
        owner.start_disk_job(inspect_inputs,(job.id,deepcopy(job.portable),timeline,job.render_group,parents,terminal,running,paused),
                             ready,failed)
