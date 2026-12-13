"""Clocked RGB latent samples delivered directly to the preview's image surface."""
import bisect
import mmap
import time

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPixmap


def nearest_latent_index(count, frame):
    times = [index // 5 * 17 + (0, 1, 5, 9, 13)[index % 5] for index in range(count)]
    high = min(count - 1, bisect.bisect_left(times, frame))
    low = max(0, high - 1)
    return low if abs(times[low] - frame) <= abs(times[high] - frame) else high


def fit_project_frame(image, canvas, crop, *, thumbnail=False):
    """Match the conditioning geometry while keeping timeline thumbnails small."""
    from .local_conditioning import center_crop_box

    if image.isNull():
        return image
    size = QSize(*canvas)
    if thumbnail:
        size = size.scaled(image.size(), Qt.AspectRatioMode.KeepAspectRatio)
    if crop:
        left, top, right, bottom = center_crop_box((image.width(), image.height()), canvas)
        image = image.copy(left, top, right - left, bottom - top)
    return image.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def read_latent_preview_image(event, index=0):
    """Read one sampling image without activating or seeking the live player."""
    from PySide6.QtGui import QImageReader

    if event.get('media') == 'anchor':
        from .timeline_preview import resolve_preview
        image = resolve_preview([event['segment']], 0)['image']
        if event.get('canvas'):
            return fit_project_frame(image, event['canvas'], event['crop'])
        return image
    if event.get('media') == 'image':
        return QImageReader(event['path']).read()
    width, height = int(event['width']), int(event['height'])
    size = width * height * 3
    with open(event['path'], 'rb') as source:
        source.seek(index * size)
        pixels = source.read(size)
    if len(pixels) != size:
        return QImage()
    return QImage(pixels, width, height, width * 3, QImage.Format.Format_RGB888).copy()


class LatentFramePlayer(QObject):
    frame_presented = Signal(QImage)
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.data = None
        self.playing = False
        self.position = 0
        self.timer = QTimer(self)
        self.timer.setInterval(1000 // 24)
        self.timer.timeout.connect(self.tick)

    @property
    def active(self):
        return self.data is not None

    def close(self):
        self.timer.stop()
        self.playing = False
        if self.data is not None:
            self.data.close()
            self.data = None

    def load(self, event, autoplay):
        width, height, count = (int(event[key]) for key in ('width', 'height', 'latent_frames'))
        fps, frames = int(event['fps']), int(event['frames'])
        if min(width, height, count, fps, frames) <= 0:
            raise ValueError('Invalid latent preview dimensions.')
        with open(event['path'], 'rb') as source:
            if source.seek(0, 2) != width * height * count * 3:
                raise ValueError('Incomplete latent preview frames.')
            data = mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ)
        # Keep the playhead and the user's pause across sampling updates.
        position = self.position if self.active else 0
        self.close()
        self.data = data
        self.width, self.height, self.count = width, height, count
        self.fps = fps
        self.duration = round(frames * 1000 / fps)
        self.times = [0]
        for index in range(count - 1):
            self.times.append(self.times[-1] + (1 if index % 5 == 0 else 4))
        if not getattr(self.panel,'_rendering',False):self.panel.duration_changed(self.duration)
        self.seek(position)
        self.set_playing(autoplay)

    def set_playing(self, playing):
        self.playing = playing
        self.origin = time.monotonic() - self.position / 1000
        if playing:
            self.timer.start()
        else:
            self.timer.stop()
        if not getattr(self.panel,'_rendering',False):self.panel.set_playing_controls(playing)

    def tick(self):
        self.position = int((time.monotonic() - self.origin) * 1000) % self.duration
        self.present()

    def seek(self, position):
        self.position = max(0, min(int(position), self.duration - 1))
        self.origin = time.monotonic() - self.position / 1000
        self.present()

    def present(self):
        frame = self.position * self.fps / 1000
        low = min(self.count - 1, max(0, bisect.bisect_right(self.times, frame) - 1))
        high = min(low + 1, self.count - 1)
        size = self.width * self.height * 3

        def sample(index):
            # Copy one small sample so a subsequent sampling update can
            # replace and unmap the bank without invalidating the image.
            pixels = self.data[index * size:(index + 1) * size]
            return QImage(pixels, self.width, self.height, self.width * 3,
                          QImage.Format.Format_RGB888).copy()

        image = sample(low)
        if high != low:
            painter = QPainter(image)
            painter.setOpacity((frame - self.times[low]) / (self.times[high] - self.times[low]))
            painter.drawImage(0, 0, sample(high))
            painter.end()
        # Render the raw image directly. No media decoder, graphics-context
        # readback, or QMediaPlayer source transition participates in playback.
        self.panel.current_frame = image.copy()
        self.panel._latent_pixmap = QPixmap.fromImage(image)
        self.panel.fit_latent_image()
        if self.panel.fullscreen_window.isVisible():
            self.panel.fullscreen_window.show_still(image)
        if not getattr(self.panel,'_rendering',False):self.panel.position_changed(self.position)
        self.frame_presented.emit(image)
