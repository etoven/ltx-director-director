"""Status-bar activity across Director's background workers."""

from collections import deque
from dataclasses import dataclass
from itertools import count

from PySide6.QtCore import QPoint, QRectF, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QHeaderView, QHBoxLayout, QLabel, QPushButton, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .render_queue import ACTIVE_STATES

JOB_LABELS = {
    "_write_library_archive": ("Projects", "Save project"),
    "_persist_library_archive": ("Projects", "Save project details"),
    "_duplicate_library_project_files": ("Projects", "Duplicate project"),
    "read_project": ("Projects", "Open project"),
    "read_project_groups": ("Import", "Import project groups"),
    "import_library_archives": ("Import", "Import project archives"),
    "_prepare_media_batch": ("Import", "Import timeline media"),
    "import_shots": ("Import", "Import shots"),
    "prepare_audio": ("Import", "Import audio"),
    "prepare_ltx_audio": ("Import", "Import timeline audio"),
    "import_reference": ("Import", "Import reference media"),
    "store_project_media": ("Media", "Store project media"),
    "store_project_media_stream": ("Media", "Store project media"),
    "prepare_effect_media": ("Media", "Prepare Effects Library previews"),
    "combine_projects": ("Projects", "Group projects"),
    "export_setup": ("Backup", "Export complete setup"),
    "stage_import": ("Backup", "Prepare setup restore"),
    "stage_reset": ("Settings", "Prepare settings reset"),
    "disk_usage": ("Storage", "Measure cache usage"),
    "clear_cache": ("Storage", "Clear unused cache"),
    "scan_models": ("Models", "Scan local models"),
    "discover_local_models": ("Models", "Discover local models"),
    "model_file_states": ("Models", "Check model files"),
    "setup_audio": ("Models", "Set up audio model"),
    "run_request": ("Models", "Run local model"),
}
SYSTEM_JOBS = {
    "load_queue_with_receipts", "write_snapshot", "save_receipt", "resolve_preview", "read_latent_preview_image",
}


@dataclass
class Task:
    domain: str
    title: str
    state: str = "Queued"
    percent: float | None = None
    detail: str = ""

    def progress_text(self):
        if self.percent is not None and self.state in {"Running", "Rendering"}:
            return f"{self.percent:.0f}%"
        return self.state


class TaskActivity(QToolButton):
    def __init__(self, queue, parent):
        super().__init__(parent)
        self.setObjectName("taskActivity")
        self.setAccessibleName("Background tasks")
        self.setAutoRaise(True)
        self.setIconSize(QSize(17, 17))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.queue = queue
        self.ids = count(1)
        self.tasks = {}
        self.recent = deque(maxlen=12)
        self.settings = QSettings()
        self.swept_render_ids = set(self.settings.value("background_tasks/swept_render_ids", [], type=list))
        self.phase = 0
        self.animation = QTimer(self, interval=55)
        self.animation.timeout.connect(self.advance_icon)
        self.refresh_timer = QTimer(self, singleShot=True, interval=80)
        self.refresh_timer.timeout.connect(self.refresh)
        self.popup = QFrame(self, Qt.WindowType.Popup)
        self.popup.setObjectName("backgroundTasksPopup")
        self.popup.setAccessibleName("Background tasks")
        layout = QVBoxLayout(self.popup)
        header = QHBoxLayout()
        header.addWidget(QLabel("Background tasks"))
        header.addStretch()
        self.sweep_button = QPushButton("Sweep")
        self.sweep_button.setToolTip("Clear completed, failed and cancelled tasks from this window")
        self.sweep_button.clicked.connect(self.sweep)
        header.addWidget(self.sweep_button)
        layout.addLayout(header)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Task", "Progress", "Stage"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(2, 145)
        layout.addWidget(self.tree)
        self.empty = QLabel("No background tasks")
        layout.addWidget(self.empty)
        self.clicked.connect(self.toggle_popup)
        queue.changed.connect(self.schedule_refresh)
        self.refresh()

    def begin(self, domain, title):
        identifier = next(self.ids)
        self.tasks[identifier] = Task(domain, title)
        self.schedule_refresh()
        return identifier

    def update_task(self, identifier, event):
        task = self.tasks.get(identifier)
        if task is None or event.get("kind") not in {"started", "progress"}:
            return
        task.state = "Running"
        percent = event.get("percent")
        if isinstance(percent, (int, float)):
            task.percent = max(0, min(100, percent))
        task.detail = str(event.get("message") or event.get("stage") or "")
        self.schedule_refresh()

    def finish(self, identifier, state="Complete"):
        task = self.tasks.pop(identifier, None)
        if task:
            task.state = state
            task.detail = ""
            self.recent.appendleft(task)
            self.schedule_refresh()

    def sweep(self):
        self.recent.clear()
        self.swept_render_ids = {job.id for job in self.queue.jobs if job.state not in ACTIVE_STATES}
        self.settings.setValue("background_tasks/swept_render_ids", sorted(self.swept_render_ids))
        self.refresh()

    def schedule_refresh(self):
        if not self.refresh_timer.isActive():
            self.refresh_timer.start()

    def refresh(self):
        active = list(self.tasks.values())
        recent = list(self.recent)
        for job in reversed(self.queue.jobs):
            task = Task("Render", job.title, job.state, job.percent, job.message if job.state in ACTIVE_STATES else "")
            if job.state in ACTIVE_STATES:
                active.append(task)
            elif len(recent) < 12 and job.id not in self.swept_render_ids:
                recent.append(task)
        self.sweep_button.setEnabled(bool(recent))
        if active:
            current = next((task for task in active if task.domain in {"Export", "Backup"} and task.state == "Running"),
                           next((task for task in active if task.state in {"Running", "Rendering"}), active[0]))
            more = f" (+{len(active) - 1})" if len(active) > 1 else ""
            self.setText(self.fontMetrics().elidedText(current.title, Qt.TextElideMode.ElideRight, 150)
                         + " · " + current.progress_text() + more)
        else:
            self.setText("")
        self.setToolTip(f"Background tasks ({len(active)} active)")
        if active and not self.animation.isActive():
            self.animation.start()
        elif not active:
            self.animation.stop()
            self.phase = 0
        self.advance_icon()
        if not self.popup.isVisible():
            return
        position = self.tree.verticalScrollBar().value()
        self.tree.clear()
        for task in active + recent:
            title = f"{task.domain} · {task.title}"
            item = QTreeWidgetItem([title, task.progress_text(), task.detail])
            item.setToolTip(0, title)
            item.setToolTip(2, task.detail)
            self.tree.addTopLevelItem(item)
        self.tree.verticalScrollBar().setValue(position)
        self.tree.setVisible(bool(active or recent))
        self.empty.setVisible(not (active or recent))

    def advance_icon(self):
        busy = self.animation.isActive()
        if busy:
            self.phase = (self.phase + 20) % 360
        icon = QPixmap(20, 20)
        icon.fill(Qt.GlobalColor.transparent)
        painter = QPainter(icon)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self.palette().buttonText().color(), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        ring = QRectF(3, 3, 14, 14)
        if busy:
            painter.drawArc(ring, self.phase * 16, 245 * 16)
        else:
            painter.drawEllipse(ring)
            painter.drawLine(QPoint(7, 10), QPoint(9, 12))
            painter.drawLine(QPoint(9, 12), QPoint(13, 8))
        painter.end()
        self.setIcon(QIcon(icon))

    def toggle_popup(self):
        if self.popup.isVisible():
            self.popup.hide()
            return
        anchor = self.mapToGlobal(QPoint(self.width(), 0))
        available = self.screen().availableGeometry()
        self.popup.resize(min(520, available.width()), min(310, available.height()))
        self.popup.move(max(available.left(), anchor.x() - self.popup.width()),
                        max(available.top(), anchor.y() - self.popup.height()))
        self.popup.show()
        self.refresh()
