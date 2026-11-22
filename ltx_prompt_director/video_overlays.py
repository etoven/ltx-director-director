"""Shared hover and fade behavior for the dock and fullscreen transport."""
from PySide6.QtCore import QObject, QEasingCurve, QEvent, Qt, QTimer, QVariantAnimation
from PySide6.QtWidgets import QApplication, QGraphicsOpacityEffect, QWidget


OVERLAY_STYLE = """
#videoOverlayTop {border:0;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,
    stop:0 rgba(8,12,18,210),stop:1 rgba(8,12,18,0))}
#videoOverlayBottom {border:0;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,
    stop:0 rgba(8,12,18,0),stop:.6 rgba(8,12,18,190),stop:1 rgba(8,12,18,235))}
#videoOverlayTop[compact="true"],#videoOverlayBottom[compact="true"] {background:transparent}
QLabel {background:transparent;color:#f2f6fb}
QLabel#videoOverlayTime {background:rgba(11,19,27,225);border:1px solid rgba(176,206,221,48);
    border-radius:11px;padding:3px 8px}
QToolButton {background:transparent;border:1px solid transparent;padding:0;min-height:0}
QFrame[compact="true"] QToolButton {background:rgba(11,19,27,225);border-color:rgba(176,206,221,48);
    border-radius:11px}
QToolButton:hover,QFrame[compact="true"] QToolButton:hover {background:#324855}
QToolButton:focus {border-color:#8ac3df}
QSlider {min-height:18px;background:transparent}
QSlider::groove:horizontal {height:4px;background:rgba(20,28,37,190);border-radius:2px}
QSlider::sub-page:horizontal {background:#8ac3df;border-radius:2px}
QSlider::handle:horizontal {width:12px;margin:-4px 0;background:#f2f6fb;border-radius:6px}
"""


class VideoControlOverlay(QObject):
    IDLE_MS = 1800

    def __init__(self, surface, top, bottom, cast, seek, *, compact=False):
        super().__init__(surface)
        self.surface = surface
        self.top = top
        self.bottom = bottom
        self.cast = cast
        self.seek = seek
        self.compact = compact
        self.inset = 10 if compact else 0
        self.bottom_width = 720 if compact else None
        self.top_available = False
        self.bottom_available = False
        self.keyboard_navigation = False
        self.effects = []
        for frame, name in ((top, "videoOverlayTop"), (bottom, "videoOverlayBottom")):
            frame.setObjectName(name)
            frame.setProperty("compact", compact)
            frame.setStyleSheet(OVERLAY_STYLE)
            frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            effect = QGraphicsOpacityEffect(frame)
            effect.setOpacity(1)
            frame.setGraphicsEffect(effect)
            frame.hide()
            self.effects.append(effect)
        self.fade = QVariantAnimation(self)
        self.fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.fade.valueChanged.connect(self.set_opacity)
        self.fade.finished.connect(self.finish_fade)
        self.idle = QTimer(self)
        self.idle.setSingleShot(True)
        self.idle.setInterval(self.IDLE_MS)
        self.idle.timeout.connect(self.fade_out)
        for widget in (surface, *surface.findChildren(QWidget)):
            self.watch(widget)

    def watch(self, widget):
        widget.setMouseTracking(True)
        widget.installEventFilter(self)

    def set_scale(self, scale):
        if self.compact:
            self.inset = round(10 * scale)
            self.bottom_width = round(720 * scale)
            self.place()

    def set_available(self, *, top=None, bottom=None):
        previous = self.top_available, self.bottom_available
        if top is not None:
            self.top_available = top
        if bottom is not None:
            self.bottom_available = bottom
        current = self.top_available, self.bottom_available
        if previous == current:
            return
        for frame, available in zip((self.top, self.bottom), current):
            if not available:
                frame.hide()
        if self.surface.isVisible() and any(current):
            self.reveal()
        elif not any(current):
            self.idle.stop()

    def eventFilter(self, widget, event):
        # Qt can deliver events during interpreter teardown.
        surface = getattr(self, "surface", None)
        if surface is None:
            return False
        kind = event.type()
        if widget is surface:
            if kind == QEvent.Type.Show:
                self.keyboard_navigation = False
                self.set_opacity(1)
                self.reveal()
            elif kind == QEvent.Type.Hide:
                self.idle.stop()
                self.fade.stop()
            elif kind == QEvent.Type.Resize:
                self.place()
        if kind in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress) or (
                kind == QEvent.Type.Enter and widget is surface):
            self.keyboard_navigation = False
            self.reveal()
        elif kind == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                self.keyboard_navigation = True
            self.reveal()
        return False

    def reveal(self):
        if not self.surface.isVisible() or not (self.top_available or self.bottom_available):
            return
        self.idle.start()
        newly_visible = False
        for frame, available in ((self.top, self.top_available), (self.bottom, self.bottom_available)):
            if available and frame.isHidden():
                frame.show()
                frame.raise_()
                newly_visible = True
        if newly_visible:
            self.place()
        self.animate(1, 140)

    def fade_out(self):
        popup = QApplication.activePopupWidget()
        focus = QApplication.focusWidget()
        focused_control = self.keyboard_navigation and focus is not None and (
            self.top.isAncestorOf(focus) or self.bottom.isAncestorOf(focus))
        if (self.seek.isSliderDown() or focused_control
                or self.bottom.underMouse() or self.cast.underMouse()
                or (popup is not None and self.surface.isAncestorOf(popup))):
            self.idle.start()
            return
        self.animate(0, 240)

    def animate(self, opacity, duration):
        if self.fade.state() == QVariantAnimation.State.Running and self.fade.endValue() == opacity:
            return
        current = self.effects[0].opacity()
        self.fade.stop()
        if current == opacity:
            return
        self.fade.setDuration(duration)
        self.fade.setStartValue(current)
        self.fade.setEndValue(float(opacity))
        self.fade.start()

    def set_opacity(self, opacity):
        for effect in self.effects:
            effect.setOpacity(opacity)

    def finish_fade(self):
        if self.effects[0].opacity() == 0:
            self.top.hide()
            self.bottom.hide()

    def place(self):
        width, height = self.surface.width(), self.surface.height()
        available_width = max(1, width - 2 * self.inset)
        bottom_width = min(available_width, self.bottom_width or available_width)
        top_width = min(available_width, self.top.sizeHint().width()) if self.compact else width
        bottom_height = self.bottom.sizeHint().height()
        self.top.setGeometry(width - top_width - self.inset, self.inset, top_width, self.top.sizeHint().height())
        self.bottom.setGeometry((width - bottom_width) // 2, max(0, height - bottom_height - self.inset),
                                bottom_width, bottom_height)
