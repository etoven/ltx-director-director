"""Native crossfade for project-dependent editor surfaces."""
from PySide6.QtCore import QEasingCurve, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget
from .motion import Motion


class ProjectCrossfade(QWidget):
    def __init__(self, surface, duration):
        snapshot = surface.grab()
        super().__init__(surface)
        self.snapshot = snapshot
        self.opacity = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.motion = Motion(self, duration, start=1.0, end=0.0,
                             easing=QEasingCurve.Type.InOutCubic)
        self.motion.value_changed.connect(self.set_opacity)
        self.motion.finished.connect(self.dismiss)
        self.setGeometry(surface.rect())
        self.show()
        self.raise_()

    @classmethod
    def capture(cls, surfaces):
        fades = []
        for surface in surfaces:
            if not surface.isVisible() or surface.visibleRegion().isEmpty():
                continue
            if Motion.enabled(surface):
                fades.append(cls(surface, 230))
        return fades

    def reveal(self):
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.motion.start()

    def dismiss(self):
        self.motion.stop()
        self.hide()
        self.deleteLater()

    def set_opacity(self, opacity):
        self.opacity = opacity
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setOpacity(self.opacity)
        painter.drawPixmap(0, 0, self.snapshot)
