"""Responsive, cancellable Qt animation for interface transitions."""

from PySide6.QtCore import QElapsedTimer, QEasingCurve, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QStyle, QWidget


class Motion(QObject):
    value_changed = Signal(float)
    finished = Signal()

    def __init__(self, parent, duration=200, *, start=0.0, end=1.0,
                 easing=QEasingCurve.Type.Linear, loops=1, surface=None):
        super().__init__(parent)
        self.surface = surface if surface is not None else parent if isinstance(parent, QWidget) else None
        self.duration = duration
        self.first = start
        self.last = end
        self.value = start
        self.loops = loops
        self.curve = QEasingCurve(easing)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self, interval=16, timerType=Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._advance)

    @staticmethod
    def enabled(surface):
        return surface.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration) > 0

    @property
    def running(self):
        return self.timer.isActive()

    def start(self, *, duration=None, start=None, end=None):
        self.stop()
        if duration is not None:
            self.duration = duration
        if start is not None:
            self.first = start
        if end is not None:
            self.last = end
        self.elapsed = 0
        self.completed_loops = 0
        if self.duration <= 0 or (self.surface is not None and not self.enabled(self.surface)):
            if self.loops > 0:
                self._publish(self.last)
                self.finished.emit()
            return
        self.value = self.first
        self.clock.start()
        self.timer.start()

    def stop(self):
        self.timer.stop()

    def _publish(self, value):
        self.value = value
        self.value_changed.emit(value)

    def _advance(self):
        # A stalled event loop must not jump straight past the entire transition.
        self.elapsed += min(self.clock.restart(), 32)
        progress = min(1.0, self.elapsed / self.duration)
        finished = progress == 1.0
        if finished:
            self.completed_loops += 1
            self.elapsed -= self.duration
        terminal = finished and self.completed_loops == self.loops
        if terminal:
            self.stop()
        self._publish(self.first + (self.last - self.first) * self.curve.valueForProgress(progress))
        if terminal:
            self.finished.emit()
