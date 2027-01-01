"""Status-bar activity across Director's background workers."""

from dataclasses import dataclass, field
from collections import Counter
from itertools import count
from time import monotonic
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QFrame, QHeaderView, QHBoxLayout, QLabel, QProgressBar, QToolButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .render_queue import ACTIVE_STATES
from .desktop_notifications import DesktopNotifications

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
    key: str = ""
    created: float = field(default_factory=monotonic)
    export_path: str = ""
    disk: bool = False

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
        self.export_notices = {}
        self.active_renders = set()
        self.render_results = Counter()
        self.tracking = set()
        self.hidden = set()
        self.dismissed_exports = set()
        self.desktop = DesktopNotifications(self)
        self.desktop.dismissed.connect(self.dismiss)
        self.desktop.activated.connect(self.open_from_desktop)
        self.desktop.report_requested.connect(self.open_organization_report)
        self.phase = 0
        self.animation = QTimer(self, interval=55)
        self.animation.timeout.connect(self.advance_icon)
        self.refresh_timer = QTimer(self, singleShot=True, interval=80)
        self.refresh_timer.timeout.connect(self.refresh)
        self.popup = QFrame(self, Qt.WindowType.Popup)
        self.popup.setObjectName("backgroundTasksPopup")
        self.popup.setAccessibleName("Background tasks")
        layout = QVBoxLayout(self.popup)
        layout.addWidget(QLabel("Background tasks"))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Task", "Progress", "Stage"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tree.setColumnWidth(2, 145)
        layout.addWidget(self.tree)
        self.organization = QToolButton()
        self.organization.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.organization.setCheckable(True)
        self.organization.setArrowType(Qt.RightArrow)
        self.organization.hide()
        layout.addWidget(self.organization)
        self.organization_detail = QLabel()
        self.organization_detail.setTextFormat(Qt.PlainText)
        self.organization_detail.setWordWrap(True)
        self.organization_detail.hide()
        layout.addWidget(self.organization_detail)
        self.organization_state = ''
        self.open_report = QToolButton()
        self.open_report.setText('Open organization report…')
        self.open_report.setToolTip('View the saved report, including paths of unassigned jobs')
        self.open_report.clicked.connect(self.open_organization_report)
        self.open_report.hide()
        layout.addWidget(self.open_report)
        self.organization.toggled.connect(self.expand_organization)
        self.empty = QLabel("No background tasks")
        layout.addWidget(self.empty)
        self.clicked.connect(self.toggle_popup)
        queue.changed.connect(self.sync_queue)
        self.sync_queue()
        self.refresh()

    def open_organization_report(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from .project_paths import library
        path = library() / 'RevisionMigration.json'
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.open_from_desktop()
            self.organization.setChecked(True)
            self.organization_detail.setText('Could not open the report. Find it at '+str(path))

    def expand_organization(self,checked):
        self.organization.setArrowType(Qt.DownArrow if checked else Qt.RightArrow)
        self.organization_detail.setVisible(checked)
        self.open_report.setVisible(checked)
        if self.popup.isVisible():
            self.popup.adjustSize()
            available = self.screen().availableGeometry()
            self.popup.move(max(available.x(), self.mapToGlobal(QPoint(self.width(),0)).x()-self.popup.width()),
                            max(available.y(), self.mapToGlobal(QPoint(0,0)).y()-self.popup.height()))

    def organization_report(self, stats):
        self.organization_state = stats['status']
        self.organization.setText('Project organization · '+stats['status'])
        lines = [f"Projects {stats['projects']} · Groups {stats['groups']} · Working files {stats['assets']}",
                 f"Jobs organized {stats['jobs']} · Incomplete {stats['incomplete']} · Outputs recovered {stats['recovered']}",
                 f"{stats['duplicates']} duplicates · {stats['reclaimed']/1048576:.1f} MiB removed",
                 f"{len(stats['deferred'])} deferred · {len(stats['unresolved'])} unresolved · {stats['review']} to review"]
        if stats.get('folderUpdates'):
            lines.append(f"Project folders updated {stats['folderUpdates']}")
        for entry in stats['unresolved'][:3]:
            lines.append(' · '.join(entry) if isinstance(entry,list) else str(entry))
        self.organization_detail.setText('\n'.join(lines))
        self.organization.show()
        self.schedule_refresh()

    def begin(self, domain, title, *, export_path="", disk=False):
        identifier = next(self.ids)
        self.tasks[identifier] = Task(domain, title, key=f'task:{identifier}', export_path=export_path, disk=disk)
        QTimer.singleShot(2000, self, self.schedule_refresh)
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
        elif "percent" in event:
            task.percent = None
        task.detail = str(event.get("message") or event.get("stage") or "")
        self.schedule_refresh()

    def finish(self, identifier, state="Complete", *, report=None):
        task = self.tasks.pop(identifier, None)
        if task:
            task.state = state
            task.detail = ""
            if report is not None and task.title == ORGANIZE_PROJECTS:
                self.tracking.discard(task.key)
                if report.get('unchanged'):
                    self.desktop.discard(task.key)
                elif task.key not in self.hidden:
                    summary = (f"{report['projects']} projects · {report['jobs']} jobs · "
                               f"{len(report['deferred'])} deferred · {len(report['unresolved'])} unresolved · "
                               f"{report['review']} to review")
                    self.desktop.publish(task.key, task.domain, task.title, state, None, summary, False, report=True)
                    self.desktop.flush()
            else:
                self.remember_result(task)
            self.hidden.discard(task.key)
            self.schedule_refresh()

    def remember_result(self, task):
        if task.key in self.hidden:
            return
        if task.domain in {'Export', 'Backup'} or task.key in self.tracking or task.state == 'Failed':
            self.tracking.discard(task.key)
            if task.export_path:
                self.export_notices[task.key] = task.export_path
            self.desktop.publish(task.key, task.domain, task.title, task.state, task.percent, '', False)

    def dismiss(self, key):
        self.desktop.discard(key)
        self.tracking.discard(key)
        active = next((job for job in self.tasks.values() if job.key == key), None)
        if key == "render:activity" or active:
            self.hidden.add(key)
        path = self.export_notices.pop(key, '')
        if active and active.export_path:
            path = active.export_path
            self.dismissed_exports.add(path)
        bar = self.parentWidget()
        if path and hasattr(bar, 'currentMessage'):
            if bar.currentMessage() in (f'Exported: {path}', f'Exporting {Path(path).name}…'):
                bar.clearMessage()

    def sync_queue(self):
        waiting = running = 0
        active_ids = set()
        current = None
        for job in self.queue.jobs:
            if job.state not in ACTIVE_STATES:
                if job.id in self.active_renders:
                    self.render_results[job.state] += 1
                continue
            active_ids.add(job.id)
            if job.state == "Waiting":
                waiting += 1
            else:
                running += 1
                if current is None:
                    current = job
        self.active_renders = active_ids

        key = "render:activity"
        if active_ids:
            if key not in self.hidden:
                counts = f"{running} running · {waiting} waiting"
                if current is None:
                    stage = counts
                else:
                    detail = current.render_stage[1] if current.render_stage else current.state
                    stage = f"{counts} · {current.title} · {detail}"
                self.desktop.publish(key, "Render", "Render queue",
                                     current.state if current else "Waiting",
                                     current.percent if current is not None and running == 1 else None, stage, True)
        else:
            self.desktop.discard(key)
            self.hidden.discard(key)
            if self.render_results:
                state = "Finished with errors" if self.render_results["Failed"] else "Finished"
                summary = " · ".join(f"{total} {status.lower()}"
                                     for status, total in self.render_results.items() if total)
                self.desktop.publish("render:summary", "Render", "Render queue", state,
                                     None, summary, False)
                self.render_results.clear()
        self.schedule_refresh()

    def open_from_desktop(self):
        window = self.window()
        if window.isMinimized():
            window.showNormal()
        window.raise_()
        window.activateWindow()
        if not self.popup.isVisible():
            self.toggle_popup()

    def schedule_refresh(self):
        if not self.refresh_timer.isActive():
            self.refresh_timer.start()

    def refresh(self):
        active = list(self.tasks.values())
        for task in active:
            if task.key not in self.hidden and task.state in {'Queued', 'Running'} and (
                    task.domain in {'Export', 'Backup'} or monotonic() - task.created >= 1.9):
                self.tracking.add(task.key)
                self.desktop.publish(task.key, task.domain, task.title, task.state, task.percent, task.detail, True)
        active.extend(Task("Render", job.title, job.state, job.percent, job.message, job.id)
                      for job in reversed(self.queue.jobs) if job.state in ACTIVE_STATES)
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
        keys = [task.key for task in active]
        if keys != getattr(self, "_tree_keys", None):
            position = self.tree.verticalScrollBar().value()
            selected = self.tree.currentItem()
            selected_key = selected.data(0, Qt.ItemDataRole.UserRole) if selected else None
            self.tree.clear()
            self._tree_keys = keys
            for key in keys:
                item = QTreeWidgetItem(self.tree)
                item.setData(0, Qt.ItemDataRole.UserRole, key)
                if key == selected_key:
                    self.tree.setCurrentItem(item)
            self.tree.verticalScrollBar().setValue(position)
        for row, task in enumerate(active):
            item = self.tree.topLevelItem(row)
            title = f"{task.domain} · {task.title}"
            for column, value in enumerate((title, task.progress_text(), task.detail)):
                if item.text(column) != value:
                    item.setText(column, value)
                    if column != 1:
                        item.setToolTip(column, value)
        self.tree.setVisible(bool(active))
        self.empty.setVisible(not active and self.organization.isHidden())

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
        elif self.organization_state in ('Needs attention','Waiting for jobs','Paused'):
            painter.drawEllipse(ring)
            painter.drawLine(QPoint(10,6),QPoint(10,10))
            painter.drawPoint(QPoint(10,14))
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


ORGANIZE_PROJECTS = "Organize projects and revisions"


class ClosingProgress(QDialog):
    """Show live disk activity even after the main window has been hidden."""

    def __init__(self, owner):
        super().__init__(None, Qt.WindowType.Dialog | Qt.WindowType.CustomizeWindowHint |
                         Qt.WindowType.WindowTitleHint)
        self.owner = owner
        self.started = monotonic()
        self.setWindowTitle("Closing Prompt Director")
        self.setModal(True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet("""
            QDialog { background: #171a21; }
            QLabel { color: #b8c3d5; background: transparent; }
            QLabel#closeProgressLabel { font-weight: 600; color: #f4f8ff; }
            QLabel#closePercent { color: #75d9ea; font-weight: 600; }
            QProgressBar { background: #303846; border: none; border-radius: 4px; }
            QProgressBar::chunk { background: #50c6dc; border-radius: 4px; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(10)
        heading = QHBoxLayout()
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(20, 20)
        heading.addWidget(self.icon_label)
        self.title = QLabel()
        self.title.setObjectName("closeProgressLabel")
        heading.addWidget(self.title, 1)
        self.percent = QLabel()
        self.percent.setObjectName("closePercent")
        heading.addWidget(self.percent)
        layout.addLayout(heading)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.detail)
        self.bar = QProgressBar()
        self.bar.setObjectName("closeProgressBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        layout.addWidget(self.bar)
        footer = QHBoxLayout()
        self.status = QLabel()
        self.elapsed = QLabel()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.elapsed)
        layout.addLayout(footer)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.line_width = max(430, self.fontMetrics().horizontalAdvance("M") * 42)
        self.refresh()
        self.setFixedSize(self.line_width + 44, self.sizeHint().height())
        self.timer = QTimer(self, interval=110)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()

    def reject(self):
        # Escape must not dismiss the only visible window during shutdown.
        if not self.owner._close_after_jobs or not self.owner._pending_disk_jobs:
            super().reject()

    def refresh(self):
        activity = self.owner.task_activity
        pending = self.owner._pending_disk_jobs
        tasks = [t for t in activity.tasks.values() if t.disk]
        running = [t for t in tasks if t.state == "Running"]
        task = next((t for t in running if t.title == ORGANIZE_PROJECTS),
                    next(iter(running or tasks), None))
        self.icon_label.setPixmap(activity.icon().pixmap(20, 20))
        if not pending:
            title, detail, percent = "Finished", "Closing Prompt Director…", 100
        elif task:
            title = "Reorganizing project folders" if task.title == ORGANIZE_PROJECTS else task.title
            detail = task.detail or ("Waiting to start…" if task.state == "Queued" else "Working…")
            percent = task.percent
        else:
            title, detail, percent = "Finishing background tasks", "Waiting for disk operations…", None
        self.title.setText(self.title.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight,
                                                               self.line_width - 104))
        self.detail.setText(self.detail.fontMetrics().elidedText(detail, Qt.TextElideMode.ElideRight,
                                                               self.line_width))
        self.bar.setAccessibleName(title)
        self.bar.setAccessibleDescription(detail)
        if percent is None:
            self.bar.setRange(0, 0)
            self.percent.clear()
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(percent * 10))
            self.percent.setText(f"{int(percent)}%")
        self.status.setText(f"{pending} tasks remaining" if pending > 1 else "Director will close automatically.")
        seconds = int(monotonic() - self.started)
        self.elapsed.setText(f"Elapsed {seconds // 60:02d}:{seconds % 60:02d}")
