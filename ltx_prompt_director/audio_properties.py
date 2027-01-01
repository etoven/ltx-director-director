"""Transactional audio-strip editor with source overview and channel room placement."""
from .director_controls import ActionButton, DirectorComboBox
import copy
import math
import threading
from html import escape
import time
from importlib.resources import files
from pathlib import Path

from PySide6.QtCore import Qt,QRectF,QPointF,QTimer,QUrl,QSize
from PySide6.QtGui import QColor,QPainter,QPen,QPolygonF,QPixmap,QRadialGradient,QLinearGradient
from PySide6.QtMultimedia import QMediaPlayer,QAudioOutput
from PySide6.QtWidgets import (QDialog,QWidget,QLabel,QVBoxLayout,QHBoxLayout,QGridLayout,
    QGroupBox,QDoubleSpinBox,QSpinBox,QComboBox,QCheckBox,QPushButton,QSlider,QProgressBar,
    QDialogButtonBox,QScrollArea,QSizePolicy)
from shiboken6 import isValid
from .audio_tracks import FPS,SPEAKERS


class StripWaveform(QWidget):
    def __init__(self,dialog):
        super().__init__();self.dialog=dialog;self.edge=None;self.cursor_frame=dialog.draft.trim_start
        self.setMinimumHeight(100);self.setMouseTracking(True)
        self.setAccessibleName('Source waveform · drag In and Out handles; click to preview from here')

    def area(self):return QRectF(14,27,max(1,self.width()-28),max(1,self.height()-55))
    def x(self,frame):return self.area().left()+frame/self.dialog.draft.source_frames*self.area().width()
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c=self.dialog.draft;r=self.area();center=r.center().y()
        p.fillRect(r,QColor('#162a34'));p.setPen(QPen(QColor('#31515e'),1))
        for i in range(9):
            x=r.left()+r.width()*i/8;p.drawLine(QPointF(x,r.top()),QPointF(x,r.bottom()))
        left=self.x(c.trim_start);right=self.x(c.trim_start+c.duration_frames)
        p.fillRect(QRectF(left,r.top(),right-left,r.height()),QColor(44,164,182,45))
        p.setPen(QPen(QColor('#44c5d4'),1))
        for x in range(round(r.left()),round(r.right()),2):
            index=min(len(c.peaks)-1,max(0,int((x-r.left())/r.width()*len(c.peaks))))
            peak=c.peaks[index] if c.peaks else 0
            h=min(1,peak)*r.height()*.46
            p.drawLine(QPointF(x,center-h),QPointF(x,center+h))
        p.drawLine(QPointF(r.left(),center),QPointF(r.right(),center))
        p.setPen(QPen(QColor('#b5dbe2'),3))
        for x in (left,right):p.drawLine(QPointF(x,r.top()),QPointF(x,r.bottom()))
        p.setPen(QColor('#d6e9ee'))
        p.drawText(QRectF(14,2,self.width()/2,22),Qt.AlignmentFlag.AlignLeft,f'Start: {c.start_frame/FPS:.3f} s')
        p.drawText(QRectF(self.width()/2,2,self.width()/2-14,22),Qt.AlignmentFlag.AlignRight,f'End: {c.end_frame/FPS:.3f} s')
        p.drawText(QRectF(14,self.height()-24,self.width()-28,22),Qt.AlignmentFlag.AlignLeft,'0 s')
        p.drawText(QRectF(14,self.height()-24,self.width()-28,22),Qt.AlignmentFlag.AlignRight,f'{c.source_duration:.3f} s')
        step=next((n for n in (1,2,5,10,15,30,60,120,300,600,1800,3600) if n>=c.source_duration/7),3600)
        for seconds in range(step,math.ceil(c.source_duration),step):
            x=self.x(seconds*FPS)
            if x<self.width()-80:
                p.drawText(QRectF(x-22,self.height()-24,44,22),Qt.AlignmentFlag.AlignHCenter,f'{seconds}s')
        badge=QRectF(r.left()+3,r.bottom()-20,150,18);p.fillRect(badge,QColor(47,66,80,230));p.setPen(QColor('#cfdee5'))
        p.drawText(badge,Qt.AlignmentFlag.AlignVCenter,f'Source In: {c.trim_start/FPS:.3f} s')
        p.setPen(QPen(QColor('#f1cb7a'),1));x=self.x(self.cursor_frame)
        p.drawLine(QPointF(x,r.top()),QPointF(x,r.bottom()))

    def mousePressEvent(self,event):
        c=self.dialog.draft;x=event.position().x()
        self.edge=('in' if abs(x-self.x(c.trim_start))<9 else
                   'out' if abs(x-self.x(c.trim_start+c.duration_frames))<9 else None)
        self.mouseMoveEvent(event)
    def mouseMoveEvent(self,event):
        if not event.buttons()&Qt.MouseButton.LeftButton:return
        c=self.dialog.draft;frame=round((event.position().x()-self.area().left())/self.area().width()*c.source_frames)
        frame=max(0,min(c.source_frames-1,frame))
        if self.dialog.timing_locked:self.edge=None
        if self.edge=='in':
            end=c.trim_start+c.duration_frames;c.trim_start=min(frame,end-1);c.duration_frames=end-c.trim_start
        elif self.edge=='out':c.duration_frames=max(1,min(c.source_frames,frame+1)-c.trim_start)
        self.cursor_frame=max(c.trim_start,min(frame,c.trim_start+c.duration_frames-1))
        self.dialog.sync_controls();self.dialog.preview_timing_changed();self.update()
    def mouseReleaseEvent(self,event):self.edge=None


class AudioSlider(QSlider):
    """Native slider interaction with the reference's round illuminated thumb."""
    def __init__(self,*args):
        super().__init__(*args);self.setFixedHeight(24)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        center=self.height()/2;left=9;right=max(left+1,self.width()-9)
        fraction=(self.value()-self.minimum())/max(1,self.maximum()-self.minimum())
        x=left+fraction*(right-left);p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#3b4754'))
        p.drawRoundedRect(QRectF(left,center-3,right-left,6),3,3)
        p.setBrush(QColor('#4e8faa'));p.drawRoundedRect(QRectF(left,center-3,x-left,6),3,3)
        gradient=QRadialGradient(QPointF(x-2,center-3),12);gradient.setColorAt(0,QColor('#a4d9e8'));gradient.setColorAt(1,QColor('#5996af'))
        p.setBrush(gradient);p.setPen(QPen(QColor('#314d5f'),2.5));p.drawEllipse(QPointF(x,center),8,8)


class AudioToggle(QCheckBox):
    def sizeHint(self):return QSize(self.fontMetrics().horizontalAdvance(self.text())+42,24)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);r=QRectF(1,(self.height()-16)/2,29,16)
        p.setPen(QPen(QColor('#58717e'),1));p.setBrush(QColor('#356e88') if self.isChecked() else QColor('#25313b'));p.drawRoundedRect(r,8,8)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#99cadd') if self.isChecked() else QColor('#7b8c99'))
        p.drawEllipse(QPointF(r.right()-8 if self.isChecked() else r.left()+8,r.center().y()),6,6)
        p.setPen(QColor('#ccd7de'));p.drawText(QRectF(38,0,self.width()-38,self.height()),Qt.AlignmentFlag.AlignVCenter,self.text())


class LevelMeter(QWidget):
    """Reference-colored dB rail with a live fill and timed peak hold."""
    BANDS=((-60,-24,'#397ba3'),(-24,-12,'#44a7b8'),(-12,-6,'#65bdab'),
           (-6,-1,'#d0b947'),(-1,0,'#af4d45'))
    def __init__(self):
        super().__init__();self.db=-60.;self.peak=-60.;self.peak_until=0.;self.text='−∞ dB'
        self.setMinimumHeight(32);self.setMinimumWidth(140)
    def setRange(self,*_):pass
    def setValue(self,value):
        self.db=max(-60.,min(0.,float(value)))
        if self.db>=self.peak or time.monotonic()>self.peak_until:
            self.peak=self.db;self.peak_until=time.monotonic()+1.5
        self.setAccessibleName('Audio level '+self.text);self.update()
    def setFormat(self,text):self.text=text;self.update()
    def paintEvent(self,event):
        p=QPainter(self);rail=QRectF(1,2,max(1,self.width()-64),11)
        def x(db):return rail.left()+(db+60)/60*rail.width()
        for low,high,color in self.BANDS:
            muted=QColor(color);muted.setAlpha(65)
            p.fillRect(QRectF(x(low),rail.top(),x(high)-x(low),rail.height()),muted)
            end=min(high,self.db)
            if end>low:p.fillRect(QRectF(x(low),rail.top(),x(end)-x(low),rail.height()),QColor(color))
        p.setPen(QPen(QColor('#24333e'),1))
        for db in range(-60,1,3):p.drawLine(QPointF(x(db),rail.top()),QPointF(x(db),rail.bottom()))
        if self.peak>-60:
            p.setPen(QPen(QColor('#e3f4ee'),1.5));p.drawLine(QPointF(x(self.peak),rail.top()-1),QPointF(x(self.peak),rail.bottom()+1))
        font=p.font();font.setPixelSize(10);p.setFont(font);p.setPen(QColor('#9faeb8'))
        for db in (-60,-36,-24,-12,-6,0):
            p.drawText(QRectF(x(db)-18,15,36,15),Qt.AlignmentFlag.AlignHCenter,'−∞' if db==-60 else str(db))
        p.drawText(QRectF(rail.right()+5,0,59,20),Qt.AlignmentFlag.AlignRight,self.text)


class RoomPanner(QWidget):
    def __init__(self,dialog):
        super().__init__();self.dialog=dialog;self.setMinimumSize(380,245)
        self.room_art=QPixmap(str(files('ltx_prompt_director').joinpath('assets/audio-room.png')))
        self.panner_art=QPixmap(str(files('ltx_prompt_director').joinpath('assets/audio-panner.png')))
        self.setAccessibleName('Room panner · drag sound position left/right and front/back')
    def art_rect(self):
        size=min(self.width()*.69,self.height());return QRectF(0,(self.height()-size)/2,size,size)
    def panner_rect(self):
        size=min(self.width()*.34,self.height()*.68);return QRectF(self.width()-size,24,size,size)
    def room(self):
        r=self.panner_rect();return r.adjusted(r.width()*.14,r.height()*.14,-r.width()*.14,-r.height()*.14)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        c=self.dialog.draft;r=self.art_rect();p.drawPixmap(r,self.room_art,QRectF(self.room_art.rect()))
        pr=self.panner_rect();p.drawPixmap(pr,self.panner_art,QRectF(self.panner_art.rect()))
        # The illustration is static; position, light, guides and text stay live.
        depth=c.depth*2-1
        def project(x,y,z):return QPointF(r.x()+r.width()*(.5+.21*x-.21*y),r.y()+r.height()*(.69+.10*x+.10*y-.35*z))
        point=project(c.pan,depth,c.height);floor=project(c.pan,depth,0)
        p.setPen(QPen(QColor('#69d8e7'),1,Qt.PenStyle.DashLine));p.drawLine(point,floor)
        p.drawLine(point,project(c.pan,-1,c.height));p.drawLine(point,project(-1,depth,c.height))
        for target in (point,QPointF(self.room().left()+(c.pan+1)*self.room().width()/2,self.room().top()+c.depth*self.room().height())):
            radius=18+c.spread*18;glow=QRadialGradient(target,radius);glow.setColorAt(0,QColor(73,227,245,135));glow.setColorAt(1,QColor(73,227,245,0))
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(glow);p.drawEllipse(target,radius,radius)
            p.setPen(QPen(QColor('#72e8f0'),1.5));p.setBrush(QColor('#3bafbf'));p.drawEllipse(target,6,6);p.drawEllipse(target,9,9)
        p.setPen(QColor('#9fd3df'));font=p.font();font.setPixelSize(10);p.setFont(font)
        for text,x,y in [('Ltf',.34,.25),('Rtf',.65,.25),('Ltr',.22,.35),('Rtr',.79,.35),('L',.34,.44),('C',.50,.42),('R',.67,.44),('Ls',.14,.58),('Rs',.85,.58),('Lb',.28,.76),('Rb',.72,.76)]:
            p.drawText(QRectF(r.x()+r.width()*x-12,r.y()+r.height()*y-11,30,14),Qt.AlignmentFlag.AlignCenter,text)
        p.setPen(QColor('#7edbe9'));p.drawText(QRectF(r.x()+15,r.y()+r.height()*.38,r.width()*.38,42),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop,
            'Sound Position:\n'+p.fontMetrics().elidedText(c.name,Qt.TextElideMode.ElideRight,round(r.width()*.37)))
    def mousePressEvent(self,event):self.place(event)
    def mouseMoveEvent(self,event):
        if event.buttons()&Qt.MouseButton.LeftButton:self.place(event)
    def place(self,event):
        r=self.room()
        if not r.contains(event.position()):return
        self.dialog.routing.setCurrentIndex(self.dialog.routing.findData('position'))
        self.dialog.pan.setValue(max(-100,min(100,(event.position().x()-r.left())/r.width()*200-100)))
        self.dialog.depth.setValue(max(0,min(100,(event.position().y()-r.top())/r.height()*100)))


class AudioStripProperties(QDialog):
    def __init__(self,panel,clip):
        super().__init__(panel.owner);self.panel=panel;self.draft=copy.deepcopy(clip);self.loading=True
        self.cancel=threading.Event();self.epoch=0;self.samples=None;self.preview_start=clip.trim_start
        self.timing_locked=hasattr(clip,"_source_shot_id")
        self.setWindowTitle('Audio strip properties · '+clip.name+' — Prompt Director')
        self.resize(1500,610);self.setMinimumSize(1120,580)
        self.setStyleSheet("""
            QDialog{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #11151b,stop:1 #191c22);}
            QLabel,QCheckBox,QPushButton,QComboBox,QAbstractSpinBox{font-size:12px;color:#cbd5dd;}
            QLabel,QCheckBox,QSlider{background:transparent;}
            QScrollArea,QScrollArea>QWidget>QWidget{border:0;background:transparent;}
            QGroupBox{font-size:14px;font-weight:bold;border:1px solid #3b4651;border-radius:10px;
                margin-top:10px;padding:10px;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #20252d,stop:1 #1c2229);}
            QGroupBox::title{subcontrol-origin:margin;left:14px;color:#eef2f5;font-weight:bold;}
            QAbstractSpinBox,QComboBox{background:#1c252e;border:1px solid #4a5966;border-radius:5px;padding:4px;}
            QPushButton{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #34414c,stop:1 #253039);
                border:1px solid #566773;border-radius:6px;padding:6px 12px;}
            QPushButton:hover{border-color:#7bc6dc;background:#374b59;}
            QSlider::groove:horizontal{height:6px;background:#394653;border-radius:3px;}
            QSlider::sub-page:horizontal{background:#4e99ba;border-radius:3px;}
            QSlider::handle:horizontal{background:qradialgradient(cx:.4,cy:.3,radius:.8,stop:0 #9cd8e8,stop:1 #5a9bb6);
                width:14px;height:14px;margin:-5px 0;border:2px solid #315064;border-radius:9px;}
            QCheckBox::indicator{width:24px;height:13px;border:1px solid #516574;border-radius:7px;background:#26313b;}
            QCheckBox::indicator:checked{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #3c7d9a,stop:.55 #3c7d9a,stop:.56 #9ac8dc,stop:1 #9ac8dc);}
        """)
        root=QVBoxLayout(self);root.setContentsMargins(24,24,24,24);scroll=QScrollArea();scroll.setWidgetResizable(True);root.addWidget(scroll)
        body=QWidget();scroll.setWidget(body);layout=QVBoxLayout(body)
        overview=QGroupBox();top=QHBoxLayout(overview);top.setContentsMargins(8,6,8,6);self.info=QLabel(self.source_label('Reading source format…'));self.info.setWordWrap(True);self.info.setMinimumWidth(200);self.info.setMaximumWidth(230)
        top.addWidget(self.info);self.waveform=StripWaveform(self);top.addWidget(self.waveform,1);layout.addWidget(overview)
        columns=QHBoxLayout();layout.addLayout(columns);left=QVBoxLayout();columns.addLayout(left,1)
        timing=QGroupBox('Timing && Track');grid=QGridLayout(timing);left.addWidget(timing)
        self.start,self.end,self.source_in=[QDoubleSpinBox() for _ in range(3)]
        for col,(label,control) in enumerate(zip(('Start','End','Source In'),(self.start,self.end,self.source_in))):
            control.setRange(0,86400);control.setDecimals(6);control.setSingleStep(1/FPS);control.setSuffix(' s');control.setKeyboardTracking(False)
            control.setAccessibleName(label);grid.addWidget(QLabel(label),0,col);grid.addWidget(control,1,col);control.valueChanged.connect(self.timing_changed)
        self.track=QSpinBox();self.track.setRange(1,panel.lane_count+1);self.track.setAccessibleName('Track');grid.addWidget(QLabel('Track'),0,3);grid.addWidget(self.track,1,3);self.track.valueChanged.connect(self.timing_changed)
        self.mute=AudioToggle('Mute');grid.addWidget(self.mute,2,3);self.mute.toggled.connect(self.mix_changed)
        self.duration=QLabel();grid.addWidget(self.duration,2,0,1,3)
        gainbox=QGroupBox('Gain && Level');gainlayout=QVBoxLayout(gainbox);left.addWidget(gainbox)
        self.gain=self.slider_row(gainlayout,'Strip gain',-60,12,' dB',2);self.gain.setAccessibleName('Strip gain')
        meters=QGridLayout();meters.setColumnStretch(1,1);gainlayout.addLayout(meters);self.meters=[]
        for i,name in enumerate(('L','R')):
            meter=LevelMeter();label=QLabel(name);label.setFixedWidth(16);meters.addWidget(label,i,0);meters.addWidget(meter,i,1);self.meters.append(meter)
        actions=QHBoxLayout();gainlayout.addLayout(actions)
        pan_controls=QVBoxLayout();actions.addLayout(pan_controls,1)
        self.pan=self.slider_row(pan_controls,'Pan L/R',-100,100,' %')
        for label,tooltip,op in [('Normalize','Normalize selected waveform peaks to −1 dBFS',self.normalize),
                ('Boost','Increase strip gain by 3 dB',lambda:self.gain.setValue(self.gain.value()+3)),
                ('Trim','Reduce strip gain by 3 dB',lambda:self.gain.setValue(self.gain.value()-3))]:
            button=ActionButton(label);button.setToolTip(tooltip);button.clicked.connect(op);actions.addWidget(button)
        self.dim=AudioToggle('Dim');self.dim.setToolTip('Attenuate this strip by 20 dB');self.dim.toggled.connect(self.mix_changed);actions.addWidget(self.dim)
        left.addStretch()
        spatial=QGroupBox('Spatial Audio Location');sp=QVBoxLayout(spatial);columns.addWidget(spatial,1)
        self.routing=DirectorComboBox();self.routing.addItem('Preserve source channels','source');self.routing.addItem('Position in room','position')
        for key,name in SPEAKERS.items():self.routing.addItem(name,key)
        sp.addWidget(self.routing);self.routing.currentIndexChanged.connect(self.mix_changed)
        spatial_row=QHBoxLayout();sp.addLayout(spatial_row,1)
        self.room=RoomPanner(self);spatial_row.addWidget(self.room,1)
        axes=QVBoxLayout();spatial_row.addLayout(axes);axes.addStretch()
        self.room_pan=self.slider_row(axes,'X · Pan L/R',-100,100,' %',stacked=True)
        self.room_pan.valueChanged.connect(self.pan.setValue);self.pan.valueChanged.connect(self.room_pan.setValue)
        self.depth=self.slider_row(axes,'Y · Depth F/B',0,100,' %',stacked=True)
        self.elevation=self.slider_row(axes,'Z · Height',0,100,' %',stacked=True)
        self.spread=self.slider_row(axes,'Size / Divergence',0,100,' %',stacked=True);axes.addStretch()
        note=QLabel('7.1.4 PCM room panner · stereo preview');note.setWordWrap(True);sp.addWidget(note)
        self.message=QLabel();root.addWidget(self.message)
        footer=QHBoxLayout();root.addLayout(footer);self.preview=ActionButton('▶ Preview Audio');self.preview.clicked.connect(self.preview_audio);self.preview.setToolTip('Preview up to 10 seconds from the waveform cursor with the current mix settings');footer.addWidget(self.preview);footer.addStretch()
        save=ActionButton('Save', role='primary');save.setDefault(True);save.clicked.connect(self.accept);footer.addWidget(save)
        reset=ActionButton('Reset to Default');reset.clicked.connect(self.reset);footer.addWidget(reset)
        from .audio_preview import LiveAudioPreview
        self.live=LiveAudioPreview(self);self.live.positionChanged.connect(self.meter_position)
        self.live.stopped.connect(lambda:self.preview.setText('▶ Preview Audio'))
        self._preview_timer=QTimer(self);self._preview_timer.setSingleShot(True);self._preview_timer.setInterval(80)
        self._preview_timer.timeout.connect(lambda:self.prepare_preview(continuing=True))
        if self.timing_locked:
            for control in (self.start,self.end,self.source_in):
                control.setEnabled(False);control.setToolTip('Timing follows the video strip, including its trims and blends.')
        self.finished.connect(self.cleanup)
        self.loading=False;self.sync_controls()
        def metadata():
            import av
            from .project_archive import materialize_source
            path=materialize_source(clip._source_segment) if hasattr(clip,'_source_segment') else clip.media_path
            with av.open(path) as container:
                stream=container.streams.audio[0];ctx=stream.codec_context
                return f'{ctx.sample_rate/1000:g} kHz · {ctx.name.upper()} · {ctx.layout.name}'
        def ready(value):
            if isValid(self) and not self.cancel.is_set():self.info.setText(self.source_label(value))
        panel.owner.start_disk_job(metadata,(),ready,lambda _:ready('Source format unavailable'),activity=False)

    def source_label(self,metadata):
        seconds=self.draft.source_duration
        duration=f'{int(seconds//60):02d}:{seconds%60:06.3f}'
        return (f'<b style="font-size:15px">{escape(self.draft.name)}</b><br>'
                f'<span style="color:#9aa9b5">{duration} ({seconds:.3f} s)<br>{escape(metadata)}</span>')

    def slider_row(self,layout,label,minimum,maximum,suffix,decimals=0,stacked=False):
        row=QHBoxLayout()
        if stacked:layout.addWidget(QLabel(label))
        else:row.addWidget(QLabel(label))
        slider=AudioSlider(Qt.Orientation.Horizontal);slider.setRange(minimum*100,maximum*100);row.addWidget(slider,1)
        value=QDoubleSpinBox();value.setRange(minimum,maximum);value.setDecimals(decimals);value.setSuffix(suffix);value.setAccessibleName(label);value.setMaximumWidth(88);row.addWidget(value);layout.addLayout(row)
        slider.valueChanged.connect(lambda n:value.setValue(n/100));value.valueChanged.connect(lambda n:slider.setValue(round(n*100)));value.valueChanged.connect(self.mix_changed)
        return value

    def sync_controls(self):
        self.loading=True;c=self.draft
        for control,value in ((self.start,c.start_frame/FPS),(self.end,c.end_frame/FPS),(self.source_in,c.trim_start/FPS),(self.track,self.panel.canvas.row_for(c)+1),(self.gain,c.gain_db),(self.pan,c.pan*100),(self.room_pan,c.pan*100),(self.depth,c.depth*100),(self.elevation,c.height*100),(self.spread,c.spread*100)):
            control.setValue(value)
        self.mute.setChecked(c.muted);self.dim.setChecked(c.dimmed);self.routing.setCurrentIndex(max(0,self.routing.findData(c.routing)))
        self.duration.setText(f'Duration {c.duration_frames/FPS:.3f} s · {c.duration_frames} frames')
        positioned=c.routing=='position'
        for control in (self.pan,self.room_pan,self.depth,self.elevation,self.spread):control.setEnabled(positioned)
        self.loading=False;self.waveform.update();self.room.update()

    def timing_changed(self,*_):
        if self.loading:return
        c=self.draft
        start=round(self.start.value()*FPS);end=round(self.end.value()*FPS);source=round(self.source_in.value()*FPS)
        if self.sender() is self.start:c.start_frame=start
        elif self.sender() is self.end:c.duration_frames=max(1,end-c.start_frame)
        c.trim_start=max(0,min(c.source_frames-1,source));c.duration_frames=min(c.duration_frames,c.source_frames-c.trim_start);c.lane=self.panel.canvas.lane_key(self.track.value()-1)
        self.waveform.cursor_frame=max(c.trim_start,min(self.waveform.cursor_frame,c.trim_start+c.duration_frames-1));self.sync_controls();self.preview_timing_changed()

    def mix_changed(self,*_):
        if self.loading:return
        c=self.draft
        c.gain_db=self.gain.value();c.pan=self.pan.value()/100;c.depth=self.depth.value()/100;c.height=self.elevation.value()/100;c.spread=self.spread.value()/100
        c.routing=self.routing.currentData();c.muted=self.mute.isChecked();c.dimmed=self.dim.isChecked();self.sync_controls();self.live.set_mix(c)

    def normalize(self):
        c=self.draft;count=len(c.peaks)
        start=round(c.trim_start/c.source_frames*count);end=round((c.trim_start+c.duration_frames)/c.source_frames*count)
        peak=max(c.peaks[start:max(start+1,end)],default=0)
        if peak>0:self.gain.setValue(max(-60,min(12,-1-20*math.log10(peak))));self.message.setText('Peak normalization from the selected source waveform; target −1 dBFS.')
        else:self.message.setText('No waveform peak is available to normalize.')

    def reset(self):
        c=self.draft;c.gain_db=0;c.pan=c.depth=c.height=c.spread=0;c.routing='source';c.muted=c.dimmed=False;self.sync_controls();self.live.set_mix(c)

    def stop_preview(self):
        self.epoch+=1
        if hasattr(self,'_preview_timer'):self._preview_timer.stop()
        if hasattr(self,'live'):self.live.stop()
        if hasattr(self,'preview'):self.preview.setText('▶ Preview Audio')

    def preview_timing_changed(self):
        if self.live.playing:
            self.epoch+=1;self._preview_target=self.waveform.cursor_frame;self._preview_timer.start()

    def preview_audio(self):
        if self.live.playing:self.stop_preview();return
        self.prepare_preview()

    def prepare_preview(self,continuing=False):
        self.epoch+=1;epoch=self.epoch;c=copy.deepcopy(self.draft)
        target=getattr(self,'_preview_target',self.waveform.cursor_frame) if continuing else self.waveform.cursor_frame
        start=max(c.trim_start,min(target,c.trim_start+c.duration_frames-1))
        c.duration_frames=min(10*FPS,c.trim_start+c.duration_frames-start);c.trim_start=start;c.start_frame=0
        c.gain_db=0;c.muted=c.solo=c.dimmed=False;c.routing='source'
        self.preview.setEnabled(False);self.message.setText('Preparing audio preview…')
        def render():
            import numpy as np
            from .shot_sequence import _mix_timeline_audio
            if hasattr(c,'_source_segment'):
                from .project_archive import materialize_source
                c.media_path=materialize_source(c._source_segment)
            audio=np.zeros((2,round(c.duration_frames*48000/FPS)),dtype=np.float32)
            _mix_timeline_audio(audio,[c],self.cancel,layout='stereo',rate=48000)
            return audio
        def finished(audio):
            if not isValid(self) or self.cancel.is_set():return
            self.preview.setEnabled(True)
            if epoch!=self.epoch:return
            self.preview_start=start;self.samples=audio;self.live.start(audio,self.draft)
            self.preview.setText('■ Stop Preview');self.message.setText('Live stereo preview · adjust mix controls while listening')
        def failed(message):
            if isValid(self) and not self.cancel.is_set():self.preview.setEnabled(True);self.message.setText(str(message))
        self.panel.owner.start_disk_job(render,(),finished,failed,cancel=self.cancel,activity=False)

    def meter_position(self,ms):
        if self.live.device is None:return
        for db,meter in zip(self.live.device.levels,self.meters):
            meter.setValue(round(max(-60,min(0,db))));meter.setFormat(f'{db:.1f} dB' if db>-60 else '−∞ dB')
        self.waveform.cursor_frame=self.preview_start+round(ms*FPS/1000);self.waveform.update()

    def cleanup(self,*_):
        self.cancel.set();self.stop_preview()
