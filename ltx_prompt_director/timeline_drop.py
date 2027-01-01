"""Horizontal insertion targets for the authored segment track."""
from pathlib import Path

from PySide6.QtCore import Qt, QEvent, QMimeData, QTimer, Signal
from PySide6.QtGui import QDrag, QImage, QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QListWidget

from .blend_timing import FPS
from .media import TIMELINE_VIDEO_SUFFIXES

SEGMENT = 'application/x-director-timeline-segment'
IMAGES = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.tif', '.tiff'}


class TimelineDropList(QListWidget):
    files_dropped = Signal(list, int, object, object)
    files_replaced = Signal(list, int)
    projects_dropped = Signal(list)
    project_groups_dropped = Signal(list, int)
    segment_moved = Signal(str, int, int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragDropMode(QListWidget.DragDrop)
        self.setDropIndicatorShown(False)
        self._pressed_id = self._moving_id = None
        self._hover = None
        self._scroll_edge = QTimer(self)
        self._scroll_edge.setInterval(35)
        self._scroll_edge.timeout.connect(self._scroll_drop)
        # Item widgets cover the viewport's paintEvent. Keep the slot above them.
        self.slot = QLabel(self.viewport())
        self.slot.setAlignment(Qt.AlignCenter)
        self.slot.setStyleSheet('QLabel {background:rgba(20,59,75,205);color:#e2faff;'
                                'border:2px dashed #72dce2;border-radius:6px;font-weight:600}')
        self.line = QFrame(self.viewport())
        self.line.setStyleSheet('background:#72dce2;border:0')
        for control in (self.slot, self.line):
            control.setAttribute(Qt.WA_TransparentForMouseEvents)
            control.hide()

    def startDrag(self, actions):
        # Group selection is for group commands. A card drag owns just the pressed ID.
        item = self.currentItem()
        if not item or item.data(Qt.UserRole) != self._pressed_id or not item.flags() & Qt.ItemIsDragEnabled:
            return
        self._moving_id = self._pressed_id
        mime = QMimeData()
        mime.setData(SEGMENT, self._moving_id.encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        card = self.itemWidget(item)
        if card:
            visible = card.rect().intersected(self.viewport().rect().translated(-card.pos()))
            drag.setPixmap(card.grab(visible).scaled(120, 62, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        try:
            drag.exec(Qt.MoveAction)
        finally:
            self._moving_id = None
            self._clear_drop_state()
            drag.deleteLater()

    @staticmethod
    def _media_paths(event):
        return [url.toLocalFile() for url in event.mimeData().urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in IMAGES | TIMELINE_VIDEO_SUFFIXES]

    @staticmethod
    def _project_paths(event):
        return [url.toLocalFile() for url in event.mimeData().urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in ('.ltxd', '.json')]

    def drop_target(self, point):
        """Return the boundary and the card owning it, even where two groups meet."""
        if not self.count():
            return 0, None
        item = self.itemAt(point)
        if item is None:
            # Padding and gaps belong to the nearest card, not necessarily the tail.
            item = min((self.item(i) for i in range(self.count())),
                       key=lambda it: self._distance(it, point.x()))
        rect = self.visualItemRect(item)
        after = point.x() >= rect.x() + rect.width() / 2
        return self.row(item) + int(after), item

    def _distance(self, item, x):
        rect = self.visualItemRect(item)
        return max(rect.left() - x, x - rect.right(), 0)

    def split_target(self, point, item):
        """Use one frame calculation for both the preview and the committed cut."""
        if not item or item.data(Qt.UserRole) == self._moving_id:
            return None
        rect = self.visualItemRect(item)
        local = point.x() - rect.left()
        snap = min(24, max(6, round(rect.width() * .2)))
        if not rect.contains(point) or min(local, rect.width()-local) <= snap:
            return None
        card = self.itemWidget(item)
        if not card:
            return None
        frames = card.segment.duration * FPS
        frame = round(frames * local / rect.width())
        if frame < 1 or frames - frame < .99998:
            return None
        return frame, rect.left() + round(rect.width() * frame / frames)

    def show_slot(self, index, label, *, after=False, replacement=None, marker=None):
        viewport = self.viewport()
        width, height = viewport.width(), viewport.height()
        if replacement is not None:
            self.slot.setGeometry(self.visualItemRect(replacement).adjusted(2, 2, -2, -2))
            self.line.hide()
        else:
            x = max(0, min(width-4, self.drop_indicator_x(index) if marker is None else marker))
            size = min(width, max(92, self.slot.fontMetrics().horizontalAdvance(label)+26))
            left = max(0, min(width-size, x-size if after else x))
            self.slot.setGeometry(left, 4, size, max(1, height-8))
            self.line.setGeometry(max(0, x-2), 1, 4, max(1, height-2))
            self.line.show()
        self.slot.setText(label)
        self.slot.show()
        self.slot.raise_()
        self.line.raise_()

    def _show_target(self, point, mode):
        if mode == 'project':
            self.show_slot(self.project_insertion_index(point), '＋ Group')
            return
        index, item = self.drop_target(point)
        if item and not item.flags() & Qt.ItemIsDragEnabled:
            self.slot.hide()
            self.line.hide()
            return
        replace = mode == 'replace' and self.itemAt(point) is not None
        title = 'Replace' if replace else 'Move' if mode == 'move' else '＋ Insert'
        number = item.data(Qt.UserRole + 2) if item else None
        split = self.split_target(point, item) if mode in ('move', 'insert') else None
        if split:
            frame, x = split
            label = f'Split at {frame}f'
            self.show_slot(index, label, after=x > self.viewport().width()/2, marker=x)
            return
        if number:
            title += f' · Group {number}'
        self.show_slot(index, title, after=item is not None and index > self.row(item),
                       replacement=item if replace else None)

    def _scroll_drop(self):
        if self._hover is None:
            return
        point, mode = self._hover
        bar = self.horizontalScrollBar()
        step = -18 if point.x() < 28 else 18
        old = bar.value()
        bar.setValue(old + step)
        if old == bar.value():
            self._scroll_edge.stop()
        else:
            self._show_target(point, mode)

    def _mode(self, event):
        mime = event.mimeData()
        if mime.hasFormat(SEGMENT):
            if event.source() is self and self._moving_id and bytes(mime.data(SEGMENT)) == self._moving_id.encode():
                return 'move'
            return None
        projects = self._project_paths(event)
        if projects:
            return 'project' if self.count() and all(p.lower().endswith('.ltxd') for p in projects) else 'open'
        paths = self._media_paths(event)
        if paths or mime.hasImage():
            if event.modifiers() & Qt.ControlModifier:
                return 'replace'
            return 'insert' if all(Path(p).suffix.lower() in IMAGES for p in paths) else 'media'

    @staticmethod
    def _accept(event, mode):
        if mode == 'move':
            event.setDropAction(Qt.MoveAction)
        elif event.possibleActions() & Qt.CopyAction:
            event.setDropAction(Qt.CopyAction)
        else:
            event.acceptProposedAction()
            return
        event.accept()

    def dragEnterEvent(self, event):
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event):
        mode = self._mode(event)
        if not mode:
            self._clear_drop_state()
            event.ignore()
            return
        point = event.position().toPoint()
        if mode != 'open':
            self._hover = point, mode
            self._show_target(point, mode)
            if self.slot.isHidden() and event.type() == QEvent.Type.DragMove:
                self._clear_drop_state()
                event.ignore()
                return
            if point.x() < 28 or point.x() > self.viewport().width() - 28:
                if not self._scroll_edge.isActive():
                    self._scroll_edge.start()
            else:
                self._scroll_edge.stop()
        self._accept(event, mode)

    def _clear_drop_state(self):
        self._scroll_edge.stop()
        self._hover = None
        self.slot.hide()
        self.line.hide()

    def dragLeaveEvent(self, event):
        self._clear_drop_state()
        event.accept()

    def dropEvent(self, event):
        mode = self._mode(event)
        self._clear_drop_state()
        if not mode:
            event.ignore()
            return
        point = event.position().toPoint()
        if mode == 'project':
            self.project_groups_dropped.emit(self._project_paths(event), self.project_insertion_index(point))
        elif mode == 'open':
            self.projects_dropped.emit(self._project_paths(event))
        else:
            index, item = self.drop_target(point)
            if item and not item.flags() & Qt.ItemIsDragEnabled:
                event.ignore()
                return
            group = item.data(Qt.UserRole + 1) if item else None
            if mode == 'move':
                if group is None:
                    event.ignore()
                    return
                split = self.split_target(point, item)
                self.segment_moved.emit(self._moving_id, self.row(item) if split else index, group,
                                        (item.data(Qt.UserRole), split[0]) if split else None)
            else:
                paths = self._media_paths(event)
                if not paths:
                    image = event.mimeData().imageData()
                    if isinstance(image, QPixmap):
                        image = image.toImage()
                    if not isinstance(image, QImage) or image.isNull():
                        event.ignore()
                        return
                    paths = [QImage(image)]
                if mode == 'replace' and self.itemAt(point) is not None:
                    self.files_replaced.emit(paths, self.row(item))
                else:
                    split = self.split_target(point, item) if mode == 'insert' else None
                    self.files_dropped.emit(paths, self.row(item) if split else index, group,
                                            (item.data(Qt.UserRole), split[0]) if split else None)
        self._accept(event, mode)
