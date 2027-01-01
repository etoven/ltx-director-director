"""Non-destructive source framing for timeline stills."""
from .menu_strings import MENU_TEXT
from copy import deepcopy
from math import gcd
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, QRectF, QSize, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QShortcut
from PySide6.QtWidgets import QHBoxLayout, QLabel

from .director_dialog import DirectorDialog
from .director_controls import DirectorComboBox
from .image_editor_design import icon
from .image_mask import EditorPreview
from .media import store_project_media, thumbnail_for_image
from .project_archive import clear_archived_source, materialize_source


def add_crop_action(menu, owner, segment):
    action = menu.addAction(icon(1), MENU_TEXT['segment_crop_image'])
    action.triggered.connect(lambda: CropDialog(owner, segment).open())
    return action


def load_original(segment):
    from PIL import Image, ImageOps
    path = segment.crop_original_path or materialize_source(segment)
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        size = image.size
        image.thumbnail((2048, 1536), Image.Resampling.LANCZOS)
        data = image.convert('RGBA').tobytes()
        preview = QImage(data, *image.size, QImage.Format.Format_RGBA8888).copy()
    return path, size, preview


def save_crop(path, size, box, directory, target):
    from PIL import Image, ImageOps
    original = store_project_media(path, directory / 'crop-originals')
    folder = directory / 'crops'
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / f'{uuid4().hex}.png'
    with Image.open(original) as source:
        image = ImageOps.exif_transpose(source)
        if image.size != size:
            raise ValueError('Source dimensions changed. Reopen Crop image.')
        cropped = image.crop(box)
        if cropped.mode not in ('RGB', 'RGBA', 'L', 'LA', 'I;16'):
            cropped = cropped.convert('RGBA')
        if cropped.size != target:
            cropped = cropped.resize(target, Image.Resampling.LANCZOS)
        cropped.save(output, 'PNG')
    return str(original), str(output), thumbnail_for_image(str(output))


def initial_rect(size, target, saved):
    w, h = size
    ratio = target[0] * h / (target[1] * w)
    if isinstance(saved, list) and len(saved) == 4 and all(isinstance(p, int) for p in saved):
        x, y, r, b = saved
        if 0 <= x < r <= w and 0 <= y < b <= h:
            if abs((r-x)*target[1] - (b-y)*target[0]) <= max(target):
                width = min((r-x)/w, ratio)
                height = width / ratio
                return QRectF(x/w, min(y/h, 1-height), width, height)
            # Retain the chosen center and relative zoom when the project changes shape.
            zoom = max((r-x)/w, (b-y)/h)
            width, height = zoom*min(1., ratio), zoom*min(1., 1/ratio)
            left = min(1-width, max(0., (x+r)/(2*w)-width/2))
            top = min(1-height, max(0., (y+b)/(2*h)-height/2))
            return QRectF(left, top, width, height)
    width, height = min(1., ratio), min(1., 1/ratio)
    return QRectF((1-width)/2, (1-height)/2, width, height)


def pixel_box(c, size):
    w, h = size
    x, y = min(w-1, round(c.x()*w)), min(h-1, round(c.y()*h))
    return [x, y, min(w, x+max(1, round(c.width()*w))),
            min(h, y+max(1, round(c.height()*h)))]


def replace_frame(segment, result, box):
    original = segment.image_original_path or segment.original_image()
    clear_archived_source(segment)
    segment.image_original_path = original
    segment.crop_original_path, segment.media_path, segment.preview_path = result
    segment.crop_box = box


def prepare_still(segment, target, directory):
    from PIL import Image
    path = materialize_source(segment)
    with Image.open(path) as image:
        if image.size == target and image.getexif().get(274, 1) == 1:
            return None
    original = segment.crop_original_path or path
    with Image.open(original) as image:
        size = image.size
        if image.getexif().get(274) in (5, 6, 7, 8):
            size = size[::-1]
    box = pixel_box(initial_rect(size, target, segment.crop_box), size)
    return save_crop(original, size, box, directory, target), box


class FramePreparation:
    """Coalesce changes, prepare visible stills first and reuse the lazy tile loader."""
    def __init__(self, owner):
        self.owner = owner
        self.timer = QTimer(owner)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.advance)
        self.pending = []
        self.running = False
        self.waiting = []
        self.errors = {}

    def schedule(self):
        owner = self.owner
        target = owner.conditioning_encoder_size()
        visible, later = [], []
        for index, segment in enumerate(owner.segments):
            if segment.kind != 'image' or not segment.media_path or owner.linked_group(segment.render_group):
                continue
            if owner.render_group_definition(segment.render_group).get('engine') != 'minimax_references':
                continue
            key = (segment.media_path, target)
            if getattr(segment, '_prepared_frame', None) == key:
                continue
            item = owner.timeline.item(index)
            on_screen = item and owner.timeline.viewport().rect().intersects(owner.timeline.visualItemRect(item))
            (visible if on_screen else later).append((segment, key, index))
        self.pending = (visible + later)[::-1]
        self.errors.clear()
        self.timer.start(120)

    def defer(self, operation, **kwargs):
        if self.running or self.pending:
            request = (self.owner.current_project_id, operation, kwargs)
            if request not in self.waiting:
                self.waiting.append(request)
            self.owner.statusBar().showMessage('Preparing timeline images before rendering…')
            return True
        group = kwargs.get('selected_group')
        for failed_group, message in self.errors.values():
            if group is None or group == failed_group:
                self.owner.statusBar().showMessage(message, 12000)
                return True
        return False

    def advance(self):
        owner = self.owner
        if self.running or owner._close_after_jobs:
            return
        if not self.pending:
            waiting, self.waiting = self.waiting, []
            for project, operation, kwargs in waiting:
                if owner.current_project_id == project:
                    operation(**kwargs)
            return
        segment, key, index = self.pending.pop()
        if (getattr(segment, '_prepared_frame', None) == key or segment.media_path != key[0]
                or index >= len(owner.segments) or owner.segments[index] is not segment):
            self.timer.start(0)
            return
        self.running = True
        project = owner.current_project_id
        def complete(change=None, error=None):
            self.running = False
            if (owner.current_project_id == project and index < len(owner.segments) and owner.segments[index] is segment
                    and key == (segment.media_path, owner.conditioning_encoder_size())
                    and segment.kind == 'image' and not owner.linked_group(segment.render_group)
                    and owner.render_group_definition(segment.render_group).get('engine') == 'minimax_references'):
                if error:
                    message = f'Cannot prepare {segment.name} · {error}'
                    self.errors[segment.id] = segment.render_group, message
                    owner.statusBar().showMessage(message, 12000)
                elif change:
                    install_frame(owner, segment, *change, index)
                else:
                    segment._prepared_frame = key
            if not self.timer.isActive():
                self.timer.start(0)
        owner.start_disk_job(prepare_still, (deepcopy(segment), key[1], owner.project_media_directory()),
                             complete, lambda message: complete(error=message), activity=False)


def install_frame(owner, segment, result, box, index):
    replace_frame(segment, result, box)
    target = owner.conditioning_encoder_size()
    segment._prepared_frame = (segment.media_path, target)
    segment._source_size = target
    owner.mark_dirty()
    item = owner.timeline.item(index)
    card = owner.timeline.itemWidget(item) if item else None
    if card and getattr(card, 'segment', None) is segment:
        card.source_resolution = target
        card.source_pixmap = type(card.source_pixmap)()
        card.update_resolution_badge(target)
        card.preview.restart_loading()
        owner._segment_previews.setdefault(segment.preview_path, []).append((item, card))
        owner.schedule_segment_previews()


class FramingPreview(EditorPreview):
    fit_padding = 16
    guides = (None, None)
    safe = (.05, .10)

    def paint_guides(self, p, box):
        super().paint_guides(p, box)
        for margin, color in zip(self.safe, ('#a5efce', '#ffdb95')):
            dx, dy = box.width()*margin, box.height()*margin
            p.setPen(QPen(QColor(color), 1, Qt.PenStyle.DashLine))
            p.drawRect(box.adjusted(dx, dy, -dx, -dy))

    @staticmethod
    def snap(position, extent, pixels):
        room = max(0., 1 - extent)
        if room < 1e-9:
            return 0., None
        anchor = min((0., .5, 1.), key=lambda a: abs(position - a*room))
        if abs(position - anchor*room)*pixels <= 8:
            return anchor*room, anchor
        return position, None

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.drag and self.drag[-1] == 'move':
            rect = self.image_rect()
            x, vertical = self.snap(self.crop.left(), self.crop.width(), rect.width())
            y, horizontal = self.snap(self.crop.top(), self.crop.height(), rect.height())
            self.crop.moveTo(x, y)
            self.guides = vertical, horizontal
            self.update()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.guides = None, None
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        vertical, horizontal = self.guides
        if vertical is None and horizontal is None:
            return
        rect = self.image_rect()
        p = QPainter(self)
        p.setPen(QPen(QColor('#ffca63'), 2, Qt.PenStyle.DashLine))
        if vertical is not None:
            x = round(rect.left() + vertical*rect.width())
            p.drawLine(x, round(rect.top()), x, round(rect.bottom()))
        if horizontal is not None:
            y = round(rect.top() + horizontal*rect.height())
            p.drawLine(round(rect.left()), y, round(rect.right()), y)
        p.end()


class CropDialog(DirectorDialog):
    preview_class = FramingPreview

    def __init__(self, owner, segment, *, title='Crop Image', subtitle=None, separate_status=False):
        super().__init__(owner, title, subtitle or segment.name, artwork=icon(1),
                         separate_status=separate_status, content_padding=24)
        self.owner, self.segment = owner, segment
        self.project = owner.current_project_id
        self.target = owner.conditioning_encoder_size()
        self.source = segment.media_path
        self.closed = False
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.finished.connect(self.disposed)
        self.setWindowTitle(title + ' · ' + (subtitle or segment.name))
        self.resize(QSize(1090, 740).boundedTo(owner.screen().availableGeometry().size() * .9))
        layout = self.body
        row = QHBoxLayout()
        row.setSpacing(12)
        layout.addLayout(row, 1)
        from .hotkey_bindings import shortcut
        rail = self.add_tool_rail(row, self.choose)
        self.preview = self.preview_class()
        row.addWidget(self.preview, 1)
        self.group = rail.group
        for name, tool, index, hint in (
            ('Select / Move', 'move', 0, 'Pan the image'),
            ('Crop', 'crop', 1, 'Drag inside to move or drag a handle to resize'),
            ('Zoom', 'zoom', 6, 'Click to zoom in or Alt-click to zoom out'),
        ):
            rail.add_tool(tool, name, icon(index), hint=hint, selected=tool == 'crop',
                          shortcut=shortcut('box' if tool == 'crop' else tool))
        options = QHBoxLayout()
        layout.addLayout(options)
        self.composition = DirectorComboBox()
        self.composition.addItem('Rule of thirds', (1/3, 2/3))
        self.composition.addItem('Center lines', (.5,))
        self.composition.addItem('Golden ratio', (.381966, .618034))
        self.composition.addItem('None', ())
        self.zones = DirectorComboBox()
        self.zones.addItem('Classic · 90% / 80%', (.05, .10))
        self.zones.addItem('EBU R95 · 93% / 90%', (.035, .05))
        self.zones.addItem('Off', ())
        for title, field in (('Composition', self.composition), ('Safe zones', self.zones)):
            field.setAccessibleName(title)
            caption = QLabel(title)
            caption.setBuddy(field)
            options.addWidget(caption)
            options.addWidget(field)
            field.currentIndexChanged.connect(self.update_guides)
        options.addStretch()
        self.legend = QLabel('<font color="#a5efce">Action</font>  ·  <font color="#ffdb95">Title</font>')
        self.legend.setStyleSheet("background:#20262e; padding:4px 8px; border-radius:4px")
        options.addWidget(self.legend)
        self.status = self.footer_status
        self.status.setText('Loading original…')
        self.fit = self.footer_button('Fit', self.preview.fit, icon=icon(15))
        self.reset = self.footer_button('Center crop', self.center)
        self.footer_button('Cancel', self.reject)
        self.apply = self.footer_button('Apply crop', self.commit, role='primary', icon=icon(1), default=True)
        QShortcut(shortcut('fit'), self, activated=self.preview.fit)
        self.editable(False)
        self.load_source()

    def load_source(self):
        self.owner.start_disk_job(load_original, (deepcopy(self.segment),), self.loaded, self.failed)

    def update_guides(self):
        self.preview.grid = self.composition.currentData()
        self.preview.safe = self.zones.currentData()
        self.legend.setVisible(bool(self.preview.safe))
        self.preview.update()

    def disposed(self, result):
        self.closed = True

    def choose(self, tool):
        self.preview.tool = tool
        self.preview.unsetCursor()
        self.preview.setFocus()

    def editable(self, enabled):
        for widget in (self.preview, self.fit, self.reset, self.apply, *self.group.buttons()):
            widget.setEnabled(enabled)

    def loaded(self, data):
        if self.closed:
            return
        self.path, size, self.preview.image = data
        self.preview.source_size = size
        self.preview.crop = initial_rect(size, self.target, self.segment.crop_box)
        self.preview.fit()
        w, h = self.target
        unit = gcd(w, h)
        self.status.setText(f'Original {size[0]} × {size[1]}   ·   Project {w//unit}:{h//unit} locked')
        self.editable(True)
        self.preview.setFocus()

    def center(self):
        self.preview.checkpoint()
        self.preview.crop = initial_rect(self.preview.source_size, self.target, None)
        self.preview.fit()

    def failed(self, error):
        if not self.closed:
            self.status.setText(str(error))
            self.editable(hasattr(self, 'path'))

    def commit(self):
        self.box = pixel_box(self.preview.crop, self.preview.source_size)
        self.editable(False)
        self.status.setText('Saving cropped image…')
        self.owner.start_disk_job(save_crop, (self.path, self.preview.source_size, self.box,
                                  self.owner.project_media_directory(), self.target), self.saved, self.failed)

    def saved(self, result):
        if self.closed:
            return
        owner, segment = self.owner, self.segment
        if (owner.current_project_id != self.project or owner.conditioning_encoder_size() != self.target
                or not any(item is segment for item in owner.segments)
                or segment.media_path != self.source or segment.kind != 'image'
                or owner.linked_group(segment.render_group)):
            self.status.setText('The timeline changed. Close and reopen Crop image.')
            return
        # Preserve a manual crop's original without marking automatic frame preparation as an edit.
        segment.image_original_path = segment.original_image() or result[0]
        install_frame(owner, segment, result, self.box, owner.segments.index(segment))
        self.accept()
