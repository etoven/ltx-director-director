"""Native-resolution inpaint masks with a lightweight preview and GIMP-style hardness."""
import math
from pathlib import Path
from PySide6.QtCore import Qt,QPointF,QRectF,Signal
from PySide6.QtGui import QImage,QPainter,QColor,QRadialGradient
from .image_edit_dialog import CropPreview


class MaskCropPreview(CropPreview):
    maskChanged=Signal()
    def __init__(self):
        super().__init__();self.tool='crop';self.brush_size=64;self.hardness=75
        self.mask_enabled=False;self.native_mask=None;self.overlay=None;self.mask_revision=0;self.has_paint=False;self.previous=None
    def ensure_mask(self):
        if self.native_mask is None or (self.native_mask.width(),self.native_mask.height())!=tuple(self.source_size):
            self.has_paint=False
            self.native_mask=QImage(*self.source_size,QImage.Format.Format_Grayscale8);self.native_mask.fill(0)
            self.overlay=QImage(self.image.size(),QImage.Format.Format_ARGB32_Premultiplied);self.overlay.fill(Qt.GlobalColor.transparent)
    def set_mask_enabled(self,enabled):
        self.mask_enabled=enabled;self.mask_revision+=1;self.update();self.maskChanged.emit()
    def clear_mask(self):
        self.ensure_mask();self.native_mask.fill(0);self.overlay.fill(Qt.GlobalColor.transparent)
        self.has_paint=False;self.mask_revision+=1;self.update();self.maskChanged.emit()
    def fill_mask(self):
        self.ensure_mask();self.native_mask.fill(255);self.overlay.fill(QColor(40,160,240,125))
        self.has_paint=True;self.mask_enabled=True;self.mask_revision+=1;self.update();self.maskChanged.emit()
    def paintEvent(self,event):
        super().paintEvent(event)
        if self.mask_enabled and self.overlay is not None:
            p=QPainter(self);p.drawImage(self.image_rect(),self.overlay)
    def image_point(self,point):
        r=self.image_rect()
        if r.isEmpty() or not r.contains(point):return None
        return QPointF((point.x()-r.left())/r.width()*self.source_size[0],(point.y()-r.top())/r.height()*self.source_size[1])
    def stamp(self,painter,point,radius,color):
        gradient=QRadialGradient(point,radius);solid=max(0,min(.999,self.hardness/100))
        gradient.setColorAt(0,color);gradient.setColorAt(solid,color)
        transparent=QColor(color);transparent.setAlpha(0);gradient.setColorAt(1,transparent)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(gradient);painter.drawEllipse(point,radius,radius)
    def stroke(self,point):
        self.ensure_mask();self.mask_enabled=True
        previous=self.previous or point;distance=math.hypot(point.x()-previous.x(),point.y()-previous.y())
        count=max(1,math.ceil(distance/max(1,self.brush_size/6)))
        native=QPainter(self.native_mask);native.setRenderHint(QPainter.RenderHint.Antialiasing)
        preview=QPainter(self.overlay);preview.setRenderHint(QPainter.RenderHint.Antialiasing)
        erase=self.tool=='eraser'
        if erase:preview.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        ratio=self.image.width()/self.source_size[0]
        for index in range(1,count+1):
            f=index/count;p=QPointF(previous.x()+(point.x()-previous.x())*f,previous.y()+(point.y()-previous.y())*f)
            self.stamp(native,p,self.brush_size/2,QColor('black' if erase else 'white'))
            self.stamp(preview,QPointF(p.x()*ratio,p.y()*ratio),self.brush_size/2*ratio,QColor(40,160,240,255 if erase else 125))
        native.end();preview.end();self.previous=point
        if not erase:self.has_paint=True
        self.mask_revision+=1;self.update();self.maskChanged.emit()
    def mousePressEvent(self,event):
        if self.tool=='crop':return super().mousePressEvent(event)
        if event.button()==Qt.MouseButton.LeftButton:
            point=self.image_point(event.position())
            if point is not None:self.previous=None;self.stroke(point)
    def mouseMoveEvent(self,event):
        if self.tool=='crop':return super().mouseMoveEvent(event)
        if self.previous is not None:
            point=self.image_point(event.position())
            if point is not None:self.stroke(point)
    def mouseReleaseEvent(self,event):self.previous=None;super().mouseReleaseEvent(event)


def save_mask(image,project_id=None):
    from .project_paths import assets,library
    from uuid import uuid4
    root=(assets(library(),project_id) if project_id else library()/'Unassigned'/'Assets')/'Masks';root.mkdir(parents=True,exist_ok=True)
    path=root/(uuid4().hex+'.png')
    if not image.save(str(path),'PNG'):raise ValueError('The inpaint mask could not be saved.')
    return str(path)


class EditorPreview(MaskCropPreview):
    """Zoomable canvas with crop/mask history; original pixels remain untouched."""
    historyChanged=Signal()
    zoomChanged=Signal(str)
    colorPicked=Signal(str)
    def __init__(self):
        super().__init__();self.zoom_factor=None;self.pan=QPointF();self._undo=[];self._redo=[];self.pointer=None;self.selection=None
        self.setMouseTracking(True);self.setMinimumSize(240,200);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    def image_rect(self):
        base=super().image_rect()
        if base.isEmpty():return base
        if self.zoom_factor is None:return base
        width=self.source_size[0]*self.zoom_factor;height=self.source_size[1]*self.zoom_factor
        return QRectF(self.width()/2-width/2+self.pan.x(),self.height()/2-height/2+self.pan.y(),width,height)
    def set_zoom(self,value):
        self.zoom_factor=max(.02,min(12,value));self.update();self.zoomChanged.emit(f'{self.zoom_factor*100:.0f}%')
    def zoom_by(self,multiplier):
        factor=self.zoom_factor or self.image_rect().width()/max(1,self.source_size[0]);self.set_zoom(factor*multiplier)
    def fit(self):self.zoom_factor=None;self.pan=QPointF();self.update();self.zoomChanged.emit('Fit')
    def snapshot(self):
        return (QRectF(self.crop),QImage(self.native_mask) if self.native_mask is not None else None,self.mask_enabled,self.has_paint,self.locked)
    def checkpoint(self):
        self._undo.append(self.snapshot());self._redo.clear()
        # Bound full-resolution mask history independently of image dimensions.
        size=max(1,self.source_size[0]*self.source_size[1]);limit=max(1,min(16,96*1024*1024//size))
        self._undo=self._undo[-limit:];self.historyChanged.emit()
    def restore(self,state):
        self.crop,mask,self.mask_enabled,self.has_paint,self.locked=state
        self.native_mask=QImage(mask) if mask is not None else None;self.rebuild_overlay();self.mask_revision+=1
        self.changed.emit();self.maskChanged.emit();self.historyChanged.emit();self.update()
    def undo(self):
        if self._undo:self._redo.append(self.snapshot());self.restore(self._undo.pop())
    def redo(self):
        if self._redo:self._undo.append(self.snapshot());self.restore(self._redo.pop())
    def rebuild_overlay(self):
        self.overlay=QImage(self.image.size(),QImage.Format.Format_ARGB32_Premultiplied);self.overlay.fill(Qt.GlobalColor.transparent)
        if self.native_mask is None:return
        # QImage alpha conversion scales only the display overlay, never the saved mask.
        alpha=self.native_mask.scaled(self.image.size(),Qt.AspectRatioMode.IgnoreAspectRatio,Qt.TransformationMode.SmoothTransformation)
        self.overlay.fill(QColor(40,160,240,125));a=QPainter(self.overlay);a.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        coverage=QImage(alpha.size(),QImage.Format.Format_ARGB32_Premultiplied);coverage.fill(Qt.GlobalColor.transparent)
        # Grayscale mask -> alpha via Qt's native alpha channel conversion.
        coverage.fill(QColor(255,255,255));coverage.setAlphaChannel(alpha);a.drawImage(0,0,coverage);a.end()
    def clear_mask(self):self.checkpoint();super().clear_mask()
    def fill_mask(self):self.checkpoint();super().fill_mask()
    def invert_mask(self):
        if self.image.isNull():return
        self.checkpoint();self.ensure_mask();self.native_mask.invertPixels();self.has_paint=True;self.mask_enabled=True
        self.rebuild_overlay();self.mask_revision+=1;self.update();self.maskChanged.emit()
    def paint_guides(self, p, box):
        from PySide6.QtGui import QPen
        p.setPen(QPen(QColor('#a0b8c2'), .7))
        for fraction in getattr(self, 'grid', (1/3, 2/3)):
            x = box.x() + box.width()*fraction
            y = box.y() + box.height()*fraction
            p.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
            p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))

    def paintEvent(self,event):
        from PySide6.QtGui import QPainterPath,QPen
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform);p.fillRect(self.rect(),QColor('#10151b'));rect=self.image_rect()
        if rect.isEmpty():return
        p.drawImage(rect,self.image)
        if self.mask_enabled and self.overlay is not None:p.drawImage(rect,self.overlay)
        c=self.crop;box=QRectF(rect.x()+c.x()*rect.width(),rect.y()+c.y()*rect.height(),c.width()*rect.width(),c.height()*rect.height())
        path=QPainterPath();path.addRect(rect);path.addRect(box);p.fillPath(path,QColor(0,0,0,135))
        self.paint_guides(p, box)
        p.setPen(QPen(QColor('#2db9ee'),2));p.drawRect(box)
        for point in (box.topLeft(),box.topRight(),box.bottomLeft(),box.bottomRight(),QPointF(box.center().x(),box.top()),QPointF(box.center().x(),box.bottom()),QPointF(box.left(),box.center().y()),QPointF(box.right(),box.center().y())):
            p.fillRect(QRectF(point.x()-5,point.y()-5,10,10),QColor('#2db9ee'))
        label=f'{round(c.width()*self.source_size[0])} × {round(c.height()*self.source_size[1])}'
        width=p.fontMetrics().horizontalAdvance(label)+18
        # Keep the top-center resize handle clear when the badge cannot fit above it.
        badge_y = box.top()-34 if box.top() >= 38 else max(4, box.top()+10)
        badge=QRectF(box.center().x()-width/2,badge_y,width,24)
        p.setPen(QColor('#46515f'));p.setBrush(QColor('#252e39'));p.drawRoundedRect(badge,5,5);p.setPen(QColor('#e1e8ee'));p.drawText(badge,Qt.AlignmentFlag.AlignCenter,label)
        if self.selection is not None:
            p.setPen(QPen(QColor('#7dc7ff'),1,Qt.PenStyle.DashLine));p.setBrush(QColor(40,160,240,50));p.drawRect(self.selection.normalized())
        if self.pointer is not None and self.tool in ('brush','eraser'):
            radius=self.brush_size/2*rect.width()/self.source_size[0];p.setPen(QPen(QColor('#fff0dc'),1));p.setBrush(Qt.BrushStyle.NoBrush);p.drawEllipse(self.pointer,radius,radius)
    def mousePressEvent(self,event):
        if self.image.isNull():return
        if event.button()==Qt.MouseButton.MiddleButton or (event.button()==Qt.MouseButton.LeftButton and self.tool=='move'):
            self.pan_drag=(event.position(),QPointF(self.pan));return
        if event.button()!=Qt.MouseButton.LeftButton:return
        if self.tool=='zoom':self.zoom_by(1/1.2 if event.modifiers() & Qt.KeyboardModifier.AltModifier else 1.2);return
        if self.tool=='picker':
            r=self.image_rect()
            if r.contains(event.position()):
                x=min(self.image.width()-1,max(0,int((event.position().x()-r.x())/r.width()*self.image.width())));y=min(self.image.height()-1,max(0,int((event.position().y()-r.y())/r.height()*self.image.height())))
                self.colorPicked.emit(self.image.pixelColor(x,y).name())
            return
        if self.tool=='selection':self.checkpoint();self.selection=QRectF(event.position(),event.position());return
        self.checkpoint();super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        self.pointer=event.position()
        if self.tool=='crop' and not self.drag:
            edge=self.crop_hit(event.position())
            cursors={'lt':Qt.CursorShape.SizeFDiagCursor,'rb':Qt.CursorShape.SizeFDiagCursor,
                     'rt':Qt.CursorShape.SizeBDiagCursor,'lb':Qt.CursorShape.SizeBDiagCursor,
                     'l':Qt.CursorShape.SizeHorCursor,'r':Qt.CursorShape.SizeHorCursor,
                     't':Qt.CursorShape.SizeVerCursor,'b':Qt.CursorShape.SizeVerCursor,'move':Qt.CursorShape.SizeAllCursor}
            self.setCursor(cursors.get(edge,Qt.CursorShape.ArrowCursor))
        if getattr(self,'pan_drag',None):
            before,pan=self.pan_drag
            if self.zoom_factor is None:self.zoom_factor=self.image_rect().width()/max(1,self.source_size[0])
            self.pan=pan+event.position()-before;self.update();return
        if self.selection is not None:self.selection.setBottomRight(event.position());self.update();return
        super().mouseMoveEvent(event);self.update()
    def mouseReleaseEvent(self,event):
        self.pan_drag=None
        if self.selection is not None:
            r=self.image_rect();selection=self.selection.normalized().intersected(r);self.selection=None
            if not selection.isEmpty():
                self.ensure_mask();box=QRectF((selection.x()-r.x())/r.width()*self.source_size[0],(selection.y()-r.y())/r.height()*self.source_size[1],selection.width()/r.width()*self.source_size[0],selection.height()/r.height()*self.source_size[1])
                painter=QPainter(self.native_mask);painter.fillRect(box,QColor('white'));painter.end();self.rebuild_overlay();self.mask_enabled=True;self.has_paint=True;self.mask_revision+=1;self.maskChanged.emit()
            self.update()
        super().mouseReleaseEvent(event)
    def wheelEvent(self,event):
        if event.angleDelta().y():self.zoom_by(1.15 if event.angleDelta().y()>0 else 1/1.15);event.accept()
    def leaveEvent(self,event):self.pointer=None;self.update();super().leaveEvent(event)
    def keyPressEvent(self,event):
        from PySide6.QtGui import QKeySequence
        if event.matches(QKeySequence.StandardKey.Undo):self.undo()
        elif event.matches(QKeySequence.StandardKey.Redo):self.redo()
        else:super().keyPressEvent(event)
