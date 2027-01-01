"""Interactive hover card for a MiniMax picture reference."""
from .director_controls import ActionButton
import base64
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QRectF, QSize, Qt, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QImageReader, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QSlider, QTextBrowser, QVBoxLayout, QWidget,
)

from .motion import Motion
from .subject_tooltips import ReferenceTip, subject_attributes


def read_image(path, encoded, scaled=False):
    if encoded:
        data = QByteArray(base64.b64decode(encoded.partition(',')[2]))
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        reader = QImageReader(buffer)
    else:
        reader = QImageReader(path)
    reader.setAutoTransform(True)
    kind, size = bytes(reader.format()).decode('ascii').upper(), reader.size()
    if scaled and size.isValid():
        reader.setScaledSize(size.scaled(QSize(440, 256), Qt.AspectRatioMode.KeepAspectRatio)
                             if size.width() > 440 or size.height() > 256 else size)
    return kind, size, reader.read()


def local_image(path, encoded, directory, name):
    if path and Path(path).is_file():
        return path
    header, _, payload = encoded.partition(',')
    suffix = header.removeprefix('data:image/').split(';', 1)[0]
    suffix = {'jpeg': '.jpg', 'png': '.png', 'webp': '.webp', 'bmp': '.bmp',
              'tiff': '.tiff', 'gif': '.gif', 'avif': '.avif'}.get(suffix, '.img')
    destination = Path(directory) / (Path(name).stem + suffix)
    destination.write_bytes(base64.b64decode(payload))
    return str(destination)


def video_preview(path):
    import av

    with av.open(path) as source:
        stream = source.streams.video[0]
        info = [Path(path).suffix[1:].upper(), f'{stream.width} × {stream.height}']
        if stream.average_rate:
            info.append(f'{float(stream.average_rate):g} fps')
        info.append(f'{Path(path).stat().st_size / 1048576:.1f} MB')
        frame = next(source.decode(stream), None)
        if frame is None:
            return ' · '.join(info), QImage(), round(float(source.duration or 0) / 1000)
        scale = min(1, 650 / frame.width, 350 / frame.height)
        pixels = frame.reformat(width=max(1, int(frame.width * scale)),
                                height=max(1, int(frame.height * scale)), format='rgb24')
        plane = pixels.planes[0]
        image = QImage(bytes(plane), pixels.width, pixels.height, plane.line_size, QImage.Format.Format_RGB888)
        return ' · '.join(info), image.copy(), round(float(source.duration or 0) / 1000)


def audio_peaks(path):
    import av
    from .media import waveform_peaks

    with av.open(path) as source:
        stream = source.streams.audio[0]
        converter = av.AudioResampler(format='s16', layout='mono', rate=4000)
        raw = bytearray()
        limit = 120 * 4000 * 2
        for frame in source.decode(stream):
            for sample in converter.resample(frame):
                raw.extend(bytes(sample.planes[0])[:sample.samples * 2])
            if len(raw) >= limit:
                break
        peaks = waveform_peaks(bytes(raw[:limit]), 2, 1, count=92) if raw else []
        duration = round(float(source.duration or 0) / 1000) or round(min(len(raw), limit) / 8)
        return peaks, duration


class ReferenceBadge(QLabel):
    kind = ''
    accent = QColor('#ffffff')

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(11, self.height() / 2 - 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.accent)
        if self.kind == 'subject':
            painter.drawEllipse(QRectF(5, 0, 7, 7))
            painter.drawRoundedRect(QRectF(1, 9, 15, 7), 4, 4)
        elif self.kind == 'vocal':
            for index, height in enumerate((6, 12, 17, 11, 5)):
                painter.drawRoundedRect(QRectF(index * 3.5, (16 - height) / 2, 2, height), 1, 1)
        elif self.kind == 'video':
            painter.drawRoundedRect(QRectF(0, 3, 11, 11), 2, 2)
            lens = QPainterPath()
            lens.moveTo(11, 8)
            lens.lineTo(17, 3)
            lens.lineTo(17, 14)
            painter.drawPath(lens)
        else:
            painter.setPen(self.accent)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(0, 1, 16, 14), 2, 2)
            painter.drawEllipse(QRectF(3, 4, 3, 3))
            painter.drawLine(2, 13, 9, 7)
            painter.drawLine(9, 7, 15, 13)


class ReferenceArtwork(QFrame):
    def __init__(self):
        super().__init__()
        self.art = QPixmap()
        self.tint = QColor()

    def set_art(self, path, tint):
        self.art = QPixmap(str(path))
        self.tint = QColor(tint)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        region = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(region, 13, 13)
        clip.addRect(QRectF(0, 13, region.width(), max(0, region.height() - 13)))
        clip.setFillRule(Qt.FillRule.WindingFill)
        painter.setClipPath(clip)
        painter.drawPixmap(region, self.art, QRectF(self.art.rect()))
        glow = QLinearGradient(region.topLeft(), region.topRight())
        self.tint.setAlpha(210)
        glow.setColorAt(0, self.tint)
        glow.setColorAt(.5, QColor(25, 27, 35, 100))
        glow.setColorAt(1, QColor(20, 23, 30, 0))
        painter.fillRect(region, glow)


class ReferencePreview(QPushButton):
    def __init__(self):
        super().__init__()
        self.art = QPixmap()
        self.video = False
        self.duration = ''
        self.fade = Motion(self, 150)
        self.fade.value_changed.connect(lambda _value: self.update())
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_art(self, pixmap=None):
        self.art = pixmap if pixmap is not None else QPixmap()
        self.setIcon(QIcon(self.art))
        if self.art.isNull():
            self.fade.stop()
        else:
            self.fade.start()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        region = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        clip = QPainterPath()
        clip.addRoundedRect(region, 12, 12)
        painter.setClipPath(clip)
        painter.fillRect(region, QColor('#222935'))
        if not self.art.isNull():
            size = self.art.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            target = QRectF(0, 0, size.width(), size.height())
            target.moveCenter(region.center())
            painter.setOpacity(self.fade.value if self.fade.running else 1)
            painter.drawPixmap(target, self.art, QRectF(self.art.rect()))
            painter.setOpacity(1)
        painter.setOpacity(1)
        if self.video:
            circle = QRectF(0, 0, 56, 56)
            circle.moveCenter(region.center())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(155, 166, 178, 185 if self.underMouse() else 142))
            painter.drawEllipse(circle)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, '▶')
            if self.duration:
                badge = QRectF(region.right() - 62, region.top() + 10, 50, 22)
                painter.setBrush(QColor(12, 18, 24, 220))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(badge, 6, 6)
                painter.setPen(QColor('#f2f5fa'))
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, self.duration)
        elif self.art.isNull():
            painter.setPen(QColor('#b9c1ce'))
            painter.drawText(region, Qt.AlignmentFlag.AlignCenter, self.text())
        painter.setPen(QColor('#8293aa' if self.underMouse() else '#495363'))
        painter.drawPath(clip)


class ReferenceWaveform(QSlider):
    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.peaks = []
        self.setFixedHeight(27)
        self.setAccessibleName('Seek audio sample')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = self.height() / 2
        width = max(1, self.width() - 11)
        progress = self.value() / max(1, self.maximum())
        track = QRectF(5, center - 1.25, width, 2.5)
        painter.fillRect(track, QColor('#4d5562'))
        played = QRectF(track)
        played.setWidth(width * progress)
        painter.fillRect(played, QColor('#d6d9df'))
        for index, peak in enumerate(self.peaks):
            fraction = index / len(self.peaks)
            x = 5 + round(fraction * width)
            height = max(1, round(peak * (center - 2)))
            painter.setPen(QColor('#d9dce1' if fraction <= progress else '#59616d'))
            painter.drawLine(x, round(center - height), x, round(center + height))
        if self.maximum():
            x = 5 + progress * width
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#ffffff'))
            painter.drawEllipse(QRectF(x - 5, center - 5, 10, 10))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self.move_thumb(event.position().x())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.move_thumb(event.position().x())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.isSliderDown() and event.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(False)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def move_thumb(self, x):
        self.setSliderPosition(round((x - 5) / max(1, self.width() - 11) * self.maximum()))


def clock_text(milliseconds):
    minutes, seconds = divmod(milliseconds // 1000, 60)
    return f'{minutes}:{seconds:02}'


class ImageReferenceLightbox(QDialog):
    def __init__(self, parent, name, screen):
        super().__init__(parent)
        self.setObjectName('catalogLightbox')
        self.setWindowTitle(name)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet('QDialog#catalogLightbox { background: #0b1014; } QLabel { color: #e9ecf3; }')
        self.original = QPixmap()
        layout = QVBoxLayout(self)
        tools = QHBoxLayout()
        caption = QLabel(name)
        caption.setTextFormat(Qt.TextFormat.PlainText)
        caption.setWordWrap(True)
        tools.addWidget(caption, 1)
        self.actual_size = ActionButton('Actual size')
        self.actual_size.setEnabled(False)
        self.actual_size.setCheckable(True)
        self.actual_size.toggled.connect(self.update_image)
        tools.addWidget(self.actual_size)
        close = ActionButton('Close')
        close.clicked.connect(self.close)
        tools.addWidget(close)
        layout.addLayout(tools)

        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet('QScrollArea, QScrollArea > QWidget > QWidget { background: #0b1014; }')
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image = QLabel('Loading image…')
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setWidget(self.image)
        layout.addWidget(self.scroll, 1)
        from .hotkey_bindings import shortcut
        self.actual_size.setShortcut(shortcut('actual'))
        self.resize(min(1050, int(screen.width() * .88)), min(790, int(screen.height() * .88)))

    def load_result(self, image):
        if image is None or image.isNull():
            self.image.setText('Image unavailable')
            self.image.adjustSize()
            return
        self.original = QPixmap.fromImage(image)
        self.actual_size.setEnabled(True)
        self.update_image()

    def update_image(self):
        if self.original.isNull():
            return
        size = self.scroll.maximumViewportSize()
        pixmap = self.original
        if not self.actual_size.isChecked() and (pixmap.width() > size.width() or pixmap.height() > size.height()):
            pixmap = pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.image.setPixmap(pixmap)
        self.image.resize(pixmap.size())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_image()


CARD_ACCENTS = {
    'subject': ('#38245c', '#bd99ff'),
    'video': ('#123e3d', '#72dfd1'),
    'vocal': ('#543414', '#ffc174'),
    'picture': ('#193657', '#a5d3ff'),
}


class ReferenceHoverCard(ReferenceTip):
    def __init__(self, parent, owner):
        super().__init__(parent)
        self.owner = owner
        self.token = None
        self.cache = None
        self.context = None
        self.external = None
        dismiss = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        dismiss.activated.connect(self.dismiss)
        self.kind = ''
        self.player = None
        self.edit_target = None
        self.setObjectName('pictureReferenceTip')
        self.setMaximumWidth(680)
        self.setStyleSheet("""
            QLabel#pictureReferenceTip { background: #181c23; border: 1px solid #525a66; border-radius: 10px; }
            QLabel { background: transparent; color: #eef1f6; border: 0; }
            QLabel[muted="true"] { color: #b3bac7; }
            QLabel[badge="true"] { background: #273b53; color: #aad0ff; border: 1px solid #455d7e;
                                   border-radius: 12px; padding: 4px 9px; font-weight: 600; }
            QPushButton { background: #2b3037; color: #edf1f8; border: 1px solid #505965;
                                       border-radius: 6px; padding: 5px 9px; }
            QPushButton:hover { background: #3d4856; }
            QPushButton:disabled { color: #8c95a2; }
            QFrame[separator="true"] { background: #424954; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)

        self.header = ReferenceArtwork()
        self.header.setObjectName('referenceHeader')
        header_layout = QVBoxLayout(self.header)
        header_layout.setContentsMargins(19, 19, 19, 19)
        header_layout.setSpacing(6)
        header = QHBoxLayout()
        self.badge = ReferenceBadge()
        self.badge.setTextFormat(Qt.TextFormat.PlainText)
        self.badge.setProperty('badge', True)
        self.source_label = QLabel()
        self.source_label.setStyleSheet('color: #b8bfcb; font-size: 13px; background: transparent;')
        self.source_button = QPushButton('⋯')
        self.source_button.setAccessibleName('Show reference details')
        self.source_button.clicked.connect(self.show_source)
        header.addWidget(self.badge)
        header.addStretch()
        header.addWidget(self.source_button)
        header_layout.addLayout(header)
        header_layout.addWidget(self.source_label)
        layout.addWidget(self.header)
        self.separator(layout)
        interior = QWidget()
        interior.setStyleSheet('QWidget { background: transparent; }')
        body = QVBoxLayout(interior)
        body.setContentsMargins(24, 24, 24, 24)
        body.setSpacing(10)
        body.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(interior)

        self.preview = ReferencePreview()
        self.preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview.setAccessibleName('View image full size')
        self.preview.clicked.connect(self.preview_action)
        self.stage = QWidget()
        self.stage.setFixedHeight(190)
        self.stage_grid = QGridLayout(self.stage)
        self.stage_grid.setContentsMargins(0, 0, 0, 0)
        self.stage_grid.addWidget(self.preview, 0, 0)
        body.addWidget(self.stage)
        self.video_output = QVideoWidget()
        self.stage_grid.addWidget(self.video_output, 0, 0)
        controls = QHBoxLayout()
        self.play = QPushButton('▶')
        self.play.setAccessibleName('Play or pause reference')
        self.play.clicked.connect(self.toggle_playback)
        self.position = QSlider(Qt.Orientation.Horizontal)
        self.position.setAccessibleName('Playback position')
        self.position.setRange(0, 0)
        self.position.sliderMoved.connect(self.seek)
        self.time = QLabel('0:00 / 0:00')
        controls.addWidget(self.play)

        self.playback = QFrame()
        self.playback.setObjectName('referencePlayback')
        self.playback.setStyleSheet('QFrame#referencePlayback { background: #222832; border: 1px solid #414959; border-radius: 10px; }')
        controls.setContentsMargins(9, 6, 10, 6)
        controls.setSpacing(9)
        self.transport_details = QGridLayout()
        self.transport_details.setVerticalSpacing(2)
        self.transport_details.setHorizontalSpacing(6)
        self.waveform = ReferenceWaveform()
        self.waveform.sliderMoved.connect(self.seek)
        self.transport_details.addWidget(self.time, 0, 1)
        self.transport_details.addWidget(self.position, 0, 0)
        self.transport_details.addWidget(self.waveform, 1, 0, 1, 2)
        self.transport_details.setColumnStretch(0, 1)
        controls.addLayout(self.transport_details, 1)
        self.playback.setLayout(controls)
        self.audio_panel = QWidget()
        self.audio_layout = QVBoxLayout(self.audio_panel)
        self.audio_layout.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.audio_panel)
        self.portrait = QLabel()
        identity_row = QHBoxLayout()
        identity_row.addWidget(self.portrait)
        self.filename = QLabel()
        self.filename.setTextFormat(Qt.TextFormat.PlainText)
        self.filename.setWordWrap(True)
        self.filename.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        font = self.filename.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.12)
        self.filename.setFont(font)
        identity_row.addWidget(self.filename, 1)
        body.addLayout(identity_row)
        self.metadata = QLabel()
        self.metadata.setStyleSheet('color: #aeb8c8;')
        self.metadata.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.role = QLabel()
        self.role.setProperty('muted', True)
        self.role.setWordWrap(True)
        self.role.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.role.setTextFormat(Qt.TextFormat.PlainText)
        self.definition = QTextBrowser()
        self.definition.setFrameShape(QFrame.Shape.NoFrame)
        self.definition.setStyleSheet('QTextBrowser { border: none; padding: 0; background: transparent; color: #eef1f6; }')
        self.definition.document().setDocumentMargin(0)
        self.definition.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.definition.setMaximumHeight(155)
        self.definition.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.definition.setOpenLinks(False)
        self.media_title = QLabel()
        self.media_title.setStyleSheet('color: #f3f5f8; font-weight: 650; font-size: 17px;')
        self.media_title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        body.insertWidget(2, self.media_title)
        for label in (self.metadata, self.role, self.definition):
            body.addWidget(label)
        self.attributes = QWidget()
        self.attributes.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        attribute_row = QHBoxLayout(self.attributes)
        attribute_row.setContentsMargins(0, 0, 0, 0)
        self.attribute_labels = [QLabel(), QLabel()]
        for label in self.attribute_labels:
            label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            label.setStyleSheet('color: #cbd1dc; background: #262c35; border: 1px solid #465060; '
                                'border-radius: 5px; padding: 3px 7px;')
            attribute_row.addWidget(label)
        attribute_row.addStretch()
        body.addWidget(self.attributes)
        self.separator(layout)

        footer = self.footer = QHBoxLayout()
        footer.setContentsMargins(19, 10, 19, 12)
        self.hint = QLabel('↖  Click to view full size')
        self.hint.setProperty('muted', True)
        self.copy = QPushButton('Copy name')
        self.copy.clicked.connect(self.copy_value)
        self.open_button = QPushButton('↗')
        self.open_button.setToolTip('Open image in system viewer')
        self.open_button.setAccessibleName('Open image in system viewer')
        self.open_button.clicked.connect(self.open_external)
        self.primary = QPushButton()
        self.primary.clicked.connect(self.primary_action)
        self.edit = QPushButton('Edit')
        self.edit.clicked.connect(self.edit_definition)
        footer.addWidget(self.hint)
        footer.addWidget(self.primary)
        footer.addStretch()
        footer.addWidget(self.edit)
        footer.setSpacing(7)
        footer.addWidget(self.open_button)
        footer.addWidget(self.copy)
        layout.addLayout(footer)
        button_style = (
            'QPushButton { background-color: #2b3037; color: #edf1f8; border: 1px solid #505965; '
            'border-radius: 6px; padding: 5px 9px; } '
            'QPushButton:hover { background-color: #3d4856; } '
            'QPushButton:disabled { color: #8c95a2; }'
        )
        for button in (self.source_button, self.play, self.primary, self.edit, self.copy, self.open_button):
            button.setStyleSheet(button_style)
            button.setAutoDefault(False)
        self.hint.setStyleSheet('color: #b3bac7;')
        self.source_button.setFixedWidth(32)
        for button in (self.primary, self.edit):
            button.setStyleSheet('QPushButton { color: #c3cbd7; background: transparent; border: 0; padding: 5px 2px; }'
                                 'QPushButton:hover { color: #ffffff; }')
        self.copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play.setFixedWidth(40)
        self.play.setStyleSheet('QPushButton { background: #404957; color: white; border: 0; border-radius: 18px; min-height: 36px; }'
                                'QPushButton:hover { background: #5b6777; }')
        self.position.setStyleSheet('QSlider::groove:horizontal { height: 3px; border-radius: 1px; background: #515a69; }'
                                     'QSlider::handle:horizontal { width: 10px; margin: -4px 0; border-radius: 5px; background: #edf1f6; }'
                                     'QSlider::sub-page:horizontal { background: #c9d2df; }')
        self.open_button.setFixedWidth(32)

    @staticmethod
    def separator(layout):
        line = QFrame()
        line.setProperty('separator', True)
        line.setFixedHeight(1)
        layout.addWidget(line)

    def current_context(self):
        return (self.owner.workspace_revision, self.owner.current_project_id,
                self.owner.project_type, self.owner._active_render_group)

    def prepare(self, editor, kind, tag, source):
        self.dismiss()
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.kind, self.tag = kind, tag
        self.context = self.current_context()
        self.edit_target = None
        self.edit.setText('Edit')
        self.path = self.encoded = self.definition_text = ''
        self.slot_label = ''
        fill, accent = CARD_ACCENTS[kind]
        art = Path(__file__).parent / 'assets' / f'reference-header-{kind}.jpg'
        self.header.set_art(art, fill)
        self.badge.setStyleSheet(f'QLabel {{ color: {accent}; background: {fill}; border-color: {accent}; }}')
        self.badge.setText(tag)
        self.badge.setContentsMargins(0, 0, 0, 0)
        self.badge.kind = kind
        self.badge.accent = QColor(accent)
        self.badge.setStyleSheet(self.badge.styleSheet() + 'QLabel { font-size: 14px; border-radius: 15px; padding: 5px 11px 5px 35px; }')
        self.source_label.setText(source)
        self.source_label.setVisible(bool(source))
        self.setFixedWidth(min(352, editor.screen().availableGeometry().width()))
        self.filename.clear()
        self.filename.setStyleSheet('color: #f3f5f8; font-weight: 600; font-size: 15px;')
        self.media_title.hide()
        self.filename.setVisible(True)
        self.metadata.clear()
        self.metadata.setVisible(kind != 'subject')
        self.role.clear()
        self.role.setWordWrap(True)
        self.role.hide()
        self.role.setStyleSheet('color: #b3bac7;')
        self.role.setMaximumWidth(16777215)
        self.stage.setVisible(kind in {'picture', 'video'})
        self.stage.setFixedHeight(174 if kind == 'picture' else 132)
        self.preview.video = kind == 'video'
        self.preview.duration = ''
        self.preview.setVisible(kind in {'picture', 'video'})
        self.audio_panel.setVisible(kind == 'vocal')
        if kind == 'video':
            self.stage_grid.addWidget(self.playback, 0, 0, Qt.AlignmentFlag.AlignBottom)
            self.playback.raise_()
        else:
            self.audio_layout.addWidget(self.playback)
        self.playback.hide()
        self.waveform.hide()
        self.waveform.peaks = []
        self.waveform.setRange(0, 0)
        self.pending_seek = None
        self.video_output.hide()
        self.portrait.hide()
        self.definition.hide()
        self.attributes.hide()
        self.hint.setVisible(kind == 'picture')
        self.primary.setVisible(kind != 'picture')
        self.edit.hide()
        self.copy.setText('Copy name' if kind == 'picture' else 'Copy tag')
        self.copy.setFlat(kind != 'picture')
        self.copy.setStyleSheet('QPushButton { color: #c3cbd7; background: transparent; border: none; padding: 5px 2px; }'
                                'QPushButton:hover { color: white; }' if kind != 'picture' else self.source_button.styleSheet())
        self.open_button.setVisible(kind in {'picture', 'video'})
        self.open_button.setText('Open video' if kind == 'video' else '↗')
        self.open_button.setFixedWidth(76 if kind == 'video' else 32)
        self.open_button.setStyleSheet(self.primary.styleSheet() if kind == 'video' else self.source_button.styleSheet())
        self.footer.addWidget(
            self.open_button if kind == 'picture' else self.copy)
        self.open_button.setToolTip('Open in system viewer')

    def show_definition(self, editor, anchor, kind, record, definition, portrait=None, edit=None):
        self.prepare(editor, kind, record.get('tag') or record.get('name', ''), 'Subject definition' if kind == 'subject' else 'Vocal source')
        self.edit_target = edit
        self.definition_text = definition.strip()
        self.filename.setText(record.get('display_name') or record.get('subject_name') or record.get('name', '').strip('<>'))
        self.source_button.setVisible(bool(definition or edit))
        self.primary.setText('↗  View full definition')
        self.primary.setVisible(bool(definition))
        self.edit.setVisible(edit is not None)
        excerpt = self.definition_text
        subject = record.get('subject_name') or self.tag
        if subject.lower().startswith('<subject '):
            if excerpt.lower().startswith(subject.lower()):
                excerpt = excerpt[len(subject):].lstrip(' :—–-')
            if portrait is None or portrait.isNull():
                portrait = self.placeholder_portrait(subject_attributes(excerpt))
        self.show_portrait(portrait)
        if excerpt.casefold().startswith(self.tag.casefold()):
            excerpt = excerpt[len(self.tag):].lstrip(' :—–-')
        self.set_definition(excerpt)
        if subject.lower().startswith('<subject '):
            attributes = subject_attributes(excerpt)
            for index, label in enumerate(self.attribute_labels):
                label.setText(attributes[index] if index < len(attributes) else '')
                label.setVisible(index < len(attributes))
            self.attributes.setVisible(bool(attributes))
        self.place(editor, anchor)

    def placeholder_portrait(self, attributes):
        avatar = QPixmap(144, 144)
        avatar.fill(Qt.GlobalColor.transparent)
        painter = QPainter(avatar)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#322b48'))
        painter.drawRoundedRect(QRectF(0, 0, 144, 144), 18, 18)
        painter.setBrush(QColor('#bca7e8'))
        painter.drawEllipse(QRectF(46, 25, 52, 56))
        painter.drawRoundedRect(QRectF(24, 88, 96, 38), 18, 18)
        symbol = '♀' if 'Female' in attributes else '♂' if 'Male' in attributes else ''
        if symbol:
            painter.setBrush(QColor('#211c33'))
            painter.drawEllipse(QRectF(91, 91, 50, 50))
            font = painter.font()
            font.setPixelSize(36)
            painter.setFont(font)
            painter.setPen(QColor('#eee8ff'))
            painter.drawText(QRectF(91, 91, 50, 50), Qt.AlignmentFlag.AlignCenter, symbol)
        painter.end()
        return avatar

    def show_portrait(self, pixmap):
        if pixmap is not None and not pixmap.isNull():
            self.portrait.setPixmap(pixmap.scaled(86, 86, Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation))
            self.portrait.show()

    def set_definition(self, text):
        self.definition.setPlainText(text)
        self.definition.document().setTextWidth(max(120, self.width() - 54))
        height = int(self.definition.document().size().height()) + 5
        self.definition.setFixedHeight(min(155, height))
        self.definition.setVisible(bool(text))

    def show_media(self, editor, anchor, kind, record, definition, segments, poster=None):
        slot = record.get('reference_slot')
        index = record.get('timeline_index')
        source = f'Video Reference · Reference {slot + 1}' if slot is not None else 'Timeline'
        if kind == 'vocal' and slot is not None:
            source = 'Audio Reference · Voice reference' if record.get('tag') else f'Audio Reference · Reference {slot + 1}'
        self.prepare(editor, kind, record.get('tag') or record['name'], source)
        self.path = record.get('path') or (segments[index].media_path if index is not None else '')
        self.filename.setText(Path(self.path).name if kind == 'vocal' and self.path
                              else record.get('source_name') or record['name'])
        if kind == 'vocal':
            self.media_title.setText('Speaker ' + record['tag'] if record.get('tag') else record['name'])
            self.media_title.show()
            self.filename.setStyleSheet('color: #e6eaf0;')
        else:
            self.filename.setStyleSheet('color: #f3f5f8; font-weight: 650;')
        self.metadata.setText(Path(self.path).suffix.removeprefix('.').upper())
        notes = record.get('description') or record.get('notes') or ''
        self.role.setText(notes)
        self.role.setVisible(bool(notes))
        self.definition_text = definition.strip()
        if kind == 'vocal' and record.get('tag'):
            from .subject_tooltips import AUDIO_VOICE
            lines = [match[0].strip() for match in AUDIO_VOICE.finditer(definition)]
            self.definition_text = '\n'.join(lines)
        self.set_definition(self.definition_text)
        self.source_button.setVisible(slot is not None or bool(definition))
        if kind == 'video':
            self.playback.setStyleSheet('QFrame#referencePlayback { background: rgba(10,15,20,170); border-radius: 7px; }')
            self.play.setFixedSize(24, 24)
            self.play.setStyleSheet('background: transparent; color: white; border: none; padding: 0;')
        else:
            self.playback.setStyleSheet('QFrame#referencePlayback { background: #22262e; border: 1px solid #404755; border-radius: 10px; }')
            self.play.setFixedSize(46, 46)
            self.play.setStyleSheet('background: #424854; color: white; border-radius: 23px; font-size: 17px; padding: 0;')
        self.playback.setFixedHeight(32 if kind == 'video' else 82)
        self.playback.setVisible(bool(self.path))
        self.play.setText('▶')
        self.position.setRange(0, 0)
        self.position.setVisible(kind == 'video')
        self.waveform.setVisible(kind == 'vocal')
        self.transport_details.addWidget(self.time, 0, 0 if kind == 'vocal' else 1,
                                         Qt.AlignmentFlag.AlignLeft if kind == 'vocal' else Qt.AlignmentFlag.AlignRight)
        self.time.setText('0:00 / 0:00')
        self.primary.setText('▶  Play preview' if kind == 'video' else '♫  Play audio sample')
        self.primary.setVisible(bool(self.path))
        self.open_button.setEnabled(bool(self.path))
        if kind == 'vocal':
            self.edit.setText('Voice settings')
            self.edit.setVisible(self.owner.voice_options_button.isEnabled())
            self.edit_target = self.owner.voice_options_button.showMenu
        self.place(editor, anchor)
        if kind == 'video' and self.path:
            self.preview.setVisible(True)
            self.preview.setEnabled(True)
            self.preview.setAccessibleName('Play video preview')
            self.preview.setText('▶  Play preview')
            self.preview.set_art()
            if poster is not None and not poster.isNull():
                self.preview.set_art(poster)
                self.preview.setIconSize(QSize(180, 145))
            self.place(editor, anchor)
        if self.path:
            self.load_media_preview()

    def load_media_preview(self):
        request = object()
        self.token = request
        kind = self.kind

        def finished(result):
            if self.token is not request or not self.isVisible() or self.context != self.current_context():
                return
            if kind == 'video':
                metadata, image, duration = result
                self.metadata.setText(metadata)
                self.preview.duration = clock_text(duration)
                self.position.setMaximum(duration)
                self.time.setText(f'0:00 / {clock_text(duration)}')
                if self.preview.isVisible() and not image.isNull():
                    pixmap = QPixmap.fromImage(image)
                    fitted = pixmap.scaled(self.width() - 82, 150, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)
                    self.preview.set_art(fitted)
                    self.preview.setIconSize(fitted.size())
                    self.preview.setText('')
            else:
                peaks, duration = result
                self.waveform.peaks = peaks
                self.waveform.setMaximum(duration)
                self.time.setText(f'0:00 / {clock_text(duration)}')
                self.waveform.update()

        task = video_preview if kind == 'video' else audio_peaks
        self.owner.start_disk_job(task, (self.path,), finished, lambda _error: None, activity=False)

    def prepare_player(self):
        if self.player is None:
            player = self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(player)
            player.setAudioOutput(self.audio)
            if self.kind == 'video':
                player.setVideoOutput(self.video_output)
            player.positionChanged.connect(self.refresh_playback)
            player.durationChanged.connect(self.refresh_playback)
            player.durationChanged.connect(self.restore_seek)
            player.playbackStateChanged.connect(self.refresh_playback)
            player.errorOccurred.connect(lambda _error, message: self.time.setText(message or 'Media unavailable'))
            player.setSource(QUrl.fromLocalFile(self.path))

    def preview_action(self):
        if self.kind == 'video':
            self.toggle_playback()
        else:
            self.full_size()

    def toggle_playback(self):
        if not self.path:
            return
        if self.kind == 'video' and self.preview.isVisible():
            self.preview.hide()
            self.video_output.show()
            self.playback.raise_()
            self.place(self.editor, self.anchor)
        self.prepare_player()
        if self.player.isPlaying():
            self.player.pause()
        else:
            self.player.play()

    def seek(self, value):
        self.prepare_player()
        if self.player.duration():
            self.player.setPosition(value)
        else:
            self.pending_seek = value

    def restore_seek(self, duration):
        if duration and self.pending_seek is not None and self.player:
            self.player.setPosition(min(duration, self.pending_seek))
            self.pending_seek = None

    def refresh_playback(self, *_):
        if not self.player:
            return
        duration = self.player.duration()
        position = self.player.position()
        slider = self.waveform if self.kind == 'vocal' else self.position
        if duration:
            slider.setMaximum(duration)
            if not slider.isSliderDown():
                slider.setValue(position)
            self.time.setText(f'{clock_text(position)} / {clock_text(duration)}')
        self.play.setText('Ⅱ' if self.player.isPlaying() else '▶')

    def copy_value(self):
        QApplication.clipboard().setText(self.filename.text() if self.kind == 'picture' else self.tag)

    def primary_action(self):
        if self.kind in {'video', 'vocal'} and self.path:
            self.toggle_playback()
        elif self.definition_text:
            self.view_definition()

    def edit_definition(self):
        if self.edit_target:
            self.dismiss()
            self.edit_target()

    def view_definition(self):
        if not self.definition_text:
            return
        dialog = QDialog(self.owner)
        dialog.setWindowTitle(self.tag)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 24, 24, 24)
        text = QTextBrowser()
        text.setPlainText(self.definition_text)
        layout.addWidget(text)
        close = ActionButton('Close')
        close.clicked.connect(dialog.close)
        layout.addWidget(close)
        dialog.resize(500, 320)
        self.dismiss()
        dialog.show()

    def show_picture(self, editor, anchor, record, segments, references):
        slot = record.get('reference_slot')
        if slot is None:
            segment = segments[record['timeline_index']]
            path, encoded = segment.media_path, ''
            location = 'Timeline'
            self.slot_label = f'Timeline entry {record["timeline_index"] + 1}'
            role = 'Used as a timeline frame'
        else:
            reference = references[slot]
            path, encoded = reference.get('path', ''), reference['image']
            location = 'Reference Media'
            self.slot_label = f'Reference {slot + 1}'
            role = 'Used as image reference'
        slot_label = self.slot_label
        self.prepare(editor, 'picture', record['name'], f'{location} · {slot_label}')
        self.slot_label = slot_label
        self.path, self.encoded = path, encoded
        self.role.setText(role)
        self.role.show()
        self.role.setStyleSheet('color: #bec7d6; padding: 4px 7px; background: #252c37; '
                                'border: 1px solid #434d5d; border-radius: 6px;')
        self.role.setWordWrap(False)
        self.role.setMaximumWidth(self.role.fontMetrics().horizontalAdvance(role) + 20)
        self.source_button.setVisible(slot is not None)
        self.filename.setText(record['source_name'])
        self.preview.setAccessibleName('View image full size')
        self.preview.setEnabled(bool(path or encoded))
        self.open_button.setEnabled(bool(path or encoded))
        media = (path, encoded)
        if self.cache and self.cache[0] == media:
            self.apply_preview(self.cache[1])
        else:
            self.preview.set_art()
            self.preview.setText('Loading preview…')
            self.metadata.setText(self.slot_label)
        self.place(editor, anchor)
        if self.cache and self.cache[0] == media:
            return
        request = object()
        self.token = request

        def finished(result):
            if self.token is request and self.isVisible() and self.context == self.current_context():
                self.cache = (media, result)
                self.apply_preview(result)

        self.owner.start_disk_job(read_image, (*media, True), finished,
                                  lambda _error: finished(('', QSize(), None)), activity=False)

    def apply_preview(self, result):
        kind, size, image = result
        metadata = [f'{kind} Image'] if kind else []
        if size.isValid():
            metadata.append(f'{size.width()} × {size.height()}')
        self.metadata.setText(' · '.join((*metadata, self.slot_label)))
        if image is None or image.isNull():
            self.preview.setText('Preview unavailable')
            self.preview.set_art()
            return
        fitted = QPixmap.fromImage(image).scaled(self.width() - 42, 180, Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation)
        self.preview.setText('')
        self.preview.set_art(fitted)
        self.preview.setIconSize(fitted.size())

    def place(self, editor, anchor):
        self.ensurePolished()
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.show()
        for child in self.findChildren(QWidget):
            if child.layout():
                child.layout().invalidate()
        self.layout().invalidate()
        self.layout().activate()
        height = self.layout().totalSizeHint().height()
        if self.layout().hasHeightForWidth():
            height = max(height, self.layout().totalHeightForWidth(self.width()))
        self.setFixedHeight(height)
        self.hide()
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, False)
        super().place(editor, anchor)

    def check_pointer(self):
        if self.context != self.current_context():
            self.dismiss()
        else:
            super().check_pointer()

    def dismiss(self):
        super().dismiss()
        self.token = None
        if self.player:
            player, self.player = self.player, None
            player.stop()
            player.setSource(QUrl())
            player.deleteLater()

    def show_source(self):
        if self.kind == 'subject' or not self.source_label.text():
            self.view_definition()
        elif self.source_label.text().startswith(('Reference Media', 'Audio Reference', 'Video Reference')):
            self.dismiss()
            self.owner.show_reference_images()
        else:
            self.view_definition()

    def full_size(self):
        context = self.context
        dialog = ImageReferenceLightbox(self.owner, self.filename.text(), self.editor.screen().availableGeometry())
        self.dismiss()
        dialog.show()

        def finished(result):
            from shiboken6 import isValid
            if not isValid(dialog):
                return
            if context != self.current_context():
                dialog.close()
                return
            dialog.load_result(result[2])

        self.owner.start_disk_job(read_image, (self.path, self.encoded), finished,
                                  lambda _error: finished(('', QSize(), None)), activity=False)

    def open_external(self):
        if self.kind == 'video':
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.path))
            return
        context = self.context
        if self.external is None:
            self.external = TemporaryDirectory(prefix='prompt-director-reference-')
        name = self.filename.text()
        media = self.path, self.encoded
        # Give each source its own pathname so opening a second image cannot overwrite the first.
        target = mkdtemp(dir=self.external.name)

        def finished(path):
            if self.context == context and context == self.current_context():
                QDesktopServices.openUrl(QUrl.fromLocalFile(path))

        self.owner.start_disk_job(local_image, (*media, target, name), finished,
                                  lambda _error: self.owner.statusBar().showMessage('Could not open image', 4000),
                                  activity=False)
