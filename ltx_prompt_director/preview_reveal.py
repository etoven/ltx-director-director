"""A soft center-out aperture for arriving timeline previews."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QRadialGradient


def loading_shimmer(painter, bounds, phase, *, sweep=False):
    """Sweep a faint diagonal light across the existing placeholder."""
    x = bounds.left() + bounds.width() * (phase * 1.6 - .3)
    gradient = QLinearGradient(x, bounds.top(), x + bounds.width() * .22, bounds.bottom())
    if sweep:
        band = bounds.width() * .32
        x = bounds.left() - band - bounds.height()*.2 + phase*(bounds.width() + band + bounds.height()*.4)
        gradient = QLinearGradient(x, bounds.top(), x + band, bounds.top() + band*.2)
    gradient.setColorAt(0, Qt.GlobalColor.transparent)
    gradient.setColorAt(.5, QColor(166, 211, 240, 44 if sweep else 18))
    gradient.setColorAt(1, Qt.GlobalColor.transparent)
    painter.fillRect(bounds, gradient)


class PreviewReveal:
    def __init__(self, pixmap):
        self.pixmap = pixmap
        self.layer = QImage(pixmap.size(), QImage.Format.Format_ARGB32_Premultiplied)

    def draw(self, painter, origin, progress):
        if progress <= 0:
            return
        self.layer.fill(Qt.GlobalColor.transparent)
        layer = QPainter(self.layer)
        layer.drawPixmap(0, 0, self.pixmap)
        layer.scale(self.layer.width() / 2, self.layer.height() / 2)
        bounds = QRectF(0, 0, 2, 2)
        center = QPointF(1, 1)
        radius = .06 + 1.56 * progress
        feather = min(.18, radius * .72)
        opaque_edge = 1 - feather / radius

        mask = QRadialGradient(center, radius)
        mask.setColorAt(0, Qt.GlobalColor.white)
        mask.setColorAt(opaque_edge, Qt.GlobalColor.white)
        mask.setColorAt(1, Qt.GlobalColor.transparent)
        layer.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        layer.fillRect(bounds, mask)

        # The aperture rim briefly catches the light, then clears the image.
        glow = QRadialGradient(center, radius)
        glow.setColorAt(0, Qt.GlobalColor.transparent)
        glow.setColorAt(max(0, opaque_edge - .1), Qt.GlobalColor.transparent)
        intensity = round(200 * min(1, progress / .15, (1 - progress) / .38))
        glow.setColorAt(opaque_edge + (1 - opaque_edge) * .45, QColor(207, 234, 255, intensity))
        glow.setColorAt(1, Qt.GlobalColor.transparent)
        layer.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        layer.fillRect(bounds, glow)
        layer.end()
        painter.drawImage(origin, self.layer)
