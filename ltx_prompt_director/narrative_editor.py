"""Narrative Markdown document and portable opening-picture control."""
import base64
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps
from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap, QTextCursor, QTextFrameFormat
from PySide6.QtWidgets import QPushButton

from .file_dialogs import choose_document_open
from .markdown_editor import MasterPromptEdit
from .media import media_mime_from_header


class NarrativeEdit(MasterPromptEdit):
    """The generated portion is a document frame, independent of heading text."""
    def outline_frame(self):
        frames = self.document().rootFrame().childFrames()
        return next(iter(frames), None)

    def parts(self):
        frame = self.outline_frame()
        if frame is None:
            return self.markdown(), ''
        def text_between(start, end):
            cursor = QTextCursor(self.document())
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            return cursor.selectedText().replace('\u2029', '\n').replace('\u2028', '\n')
        before = text_between(0, frame.firstPosition()-1)
        after = text_between(frame.lastPosition()+1, self.document().characterCount()-1)
        return before + ('\n' + after if after else ''), text_between(frame.firstPosition(), frame.lastPosition())

    def update_outline(self, text):
        frame = self.outline_frame()
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        if frame is None:
            cursor.movePosition(QTextCursor.MoveOperation.End)
            style = QTextFrameFormat()
            style.setTopMargin(10)
            frame = cursor.insertFrame(style)
        cursor.setPosition(frame.firstPosition())
        cursor.setPosition(frame.lastPosition(), QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(text)
        cursor.endEditBlock()


class OpeningPicture(QPushButton):
    loaded = Signal()
    error = Signal(str)
    extensions = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.serial = 0
        self.loading = False
        self.value = None
        self.setAcceptDrops(True)
        self.setAccessibleName('Opening reference picture')
        self.setToolTip('Drop a picture here or click to choose one.')
        self.setIconSize(QSize(76, 48))
        self.clicked.connect(self.choose)
        self.restore(None)

    def restore(self, value):
        self.serial += 1
        self.loading = False
        self.value = value
        self.setText(value['name'] if value else 'Drop opening picture…')
        pixmap = QPixmap()
        if value:
            pixmap.loadFromData(base64.b64decode(value['thumbnail']))
        self.setIcon(QIcon(pixmap))

    def choose(self):
        path = choose_document_open(self, 'Opening reference picture', '', 'Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if path:
            self.import_picture(Path(path))

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasImage() or any(url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in self.extensions for url in mime.urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        mime = event.mimeData()
        path = next((Path(url.toLocalFile()) for url in mime.urls() if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in self.extensions), None)
        image = mime.imageData() if path is None and mime.hasImage() else None
        if isinstance(image, QPixmap):
            image = image.toImage()
        if path or isinstance(image, QImage):
            self.import_picture(path or image)
            event.acceptProposedAction()

    def import_picture(self, source):
        self.import_source(source, read_picture, 'Loading picture…')

    def import_source(self, source, reader, label):
        self.serial += 1
        serial = self.serial
        self.loading = True
        self.setText(label)
        def ready(value):
            if serial == self.serial:
                self.restore(value)
                self.loaded.emit()
        def failed(message):
            if serial == self.serial:
                self.restore(self.value)
                self.error.emit(str(message))
        self.owner.start_disk_job(reader, (source,), ready, failed)


def read_picture(source):
    if isinstance(source, Path):
        name, data = source.name, source.read_bytes()
    else:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not source.save(buffer, 'PNG'):
            raise ValueError('Could not read the dropped picture.')
        name, data = 'Opening picture.png', bytes(buffer.data())
    with Image.open(BytesIO(data)) as image:
        if getattr(image, 'is_animated', False):
            raise ValueError('Choose a still picture for the opening frame.')
        preview = ImageOps.exif_transpose(image).convert('RGB')
        preview.thumbnail((152, 96))
        thumbnail = BytesIO()
        preview.save(thumbnail, 'PNG')
        mime = Image.MIME.get(image.format) or media_mime_from_header(data[:4096], Path(name).suffix)
    return dict(name=name, image='data:'+mime+';base64,'+base64.b64encode(data).decode(),
                thumbnail=base64.b64encode(thumbnail.getvalue()).decode())


class ScoreDrop(OpeningPicture):
    from .audio_tracks import AUDIO_SUFFIXES as extensions

    def __init__(self, owner):
        super().__init__(owner)
        self.setAccessibleName('Music score')
        self.setToolTip('Drop a score or click to choose music to guide the narrative pacing.')

    def restore(self, value):
        self.serial += 1
        self.loading = False
        self.value = value
        self.setText(value['name'] if value else 'Drop music score…')

    def choose(self):
        path = choose_document_open(self, 'Choose music score', '',
                                    'Audio (' + ' '.join('*'+s for s in sorted(self.extensions)) + ')')
        if path:
            self.load_score(Path(path))

    def dropped_path(self, event):
        return next((Path(url.toLocalFile()) for url in event.mimeData().urls()
                     if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in self.extensions), None)

    def dragEnterEvent(self, event):
        if self.dropped_path(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = self.dropped_path(event)
        if path:
            self.load_score(path)
            event.acceptProposedAction()

    def load_score(self, path):
        from .narrative_score import read_score
        self.import_source(path, read_score, 'Reading score…')
