"""Project aspect and pixel-count controls for the resolution toolbar."""
from math import ceil, floor, sqrt
import re

from PySide6.QtCore import QEvent, QRect, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget, QLineEdit, QToolTip


# Common delivery sizes. Portrait presets use the transposed landscape sizes.
PRESETS = {
    (16, 9): [(768, 432), (854, 480), (960, 540), (1024, 576), (1280, 720)],
    (4, 3): [(640, 480), (800, 600), (960, 720), (1024, 768), (1152, 864)],
    (1, 1): [(640, 640), (720, 720), (768, 768), (896, 896), (960, 960)],
    (3, 2): [(720, 480), (960, 640), (1152, 768)],
    (16, 10): [(800, 500), (1024, 640), (1152, 720)],
    (21, 9): [(840, 360), (1120, 480)],
}
RATIOS = ((16, 9), (9, 16), (1, 1), (4, 3), (3, 4), (3, 2), (2, 3), (16, 10), (21, 9))


def canvas_for_mp(ratio, hundredths):
    pixels = max(30, min(100, hundredths)) * 10_000
    a, b = ratio
    presets = PRESETS.get(tuple(ratio), ())
    if a < b:
        presets = [(h, w) for w, h in PRESETS.get((b, a), ())]
    if presets:
        snap = min(presets, key=lambda size: abs(size[0] * size[1] - pixels))
        if abs(snap[0] * snap[1] - pixels) <= 20_000:
            return snap
    # Both video axes must be even. Respect the numeric editor's size range
    # for unusually wide or tall custom canvases as well.
    height = max(256, 256 * b/a, min(4096, 4096 * b/a, sqrt(pixels * b/a)))
    width = round(height * a/b / 2) * 2
    height = round(height / 2) * 2
    # Keep even-pixel rounding at the two endpoints inside the slider range.
    width = max(2 * ceil(300_000 / height / 2), min(width, 2 * floor(1_000_000 / height / 2)))
    return width, height


class ValueBarSlider(QSlider):
    """Keep the current value on the track without intercepting dragging."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.value_label=QLabel(self)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.value_label.setStyleSheet('background:transparent;border:0;padding:0;color:#101b23;font-weight:bold;')
        font=self.value_label.font();font.setPixelSize(10);self.value_label.setFont(font)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.value_label.setGeometry(6,0,max(1,self.width()-12),16)


class ResolutionBarSlider(ValueBarSlider):
    resolution_requested=Signal(int,int)

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self._editing=False
        self._prefix='';self._dimensions=''
        self.editor=QLineEdit(self)
        self.editor.setAccessibleName('Output dimensions')
        self.editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.editor.setFont(self.value_label.font())
        self.editor.setStyleSheet('background:#222e35;color:#e5edf2;border:1px solid #698b9d;padding:0;')
        self.editor.installEventFilter(self);self.editor.hide()
        self.setMouseTracking(True)

    def set_readout(self,width,height):
        self.cancel_edit()
        self._prefix=f'{width*height/1_000_000:.2f} MP · '
        self._dimensions=f'{width} × {height}'
        self.value_label.setText(self._prefix+self._dimensions)

    def resolution_rect(self):
        metrics=self.value_label.fontMetrics()
        width=metrics.horizontalAdvance(self.value_label.text())
        left=self.value_label.x()+(self.value_label.width()-width)//2
        return QRect(left+metrics.horizontalAdvance(self._prefix),0,
                     metrics.horizontalAdvance(self._dimensions),16)

    def begin_edit(self):
        self._editing=True
        area=self.resolution_rect()
        self.editor.setGeometry(area.x()-3,0,area.width()+6,18)
        self.editor.setText(self._dimensions)
        self.editor.show();self.editor.raise_();self.editor.setFocus();self.editor.selectAll()

    def cancel_edit(self):
        self._editing=False;self.editor.hide()

    def finish_edit(self,show_error=False):
        match=re.fullmatch(r'\s*(\d+)\s*[xX×]\s*(\d+)\s*',self.editor.text())
        size=tuple(map(int,match.groups())) if match else ()
        if len(size)!=2 or not all(256<=n<=4096 for n in size):
            if show_error:
                QToolTip.showText(self.editor.mapToGlobal(self.editor.rect().bottomLeft()),
                                 'Enter width × height, from 256 to 4096 pixels.')
                self.editor.selectAll()
            else:self.cancel_edit()
            return
        self.cancel_edit()
        self.resolution_requested.emit(*(round(n/2)*2 for n in size))

    def eventFilter(self,watched,event):
        if watched is self.editor:
            if event.type()==QEvent.Type.KeyPress:
                if event.key()==Qt.Key.Key_Escape:self.cancel_edit();self.setFocus();return True
                if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
                    self.finish_edit(True);return True
            if event.type()==QEvent.Type.FocusOut and self._editing:self.finish_edit(False)
        return super().eventFilter(watched,event)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self.resolution_rect().contains(event.position().toPoint()):
            self.begin_edit();event.accept();return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if not self.isSliderDown():
            self.setCursor(Qt.CursorShape.IBeamCursor if self.resolution_rect().contains(event.position().toPoint()) else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_F2:self.begin_edit();event.accept();return
        super().keyPressEvent(event)


class CanvasSelector(QWidget):
    size_requested = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_size = (1280, 704)
        self.custom_ratio = self.current_size
        self.applying = False
        self.vram = 0.
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(4)
        self.aspect = QComboBox()
        self.aspect.setAccessibleName('Project aspect ratio')
        self.aspect.setToolTip('Project aspect ratio')
        for ratio in RATIOS:
            self.aspect.addItem(f'{ratio[0]}:{ratio[1]}', ratio)
        self.aspect.addItem('Custom', None)
        self.slider = ResolutionBarSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(30, 100)
        self.slider.setPageStep(5)
        self.slider.setFixedWidth(260)
        self.slider.setAccessibleName('Project megapixels')
        self.label = self.slider.value_label
        self.label.setMinimumWidth(self.label.fontMetrics().horizontalAdvance('0.00 MP'))
        self.pixel_control=QWidget(self)
        self.pixel_control.setObjectName('canvasPixelControl')
        self.pixel_control.setStyleSheet('#canvasPixelControl{background:transparent;border:0;}')
        pixels=QVBoxLayout(self.pixel_control);pixels.setContentsMargins(0,0,0,0);pixels.setSpacing(0)
        self.slider.setFixedHeight(28)
        pixels.addWidget(self.slider)
        self.pixel_control.setFixedSize(260,28)
        for widget in (self.aspect,self.pixel_control):
            layout.addWidget(widget)
        self.aspect.activated.connect(self.choose_ratio)
        self.slider.valueChanged.connect(self.choose_size)
        self.slider.sliderReleased.connect(self.snap_handle)
        self.slider.resolution_requested.connect(self.size_requested)
        self.sync_size(*self.current_size)
        self.set_gpu(0, 'Local GPU')

    def sync_size(self, width, height):
        self.current_size = width, height
        mp = width * height / 1_000_000
        self.slider.set_readout(width,height)
        self.label.setToolTip(f'{width} × {height} = {mp:.6f} MP')
        if self.applying:
            return
        # Recognize existing 32-pixel-aligned variants of a standard canvas.
        self.custom_ratio = self.current_size
        nearest = min(RATIOS, key=lambda r: abs(width / height / (r[0] / r[1]) - 1))
        index = RATIOS.index(nearest) if abs(width / height / (nearest[0] / nearest[1]) - 1) < .025 else len(RATIOS)
        with QSignalBlocker(self.slider), QSignalBlocker(self.aspect):
            self.slider.setValue(round(mp * 100))
            self.aspect.setCurrentIndex(index)

    def choose_ratio(self):
        if self.aspect.currentData():
            self.choose_size(self.slider.value())
            self.snap_handle()
        else:
            self.custom_ratio = self.current_size

    canvas_size = staticmethod(canvas_for_mp)

    def choose_size(self, value):
        ratio = self.aspect.currentData() or self.custom_ratio
        width, height = self.canvas_size(ratio, value)
        self.applying = True
        try:
            if (width, height) != self.current_size:
                self.size_requested.emit(width, height)
        finally:
            self.applying = False

    def snap_handle(self):
        with QSignalBlocker(self.slider):
            self.slider.setValue(round(self.current_size[0] * self.current_size[1] / 10_000))

    def set_gpu(self, gib, name, *, h3_image=False):
        self.vram = float(gib or 0)
        limit = self.slider.maximum() / 100
        if h3_image or self.vram > 0:
            # User calibration: 0.579824 megapixels at 12 GiB. Interpolate
            # across the visible range even when a threshold is off the scale.
            # Fixed H3 guide from the 1024x576 two-picture edit:
            # 0.590 MP x 9.15 GiB ceiling / 3.42 GiB peak ≈ 1.58 MP.
            budget = 1.58 if h3_image else .579824 * self.vram / 12
            colors = ((.70, (57, 174, 109)), (1., (237, 192, 67)), (1.25, (220, 80, 75)))
            def color(mp):
                load = mp / budget
                for (lo, left), (hi, right) in zip(colors, colors[1:]):
                    if load <= hi:
                        f = max(0., (load-lo)/(hi-lo))
                        return '#%02x%02x%02x' % tuple(round(x+(y-x)*f) for x,y in zip(left,right))
                return '#dc504b'
            stops = sorted({.30, limit, *(budget * v for v, _ in colors if .30 < budget * v < limit)})
            gradient = ', '.join(f'stop:{(mp-.30)/(limit-.30):.5f} {color(mp)}' for mp in stops)
            track = f'qlineargradient(x1:0, y1:0, x2:1, y2:0, {gradient})'
            tip = f'{name} · {self.vram:g} GiB VRAM\nEstimated pressure rises from green to yellow near {budget:.6f} MP, then red. Duration and conditioning also affect memory use.'
            if h3_image:
                tip = ('H3-Image · fixed 12 GiB guide · yellow at 1.58 MP, red near 1.98 MP. '
                       'Based on a 1024 × 576 edit with two pictures and disk offload. '
                       'Larger inputs or more references can use more memory.')
        else:
            track = '#777d86'
            tip = f'{name} · GPU memory unavailable'
        self.slider.setStyleSheet(
            'QSlider {background:transparent;border:0;padding:0;margin:0;}'
            f'QSlider::groove:horizontal {{height:14px; margin:0 6px 12px 6px; border:0; border-radius:3px; background:{track};}}'
            'QSlider::sub-page:horizontal, QSlider::add-page:horizontal {background:transparent;border:0;}'
            'QSlider::handle:horizontal {width:12px; margin:-4px 0; border:1px solid #507889; border-radius:6px; background:#e0eef4;}')
        self.slider.setToolTip(f'0.30–{limit:.2f} MP · snaps near standard resolutions\nClick the dimensions to type, Enter to apply, Escape to cancel.\n{tip}')
