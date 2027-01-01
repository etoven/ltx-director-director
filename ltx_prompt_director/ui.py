from __future__ import annotations

from .director_controls import ActionButton, DirectorComboBox, DirectorButtonBox
from .menu_strings import MENU_TEXT, DOCK
from bisect import bisect_right
from itertools import accumulate
import base64
import copy
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import warnings
import zipfile
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from uuid import uuid4

from .video_overlays import VideoControlOverlay
from .video_runtime import configure_playback
configure_playback()

from PySide6.QtCore import QBuffer, QIODevice, QDateTime, QEasingCurve, QEvent, QEventLoop, QItemSelectionModel, QMimeData, QObject, QRunnable, QPoint, QRectF, QSettings, QSize, QSizeF, QStandardPaths, Qt, QThreadPool, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QActionGroup, QBrush, QColor, QCursor, QDrag, QIcon, QImage, QImageReader, QKeySequence, QPainter, QPen, QPixmap, QPixmapCache, QTextCharFormat, QTextCursor, QTextOption
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoFrame, QVideoSink
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractSlider, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QDateTimeEdit, QDockWidget, QGraphicsScene, QGraphicsView, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QListWidget, QListWidgetItem, QSplitter, QStackedLayout, QStackedWidget, QTabBar, QTabWidget, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea,
    QSizePolicy, QSlider, QSpinBox, QProgressBar, QPlainTextEdit, QStatusBar, QStyle, QStyledItemDelegate, QStyleOptionSlider, QStyleOptionViewItem, QTextEdit, QToolBar, QToolButton, QToolTip, QVBoxLayout, QWidget, QWidgetAction,
)

from . import __version__
from .chatgpt_auth import ChatGPTAuth
from .application_settings import SettingsDialog, TagEditor
from .ai_stream import STREAM_SINK
from .stream_widgets import ReasoningActivityDock, LiveOutputPane
from .ai_inline_diff import LiveTypingPreview, rich_diff_html, typing_batch_size
from .diff_review import ParagraphDiffReview, reset_plain_review_text
from .segment_plan import (supports_structured_edit, generate_combined, sync_timeline_to_prompt, sync_combined_from_timeline, preview_operations,
                           build_segment_objects, stream_operations, completed_stream_records,
                           explicit_existing_image_edit)
from .artwork_tools import available_artwork_tools, render_artwork
from .cache_maintenance import cover_path
from .ai import AIResponseFormatError, GEMINI_MODELS, build_minimax_h3_prompt, build_minimax_h3_reference_prompt, build_prompts, minimax_h3_cache_key, provider_error_message, WORKSPACE_INSTRUCTIONS, refine_minimax_text_prompt, refine_minimax_h3_prompt, refine_minimax_h3_reference_prompt, refine_segment_prompt, generate_segment_prompt, refine_global_prompt, generate_global_direction, refine_sequence_prompts, refine_timing, retryable_connection_error
from .media import APP_CACHE, MEDIA_SUFFIXES, TIMELINE_VIDEO_SUFFIXES, comfy_input_references, copy_media_for_export, data_url, extract_audio_for_export, media_mime_from_header, media_suffix, prepare_media, safe_media_filename, store_project_media, thumbnail_for_image, unique_media_filename, video_source_dimensions, write_data_url
from .project_archive import clear_archived_source, localize_project_media, materialize_source, project_audio_clips, project_segments, project_thumbnail_data, read_project, save_project_archive, source_dimensions
from .project_transfer import COLLECTION_SEPARATOR, export_library_archive, import_library_archives
from .task_activity import JOB_LABELS, SYSTEM_JOBS, TaskActivity
from .task_progress import copy_with_progress, report_progress
from .minimax_reference import WORKFLOW_NAMES, detect_workflow, reference_inventory, reference_slots
from .minimax_reference_widgets import MiniMaxReferenceSlot
from .generic_ai import build_generic_prompt, refine_generic_prompt, build_generic_segments, refine_generic_segment
from .downloads import DownloadTray
from .responsive_layout import ControlRow
from .catalog import MediaCatalog
from .comfy_export import export_minimax_workflow
from .media_labels import add_thumbnail_labels
from .preview_reveal import PreviewReveal, loading_shimmer
from .motion import Motion
from .workspaces import is_obsolete_stock_definition, WorkspaceStore, resolve_project_workflows
from .timing_limits import sequence_limit, fit_sequence, shot_limit, SHOT_COUNT_LIMIT
from .shot_sequence import DEFAULTS as SHOT_DEFAULTS, settings as shot_settings, ensure_collection_sequences, shot_layout
from .shot_sequence_widgets import ShotSequencePanel
from .models import Segment, order_segments_by_ids, split_segment, split_segment_parts, roll_segment_boundary, text_segment_from_ltx
from .segment_split import divide_segment_prompt
from .timeline_timing import TIMING_FIELDS, plan_sequence_timing, retimed_segments
from .project_data import ARCHIVE_COLOR, DEFAULT_PROJECT_TAGS, load_other_tags, load_project_tags, new_note, normalize_notes, normalize_project_labels
from .ai import refine_shared_production_prompt, refine_editor_text
from .spellcheck import install_spellcheck
from .prompt_tags import prompt_content, consume_global_refinements, install_prompt_tags, render_prompt_notes, insert_note
from .quick_fixes import QuickFixEditor, load_presets, preset_groups
from .effects_library import MIME as EFFECT_MIME, load_effects, refinement
from .effects_widgets import EffectsPanel
from .file_dialogs import choose_files, choose_media_files, choose_document_open, choose_document_save, choose_directory
from .local_generation import LOCAL_PROGRESS, LOCAL_CANCEL, load_profile, save_profile, run_request, validate_profile
from .local_widgets import ProgressPill, GenerationLog
from .inline_cues import PromptTextEdit
from .prompt_timecodes import retime_prompt
from .prompt_sections import document_sections
from .segment_prompt_review import SegmentPromptReview
from .audio_timeline import AudioTimelinePanel
from .studio_ui import StudioController, style_card, STUDIO_STYLE, icon as studio_icon, snap as studio_snap_time, h3_snap_enabled, h3_target
from .audio_tracks import audio_export_records

FPS = 24
MIN_DURATION = 0.01
PROJECT_CARD_COLOR_ROLE = int(Qt.ItemDataRole.UserRole) + 1


from . import project_paths as storage_paths

def project_library_path() -> Path:
    return storage_paths.library()


def safe_export_name(value: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", value).strip(" .-")
    return cleaned or "Untitled"


def pixmap_from_data_url(value: str) -> QPixmap:
    pixmap = QPixmap()
    try:
        pixmap.loadFromData(base64.b64decode(value.split(",", 1)[1]))
    except (IndexError, ValueError):
        pass
    return pixmap


def read_library_covers(groups):
    """Decode bounded preview images without allocating GUI pixmaps in the worker."""
    result = []
    for group in groups:
        images = []
        for value in group:
            image = QImage()
            if value:
                try:
                    image = QImage(str(cover_path(value)))
                    if image.isNull():
                        image.loadFromData(base64.b64decode(value.split(",", 1)[1]))
                except (IndexError, ValueError):
                    pass
            if not image.isNull():
                image = image.scaled(480, 320, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            images.append(image)
        result.append(images)
    return result


def read_tile_image(path):
    from PySide6.QtGui import QImage
    if not path:
        return QImage()
    try:
        return QImage(thumbnail_for_image(path))
    except (OSError, ValueError):
        return QImage()


def timeline_preview_pixmap(path: str) -> QPixmap:
    """Decode a timeline-sized preview instead of retaining an unbounded source image."""
    if not path:
        return QPixmap()
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and (size.width() > 1024 or size.height() > 1024):
        size.scale(QSize(1024, 1024), Qt.AspectRatioMode.KeepAspectRatio)
        reader.setScaledSize(size)
    image = reader.read()
    return QPixmap.fromImage(image) if not image.isNull() else QPixmap()


def requested_length_value(value: object) -> float:
    """Map legacy Auto/null project values to the spin box's zero=Auto value."""
    if value is None or (isinstance(value, str) and value.strip().casefold() in {"", "auto", "none", "null"}):
        return 0.0
    try:
        duration = float(value)
    except (TypeError, ValueError):
        return 0.0
    return duration if math.isfinite(duration) and duration > 0 else 0.0


def application_window_title(project_name: str = "") -> str:
    title = f"Prompt Director v{__version__}"
    return f"{title} :: {project_name}" if project_name else title


def toolbar_icon(name: str) -> QIcon:
    """Return one of the bundled, theme-independent toolbar icons."""
    return QIcon(str(files("ltx_prompt_director").joinpath(f"assets/toolbar-{name}.svg")))


def prompt_action_icon(name: str) -> QIcon:
    """Small, high-contrast SVG icons for prompt generation and synchronization."""
    return QIcon(str(files("ltx_prompt_director").joinpath(f"assets/ai-{name}.svg")))


def _export_segment_source(segment: Segment, target: Path):
    from .missing_media import segment_source
    source = segment_source(segment, target.suffix.lower())
    if segment.kind == 'video' and segment.shot_trimmed:
        from .segment_export import copy_video_interval
        return copy_video_interval(source,target,(segment.trim_start or 0)/24,segment.duration)
    return copy_with_progress(source, target)


def segment_media_suffix(segment: Segment) -> str:
    """Preserve a segment's real container instead of renaming video bytes."""
    source = Path(segment.media_path)
    if source.is_file():
        return media_suffix(source, ".webm" if segment.kind == "video" else ".png")
    if getattr(segment, "_source_suffix", ""):
        return segment._source_suffix
    return next((suffix for suffix in (source.suffix.lower(), Path(segment.name).suffix.lower())
                 if suffix in MEDIA_SUFFIXES.values()), ".webm" if segment.kind == "video" else ".png")


def segment_kind_label(segment: Segment) -> str:
    if segment.kind == "text":
        return "TEXT"
    if segment.kind == "image":
        return "IMAGE"
    container = segment_media_suffix(segment).lstrip(".").upper()
    return container if container in {"WEBM", "MP4"} else "VIDEO"




class WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int, str)
    stream = Signal(str, object)
    local_event = Signal(object)


class MagicWorker(QRunnable):
    def __init__(self, operation, args: tuple, retries: int, retry_cooldown: int, activity: str = "Analyzing frames and directing motion…"):
        super().__init__()
        self.operation = operation
        self.args = args
        self.retries = retries
        self.retry_cooldown = max(0, int(retry_cooldown))
        self.activity = activity
        self.signals = WorkerSignals()

    def run(self) -> None:
        attempts = max(0, int(self.retries)) + 1
        for attempt in range(1, attempts + 1):
            try:
                self.signals.stream.emit("reset", f"{self.activity} · attempt {attempt}/{attempts}")
                self.signals.progress.emit(attempt, attempts, self.activity)
                self.signals.finished.emit(self.operation(*self.args))
                return
            except Exception as error:
                if attempt >= attempts or not retryable_connection_error(error):
                    message = provider_error_message(error)
                    if retryable_connection_error(error) and attempts > 1:
                        message = f"{message}\n\nStopped after {attempt} attempts."
                    self.signals.failed.emit(message)
                    return
                retry_subject = "AI response failed validation" if isinstance(error, AIResponseFormatError) else "Provider response stumbled"
                for remaining in range(self.retry_cooldown, 0, -1):
                    self.signals.progress.emit(attempt + 1, attempts, f"{retry_subject}—retrying in {remaining}s…")
                    time.sleep(1)
                if self.retry_cooldown == 0:
                    self.signals.progress.emit(attempt + 1, attempts, f"{retry_subject}—retrying now…")


class BackgroundWorker(QRunnable):
    """Run disk work off the GUI thread; deliver results via Qt queued signals."""

    def __init__(self, operation, args: tuple, cancel=None, signals_parent=None):
        super().__init__()
        self.operation = operation
        self.args = args
        self.cancel = cancel
        self.signals = WorkerSignals(signals_parent)
        self.done = threading.Event()

    def run(self) -> None:
        try:self._run()
        finally:self.done.set()

    def _run(self) -> None:
        cancel_token = LOCAL_CANCEL.set(self.cancel)
        token = LOCAL_PROGRESS.set(self.signals.local_event.emit)
        try:
            self.signals.local_event.emit({"kind": "started"})
            result = self.operation(*self.args)
        except Exception as error:
            try:
                self.signals.failed.emit(str(error))
            except RuntimeError:
                pass  # The window closed while its queued disk job was finishing.
            return
        finally:
            LOCAL_PROGRESS.reset(token)
            LOCAL_CANCEL.reset(cancel_token)
        try:
            self.signals.finished.emit(result)
        except RuntimeError:
            pass  # A test or shutdown released the receiver before delivery.


class BackgroundCallbacks(QObject):
    def __init__(self, owner, finished, failed, progress=None, allow_close_on_error=False, task=None, cancel=None):
        super().__init__(owner)
        self.allow_close_on_error=allow_close_on_error
        self.owner = owner
        self.finished = finished
        self.failed = failed
        self.progress = progress
        self.task = task
        self.cancel = cancel

    @Slot(object)
    def on_local_event(self, event):
        if self.task is not None:
            self.owner.task_activity.update_task(self.task, event)
        if self.progress and event.get("kind") != "started":
            self.progress(event)

    @Slot(object)
    def on_finished(self, result):
        self._complete(self.finished, result, "Complete")

    @Slot(str)
    def on_failed(self, message):
        if not self.allow_close_on_error:self.owner._close_after_jobs = False
        self._complete(self.failed, message, "Failed")

    def _complete(self, callback, result, state):
        self.owner._pending_disk_jobs -= 1
        if self.task is not None:
            if self.cancel is not None and self.cancel.is_set():
                state = "Cancelled"
            if isinstance(result, dict) and 'storageVersion' in result and 'status' in result:
                self.owner.task_activity.finish(self.task, result['status'], report=result)
            else:
                self.owner.task_activity.finish(self.task, state)
        try:
            callback(result)
        finally:
            self.owner.update_closing_progress()
            if self.owner._close_after_jobs and not self.owner._pending_disk_jobs:
                # Let the completed progress state reach the screen before dismissing it.
                QTimer.singleShot(180, self.owner.close)
            # Do not delete the GUI-affine signal sender while its worker is
            # still returning from emit(). Both sender and receiver belong to
            # this GUI-owned lifetime, never to QRunnable's pool-thread teardown.
            self.finished = self.failed = self.progress = None
            self._dispose_when_worker_done()

    def _dispose_when_worker_done(self):
        done = getattr(self, "worker_done", None)
        if done is not None and not done.is_set():
            QTimer.singleShot(1, self._dispose_when_worker_done)
        else:self.deleteLater()


def _write_library_archive(path: str, payload: dict, segments: list[Segment], metadata_path: Path, meta: dict, title=None, parent=None, root=None, defer=False) -> dict:
    root = root or storage_paths.library_parent(metadata_path)
    metadata_path = storage_paths.metadata(root,meta['id'])
    try:latest=json.loads(metadata_path.read_text(encoding='utf-8'))
    except (OSError,ValueError):latest={}
    if int(latest.get('nameRevision') or 0)>int(meta.get('nameRevision') or 0):
        meta.update({key:latest[key] for key in ('name','nameOrigin','nameRevision') if key in latest})
        payload['library']=copy.deepcopy(meta)
    from .revision_store import save
    if latest.get('mergedInto'):
        raise ValueError('This project has been preserved as a merged version.')
    for field in ('collection','archived'):
        if field in latest:
            meta[field] = latest[field]
    return save(root, meta, payload, segments, title, parent, relocate=not defer)


def _remap_media_paths(value, paths):
    if isinstance(value, Segment):
        value.media_path = paths.get(value.media_path, value.media_path)
        value.preview_path = paths.get(value.preview_path,value.preview_path)
        _remap_media_paths(value.image_edit_state,paths)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in {'path', 'media_path', 'audio_path', 'previewVideoPath','preview_path','mask_path','editor_source_path','painted_mask_path','first_frame','last_frame'} and isinstance(item, str):
                value[key] = paths.get(item, item)
            else:
                _remap_media_paths(item, paths)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _remap_media_paths(item, paths)



def _duplicate_library_project_files(source_meta: dict, root: Path, new_id: str) -> dict:
    """Clone a saved project and its attachments without sharing deletable files."""
    source_id = str(source_meta["id"])
    source_metadata = storage_paths.metadata(root, source_id)
    if source_metadata.is_file():
        source_meta = json.loads(source_metadata.read_text(encoding="utf-8"))
    source_path = Path(str(source_meta.get("projectPath", "")))
    if not source_path.is_file():
        raise FileNotFoundError(f"Saved project not found: {source_path}")

    original_name = str(source_meta.get("name") or "Untitled project").strip()
    existing = {str(item.get("name", "")).casefold()
                for path in storage_paths.metadata_files(root)
                for item in _read_duplicate_name(path)}
    new_name = f"{original_name} (Copy)"
    index = 2
    while new_name.casefold() in existing:
        new_name = f"{original_name} (Copy {index})"
        index += 1

    archive_path = root / f"{new_id}.LTXD"
    metadata_path = root / f"{new_id}.meta.json"
    if archive_path.exists() or metadata_path.exists():
        raise FileExistsError("The duplicate project ID already exists.")
    clone = copy.deepcopy(source_meta)
    clone.pop("kind", None)
    clone.pop("members", None)
    clone.update({"id": new_id, "name": new_name, "projectPath": str(archive_path),
                  "savedAt": datetime.now(timezone.utc).isoformat(), "archived": False})
    normalize_project_labels(clone)

    created: list[Path] = []
    temporary = root / f".{new_id}.copying"
    try:
        from .project_transfer import _write_portable_project
        if source_path.resolve().name == 'Project.LTXD':
            _write_portable_project(temporary, source_meta)
        else:
            shutil.copy2(source_path, temporary)
        os.replace(temporary, archive_path)
        created.append(archive_path)

        def copy_attachment(path_value: str, folder: str, file_name: str) -> str:
            source = Path(str(path_value)) if path_value else None
            if source is None or not source.is_file():
                return ""
            from .revision_store import folder_for
            destination_dir = folder_for(root, new_id, new_name) / 'Assets' / (
                'Video' if folder == 'previews' else 'Project Files')
            destination_dir.mkdir(parents=True, exist_ok=True)
            destination = destination_dir / (
                f"{new_id}_{uuid4().hex[:8]}_{safe_media_filename(file_name, 'attachment', suffix=media_suffix(source, source.suffix))}"
            )
            created.append(destination)
            shutil.copy2(source, destination)
            return str(destination)

        if clone.get("previewVideoPath"):
            source = Path(clone["previewVideoPath"])
            clone["previewVideoName"] = safe_media_filename(
                clone.get("previewVideoName") or source.name, "preview",
                suffix=media_suffix(source, source.suffix) if source.is_file() else source.suffix)
            clone["previewVideoPath"] = copy_attachment(
                clone["previewVideoPath"], "previews",
                str(clone.get("previewVideoName") or "preview.webm")
            )
        attached = clone.get("projectFiles", clone.get("workflowFiles", []))
        clone["projectFiles"] = [
            {**item, "path": duplicated,
             "name": safe_media_filename(item.get("name") or "project_file", suffix=Path(duplicated).suffix)}
            for item in attached if isinstance(item, dict)
            if (duplicated := copy_attachment(
                item.get("path", ""), "project_files",
                str(item.get("name") or "project_file")
            ))
        ]
        clone.pop("workflowFiles", None)

        if zipfile.is_zipfile(archive_path):
            _persist_library_archive(clone, metadata_path)
        else:
            payload = json.loads(archive_path.read_text(encoding="utf-8"))
            payload["library"] = {
                key: clone.get(key, "") for key in
                ("id", "name", "description", "collection", "savedAt", "status", "color", "tags",
                 "tag", "archived", "notes", "previewVideoPath", "previewVideoName",
                 "projectFiles", "workflowFiles", "downloadDirectory")
            }
            archive_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        metadata_temp = root / f".{new_id}.meta.tmp"
        metadata_temp.write_text(json.dumps(clone, indent=2), encoding="utf-8")
        os.replace(metadata_temp, metadata_path)
        created.append(metadata_path)
        from .revision_store import adopt
        return adopt(root,clone)
    except Exception:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)
        (root / f".{new_id}.meta.tmp").unlink(missing_ok=True)


def _read_duplicate_name(path: Path) -> list[dict]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return [value] if isinstance(value, dict) else []
    except (OSError, ValueError, TypeError):
        return []


def read_project_groups(paths, directory=None):
    result = []
    for path in paths:
        payload = read_project(path, directory)
        if payload.get('app') not in {'ltx-director-director', 'ltx-prompt-director-python'}:
            raise ValueError(f'{Path(path).name} is not a Director project.')
        cache_key = uuid4().hex[:10]
        segments = project_segments(payload, cache_key)
        if not segments:
            raise ValueError(f'{Path(path).name} has no timeline clips.')
        result.append((payload, segments, project_audio_clips(payload.get('conditioningAudio', {}), cache_key)))
    return result


def prepare_project_open(path, directory):
    payload = read_project(path, directory)
    cache_key = uuid4().hex[:10]
    return (payload, project_segments(payload, cache_key),
            project_audio_clips(payload.get("conditioningAudio", {}), cache_key))


def _prepare_media_batch(paths: list[str], directory: Path) -> tuple[list[tuple[str, str, str, int | None, int | None, str]], list[str]]:
    prepared, errors = [], []
    for index, path in enumerate(paths):
        report_progress(100 * index / len(paths), f"Preparing media {index + 1} of {len(paths)}")
        try:
            local = str(store_project_media(path, directory))
            kind, preview, frames, trim = prepare_media(local)
            prepared.append((local, kind, preview, frames, trim, Path(path).name))
        except Exception as error:
            errors.append(f"{Path(path).name}: {error}")
    return prepared, errors


def _persist_library_archive(meta: dict, metadata_path: Path) -> None:
    """Update the archive in order; the UI already saved current gallery metadata."""
    from .render_cache import render_cache_from
    project_path = Path(meta.get("projectPath", ""))
    if project_path.is_file() and project_path.resolve().name == 'Project.LTXD':
        from .revision_store import update_library
        update_library(project_path.resolve().parent, meta)
        return
    if project_path.is_file() and zipfile.is_zipfile(project_path):
        with zipfile.ZipFile(project_path, "a") as archive:
            payload = json.loads(archive.read("project.json"))
            payload["library"] = {key: meta.get(key, "") for key in ("id", "name", "description", "collection", "savedAt", "status", "color", "tags", "tag", "archived", "notes", "previewVideoPath", "previewVideoName", "projectFiles", "workflowFiles", "downloadDirectory", "videoRenderCache")}
            payload["library"]["videoRenderCache"] = render_cache_from(meta.get("videoRenderCache"))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr("project.json", json.dumps(payload, separators=(",", ":")), compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    elif project_path.is_file() and project_path.stat().st_size < 1024 * 1024:
        payload = json.loads(project_path.read_text(encoding="utf-8"))
        payload["library"] = {key: meta.get(key, "") for key in ("id", "name", "description", "collection", "savedAt", "status", "color", "tags", "tag", "archived", "notes", "previewVideoPath", "previewVideoName", "projectFiles", "workflowFiles", "downloadDirectory", "videoRenderCache")}
        payload["library"]["videoRenderCache"] = render_cache_from(meta.get("videoRenderCache"))
        project_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _export_ltx_snapshot(segments: list[Segment], global_prompt: str, output_width: int, output_height: int,
                         media_directory: Path, path: str, conditioning_audio=None) -> None:
    """Prepare full-resolution ComfyUI media and JSON away from the GUI thread."""
    from .missing_media import placeholder, segment_source
    media_directory.mkdir(parents=True, exist_ok=True)
    cursor = 0
    timeline = []
    audio_timeline = []
    used_media_names: set[str] = set()
    for index, segment in enumerate(segments):
        report_progress(90 * index / len(segments), f"Preparing clip {index + 1} of {len(segments)}")
        start = cursor
        length = max(1, round(segment.duration * FPS))
        record = {"id": segment.id, "type": segment.kind, "start": start, "length": length, "prompt": segment.prompt, "isEndFrame": False if segment.kind == "text" else segment.role == "end"}
        if segment.kind != "text":
            source = segment_source(segment)
            record.update({"imageFile": str(source), "fileName": segment.name,
                           "fileSize": source.stat().st_size if source.exists() else 0,
                           "imageB64": data_url(segment.preview_path if Path(segment.preview_path).is_file() else str(placeholder("preview")))})
            if segment.kind == "image" and source.exists():
                image_path = copy_media_for_export(str(source), segment.name, media_directory, used_media_names, "image")
                image_file, image_preview = comfy_input_references(image_path.name)
                record.update({"imageFile": image_file, "imageB64": image_preview})
                record.pop("fileName", None)
                record.pop("fileSize", None)
            elif segment.kind == "video":
                record.update({"trimStart": segment.trim_start or 0, "videoDurationFrames": segment.media_duration_frames or length})
                if source.exists():
                    video_path = copy_media_for_export(str(source), segment.name, media_directory, used_media_names, "video")
                    video_name = video_path.name
                    video_file, _ = comfy_input_references(video_name)
                    record.update({"imageFile": video_file, "fileName": video_name, "fileSize": video_path.stat().st_size})
                    record["videoB64"] = data_url(str(video_path))
                    audio_name = unique_media_filename(f"{video_path.stem}_extracted_audio.wav", used_media_names)
                    audio_path = media_directory / audio_name
                    try:
                        audio_duration_frames, peaks = extract_audio_for_export(str(video_path), audio_path, FPS)
                    except ValueError:
                        pass
                    else:
                        audio_file, _ = comfy_input_references(audio_name)
                        audio_timeline.append({
                            "id": f"{segment.id}_a", "type": "audio", "start": start,
                            "length": length, "trimStart": segment.trim_start or 0,
                            "audioDurationFrames": audio_duration_frames,
                            "audioFile": audio_file, "fileName": video_name,
                            "waveformPeaks": peaks, "fileSize": audio_path.stat().st_size,
                        })
        timeline.append(record)
        cursor += length
    if conditioning_audio:
        audio_timeline.extend(audio_export_records(conditioning_audio, media_directory, used_media_names))
        cursor = max(cursor, max((r['start'] + r['length'] for r in audio_timeline), default=0))
    payload = {"version": 1, "settings": {"start_second": 0, "end_second": cursor / FPS, "duration_seconds": cursor / FPS, "start_frame": 0, "end_frame": cursor, "duration_frames": cursor, "epsilon": .99, "use_custom_audio": bool(audio_timeline), "use_custom_motion": False, "inpaint_audio": True, "frame_rate": FPS, "display_mode": "seconds", "custom_width": output_width, "custom_height": output_height, "resize_method": "crop", "divisible_by": 32, "img_compression": 0, "override_audio": False}, "global_prompt": global_prompt, "retake_global_prompt": "", "timeline": {"mainTrackEnabled": True, "audioTrackEnabled": bool(audio_timeline), "motionTrackEnabled": False, "showFilenames": True, "overrideAudio": False, "inpaint_audio": True, "propHeight": 163, "globalPropHeight": 124, "global_prompt": global_prompt, "retake_global_prompt": "", "retakeMode": False, "retakeStart": 0, "retakeLength": 0, "retakePrompt": "", "retakeStrength": 1, "retakeVideo": None, "normalStartFrame": 0, "normalDurationFrames": cursor, "segments": timeline, "motionSegments": [], "audioSegments": audio_timeline}}
    report_progress(95, "Writing timeline JSON")
    temporary_fd, temporary_name = tempfile.mkstemp(prefix=f".{Path(path).name}.", suffix=".tmp", dir=Path(path).parent)
    try:
        with os.fdopen(temporary_fd, "w", encoding="utf-8") as output:
            json.dump(payload, output, indent=2)
        os.replace(temporary_name, path)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


class TimelineListWidget(QListWidget):
    files_dropped = Signal(list, int)
    files_replaced = Signal(list, int)
    projects_dropped = Signal(list)
    project_groups_dropped = Signal(list, int)
    viewport_painted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scroll_animation = None
        self._scroll_target = 0
        self._drop_index = -1
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.horizontalScrollBar().setSingleStep(24)
        self.horizontalScrollBar().sliderPressed.connect(self._cancel_smooth_scroll)

    def wheelEvent(self, event) -> None:
        bar = self.horizontalScrollBar()
        pixel_delta = event.pixelDelta()
        pixels = pixel_delta.x() or pixel_delta.y()
        if pixels:
            self._cancel_smooth_scroll()
            bar.setValue(bar.value() - pixels)
            self._scroll_target = bar.value()
            event.accept()
            return
        angle_delta = event.angleDelta()
        degrees = angle_delta.x() or angle_delta.y()
        if not degrees:
            super().wheelEvent(event)
            return
        base = self._scroll_target if self._scroll_animation else bar.value()
        distance = round(-(degrees / 120) * 120)
        self.animate_to(base + distance, 190)
        event.accept()

    def animate_to(self, target, duration):
        bar = self.horizontalScrollBar()
        self._scroll_target = max(bar.minimum(), min(bar.maximum(), target))
        if self._scroll_animation:
            self._scroll_animation.stop()
            self._scroll_animation.deleteLater()
        animation = Motion(self, duration, start=bar.value(), end=self._scroll_target,
                           easing=QEasingCurve.Type.OutCubic)
        animation.value_changed.connect(lambda value: bar.setValue(round(value)))
        animation.finished.connect(self._smooth_scroll_finished)
        self._scroll_animation = animation
        animation.start()

    def _cancel_smooth_scroll(self) -> None:
        if self._scroll_animation:
            self._scroll_animation.stop()
            self._scroll_animation.deleteLater()
            self._scroll_animation = None
        self._scroll_target = self.horizontalScrollBar().value()

    def _smooth_scroll_finished(self) -> None:
        self._scroll_animation.deleteLater()
        self._scroll_animation = None
        self._scroll_target = self.horizontalScrollBar().value()

    def mousePressEvent(self, event) -> None:
        self._cancel_smooth_scroll()
        self.click_global_pos = event.globalPosition().toPoint()
        owner=self.window();item=self.itemAt(event.position().toPoint())
        row=self.row(item) if item else -1
        grouped=(hasattr(owner,'select_timeline_group') and owner.workspace_engine!='shot_sequence'
                 and getattr(owner,'grouped_sequence',None) and owner.grouped_sequence.enabled)
        if grouped and event.button()==Qt.MouseButton.LeftButton and 0<=row<len(owner.segments):
            if event.modifiers() & (Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.ShiftModifier):
                owner.select_timeline_group(owner.segments[row].render_group,event.modifiers(),row)
                self._group_selection_click=True;event.accept();return
            super().mousePressEvent(event)
            owner.select_timeline_group(owner.segments[row].render_group,event.modifiers(),row)
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self,event):
        if getattr(self,'_group_selection_click',False):
            self._group_selection_click=False;event.accept();return
        super().mouseReleaseEvent(event)

    @staticmethod
    def _media_paths(event) -> list[str]:
        if not event.mimeData().hasUrls():
            return []
        supported = {".png", ".jpg", ".jpeg", ".webp", ".gif", *TIMELINE_VIDEO_SUFFIXES}
        return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in supported]

    @staticmethod
    def _project_paths(event) -> list[str]:
        if not event.mimeData().hasUrls():
            return []
        supported = {".ltxd", ".json"}
        return [
            url.toLocalFile() for url in event.mimeData().urls()
            if url.isLocalFile() and Path(url.toLocalFile()).is_file() and Path(url.toLocalFile()).suffix.casefold() in supported
        ]

    def dragEnterEvent(self, event) -> None:
        if self._media_paths(event) or self._project_paths(event):
            self.setProperty("dropActive", True)
            self.style().unpolish(self)
            self.style().polish(self)
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        media_paths = self._media_paths(event)
        project_paths = self._project_paths(event)
        if media_paths or project_paths:
            replacing = bool(getattr(event, "modifiers", lambda: Qt.KeyboardModifier.NoModifier)() & Qt.KeyboardModifier.ControlModifier)
            target = self.itemAt(event.position().toPoint()) if replacing else None
            if project_paths and all(Path(path).suffix.casefold() == '.ltxd' for path in project_paths):
                self._drop_index = self.project_insertion_index(event.position().toPoint())
            else:
                self._drop_index = self.row(target) if target else self.insertion_index(event.position().toPoint()) if media_paths else -1
            self.viewport().update()
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dragLeaveEvent(self, event) -> None:
        self._clear_drop_state()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        paths = self._media_paths(event)
        project_paths = self._project_paths(event)
        insertion_index = self.insertion_index(event.position().toPoint())
        group_index = self.project_insertion_index(event.position().toPoint())
        self._clear_drop_state()
        if project_paths:
            if all(Path(path).suffix.casefold() == '.ltxd' for path in project_paths) and self.count():
                self.project_groups_dropped.emit(project_paths, group_index)
            else:
                self.projects_dropped.emit(project_paths)
            event.acceptProposedAction()
            return
        if paths:
            target = self.itemAt(event.position().toPoint()) if getattr(event, "modifiers", lambda: Qt.KeyboardModifier.NoModifier)() & Qt.KeyboardModifier.ControlModifier else None
            if target:
                self.files_replaced.emit(paths, self.row(target))
            else:
                self.files_dropped.emit(paths, insertion_index)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def _clear_drop_state(self) -> None:
        self._drop_index = -1
        self.setProperty("dropActive", False)
        self.style().unpolish(self)
        self.style().polish(self)
        self.viewport().update()

    def insertion_index(self, point) -> int:
        item = self.itemAt(point)
        if item is None:
            return self.count()
        row = self.row(item)
        rect = self.visualItemRect(item)
        return row + (1 if point.x() >= rect.center().x() else 0)

    def project_insertion_index(self, point):
        if not self.count():
            return 0
        boundaries = [0] + [row for row in range(1, self.count())
                            if self.item(row - 1).data(Qt.ItemDataRole.UserRole + 1)
                            != self.item(row).data(Qt.ItemDataRole.UserRole + 1)] + [self.count()]

        def x(row):
            if row == self.count():
                return self.visualItemRect(self.item(row - 1)).right() + 1
            return self.visualItemRect(self.item(row)).left()
        return min(boundaries, key=lambda row: abs(point.x() - x(row)))

    def drop_indicator_x(self, index):
        if index < self.count():
            return self.visualItemRect(self.item(index)).left()
        if self.count():
            return self.visualItemRect(self.item(self.count() - 1)).right()
        return 4

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        self.viewport_painted.emit()
        if self._drop_index < 0:
            return
        x = self.drop_indicator_x(self._drop_index)
        painter = QPainter(self.viewport())
        painter.setPen(QPen(QColor("#68b9ee"), 4))
        painter.drawLine(x, 4, x, self.viewport().height() - 4)


class ProjectListWidget(QListWidget):
    drag_started = Signal()
    order_changed = Signal()
    files_dropped = Signal(list)
    viewport_painted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._press_position = None
        self._drag_row = -1
        self._reordering = False
        self._scroll_animation = None
        self._scroll_target = 0
        self.setDragDropMode(QListWidget.DragDropMode.NoDragDrop)
        self.setAcceptDrops(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)

    def paintEvent(self, event):
        super().paintEvent(event)
        self.viewport_painted.emit()

    def wheelEvent(self, event) -> None:
        bar = self.verticalScrollBar()
        pixels = event.pixelDelta().y()
        if pixels:
            if self._scroll_animation:
                self._scroll_animation.stop()
                self._scroll_animation.deleteLater()
                self._scroll_animation = None
            bar.setValue(bar.value() - pixels)
            self._scroll_target = bar.value()
            event.accept()
            return
        degrees = event.angleDelta().y()
        if not degrees:
            super().wheelEvent(event)
            return
        base = self._scroll_target if self._scroll_animation else bar.value()
        distance = round(-(degrees / 120) * 96)
        self._scroll_target = max(bar.minimum(), min(bar.maximum(), base + distance))
        if self._scroll_animation:
            self._scroll_animation.stop()
            self._scroll_animation.deleteLater()
        animation = Motion(self, 175, start=bar.value(), end=self._scroll_target,
                           easing=QEasingCurve.Type.OutCubic)
        animation.value_changed.connect(lambda value: bar.setValue(round(value)))
        animation.finished.connect(self._scroll_finished)
        self._scroll_animation = animation
        animation.start()
        event.accept()

    def _scroll_finished(self) -> None:
        self._scroll_animation.deleteLater()
        self._scroll_animation = None
        self._scroll_target = self.verticalScrollBar().value()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        surface=getattr(getattr(self,'panel_owner',None),'library_surface',None)
        if surface:
            surface.layout_cards()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        self._press_position = event.position().toPoint()
        self._drag_row = self.indexAt(self._press_position).row()
        self._reordering = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if len(self.selectedItems())>1 or event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            super().mouseMoveEvent(event);return
        if not (event.buttons() & Qt.MouseButton.LeftButton) or self._drag_row < 0 or self._press_position is None:
            super().mouseMoveEvent(event)
            return
        if not self._reordering:
            distance = (event.position().toPoint() - self._press_position).manhattanLength()
            if distance < QApplication.startDragDistance():
                return
            self._reordering = True
            self.drag_started.emit()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        position = event.position().toPoint()
        if not self.viewport().rect().contains(position):
            metadata = self.item(self._drag_row).data(Qt.ItemDataRole.UserRole)
            path = metadata.get('projectPath') if isinstance(metadata, (dict, ProjectMetadata)) else None
            if path and Path(path).is_file():
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(path)])
                drag = QDrag(self)
                drag.setMimeData(mime)
                self._drag_row = -1
                self._press_position = None
                self._reordering = False
                self.viewport().unsetCursor()
                drag.exec(Qt.DropAction.CopyAction)
                event.accept()
                return
        edge = 34
        if position.y() < edge:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - 24)
        elif position.y() > self.viewport().height() - edge:
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + 24)

        hovered = self.indexAt(position)
        target = hovered.row() if hovered.isValid() else self._drag_row
        if target != self._drag_row:
            item = self.takeItem(self._drag_row)
            self.insertItem(target, item)
            item.setSelected(True)
            self._drag_row = target
            self.order_changed.emit()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        was_reordering = self._reordering
        self._press_position = None
        self._drag_row = -1
        self._reordering = False
        self.viewport().unsetCursor()
        if was_reordering:
            self.order_changed.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    @staticmethod
    def _project_paths(event) -> list[str]:
        if not event.mimeData().hasUrls():
            return []
        supported = {".ltxd", ".json"}
        return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile() and Path(url.toLocalFile()).is_file() and Path(url.toLocalFile()).suffix.casefold() in supported]

    def _set_drop_active(self, active: bool) -> None:
        self.setProperty("dropActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event) -> None:
        if self._project_paths(event):
            self._set_drop_active(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._project_paths(event):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._set_drop_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        paths = self._project_paths(event)
        self._set_drop_active(False)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
            return
        event.ignore()


class ProjectTileDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        color_value = str(index.data(PROJECT_CARD_COLOR_ROLE) or "")
        border = QColor(color_value).lighter(125) if color_value else QColor("#3b464b")
        card = option.rect.adjusted(4, 4, -4, -4)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(color_value).darker(150) if color_value else QColor("#22282b")
        if option.state & QStyle.StateFlag.State_MouseOver:
            fill = fill.lighter(130)
            border = QColor("#68b9ee")
        painter.setBrush(fill)
        painter.setPen(QPen(border, 2 if color_value else 1))
        painter.drawRoundedRect(card, 7, 7)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#d9eefb"), 1))
            painter.drawRoundedRect(card.adjusted(3, 3, -3, -3), 5, 5)
        painter.restore()
        clean = QStyleOptionViewItem(option)
        clean.state &= ~QStyle.StateFlag.State_Selected
        clean.state &= ~QStyle.StateFlag.State_MouseOver
        clean.state &= ~QStyle.StateFlag.State_HasFocus
        clean.backgroundBrush = QBrush(Qt.BrushStyle.NoBrush)
        super().paint(painter, clean, index)


class SeekSlider(QSlider):
    """A normal slider that also seeks directly to a clicked groove position."""

    seek_requested = Signal(int)
    scrub_started = Signal()
    scrub_finished = Signal()

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self._groove_drag=False
        self.sliderMoved.connect(self.seek_requested.emit)
        self.sliderReleased.connect(lambda: self.seek_requested.emit(self.value()) if not self._groove_drag else None)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.orientation() != Qt.Orientation.Horizontal:
            super().mousePressEvent(event)
            return

        self.scrub_started.emit()

        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider,
            option,
            QStyle.SubControl.SC_SliderHandle,
            self,
        )
        if handle.contains(event.position().toPoint()):
            super().mousePressEvent(event)
            return

        self._groove_drag=True;self.setSliderDown(True)
        self.seek_at(event.position().x(),option,handle)
        event.accept()

    def seek_at(self,x,option=None,handle=None):
        if option is None:
            option=QStyleOptionSlider();self.initStyleOption(option)
            handle=self.style().subControlRect(QStyle.ComplexControl.CC_Slider,option,QStyle.SubControl.SC_SliderHandle,self)
        span = max(1, self.width() - handle.width())
        click_position = round(x - handle.width() / 2)
        value = QStyle.sliderValueFromPosition(
            self.minimum(),
            self.maximum(),
            max(0, min(span, click_position)),
            span,
            option.upsideDown,
        )
        blocked=self.blockSignals(True)
        self.setValue(value)
        self.blockSignals(blocked)
        self.seek_requested.emit(value)

    def mouseMoveEvent(self,event) -> None:
        if self._groove_drag:self.seek_at(event.position().x());event.accept()
        else:super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event) -> None:
        super().mouseReleaseEvent(event)
        self.setSliderDown(False);self._groove_drag=False
        if event.button()==Qt.MouseButton.LeftButton:self.scrub_finished.emit()


class ProjectVideoWidget(QGraphicsView):
    video_dropped = Signal(str)
    drag_active_changed = Signal(bool)
    play_requested = Signal()
    fullscreen_requested = Signal()
    export_frame_requested = Signal()
    copy_frame_requested = Signal()

    VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QColor("black"))
        self.item = QGraphicsVideoItem()
        self.scene().addItem(self.item)
        self.setAcceptDrops(True)
        self.setMinimumSize(160, 90)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)

    @Slot(result=QVideoSink)
    def videoSink(self):
        return self.item.videoSink()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        size = QSizeF(self.viewport().size())
        self.item.setSize(size)
        self.setSceneRect(QRectF(0, 0, size.width(), size.height()))

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.fullscreen_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:
        video_frame_menu(self, event)

    def dragEnterEvent(self, event) -> None:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if len(urls) == 1 and urls[0].isLocalFile() and Path(urls[0].toLocalFile()).suffix.lower() in self.VIDEO_SUFFIXES:
            self.drag_active_changed.emit(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        self.dragEnterEvent(event)

    def dragLeaveEvent(self, event) -> None:
        self.drag_active_changed.emit(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self.drag_active_changed.emit(False)
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile() and Path(urls[0].toLocalFile()).suffix.lower() in self.VIDEO_SUFFIXES:
            self.video_dropped.emit(urls[0].toLocalFile())
            event.acceptProposedAction()
        else:
            event.ignore()


def video_frame_menu(surface, event):
    menu = QMenu(surface)
    menu.addAction(MENU_TEXT['projectvideowidget_export_current_frame'], lambda: surface.export_frame_requested.emit())
    menu.addAction(MENU_TEXT['projectvideowidget_copy_current_frame_to_clipboard'], lambda: surface.copy_frame_requested.emit())
    menu.exec(event.globalPos())
    event.accept()


class PreviewStill(QLabel):
    export_frame_requested = Signal()
    copy_frame_requested = Signal()

    def contextMenuEvent(self, event):
        video_frame_menu(self, event)

    def fit_frame(self, pixmap):
        ratio = self.devicePixelRatioF()
        fitted = pixmap.scaled(self.size() * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        fitted.setDevicePixelRatio(ratio)
        self.setPixmap(fitted)


class WorkflowDropList(QListWidget):
    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    @staticmethod
    def _json_paths(event) -> list[str]:
        if not event.mimeData().hasUrls():
            return []
        return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile() and Path(url.toLocalFile()).is_file()]

    def _set_drop_active(self, active: bool) -> None:
        self.setProperty("dropActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event) -> None:
        if self._json_paths(event):
            self._set_drop_active(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        if self._json_paths(event):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._set_drop_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        paths = self._json_paths(event)
        self._set_drop_active(False)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
            return
        event.ignore()


class ProjectFilesPanel(QWidget):
    add_requested = Signal()
    file_dropped = Signal(str)
    export_requested = Signal()
    remove_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("projectFilesPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)
        self.title = QLabel("No saved project selected")
        self.title.setObjectName("previewTitle")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.files = WorkflowDropList()
        self.files.setObjectName("projectWorkflowList")
        self.files.files_dropped.connect(self.files_dropped)
        controls = ControlRow()
        self.add_button = QPushButton("Add Files…")
        self.add_button.clicked.connect(self.add_requested)
        self.export_button = QPushButton("Export")
        self.export_button.clicked.connect(self.export_requested)
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(self.remove_requested)
        controls.addWidget(self.add_button)
        controls.addWidget(self.export_button)
        controls.addWidget(self.remove_button)
        layout.addWidget(self.title)
        layout.addWidget(self.files, 1)
        layout.addLayout(controls)
        self.files.currentRowChanged.connect(self.selection_changed)
        self.clear_project()

    def files_dropped(self, paths: list[str]) -> None:
        for path in paths:
            self.file_dropped.emit(path)

    def selection_changed(self, row: int) -> None:
        enabled = row >= 0
        self.export_button.setEnabled(enabled)
        self.remove_button.setEnabled(enabled)

    def selected_file(self) -> dict | None:
        item = self.files.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def set_project(self, name: str, project_files: list[dict] | None = None) -> None:
        self.title.setText(name)
        self.add_button.setEnabled(True)
        self.files.clear()
        for project_file in project_files or []:
            item = QListWidgetItem(str(project_file.get("name") or Path(str(project_file.get("path", ""))).name))
            item.setData(Qt.ItemDataRole.UserRole, project_file)
            self.files.addItem(item)
        self.files.setCurrentRow(0 if self.files.count() else -1)
        self.selection_changed(self.files.currentRow())

    def clear_project(self) -> None:
        self.title.setText("No saved project selected")
        self.add_button.setEnabled(False)
        self.files.clear()
        self.selection_changed(-1)


class FullscreenVideoDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("fullscreenPlayer")
        self.setWindowTitle("Project Video Preview")
        self.setModal(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.video = ProjectVideoWidget(self)
        self.video.setAcceptDrops(False)
        layout.addWidget(self.video, 1)
        self.still = PreviewStill()
        self.still.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.still.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.still.setStyleSheet('background:black;color:#e7eaf0')
        self.still.hide()
        self.held_frame = QPixmap()
        layout.addWidget(self.still, 1)
        self.bottom_controls = QFrame(self)
        controls_layout = QVBoxLayout(self.bottom_controls)
        controls_layout.setContentsMargins(16, 20, 16, 10)
        controls_layout.setSpacing(2)
        self.seek = SeekSlider(Qt.Orientation.Horizontal)
        self.seek.setAccessibleName("Seek video")
        self.seek.setSingleStep(5000)
        self.seek.setRange(0, 0)
        self.seek.actionTriggered.connect(self.seek_key_action)
        controls_layout.addWidget(self.seek)
        buttons = QHBoxLayout()
        self.play = self.action_button(studio_icon('play'), "Play")
        self.stop = self.action_button(studio_icon('stop'), "Stop")
        self.cast = self.action_button(toolbar_icon('cast'), "Cast")
        self.cast.hide()
        exit_button = self.action_button(toolbar_icon('fullscreen-exit'), "Exit fullscreen (Esc)")
        exit_button.clicked.connect(self.reject)
        self.position = QLabel("00:00 / 00:00")
        buttons.addWidget(self.play)
        buttons.addWidget(self.stop)
        buttons.addWidget(self.position)
        buttons.addStretch()
        buttons.addWidget(exit_button)
        controls_layout.addLayout(buttons)
        self.top_controls = QFrame(self)
        header = QHBoxLayout(self.top_controls)
        header.setContentsMargins(16, 10, 16, 16)
        header.addStretch()
        header.addWidget(self.cast)
        self.controls_overlay = VideoControlOverlay(
            self, self.top_controls, self.bottom_controls, self.cast, self.seek)
        self.controls_overlay.set_available(bottom=True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet("#fullscreenPlayer{background:#000}")

    def action_button(self, icon, label):
        button = QToolButton()
        button.setIcon(icon)
        button.setAccessibleName(label)
        button.setToolTip(label)
        button.setFixedSize(36, 32)
        button.setIconSize(QSize(20, 20))
        return button

    def showEvent(self, event):
        super().showEvent(event)
        self.setFocus()

    def keyPressEvent(self, event):
        from .hotkey_bindings import matches
        if matches(event,'play') or matches(event,'alternate'):
            self.play.click()
        elif matches(event,'leave'):
            self.reject()
        elif matches(event,'back') or matches(event,'forward'):
            action = (QAbstractSlider.SliderAction.SliderSingleStepSub if matches(event,'back')
                      else QAbstractSlider.SliderAction.SliderSingleStepAdd)
            self.seek.triggerAction(action)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def seek_key_action(self, action):
        if action != QAbstractSlider.SliderAction.SliderMove.value:
            self.seek.seek_requested.emit(self.seek.sliderPosition())

    def update_position(self, position: int, duration: int) -> None:
        if self.seek.maximum() != duration:
            self.seek.setRange(0, duration)
        if not self.seek.isSliderDown():
            previously_blocked = self.seek.blockSignals(True)
            self.seek.setValue(position)
            self.seek.blockSignals(previously_blocked)
        self.position.setText(f"{ProjectPreviewPanel.time_text(position)} / {ProjectPreviewPanel.time_text(duration)}")

    def show_still(self, image=None, text=""):
        self.held_frame = QPixmap.fromImage(image) if image is not None else QPixmap()
        self.still.setText(text)
        self.video.hide()
        self.still.show()
        self.resize_still()

    def resize_still(self):
        if not self.held_frame.isNull():
            self.still.fit_frame(self.held_frame)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resize_still()

    def show_video(self):
        self.held_frame = QPixmap()
        self.still.clear()
        self.still.hide()
        self.video.show()


class ProjectPreviewPanel(QWidget):
    stop_requested = Signal()
    transport_position_changed = Signal(int, int)
    sampling_changed = Signal(bool)
    fullscreen_seek_requested = Signal(int)
    video_dropped = Signal(str)
    choose_requested = Signal()
    clear_video_requested = Signal()
    preview_video_changed = Signal()
    export_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("projectPreviewPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("dropActive", False)
        self.setAcceptDrops(True)
        self.duration = 0
        self.media_position = 0
        self.pending_preview_path = ""
        self._rendering = False
        self._source_generation = 0
        self.current_frame = None
        self._generation_autoplay=True
        self._tiny_movie = False
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setMuted(False)
        self.audio.setVolume(1.0)
        self.player.setAudioOutput(self.audio)
        self.video = ProjectVideoWidget(self)
        self.fullscreen_window = FullscreenVideoDialog(self)
        self.fullscreen_window.finished.connect(self.restore_embedded_video)
        self.player.setVideoOutput(self.video)
        self.video.video_dropped.connect(self.video_dropped)
        self.video.drag_active_changed.connect(self.set_drop_active)
        self.video.play_requested.connect(self.toggle_playback)
        self.video.fullscreen_requested.connect(self.open_fullscreen)
        for video_output in (self.video, self.fullscreen_window.video):
            video_output.export_frame_requested.connect(self.export_current_frame)
            video_output.copy_frame_requested.connect(self.copy_current_frame)
            video_output.videoSink().videoFrameChanged.connect(self.capture_frame)
        self.fullscreen_window.video.fullscreen_requested.connect(self.fullscreen_window.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)
        self.title = QLabel("No saved project selected")
        self.title.setObjectName("previewTitle")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty = QLabel("Save or open a project, then drop a rendered video here")
        self.empty.setObjectName("previewEmpty")
        self.empty.setStyleSheet("background:#000000;color:#9caeb8;border:0;")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.video_surface=QFrame()
        self.video_surface.setObjectName('projectVideoSurface')
        self.video_surface.setStyleSheet('#projectVideoSurface{background:#000000;border:0;}')
        self.video_surface.setMinimumSize(160,90)
        video_stack = QStackedLayout(self.video_surface)
        video_stack.setStackingMode(QStackedLayout.StackingMode.StackAll)
        video_stack.setContentsMargins(0, 0, 0, 0)
        self.latent_image = PreviewStill()
        for still in (self.latent_image, self.fullscreen_window.still):
            still.export_frame_requested.connect(self.export_current_frame)
            still.copy_frame_requested.connect(self.copy_current_frame)
        self.latent_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.latent_image.setStyleSheet('background:#000000;border:0;')
        self.latent_image.setMinimumSize(0,0)
        self.latent_image.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        self.latent_image.hide();self._static_latent_active=False;self._latent_pixmap=None
        video_stack.addWidget(self.video)
        video_stack.addWidget(self.latent_image)
        video_stack.addWidget(self.empty)
        self.condition_text=QPlainTextEdit();self.condition_text.setReadOnly(True)
        self.condition_text.setFrameShape(QFrame.Shape.NoFrame)
        self.condition_text.setStyleSheet('background:#000000;color:#dce6ec;border:0;padding:8px;')
        self.condition_text.setMinimumSize(0,0)
        self.condition_text.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        self.condition_text.hide();video_stack.addWidget(self.condition_text)
        self.preview_header = QWidget()
        self.preview_header.setObjectName("previewActionHeader")
        self.preview_header.setStyleSheet("#previewActionHeader QToolButton{padding:0;min-height:0}")
        header = QHBoxLayout(self.preview_header)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)
        header.addWidget(self.title, 1)
        layout.addWidget(self.preview_header)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.preview_display = QWidget()
        display_layout = QVBoxLayout(self.preview_display)
        display_layout.setContentsMargins(0, 0, 0, 0)
        display_layout.setSpacing(4)
        display_layout.addWidget(self.video_surface, 1)
        layout.addWidget(self.preview_display, 1)
        self.embedded_transport = QFrame(self.preview_display)
        transport = QVBoxLayout(self.embedded_transport)
        transport.setContentsMargins(3, 0, 3, 2)
        transport.setSpacing(2)
        self.position = QLabel("00:00 / 00:00")
        self.position.setObjectName("videoOverlayTime")
        self.seek = SeekSlider(Qt.Orientation.Horizontal)
        self.seek.setAccessibleName("Seek video")
        self.seek.setRange(0, 0)
        self.seek.seek_requested.connect(self.seek_to)
        transport.addWidget(self.seek)
        self.transport_in_timeline = False
        self.play = QToolButton()
        self.play.clicked.connect(self.toggle_playback)
        self.stop = QToolButton()
        self.stop.setIcon(studio_icon('stop'))
        self.stop.setToolTip("Stop")
        self.stop.setAccessibleName("Stop playback")
        self.stop.clicked.connect(self.stop_playback)
        self.embedded_copy = self.preview_action(self.embedded_transport, "copy-frame", "Copy current frame")
        self.embedded_copy.clicked.connect(self.copy_current_frame)
        self.fullscreen = self.preview_action(self.embedded_transport, "fullscreen", "Fullscreen")
        self.fullscreen.clicked.connect(self.open_fullscreen)
        self.embedded_buttons = QHBoxLayout()
        self.embedded_buttons.addStretch()
        for control in (self.play, self.stop, self.embedded_copy, self.position, self.fullscreen):
            self.embedded_buttons.addWidget(control)
        self.embedded_buttons.addStretch()
        transport.addLayout(self.embedded_buttons)
        self.embedded_cast_strip = QFrame(self.preview_display)
        cast_row = QHBoxLayout(self.embedded_cast_strip)
        cast_row.setContentsMargins(0, 0, 0, 0)
        self.embedded_cast = self.preview_action(self.embedded_cast_strip, "cast", "Cast")
        cast_row.addWidget(self.embedded_cast)
        self.controls_overlay = VideoControlOverlay(
            self.preview_display, self.embedded_cast_strip, self.embedded_transport,
            self.embedded_cast, self.seek, compact=True)
        self.choose = self.add_preview_action("new", "Add video preview")
        self.choose.setToolTip("Attach a video as this project’s preview")
        self.choose.clicked.connect(self.choose_requested)
        self.clear_video = self.add_preview_action("delete", "Clear group video")
        self.clear_video.setToolTip("Detach this group’s video and skip borrowed boundary frames. Keep authored segments, images, and roles.")
        self.clear_video.clicked.connect(self.clear_video_requested)
        self.clear_video.hide()
        self.export = self.add_preview_action("export-project", "Export video")
        self.export.setToolTip("Export the video shown in Video Preview")
        self.export.clicked.connect(self.export_requested)
        self.combined_export = self.add_preview_action('export-project', 'Export combined video or audio')
        self.combined_export.setIcon(QIcon(str(files('ltx_prompt_director').joinpath('assets/shot-bake.svg'))))
        self.combined_export.setToolTip('Export the combined timeline · WebM, MP4, mastering formats or audio only')
        self.combined_export.hide()
        self.player.positionChanged.connect(self.position_changed)
        self.player.durationChanged.connect(self.duration_changed)
        self.player.playbackStateChanged.connect(self.playback_changed)
        self.player.mediaStatusChanged.connect(self.media_status_changed, Qt.ConnectionType.QueuedConnection)
        self.player.errorOccurred.connect(self.media_error)
        from .local_latent_player import LatentFramePlayer
        self.latent_player = LatentFramePlayer(self)
        self.fullscreen_window.play.clicked.connect(self.toggle_playback)
        self.fullscreen_window.stop.clicked.connect(self.stop_playback)
        self.fullscreen_window.seek.seek_requested.connect(self.seek_fullscreen)
        self.clear_project()
        self.set_playing_controls(False)

    def show_conditioning_text(self,name,text):
        self.release_memory_video();self._source_generation+=1
        self._memory_preview = False
        self._initial_media_pending=False;self._static_latent_active=True
        self.player.stop();self.player.setSource(QUrl());self.pending_preview_path=''
        self.current_frame=None;self.title.setText('Conditioning text · '+name)
        self.video.hide();self.latent_image.hide();self.empty.hide()
        # Bound the preview document's paragraph work without changing the
        # authored prompt. Very long paragraphs otherwise make Qt reshaping
        # expensive while a dock is being resized.
        source_text=str(text)
        paragraphs=[]
        for paragraph in source_text.split('\n'):
            paragraphs.append('\n'.join(paragraph[index:index+1000] for index in range(0,len(paragraph),1000)) if len(paragraph)>1000 else paragraph)
        self.condition_text.setProperty('sourceText',source_text)
        self.condition_text.setPlainText('\n'.join(paragraphs));self.condition_text.show()
        self.play.setEnabled(False);self.export.setEnabled(False);self.fullscreen.setEnabled(False)
        self.seek.setRange(0,0)
        self.update_embedded_transport_visibility()

    def show_static_image(self,name,image):
        self.release_memory_video();self._source_generation+=1
        self._memory_preview=False;self._initial_media_pending=False;self._static_latent_active=True
        self._awaiting_render_frame = False
        self.player.stop();self.player.setSource(QUrl());self.pending_preview_path=''
        self.title.setText(name);self._latent_pixmap=QPixmap.fromImage(image)
        self.empty.hide();self.video.hide();self.condition_text.hide();self.latent_image.show();self.latent_image.raise_();self.fit_latent_image()
        self.export.setEnabled(False);self.fullscreen.setEnabled(False)
        self.play.setEnabled(self.transport_in_timeline and self._rendering)
        self.current_frame=image.copy()
        self.update_embedded_transport_visibility()

    def fit_latent_image(self):
        if (self._static_latent_active or self.latent_player.active) and self._latent_pixmap is not None:
            self.latent_image.fit_frame(self._latent_pixmap)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        QTimer.singleShot(0,self.fit_latent_image)

    def use_timeline_transport(self):
        self.transport_in_timeline = True
        self.embedded_play = QToolButton(self.embedded_transport)
        self.embedded_stop = QToolButton(self.embedded_transport)
        self.embedded_play.clicked.connect(self.play.click)
        self.embedded_stop.clicked.connect(self.stop.click)
        self.embedded_stop.setIcon(self.stop.icon())
        self.embedded_stop.setToolTip(self.stop.toolTip())
        self.embedded_stop.setAccessibleName(self.stop.accessibleName())
        row = self.embedded_buttons
        row.replaceWidget(self.play, self.embedded_play)
        row.replaceWidget(self.stop, self.embedded_stop)
        for button in (self.embedded_play, self.embedded_stop):
            self.controls_overlay.watch(button)
        self.update_embedded_transport_visibility()
        self.set_playing_controls(False)

    def add_preview_action(self, icon_name, label):
        button = self.preview_action(self.preview_header, icon_name, label)
        self.preview_header.layout().addWidget(button)
        return button

    @staticmethod
    def preview_action(parent, icon_name, label):
        button = QToolButton(parent)
        button.setFixedSize(28, 28)
        button.setIconSize(QSize(17, 17))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setIcon(toolbar_icon(icon_name))
        button.setToolTip(label)
        button.setAccessibleName(label)
        return button

    def set_export_bake(self, bake):
        self.export.setToolTip("Export the shot under the playhead" if bake else "Export the video shown in Video Preview")
        self.export.setAccessibleName("Export video")

    def set_rendering(self,rendering):
        if rendering and self._rendering and self._tiny_movie:
            # Progress notifications must not pause or reset an active sample.
            return
        if not rendering and self._tiny_movie:
            self.end_tiny_movie()
        self._rendering=bool(rendering)
        if rendering:
            self._initial_media_pending=False;self._initial_media_autoplay=False
            self.player.pause();self.player.setLoops(QMediaPlayer.Loops.Once)
            self.set_playing_controls(False)
        for control in (self.play, self.stop):
            control.setVisible(self.transport_in_timeline or not rendering)
        for control in (self.choose, self.export, self.fullscreen):
            control.setVisible(not rendering)
        self.update_embedded_transport_visibility()
        self.sampling_changed.emit(bool(rendering))
        if rendering and self.fullscreen_window.isVisible():self.fullscreen_window.reject()

    def update_embedded_transport_visibility(self):
        has_video = self.latent_player.active or (self.duration > 0 and (
            self._memory_preview or bool(self.pending_preview_path and self.player.source().isLocalFile())))
        visible = not self._rendering and has_video
        self.seek.setVisible(visible)
        self.position.setVisible(visible)
        self.controls_overlay.set_available(bottom=visible)

    @property
    def current_frame(self):
        """Read back decoder pixels only for capture, casting or a held frame."""
        pending = self._capture_candidate
        if pending is not None:
            self._capture_candidate = None
            generation, frame = pending
            if generation == self._source_generation:
                from .video_runtime import video_frame_image
                image = video_frame_image(frame)
                if not image.isNull():
                    self._captured_image = image
        return self._captured_image

    @current_frame.setter
    def current_frame(self, image):
        self._capture_candidate = None
        self._captured_image = image

    @Slot()
    def capture_frame(self):
        latent = getattr(self, 'latent_player', None)
        if latent is not None and latent.active:
            return
        if self._static_latent_active and not self._awaiting_render_frame:
            return
        if self._initial_media_pending:
            return
        # Poll the active sink. Queued notifications may describe retired frames
        # or the other video surface after switching fullscreen.
        sink = self.player.videoSink()
        frame = sink.videoFrame() if sink is not None else QVideoFrame()
        if not frame.isValid():
            return
        self._capture_candidate = self._source_generation, frame
        if self._awaiting_render_frame:
            self._awaiting_render_frame = False
            self._static_latent_active = False
            self.latent_image.hide()
            self.empty.hide()
            self.video.show()
        if self.fullscreen_window.isVisible() and not self.fullscreen_window.still.isHidden():
            self.fullscreen_window.show_video()

    def hold_render_frame(self):
        if self.current_frame is not None and not self.current_frame.isNull():
            self._latent_pixmap = QPixmap.fromImage(self.current_frame)
        if self._latent_pixmap is not None and not self._latent_pixmap.isNull():
            self._static_latent_active = True
            self._awaiting_render_frame = True
            self.latent_image.show()
            self.latent_image.raise_()
            self.fit_latent_image()
            if self.fullscreen_window.isVisible() and self.current_frame is not None:
                self.fullscreen_window.show_still(self.current_frame)

    def frame_available(self) -> bool:
        if self.current_frame is not None and not self.current_frame.isNull():
            return True
        QMessageBox.information(self, "Video Frame", "No video frame is available yet.")
        return False

    def project_frame(self):
        """Size a copied or exported frame to the project's presentation canvas."""
        from PySide6.QtGui import QImage

        frame = self.current_frame
        owner = self.parentWidget()
        while owner is not None and not hasattr(owner, 'conditioning_encoder_size'):
            owner = owner.parentWidget()
        if owner is None:
            return frame
        size = QSize(*owner.conditioning_encoder_size())
        if frame.size() == size:
            return frame
        fitted = frame.scaled(size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        if fitted.size() == size:
            return fitted
        canvas = QImage(size, QImage.Format.Format_RGB32)
        canvas.fill(Qt.GlobalColor.black)
        painter = QPainter(canvas)
        painter.drawImage((size.width() - fitted.width()) // 2, (size.height() - fitted.height()) // 2, fitted)
        painter.end()
        return canvas

    def export_current_frame(self) -> None:
        if not self.frame_available():
            return
        source = Path(self.player.source().toLocalFile())
        stem = source.stem or "video"
        suggested = f"{stem}_{self.player.position():010d}ms.png"
        owner = self.window()
        while owner is not None and not hasattr(owner, "next_export_path"):
            owner = owner.parent()
        if owner is None:
            return
        path = owner.next_export_path(suggested)
        if not self.project_frame().save(str(path)):
            owner._reserved_exports.discard(str(path))
            QMessageBox.warning(self, "Export Current Frame", "The current frame could not be saved.")
            return
        owner.record_export(path)
        self.show_player_message(f"Exported frame to {path.name}")

    def copy_current_frame(self) -> None:
        if not self.frame_available():
            return
        QApplication.clipboard().setImage(self.project_frame())
        self.show_player_message("Copied current frame to the clipboard")

    def show_player_message(self, message: str) -> None:
        window = self.window()
        if isinstance(window, QMainWindow):
            window.statusBar().showMessage(message, 3500)

    def dragEnterEvent(self, event) -> None:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if not getattr(self,"_rendering",False) and self.choose.isEnabled() and len(urls) == 1 and urls[0].isLocalFile() and Path(urls[0].toLocalFile()).suffix.lower() in ProjectVideoWidget.VIDEO_SUFFIXES:
            self.set_drop_active(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:
        self.dragEnterEvent(event)

    def dragLeaveEvent(self, event) -> None:
        self.set_drop_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self.set_drop_active(False)
        self.video_dropped.emit(event.mimeData().urls()[0].toLocalFile())
        event.acceptProposedAction()

    def set_drop_active(self, active: bool) -> None:
        self.setProperty("dropActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    @staticmethod
    def time_text(milliseconds: int) -> str:
        total = max(0, int(milliseconds) // 1000)
        return f"{total // 60:02d}:{total % 60:02d}"

    def end_tiny_movie(self):
        if self._tiny_movie:
            self._tiny_movie = False
            self._initial_media_pending = self._initial_media_autoplay = False
            self.player.pause()
            self.player.setLoops(QMediaPlayer.Loops.Once)

    def release_memory_video(self):
        self.end_tiny_movie()
        self.latent_player.close()
        if getattr(self, "_memory_buffer", None) is not None:
            self.player.stop()
            self.player.setSource(QUrl())
            self._memory_buffer.close()
            self._memory_buffer.deleteLater()
            self._memory_buffer = None

    def set_memory_video(self, name: str, data: bytes, position: int = 0, autoplay: bool = True) -> None:
        self.clear_project(preserve_frame=self._memory_preview)
        self.title.setText(name)
        self._memory_preview = True
        self._initial_media_position = max(0,position)
        self._initial_media_autoplay = autoplay
        self._initial_media_pending = True
        self.pending_preview_path = ""
        self._memory_buffer = QBuffer(self)
        self._memory_buffer.setData(data)
        self._memory_buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.player.setAudioOutput(self.audio)
        self.player.setSourceDevice(self._memory_buffer, QUrl("ram-preview.webm"))
        self.choose.setEnabled(True);self.export.setEnabled(True)
        self.empty.setText("Loading continuous RAM preview…")

    def set_project(self, name: str, video_path: str = "", *, preserve_frame: bool = False) -> None:
        if preserve_frame:
            self.hold_render_frame()
        else:
            self._awaiting_render_frame = False
            self._static_latent_active=False;self.latent_image.hide()
            self._latent_pixmap = None
        self.condition_text.hide();self.play.setEnabled(True)
        self.release_memory_video()
        self._generation_preview_active = False
        self._memory_preview = False
        self._initial_media_pending = False
        self.title.setText(name)
        self.choose.setEnabled(True)
        self.pending_preview_path = video_path
        self.preview_video_changed.emit()
        self._source_generation += 1
        generation = self._source_generation
        path = Path(video_path)
        candidate = bool(video_path and path.suffix.casefold() in ProjectVideoWidget.VIDEO_SUFFIXES)
        same_path = candidate and self.player.source().toLocalFile() == video_path
        previous_stamp = getattr(self, '_preview_file_stamp', None)

        if not same_path:
            self.player.stop()
            self.current_frame = None
            self.player.setSource(QUrl())
        if not candidate:
            self.video.hide()
            self.empty.setText("Drop a rendered video here\nor use Add Video")
            self.empty.show()
            self.export.setEnabled(False)
            self.fullscreen.setEnabled(False)
            return

        self.export.setEnabled(True)
        if not same_path:
            self.video.setVisible(preserve_frame)
            self.empty.setText("Loading saved video preview…" if self.isVisible()
                               else "Saved video preview loads when this panel opens")
            self.empty.setVisible(not self._static_latent_active)
            self.fullscreen.setEnabled(False)

        def file_stamp():
            stat = path.stat()
            return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

        def ready(stamp):
            if generation != self._source_generation:
                return
            self._preview_file_stamp = stamp
            if same_path and stamp == previous_stamp:
                return
            if same_path:
                self.player.stop()
                self.current_frame = None
                self.player.setSource(QUrl())
            self.load_project_video(video_path, generation)

        def failed(_message):
            if generation == self._source_generation:
                self.media_error()

        owner = self.window()
        if hasattr(owner, 'start_disk_job'):
            owner.start_disk_job(file_stamp, (), ready, failed, activity=False, allow_close_on_error=True)
        elif not same_path:
            QTimer.singleShot(0, lambda: self.load_project_video(video_path, generation))

    def load_project_video(self, path: str, generation: int) -> None:
        """Give the media backend the URL after the panel is ready."""
        if generation != self._source_generation or not self.isVisible():
            return
        url = QUrl.fromLocalFile(path)
        if self.player.source() == url:
            return
        self._initial_media_pending = True
        self.player.setAudioOutput(self.audio)
        self.player.setSource(url)

    def set_preview_visible(self, visible: bool) -> None:
        if self.latent_player.active:
            self.latent_player.set_playing(visible and self._generation_autoplay)
            return
        if self._rendering:
            if self._tiny_movie:
                self._initial_media_autoplay = visible and self._generation_autoplay
                if self._initial_media_autoplay:
                    self.player.play()
                    return
            self.player.pause()
            return
        if visible:
            pending = getattr(self, "pending_preview_path", "")
            if pending and Path(pending).suffix.casefold() in ProjectVideoWidget.VIDEO_SUFFIXES and not self.player.source().isLocalFile():
                QTimer.singleShot(0, lambda p=pending, token=self._source_generation: self.load_project_video(p, token))
        else:
            self.player.pause()

    def media_error(self, *_args) -> None:
        if self.latent_player.active:return
        if self._static_latent_active:
            self.latent_image.show()
            self.latent_image.raise_()
            return
        self.player.stop()
        self.current_frame = None
        self.player.setSource(QUrl())
        self.video.hide()
        self.empty.setText("Saved video preview could not be loaded\nDrop a replacement video here")
        self.empty.show()
        self.export.setEnabled(False)
        self.fullscreen.setEnabled(False)

    def clear_project(self, *, preserve_frame=False) -> None:
        self.pending_preview_path = ''
        if preserve_frame:
            self.hold_render_frame()
        else:
            self._awaiting_render_frame = False
            self._latent_pixmap = None
            self._static_latent_active = False
            self.latent_image.hide()
        self.condition_text.hide()
        self.play.setEnabled(True)
        self.release_memory_video()
        self._generation_preview_active = False
        self._memory_preview = False
        self._initial_media_pending = False
        self._source_generation += 1
        if self.player.playbackState() != QMediaPlayer.PlaybackState.StoppedState:
            self.player.stop()
        if not preserve_frame:
            self.current_frame = None
        if not self.player.source().isEmpty():
            self.player.setSource(QUrl())
        self.title.setText("No saved project selected")
        self.video.hide()
        self.empty.setText("Save or open a project, then drop a rendered video here")
        self.empty.setVisible(not self._awaiting_render_frame)
        self.choose.setEnabled(False)
        self.export.setEnabled(False)
        self.fullscreen.setEnabled(False)
        self.seek.setRange(0, 0)
        self.position.setText("00:00 / 00:00")
        self.update_embedded_transport_visibility()

    def toggle_playback(self) -> None:
        if getattr(self,"_rendering",False):return
        # Only the first load may initialize playback; buffered/seek events must
        # never undo the user's pause or stop a replay at position zero.
        self._initial_media_pending = False
        if self.latent_player.active:
            self._generation_autoplay = not self.latent_player.playing
            self.latent_player.set_playing(self._generation_autoplay)
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            if getattr(self,'_generation_preview_active',False):self._generation_autoplay=False
            self.player.pause()
        else:
            if getattr(self,'_generation_preview_active',False):self._generation_autoplay=True
            if self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia or (self.duration and self.player.position() >= self.duration):
                self.player.setPosition(0)
            self.player.play()

    def seek_to(self, position: int) -> None:
        if self.latent_player.active:
            self.latent_player.seek(position)
            return
        if self.duration > 0:
            self.player.setPosition(max(0, min(position, self.duration)))

    def seek_fullscreen(self, position):
        if self.transport_in_timeline:
            self.fullscreen_seek_requested.emit(position)
        else:
            self.seek_to(position)

    def stop_playback(self):
        if self.transport_in_timeline:
            self.stop_requested.emit()
        else:
            self._initial_media_pending = False
            if self.latent_player.active:
                self.latent_player.set_playing(False)
            else:
                self.player.pause()
            self.seek_to(0)

    def duration_changed(self, duration: int) -> None:
        if self._rendering:return
        self.duration = max(0, duration)
        self.update_embedded_transport_visibility()
        self.position_changed(self.player.position())

    def media_status_changed(self, status) -> None:
        if self.latent_player.active or status != self.player.mediaStatus():return
        if status in {QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia}:
            self.empty.hide()
            audio_only = self.pending_preview_path and Path(self.pending_preview_path).suffix.lower() in {'.wav','.flac','.mp3','.ogg','.m4a','.aac'}
            self.video.setVisible(not audio_only and (not self._static_latent_active or self._awaiting_render_frame))
            if audio_only:
                self.empty.setText('Audio ready · use playback controls')
                self.empty.show()
            if getattr(self, '_awaiting_render_frame', False):
                self.latent_image.show()
                self.latent_image.raise_()
            self.fullscreen.setEnabled(True)
            self.update_embedded_transport_visibility()
            if not getattr(self, "_initial_media_pending", False):return
            self._initial_media_pending = False
            if self._tiny_movie:
                if self._initial_media_autoplay and self.isVisible():
                    self.player.play()
                else:
                    self.player.pause()
            elif getattr(self, "_memory_preview", False) or getattr(self,'_generation_preview_active',False):
                self.player.setPosition(min(self.duration,self._initial_media_position) if self._initial_media_autoplay else min(self.duration,max(1,self._initial_media_position)))
                if self._initial_media_autoplay:self.player.play()
                else:self.player.pause()
            else:
                self.player.setPosition(1)
                self.player.pause()

    def position_changed(self, position: int) -> None:
        if self._rendering:return
        self.media_position = position
        if not self.transport_in_timeline:
            self.update_embedded_position(position, self.duration)
            self.fullscreen_window.update_position(position, self.duration)
        self.transport_position_changed.emit(position, self.duration)

    def update_embedded_position(self, position, duration):
        if self.seek.maximum() != duration:
            self.seek.setRange(0, duration)
        if not self.seek.isSliderDown():
            self.seek.setValue(position)
        self.position.setText(f"{self.time_text(position)} / {self.time_text(duration)}")
        self.position.setToolTip(f"{self.time_text(max(0, duration - position))} remaining")

    def playback_changed(self, state) -> None:
        QTimer.singleShot(0,self.sync_playing_controls)

    def sync_playing_controls(self):
        if self._rendering:return
        state=self.player.playbackState()
        if hasattr(self, 'latent_player') and self.latent_player.active:return
        playing=state == QMediaPlayer.PlaybackState.PlayingState
        owner=getattr(self,'timeline_owner',self.window())
        shots=getattr(owner,'shot_sequence_panel',None)
        if shots is not None and shots.owns_preview and (shots._installing or shots._waiting_position):
            playing=shots._desired_playing
        audio=getattr(owner,'audio_panel',None)
        if getattr(owner,'_editing_preview',False) and audio is not None and audio.transport.playing:playing=True
        self.set_playing_controls(playing)

    def set_playing_controls(self, playing):
        if self._rendering:playing=False
        label = "Pause" if playing else "Play"
        icon = studio_icon('pause' if playing else 'play')
        buttons = [self.play, self.fullscreen_window.play]
        if self.transport_in_timeline:
            buttons.append(self.embedded_play)
        for button in buttons:
            button.setIcon(icon)
            keys = 'Space / K' if button is self.fullscreen_window.play else 'Space' if self.transport_in_timeline else ''
            button.setToolTip(f'{label} ({keys})' if keys else label)
            button.setAccessibleName(label)

    def fullscreen_changed(self, fullscreen: bool) -> None:
        self.fullscreen.setToolTip("Exit Fullscreen" if fullscreen else "Fullscreen")

    def open_fullscreen(self) -> None:
        if self._rendering or not self.fullscreen.isEnabled():
            return
        if self.fullscreen_window.isVisible():
            self.fullscreen_window.reject()
            return
        self.player.setVideoSink(self.fullscreen_window.video.videoSink())
        if self.empty.isVisible() and self._memory_preview:
            self.fullscreen_window.show_still(text=self.empty.text())
        elif self._static_latent_active and self.current_frame is not None:
            self.fullscreen_window.show_still(self.current_frame)
        else:
            self.fullscreen_window.show_video()
        self.fullscreen_window.showFullScreen()
        self.transport_position_changed.emit(self.media_position, self.duration)
        self.fullscreen_changed(True)

    def restore_embedded_video(self, *_args) -> None:
        position = self.player.position()
        self.player.setVideoOutput(self.video)
        self.player.setPosition(position)
        self.fullscreen_changed(False)
        if self.latent_player.active:self.latent_player.present()

class CatalogMediaViewer(QDialog):
    """Lightbox for originals with the same player as the project preview."""

    def __init__(self, owner, entries, index=0):
        super().__init__(owner)
        self.owner, self.entries, self.index = owner, entries, index
        self.setObjectName("catalogLightbox")
        self.setWindowTitle("Media Catalog Viewer")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.resize(1000, 720)
        layout = QVBoxLayout(self)
        tools = QHBoxLayout()
        previous = ActionButton("← Previous")
        previous.clicked.connect(lambda: self.navigate(-1))
        following = ActionButton("Next →")
        following.clicked.connect(lambda: self.navigate(1))
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        tools.addWidget(previous)
        tools.addWidget(self.caption, 1)
        tools.addWidget(following)
        close = ActionButton("✕ Close")
        close.clicked.connect(self.close)
        tools.addWidget(close)
        layout.addLayout(tools)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setMinimumSize(1, 1)
        self.image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.image.installEventFilter(self)
        self.image.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.image.customContextMenuRequested.connect(self.image_menu)
        layout.addWidget(self.image, 1)
        self.video = ProjectPreviewPanel(self)
        self.video.choose.hide()
        self.video.setAcceptDrops(False)
        for output in (self.video.video, self.video.fullscreen_window.video):
            output.setAcceptDrops(False)
        self.video.export_requested.connect(self.export_original)
        layout.addWidget(self.video, 1)
        self.audio_player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.audio_player.setAudioOutput(self.audio_output)
        self.audio_play = ActionButton('Play audio')
        self.audio_play.clicked.connect(self.toggle_audio)
        self.audio_player.playbackStateChanged.connect(lambda state: self.audio_play.setText(
            'Pause audio' if state == QMediaPlayer.PlaybackState.PlayingState else 'Play audio'))
        self.audio_player.errorOccurred.connect(lambda error, message: self.details.setText(message))
        layout.addWidget(self.audio_play)
        self.details = QLabel()
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        self.original = QPixmap()
        self.show_entry()

    def navigate(self, direction):
        self.index = (self.index + direction) % len(self.entries)
        self.show_entry()

    def keyPressEvent(self, event):
        if event.key() in {Qt.Key.Key_Left, Qt.Key.Key_Right}:
            self.navigate(-1 if event.key() == Qt.Key.Key_Left else 1)
            event.accept()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.image and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self.update_image)
        return super().eventFilter(watched, event)

    def toggle_audio(self):
        if self.audio_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.audio_player.pause()
        else:
            self.audio_player.play()

    def show_entry(self):
        from .catalog import catalog_audio
        self.audio_player.stop()
        self.audio_player.setSource(QUrl())
        self.video.fullscreen_window.reject()
        self.video.clear_project()
        entry = self.entries[self.index]
        self.caption.setText(f"{entry['name']} · {self.index + 1} / {len(self.entries)}")
        self.details.setText(" · ".join(entry.get("tags", [])) + "\n" + entry.get("description", ""))
        path = Path(entry['path'])
        is_video = path.suffix.lower() in ProjectVideoWidget.VIDEO_SUFFIXES
        is_audio = catalog_audio(path)
        self.audio_play.setVisible(is_audio)
        self.image.setVisible(not is_video and not is_audio)
        self.video.setVisible(is_video)
        self.original = QPixmap()
        if is_audio:
            self.audio_player.setSource(QUrl.fromLocalFile(str(path)))
        elif is_video:
            self.video.set_project(entry['name'], str(path))
            self.video.choose.setEnabled(False)
            self.video.set_preview_visible(True)
        else:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            self.original = QPixmap.fromImage(reader.read())
            self.update_image()

    def update_image(self):
        if self.original.isNull():
            self.image.setText("Image unavailable")
        else:
            self.image.setPixmap(self.original.scaled(self.image.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "original"):
            QTimer.singleShot(0, self.update_image)

    def showEvent(self, event):
        super().showEvent(event)
        self.video.set_preview_visible(self.video.isVisible())
        QTimer.singleShot(0, self.update_image)

    def image_menu(self, point):
        menu = QMenu(self)
        menu.addAction(MENU_TEXT['catalogmediaviewer_export_image'], self.export_original)
        action = menu.addAction(MENU_TEXT['catalogmediaviewer_copy_image_to_clipboard'], lambda: QApplication.clipboard().setPixmap(self.original))
        action.setEnabled(not self.original.isNull())
        menu.exec(self.image.mapToGlobal(point))

    def export_original(self):
        source = Path(self.entries[self.index]['path'])
        if not source.is_file():
            QMessageBox.warning(self, "Export Media", "The original media file is unavailable.")
            return
        target = self.owner.next_export_path(source.name)
        owner = self.owner
        owner.start_disk_job(shutil.copy2, (source, target), lambda _result: owner.record_export(target),
                             lambda message: owner.export_failed(target, message), serialized=True)

    def done(self, result):
        self.video.fullscreen_window.reject()
        self.video.clear_project()
        super().done(result)

    def closeEvent(self, event):
        self.video.fullscreen_window.reject()
        self.video.clear_project()
        super().closeEvent(event)


class MagicSpinner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.angle = 0
        self.scale_factor = 1.0
        self.set_scale(1.0)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance)
        self.timer.start(45)

    def advance(self) -> None:
        self.angle = (self.angle + 8) % 360
        self.update()

    def set_scale(self, scale: float) -> None:
        self.scale_factor = max(.75, min(2.0, scale))
        side = round(150 * self.scale_factor)
        self.setFixedSize(side, side)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = self.scale_factor
        center = self.rect().center()
        painter.translate(center)
        painter.rotate(self.angle)
        for index in range(10):
            painter.save()
            painter.rotate(index * 36)
            alpha = 55 + index * 20
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(90, 176, 235, min(255, alpha)))
            painter.drawEllipse(QRectF(-4 * scale, -61 * scale, 8 * scale, 18 * scale))
            painter.restore()
        painter.rotate(-self.angle)
        painter.setPen(QPen(QColor("#d9efff"), 3 * scale))
        painter.setBrush(QColor("#27343c"))
        painter.drawRoundedRect(QRectF(-31 * scale, -23 * scale, 62 * scale, 46 * scale), 8 * scale, 8 * scale)
        painter.setPen(QPen(QColor("#79c8ff"), 2 * scale))
        for x in (-19, 0, 19):
            painter.drawLine(round(x * scale), round(-16 * scale), round((x + 8) * scale), round(-6 * scale))
            painter.drawLine(round((x + 8) * scale), round(-6 * scale), round(x * scale), round(4 * scale))
        painter.setPen(QColor("#fff2a8"))
        painter.setFont(self.font())
        painter.drawText(QRectF(-30 * scale, 6 * scale, 60 * scale, 15 * scale), Qt.AlignmentFlag.AlignCenter, "DIRECTING")


class MagicBuildOverlay(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("magicOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet("#magicOverlay{background:rgba(5,8,10,205)} #magicOverlayPanel{background:#20282c;border:2px solid #4f83ae;border-radius:12px}")
        layout = QVBoxLayout(self)
        self.panel = QFrame(self)
        self.panel.setObjectName("magicOverlayPanel")
        self.panel_layout = QVBoxLayout(self.panel)
        self.spinner = MagicSpinner(self.panel)
        self.spinner.timer.stop()
        self.panel_layout.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel("✦ Magic Build is directing your sequence")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setObjectName("magicOverlayTitle")
        self.detail = QLabel("Analyzing frames and directing motion…")
        self.detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail.setWordWrap(True)
        self.attempt = QLabel("")
        self.attempt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.attempt.setObjectName("muted")
        self.panel_layout.addWidget(self.title)
        self.panel_layout.addWidget(self.detail)
        self.panel_layout.addWidget(self.attempt)
        self.live_stream = LiveOutputPane(self.panel, collapsible=False)
        self.panel_layout.addWidget(self.live_stream, 1)
        layout.addWidget(self.panel, 1, Qt.AlignmentFlag.AlignCenter)
        scale = parent.settings.value("ui_text_scale", 100, int) / 100 if parent and hasattr(parent, "settings") else 1.0
        self.set_scale(scale)
        self.hide()

    def set_scale(self, scale: float) -> None:
        scale = max(.75, min(2.0, scale))
        self.panel.setMinimumSize(0, 0)
        self.panel.setMaximumSize(round(1100 * scale), round(720 * scale))
        self.panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.layout().setContentsMargins(round(12 * scale), round(12 * scale), round(12 * scale), round(12 * scale))
        self.panel_layout.setContentsMargins(round(18 * scale), round(12 * scale), round(18 * scale), round(14 * scale))
        self.spinner.set_scale(scale)

    def update_attempt(self, current: int, total: int, detail: str) -> None:
        self.detail.setText(detail)
        self.attempt.setText(f"Attempt {current} of {total}" if total > 1 else "")

    def show_overlay(self) -> None:
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.spinner.timer.start(45)
        self.show()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self.grabKeyboard()

    def hide_overlay(self) -> None:
        self.releaseKeyboard()
        self.spinner.timer.stop()
        self.hide()

    def mousePressEvent(self, event) -> None:
        event.accept()

    def keyPressEvent(self, event) -> None:
        event.accept()


class TimelineRuler(QWidget):
    bake_marker_requested = Signal(QPoint, float, int)
    bake_options = None
    scrub_started=Signal()
    scrub_requested=Signal(float)
    scrub_finished=Signal()

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.offset = 0
        self.scale = 65
        self.playhead = None
        self.gaps=[]
        self._scrubbing=False
        self.snapper = lambda value: value
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip('Drag to scrub rendered video and audio, or preview the conditioning segment.')
        self.setFixedHeight(28)
        from .shot_timeline import BakeMarkerDrag
        self.bake_drag = BakeMarkerDrag(self, lambda: self.bake_options() if self.bake_options else None,
            lambda: round(self.tile_times[-1] * FPS) if getattr(self, 'tile_times', ()) else 0,
            self.x_at, self.time_at, self.height)

    def set_tiles(self, timeline, durations):
        self.timeline = timeline
        self.tile_times = [0., *accumulate(durations)]

    def _tile_rect(self, row):
        return self.timeline.visualItemRect(self.timeline.item(row))

    def _origin(self):
        return self.mapFromGlobal(self.timeline.viewport().mapToGlobal(QPoint())).x()

    def x_at(self, seconds):
        times = getattr(self, 'tile_times', ())
        if len(times) < 2 or self.timeline.count() != len(times)-1:
            return seconds * self.scale - self.offset
        row = min(len(times)-2, max(0, bisect_right(times, seconds)-1))
        rect = self._tile_rect(row)
        duration = times[row+1]-times[row]
        if seconds > times[-1]:
            return self._origin() + rect.right()+1 + (seconds-times[-1])*self.scale
        fraction = (seconds-times[row])/duration if duration > 0 else 0
        return self._origin() + rect.left() + fraction*rect.width()

    def time_at(self, x):
        return next(self.times_at((x,)))

    def times_at(self, pixels):
        """Map ascending sample positions, reading each crossed tile's geometry once."""
        times = getattr(self, 'tile_times', ())
        if len(times) < 2 or self.timeline.count() != len(times)-1:
            for x in pixels:
                yield max(0., (x+self.offset)/self.scale)
            return
        origin = self._origin()
        last = len(times) - 2
        row = None
        for pixel in pixels:
            x = pixel - origin
            if row is None:
                low, high = 0, last
                while low < high:
                    mid = (low + high) // 2
                    if x >= self._tile_rect(mid).right() + 1:
                        low = mid + 1
                    else:
                        high = mid
                row = low
                rect = self._tile_rect(row)
            while row < last and x >= rect.right() + 1:
                row += 1
                rect = self._tile_rect(row)
            if row == last and x > rect.right() + 1:
                yield times[-1] + (x - rect.right() - 1) / self.scale
            else:
                fraction = max(0., min(1., (x - rect.left()) / max(1, rect.width())))
                yield times[row] + fraction * (times[row+1] - times[row])

    def contextMenuEvent(self, event):
        times = getattr(self, 'tile_times', ())
        if self.bake_options and times:
            self.bake_marker_requested.emit(event.globalPos(), self.time_at(event.pos().x()), round(times[-1] * FPS))
        else:
            super().contextMenuEvent(event)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._scrubbing=True;self.scrub_started.emit();self.grabMouse()
            self.scrub_requested.emit(self.snapper(self.time_at(event.position().x())));event.accept()
        else:super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if self._scrubbing:
            self.scrub_requested.emit(self.snapper(self.time_at(event.position().x())));event.accept()
        else:super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if self._scrubbing and event.button()==Qt.MouseButton.LeftButton:
            self.scrub_requested.emit(self.snapper(self.time_at(event.position().x())))
            self._scrubbing=False;self.releaseMouse();self.scrub_finished.emit();event.accept()
        else:super().mouseReleaseEvent(event)

    def set_playhead(self, seconds):
        previous = self.playhead
        self.playhead = seconds
        if previous == seconds or not self.isVisible():
            return
        if previous is not None:
            x = round(self.x_at(previous))
            self.update(x-2, 0, 5, self.height())
        x = round(self.x_at(seconds))
        self.update(x-2, 0, 5, self.height())

    def set_offset(self, value: int) -> None:
        self.offset = value
        self.update()

    def set_scale(self, value: float) -> None:
        self.scale = max(0.000001, float(value))
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#17191a"))
        painter.setFont(self.font())
        scale = max(0.000001, float(self.scale))
        visible_start = self.time_at(-30)
        visible_end = self.time_at(self.width()+30)
        label_width = painter.fontMetrics().horizontalAdvance(f"{math.ceil(visible_end)}.00") + 8
        minimum_interval = max(1, math.ceil(label_width / scale))
        magnitude = 10 ** math.floor(math.log10(minimum_interval))
        label_interval = next(step * magnitude for step in (1, 2, 5, 10) if step * magnitude >= minimum_interval)
        first_second = max(0, math.floor(visible_start / label_interval) * label_interval)
        for second in range(first_second, math.ceil(visible_end) + label_interval, label_interval):
            x = round(self.x_at(second))
            painter.setPen(QPen(QColor("#303538")))
            painter.drawLine(x, 12, x, 24)
            painter.setPen(QColor("#ff5757") if second == 0 else QColor("#788186"))
            from .studio_ui import timeline_frames
            label = f'{round(second*24)}f' if timeline_frames(self.window()) else ("0" if second == 0 else f"{second}.00")
            painter.drawText(x + 4, 16, label)
        if self.playhead is not None:
            x = round(self.x_at(self.playhead))
            painter.setPen(QPen(QColor('#ffce75'), 2))
            painter.drawLine(x, 0, x, self.height())
        times = getattr(self, 'tile_times', ())
        if self.bake_options and times:
            from .shot_timeline import paint_bake_markers
            paint_bake_markers(painter, self.bake_drag.preview(self.bake_options()), round(times[-1] * FPS), self.x_at, self.height())


class ResizeHandle(QFrame):
    preview = Signal(float)
    started = Signal()
    finished = Signal()

    def __init__(self, duration: float, pixels_per_second: int):
        super().__init__()
        self.duration = duration
        self.start_duration = duration
        self.start_x: float | None = None
        self.pixels_per_second = pixels_per_second
        self.start_scale = pixels_per_second
        self.snapper = lambda value: value
        self.setObjectName("resizeHandle")
        # Keep a comfortable hit target while drawing only a slim dotted grip.
        self.setFixedWidth(12)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("Drag to resize segment")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.start_x is not None
        color = QColor("#b9e7ff") if active else QColor("#84aabd") if self.underMouse() else QColor("#52636c")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        diameter = 3.0
        spacing = 7.0
        center_x = self.width() / 2
        center_y = self.height() / 2
        for index in range(-3, 4):
            painter.drawEllipse(QRectF(center_x - diameter / 2, center_y + index * spacing - diameter / 2, diameter, diameter))

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_x = event.globalPosition().x()
            self.start_duration = self.duration
            self.start_scale = max(0.000001, self.pixels_per_second)
            self.started.emit()
            self.grabMouse()
            self.update()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.start_x is not None:
            value = max(MIN_DURATION, self.snapper(self.start_duration + (event.globalPosition().x() - self.start_x) / self.start_scale))
            if value != self.duration:
                self.preview.emit(value)
            event.accept()

    def mouseReleaseEvent(self, event):
        if self.start_x is not None:
            self.start_x = None
            self.releaseMouse()
            self.update()
            self.finished.emit()
            event.accept()


class TimelineHeightHandle(QFrame):
    height_changed = Signal(int)
    finished = Signal()

    def __init__(self, current_height: int):
        super().__init__()
        self.current_height = current_height
        self.start_height = current_height
        self.start_y: float | None = None
        self.scale_factor = 1.0
        self.setObjectName("timelineHeightHandle")
        self.set_scale(1.0)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setToolTip("Drag down to enlarge timeline previews")

    def set_scale(self, scale: float) -> None:
        self.scale_factor = max(.75, min(2.0, scale))
        self.setFixedHeight(round(14 * self.scale_factor))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.start_y is not None
        color = QColor("#9fd8fa") if active else QColor("#71838d") if self.underMouse() else QColor("#4f5c63")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        diameter = max(3.0, 3.2 * self.scale_factor)
        spacing = 8 * self.scale_factor
        center_x = self.width() / 2
        center_y = self.height() / 2
        for index in range(-3, 4):
            painter.drawEllipse(QRectF(center_x + index * spacing - diameter / 2, center_y - diameter / 2, diameter, diameter))

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_y = event.globalPosition().y()
            self.start_height = self.current_height
            self.grabMouse()
            self.update()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.start_y is not None:
            value = max(122, min(430, int(self.start_height + event.globalPosition().y() - self.start_y)))
            self.current_height = value
            self.height_changed.emit(value)
            event.accept()

    def mouseReleaseEvent(self, event):
        if self.start_y is not None:
            self.start_y = None
            self.releaseMouse()
            self.update()
            self.finished.emit()
            event.accept()


class ConditioningTilePreview(QLabel):
    """Fill the available tile space without enlarging the overview strip."""

    def sizeHint(self):
        return QSize(1, 1)

    def minimumSizeHint(self):
        return QSize(1, 1)

    def heightForWidth(self, width):
        # QLabel reinstates height-for-width after text/font changes. Keep its
        # paragraph length out of the scroll area's minimum-height calculation.
        return 1


class ConditioningPreview(ConditioningTilePreview):
    """Fit the original preview into the space left by a tile's header/footer."""

    def __init__(self, pixmap: QPixmap):
        super().__init__()
        self.source_pixmap = pixmap
        self.setObjectName("conditioningPreview")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(1, 1)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setPixmap(self.source_pixmap.scaled(
            self.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))


class ConditioningHeightHandle(TimelineHeightHandle):
    """Resize the conditioning tiles, including a fully collapsed state."""

    def __init__(self, current_height):
        super().__init__(current_height)
        self.setObjectName("conditioningHeightHandle")
        self.setAccessibleName("Resize or hide conditioning tiles")
        self.setToolTip("Drag down to enlarge conditioning tiles; drag up to hide. Double-click to hide or reopen.")
        self.last_height = current_height or 144

    def mouseMoveEvent(self, event):
        if self.start_y is not None:
            raw = int(self.start_height + event.globalPosition().y() - self.start_y)
            value = 0 if raw < 48 else max(96, min(260, raw))
            self.current_height = value
            if value:
                self.last_height = value
            self.height_changed.emit(value)
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.current_height = 0 if self.current_height else self.last_height
            self.height_changed.emit(self.current_height)
            self.finished.emit()
            event.accept()


class SegmentMediaPreview(QLabel):
    """Keep the preview geometry fixed while a thumbnail is decoded."""

    def __init__(self, kind, pending):
        super().__init__()
        self._image = QPixmap()
        self._reveal = None
        self._shimmer = None
        icon = "preview" if kind == "video" else "import"
        key = f"director-preview-placeholder:{icon}"
        self._placeholder = QPixmapCache.find(key)
        if self._placeholder is None:
            self._placeholder = toolbar_icon(icon).pixmap(22, 22)
            QPixmapCache.insert(key, self._placeholder)
        self._opacity = 1.0
        self._fade = None
        self._pending = pending
        self._unavailable = False
        if pending:
            self.setAccessibleDescription("Loading preview")

    def restart_loading(self):
        self._pending = True
        self._image = QPixmap()
        self._unavailable = False
        self.show_loading()
        self.update()

    def show_loading(self):
        if not self._pending or not Motion.enabled(self) or not self.isVisible():
            return
        if self._shimmer is None:
            self._shimmer = Motion(self, 1150, loops=-1)
            self._shimmer.value_changed.connect(lambda _: self.update())
        self._shimmer.start()

    def hideEvent(self, event):
        if self._shimmer is not None:
            self._shimmer.stop()
        super().hideEvent(event)

    def show_image(self, pixmap, *, animate=False):
        if self._shimmer is not None:
            self._shimmer.stop()
        if self._fade is not None:
            self._fade.stop()
        self._image = pixmap
        self._reveal = None
        self._pending = False
        self._unavailable = pixmap.isNull()
        self.setAccessibleDescription("Preview unavailable" if self._unavailable else "")
        self._opacity = 1.0
        if animate and Motion.enabled(self) and not pixmap.isNull() and self.isVisible():
            if self._fade is None:
                self._fade = Motion(self, 400, easing=QEasingCurve.Type.OutCubic)
                self._fade.value_changed.connect(self._set_opacity)
            self._reveal = PreviewReveal(pixmap)
            self._opacity = 0.0
            self._fade.start()
        self.update()

    def _set_opacity(self, value):
        self._opacity = value
        if value >= 1.0:
            self._reveal = None
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        center = self.rect().center()
        painter = QPainter(self)
        if self._pending and self._shimmer is not None and self._shimmer.running:
            loading_shimmer(painter, self.rect(), self._shimmer.value)
        if self._pending or self._unavailable or self._opacity < 1.0:
            label = "Preview unavailable" if self._unavailable else "Loading…"
            label_fits = self.height() >= 52 and self.fontMetrics().horizontalAdvance(label) + 10 < self.width()
            offset = QPoint(0, 8) if label_fits else QPoint()
            painter.setOpacity(.55 * (1.0 if self._image.isNull() else 1.0 - self._opacity))
            painter.drawPixmap(center - self._placeholder.rect().center() - offset, self._placeholder)
            if label_fits:
                painter.setPen(self.palette().windowText().color())
                painter.drawText(0, center.y() + 5, self.width(), 20, Qt.AlignmentFlag.AlignHCenter, label)
        if not self._image.isNull():
            origin = center - self._image.rect().center()
            painter.setOpacity(1.0)
            if self._reveal is None:
                painter.drawPixmap(origin, self._image)
            else:
                self._reveal.draw(painter, origin, self._opacity)


class SegmentCard(QFrame):
    duration_changed = Signal(float)
    delete_requested = Signal()
    resize_finished = Signal()
    resize_started = Signal()
    review_decision = Signal(str, bool)

    def __init__(self, segment: Segment, start_time: float, preview_height: int, pixels_per_second: int,
                 *, encoder_size=None, engine="", defer_media=False, parent=None):
        super().__init__(parent)
        self.segment = segment
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setObjectName("segmentCard")
        self.working_outline = QFrame(self)
        self.working_outline.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.working_outline.setStyleSheet('background:transparent;border:3px solid #45e2ff;border-radius:5px')
        self.working_outline.hide()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.outer_layout = QHBoxLayout(self)
        self.outer_layout.setContentsMargins(0, 0, 0, 0)
        self.outer_layout.setSpacing(0)
        self.content = QWidget()
        self.content.setObjectName("segmentCardBody")
        self.content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.content.setCursor(Qt.CursorShape.OpenHandCursor)
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(1)
        badges = QHBoxLayout()
        badges.setContentsMargins(0, 0, 0, 0)
        kind = QLabel(segment_kind_label(segment))
        kind.setObjectName("mediaBadge")
        self.role_badge = QLabel("PROMPT" if segment.kind == "text" else segment.role.upper())
        self.role_badge.setObjectName("roleBadge")
        close = QPushButton("×")
        close.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        close.setObjectName("tileDelete")
        close.setFixedSize(20, 20)
        close.setCursor(Qt.CursorShape.ArrowCursor)
        close.clicked.connect(self.delete_requested)
        badges.addWidget(kind)
        badges.addStretch()
        badges.addWidget(self.role_badge)
        self.review_accept = QToolButton()
        self.review_reject = QToolButton()
        for button, glyph, description, color in (
            (self.review_accept, "✓", "Approve this segment change", "#217744"),
            (self.review_reject, "×", "Deny this segment change", "#973943"),
        ):
            button.setText(glyph)
            button.setAccessibleName(description)
            button.setToolTip(description)
            button.setFixedSize(19, 19)
            button.setCursor(Qt.CursorShape.ArrowCursor)
            button.setStyleSheet(
                "QToolButton{background:" + color +
                ";color:#fff;border:0;border-radius:4px;"
                "font-size:13px;font-weight:bold;padding:0;min-height:0}"
                "QToolButton:hover{background:#46809e}"
            )
            button.hide()
            badges.addWidget(button)
        self.review_accept.clicked.connect(
            lambda: self.review_decision.emit(self.segment.id, True))
        self.review_reject.clicked.connect(
            lambda: self.review_decision.emit(self.segment.id, False))
        badges.addWidget(close)
        layout.addLayout(badges)
        self.preview = (QLabel() if segment.kind == "text" else
                        SegmentMediaPreview(segment.kind, pending=defer_media and bool(segment.preview_path)))
        self.preview.setObjectName("segmentPreview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.source_pixmap = QPixmap() if defer_media else timeline_preview_pixmap(segment.preview_path)
        self.resolution_badge = QLabel(self.content)
        self.resolution_badge.setObjectName("resolutionPill")
        self.resolution_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.resolution_badge.setStyleSheet(
            "background:rgba(20,25,28,220);color:#e3f4ff;border:1px solid #668594;"
            "border-radius:8px;padding:2px 6px;font-size:9px;font-weight:bold"
        )
        self.source_resolution = None
        self.resolution_text = ""
        self.resolution_compact_text = ""
        self.resolution_engine = engine
        if defer_media:
            self.source_resolution = getattr(segment, "_source_size", None)
        elif segment.kind == "video":
            self.source_resolution = (video_source_dimensions(segment.media_path)
                                      or getattr(segment, "_source_size", None))
        elif segment.kind == "image":
            size = QImageReader(segment.media_path).size() if segment.media_path else QSize()
            self.source_resolution = ((size.width(), size.height()) if size.isValid()
                                      else getattr(segment, "_source_size", None))
        self.update_resolution_badge(encoder_size)
        if segment.kind == "text":
            self.preview.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            self.preview.setMargin(8)
            self.preview.setWordWrap(True)
            self.set_text_preview(segment.prompt)
        self.artwork_frame = 0
        self.artwork_timer = QTimer(self)
        self.artwork_timer.setInterval(95)
        self.artwork_timer.timeout.connect(self._advance_artwork_shimmer)
        self.artwork_overlay = QLabel(self.preview)
        self.artwork_overlay.setObjectName("artworkOverlay")
        self.artwork_overlay.move(7, 26)
        self.artwork_overlay.hide()
        # A proposed timeline rewrite uses the same 80-ms, batched red/green
        # typing/diff treatment as the unified prompt editor. It is ONLY a
        # preview; project segment text is never mutated by the animation.
        self.rewrite_overlay = QLabel(self.preview)
        self.rewrite_overlay.setObjectName("timelineRewriteOverlay")
        self.rewrite_overlay.setWordWrap(True)
        self.rewrite_overlay.setTextFormat(Qt.TextFormat.RichText)
        self.rewrite_overlay.setStyleSheet(
            "QLabel#timelineRewriteOverlay{background:rgba(10,25,37,235);"
            "border:0;border-radius:4px;color:#e8f5ff;padding:3px 5px}"
        )
        self.rewrite_overlay.hide()
        self.rewrite_timer = QTimer(self)
        self.rewrite_timer.setInterval(80)
        self.rewrite_timer.timeout.connect(self._advance_rewrite_preview)
        self.rewrite_marquee = AIWorkingMarquee(self.preview)
        self.rewrite_marquee.setFixedHeight(18)
        self.rewrite_marquee.hide()
        self.review_pending = False
        self.rewrite_base = ""
        self.rewrite_target = ""
        self.rewrite_shown = ""
        self.rewrite_active = False
        if segment.artwork_status == "generating":
            self.artwork_timer.start()
            self._advance_artwork_shimmer()
        elif segment.artwork_status in {"awaiting", "failed"}:
            self._show_artwork_placeholder()
        layout.addWidget(self.preview, 1)
        title = QLabel(segment.name if segment.kind == "text" else (segment.prompt or segment.name))
        title.setToolTip(segment.name)
        title.setWordWrap(False)
        title.setObjectName("tileTitle")
        layout.addWidget(title)
        timing = QHBoxLayout()
        timing.setContentsMargins(0, 0, 0, 0)
        self.start_time_label = QLabel()
        self.start_time_label.setObjectName("tileStartTime")
        self.set_start_time(start_time)
        timing.addWidget(self.start_time_label)
        timing.addStretch()
        self.duration_label = QLabel()
        self.update_trim_labels()
        self.duration_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.duration_label.setObjectName("tileDuration")
        timing.addWidget(self.duration_label)
        layout.addLayout(timing)
        self.outer_layout.addWidget(self.content, 1)
        self.resize_handle = ResizeHandle(segment.duration, pixels_per_second)
        self.resize_handle.preview.connect(self._preview_duration)
        self.resize_handle.started.connect(self.resize_started)
        self.resize_handle.finished.connect(self.resize_finished)
        self.outer_layout.addWidget(self.resize_handle)
        self.update_layout(preview_height, pixels_per_second)
        style_card(self)

    def _show_artwork_placeholder(self):
        if not self.segment.artwork_prompt:
            return
        state = self.segment.artwork_status
        label = ("✦  Generating artwork" if state == "generating" else
                 "◌  Artwork failed · right-click to retry" if state == "failed" else
                 "✦  Artwork requested · ready to render")
        if self.segment.kind == "image":
            # Keep the existing reference visible while an edit is underway.
            self.artwork_overlay.setText(label + ("." * (self.artwork_frame % 4)
                                                  if state == "generating" else ""))
            self.artwork_overlay.setStyleSheet(
                "QLabel#artworkOverlay{background:rgba(12,30,46,224);"
                "border:1px solid #5382aa;border-radius:5px;color:#dff1ff;"
                "font-size:10px;padding:4px 6px}"
            )
            self.artwork_overlay.adjustSize()
            self.artwork_overlay.show()
            self.artwork_overlay.raise_()
            return
        if state == "generating":
            dots = "." * (self.artwork_frame % 4)
            self.preview.setText(label + dots + "\n\n" + self.segment.prompt[:130])
        else:
            self.preview.setText(label + "\n\n" + self.segment.prompt[:130])
        glow = (self.artwork_frame % 12) / 12
        light = round(32 + glow * 35)
        self.preview.setStyleSheet(
            "QLabel#segmentPreview{border:1px solid #517ac0;border-radius:7px;"
            f"background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #101b31,"
            f"stop:0.40 rgb({light},{light+13},{light+49}),stop:0.65 #294c83,"
            "stop:1 #111f37);color:#e4f0ff;padding:7px}"
        )

    def _advance_artwork_shimmer(self):
        if self.segment.artwork_status != "generating":
            self.artwork_timer.stop()
            return
        self.artwork_frame += 1
        self._show_artwork_placeholder()

    def begin_rewrite_preview(self, before: str, after: str) -> None:
        """Stream a read-only proposed rewrite over the unchanged timeline tile."""
        if not after or before == after:
            self.stop_rewrite_preview()
            return
        if self.rewrite_active and (before, after) == (self.rewrite_base, self.rewrite_target):
            return  # Do not restart on every completed JSON record.
        self.stop_rewrite_preview()
        self.rewrite_base = before
        self.rewrite_target = after
        self.rewrite_shown = ""
        self.rewrite_active = True
        self.rewrite_marquee.begin("✦ Reviewing timeline rewrite…")
        self._position_rewrite_marquee()
        self._advance_rewrite_preview()

    def _advance_rewrite_preview(self) -> None:
        if not self.rewrite_active:
            return
        available = self.rewrite_target
        remaining = len(available) - len(self.rewrite_shown)
        if remaining <= 0:
            self.rewrite_timer.stop()
            self.rewrite_marquee.finish()
            return
        self.rewrite_shown = available[:len(self.rewrite_shown) +
                                       typing_batch_size(remaining)]
        # For media, leave the source image uncovered except a small caption.
        before, current = self.rewrite_base, self.rewrite_shown
        if self.segment.kind == "text":
            self.preview.setTextFormat(Qt.TextFormat.RichText)
            self.preview.setText(rich_diff_html(before, current))
        else:
            self.rewrite_overlay.setText(rich_diff_html(before[-260:], current[-260:]))
            self._position_rewrite_overlay()
            self.rewrite_overlay.show()
            self.rewrite_overlay.raise_()
        if self.rewrite_shown != available:
            self.rewrite_timer.start()
        else:
            self.rewrite_timer.stop()
            self.rewrite_marquee.finish()

    def _position_rewrite_marquee(self) -> None:
        self.rewrite_marquee.setFixedWidth(max(45, self.preview.width() - 12))
        self.rewrite_marquee.move(6, 2)
        if self.rewrite_marquee.isVisible():
            self.rewrite_marquee.raise_()

    def set_group_color(self, color):
        style = ''
        if color:
            tint = QColor(color).darker(240).name()
            style = f'QWidget#segmentCardBody {{background-color:{tint}; border-bottom:3px solid {color}}}'
        if self.content.styleSheet() != style:
            self.content.setStyleSheet(style)

    def set_review_pending(self, before: Segment | None) -> None:
        self.review_pending = True
        self.review_accept.show()
        self.review_reject.show()
        if before is None:
            old_text = ""
            new_text = self.segment.prompt or self.segment.image_prompt
        else:
            old_text = before.prompt
            new_text = self.segment.prompt
            if old_text == new_text and before.image_prompt != self.segment.image_prompt:
                old_text, new_text = before.image_prompt, self.segment.image_prompt
        if old_text != new_text and new_text:
            self.begin_rewrite_preview(old_text, new_text)
        else:
            self.setStyleSheet(
                "QFrame#segmentCard{border:1px solid #5b9b75;border-radius:6px}"
            )

    def clear_review_pending(self) -> None:
        self.review_pending = False
        self.review_accept.hide()
        self.review_reject.hide()
        self.stop_rewrite_preview()
        self.setStyleSheet("")

    def _position_rewrite_overlay(self) -> None:
        if not self.rewrite_active or self.segment.kind == "text":
            return
        width = max(40, self.preview.width() - 12)
        self.rewrite_overlay.setFixedWidth(width)
        self.rewrite_overlay.setMaximumHeight(58)
        self.rewrite_overlay.adjustSize()
        self.rewrite_overlay.move(6, max(3, self.preview.height() -
                                          self.rewrite_overlay.height() - 4))

    def stop_rewrite_preview(self) -> None:
        if not self.rewrite_active:
            return
        self.rewrite_timer.stop()
        self.rewrite_marquee.finish()
        self.rewrite_active = False
        self.rewrite_target = self.rewrite_base = self.rewrite_shown = ""
        self.rewrite_overlay.hide()
        if self.segment.kind == "text":
            self.preview.setTextFormat(Qt.TextFormat.PlainText)
            self.preview.setText(self.segment.prompt or "Enter text prompt…")

    def set_timeline_edges(self, first: bool, last: bool) -> None:
        self.outer_layout.setContentsMargins(0 if first else 1, 0, 0 if last else 1, 0)
        self.resize_handle.setAccessibleName("Resize final segment" if last else "Move segment boundary")
        self.resize_handle.setToolTip(
            "Drag to resize the final segment and change total length." if last else
            "Drag the divider to grow one segment and shrink the next; their total length stays fixed.")

    def set_role(self, role: str) -> None:
        """Update the visible role without recreating the timeline card."""
        if self.segment.kind == "text":
            return
        self.segment.role = role
        self.role_badge.setText(role.upper())

    def set_start_time(self, value: float) -> None:
        self._timeline_start_frame = round(value * FPS)
        self.start_time_label.setToolTip(f'Timeline start {value:.3f} s')
        self.update_trim_labels()

    def update_trim_labels(self):
        from .studio_ui import trim_labels
        first = int(self.segment.trim_start or 0)
        end = first + max(1, round(self.segment.duration * 24))
        total = self.segment.media_duration_frames or end
        left, right = trim_labels(first, end, total)
        start = getattr(self, '_timeline_start_frame', 0)
        last = start + max(1, round(self.segment.duration*FPS)) - 1
        self.start_time_label.setText(f'Start {start}f\n{left}')
        if hasattr(self, 'duration_label'):
            self.duration_label.setText(f'End {last}f\n{right}')
            self.duration_label.setToolTip(f'Frames trimmed from the end · duration {self.segment.duration:.3f} s')

    def set_text_preview(self, text: str) -> None:
        if self.segment.kind == "text":
            self.preview.setText(text or "Enter text prompt…")

    def update_layout(self, preview_height: int, pixels_per_second: int, *, reveal_preview=False) -> None:
        studio = getattr(self, 'studio_ready', False)
        height = (40 if self.segment.kind == 'text' else 94) if studio else max(24, preview_height - 14)
        width = 174 if studio else max(36, int(self.segment.duration * pixels_per_second) - 14)
        if studio:
            self.preview.setMaximumHeight(60 if self.segment.kind == 'text' else height)
        self.preview.setMinimumHeight(height)
        preview_key = (self.canvas_pixmap.cacheKey(), width, height)
        if not self.canvas_pixmap.isNull() and preview_key != getattr(self, '_scaled_preview_key', None):
            self._scaled_preview_key = preview_key
            scaled = self.canvas_pixmap.scaled(
                width, height, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview.show_image(scaled, animate=reveal_preview)
        self.resize_handle.pixels_per_second = pixels_per_second
        self.resize_handle.duration = self.segment.duration
        self.update_trim_labels()
        self.position_resolution_badge()

    def update_resolution_badge(self, encoder_size) -> None:
        from .local_conditioning import center_crop_box

        self.canvas_pixmap = self.source_pixmap
        center_crop = self.resolution_engine in ("minimax_frames", "minimax_references") or self.segment.kind == "video"
        if encoder_size and not self.source_pixmap.isNull():
            from .local_latent_player import fit_project_frame
            self.canvas_pixmap = fit_project_frame(self.source_pixmap, encoder_size,
                center_crop, thumbnail=True)
        if not self.source_resolution or not all(self.source_resolution):
            self.resolution_badge.hide()
            return
        width, height = self.source_resolution
        aspect_width, aspect_height = encoder_size or self.source_resolution
        divisor = math.gcd(aspect_width, aspect_height)
        ratio = f"{aspect_width // divisor}:{aspect_height // divisor}"
        source = f"{width}×{height}"
        self.resolution_text = self.resolution_compact_text = f"{source} · {ratio}"
        self.resolution_short_source = ""
        details = f"Original {width} × {height} px"
        if encoder_size:
            cropped_width, cropped_height = width, height
            if center_crop:
                left, top, right, bottom = center_crop_box(self.source_resolution, encoder_size)
                cropped_width, cropped_height = right - left, bottom - top
            input_width, input_height = (encoder_size if self.resolution_engine == "minimax_references"
                                         else (cropped_width, cropped_height))
            crop = f"{input_width}×{input_height}"
            self.resolution_text = f"{source} → {crop} · {ratio}"
            self.resolution_compact_text = f"{crop} · {ratio}"
            self.resolution_short_source = f"{source} →"
            details += (f"\nCrop {cropped_width} × {cropped_height} px"
                        f"\nVAE input {input_width} × {input_height} px · {ratio}")
        self.preview.setToolTip(details)
        self.content.setToolTip(details)
        self.resolution_badge.setAccessibleName(details)
        self.resolution_badge.show()
        self.position_resolution_badge()

    def position_resolution_badge(self) -> None:
        if self.resolution_badge.isHidden():
            return
        visible = self.preview.geometry().intersected(self.content.rect())
        if self.preview.isHidden() or visible.height() < 20:
            visible = self.content.rect().adjusted(0, 22, 0, -27)
        available = max(0, visible.width() - 10)
        metrics = self.resolution_badge.fontMetrics()
        content_width = available - 14
        label = self.resolution_text
        if metrics.horizontalAdvance(label) > content_width:
            label = self.resolution_compact_text
            if (self.resolution_short_source and visible.height() >= 35
                    and max(metrics.horizontalAdvance(self.resolution_short_source),
                            metrics.horizontalAdvance(label)) <= content_width):
                label = f"{self.resolution_short_source}\n{label}"
            else:
                label = metrics.elidedText(label, Qt.TextElideMode.ElideRight, max(0, content_width))
        self.resolution_badge.setText(label)
        self.resolution_badge.adjustSize()
        self.resolution_badge.move(
            visible.left() + max(4, (visible.width() - self.resolution_badge.width()) // 2),
            max(visible.top(), visible.bottom() - self.resolution_badge.height() - 5),
        )
        self.resolution_badge.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.working_outline.setGeometry(self.rect())
        if getattr(self, 'studio_ready', False) and self.segment.kind != 'text':
            self.preview.setVisible(self.width() > 320)
        if getattr(self, 'studio_ready', False):
            self.start_time_label.setVisible(True)
        self.position_resolution_badge()
        self._position_rewrite_overlay()
        self._position_rewrite_marquee()

    def _preview_duration(self, value: float) -> None:
        self.duration_changed.emit(value)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.ignore()

    def mouseReleaseEvent(self, event):
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        event.ignore()


class ProjectNoteRow(QFrame):
    edit_requested = Signal(str)
    delete_requested = Signal(str)
    checked_changed = Signal(str, bool)

    def __init__(self, note: dict, parent=None):
        super().__init__(parent)
        self.note_id = str(note["id"])
        self.setObjectName("projectNoteRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(7, 5, 5, 5)
        layout.setSpacing(7)
        completed = QCheckBox()
        completed.setChecked(bool(note.get("checked", False)))
        completed.setToolTip("Mark note complete")
        completed.toggled.connect(lambda checked: self.checked_changed.emit(self.note_id, checked))
        note_time = QDateTime.fromString(str(note["date"]), Qt.DateFormat.ISODate)
        stamp = QLabel(note_time.toLocalTime().toString("yyyy-MM-dd HH:mm") if note_time.isValid() else str(note["date"]).replace("T", " ")[:16])
        stamp.setObjectName("projectNoteDate")
        stamp.setFixedWidth(118)
        stamp.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        text = QLabel(str(note["text"]))
        text.setWordWrap(True)
        if note.get("checked"):
            font = text.font()
            font.setStrikeOut(True)
            text.setFont(font)
            text.setStyleSheet("color:#839097")
        text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        remove = QPushButton("×")
        remove.setObjectName("projectNoteDelete")
        remove.setToolTip("Delete note")
        remove.setFixedSize(24, 24)
        remove.clicked.connect(lambda: self.delete_requested.emit(self.note_id))
        layout.addWidget(completed)
        layout.addWidget(stamp)
        layout.addWidget(text, 1)
        layout.addWidget(remove)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.edit_requested.emit(self.note_id)
        super().mousePressEvent(event)


class ProjectDetailsDialog(QDialog):
    def __init__(self, suggested_description: str, parent=None, name: str = "", collection: str = "", collections: list[str] | None = None,
                 thumbnail_options: list[tuple[str, str]] | None = None, thumbnail_data: str = "", thumbnail_source: str = "",
                 notes: list[dict] | None = None, download_directory: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Save project to library")
        self.download_folder = QLineEdit(download_directory)
        self.download_folder.setPlaceholderText("Use the application download folder")
        self.setMinimumWidth(430)
        form = QFormLayout(self)
        form.setContentsMargins(24, 24, 24, 24)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Project name")
        self.name.setText(name)
        self.description = QTextEdit()
        install_spellcheck(self.description)
        self.description.setPlaceholderText("Short description shown in the project library")
        self.description.setPlainText(suggested_description[:240])
        self.description.setFixedHeight(90)
        self.collection = DirectorComboBox()
        self.collection.setEditable(True)
        self.collection.addItem("No collection", "")
        for value in sorted(set(collections or []), key=str.casefold):
            self.collection.addItem(value, value)
        if collection:
            self.collection.setCurrentText(collection)
        self.thumbnail_data = thumbnail_data
        self.thumbnail_source = thumbnail_source
        self.thumbnail_options = thumbnail_options or []
        thumbnail_box = QWidget()
        thumbnail_layout = QVBoxLayout(thumbnail_box)
        thumbnail_layout.setContentsMargins(0, 0, 0, 0)
        self.thumbnail_list = QListWidget()
        self.thumbnail_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.thumbnail_list.setFlow(QListWidget.Flow.LeftToRight)
        self.thumbnail_list.setWrapping(False)
        self.thumbnail_list.setIconSize(QSize(104, 104))
        self.thumbnail_list.setFixedHeight(148)
        self.thumbnail_list.setSpacing(6)
        self.thumbnail_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.thumbnail_list.customContextMenuRequested.connect(self.thumbnail_menu)
        self.thumbnail_list.viewport().installEventFilter(self)
        for index, (label, value) in enumerate(self.thumbnail_options):
            item = QListWidgetItem(QIcon(self._thumbnail_pixmap(value)), label)
            item.setData(Qt.ItemDataRole.UserRole, (f"segment:{index}", value))
            item.setSizeHint(QSize(116, 132))
            self.thumbnail_list.addItem(item)
            if self.thumbnail_source == f"segment:{index}" or (not self.thumbnail_source and index == 0):
                self.thumbnail_list.setCurrentItem(item)
        if self.thumbnail_source == "custom" and self.thumbnail_data:
            item = QListWidgetItem(QIcon(self._thumbnail_pixmap(self.thumbnail_data)), "Custom")
            item.setData(Qt.ItemDataRole.UserRole, ("custom", self.thumbnail_data))
            item.setSizeHint(QSize(116, 132))
            self.thumbnail_list.addItem(item)
            self.thumbnail_list.setCurrentItem(item)
        self.custom_thumbnail_button = ActionButton("Upload custom thumbnail…")
        self.custom_thumbnail_button.clicked.connect(self.choose_custom_thumbnail)
        thumbnail_layout.addWidget(self.thumbnail_list)
        thumbnail_layout.addWidget(self.custom_thumbnail_button)
        self.notes = normalize_notes(notes)
        self.editing_note_id = ""
        notes_box = QWidget()
        notes_layout = QVBoxLayout(notes_box)
        notes_layout.setContentsMargins(0, 0, 0, 0)
        notes_layout.setSpacing(5)
        note_entry = QHBoxLayout()
        self.note_date = QDateTimeEdit(QDateTime.currentDateTime())
        self.note_date.setCalendarPopup(True)
        self.note_date.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.note_date.setToolTip("Note date and time; editing does not change it unless you do")
        self.note_input = QLineEdit()
        self.note_input.setPlaceholderText("Type a note and press Enter…")
        self.note_input.returnPressed.connect(self.commit_note)
        add_note = ActionButton("Add")
        add_note.clicked.connect(self.commit_note)
        note_entry.addWidget(self.note_date)
        note_entry.addWidget(self.note_input, 1)
        note_entry.addWidget(add_note)
        self.notes_list = QListWidget()
        self.notes_list.setObjectName("projectNotesList")
        self.notes_list.setMinimumHeight(170)
        notes_layout.addLayout(note_entry)
        notes_layout.addWidget(self.notes_list)
        self.refresh_notes()
        form.addRow("Name", self.name)
        form.addRow("Description", self.description)
        form.addRow("Collection", self.collection)
        form.addRow("Download folder", self.download_folder)
        form.addRow("Thumbnail", thumbnail_box)
        form.addRow("Notes", notes_box)
        buttons = DirectorButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        geometry = parent.settings.value("dialogs/project_details_geometry") if parent else None
        if geometry:
            self.restoreGeometry(geometry)

    def accept(self) -> None:
        if self.note_input.text().strip():
            self.commit_note()
        if not self.name.text().strip():
            QMessageBox.warning(self, "Project name required", "Enter a name for this project.")
            return
        self.parent().settings.setValue("dialogs/project_details_geometry", self.saveGeometry())
        super().accept()

    def reject(self) -> None:
        self.parent().settings.setValue("dialogs/project_details_geometry", self.saveGeometry())
        super().reject()

    def collection_name(self) -> str:
        value = self.collection.currentText().strip()
        return "" if value == "No collection" else value

    @staticmethod
    def _thumbnail_pixmap(value: str) -> QPixmap:
        pixmap = pixmap_from_data_url(value)
        if pixmap.isNull():
            return pixmap
        scaled = pixmap.scaled(104, 104, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        return scaled.copy(max(0, (scaled.width() - 104) // 2), max(0, (scaled.height() - 104) // 2), 104, 104)

    def choose_custom_thumbnail(self) -> None:
        initial = self.parent().settings.value("last_media_dir", str(Path.home()))
        paths = choose_media_files(self, False, str(initial))
        if not paths:
            return
        path = paths[0]
        self.parent().settings.setValue("last_media_dir", str(Path(path).parent))
        custom_data = data_url(path, max_edge=720, quality=90)
        if not custom_data:
            QMessageBox.warning(self, "Thumbnail unavailable", "That image could not be used as a thumbnail.")
            return
        for row in range(self.thumbnail_list.count()):
            item = self.thumbnail_list.item(row)
            if (item.data(Qt.ItemDataRole.UserRole) or ("", ""))[0] == "custom":
                self.thumbnail_list.takeItem(row)
                break
        item = QListWidgetItem(QIcon(self._thumbnail_pixmap(custom_data)), "Custom")
        item.setData(Qt.ItemDataRole.UserRole, ("custom", custom_data))
        item.setSizeHint(QSize(116, 132))
        self.thumbnail_list.addItem(item)
        self.thumbnail_list.setCurrentItem(item)

    def selected_thumbnail(self) -> tuple[str, str]:
        item = self.thumbnail_list.currentItem()
        if item:
            return item.data(Qt.ItemDataRole.UserRole)
        if self.thumbnail_options:
            return "segment:0", self.thumbnail_options[0][1]
        return self.thumbnail_source, self.thumbnail_data

    def eventFilter(self, watched, event) -> bool:
        if (watched is self.thumbnail_list.viewport()
                and event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
                and event.button() == Qt.MouseButton.RightButton):
            # Opening an export menu must not select a different project cover.
            return True
        return super().eventFilter(watched, event)

    def thumbnail_menu(self, position: QPoint) -> None:
        item = self.thumbnail_list.itemAt(position)
        if item is None:
            return
        _source, image = item.data(Qt.ItemDataRole.UserRole) or ('', '')
        if not image:
            return
        name = f"{self.name.text().strip() or 'Untitled'} - {item.text()}"
        directory = self.download_folder.text().strip()
        menu = QMenu(self.thumbnail_list)
        menu.addAction(MENU_TEXT['projectdetailsdialog_export_image'], lambda: self.parent().export_thumbnail_image(image, name, directory))
        menu.exec(self.thumbnail_list.viewport().mapToGlobal(position))

    def refresh_notes(self) -> None:
        self.notes = normalize_notes(self.notes)
        self.notes_list.clear()
        for note in self.notes:
            item = QListWidgetItem()
            row = ProjectNoteRow(note, self.notes_list)
            row.edit_requested.connect(self.edit_note)
            row.delete_requested.connect(self.delete_note)
            row.checked_changed.connect(self.set_note_checked)
            item.setSizeHint(row.sizeHint())
            item.setData(Qt.ItemDataRole.UserRole, note["id"])
            self.notes_list.addItem(item)
            self.notes_list.setItemWidget(item, row)
        self.notes_list.scrollToBottom()

    def commit_note(self) -> None:
        text = self.note_input.text().strip()
        if not text:
            return
        date = self.note_date.dateTime().toUTC().toString(Qt.DateFormat.ISODate)
        existing = next((note for note in self.notes if note["id"] == self.editing_note_id), None)
        if existing:
            existing["text"] = text
            existing["date"] = date
        else:
            self.notes.append(new_note(text, date))
        self.editing_note_id = ""
        self.note_input.clear()
        self.note_date.setDateTime(QDateTime.currentDateTime())
        self.refresh_notes()

    def edit_note(self, note_id: str) -> None:
        note = next((value for value in self.notes if value["id"] == note_id), None)
        if not note:
            return
        self.editing_note_id = note_id
        self.note_input.setText(note["text"])
        value = QDateTime.fromString(note["date"], Qt.DateFormat.ISODate)
        if value.isValid():
            self.note_date.setDateTime(value.toLocalTime())
        self.note_input.setFocus()
        self.note_input.selectAll()

    def delete_note(self, note_id: str) -> None:
        self.notes = [note for note in self.notes if note["id"] != note_id]
        if self.editing_note_id == note_id:
            self.editing_note_id = ""
            self.note_input.clear()
        self.refresh_notes()

    def set_note_checked(self, note_id: str, checked: bool) -> None:
        note = next((value for value in self.notes if value["id"] == note_id), None)
        if note:
            note["checked"] = checked
            self.refresh_notes()

    def notes_value(self) -> list[dict]:
        return normalize_notes(self.notes)


class ProjectPropertiesPanel(QWidget):
    """Editable project details, statuses, tags, and checklist notes in a dock."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.project_id = ""
        self.notes: list[dict] = []
        self._loading = False
        self.editing_note_id = ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        self.message = QLabel("Select a project in the library to edit its properties.")
        self.message.setWordWrap(True)
        outer.addWidget(self.message)
        form = QFormLayout()
        self.name = QLineEdit()
        self.description = QTextEdit()
        install_spellcheck(self.description)
        self.description.setMaximumHeight(80)
        self.collection = QLineEdit()
        self.status = QComboBox()
        self.status.addItem("No status", "")
        self.status.currentIndexChanged.connect(self.commit_fields)
        self.archived = QCheckBox("Archived")
        self.archived.toggled.connect(self.commit_fields)
        form.addRow("Name", self.name)
        form.addRow("Description", self.description)
        form.addRow("Collection", self.collection)
        self.download_folder = QLineEdit()
        folder_row = QWidget()
        folder_layout = QHBoxLayout(folder_row)
        folder_layout.setContentsMargins(0, 0, 0, 0)
        folder_layout.addWidget(self.download_folder, 1)
        browse = QPushButton("…")
        browse.clicked.connect(self.choose_download_folder)
        folder_layout.addWidget(browse)
        self.download_folder.textChanged.connect(self.queue_fields)
        form.addRow("Download folder", folder_row)
        form.addRow("Status", self.status)
        form.addRow("", self.archived)
        outer.addLayout(form)
        outer.addWidget(QLabel("TAGS"))
        self.tags_container = QWidget()
        self.tags_layout = QVBoxLayout(self.tags_container)
        self.tags_layout.setContentsMargins(0, 0, 0, 0)
        self.tags_layout.setSpacing(2)
        outer.addWidget(self.tags_container)
        self.tag_boxes: list[QCheckBox] = []
        tag_entry = QHBoxLayout()
        self.new_tag = QLineEdit()
        self.new_tag.setPlaceholderText("Add a tag to this project…")
        self.new_tag.returnPressed.connect(self.create_tag)
        tag_add = QPushButton("Add tag")
        tag_add.clicked.connect(self.create_tag)
        tag_entry.addWidget(self.new_tag, 1)
        tag_entry.addWidget(tag_add)
        outer.addLayout(tag_entry)
        outer.addWidget(QLabel("TASKS & NOTES"))
        note_input = QHBoxLayout()
        self.note_date = QDateTimeEdit(QDateTime.currentDateTime())
        self.note_date.setCalendarPopup(True)
        self.note_date.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.note_text = QLineEdit()
        self.note_text.setPlaceholderText("New task or note…")
        self.note_text.returnPressed.connect(self.commit_note)
        add = QPushButton("Add")
        add.clicked.connect(self.commit_note)
        note_input.addWidget(self.note_date)
        note_input.addWidget(self.note_text, 1)
        note_input.addWidget(add)
        outer.addLayout(note_input)
        self.notes_list = QListWidget()
        self.notes_list.setMinimumHeight(130)
        outer.addWidget(self.notes_list, 1)
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(500)
        self.save_timer.timeout.connect(self.commit_fields)
        self.name.textChanged.connect(self.queue_fields)
        self.description.textChanged.connect(self.queue_fields)
        self.collection.textChanged.connect(self.queue_fields)
        self.set_project(None)

    def choose_download_folder(self) -> None:
        directory = choose_directory(self, "Project download folder", self.download_folder.text() or str(self.owner.export_directory()))
        if directory:
            self.download_folder.setText(directory)
            self.commit_fields()

    def queue_fields(self, *_args) -> None:
        if not self._loading and self.project_id:
            self.save_timer.start()

    def set_project(self, meta: dict | None) -> None:
        project_id = str(meta.get("id", "")) if meta and meta.get("kind") != "collection" else ""
        if project_id != self.project_id and self.save_timer.isActive():
            self.save_timer.stop()
            self.commit_fields()
        self._loading = True
        self.project_id = project_id
        self.setEnabled(bool(project_id))
        self.message.setText("Project properties save as you edit." if project_id else "Select a project in the library to edit its properties.")
        self.name.setText(str(meta.get("name", "")) if meta else "")
        self.description.setPlainText(str(meta.get("description", "")) if meta else "")
        self.collection.setText(str(meta.get("collection", "")) if meta else "")
        directory = (self.owner.download_directory if project_id == self.owner.current_project_id else str(meta.get("downloadDirectory", ""))) if meta else ""
        self.download_folder.setText(directory)
        self.download_folder.setPlaceholderText(str(self.owner.export_directory()))
        self.status.blockSignals(True)
        self.status.clear()
        self.status.addItem("No status", "")
        for tag in self.owner.project_status_tags():
            self.status.addItem(tag["name"], tag["name"])
        current = str(meta.get("status", "")) if meta else ""
        if current and self.status.findData(current) < 0:
            self.status.addItem(current, current)
        self.status.setCurrentIndex(max(0, self.status.findData(current)))
        self.status.blockSignals(False)
        self.archived.blockSignals(True)
        self.archived.setChecked(bool(meta.get("archived")) if meta else False)
        self.archived.blockSignals(False)
        for box in self.tag_boxes:
            self.tags_layout.removeWidget(box)
            box.deleteLater()
        self.tag_boxes = []
        selected = {str(value).casefold() for value in meta.get("tags", [])} if meta else set()
        definitions = self.owner.project_other_tags()
        for value in selected:
            if value not in {tag["name"].casefold() for tag in definitions}:
                definitions.append({"name": next((tag for tag in meta.get("tags", []) if str(tag).casefold() == value), value)})
        for tag in definitions:
            box = QCheckBox(tag["name"])
            box.setChecked(tag["name"].casefold() in selected)
            box.toggled.connect(self.commit_fields)
            self.tags_layout.addWidget(box)
            self.tag_boxes.append(box)
        self.notes = normalize_notes(meta.get("notes")) if meta else []
        self.editing_note_id = ""
        self.note_text.clear()
        self.refresh_notes()
        self._loading = False

    def refresh_notes(self) -> None:
        self.notes_list.clear()
        for note in self.notes:
            item = QListWidgetItem()
            row = ProjectNoteRow(note, self.notes_list)
            row.edit_requested.connect(self.edit_note)
            row.delete_requested.connect(self.delete_note)
            row.checked_changed.connect(self.set_note_checked)
            item.setSizeHint(row.sizeHint())
            self.notes_list.addItem(item)
            self.notes_list.setItemWidget(item, row)

    def current_metadata(self) -> dict | None:
        if not self.project_id:
            return None
        try:
            return json.loads((storage_paths.metadata(project_library_path(), self.project_id)).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def commit_fields(self, *_args) -> None:
        if self._loading:
            return
        meta = self.current_metadata()
        if not meta:
            return
        name = self.name.text().strip()
        if not name:
            self.name.setText(str(meta.get("name", "")))
            return
        self.save_timer.stop()
        meta["downloadDirectory"] = self.download_folder.text().strip()
        if self.project_id == self.owner.current_project_id:
            self.owner.download_directory = meta["downloadDirectory"]
        meta.update({"name": name, "description": self.description.toPlainText().strip(),
                     "collection": self.collection.text().strip(), "status": self.status.currentData() or "",
                     "tags": [box.text() for box in self.tag_boxes if box.isChecked()],
                     "archived": self.archived.isChecked(), "notes": normalize_notes(self.notes),
                     "savedAt": datetime.now(timezone.utc).isoformat()})
        self.owner.persist_library_metadata(meta)
        if self.owner.current_project_id == self.project_id:
            self.owner.mark_dirty()
            self.owner.current_project_name = name
            self.owner.update_window_title()
        self.owner.refresh_project_library(self.project_id)

    def commit_note(self) -> None:
        value = self.note_text.text().strip()
        if not self.project_id or not value:
            return
        date = self.note_date.dateTime().toUTC().toString(Qt.DateFormat.ISODate)
        existing = next((note for note in self.notes if note["id"] == self.editing_note_id), None)
        if existing:
            existing.update({"text": value, "date": date})
        else:
            self.notes.append(new_note(value, date))
        self.editing_note_id = ""
        self.note_text.clear()
        self.note_date.setDateTime(QDateTime.currentDateTime())
        self.notes = normalize_notes(self.notes)
        self.refresh_notes()
        self.commit_fields()

    def create_tag(self) -> None:
        name = self.new_tag.text().strip()
        if not self.project_id or not name:
            return
        existing = {tag["name"].casefold() for tag in self.owner.project_status_tags() + self.owner.project_other_tags()}
        if name.casefold() in existing or name.casefold() == "archive":
            self.message.setText("That tag name is already in use.")
            return
        definitions = self.owner.project_other_tags()
        definitions.append({"name": name, "color": "#567a94"})
        self.owner.settings.setValue("project_other_tags", json.dumps(definitions))
        self.new_tag.clear()
        box = QCheckBox(name)
        box.setChecked(True)
        box.toggled.connect(self.commit_fields)
        self.tags_layout.addWidget(box)
        self.tag_boxes.append(box)
        self.commit_fields()
        self.owner.rebuild_project_filter_buttons()

    def edit_note(self, note_id: str) -> None:
        note = next((value for value in self.notes if value["id"] == note_id), None)
        if note:
            self.editing_note_id = note_id
            self.note_text.setText(note["text"])
            timestamp = QDateTime.fromString(note["date"], Qt.DateFormat.ISODate)
            if timestamp.isValid():
                self.note_date.setDateTime(timestamp.toLocalTime())
            self.note_text.setFocus()

    def delete_note(self, note_id: str) -> None:
        self.notes = [note for note in self.notes if note["id"] != note_id]
        self.refresh_notes()
        self.commit_fields()

    def set_note_checked(self, note_id: str, checked: bool) -> None:
        for note in self.notes:
            if note["id"] == note_id:
                note["checked"] = checked
        self.refresh_notes()
        self.commit_fields()


class ReferenceImageDock(QDockWidget):
    closed_by_user = Signal()

    def closeEvent(self, event):
        self.closed_by_user.emit()
        super().closeEvent(event)


class ProjectLibraryDock(QDockWidget):
    user_resized = Signal(int, int)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        on_separator = QApplication.widgetAt(QCursor.pos()) is self.parentWidget()
        if QApplication.mouseButtons() & Qt.MouseButton.LeftButton and (on_separator or self.isFloating()):
            self.user_resized.emit(self.width(), self.height())


class AIWorkingMarquee(QFrame):
    """A small animated striped status, visible only during real AI work."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("aiWorkMarquee")
        self.setFixedHeight(25)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._phase = 0
        self._title = "✦ AI working…"
        self._clock = Motion(self, 715, end=22.0, loops=-1)
        self._clock.value_changed.connect(self._animate)
        self.hide()

    def begin(self, title="✦ AI working…"):
        self._title = title
        self.setAccessibleName(title)
        self.show()
        if not self._clock.running:
            self._clock.start()
        self.update()

    def finish(self):
        self._clock.stop()
        self.hide()

    def _animate(self, value):
        self._phase = round(value) % 22
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        outer = self.rect().adjusted(1, 1, -1, -1)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#132b3c"))
        painter.drawRoundedRect(outer, 5, 5)
        painter.save()
        painter.setClipRect(outer.adjusted(2, 2, -2, -2))
        painter.setPen(QPen(QColor("#42809e"), 1.6))
        for x in range(-34 + self._phase, self.width() + 34, 22):
            painter.drawLine(x, self.height() - 2, x + 16, 2)
        painter.restore()
        width = min(self.width() - 16,
                    max(126, painter.fontMetrics().horizontalAdvance(self._title) + 28))
        left = (self.width() - width) / 2
        center = QRectF(left, 2, width, self.height() - 4)
        # Shared borderless dark-blue chip for segment and unified refinement.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#102f4b"))
        painter.drawRoundedRect(center, 5, 5)
        painter.setPen(QColor("#d8f2ff"))
        painter.drawText(center, Qt.AlignmentFlag.AlignCenter, self._title)
        painter.end()


class MiniMaxPromptPanel(QFrame):
    """Inline MiniMax controls. The production editor belongs to MainWindow."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.editor = owner.unified_prompt
        self.copy_button = QPushButton("□ Copy")
        self.copy_button.setObjectName("copyButton")
        self.copy_button.clicked.connect(owner.copy_minimax_prompt)
        self.busy = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        header = QHBoxLayout()
        self.header = header
        self.cache_state = QLabel("Not generated")
        self.cache_state.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.cache_state.setMinimumWidth(70)
        self.cache_state.setObjectName("minimaxCacheState")
        label = QLabel("UNIFIED PROMPT")
        self.prompt_label = label
        label.setObjectName("sectionLabel")
        header.addWidget(label)
        header.addWidget(self.cache_state)
        header.addStretch()
        layout.addLayout(header)
        self.ai_marquee = AIWorkingMarquee(self)
        layout.addWidget(self.ai_marquee)
        self.message_panel = QFrame()
        self.message_panel.setObjectName("minimaxMessagePanel")
        message_layout = QHBoxLayout(self.message_panel)
        message_layout.setContentsMargins(8, 4, 8, 4)
        self.message_banner = QLabel()
        self.message_banner.setObjectName("minimaxMessageBanner")
        self.message_banner.setWordWrap(True)
        self.message_banner.setMaximumHeight(40)
        self.message_banner.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        message_layout.addWidget(self.message_banner, 1)
        self.recover_button = QPushButton("✓ Use generated result")
        self.recover_button.clicked.connect(owner.apply_pending_minimax_result)
        message_layout.addWidget(self.recover_button)
        self.copy_recovered_button = QPushButton("□ Copy generated")
        self.copy_recovered_button.clicked.connect(owner.copy_pending_minimax_result)
        message_layout.addWidget(self.copy_recovered_button)
        self.retry_button = QPushButton("↻ Retry")
        self.retry_button.clicked.connect(owner.retry_minimax_operation)
        message_layout.addWidget(self.retry_button)
        self.timeline_refine_button = QPushButton("✦ Regenerate")
        self.timeline_refine_button.clicked.connect(lambda: owner._generate_minimax_prompt(owner.minimax_prompt_mode))
        message_layout.addWidget(self.timeline_refine_button)
        layout.addWidget(self.message_panel)
        self.clear_message()

        # Keep one dock; workspace capability changes only its visibility.
        self.reference_dock = ReferenceImageDock("REFERENCE MEDIA", owner)
        self.reference_dock.setObjectName("minimaxReferenceDock")
        self.reference_dock.setMinimumWidth(200)
        self.reference_dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        self.reference_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable | QDockWidget.DockWidgetFeature.DockWidgetMovable)
        content = QWidget()
        refs_layout = QVBoxLayout(content)
        self.reference_targets = []
        for index in range(4):
            target = MiniMaxReferenceSlot(index + 1, owner)
            target.changed.connect(lambda value, slot=index: owner.set_minimax_reference_image(slot, value))
            target.error.connect(lambda message: self.show_message(message, "warning"))
            target.export_requested.connect(lambda slot=index: owner.export_reference_image(slot))
            refs_layout.addWidget(target)
            self.reference_targets.append(target)
        refs_layout.addStretch()
        self.reference_scroll = QScrollArea()
        self.reference_scroll.setWidgetResizable(True)
        self.reference_scroll.setWidget(content)
        self.reference_dock.setWidget(self.reference_scroll)
        owner.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.reference_dock)
        self.reference_dock.hide()
        self.reference_dock.closed_by_user.connect(lambda: owner.set_reference_panel_open(False))
        self.reference_dock.toggleViewAction().triggered.connect(owner.set_reference_panel_open)
        self.workflow_label = owner.workflow_label

    def set_project(self, project_name: str, prompt: str, instructions: str, cache_state: str) -> None:
        self.refresh_references()
        self.set_cache_state(cache_state)
        self.owner.refresh_shared_editor()

    def refresh_references(self, update_images: bool = True) -> None:
        if self.owner.prompt_only_workspace:
            self.workflow_label.setText("Annotations only")
            self.workflow_label.setToolTip("Refine prompt text without segments or media context")
            return
        segments = self.owner.segments
        refs = reference_slots(self.owner.minimax_reference_images)
        active_refs = self.owner.active_reference_images() if self.owner.unified_workspace or self.owner.workspace_engine == "generic" else []
        workflow = detect_workflow(segments, active_refs)
        self.workflow_label.setText("Frames + references" if self.owner.workspace_engine == "minimax_frames" and any(active_refs)
                                    else "Conditioning frames" if self.owner.workspace_engine == "minimax_frames"
                                    else WORKFLOW_NAMES[workflow])
        inventory = reference_inventory(segments, active_refs)
        self.workflow_label.setToolTip("Detected from timeline and active reference images.\n" + "\n".join(
            f"{item['label']}: {item['name']}"
            + (f" · {item['role']} at {item['checkpoint_time']:.3f}s" if "checkpoint_time" in item else "")
            for item in inventory if item["label"]
        ))
        if update_images:
            labels = {item["reference_slot"]: item["label"] + (" / " + item["audio_label"] if item.get("audio_label") else "") for item in inventory if "reference_slot" in item}
            for index, target in enumerate(self.reference_targets):
                target.set_value(refs[index], labels.get(index))

    def set_cache_state(self, text: str) -> None:
        self.cache_state.setText(text)
        self.cache_state.setToolTip(text)
        self.cache_state.setProperty(
            "active", any(word in text.casefold() for word in
                          ("refining", "generating", "working", "rendering"))
        )
        self.cache_state.style().unpolish(self.cache_state)
        self.cache_state.style().polish(self.cache_state)

    def show_message(self, text: str, level: str = "info", retry: bool = False) -> None:
        if level == "timeline":
            # This used to insert a permanent "Segment changes available"
            # callout. The one Refine button already handles synchronization.
            return
        if level in {"error", "warning"}:
            self.ai_marquee.finish()
        self.message_banner.setText(text)
        self.message_banner.setToolTip(text)
        self.message_panel.setProperty("level", level)
        self.message_panel.style().unpolish(self.message_panel)
        self.message_panel.style().polish(self.message_panel)
        recovery = bool(getattr(self.owner, "pending_minimax_result", ""))
        self.recover_button.setVisible(recovery)
        self.copy_recovered_button.setVisible(recovery)
        # One primary AI control owns all generation/refinement actions.
        self.retry_button.hide()
        self.timeline_refine_button.hide()
        self.message_panel.show()

    def clear_message(self) -> None:
        self.message_banner.clear()
        self.retry_button.hide()
        self.recover_button.hide()
        self.copy_recovered_button.hide()
        self.timeline_refine_button.hide()
        self.message_panel.hide()

    def set_busy(self, busy: bool, status: str = "", *, show_progress: bool = True) -> None:
        self.busy = busy
        if status:
            self.set_cache_state(status)
        if busy:
            if (self.message_panel.isVisible()
                    and not getattr(self.owner, "pending_minimax_result", "")
                    and self.message_panel.property("level") == "success"):
                self.clear_message()  # Don't stack a stale success banner over a new job.
            if show_progress:
                self.ai_marquee.begin("✦ " + (status or "AI working…"))
            else:
                self.ai_marquee.finish()
        elif not getattr(self.owner, "_artwork_jobs", 0):
            self.ai_marquee.finish()
        self.update_actions()

    def update_actions(self) -> None:
        self.copy_button.setEnabled(bool(self.editor.toPlainText().strip()))
        self.retry_button.setEnabled(not self.busy)
        self.recover_button.setEnabled(not self.busy)
        self.copy_recovered_button.setEnabled(bool(getattr(self.owner, "pending_minimax_result", "")))
        self.timeline_refine_button.setEnabled(not self.busy)

    def focus_prompt_editor(self) -> None:
        self.editor.setFocus(Qt.FocusReason.OtherFocusReason)


class MainWindow(QMainWindow):
    def __init__(self, *, startup_project=None, startup_render=False):
        super().__init__()
        self.startup_project=startup_project;self.startup_render=startup_render
        self.setAcceptDrops(True)
        self.setWindowTitle(application_window_title())
        self.setWindowIcon(QIcon(str(files("ltx_prompt_director").joinpath("assets/icon.png"))))
        self.resize(1450, 900)
        self._viewport_timer=QTimer(self)
        self._viewport_timer.setSingleShot(True);self._viewport_timer.setInterval(0)
        self._viewport_timer.timeout.connect(self.keep_window_on_screen)
        self.settings = QSettings()
        from .gemini_transport import model_name
        saved_model = self.settings.value("gemini_model", "", str)
        if saved_model:
            try:
                canonical = model_name(saved_model)
            except ValueError:
                pass  # Keep custom IDs visible for correction in Settings.
            else:
                if canonical != saved_model:
                    self.settings.setValue("gemini_model", canonical)
        self._settings_sync_timer = QTimer(self)
        self._settings_sync_timer.setSingleShot(True)
        self._settings_sync_timer.setInterval(250)
        self._settings_sync_timer.timeout.connect(self.settings.sync)
        self.session_keys = {"gemini": self.settings.value("gemini_key", ""), "openai": self.settings.value("openai_key", "")}
        self.chatgpt_auth = ChatGPTAuth()
        self.segments: list[Segment] = []
        self.current_project_id: str | None = None
        self.current_project_name = "Untitled"
        self.download_directory = ""
        self._reserved_exports = set()
        self.project_dirty = False
        self.project_sessions: dict[str, dict] = {}
        self.minimax_prompt_text = ""
        self.prompt_template_states = {}
        self.minimax_refinement_instructions = ""
        self.minimax_prompt_cache_key = ""
        self.minimax_prompt_updated_at = ""
        self.minimax_prompt_mode = "frames"
        self.minimax_reference_images = [None] * 4
        self.pending_minimax_result = ""
        self.minimax_panel: MiniMaxPromptPanel | None = None
        self.workspace_store = WorkspaceStore()
        self.workspace_definitions = self.workspace_store.load()
        self.project_type = "ltx" if "ltx" in self.workspace_definitions else next(iter(self.workspace_definitions), "")
        self.minimax_drafts: dict[str, dict] = {}
        self.video_extensions = 0
        self.video_render_cache = {}
        self.combined_sources = []
        self.render_group_options = {}
        self._active_render_group = 0
        self.workspace_revision = 0
        self.ai_busy = False
        self.current_collection: str | None = None
        self.shot_sequence_settings = dict(SHOT_DEFAULTS)
        if hasattr(self,'grouped_sequence'):self.grouped_sequence.load({})
        self.autofit_tail_extension = 0
        self.timeline_fit_mode = False
        self._restoring_layout = True
        self.project_panel_width = max(180, self.settings.value("project_panel_width", 330, int))
        self.project_panel_height = max(160, self.settings.value("project_panel_height", 300, int))
        saved_icon_size = self.settings.value("project_icon_size", 96, int)
        self.project_icon_size = min((96, 156, 230), key=lambda size: abs(size - saved_icon_size))
        self.pixels_per_second = 65
        self._timeline_fit_timer = QTimer(self)
        self._timeline_fit_timer.setSingleShot(True)
        self._timeline_fit_timer.setInterval(60)
        self._timeline_fit_timer.timeout.connect(self.apply_timeline_fit)
        self._project_open_timer = QTimer(self)
        self._project_open_timer.setSingleShot(True)
        self._project_open_timer.setInterval(90)
        self._project_open_timer.timeout.connect(self.open_pending_library_project)
        self._pending_project_id: str | None = None
        self.timeline_height = max(122, min(430, self.settings.value("timeline_panel_height", 122, int)))
        self.thread_pool = QThreadPool.globalInstance()
        self.disk_pool = QThreadPool(self)
        self.disk_pool.setMaxThreadCount(1)
        self.project_open_pool = QThreadPool(self)
        self.project_open_pool.setMaxThreadCount(2)
        self.media_pool = QThreadPool(self)
        self.media_pool.setMaxThreadCount(2)
        self.render_pool = QThreadPool(self)
        self._edit_serial = 0
        self._latest_save_id = {}
        self._pending_disk_jobs = 0
        self._close_after_jobs = False
        self._close_saves_queued = False
        self._closing_progress = None
        self._segment_previews = {}
        self._segment_preview_running = False
        self._segment_preview_timer = QTimer(self, singleShot=True, interval=16)
        self._segment_preview_timer.timeout.connect(self.load_segment_preview_batch)
        self._library_cover_queue = {}
        self._library_cover_running = False
        self._library_cover_timer = QTimer(self, singleShot=True, interval=16)
        self._library_cover_timer.timeout.connect(self.load_library_cover_batch)
        self._open_serial = 0
        self._opening_project_pane = None
        self._project_fades = []
        self._revealed_project_id: str | None = None
        self._timeline_signature = ()
        self._loading = True
        self.setDockNestingEnabled(True)
        splash = getattr(QApplication.instance(), '_director_splash', None)
        if splash:
            splash.set_status('Creating timeline and project panels…')
        self.setStyleSheet(self._workspace_css(self._workspace_scale()))
        from .render_queue import RenderQueue
        self.render_queue=RenderQueue(self.start_render_worker, self)
        self._build_ui()
        from .narrative_panel import NarrativePanel
        self.narrative_panel = NarrativePanel(self)
        self.timeline.currentRowChanged.connect(lambda _:self.refresh_render_scope())
        self.refresh_render_scope()
        from .grouped_sequence import GroupedSequence
        self.grouped_sequence=GroupedSequence(self)
        from .timeline_preview import TimelinePreviewController
        self.timeline_preview=TimelinePreviewController(self)
        self._effect_drop_targets = {
            self.timeline.viewport(): "timeline",
            self.segment_prompt.viewport(): "segment",
            self.intent_segment_prompt.viewport(): "segment",
            self.unified_prompt.viewport(): "unified",
            self.global_prompt.viewport(): "unified",
            self.intent.viewport(): "global",
        }
        for viewport in self._effect_drop_targets:
            viewport.installEventFilter(self)
        self._loading = False
        self.project_dirty = False
        for editor in self.findChildren(QTextEdit):
            install_spellcheck(editor)
            if isinstance(editor, PromptTextEdit):
                install_prompt_tags(editor)
        if splash:
            splash.set_status('Preparing text tools and appearance…')
        self.magic_overlay = MagicBuildOverlay(self)
        self.inline_typing = LiveTypingPreview(self)
        self.paragraph_review = ParagraphDiffReview(self)
        self.paragraph_review.decisionMade.connect(self.segment_review_decided)
        self.paragraph_review.stagedDecision.connect(self.save_segment_proposal_decisions)
        self.segment_prompt_review = SegmentPromptReview(self)
        self.reasoning_dock = ReasoningActivityDock(self)
        self.render_queue.job_event.connect(self.reasoning_dock.image_event)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.reasoning_dock)
        for dock in self.findChildren(QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            dock.setProperty('adobePanel', True)
            dock.dockLocationChanged.connect(lambda *_: self._viewport_timer.start())
            dock.visibilityChanged.connect(lambda *_: self._viewport_timer.start())
        self._apply_theme_metrics(self._workspace_scale())
        geometry = self.settings.value("window/geometry")
        state = self.settings.value("window/state")
        if state:
            self.restoreState(state)
        else:
            self.tabifyDockWidget(self.effects_dock, self.project_dock)
            self.effects_dock.show()
            self.project_dock.show()
            self.project_dock.raise_()
            QTimer.singleShot(0, self.project_dock.raise_)
        # Restore the legacy native toolbar while it still belongs to the
        # main-window layout. Only then move it into the integrated header;
        # otherwise restoreState can reclaim or hide the embedded toolbar.
        from .window_chrome import WindowChrome
        self.chrome=WindowChrome(self,self.findChild(QToolBar,'mainToolbar'),
                                 self.current_project_name or 'Untitled project')
        self.chrome.update_metrics(max(75,min(200,self.settings.value('ui_text_scale',100,int)))/100)
        self.sync_reference_panel_visibility()
        self.prompt_surface.sync_workspace()
        from .dock_panels import PanelRails
        from .render_widgets import render_icon
        self.panel_rails=PanelRails(self,[
            ('Projects',toolbar_icon('projects'),self.project_dock,'left'),
            ('Timeline',toolbar_icon('preview'),self.timeline_dock,'right'),
            ('Instructions & Effects',toolbar_icon('catalog'),self.effects_dock,'left'),
            ('Media Catalog',toolbar_icon('library-catalog'),self.catalog_dock,'left'),
            ('Reference Media',toolbar_icon('references'),self.minimax_panel.reference_dock,'right'),
            ('Video Preview',toolbar_icon('preview'),self.project_preview_dock,'right'),
            *[(dock.windowTitle(), toolbar_icon('downloads'), dock, 'right') for dock in self.audio_generation_docks.values()],
            ('Project Files',toolbar_icon('project-files'),self.project_files_dock,'right'),
            ('Properties',toolbar_icon('settings'),self.project_properties_dock,'right'),
            ('Project Narrative',toolbar_icon('projects'),self.narrative_panel,'right'),
            ('Render Queue',render_icon('queue'),self.render_queue_dock,'right'),
            ('AI Activity',prompt_action_icon('action-generate'),self.reasoning_dock,'right'),
        ])
        from .queue_persistence import QueueStore
        self.queue_store=QueueStore(self,project_library_path()/"render-queue.json")
        self.render_queue.snapshot_video = self.snapshot_queued_video
        self.render_queue.prepare_video = self.prepare_queued_video
        self.render_queue.stage_video = self.stage_queued_video
        self.panel_rails.buttons[self.render_queue_dock].clicked.connect(self.open_selected_render_preview)
        self.render_queue_panel.list.currentItemChanged.connect(self.render_preview_selection_changed)
        self.render_queue_panel.list.itemClicked.connect(lambda _: self.open_selected_render_preview())
        self.tabifiedDockWidgetActivated.connect(lambda *_: self.queue_project_panel_width_restore())
        from .project_history import ProjectHistory
        self.project_history = ProjectHistory(self)
        from .timeline_keys import TimelineKeys
        self.timeline_keys = TimelineKeys(self)
        from .timeline_groups import TimelineGroups
        self.timeline_groups = TimelineGroups(self)
        QTimer.singleShot(0, self.restore_startup_workspace)
        from .revision_migration import launch
        QTimer.singleShot(3500, self, lambda: launch(self))
        self.update_window_title()
        # In particular on Wayland, restoring maximized geometry before moving
        # the toolbar into the header leaves Qt's toolbar layout in transition.
        # Finish all chrome/dock construction before applying the saved extent.
        if geometry:
            self.restoreGeometry(geometry)

    def add_catalog_paths(self, paths):
        from .catalog import catalog_audio
        audio, visual = [], []
        for path in paths:
            (audio if catalog_audio(path) else visual).append(path)
        if audio:
            self.audio_panel.add_paths(audio)
        if visual:
            self.add_media_paths(visual)

    def open_catalog_viewer(self, entry):
        entries = [self.media_catalog.tiles.item(i).data(Qt.ItemDataRole.UserRole)
                   for i in range(self.media_catalog.tiles.count())]
        index = next((i for i, value in enumerate(entries) if value['id'] == entry['id']), None)
        if index is not None:
            viewer = CatalogMediaViewer(self, entries, index)
            viewer.setWindowModality(Qt.WindowModality.WindowModal)
            viewer.show()

    def _build_ui(self) -> None:
        def command(label, icon, callback, key=None):
            action = QAction(toolbar_icon(icon), label, self)
            action.triggered.connect(callback)
            if key is not None:
                action.setShortcut(QKeySequence(key))
                action.setShortcutVisibleInContextMenu(True)
                keys_label = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                action.setToolTip(f'{label} ({keys_label})')
                self.addAction(action)
            return action

        from .hotkey_bindings import binding
        self.new_project_action = command("New Project", "new", self.new_project, binding(self.settings, "new"))
        self.open_project_action = command("Open", "open", self.open_project, binding(self.settings, "open"))
        self.save_project_action = command("Save to Library", "save", self.save_library_project,
                                           binding(self.settings, "save"))
        self.save_all_action = command("Save All", "save-all", self.save_all_projects, binding(self.settings, "save_all"))
        self._build_project_dock()
        self._build_project_preview_dock()
        self._build_project_files_dock()
        self._build_project_properties_dock()
        self._build_effects_dock()
        self._build_local_generation_ui()
        self.catalog_dock = QDockWidget("Media Catalog", self)
        self.catalog_dock.setObjectName("mediaCatalogDock")
        self.media_catalog = MediaCatalog(self)
        self.media_catalog.add_to_timeline.connect(self.add_catalog_paths)
        self.media_catalog.view_requested.connect(self.open_catalog_viewer)
        from .image_upscale_ui import edit_catalog
        self.media_catalog.model_edit_requested.connect(lambda entry, family: edit_catalog(self, entry, family=family))
        self.media_catalog.edit_requested.connect(lambda entry: edit_catalog(self, entry))
        self.catalog_dock.setWidget(self.media_catalog)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.catalog_dock)
        self.catalog_dock.hide()
        toolbar = QToolBar("Project")
        toolbar.setObjectName("mainToolbar")
        toolbar.setMovable(False)
        toolbar.setIconSize(QSize(22, 22))
        self.addToolBar(toolbar)
        self.toolbar_brand = QWidget();self.toolbar_brand.setObjectName('workspaceBrand')
        brand_row=QHBoxLayout(self.toolbar_brand);brand_row.setContentsMargins(8,0,18,0);brand_row.setSpacing(8)
        brand_icon=QLabel();brand_icon.setPixmap(QPixmap(str(files('ltx_prompt_director').joinpath('assets/icon.png'))).scaled(24,24,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        brand_row.addWidget(brand_icon)
        brand_row.addWidget(QLabel(f'PROMPT DIRECTOR <span style="color:#808b9d;font-size:12px">v{__version__}</span>'))
        self.toolbar_brand_action=toolbar.addWidget(self.toolbar_brand)
        projects_action = self.project_dock.toggleViewAction()
        projects_action.setText("Projects")
        projects_action.setIcon(toolbar_icon("projects"))
        toolbar.addAction(projects_action)
        preview_action = self.project_preview_dock.toggleViewAction()
        preview_action.setText("Preview")
        preview_action.setIcon(toolbar_icon("preview"))
        toolbar.addAction(preview_action)
        self.effects_dock.toggleViewAction().setIcon(toolbar_icon('catalog'))
        toolbar.addAction(self.effects_dock.toggleViewAction())
        files_action = self.project_files_dock.toggleViewAction()
        files_action.setText("Project Files")
        files_action.setIcon(toolbar_icon("project-files"))
        toolbar.addAction(files_action)
        properties_action = self.project_properties_dock.toggleViewAction()
        properties_action.setText("Properties")
        properties_action.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView))
        toolbar.addAction(properties_action)
        catalog_action = self.catalog_dock.toggleViewAction()
        catalog_action.setIcon(toolbar_icon("catalog"))
        toolbar.addAction(catalog_action)
        # The image/reference tool belongs alongside Media Catalog, not
        # beside the workspace selector. Icon-only, with a full tooltip.
        self.references_button = QToolButton(toolbar)
        self.references_button.setObjectName("toolbarRefs")
        self.references_button.setIcon(toolbar_icon("references"))
        self.references_button.setIconSize(QSize(22, 22))
        self.references_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.references_button.setAccessibleName("Reference media")
        self.references_button.setToolTip("Open reference artwork and conditioning media")
        self.references_button.clicked.connect(self.show_reference_images)
        toolbar.addWidget(self.references_button)
        toolbar.addSeparator()
        self.workflow_export_action = command("Export", "export-ltx", self.export_workflow)
        self.timeline_import_action = command("Import", "import", self.import_ltx)
        self.delete_segment_action = command("Delete selected", "delete", self.delete_selected)
        action_groups = [
            (self.new_project_action, self.open_project_action, self.save_project_action, self.save_all_action,
             command("Export Project", "export-project", self.export_project)),
            (self.timeline_import_action, self.workflow_export_action),
            (self.delete_segment_action,),
        ]
        for group_index, group in enumerate(action_groups):
            toolbar.addActions(group)
            if group_index == 1:
                self.comfy_export_action = QAction(QIcon(str(files('ltx_prompt_director').joinpath('assets/comfyui-logo.svg'))), "Export ComfyUI", self)
                self.comfy_export_action.setToolTip("Export a MiniMax ComfyUI workflow and copy its media to the configured ComfyUI input folder")
                self.comfy_export_action.triggered.connect(self.export_comfy_workflow)
                toolbar.addAction(self.comfy_export_action)
                toolbar.widgetForAction(self.comfy_export_action).setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            if group_index < len(action_groups) - 1:
                toolbar.addSeparator()
        # The workspace selector is a global choice and belongs with the
        # global commands. No separate full-width "PROJECT TYPE" strip.
        toolbar.addSeparator()
        self.project_type_combo = QComboBox(toolbar)
        self.project_type_combo.setObjectName("workspacePicker")
        self.project_type_combo.setAccessibleName("Project type")
        self.project_type_combo.setToolTip("Choose project type / workspace")
        self.project_type_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.project_type_combo.setMinimumContentsLength(19)
        for key, definition in self.workspace_definitions.items():
            self.project_type_combo.addItem(definition["name"], key)
        self.project_type_combo.currentIndexChanged.connect(self.project_type_changed)
        toolbar.addWidget(self.project_type_combo)
        # Workflow information remains available as a tooltip and in the
        # status bar; repeating it beside the selector wastes horizontal room.
        self.workflow_label = QLabel(self)
        self.workflow_label.setObjectName("muted")
        self.workflow_label.hide()
        spacer = QWidget()
        spacer.setObjectName("mainToolbarSpacer")
        spacer.setStyleSheet("background:transparent;border:0;")
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        self.downloads_button = QPushButton()
        self.downloads_button.setObjectName("toolbarDownloads")
        self.downloads_button.setIcon(toolbar_icon("downloads"))
        self.downloads_button.setIconSize(QSize(22, 22))
        self.downloads_button.setToolTip("Recent exports")
        self.downloads_button.clicked.connect(self.toggle_downloads)
        downloads_toolbar_action = toolbar.addWidget(self.downloads_button)
        self.download_tray = DownloadTray(self.settings, self)
        self.download_tray.folder_button.clicked.connect(self.open_download_folder)
        from .model_picker import ModelPicker
        self.provider_button = ModelPicker(self)
        self.update_provider_button()
        toolbar.addWidget(self.provider_button)
        toolbar.addSeparator()
        current_text_scale = self.settings.value("ui_text_scale", 100, int)
        self.ui_scale_label = QLabel("TEXT")
        self.ui_scale_label.setObjectName("timelineControlLabel")
        self.ui_scale_label.setToolTip("Interface text scale")
        # The percentage field conveys text scale without an extra toolbar label.
        self.ui_scale_control = QFrame()
        self.ui_scale_control.setObjectName("outputSizeControl")
        self.ui_scale_control.setStyleSheet('#outputSizeControl{background:transparent;border:0;}')
        ui_scale_layout = QHBoxLayout(self.ui_scale_control)
        ui_scale_layout.setContentsMargins(0, 0, 0, 0)
        self.ui_scale_spin = QSpinBox()
        self.ui_scale_spin.setObjectName("toolbarScaleSpin")
        self.ui_scale_spin.lineEdit().setStyleSheet('background:transparent;border:0;padding:0;')
        self.ui_scale_spin.setRange(75, 200)
        self.ui_scale_spin.setSingleStep(5)
        self.ui_scale_spin.setSuffix("%")
        self.ui_scale_spin.setValue(current_text_scale)
        self.ui_scale_spin.setToolTip("Adjust interface text size (75–200%)")
        self.ui_scale_spin.valueChanged.connect(self.set_ui_text_scale)
        ui_scale_layout.addWidget(self.ui_scale_spin)
        toolbar.addWidget(self.ui_scale_control)
        settings_action = QAction(toolbar_icon("settings"), "Settings", self)
        settings_action.triggered.connect(self.open_settings)
        toolbar.addAction(settings_action)
        help_button = QToolButton(toolbar)
        help_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DialogHelpButton))
        help_button.setToolTip("Help and setup")
        help_button.setAccessibleName("Help and setup")
        help_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        help_menu = QMenu(help_button)
        help_menu.addAction(MENU_TEXT['mainwindow_interactive_illustrated_manual'], self.open_interactive_help)
        help_menu.addAction(MENU_TEXT['mainwindow_setup_wizard'], self.show_onboarding)
        panels_menu = QMenu('Panels', toolbar)
        for dock in self.prompt_surface.docks.values() if hasattr(self, 'prompt_surface') else ():
            panels_menu.addAction(dock.toggleViewAction())
        # These panels are created later in the UI build. Resolve them on opening.
        def populate_panels_menu():
            panels_menu.clear()
            panels_menu.addAction(self.timeline_dock.toggleViewAction())
            panels_menu.addAction(self.narrative_panel.toggleViewAction())
            for dock in self.prompt_surface.docks.values():
                panels_menu.addAction(dock.toggleViewAction())
            panels_menu.addSeparator()
            for dock in self.audio_generation_docks.values():
                panels_menu.addAction(dock.toggleViewAction())
        panels_menu.aboutToShow.connect(populate_panels_menu)
        panel_button = QToolButton(toolbar); panel_button.setText('Panels')
        panel_button.setObjectName('panelsMenuButton')
        panel_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup); panel_button.setMenu(panels_menu)
        toolbar.addWidget(panel_button)
        self.music_comfy_export_action = QAction(QIcon(str(files('ltx_prompt_director').joinpath('assets/comfyui-logo.svg'))), 'Export music to ComfyUI', self)
        self.music_comfy_export_action.setToolTip('Export the music panel as an editable ComfyUI workflow')
        self.music_comfy_export_action.triggered.connect(lambda: self.audio_generation_panels['music'].export_workflow())
        toolbar.insertAction(self.comfy_export_action, self.music_comfy_export_action)
        help_button.setMenu(help_menu); toolbar.addWidget(help_button)

        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(10, 5, 10, 8)
        outer.setSpacing(8)
        timeline_shell = QFrame()
        self.timeline_shell = timeline_shell
        timeline_shell.setObjectName("timelineShell")
        timeline_layout = QVBoxLayout(timeline_shell)
        timeline_layout.setContentsMargins(0, 0, 0, 0)
        timeline_layout.setSpacing(0)
        timeline_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        timeline_shell.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        # Output size stays in the project toolbar; navigation sits by the ruler.
        self.output_size_control = QFrame()
        self.output_size_control.setToolTip("Output resolution (width × height, pixels)")
        self.output_size_control.setAccessibleName("Output resolution")
        self.output_size_control.setObjectName("outputSizeControl")
        self.output_size_control.setStyleSheet('#outputSizeControl{background:transparent;border:0;}')
        output_size_layout = QHBoxLayout(self.output_size_control)
        output_size_layout.setContentsMargins(0, 0, 0, 0)
        output_size_layout.setSpacing(0)
        self.output_width = QSpinBox()
        self.output_width.setObjectName("toolbarResolutionSpin")
        self.output_width.lineEdit().setStyleSheet('background:transparent;border:0;padding:0;')
        self.output_width.setRange(256, 4096)
        self.output_width.setSingleStep(32)
        self.output_width.setValue(1280)
        self.output_width.setToolTip("Output width in pixels")
        self.output_width.setKeyboardTracking(False)
        self.output_width.valueChanged.connect(self.project_canvas_changed)
        self.output_width.editingFinished.connect(self.normalize_output_dimensions)
        self.output_height = QSpinBox()
        self.output_height.setObjectName("toolbarResolutionSpin")
        self.output_height.lineEdit().setStyleSheet('background:transparent;border:0;padding:0;')
        self.output_height.setRange(256, 4096)
        self.output_height.setSingleStep(32)
        self.output_height.setValue(704)
        self.output_height.setToolTip("Output height in pixels")
        self.output_height.setKeyboardTracking(False)
        self.output_height.valueChanged.connect(self.project_canvas_changed)
        self.output_height.editingFinished.connect(self.normalize_output_dimensions)
        from .canvas_selector import CanvasSelector
        self.canvas_selector = CanvasSelector()
        self.canvas_selector.layout().setContentsMargins(6,0,4,0)
        self.canvas_selector.aspect.setFixedWidth(90)
        self.canvas_selector.aspect.setObjectName('toolbarAspectPicker')
        self.canvas_selector.size_requested.connect(self.set_project_canvas)
        from .render_widgets import RenderQualityControl
        self.render_quality=RenderQualityControl()
        self.render_quality.set_sampling_steps(load_profile(self.settings)['video_steps'])
        self.render_quality.sampling_steps_changed.connect(self.set_render_sampling_steps)
        self.canvas_selector.layout().insertWidget(1,self.render_quality)
        for index,name in ((1,'aspectQualitySeparator'),(3,'qualityResolutionSeparator')):
            separator=QFrame(self.canvas_selector)
            separator.setObjectName(name)
            separator.setFrameShape(QFrame.Shape.VLine)
            separator.setFixedSize(1,24)
            separator.setStyleSheet('background:#3d4952;border:0;')
            self.canvas_selector.layout().insertWidget(index,separator)
        output_size_layout.addWidget(self.canvas_selector)
        # Existing project fields remain the authoritative canvas values;
        # the toolbar edits them atomically through set_project_canvas.
        for field in (self.output_width,self.output_height):
            field.setParent(self.output_size_control);field.hide()
        self.timeline_scale = QSlider(Qt.Orientation.Horizontal)
        self.timeline_scale.setAccessibleName("Timeline zoom")
        self.timeline_scale.setRange(0, 160)
        self.timeline_scale.setValue(self.pixels_per_second)
        self.timeline_scale.setMinimumWidth(70)
        self.timeline_scale.setMaximumWidth(135)
        self.timeline_scale.setToolTip("Timeline zoom — move left to fit more of the sequence")
        self.timeline_scale.valueChanged.connect(self.set_timeline_scale)
        self.timeline_fit_button = QToolButton()
        self.timeline_fit_button.setObjectName("timelineFitButton")
        self.timeline_fit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timeline_fit_button.setIcon(QIcon(str(files("ltx_prompt_director").joinpath("assets/timeline-fit.svg"))))
        self.timeline_fit_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.timeline_fit_button.setAccessibleName("Fit timeline")
        self.timeline_fit_button.setToolTip("Auto-fit the complete timeline — show every segment without horizontal scrolling")
        self.timeline_fit_button.clicked.connect(self.autofit_timeline)
        self.timeline_output_action = toolbar.insertWidget(downloads_toolbar_action, self.output_size_control)
        toolbar.insertSeparator(downloads_toolbar_action)
        self.ai_timeline_status = QLabel("")
        self.ai_timeline_status.setObjectName("timelineControlLabel")
        self.ai_timeline_status.setToolTip("Live AI timeline edit preview; changes apply only after validated completion")
        self.ai_timeline_status.setMaximumWidth(205)
        self.ai_timeline_status.hide()
        self.ai_edit_feed = QLabel()
        self.ai_edit_feed.setObjectName("aiEditFeed")
        self.ai_edit_feed.setWordWrap(True)
        self.ai_edit_feed.setStyleSheet(
            "QLabel#aiEditFeed{background:#162b41;color:#b6d7ff;"
            "border:1px solid #35608d;border-radius:6px;padding:5px 10px}"
        )
        self.ai_edit_feed.hide()
        timeline_layout.addWidget(self.ai_edit_feed)
        ruler_row = QHBoxLayout()
        ruler_row.setContentsMargins(0, 0, 0, 0)
        self.ruler_spacer = QWidget()
        self.ruler_spacer.setFixedWidth(38)
        self.ruler = TimelineRuler()
        ruler_row.addWidget(self.ruler_spacer)
        ruler_row.addWidget(self.ruler, 1)
        self.timeline_navigation = QWidget()
        navigation_layout = QHBoxLayout(self.timeline_navigation)
        navigation_layout.setContentsMargins(0, 0, 0, 0)
        navigation_layout.setSpacing(7)
        navigation_layout.addWidget(QLabel("Zoom"))
        navigation_layout.addWidget(self.timeline_scale)
        navigation_layout.addWidget(self.timeline_fit_button)
        ruler_row.addWidget(self.timeline_navigation)
        timeline_layout.addLayout(ruler_row)
        track_row = QHBoxLayout()
        track_row.setContentsMargins(0, 0, 0, 0)
        track_row.setSpacing(0)
        self.main_track_label = QLabel("◉")
        self.main_track_label.setObjectName("mainTrackLabel")
        self.main_track_label.setAccessibleName("Main timeline track")
        self.main_track_label.setToolTip("Main timeline track")
        self.main_track_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.main_track_label.setFixedWidth(38)
        track_row.addWidget(self.main_track_label)
        self.timeline = TimelineListWidget()
        self.timeline.viewport_painted.connect(self.schedule_segment_previews)
        self.timeline.setObjectName("timeline")
        self.timeline.setProperty("dropActive", False)
        self.timeline.setViewMode(QListWidget.ViewMode.ListMode)
        self.timeline.setFlow(QListWidget.Flow.LeftToRight)
        self.timeline.setWrapping(False)
        self.timeline.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.timeline.setSpacing(0)
        self.timeline.setFixedHeight(self.timeline_height)
        self.timeline.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.timeline.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.timeline.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.timeline.customContextMenuRequested.connect(self.timeline_menu)
        self.timeline.currentRowChanged.connect(self.load_editor)
        self.timeline.currentRowChanged.connect(self.update_timeline_selection_style)
        self.timeline.itemSelectionChanged.connect(lambda:self.update_timeline_selection_style(self.timeline.currentRow()))
        self.timeline.itemClicked.connect(self.reload_clicked_segment)
        self.timeline.model().rowsMoved.connect(lambda *_: self.sync_order())
        self.timeline.files_dropped.connect(self.add_media_paths)
        self.timeline.files_replaced.connect(self.replace_timeline_media)
        self.timeline.projects_dropped.connect(self.project_files_dropped)
        self.timeline.project_groups_dropped.connect(self.append_project_groups)
        self.timeline.horizontalScrollBar().valueChanged.connect(self.ruler.set_offset)
        track_row.addWidget(self.timeline, 1)
        from .extension_timeline import ExtensionBrackets
        self.extension_brackets = ExtensionBrackets(self)
        brackets_row = QHBoxLayout()
        brackets_row.setContentsMargins(12, 0, 12, 0)
        brackets_row.setSpacing(0)
        brackets_row.addWidget(self.extension_brackets)
        timeline_layout.addLayout(brackets_row)
        self.extension_brackets.hide()
        self._extension_boxes={}
        self.timeline.viewport().installEventFilter(self)
        self.timeline.horizontalScrollBar().valueChanged.connect(lambda _: self.position_extension_boxes(scrolling=True))
        # Slim insertion rail with two distinct click targets and tooltips.
        self.add_tile = QPushButton("＋")
        self.add_tile.setObjectName("addTile")
        self.add_tile.setToolTip("Add image or video to timeline")
        self.add_tile.setAccessibleName("Add media")
        self.add_tile.clicked.connect(self.add_media)
        self.add_text_tile = QPushButton("T＋")
        self.add_text_tile.setObjectName("addTextTile")
        self.add_text_tile.setToolTip("Add a text segment")
        self.add_text_tile.setAccessibleName("Add text")
        self.add_text_tile.clicked.connect(self.add_text_segment)
        self.retime_all_button = QPushButton("")
        self.retime_all_button.setObjectName("addTile")
        self.retime_all_button.setAccessibleName("Re-time all segments")
        self.retime_all_button.setToolTip(
            "Re-time all segments to the sequence length box using dialogue, action, camera and shot pacing. "
            "Only timing changes; review or revert the result. Set length to 0 to keep the current total.")
        self.retime_all_button.clicked.connect(self.retime_all_segments)
        self.add_tile_wrap = QFrame()
        self.add_tile_wrap.setObjectName("addTileBox")
        self.add_tile_wrap.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.add_tile_wrap.setFixedSize(44, self.timeline_height)
        self.add_tile_layout = QVBoxLayout(self.add_tile_wrap)
        self.add_tile_layout.setContentsMargins(3, 4, 3, 4)
        self.add_tile_layout.setSpacing(5)
        self.add_tile.setFixedSize(32, 32)
        self.add_text_tile.setFixedSize(32, 32)
        self.retime_all_button.setFixedSize(32, 32)
        self.add_tile_layout.addWidget(self.add_tile, 0, Qt.AlignmentFlag.AlignHCenter)
        self.add_tile_layout.addWidget(self.add_text_tile, 0, Qt.AlignmentFlag.AlignHCenter)
        self.add_extension_tile = QPushButton("V＋")
        self.add_extension_tile.setObjectName("addTile")
        self.add_extension_tile.setFixedSize(32, 32)
        self.add_extension_tile.setAccessibleName("Add video extension")
        self.add_extension_tile.setToolTip("Add a 15-second MiniMax continuation with a one-second blend")
        self.add_extension_tile.clicked.connect(self.add_video_extension)
        self.add_tile_layout.addWidget(self.add_extension_tile, 0, Qt.AlignmentFlag.AlignHCenter)
        self.insert_blend_video_tile = QPushButton("V↔")
        self.insert_blend_video_tile.setObjectName("addTile")
        self.insert_blend_video_tile.setFixedSize(32, 32)
        self.insert_blend_video_tile.setAccessibleName("Insert video for blend")
        self.insert_blend_video_tile.setToolTip("Insert video with a 3-second continuation on an empty timeline, or a text bridge after existing groups")
        self.insert_blend_video_tile.clicked.connect(self.insert_video_for_blend)
        self.add_tile_layout.addWidget(self.insert_blend_video_tile, 0, Qt.AlignmentFlag.AlignHCenter)
        self.timeline_context_tile = QPushButton("R✦")
        self.timeline_context_tile.setObjectName("addTile")
        self.timeline_context_tile.setFixedSize(32, 32)
        self.timeline_context_tile.setAccessibleName("Complete timeline reference context")
        self.timeline_context_tile.setToolTip("Review all groups for missing reference context, label additions and refine affected Unified prompts")
        self.timeline_context_tile.clicked.connect(self.complete_timeline_reference_context)
        self.add_tile_layout.addWidget(self.timeline_context_tile, 0, Qt.AlignmentFlag.AlignHCenter)
        self.add_tile_layout.addStretch(1)
        track_row.addWidget(self.add_tile_wrap)
        timeline_layout.addLayout(track_row)
        self.timeline_height_handle = TimelineHeightHandle(self.timeline_height)
        self.timeline_height_handle.height_changed.connect(self.set_timeline_height)
        self.timeline_height_handle.finished.connect(self.finish_timeline_height_resize)
        timeline_layout.addWidget(self.timeline_height_handle)
        outer.addWidget(timeline_shell)
        self.audio_panel = AudioTimelinePanel(self)
        self.audio_panel.changed.connect(self.mark_dirty)
        self.audio_panel.seek_requested.connect(self.seek_conditioning_audio)
        self.audio_panel.transport.position_changed.connect(self.show_audio_playhead)
        self.audio_main_layout = outer
        outer.addWidget(self.audio_panel)
        self.conditioning_guide = QScrollArea()
        self.conditioning_guide.setObjectName("conditioningGuide")
        self.conditioning_guide.setWidgetResizable(True)
        self.conditioning_height = max(0, min(260, self.settings.value("conditioning_panel_height", 144, int)))
        if self.conditioning_height:
            self.conditioning_height = max(96, self.conditioning_height)
        self.conditioning_guide.setFixedHeight(self.conditioning_height)
        self.conditioning_guide.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.conditioning_content = QWidget()
        self.conditioning_row = QHBoxLayout(self.conditioning_content)
        self.conditioning_row.setContentsMargins(0, 1, 0, 1)
        self.conditioning_row.setSpacing(4)
        self.conditioning_guide.setWidget(self.conditioning_content)
        outer.addWidget(self.conditioning_guide)
        self.conditioning_height_handle = ConditioningHeightHandle(self.conditioning_height)
        self.conditioning_height_handle.last_height = self.conditioning_height or max(
            96, min(260, self.settings.value("conditioning_panel_last_height", 144, int)))
        self.conditioning_height_handle.height_changed.connect(self.set_conditioning_height)
        self.conditioning_height_handle.finished.connect(self.finish_conditioning_height_resize)
        outer.addWidget(self.conditioning_height_handle)

        self.sequence_bar = QLabel()
        self.sequence_bar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.sequence_bar.setObjectName("sequenceBar")
        self.sequence_controls = ControlRow()
        self.sequence_controls.setContentsMargins(0, 0, 0, 0)
        self.sequence_controls.setSpacing(3)
        self.sequence_controls.addWidget(self.sequence_bar)
        # Bulk review is inside the existing metadata strip, not a new row.
        self.timeline_approve_all = QCheckBox("✓ All")
        self.timeline_approve_all.hide()
        self.timeline_deny_all = QCheckBox("× Deny all")
        self.timeline_deny_all.hide()
        for checkbox, color, tooltip in (
            (self.timeline_approve_all, "#1e4933", "Approve all pending timeline edits"),
            (self.timeline_deny_all, "#542d33", "Deny all pending timeline edits"),
        ):
            checkbox.setFixedHeight(21)
            checkbox.setToolTip(tooltip)
            checkbox.setStyleSheet(
                "QCheckBox{border:0;border-radius:4px;background:" + color +
                ";color:#f0f5f5;font-size:10px;padding:2px 5px;spacing:3px}"
            )
            checkbox.hide()
            self.sequence_controls.addWidget(checkbox)
        self.timeline_approve_all.toggled.connect(
            lambda yes: self.resolve_all_segment_reviews(True) if yes else None)
        self.timeline_deny_all.toggled.connect(
            lambda yes: self.resolve_all_segment_reviews(False) if yes else None)
        self.sequence_options = QWidget()
        self.sequence_options.setLayout(self.sequence_controls)
        self.sequence_options_scroll = QScrollArea()
        self.sequence_options_scroll.setObjectName('sequenceOptionsScroll')
        self.sequence_options_scroll.setWidgetResizable(True)
        self.sequence_options_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.sequence_options_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sequence_options_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sequence_options_scroll.setWidget(self.sequence_options)
        self.sequence_options_scroll.setMinimumWidth(0)
        self.sequence_options_scroll.horizontalScrollBar().rangeChanged.connect(self.fit_sequence_options)

        director_panel = QFrame()
        self.director_panel = director_panel
        director_panel.setObjectName("directorPanel")
        self.director_controls = QVBoxLayout(director_panel)
        self.director_controls.setContentsMargins(10, 8, 10, 8)
        self.director_controls.setSpacing(5)
        # Editing is the primary content: the selector and title occupy their
        # own compact header, never a column beside the editable prose.
        intent_row = QHBoxLayout()
        intent_row.setContentsMargins(2, 0, 2, 0)
        intent_row.setSpacing(9)
        intent_label = QLabel("DIRECTOR'S INTENT")
        self.director_intent_label = intent_label
        intent_label.setObjectName("panelTitle")
        intent_label.hide()  # The selector identifies the document already.
        intent_row.addStretch(1)
        self.director_intent_row = intent_row
        self.intent = PromptTextEdit()
        self.intent.setAcceptRichText(False)
        intent_example = (
            "Example: A lost courier discovers a glowing map, crosses the storm, and reaches the beacon at sunrise. "
            "Describe the narrative, action, pacing, camera, dialogue wording, and ending you want."
        )
        self.intent.setPlaceholderText(intent_example)
        self.intent.setToolTip(intent_example)
        self.intent.textChanged.connect(self.mark_dirty)
        # One visible editor at the Director's Intent location. Changing the
        # selector switches underlying documents without changing their data.
        self.director_intent_stack = QStackedWidget()
        self.director_intent_stack.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored
        )
        self.director_intent_stack.setMinimumWidth(0)
        self.director_intent_stack.addWidget(self.intent)
        self.intent_segment_prompt = PromptTextEdit()
        self.intent_segment_prompt.setObjectName("directorSegmentEditor")
        self.intent_segment_prompt.setAcceptRichText(False)
        self.intent_segment_prompt.setPlaceholderText(
            "Select a timeline segment to display and edit its prompt here…"
        )
        self.intent_segment_prompt.textChanged.connect(self.save_director_segment_prompt)
        self.director_intent_stack.addWidget(self.intent_segment_prompt)
        for editor in (self.intent, self.intent_segment_prompt):
            editor.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
            editor.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            editor.document().setDocumentMargin(10)
            editor.setMinimumWidth(0)
        self.director_intent_stack.setToolTip(
            "Edit the full-width prompt here. Choose Director's Intent or "
            "Selected Segment above; the Refine button remains on the timeline."
        )
        self.sfx = QPushButton("SFX")
        self.sfx.setCheckable(True)
        self.sfx.setObjectName("audioToggle")
        self.sfx.toggled.connect(self.mark_dirty)
        self.spoken_dialog = QPushButton("Dialog")
        self.spoken_dialog.setCheckable(True)
        self.spoken_dialog.setObjectName("audioToggle")
        self.spoken_dialog.setToolTip("Allow Magic Build to include spoken-dialog direction when supported by the scene")
        self.spoken_dialog.toggled.connect(self.update_spoken_dialog_controls)
        self.hdr = QPushButton("HDR")
        self.hdr.setCheckable(True)
        self.hdr.setObjectName("qualityToggle")
        self.hdr.setToolTip("Prepend (4K, HDR, Realistic) to the global prompt")
        self.hdr.clicked.connect(self.apply_global_prefixes)
        self.hdr.toggled.connect(self.mark_dirty)
        self.reduce_music = QPushButton("Less music")
        self.reduce_music.setCheckable(True)
        self.reduce_music.setObjectName("qualityToggle")
        self.reduce_music.setToolTip("Ask the model for ambient sound instead of prominent background music")
        self.reduce_music.toggled.connect(self.mark_dirty)
        for toggle in (self.sfx, self.spoken_dialog, self.hdr, self.reduce_music):
            toggle.setObjectName("directorOption")
            toggle.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        # The upper prompt editor has a dedicated, fixed pair of actions.
        self.magic_button = QPushButton("Generate")
        self.magic_button.setObjectName("promptAction")
        self.magic_button.setAccessibleName("Generate selected segment or entire sequence (Global)")
        self.magic_button.clicked.connect(self.generate_upper_prompt)
        self.prompt_generate_button = self.magic_button
        self.prompt_refine_button = QPushButton("Refine")
        self.prompt_refine_button.setObjectName("promptAction")
        self.prompt_refine_button.setAccessibleName("Refine selected segment or entire sequence (Global)")
        self.prompt_refine_button.clicked.connect(self.refine_upper_prompt)
        self.segment_quick_fix_button = self.make_quick_fix_button("Segment quick fixes", "segment")
        self.primary_ai_command = "generate"
        for button in (self.sfx, self.spoken_dialog, self.hdr, self.reduce_music):
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.magic_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        # The sole Generate/Refine action lives in the active prompt header.
        self.director_controls.addLayout(intent_row)
        self.director_ai_marquee = AIWorkingMarquee(director_panel)
        self.director_controls.addWidget(self.director_ai_marquee)
        self.director_controls.addWidget(self.director_intent_stack, 1)
        # Length and the quality/audio options sit directly below the
        # conditioning preview, not underneath the text editor.
        length_label = QLabel("Len")
        self.length_label = length_label
        length_label.hide()
        length_label.setObjectName("groupLabel")
        class GroupLength(QDoubleSpinBox):
            def stepBy(control, steps):
                if not hasattr(self, 'studio_snap') or not h3_snap_enabled(self, self._active_render_group):
                    return super().stepBy(steps)
                current = round(control.value() * FPS)
                index = (current - 5) / 17
                base = math.floor(index) if steps > 0 else math.ceil(index)
                control.setValue(max(0, 5 + 17 * (base + steps)) / FPS)

        self.requested_length = GroupLength()
        self.requested_length.setObjectName("timelineSpin")
        self.requested_length.setRange(0, sys.float_info.max)
        self.requested_length.setSingleStep(1 / FPS)
        self.requested_length.setDecimals(6)
        self.requested_length.setSuffix(" s")
        self.requested_length.setSpecialValueText("Auto")
        self.requested_length.setKeyboardTracking(False)
        self.requested_length.setToolTip(
            "Target sequence length in seconds. Re-time all fits this duration; Auto keeps the current total for retiming.")
        self.requested_length.setAccessibleName("Total sequence length")
        self.requested_length.valueChanged.connect(self.render_group_settings_changed)
        self.requested_length.valueChanged.connect(self.mark_dirty)
        language_label = QLabel("LANGUAGE")
        language_label.setObjectName("groupLabel")
        self.speaker_language = QComboBox()
        self.speaker_language.setEditable(True)
        self.speaker_language.addItems([
            "(Image/context provided)", "English", "Spanish", "French", "German", "Italian",
            "Portuguese", "Japanese", "Korean", "Mandarin Chinese", "Hindi", "Arabic", "Russian",
        ])
        self.speaker_language.setCurrentIndex(0)
        self.speaker_language.setToolTip("Spoken language used when Spoken Dialog is enabled; this field is editable")
        self.speaker_language.currentTextChanged.connect(self.mark_dirty)
        self.speaker_language.setEnabled(False)
        accent_label = QLabel("ACCENT")
        accent_label.setObjectName("groupLabel")
        self.speaker_accent = QComboBox()
        self.speaker_accent.setEditable(True)
        self.speaker_accent.addItems([
            "(Image/context provided)", "Neutral", "General American", "British RP", "Yorkshire",
            "Australian", "Canadian", "Irish", "Scottish", "Indian English", "Asian (Chinese)", "Mexican Spanish",
            "Castilian Spanish", "Brazilian Portuguese", "European Portuguese",
        ])
        self.speaker_accent.setCurrentIndex(0)
        self.speaker_accent.setToolTip("Exact regional accent used when Spoken Dialog is enabled; this field is editable")
        self.speaker_accent.currentTextChanged.connect(self.mark_dirty)
        self.speaker_accent.setEnabled(False)
        self.language_label = language_label
        self.accent_label = accent_label
        voice_panel = QWidget()
        voice_form = QFormLayout(voice_panel)
        voice_form.setContentsMargins(8, 6, 8, 6)
        voice_form.setSpacing(6)
        voice_form.addRow(language_label, self.speaker_language)
        voice_form.addRow(accent_label, self.speaker_accent)
        self.voice_options_button = QToolButton()
        self.voice_options_button.setObjectName("voiceOptions")
        self.voice_options_button.setIcon(studio_icon('voice'))
        self.voice_options_button.setAccessibleName("Spoken dialog language and accent")
        self.voice_options_button.setToolTip("Language and accent for spoken dialogue")
        self.voice_options_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.voice_options_menu = QMenu(self.voice_options_button)
        voice_action = QWidgetAction(self.voice_options_menu)
        voice_action.setDefaultWidget(voice_panel)
        self.voice_options_menu.addAction(voice_action)
        self.voice_options_button.setMenu(self.voice_options_menu)
        # A single horizontal strip shares space with sequence metadata.
        options_row = self.sequence_controls
        options_row.setSpacing(4)
        # Time → image quality → sound → speech → music. No duplicate
        # "PROMPT OPTIONS" label or oversized form-style action buttons.
        # No redundant Len label; the total-length spin is self-describing.
        options_row.addWidget(self.requested_length)
        options_row.addWidget(self.hdr)
        options_row.addWidget(self.sfx)
        options_row.addWidget(self.spoken_dialog)
        options_row.addWidget(self.voice_options_button)
        options_row.addWidget(self.reduce_music)
        self.options_row = options_row
        # The Director editor below has only a small scope selector, then text.

        segment_panel = QFrame()
        self.segment_panel = segment_panel
        segment_panel.setObjectName("promptPanel")
        segment_layout = QVBoxLayout(segment_panel)
        segment_layout.setContentsMargins(9, 6, 9, 5)
        self.segment_header = ControlRow()
        self.segment_header.setSpacing(8)
        self.prompt_label = QLabel("SEGMENT PROMPT")
        segment_label = self.prompt_label
        segment_label.setObjectName("sectionLabel")
        self.segment_header.addWidget(segment_label)
        self.prompt_scope = QComboBox()
        self.prompt_scope.addItem("Global", "global")
        self.prompt_scope.addItem("Segment", "segment")
        self.prompt_scope.setToolTip(
            "Global: generate/refine the entire timeline from Director's Intent "
            "and rebuild the combined prompt. Segment: generate/refine only "
            "the selected segment without changing its neighbors."
        )
        self.prompt_scope.setMinimumWidth(0)
        self.prompt_scope.setAccessibleName("Prompt editor scope")
        self.prompt_scope.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.prompt_scope.currentIndexChanged.connect(self.prompt_scope_changed)
        # The upper Generate and Refine controls stay with this editor.
        self.director_intent_row.addWidget(self.segment_quick_fix_button)
        self.director_intent_row.addWidget(self.magic_button)
        self.director_intent_row.addWidget(self.prompt_refine_button)
        self.director_intent_row.addWidget(self.prompt_scope)
        # Combined-prompt actions are created separately below.
        self.refine_timing_button = QPushButton("⏱ Refine Timing")
        self.refine_timing_button.setObjectName("refineButton")
        self.refine_timing_button.setToolTip("Analyze the existing sequence and retime only the selected segment")
        self.refine_timing_button.clicked.connect(self.refine_selected_timing)
        self.refine_timing_button.setEnabled(False)
        self.refine_prompt_button = QPushButton("✎ Refine Prompt")
        self.refine_prompt_button.setObjectName("refineButton")
        self.refine_prompt_button.setToolTip("Refine only the selected segment prompt using adjacent frames for continuity; may also adjust its duration; MiniMax then generates the unified prompt")
        self.refine_prompt_button.clicked.connect(self.refine_project_prompt)
        self.refine_prompt_button.setEnabled(False)
        # Compatibility-only controls; actions now live in the one AI menu.
        # No duplicate refine buttons remain in prompt headers.
        self.refine_timing_button.hide()
        self.refine_prompt_button.hide()
        self.frame_number = QLabel("Frame —")
        self.frame_number.setObjectName("muted")
        self.start_button = QPushButton("Start")
        self.end_button = QPushButton("End")
        self.start_button.setToolTip("Set selected image as start frame")
        self.end_button.setToolTip("Set selected image as end frame")
        self.start_button.setObjectName("frameToggle")
        self.end_button.setObjectName("frameToggle")
        self.start_button.setCheckable(True)
        self.end_button.setCheckable(True)
        self.duration_control = QFrame()
        self.duration_control.setObjectName("outputSizeControl")
        duration_control_layout = QHBoxLayout(self.duration_control)
        duration_control_layout.setContentsMargins(0, 0, 0, 0)
        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setObjectName("timelineSpin")
        self.duration_spin.setRange(MIN_DURATION, sys.float_info.max)
        self.duration_spin.setSingleStep(.01)
        self.duration_spin.setDecimals(2)
        self.duration_spin.setSuffix(" s")
        self.duration_spin.setToolTip("Selected segment duration in seconds")
        self.duration_spin.setAccessibleName("Selected segment duration")
        self.duration_spin.valueChanged.connect(self.editor_duration_changed)
        duration_control_layout.addWidget(self.duration_spin)
        self.start_button.clicked.connect(lambda: self.set_role("start"))
        self.end_button.clicked.connect(lambda: self.set_role("end"))
        self.segment_header.addStretch()
        segment_meta = QFrame()
        self.segment_meta = segment_meta
        segment_meta.setObjectName("segmentMetaBar")
        segment_meta_layout = QHBoxLayout(segment_meta)
        segment_meta_layout.setContentsMargins(3, 1, 3, 1)
        segment_meta_layout.setSpacing(3)
        self.frame_number.hide()
        segment_meta_layout.addWidget(self.start_button)
        segment_meta_layout.addWidget(self.end_button)
        duration_label = QLabel("DURATION")
        duration_label.setObjectName("timelineControlLabel")
        duration_label.hide()  # Units in the spinner make this label redundant.
        segment_meta_layout.addWidget(self.duration_control)
        self.sequence_controls.addStretch(1)
        self.sequence_controls.addWidget(segment_meta)
        self.segment_ai_marquee = AIWorkingMarquee(segment_panel)
        segment_layout.addLayout(self.segment_header)
        # Match the Unified Prompt: full-width animated bar directly ABOVE
        # the text editor, only visible while an AI refinement is running.
        segment_layout.addWidget(self.segment_ai_marquee)
        self.segment_prompt = PromptTextEdit()
        self.segment_prompt.setObjectName("promptEditor")
        self.segment_prompt.setAcceptRichText(False)
        self.segment_prompt.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.segment_prompt.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.segment_prompt.textChanged.connect(self.save_prompt)
        segment_layout.addWidget(self.segment_prompt)
        segment_footer = QHBoxLayout()
        segment_footer.setContentsMargins(0, 0, 0, 0)
        segment_footer.setSpacing(0)
        self.segment_count = QLabel("0 characters")
        self.segment_count.setObjectName("muted")
        self.copy_segment = QPushButton("□ Copy")
        self.copy_segment.setObjectName("copyButton")
        self.copy_segment.setFlat(True)
        self.copy_segment.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.copy_segment.clicked.connect(lambda: QApplication.clipboard().setText(self.segment_prompt.toPlainText()))
        segment_footer.addWidget(self.segment_count)
        segment_footer.addStretch()
        segment_footer.addWidget(self.copy_segment, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        segment_layout.addLayout(segment_footer)
        # The global prompt is stored here for compatibility with generation/export;
        # it is edited through the same visible text box using the scope selector.
        self.global_prompt = PromptTextEdit(self)
        self.global_prompt.hide()
        self.global_prompt.textChanged.connect(self.global_prompt_changed)
        self.applied_label = QLabel(self)
        self.applied_label.hide()
        self.global_count = QLabel(self)
        self.global_count.hide()
        self.unified_panel = QFrame()
        self.unified_panel.setObjectName("promptPanel")
        unified_layout = QVBoxLayout(self.unified_panel)
        unified_layout.setContentsMargins(9, 6, 9, 5)
        self.unified_prompt = PromptTextEdit()
        self.unified_prompt.highlight_timeline_timecodes = True
        self.unified_prompt.setObjectName("promptEditor")
        self.unified_prompt.setAcceptRichText(False)
        self.unified_prompt.setPlaceholderText("Generate the unified prompt from your segments, or write and refine your own…")
        self.unified_prompt.textChanged.connect(self.minimax_editor_changed)
        self.unified_prompt.textChanged.connect(self.highlight_selected_prompt_timecode)
        for editor in (self.intent,self.segment_prompt,self.unified_prompt):
            editor.setMinimumHeight(32)
            editor.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Ignored)
        self.minimax_panel = MiniMaxPromptPanel(self)
        self.unified_count = QLabel("0 chars")
        self.unified_count.setObjectName("muted")
        # Heading, character count, cache state and copy share ONE title bar.
        self.minimax_panel.header.insertWidget(1, self.unified_count)
        self.sync_timeline_button = QPushButton("")
        self.sync_timeline_button.setObjectName("addTile")
        self.sync_timeline_button.setToolTip(
            "Rewrite timeline from combined prompt: match segment wording and "
            "timing to the production brief, then review the timeline changes.")
        self.sync_timeline_button.setAccessibleName("Rewrite timeline from combined prompt")
        self.sync_timeline_button.clicked.connect(self.sync_timeline_from_prompt)
        self.sync_timeline_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.combined_generate_button = QPushButton("Generate")
        self.combined_generate_button.setObjectName("promptAction")
        self.combined_generate_button.setAccessibleName("Generate combined prompt")
        self.combined_generate_button.setToolTip(
            "Generate from all timeline segments and final prompt notes.")
        self.combined_generate_button.clicked.connect(self.generate_combined_prompt)
        self.combined_refine_button = QPushButton("Refine")
        self.combined_refine_button.setObjectName("promptAction")
        self.combined_refine_button.setAccessibleName("Refine combined prompt")
        self.combined_refine_button.setToolTip(
            "Refine the combined prompt with the full sequence and final prompt notes.")
        self.combined_refine_button.clicked.connect(self.refine_combined_prompt)
        self.sync_combined_button = QPushButton("")
        self.sync_combined_button.setObjectName("refineButton")
        self.sync_combined_button.setAccessibleName("Sync combined prompt from all timeline segments")
        self.sync_combined_button.setToolTip(
            "↑ ALL Timeline Segments → Combined Prompt: rebuild the combined "
            "prose from the entire ordered sequence, leaving segments unchanged.")
        self.sync_combined_button.clicked.connect(self.sync_combined_from_segments)
        self.combined_quick_fix_button = self.make_quick_fix_button("Unified prompt quick fixes", "unified")
        self.minimax_panel.header.addWidget(self.combined_quick_fix_button)
        self.minimax_panel.header.addWidget(self.combined_generate_button)
        self.minimax_panel.header.addWidget(self.combined_refine_button)
        self.add_tile_layout.insertWidget(
            2, self.sync_timeline_button, 0, Qt.AlignmentFlag.AlignHCenter)
        self.add_tile_layout.insertWidget(
            3, self.retime_all_button, 0, Qt.AlignmentFlag.AlignHCenter)
        self.minimax_panel.header.addWidget(self.sync_combined_button)
        self.minimax_panel.header.addWidget(self.minimax_panel.copy_button)
        unified_layout.addWidget(self.minimax_panel)
        unified_layout.addWidget(self.unified_prompt, 1)
        self.prompt_splitter = QSplitter(Qt.Orientation.Vertical)
        self.prompt_splitter.setObjectName("promptEditorSplitter")
        self.prompt_splitter.addWidget(segment_panel)
        self.prompt_splitter.addWidget(self.unified_panel)
        self.prompt_splitter.setStretchFactor(0, 1)
        self.prompt_splitter.setStretchFactor(1, 1)
        self.prompt_splitter.setChildrenCollapsible(False)
        self.prompt_splitter.splitterMoved.connect(self.prompt_splitter_moved)
        self.intent_prompt_splitter = QSplitter(Qt.Orientation.Vertical)
        self.intent_prompt_splitter.setObjectName("intentPromptSplitter")
        self.intent_prompt_splitter.addWidget(director_panel)
        self.intent_prompt_splitter.addWidget(self.prompt_splitter)
        self.intent_prompt_splitter.setCollapsible(0, True)
        self.intent_prompt_splitter.setCollapsible(1, False)
        self.intent_prompt_splitter.setStretchFactor(0, 0)
        self.intent_prompt_splitter.setStretchFactor(1, 1)
        self.intent_prompt_splitter.handle(1).setToolTip("Drag to resize Director's Intent; drag up to collapse, down to reopen")
        self.intent_prompt_splitter.handle(1).setAccessibleName("Resize or collapse Director's Intent")
        self.intent_prompt_splitter.splitterMoved.connect(self.director_intent_splitter_moved)
        from .prompt_panels import DockPromptSurface
        self.prompt_surface = DockPromptSurface(self)
        self.intent_prompt_splitter.addWidget(self.prompt_surface)
        self.intent_prompt_splitter.setStretchFactor(2, 1)
        # Legacy controllers remain available to existing action routes. Their
        # empty splitter must never participate in the visible timeline layout.
        self.intent_prompt_splitter.setParent(self)
        self.intent_prompt_splitter.hide()
        self.restore_director_intent_splitter()
        QTimer.singleShot(0, self.restore_director_intent_splitter)
        self.shot_sequence_panel = ShotSequencePanel(self, ProjectPreviewPanel, root)
        self.ruler.bake_drag.moved.connect(self.shot_sequence_panel.move_bake_marker)
        self.ruler.bake_marker_requested.connect(self.shot_sequence_panel.show_bake_marker_menu)
        self.shot_sequence_panel.shots.view_changed.connect(self.sync_audio_timeline)
        self.shot_sequence_panel.shots.horizontalScrollBar().valueChanged.connect(self.audio_scroll_from_sequence)
        self.timeline.horizontalScrollBar().valueChanged.connect(self.audio_scroll_from_sequence)
        self.audio_panel.scroll.horizontalScrollBar().valueChanged.connect(self.sequence_scroll_from_audio)
        outer.addWidget(self.shot_sequence_panel, 1)
        self.shot_sequence_panel.hide()
        self.editor_root=root
        root.setMinimumWidth(160)
        root.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Minimum)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        root.installEventFilter(self)
        self.timeline_dock = QDockWidget('Timeline', self)
        self.timeline_dock.setObjectName('timelineDock')
        self.timeline_dock.setProperty('adobePanel', True)
        self.timeline_dock.setWidget(root)
        root.setAcceptDrops(True)
        self.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea, self.timeline_dock)
        # Retain a centre column for Qt's side-dock sizing, without a visible
        # central surface competing with the timeline and prompt docks.
        anchor = QWidget(); anchor.setObjectName('dockLayoutAnchor')
        anchor.setMinimumWidth(160); anchor.setFixedHeight(0)
        anchor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCentralWidget(anchor)
        self.setCorner(Qt.Corner.TopLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setCorner(Qt.Corner.TopRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)
        self.timeline_dock.visibilityChanged.connect(self.save_window_panel_state)
        self.timeline_dock.topLevelChanged.connect(self.save_window_panel_state)
        self.setStatusBar(QStatusBar())
        self.statusBar().addPermanentWidget(self.ai_timeline_status)
        self.task_activity = TaskActivity(self.render_queue, self.statusBar())
        self.statusBar().addPermanentWidget(self.task_activity)
        StudioController(self, root, outer, timeline_layout, ruler_row, track_row)
        self.apply_project_type_ui()
        self.update_summary()

    def _build_local_generation_ui(self):
        from .audio_widgets import build_audio_docks
        build_audio_docks(self)
        import threading
        self._local_video_cancel = threading.Event()
        self._video_key_aliases = {}
        self._video_preview_cache = {}
        self._video_block_frames = {}
        self._video_generation_counts = {}
        self._local_video_busy = False
        self._local_artwork_cancel = {}
        from .render_widgets import RenderQueuePanel, render_icon
        self.render_queue_dock=QDockWidget('RENDER QUEUE',self)
        self.render_queue_dock.setObjectName('renderQueueDock')
        self.render_queue_dock.setMinimumWidth(200)
        self.render_queue_panel=RenderQueuePanel(self.render_queue,self)
        from .preview_controls import add_preview_controls
        add_preview_controls(self.render_queue_panel, self.settings)
        self.render_queue_panel.project_requested.connect(self.open_render_project)
        self.render_queue_panel.refresh_requested.connect(self.refresh_waiting_render)
        self.render_queue_panel.render_next_requested.connect(self.render_tile_next)
        self.render_queue_panel.backup_requested.connect(lambda path, name: self.open_project(path=path, display_name=name))
        self.render_queue_panel.export_requested.connect(self.export_render_result)
        self.render_queue_dock.setWidget(self.render_queue_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,self.render_queue_dock)
        self.render_queue_dock.hide()
        self.render_queue.changed.connect(self.update_render_controls)
        self.render_preview_panel = panel = ProjectPreviewPanel(self.render_queue_panel)
        panel.choose.hide()
        panel.export.hide()
        panel.setAcceptDrops(False)
        panel.video.setAcceptDrops(False)
        panel.stop_requested.connect(panel.player.stop)
        split = self.render_player_split = QSplitter(Qt.Orientation.Vertical)
        split.setObjectName('renderPlayerSplit')
        split.setChildrenCollapsible(False)
        split.setHandleWidth(8)
        split.setStyleSheet(
            'QSplitter#renderPlayerSplit::handle {background:#364351; border-top:1px solid #617787; border-radius:3px;}'
            'QSplitter#renderPlayerSplit::handle:hover {background:#478b98;}')
        split.addWidget(panel)
        split.addWidget(self.render_queue_panel.controls)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.handle(1).setToolTip('Drag to resize the render player')
        self.render_queue_panel.layout().addWidget(split, 1)
        self.render_queue_dock.visibilityChanged.connect(
            lambda visible: panel.set_preview_visible(visible and not panel.isHidden()))
        self.render_queue_dock.visibilityChanged.connect(self.render_preview_visibility)
        row = self.render_queue_panel.action_row
        self.local_video_generate = QPushButton(render_icon('rendering'), 'Generate')
        self.local_video_generate.setObjectName('queueGenerate')
        self.local_video_generate.setMinimumHeight(30)
        self.local_video_generate.setStyleSheet("""
            QPushButton#queueGenerate {background:#1e4955; border:1px solid #397583;
                border-radius:5px; padding:0 10px; color:#e1f8ff; font-weight:600;}
            QPushButton#queueGenerate:hover {background:#285d6b;}
            QPushButton#queueGenerate:pressed {background:#173b45;}
        """)
        self.local_video_generate.setToolTip("Queue a video render with the current prompt and settings. You can queue another take during rendering.")
        self.local_video_generate.clicked.connect(lambda: self.generate_local_video(force_render=True))
        self.local_video_cancel_button = QPushButton(studio_icon('stop'), '')
        self.local_video_cancel_button.setFixedSize(32, 30)
        self.local_video_cancel_button.setAccessibleName('Cancel generation')
        self.local_video_cancel_button.setToolTip('Cancel all queued and active videos for this project')
        self.local_video_cancel_button.clicked.connect(self.cancel_queued_video)
        self.local_video_cancel_button.hide()
        self.render_scope=QComboBox();self.render_scope.setObjectName('videoRenderScope');self.render_scope.addItem('All groups',None)
        self.render_scope.setToolTip('Render all groups, a chosen group, or only groups without an attached video.')
        self.render_scope.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.render_scope.setMinimumWidth(68)
        self.render_scope.setFixedHeight(30)
        row.insertWidget(0, self.local_video_generate)
        row.insertWidget(1, self.render_scope, 1)
        row.insertWidget(2, self.local_video_cancel_button)
        self.local_video_pill = ProgressPill(panel, anchor=panel.video_surface, top_left=True)
        self.local_video_log = GenerationLog()
        self.render_queue.job_event.connect(self.on_render_queue_event)
        log = self.local_video_log
        log.toggle.setText("Verbose")
        log.toggle.setToolTip("Show verbose render output")
        log.toggle.setChecked(self.settings.value("window/videoPreviewVerbose", False, type=bool))
        log.toggle.toggled.connect(lambda enabled: self.settings.setValue("window/videoPreviewVerbose", enabled))
        log.output.setMaximumHeight(16777215)
        log.output.setMinimumHeight(48)
        log.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        log.layout().setStretch(1, 1)
        self.preview_log_split = QSplitter(Qt.Orientation.Vertical)
        self.preview_log_split.setObjectName('previewLogSplit')
        self.preview_log_split.setChildrenCollapsible(False)
        self.preview_log_split.setStyleSheet(
            'QSplitter#previewLogSplit::handle{background:#2d3642;border-top:1px solid #627287;border-bottom:1px solid #141a22}'
            'QSplitter#previewLogSplit::handle:hover{background:#526780}')
        preview_layout = self.render_queue_panel.controls.layout()
        self.preview_log_split.addWidget(self.render_queue_panel.list)
        self.preview_log_split.addWidget(log)
        self.preview_log_split.setStretchFactor(0, 4)
        self.preview_log_split.setStretchFactor(1, 1)
        self.preview_log_split.handle(1).setToolTip("Resize queue and verbose output")
        preview_layout.addWidget(self.preview_log_split, 2)
        log.toggle.toggled.connect(self.update_preview_log_split)
        self.preview_log_split.splitterMoved.connect(self.save_preview_log_split)
        self.update_preview_log_split(log.toggle.isChecked())
        from .network_render import NetworkRenderController
        self.network_render=NetworkRenderController(self)
        from .cast_preview import CastPreviewController
        self.cast_preview=CastPreviewController(self)
        toggle = self.render_queue_panel.preview_toggle
        toggle.setChecked(self.settings.value('window/renderPlayerVisible', True, type=bool))
        self.set_render_player_visible(toggle.isChecked())
        toggle.toggled.connect(self.set_render_player_visible)
        split.splitterMoved.connect(self.save_render_player_height)

    def save_render_player_height(self, *_):
        height = self.render_player_split.sizes()[0]
        if height > 0:
            self.settings.setValue('window/renderPlayerHeight', height)
            self.queue_settings_sync()

    def set_render_player_visible(self, visible):
        toggle = self.render_queue_panel.preview_toggle
        description = 'Hide render player' if visible else 'Show render player'
        toggle.setToolTip(description)
        toggle.setAccessibleName(description)
        panel = self.render_preview_panel
        panel.setVisible(visible)
        if visible:
            height = self.settings.value('window/renderPlayerHeight', 260, type=int)
            self.render_player_split.setSizes([height, max(1, self.render_player_split.height() - height - 8)])
        panel.set_preview_visible(visible and self.render_queue_dock.isVisible())
        self.settings.setValue('window/renderPlayerVisible', visible)

    def update_preview_log_split(self, expanded):
        handle = self.preview_log_split.handle(1)
        self.preview_log_split.setHandleWidth(7 if expanded else 0)
        handle.setEnabled(expanded)
        if expanded:
            self.local_video_log.setMaximumHeight(16777215)
            saved = self.settings.value('window/previewLogSplit/' + self.project_type)
            if isinstance(saved, list) and len(saved) == 2:
                sizes = [int(size) for size in saved]
            else:
                height = self.preview_log_split.height()
                sizes = [max(90, height-160), 160]
            self.preview_log_split.setSizes(sizes)
        else:
            header_height = self.local_video_log.minimumSizeHint().height()
            self.local_video_log.setMaximumHeight(header_height)
            self.preview_log_split.setSizes([self.preview_log_split.height(), header_height])

    def save_preview_log_split(self, *_):
        if self.local_video_log.toggle.isChecked():
            self.settings.setValue('window/previewLogSplit/' + self.project_type, self.preview_log_split.sizes())
            self.queue_settings_sync()

    def timeline_group_status(self, project_id, group, fallback=None):
        if project_id == self.current_project_id:
            options = self.render_group_options
        else:
            state = self.project_sessions.get(project_id, {}).get('state', {})
            options = state.get('renderGroupOptions', {})
        status = options.get(str(group), {}).get('statusTag')
        if status is not None:
            return status
        if fallback is not None:
            return fallback
        # Older queues stored the status on the render tile alone.
        return next((job.status_tag for job in reversed(self.render_queue.jobs)
                     if job.project_id == project_id and job.render_group == str(group) and job.status_tag), '')

    def set_timeline_group_status(self, project_id, group, name):
        key = str(group)
        if project_id == self.current_project_id:
            options = self.render_group_options
        else:
            session = self.project_sessions.get(project_id, {})
            if 'state' not in session:
                self.open_library_project(project_id=project_id, on_open=lambda:
                    self.set_timeline_group_status(project_id, group, name))
                return
            options = session['state'].setdefault('renderGroupOptions', {})
            session['dirty'] = True
        options.setdefault(key, {})['statusTag'] = name
        for job in self.render_queue.jobs:
            if job.project_id == project_id and job.render_group == key:
                job.status_tag = name
        if project_id == self.current_project_id:
            self.refresh_group_status_colors()
            self.mark_dirty()
        self.render_queue.changed.emit()

    def refresh_group_status_colors(self):
        self.extension_brackets.update()
        if self.shot_sequence_panel.shots.count():
            self.shot_sequence_panel.refresh_status_colors(self.project_status_tags())
        palette = self.render_queue_panel.status_colors
        for row in range(self.timeline.count()):
            card = self.timeline.itemWidget(self.timeline.item(row))
            if isinstance(card, SegmentCard):
                tag = self.timeline_group_status(self.current_project_id, card.segment.render_group)
                card.set_group_color(palette.get(tag.casefold()))

    def open_render_project(self, project_id, group=None):
        self._tile_navigation = token = object()

        def reveal_group():
            if token is not self._tile_navigation or group is None or project_id != self.current_project_id:
                return
            sequence = self.workspace_engine == 'shot_sequence'
            segments = self.shot_sequence_panel.sequence_shots if sequence else self.segments
            rows = [i for i, segment in enumerate(segments) if str(segment.render_group) == str(group)]
            if not rows:
                return
            self.timeline_dock.show()
            self.timeline_dock.raise_()
            view = self.shot_sequence_panel.shots if sequence else self.timeline
            if rows[-1] >= view.count() or (sequence and rows[-1] >= len(view.clips)):
                return
            row = view.currentRow() if view.currentRow() in rows else rows[0]
            bar = view.horizontalScrollBar()
            start = bar.value()
            if sequence:
                view.setCurrentRow(row)
            else:
                view._cancel_smooth_scroll()
                self.select_timeline_group(segments[row].render_group, row=row)
            # Qt auto-reveals current items. Restore the starting position before painting.
            bar.setValue(start)

            def center():
                if (token is not self._tile_navigation or self.current_project_id != project_id
                        or view.currentRow() != row or rows[-1] >= view.count()
                        or bar.value() != start):
                    return
                width = view.viewport().width()
                first, last = rows[0], rows[-1]
                if sequence:
                    if last >= len(view.clips):
                        return
                    initial = view.scale
                    begin = min(view.clips[i]['start'] for i in rows)
                    end = max(view.clips[i]['end'] for i in rows)
                    available = width - view.LEFT
                    scale = min(500, max(1, available - 24) / max(.001, end - begin))
                    target = (begin + end) * scale / 2 - available / 2
                    previous = getattr(view, '_tile_motion', None)
                    if previous:
                        previous.stop()
                        previous.deleteLater()
                else:
                    initial = self.pixels_per_second
                    durations = self.grouped_sequence.display_durations()
                    chrome = self.extension_chrome()
                    begin = sum(durations[:first])
                    duration = sum(durations[first:last + 1])
                    extra = sum(chrome[first:last + 1])
                    scale = min(self.timeline_scale.maximum(), max(1, width - extra - 24) / max(.001, duration))
                    target = (begin + duration / 2) * scale + sum(chrome[:first]) + (extra - width) / 2
                    view._cancel_smooth_scroll()

                animation = Motion(view, 400, easing=QEasingCurve.Type.InOutCubic)
                if sequence:
                    view._tile_motion = animation
                    bar.sliderPressed.connect(animation.stop)
                else:
                    view._scroll_animation = animation
                    view._scroll_target = max(0, round(target))
                    animation.finished.connect(view._smooth_scroll_finished)

                def move(progress):
                    if (token is not self._tile_navigation or self.current_project_id != project_id
                            or view.currentRow() != row or last >= view.count()):
                        return
                    zoom = initial + (scale - initial) * progress
                    if sequence:
                        view._fit = False
                        view.scale = zoom
                        view.resize_canvas()
                    else:
                        self.timeline_fit_mode = False
                        self.autofit_tail_extension = 0
                        self.pixels_per_second = zoom
                        self.ruler.set_scale(zoom)
                        blocked = self.timeline_scale.blockSignals(True)
                        self.timeline_scale.setValue(max(1, round(zoom)))
                        self.timeline_scale.blockSignals(blocked)
                        self.update_timeline_layout(geometry_only=True, keep_scroll=True)
                    bar.setValue(round(start + (max(0, target) - start) * progress))

                animation.value_changed.connect(move)
                animation.start()
            QTimer.singleShot(0, view, center)

        if project_id == self.current_project_id:
            reveal_group()
        elif project_id:
            def opened():
                if token is not self._tile_navigation:
                    return
                reveal_group()
                selected = self.render_queue_panel.selected_job()
                if selected and selected.project_id == project_id and selected.render_group == group:
                    self.open_selected_render_preview()
            self.open_library_project(project_id=project_id, reveal=True, on_open=opened)

    def export_render_result(self,job):
        source=Path(job.output_path)
        if not source.is_file():return
        meta=next((record for record in self.library_records() if str(record.get('id',''))==job.project_id),{})
        state=self.project_sessions.get(job.project_id,{}).get('state',{})
        directory=(self.export_directory() if job.project_id==self.current_project_id else
                   self.export_directory(str(state.get('downloadDirectory',meta.get('downloadDirectory')) or '')))
        target=self.next_export_path(source.name,directory=directory)
        self.start_disk_job(shutil.copy2,(source,target),lambda result:self.record_export(target),
                            lambda error:self.export_failed(target,error),serialized=True)

    def refresh_render_scope(self):
        if not hasattr(self,'render_scope'):return
        groups = tuple(self.render_groups())
        if self.render_scope.count() and groups == getattr(self, '_render_scope_groups', None):
            return
        self._render_scope_groups = groups
        selected = self.render_scope.currentData()
        self.render_scope.blockSignals(True);self.render_scope.clear();self.render_scope.addItem('All groups',None)
        for index,group in enumerate(groups):self.render_scope.addItem((self.render_group_options.get(str(group),{}).get('groupName') or f'Group {index+1}') + ' only',group)
        self.render_scope.addItem('Missing group videos only','__missing_group_videos__')
        found=self.render_scope.findData(selected)
        self.render_scope.setCurrentIndex(max(0,found));self.render_scope.setVisible(len(groups)>1)
        self.render_scope.blockSignals(False)

    def generate_missing_group_videos(self, *, force_render=False):
        if hasattr(self, 'frame_preparation') and self.frame_preparation.defer(
                self.generate_missing_group_videos, force_render=force_render):
            return
        self.store_render_group()
        missing=[]
        for group,items in self.render_groups().items():
            path=self.render_group_options.get(str(group),{}).get('clip',{}).get('path','')
            if items and not (path and Path(path).is_file()):missing.append(group)
        if not missing:
            self.statusBar().showMessage('No groups without an attached video.',10000)
            return
        before={job.id for job in self.render_queue.jobs};was_paused=self.render_queue.paused
        self.render_queue.set_paused(True)
        try:
            for group in missing:
                self.render_scope.setCurrentIndex(self.render_scope.findData(group))
                count=len(self.render_queue.jobs)
                self.generate_local_video(force_render=force_render, join_project_group=False)
                if len(self.render_queue.jobs)==count:break  # Keep the existing validation message.
            created=[job for job in self.render_queue.jobs if job.id not in before]
            if len(created)>1:
                ident=uuid4().hex
                for job in created:
                    job.group_id=ident
                    job.group_title=self.render_queue_panel.job_name.text().strip() or (self.current_project_name or 'Untitled video')
                self.render_queue.changed.emit()
        finally:
            self.render_scope.setCurrentIndex(self.render_scope.findData('__missing_group_videos__'))
            self.render_queue.set_paused(was_paused)

    def generate_group_video_batch(self, *, force_render=False):
        """Queue generated groups while retaining full-length source-only clips."""
        if hasattr(self, 'frame_preparation') and self.frame_preparation.defer(
                self.generate_group_video_batch, force_render=force_render):
            return
        self.store_render_group()
        candidates=[]
        for group,items in self.render_groups().items():
            options=self.render_group_options.setdefault(str(group),{})
            # Older projects may have an authored video but no explicit group
            # attachment. Reuse that managed source without copying/truncating it.
            if not options.get('clip',{}).get('path') and len(items)==1 and items[0].kind=='video':
                source=items[0]
                if source.media_path and Path(source.media_path).is_file():
                    options['clip']=dict(path=source.media_path,preview_path=source.preview_path,
                        duration=source.duration,trim_start=int(source.trim_start or 0),
                        media_duration_frames=source.media_duration_frames)
            source_only=options.get('attachedVideoOnly') or (options.get('clip',{}).get('path')
                and not any(item.kind=='text' for item in items))
            if not source_only:candidates.append(group)
        if not candidates:
            self.statusBar().showMessage('All groups contain existing source videos. Select a group explicitly to regenerate it.',10000);return
        before={job.id for job in self.render_queue.jobs};was_paused=self.render_queue.paused
        self.render_queue.set_paused(True)
        try:
            for group in candidates:
                self.render_scope.setCurrentIndex(self.render_scope.findData(group))
                count=len(self.render_queue.jobs)
                self.generate_local_video(force_render=force_render, join_project_group=False)
                if len(self.render_queue.jobs)==count:break
            created=[job for job in self.render_queue.jobs if job.id not in before]
            if len(created)>1:
                ident=uuid4().hex
                for job in created:
                    job.group_id=ident
                    job.group_title=self.render_queue_panel.job_name.text().strip() or (self.current_project_name or 'Untitled video')
                self.render_queue.changed.emit()
            if created:self.mark_dirty()
        finally:
            self.render_scope.setCurrentIndex(self.render_scope.findData(None))
            self.render_queue.set_paused(was_paused)

    def queue_timeline_group(self, group, priority):
        from .render_queue import render_destination
        if group not in self.render_groups():
            return
        if priority != 'queue':
            target = self.network_render.target
            destination = render_destination('network', target) if target else ('local', '')
            pending = next((job for job in self.render_queue.jobs
                            if job.project_id == str(self.current_project_id) and job.kind == 'Video'
                            and job.render_group == str(group) and job.destination == destination
                            and job.state == 'Waiting'), None)
            if pending is not None:
                if priority == 'next':
                    self.render_tile_next(pending)
                else:
                    self.render_queue_panel.render_now_with_focus(pending, tile_id=pending.id)
                return
        job = self.generate_local_video(selected_group=group, force_render=True)
        if job is not None and job.state == 'Waiting':
            if priority == 'next':
                self.render_queue.schedule_next(job)
            elif priority == 'now':
                self.render_queue_panel.render_now_with_focus(job, tile_id=job.id)

    def generate_local_video(self, *, force_render=False, predecessor_jobs=None, join_project_group=True,
                             selected_group=None):
        if selected_group is None:
            selected_group = self.render_scope.currentData()
        if hasattr(self, 'frame_preparation') and self.frame_preparation.defer(
                self.generate_local_video, force_render=force_render, predecessor_jobs=predecessor_jobs, join_project_group=join_project_group, selected_group=selected_group):
            return
        if selected_group is None and len(self.render_groups())>1:
            self.generate_group_video_batch(force_render=force_render);return
        if selected_group=='__missing_group_videos__':
            self.generate_missing_group_videos(force_render=force_render);return
        if not self.current_project_id:
            self.initialize_empty_library_project(None)
            if not self.current_project_id:return
            self.save_library_project(automatic=True)
        profile = self.network_render.client_profile('video') if self.network_render.target else load_profile(self.settings)
        try:
            if self.network_render.target:self.network_render.validate(profile, "video")
            else:validate_profile(profile,"video")
        except ValueError as error:
            QMessageBox.information(self, "Video render setup", str(error))
            if not self.network_render.target:self.open_settings()
            return
        self.store_render_group()
        all_groups=copy.deepcopy(list(self.render_groups().items()))
        grouped_segments=[entry for entry in all_groups if selected_group is None or entry[0]==selected_group]
        if not grouped_segments:
            self.statusBar().showMessage('Add timeline segments before rendering.',8000);return
        extensions=max(0,len(grouped_segments)-1)
        extra_references = copy.deepcopy([r for r in self.active_reference_images() if r])
        from .render_groups import input_stamp,production_prompt
        contexts=[copy.deepcopy(self.render_group_options.get(str(group),{}).get('context') or self.capture_render_group()) for group,items in grouped_segments]
        for context in contexts:
            context['output'] = self.project_output()
        prompts=[prompt_content(production_prompt(context),preserve_spacing=True) for context in contexts]
        if any(not value.strip() for value in prompts):
            self.statusBar().showMessage('Write or generate the Unified Prompt for each group before rendering.',10000);return
        group_references=[]
        for context in contexts:
            definition=context.get('workspaceDefinition') or self.workspace_definitions.get(context.get('projectType'),{})
            refs=definition.get('references',{})
            enabled=definition.get('engine') in {'minimax_references','generic'} and refs.get('enabled') and refs.get('untimed_slots',0)>0
            group_references.append([value for index,value in enumerate(context.get('minimaxH3',{}).get('referenceImages',[]))
                if enabled and value and index<refs.get('untimed_slots',0) and value.get('role','identity') in refs.get('kinds',[])])
        from .local_generation import validate_video_limits
        try:
            group_profiles=[self.network_render.group_profile(profile,self.render_group_definition(group)) for group,_ in grouped_segments]
            width, height = self.conditioning_encoder_size()
            for (group, _), item in zip(grouped_segments, group_profiles):
                validate_video_limits(item, width, height, self.render_group_duration(group))
                if self.network_render.target:self.network_render.validate(item,'video')
                else:validate_profile(item,'video')
        except ValueError as error:
            QMessageBox.information(self,'Local video setup',str(error));return
        profile=group_profiles[0]
        dependency_revisions={str(group):self.render_group_options.get(str(group),{}).get('dependencyRevision',0) for group,_ in grouped_segments}
        attachment_revisions={str(group):self.render_group_options.get(str(group),{}).get('attachmentRevision',0) for group,_ in grouped_segments}
        stamps={str(group):input_stamp(items,context) for (group,items),context in zip(grouped_segments,contexts)}
        prompt=prompts[0];extra_references=group_references[0]
        conditioning_segments = copy.deepcopy(grouped_segments[0][1])
        cache=self.video_render_cache
        request = dict(kind="video", profile=profile, prompt=prompt,
            duration=self.render_group_duration(grouped_segments[0][0]), width=width, height=height,
            steps=profile["video_steps"], seed=profile["video_seed"])
        from .blend_conditioning import accepts_incoming_tail, append_incoming, append_outgoing, outgoing_spec, stored_group_clip, incoming_clip_duration
        outgoing_specs = {group: outgoing_spec(self, group, items, profile['video_variant'])
                          for (group, items), profile in zip(grouped_segments, group_profiles)}
        selected_incoming_side=self.extension_transition(selected_group).get('side','source') if selected_group is not None else 'source'
        from .blend_conditioning import group_crop
        group_crops = {key: group_crop(self, key) for key, _ in all_groups}
        selected_crop=None
        selected_continuation=None
        continuation_job=None
        if selected_group is not None:
            position=next(index for index,(group,items) in enumerate(all_groups) if group==selected_group)
            transition=self.extension_transition(selected_group)
            if (position and accepts_incoming_tail(conditioning_segments) and transition['blend'] != 'cut'
                    and transition['overlap'] > 0):
                previous=all_groups[position-1][0]
                selected_crop = group_crops.get(previous)
                previous_options=self.render_group_options.get(str(previous),{})
                clip=stored_group_clip(self.render_group_options, previous)
                eligible = self.render_queue.jobs if predecessor_jobs is None else predecessor_jobs
                continuation_job=next((job for job in reversed(eligible)
                    if job.kind=='Video' and job.render_group==str(previous)
                    and job.state in {'Waiting','Rendering'} and not job.cancel.is_set()
                    and self.resolve_video_key(job.workspace_key)==self.video_preview_key()),None)
                if continuation_job is not None:
                    # Resolve the output only when the queue has completed this
                    # dependency; attaching it to the preview is asynchronous.
                    parent_length = self.render_group_duration(previous)
                    selected_continuation=(None,parent_length,transition['overlap'],profile['video_variant'],0)
                elif clip:
                    previous_duration=incoming_clip_duration(clip, self.render_group_duration(previous), profile['video_variant'])
                    selected_continuation=(clip['path'],previous_duration,transition['overlap'],profile['video_variant'],float(clip.get('trim_start') or 0))
        block_durations = [self.render_group_duration(group) for group,items in grouped_segments] if extensions else [float(request['duration'])]
        from .local_generation import video_limit_frames,align_h3_frames,video_request_frames
        if extensions and any(not length>0 or video_request_frames(dict(profile=block_profile,duration=length))>video_limit_frames(block_profile)
                              for length,block_profile in zip(block_durations,group_profiles)):
            QMessageBox.information(self,'Video extensions','Set each generated block within the selected render host’s maximum frame count using the timeline length control.')
            return
        blend_settings=[self.extension_transition(group) for group,items in grouped_segments[1:]]
        if extensions: request['duration'] = block_durations[0]
        request['frame_count']=video_request_frames(dict(profile=profile,duration=request['duration']))
        workspace = (self.workspace_revision, self.current_project_id, self.project_type)
        import threading
        video_cancel=threading.Event()
        preview_key = self.video_preview_key(workspace)
        generation = self._video_generation_counts.get(preview_key,0)+1
        self._video_generation_counts[preview_key] = generation
        previous_preview = getattr(self.render_preview_panel, "pending_preview_path", "")
        def current(): return self.resolve_video_key(preview_key)==self.video_preview_key()
        def event(value):
            job = self.render_queue.callback_job
            if not self.accepts_video_preview(job):
                return
            if value.get('kind')=='preview':
                self._video_preview_cache[self.resolve_video_key(preview_key)] = {**value,'generation':generation}
            if not current() and job is not getattr(self, '_queue_video_job', None): return
        def operation(cancel=video_cancel):
            from .local_conditioning import video_references
            from .project_archive import materialize_source
            for segment in conditioning_segments:
                if segment.kind in ('image','video'):materialize_source(segment)
            conditioning = video_references(conditioning_segments, [], request['duration'])
            if selected_continuation:
                path,duration,overlap,mode,trim_start=selected_continuation
                if continuation_job is not None:path=continuation_job.output_path
                append_incoming(conditioning, path, duration, overlap, mode, trim_start, selected_incoming_side, selected_crop)
            from .render_cache import cached_render
            append_outgoing(conditioning,outgoing_specs.get(grouped_segments[0][0]),request['duration'],profile['video_variant'])
            prepared={**request,'conditioning':conditioning,'references':extra_references}
            return cached_render(cache,grouped_segments[0][0],prepared,conditioning_segments,
                                 lambda:run_request(prepared,cancel=cancel),cancel)
        def finish():
            self.update_render_controls()
            if current() and self.accepts_video_preview(self.render_queue.callback_job):self.local_video_pill.hide()
            if current(): self.render_preview_panel.player.setLoops(QMediaPlayer.Loops.Once)
        def cancelled():
            finish()
            if current():self.grouped_sequence.show_group()
        def attachment_revision(group, result):
            return result.get('_timeline_attachment_revision', attachment_revisions[str(group)])
        def attachment_is_current(group, result):
            return (workspace[1] != self.current_project_id
                    or self.group_attachment_revision_matches(group, attachment_revision(group, result)))
        def save_cache(group,result):
            if not attachment_is_current(group, result):
                return
            record=result.get('_cache_record')
            if record:
                record={**record,'inputStamp':stamps[str(group)],'result':{**record['result'],**{key:result[key] for key in ('first_frame','last_frame') if key in result}}}
                cache[str(group)]=record
                self.persist_video_render_cache(workspace,cache)
            active=self.render_queue.callback_job
            if active and result.get('reused'):active.message='Reused completed block'
        def ready(result):
            if any(not attachment_is_current(group, result) for group, _ in grouped_segments):
                finish()
                return
            if not extensions:
                save_cache(grouped_segments[0][0],result)
                group = grouped_segments[0][0]
                self.attach_group_video(result['path'], group, workspace, attachment_revision(group, result),
                                        imported_shots=result.get('_project_shots'))
            self._video_preview_cache[self.resolve_video_key(preview_key)] = {'kind':'final','path':result['path'],'generation':generation,'groupStamps':copy.deepcopy(stamps),'blendSettings':copy.deepcopy(blend_settings)}
            finish()
            key=self.resolve_video_key(preview_key)
            result_scope=(workspace[0],key[1],workspace[2]) if key[0]=='project' else workspace
            # Group attachments are committed by the same path as Add Video.
            if current():
                metadata=self.current_library_metadata()
                if metadata:
                    metadata['previewGroupStamps']=copy.deepcopy(stamps);metadata['previewBlendSettings']=copy.deepcopy(blend_settings)
                    self.persist_library_metadata(metadata)

            if not current():
                self.statusBar().showMessage("Queued video saved for its original project.", 8000); return
            if self.accepts_video_preview(self.render_queue.callback_job):
                self.render_preview_panel.set_project(self.current_project_name or "Generated video", result["path"], preserve_frame=True)
            self._local_result_video = {"scope": result_scope, "path": result["path"]}
            self.statusBar().showMessage("Local video ready · " + result["path"], 12000)
        def failed(message):
            finish()
            if current():
                self.grouped_sequence.show_group()
                self.statusBar().showMessage(str(message), 15000)
        def started():
            self.update_render_controls()
            if current():
                self.render_queue_dock.show()
                self.render_preview_panel._generation_autoplay=True
        if not extensions:
            from .queue_persistence import video_spec
            from .render_widgets import video_details
            continuation=None
            if selected_continuation:
                path,length,overlap,mode,trim=selected_continuation
                continuation=dict(path=path or '',duration=length,overlap=overlap,trim_start=trim,side=selected_incoming_side,video_crop=selected_crop)
            portable=video_spec(request,conditioning_segments,extra_references,continuation=continuation,
                previous_job=continuation_job.id if continuation_job is not None else '',workspace_type=self.project_type,
                attachment_revision=attachment_revisions[str(grouped_segments[0][0])],outgoing=outgoing_specs.get(grouped_segments[0][0]))
            job = self.start_render_job(operation,(),ready,failed,title=self.current_project_name or 'Untitled video',
                source='local',model='MiniMax H3',kind='Video',mode=profile['video_variant'],
                details=video_details(request),
                progress=event,cancel=video_cancel,started=started,cancelled=cancelled,
                workspace_key=preview_key,generation_number=generation,render_group=grouped_segments[0][0],
                dependencies=(continuation_job.id,) if continuation_job is not None else (),
                join_project_group=join_project_group and predecessor_jobs is None,
                replay_factory=lambda cancel,mapping:lambda:operation(cancel),force_render=force_render,portable=portable)
            self.statusBar().showMessage(f'Video generation {generation} queued.', 5000)
            return job
        from .video_extensions import blend_blocks, add_block_thumbnails
        from .local_generation import LOCAL_PROGRESS
        group_id = uuid4().hex
        group_title = self.render_queue_panel.job_name.text().strip() or (self.current_project_name or 'Untitled video')
        blocks = []
        was_paused = self.render_queue.paused
        self.render_queue.set_paused(True)
        try:
            for index in range(extensions + 1):
                previous = blocks[-1] if blocks else None
                block_duration = block_durations[index]
                block_cancel = threading.Event()
                transition = blend_settings[index-1] if index else None
                borrow_previous = bool(previous and accepts_incoming_tail(grouped_segments[index][1])
                                       and transition['blend'] != 'cut' and transition['overlap'] > 0)
                def render_block(previous=previous, block_duration=block_duration, previous_duration=block_durations[index-1], block_segments=grouped_segments[index][1], group=grouped_segments[index][0], previous_group=grouped_segments[index-1][0],block_prompt=prompts[index],block_refs=group_references[index],block_cancel=block_cancel,transition=transition,block_profile=group_profiles[index],borrow_previous=borrow_previous):
                    if previous is None:
                        result=operation(block_cancel)
                        return add_block_thumbnails(result,block_duration,block_cancel)
                    if block_cancel.is_set(): raise RuntimeError('Extension cancelled.')
                    from .local_conditioning import video_references
                    from .project_archive import materialize_source
                    for segment in block_segments:
                        if segment.kind in ('image','video'):materialize_source(segment)
                    conditioning = video_references(block_segments,[],block_duration)
                    if borrow_previous:
                        parent_length = previous_duration
                        append_incoming(conditioning, previous.output_path, parent_length, transition['overlap'],
                                        block_profile['video_variant'], 0, transition.get('side','source'), group_crops.get(previous_group))
                    from .render_cache import cached_render
                    prepared={**request,'profile':block_profile,'prompt':block_prompt,'duration':block_duration,'frame_count':align_h3_frames(block_duration),
                              'conditioning':conditioning,'references':block_refs,'transition':transition,'dependencyRevision':dependency_revisions[str(group)]}
                    append_outgoing(conditioning,outgoing_specs.get(group),block_duration,block_profile['video_variant'])
                    previous_result=cache.get(str(previous_group),{}).get('result',{})
                    previous_token=previous_result.get('render_token') or previous.output_path
                    result=cached_render(cache,group,prepared,block_segments,
                        lambda:run_request(prepared,cancel=block_cancel),block_cancel,previous_token)
                    return add_block_thumbnails(result,block_duration,block_cancel)
                def block_ready(result,group=grouped_segments[index][0]):
                    if not attachment_is_current(group, result):
                        finish()
                        return
                    save_cache(group,result)
                    self.attach_group_video(result['path'], group, workspace, attachment_revision(group, result),
                                            imported_shots=result.get('_project_shots'))
                    finish()
                    self._video_block_frames.setdefault(self.resolve_video_key(preview_key),{})[str(group)]={key:result.get(key,'') for key in ('first_frame','last_frame')}
                    if current():
                        self.position_extension_boxes()
                from .queue_persistence import video_spec
                continuation=(dict(path='',duration=block_durations[index-1],overlap=transition['overlap'],
                                   trim_start=0,side=transition.get('side','source')) if borrow_previous else None)
                portable=video_spec({**request,'profile':group_profiles[index],'prompt':prompts[index],'duration':block_duration},
                    grouped_segments[index][1],group_references[index],continuation=continuation,
                    previous_job=previous.id if previous is not None else '',workspace_type=self.project_type,
                    attachment_revision=attachment_revisions[str(grouped_segments[index][0])],outgoing=outgoing_specs.get(grouped_segments[index][0]))
                job = self.start_render_job(render_block, (), block_ready, failed,
                    title=self.current_project_name or 'Untitled video', source='local', model='MiniMax H3', kind='Video',mode=group_profiles[index]['video_variant'],
                    details=(f"Previous block · trailing {transition['overlap']:.2f}s conditions time 0"
                             if index and transition['blend'] != 'cut' else 'Original timeline conditioning'),
                    progress=event, cancel=block_cancel, started=started, cancelled=cancelled,
                    group_id=group_id, group_title=group_title,
                    dependencies=(previous.id,) if previous else (), intermediate=True,
                    workspace_key=preview_key,generation_number=generation,render_group=grouped_segments[index][0],
                    replay_factory=lambda cancel,mapping,render=render_block,parent=previous:lambda:render(
                        block_cancel=cancel,previous=mapping.get(parent.id,parent) if parent is not None else None),
                    force_render=force_render,portable=portable)
                blocks.append(job)
        finally:
            self.render_queue.set_paused(was_paused)

    def persist_video_render_cache(self,workspace,cache):
        key=self.video_preview_key(workspace)
        if key[0]!='project':return
        path=storage_paths.metadata(project_library_path(), key[1])
        try:meta=json.loads(path.read_text(encoding='utf-8'))
        except (OSError,ValueError):return
        meta['videoRenderCache']=copy.deepcopy(cache)
        self.persist_library_metadata(meta)

    def resolve_video_key(self,key):
        while key in self._video_key_aliases:key=self._video_key_aliases[key]
        return key

    def video_preview_key(self,workspace=None):
        revision,project_id,project_type = workspace or (self.workspace_revision,self.current_project_id,self.project_type)
        if project_id==self.current_project_id and self.video_extensions:
            project_type=self.render_group_options.get('0',{}).get('context',{}).get('projectType',project_type)
            revision=getattr(self,'_group_video_revision',revision)
        elif project_id:
            state=self.project_sessions.get(str(project_id),{}).get('state',{})
            if state.get('videoExtensions'):project_type=state.get('renderGroupOptions',{}).get('0',{}).get('context',{}).get('projectType',project_type)
        return self.resolve_video_key(('project',str(project_id),project_type) if project_id else ('unsaved',revision,project_type))

    def accepts_video_preview(self, job):
        if job is None:
            selected = self.render_queue_panel.selected_job()
            return selected is None or selected.kind in ('Video','Group')
        selected_job = self.render_queue_panel.selected_job()
        if selected_job is not None and selected_job.kind not in ('Video','Group'):
            return False
        selected = getattr(self, '_queue_video_job', None)
        if selected is not None and selected in self.render_queue.jobs:
            return selected is job
        return job is next((entry for entry in self.render_queue.running_jobs
                            if entry.kind == 'Video' and entry.project_id == job.project_id
                            and entry.state == 'Rendering'), None)

    def show_video_render_preview(self,value,job=None):
        panel = self.render_preview_panel
        if not self.accepts_video_preview(job or self.render_queue.callback_job):
            return
        panel.set_rendering(True)
        key = self.video_preview_key()
        if getattr(panel, '_render_workspace_key', None) != key:
            panel.clear_project()
            panel._render_workspace_key = key
        if value.get('media') == 'latent_frames':
            if not panel.latent_player.active:
                panel.release_memory_video()
                panel._initial_media_pending = False
                panel.player.stop()
                panel.player.setSource(QUrl())
            panel._awaiting_render_frame = False
            panel._source_generation += 1
            panel._generation_preview_active = True
            panel._static_latent_active = False
            panel._memory_preview = False
            panel.pending_preview_path = value['path']
            panel.title.setText('Local video · live latent estimate · approximate colors')
            panel.latent_image.show();panel.latent_image.raise_();panel.condition_text.hide();panel.empty.hide();panel.video.hide()
            panel.play.setEnabled(True);panel.fullscreen.setEnabled(True);panel.export.setEnabled(False)
            panel.latent_player.load(value, panel._generation_autoplay)
            return
        if value.get("media") == "image":
            image = QImageReader(value["path"]).read()
            if image.isNull():return
            panel.show_static_image(f"Local video · live noisy latent · step {value.get('step',0)} · approximate colors",image)
            self.local_video_pill.reposition();self.local_video_pill.raise_()
            return
        if panel.pending_preview_path == value["path"] and panel.player.source().toLocalFile() == value["path"]:
            return
        panel.hold_render_frame()
        panel.condition_text.hide();panel.play.setEnabled(True)
        panel.release_memory_video()
        panel._memory_preview = False
        panel._source_generation += 1
        panel.pending_preview_path = value["path"]
        panel._generation_preview_active = True
        panel._initial_media_pending = True
        panel._initial_media_position = 0
        panel._tiny_movie = value.get('preview_mode') == 'tiny'
        panel._initial_media_autoplay = panel._tiny_movie and panel.isVisible() and panel._generation_autoplay
        panel.title.setText("Local video · live latent estimate · approximate colors" if value.get('preview_mode')=='noisy'
            else "Local video · TinyVAE" if value.get("preview_mode") == "tiny" else "Local video · denoised draft estimate")
        panel.empty.hide(); panel.video.show()
        if panel._static_latent_active:
            panel.latent_image.show()
            panel.latent_image.raise_()
        panel.export.setEnabled(False)
        panel.player.setSource(QUrl.fromLocalFile(value["path"]))
        panel.player.setLoops(QMediaPlayer.Loops.Infinite if panel._tiny_movie else QMediaPlayer.Loops.Once)
        if panel._initial_media_autoplay:
            panel.player.play()

    def restore_video_render_preview(self):
        panel=self.render_preview_panel
        # A library/selection refresh must not reload the last sampling event.
        if panel._rendering and getattr(panel,'_render_workspace_key',None)==self.video_preview_key():
            return True
        value = self._video_preview_cache.get(self.video_preview_key())
        if not value or not Path(value.get('path','')).is_file():return False
        if value['kind']=='final':
            panel = self.render_preview_panel
            panel.set_project(self.current_project_name or 'Generated video',value['path'],
                              preserve_frame=getattr(panel, '_render_workspace_key', None)==self.video_preview_key())
            self._local_result_video = {'scope':(self.workspace_revision,self.current_project_id,self.project_type),'path':value['path']}
        else:self.show_video_render_preview(value)
        return True

    def render_workspace_is_current(self,workspace):
        return (workspace[1]==self.current_project_id and workspace[2]==self.project_type
                and (bool(workspace[1]) or workspace[0]==self.workspace_revision))

    def render_target_segments(self,workspace):
        if self.render_workspace_is_current(workspace):return self.segments
        # Cached segments may share objects with this project's current mode.
        # Never apply an old-mode render through that cached alias.
        if workspace[1]==self.current_project_id:return []
        session=self.project_sessions.get(workspace[1],{}) if workspace[1] else {}
        state=session.get('state',{})
        return state.get('segments',[]) if state.get('projectType')==workspace[2] else []

    def snapshot_queued_video(self, job, original):
        from .video_job_bundle import capture_keyframe_sources, job_directory, snapshot

        source = job_directory(original.id) if original else None
        project = segments = project_name = None
        library_root = project_library_path()
        if source is None:
            if job.project_id == self.current_project_id:
                project = self.project_payload(include_media=False)
                segments = copy.deepcopy(self.segments)
                project_name = self.current_project_name
            else:
                project = storage_paths.archive(library_root, job.project_id)
        job.portable['input_bundle'] = True
        job.packing_inputs = True
        job.message = 'Saving render inputs…'

        def done(error=None):
            job.packing_inputs = False
            if job.state != 'Waiting':
                if job.state in ('Cancelled','Failed'):
                    self.render_queue.keep_submission(job)
                return
            job.message = ''
            if error:
                job.state = 'Failed'
                self.render_queue.keep_submission(job)
                job.error = f'Could not save queued video inputs: {error}'
                job.portable.pop('input_bundle', None)
                if job.failed:
                    job.failed(job.error)
                job.operation = job.finished = job.failed = job.progress = job.started = job.cancelled = None
                job.args = ()
            else:
                # Render Again also snapshots the original bundle, including
                # its authored inputs and resolved seed.
                for key in ('request', 'segments', 'references', 'outgoing', 'continuation'):
                    job.portable.pop(key, None)
            self.render_queue.changed.emit()
            self.render_queue._advance()

        metadata = storage_paths.metadata(library_root, job.project_id)
        from zipfile import BadZipFile
        spec = copy.deepcopy(job.portable)
        spec['source_group'] = int(job.render_group or 0)
        if job.project_id == self.current_project_id:
            job.portable['group_name'] = self.render_group_options.get(str(spec['source_group']),{}).get('groupName','')
        try:
            pinned = capture_keyframe_sources(spec, segments) if source is None else None
        except (OSError, ValueError, KeyError, BadZipFile) as error:
            done(str(error))
            return
        args = (job_directory(job.id), spec, project, segments, source, metadata, project_name, pinned)
        self.start_disk_job(snapshot, args, lambda _: done(), done, serialized=True, activity=('Render', 'Saving inputs'))

    def prepare_bundled_video(self, job):
        from .video_job_bundle import job_directory, render_inputs

        directory = job_directory(job.id)
        job.preview_run = uuid4().hex
        previous = job.portable.get('previous_job')
        # Render Again remaps the queue dependency to the new take.
        if job.dependencies and previous not in job.dependencies:
            previous = job.dependencies[-1]
        parent = next((candidate for candidate in self.render_queue.jobs if candidate.id == previous), None)
        predecessor = parent.output_path if parent else self.render_queue._removed_outputs.get(previous, '')
        profile = load_profile(self.settings)
        cache = copy.deepcopy(self.video_render_cache) if job.project_id == self.current_project_id else {}

        group = int(job.render_group or 0)
        if job.project_id == self.current_project_id:
            self.store_render_group()
            timeline = dict(conditioningAudio=dict(enabled=self.audio_panel.enabled.isChecked(), clips=self.audio_panel.conditioning_records()),
                            segments=copy.deepcopy(self.segments), renderGroupOptions=copy.deepcopy(self.render_group_options),
                            groupedSequence=copy.deepcopy(self.grouped_sequence.record()),
                            shotSequence=copy.deepcopy(self.shot_sequence_settings), shotSequenceMode=self.workspace_engine == 'shot_sequence')
        else:
            timeline = copy.deepcopy(self.project_sessions.get(job.project_id, {}).get('state'))
        project = storage_paths.archive(project_library_path(), job.project_id)
        dispatch_revision = [job.portable.get('attachment_revision', 0)]
        def resolve_edges(spec):
            from .render_groups import queued_timeline_inputs
            state = timeline
            if state is None:
                if not project.is_file():
                    return NotImplemented
                payload = read_project(project)
                options = payload.get('renderGroupOptions', {})
                try:
                    library = json.loads(project.with_suffix('.meta.json').read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    library = payload.get('library') or {}
                for key, entry in library.get('groupAttachments', {}).items():
                    option = options.setdefault(key, {})
                    if 'clip' in entry and entry.get('revision', 0) >= option.get('attachmentRevision', 0):
                        option.update(clip=entry['clip'], attachmentRevision=entry.get('revision', 0))
                state = dict(conditioningAudio=payload.get('conditioningAudio', {}),
                             segments=project_segments(payload, uuid4().hex), renderGroupOptions=options,
                             shotSequence=payload.get('shotSequence', {}), groupedSequence=payload.get('groupedSequence'), workspaceDefinition=payload.get('workspaceDefinition'))
            state.setdefault('shotSequenceMode', (state.get('workspaceDefinition') or {}).get('engine') == 'shot_sequence')
            if previous and (not predecessor or not Path(predecessor).is_file()):
                raise FileNotFoundError('The queued predecessor movie is unavailable.')
            parent_group = parent.render_group if parent else None
            if previous and parent_group is None:
                # Removed completed jobs retain their output and portable group records.
                from .video_job_bundle import load_inputs
                parent_group = load_inputs(job_directory(previous))['segments'][0]['render_group']
            dependencies = [(parent_group, predecessor, 0, True)] if previous else []
            resolved = queued_timeline_inputs(state, group, spec['request'], dependencies)
            dispatch_revision[0] = resolved[4]
            return resolved[2], resolved[3]

        def render():
            from .render_cache import cached_render
            from .video_job_bundle import reuse_video_artifacts

            if job.cancel.is_set():
                raise InterruptedError('Video render cancelled.')
            group = int(job.render_group or 0)
            with render_inputs(directory, profile, predecessor, job.cancel, resolve_edges=resolve_edges) as (request, records, media_root):
                request['profile']['video_preview_tiny'] = job.portable.get('tiny_preview', False)
                request['profile']['video_preview_run'] = job.preview_run
                result = cached_render(cache, group, request, records, lambda: run_request(request, cancel=job.cancel),
                                       job.cancel, media_root=media_root)
            if result.get('reused'):
                result = reuse_video_artifacts(directory, result)
            if job.intermediate:
                from .video_extensions import add_block_thumbnails
                result = add_block_thumbnails(result, request['duration'], job.cancel)
            return {**result, '_timeline_attachment_revision': dispatch_revision[0]}

        return render

    def prepare_queued_video(self, job):
        """Capture current editor data before the worker reads media or encodes inputs."""
        if job.portable.get('input_bundle'):
            return self.prepare_bundled_video(job)
        spec = copy.deepcopy(job.portable)
        request = spec['request']
        from .local_generation import queued_video_profile
        request['profile'] = queued_video_profile(load_profile(self.settings), request.get('profile', {}))
        request['profile']['video_preview_tiny'] = job.portable.get('tiny_preview', False)
        group = int(job.render_group or 0)
        project = storage_paths.archive(project_library_path(), job.project_id)
        if job.project_id == self.current_project_id:
            self.store_render_group()
            state = dict(conditioningAudio=dict(enabled=self.audio_panel.enabled.isChecked(), clips=self.audio_panel.conditioning_records()),
                         segments=self.segments, renderGroupOptions=self.render_group_options,
                         groupedSequence=self.grouped_sequence.record(),
                         shotSequence=self.shot_sequence_settings, shotSequenceMode=self.workspace_engine == 'shot_sequence')
        else:
            state = self.project_sessions.get(job.project_id, {}).get('state')
        state = copy.deepcopy(state)
        if state and 'shotSequenceMode' not in state:
            state['shotSequenceMode'] = (state.get('workspaceDefinition') or {}).get('engine') == 'shot_sequence'
        dependencies = {spec.get('previous_job'), *job.dependencies}
        earlier_jobs = self.render_queue.jobs[:self.render_queue.jobs.index(job)]
        predecessors = [
            (candidate.render_group, candidate.output_path, candidate.portable.get('attachment_revision', 0),
             candidate.id in dependencies)
            for candidate in reversed(earlier_jobs)
            if candidate.kind == 'Video' and candidate.project_id == job.project_id
            and candidate.state == 'Complete' and candidate.output_path
        ]
        cache = copy.deepcopy(self.video_render_cache) if job.project_id == self.current_project_id else {}
        intermediate = job.intermediate
        cancel = job.cancel

        def render():
            from .local_conditioning import video_references
            from .render_cache import cached_render
            from .render_groups import queued_timeline_inputs

            if cancel.is_set():
                raise RuntimeError('Video render cancelled.')
            timeline = state
            if timeline is None:
                payload = read_project(project, storage_paths.assets(project_library_path(), job.project_id))
                project_options = payload.get('renderGroupOptions', {})
                try:
                    library = json.loads(project.with_suffix('.meta.json').read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    library = payload.get('library') or {}
                for key, entry in library.get('groupAttachments', {}).items():
                    options = project_options.setdefault(key, {})
                    revision = entry.get('revision', 0)
                    if revision >= options.get('attachmentRevision', 0) and 'clip' in entry:
                        options.update(clip=entry['clip'], attachmentRevision=revision)
                timeline = dict(conditioningAudio=payload.get('conditioningAudio', {}),
                             segments=project_segments(payload, uuid4().hex), renderGroupOptions=project_options,
                                groupedSequence=payload.get('groupedSequence', {}),
                                shotSequence=payload.get('shotSequence', {}), shotSequenceMode=(payload.get('workspaceDefinition') or {}).get('engine') == 'shot_sequence')
            items, duration, incoming, outgoing, revision = queued_timeline_inputs(
                timeline, group, request, predecessors)
            for segment in items:
                if segment.kind in {'image', 'video'}:
                    materialize_source(segment)
            conditioning = video_references(items, [], duration)
            from .blend_conditioning import append_incoming, append_outgoing
            variant = request['profile']['video_variant']
            if incoming:
                append_incoming(conditioning, incoming['path'], incoming['duration'], incoming['overlap'],
                                variant, incoming['trim_start'], incoming['side'], incoming.get('video_crop'))
            append_outgoing(conditioning, outgoing, duration, variant)
            conditioning.extend(request.pop('_track_audio', []))
            from .local_generation import align_h3_frames
            prepared = {**request, 'duration': duration, 'frame_count':align_h3_frames(duration), 'conditioning': conditioning, 'references': spec.get('references', [])}
            result = cached_render(cache, group, prepared, items, lambda: run_request(prepared, cancel=cancel), cancel)
            if intermediate:
                from .video_extensions import add_block_thumbnails
                result = add_block_thumbnails(result, duration, cancel)
            return {**result, '_timeline_attachment_revision': revision}

        return render

    @staticmethod
    def stage_queued_video(job, result):
        """Copy and probe the result before the queue can dispatch another job."""
        from .shot_sequence_widgets import import_shots

        source = result['path']
        from .revision_jobs import prepare_output, completed, project_root
        from .video_job_bundle import job_directory
        job_path = job_directory(job.id)
        managed = project_root(job_path) and (job_path/'Group.LTXD').exists()
        directory = storage_paths.assets(project_library_path(), job.project_id) / 'Video'
        if managed:
            movie = prepare_output(job_path,source)
            result = {**result, 'path':str(movie)}
        try:
            shots = import_shots([movie],movie.parent,in_place=True) if managed else import_shots([source], directory)
        except Exception as error:
            raise RuntimeError(f'Could not store rendered video at {source}: {error}') from error
        if job.cancel.is_set():
            for shot in shots:
                Path(shot.media_path).unlink(missing_ok=True)
            return result
        from .video_extensions import add_block_thumbnails
        staged = shots[0]
        edges = add_block_thumbnails({'path':staged.media_path}, min(staged.duration, result.get('duration') or staged.duration), job.cancel)
        staged._edge_frames = {name:edges[name] for name in ('first_frame','last_frame') if name in edges}
        if managed and not job.cancel.is_set():
            output = completed(job_path,movie)
            from .group_storage import translate
            published = Path(output['path']).parent.parent
            result = translate(result, job_path, published)
            for shot in shots:
                for field in ('media_path','preview_path'):
                    setattr(shot,field,translate(getattr(shot,field),job_path,published))
            staged._edge_frames = translate(staged._edge_frames,job_path,published)
            original = Path(translate(str(source),job_path,published)).resolve()
            movie = Path(output['path'])
            job_path = published
            if original.parent == job_path.resolve() and original != movie:
                original.unlink(missing_ok=True)
        return {**result, **staged._edge_frames, '_project_shots': shots}

    def start_render_job(self,operation,args,finished,failed,*,title,source,model,kind='Image',details='',progress=None,cancel=None,started=None,cancelled=None,project_id=None,**queue_options):
        destination=self.network_render.target if hasattr(self,'network_render') and source=='local' and kind in {'Video','Image','Audio'} else None
        if destination:
            source='network';queue_options['remote_target']=copy.deepcopy(destination)
        group = queue_options.get('render_group')
        if group is not None and queue_options.get('portable'):
            order = list(self.render_groups())
            if group in order:
                queue_options['portable']['display_group'] = order.index(group) + 1
        job=self.render_queue.enqueue(operation,args,finished,failed,title=self.render_queue_panel.job_name.text().strip() or title,
            project_id=self.current_project_id if project_id is None else project_id,
            source=source,model=model,kind=kind,details=details,progress=progress,cancel=cancel,
            started=started,cancelled=cancelled,**queue_options)
        self.render_queue_dock.show()
        self.render_queue_dock.raise_()
        return job

    def render_tile_next(self, job):
        queue = self.render_queue
        if job.kind == 'Group':
            members = [entry for entry in queue.jobs if entry.group_id == job.id]
            if not members:
                return
            job = next((entry for entry in members if entry.state == 'Waiting'), members[0])
        if job not in queue.jobs:
            return
        editable_video = job.kind == 'Video' and job.render_group is not None
        if job.state == 'Waiting' and (not editable_video or job.packing_inputs):
            queue.schedule_next(job)
            return
        if job.packing_inputs:
            return
        self.refresh_waiting_render(job, render_next=True)

    def refresh_waiting_render(self, job, render_now=False, *, render_next=False):
        queue = self.render_queue
        completed = job.state == 'Complete' and job.kind == 'Video' and job.render_group is not None
        if (job not in queue.jobs or job.packing_inputs or
                (not render_next and not completed and job.state != 'Waiting' and not queue.can_refresh_active_video(job))):
            return
        if job.project_id and job.project_id != self.current_project_id:
            self.open_library_project(project_id=job.project_id, on_open=lambda: self.refresh_waiting_render(job, render_now, render_next=render_next))
            return
        before = {entry.id for entry in queue.jobs}
        paused = queue.paused
        queue.set_paused(True)
        try:
            if job.kind == 'Video' and (not render_next or job.render_group is not None):
                group = int(job.render_group or 0)
                index = self.render_scope.findData(group)
                if index < 0 or group not in self.render_groups():
                    self.statusBar().showMessage('The original group is no longer on the timeline.', 8000)
                    return
                selection = self.render_scope.currentIndex()
                try:
                    if index >= 0:
                        self.render_scope.setCurrentIndex(index)
                    # A refreshed slot can only wait for producers ahead of it.
                    # An immediate render uses the timeline's current attachments.
                    predecessors = () if render_now else queue.jobs[:queue.jobs.index(job)]
                    if render_next:
                        predecessors = [entry for entry in queue.jobs
                                        if queue.is_running(entry) or entry.id in job.dependencies]
                    self.generate_local_video(force_render=True, predecessor_jobs=predecessors)
                finally:
                    self.render_scope.setCurrentIndex(selection)
            elif job.portable.get('type') == 'artwork':
                record = job.portable['record']
                segment = next((s for s in self.segments if s.id == record['id']), None)
                tools = self._available_artwork_tools()
                if segment is None or not tools:
                    self.statusBar().showMessage('The segment or artwork provider is unavailable.', 8000)
                    return
                registry = getattr(self, '_segment_render_jobs', {})
                for key in list(registry):
                    if registry[key] is job:
                        registry.pop(key)
                self._start_segment_artwork(segment.id, dict(id=segment.id, name=segment.name,
                    artworkPrompt=segment.artwork_prompt, imagePrompt=segment.image_prompt, prompt=segment.prompt), tools[0])
            else:
                rebuild = job.recipe.get('refresh')
                if render_next and not rebuild and job.recipe:
                    queue.render_again(job.id)
                elif not rebuild:
                    self.statusBar().showMessage('The editor for this job is unavailable.', 8000)
                    return
                else:
                    rebuild()
            created = [entry for entry in queue.jobs if entry.id not in before]
            if len(created) == 1:
                fresh = created[0]
                if completed or render_next:
                    queue.refresh_completed_video(job, fresh, render_now, render_next=render_next)
                elif queue.can_refresh_active_video(job):
                    queue.replace_waiting(job, fresh)
                elif fresh.packing_inputs:
                    # Keep the previous job usable if packing the replacement fails.
                    job.packing_inputs = True
                    def packed():
                        if fresh.packing_inputs:
                            return
                        queue.changed.disconnect(packed)
                        job.packing_inputs = False
                        if job.state == 'Waiting' and fresh.state == 'Waiting':
                            queue.replace_waiting(job, fresh)
                        elif fresh in queue.jobs:
                            queue._remove_entries({fresh.id})
                            queue.changed.emit()
                        queue._advance()
                    queue.changed.connect(packed)
                elif queue.replace_waiting(job, fresh) and job.portable.get('type') == 'artwork':
                    self._artwork_jobs = max(0, self._artwork_jobs - 1)
        finally:
            queue.set_paused(paused)

    def render_tile_video_path(self,job):
        candidates=[job.output_path]
        if job.project_id==str(self.current_project_id or ''):
            options=self.render_group_options
        else:
            options=self.project_sessions.get(str(job.project_id),{}).get('state',{}).get('renderGroupOptions',{})
        candidates.append(options.get(str(job.render_group),{}).get('clip',{}).get('path',''))
        return next((path for path in candidates if path and Path(path).is_file()),'')

    def open_clip_preview(self,path,title):
        if not path or not Path(path).is_file():return
        self.timeline_preview.cancel();self.grouped_sequence.timeline_active=False
        self.shot_sequence_panel.leave_player();self.audio_panel.transport.pause()
        self._queue_preview=False;self._clip_preview=True;self._editing_preview=False
        self._queue_preview_signature=None
        panel=self.project_preview_panel;panel.set_rendering(False)
        panel.set_export_bake(False);panel.set_project(title,str(path))
        self.project_preview_dock.show();self.project_preview_dock.raise_()

    def render_preview_visibility(self, visible):
        if visible and hasattr(self, 'render_queue_panel'):
            if self.render_queue_panel.selected_job():
                self.refresh_selected_render_preview()
            elif hasattr(self, '_video_preview_cache'):
                self.restore_video_render_preview()

    def open_selected_render_preview(self):
        if self.render_queue_dock.isHidden():
            return
        self.refresh_selected_render_preview()
    def render_preview_selection_changed(self, *_):
        if self.render_queue_dock.isVisible():
            QTimer.singleShot(0, self.refresh_selected_render_preview)

    def selected_render_member(self):
        job = self.render_queue_panel.selected_job()
        if job and job.kind == 'Group':
            members = [entry for entry in self.render_queue.jobs if entry.group_id == job.id]
            job = next((entry for entry in reversed(members) if entry.state in ('Rendering','Cancelling')),
                       next((entry for entry in reversed(members) if entry.output_path), members[-1] if members else None))
        return job

    def on_render_queue_event(self, job, event):
        if job is not self.selected_render_member():
            return
        log = self.local_video_log
        if getattr(self,'_queue_log_job',None) is not job:
            self._queue_log_job = job
            log.output.setPlainText('\n'.join(job.verbose_lines))
        else:
            log.receive_event(event)
        if event.get('kind') == 'progress':
            self.local_video_pill.update_event(event)
        if event.get('kind') == 'preview':
            if job.kind == 'Image':
                self.refresh_selected_render_preview()
            elif job.kind == 'Video':
                self._queue_video_job = job
                self.show_video_render_preview(event,job)

    def refresh_selected_render_preview(self):
        job = self.selected_render_member()
        if getattr(self,'_queue_log_job',None) is not job:
            self._queue_log_job = job
            self.local_video_log.output.setPlainText('\n'.join(job.verbose_lines) if job else '')
        if job and job.state in ('Rendering','Cancelling'):
            self.local_video_pill.update_event(job.latest_progress_event or job.progress_event)
        else:
            self.local_video_pill.hide()
        panel = self.render_preview_panel
        signature = (job.id, job.state, job.output_path,
                     job.preview_event.get('path') if job.kind=='Image' else None) if job else ()
        if signature == getattr(self, '_queue_preview_signature', None):
            return
        self._queue_preview_signature = signature
        if job and job.kind == 'Image':
            self._queue_video_job = None
            active = job.state in ('Rendering','Cancelling')
            path = job.output_path if job.state=='Complete' else job.preview_event.get('path','')
            if active and panel._rendering and getattr(panel,'_tiny_movie',False):
                panel.set_rendering(False)
            if panel.latent_player.active:
                panel.latent_player.close()
            panel.set_rendering(active)
            image = QImageReader(path).read() if path else QImage()
            if not image.isNull():
                label = 'Completed image' if job.state=='Complete' else ('VAE preview' if job.preview_event.get('vae_decoded') else 'Latent preview')
                panel.show_static_image(job.title + ' · ' + label,image)
            else:
                panel.clear_project()
                panel.title.setText(job.title)
                panel.empty.setText(job.error or job.message or ('Waiting for the first image preview…' if active else job.state))
            self.local_video_pill.reposition()
            return
        if job and job.kind == 'Audio':
            self._queue_video_job = None
            panel.clear_project()
            panel.set_rendering(job.state in ('Rendering','Cancelling'))
            panel.title.setText(job.title)
            panel.empty.setText(job.error or job.message or job.state)
            if job.state == 'Complete' and job.output_path and Path(job.output_path).is_file():
                panel.pending_preview_path = job.output_path
                panel.player.setSource(QUrl.fromLocalFile(job.output_path))
                panel.play.setEnabled(True)
                panel.empty.setText('Audio ready · use playback controls')
            return
        self._queue_video_job = job
        path=self.render_tile_video_path(job) if job else ''
        if job and job.kind == 'Video' and job.state not in {'Rendering','Cancelling'} and path:
            panel.set_rendering(False)
            panel.set_project(job.title,path)
        elif job and job.kind == 'Video' and job.state in {'Rendering', 'Cancelling'}:
            value = job.preview_event
            panel.set_rendering(True)
            panel.clear_project()
            panel.title.setText(job.title + ' · Sampling')
            panel.empty.setText('Waiting for the first inference frame…')
            panel.set_rendering(True)
            if value.get('path') and self.render_queue.is_running(job):
                self.show_video_render_preview(value, job)
        else:
            panel.clear_project()
            panel.set_rendering(False)

    def update_render_controls(self):
        self.refresh_render_scope()
        active=[j for j in self.render_queue.jobs if j.kind=='Video' and j.state in {'Waiting','Rendering','Cancelling'}]
        self._local_video_busy=bool(active)
        key=self.video_preview_key()
        current=any((j.workspace_key==key if j.workspace_key else j.project_id==str(self.current_project_id or '')) for j in active)
        rendering=any(j.state in {'Rendering','Cancelling'} and (j.workspace_key==key if j.workspace_key else j.project_id==str(self.current_project_id or '')) for j in active)
        if hasattr(self,'local_video_generate'):
            self.local_video_generate.setEnabled(True);self.local_video_cancel_button.setVisible(current)
            number=self._video_generation_counts.get(key,0)+1
            destination=self.network_render.target if hasattr(self,'network_render') else None
            self.local_video_generate.setText('Generate' + (f' ({number})' if number > 1 else ''))
            target = destination['name'] if destination else 'this computer'
            self.local_video_generate.setToolTip(f'Queue a video render on {target} with the current prompt and settings.')
            if self.render_queue_panel.selected_job() and self.render_queue_dock.isVisible():
                self.refresh_selected_render_preview()
            else:
                self._queue_video_job = None
                self.render_preview_panel.set_rendering(rendering)
            self.update_clear_preview_group_video()
        if self.render_queue_dock.isVisible():
            self.refresh_selected_render_preview()
        if hasattr(self,'project_list'):self.project_list.viewport().update()

    def cancel_queued_video(self):
        for job in tuple(self.render_queue.jobs):
            if job.kind=='Video' and (job.workspace_key==self.video_preview_key() if job.workspace_key else job.project_id==str(self.current_project_id or '')):self.render_queue.cancel_job(job.id)

    def cancel_local_artwork(self):
        for job in tuple(self.render_queue.jobs):
            if job.kind=='Image' and job.source in {'local','network'}:self.render_queue.cancel_job(job.id)
        for event in tuple(self._local_artwork_cancel.values()):event.set()

    def local_image_progress(self, event, workspace):
        if not self.render_workspace_is_current(workspace): return
        self.render_queue_dock.show()
        self.refresh_selected_render_preview()

    def _build_effects_dock(self):
        self.effects_dock = QDockWidget("Instructions & Effects", self)
        self.effects_dock.setObjectName("effectsLibraryDock")
        self.effects_dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        self.effects_panel = EffectsPanel(self)
        self.effects_panel.apply_requested.connect(self.apply_library_effect)
        self.project_preview_panel.player.playbackStateChanged.connect(
            lambda state: self.effects_panel.stop_preview()
            if state == QMediaPlayer.PlaybackState.PlayingState else None)
        from PySide6.QtWidgets import QScrollArea
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.effects_panel)
        self.effects_dock.setWidget(scroll)
        self.effects_dock.setMinimumSize(280, 220)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.effects_dock)
        self.effects_dock.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.effects_dock.customContextMenuRequested.connect(self.effects_dock_menu)
        self.effects_dock.dockLocationChanged.connect(lambda *_: self.save_window_panel_state())
        self.effects_dock.topLevelChanged.connect(lambda *_: self.save_window_panel_state())
        self.effects_dock.visibilityChanged.connect(lambda *_: self.save_window_panel_state())
        self.effects_dock.hide()

    def effects_dock_menu(self, point):
        if self.effects_dock.widget().geometry().contains(point):
            return
        menu = QMenu(self.effects_dock)
        for label, area in zip((*DOCK[:2], DOCK[-1]), (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea,
                                      Qt.DockWidgetArea.BottomDockWidgetArea)):
            menu.addAction(label, lambda a=area: self.dock_effects(a))
        menu.addAction(MENU_TEXT['mainwindow_float_panel'], lambda: self.effects_dock.setFloating(True))
        menu.addSeparator()
        for label, orientation, value in (("Width", Qt.Orientation.Horizontal, self.effects_dock.width()),
                                           ("Height", Qt.Orientation.Vertical, self.effects_dock.height())):
            action = QWidgetAction(menu)
            row = QWidget(); layout = QHBoxLayout(row); layout.addWidget(QLabel(label))
            spin = QSpinBox(); spin.setRange(220, 2400); spin.setValue(value)
            spin.valueChanged.connect(lambda size, o=orientation: self.size_effects_panel(size, o))
            layout.addWidget(spin); action.setDefaultWidget(row); menu.addAction(action)
        menu.exec(self.effects_dock.mapToGlobal(point))

    def dock_effects(self, area):
        self.effects_dock.setFloating(False)
        self.addDockWidget(area, self.effects_dock)

    def size_effects_panel(self, size, orientation):
        if self.effects_dock.isFloating():
            self.effects_dock.resize(size if orientation == Qt.Orientation.Horizontal else self.effects_dock.width(),
                                     size if orientation == Qt.Orientation.Vertical else self.effects_dock.height())
        else:
            self.resizeDocks([self.effects_dock], [size], orientation)
        self.save_window_panel_state()

    def _build_project_preview_dock(self) -> None:
        self.project_preview_dock = QDockWidget("PROJECT VIDEO PREVIEW", self)
        self.project_preview_dock.setObjectName("projectPreviewDock")
        self.project_preview_dock.setAllowedAreas(
            Qt.DockWidgetArea.AllDockWidgetAreas
        )
        self.project_preview_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.project_preview_dock.setMinimumWidth(175)
        self.project_preview_panel = ProjectPreviewPanel(self.project_preview_dock)
        self.project_preview_panel.video_dropped.connect(self.attach_project_video)
        self.project_preview_panel.choose_requested.connect(self.choose_project_video)
        self.project_preview_panel.export_requested.connect(self.export_visible_preview)
        self.project_preview_panel.combined_export.clicked.connect(lambda: self.shot_sequence_panel.show_export_options())
        self.project_preview_panel.clear_video_requested.connect(self.clear_preview_group_video)
        self.project_preview_panel.preview_video_changed.connect(self.update_clear_preview_group_video)
        self.project_preview_panel.sampling_changed.connect(self.update_clear_preview_group_video)
        self.project_preview_panel.stop_requested.connect(self.stop_visible_preview)
        self.project_preview_panel.video_dropped.disconnect(self.attach_project_video)
        self.project_preview_panel.video_dropped.connect(self.add_preview_video)
        self.project_preview_panel.choose_requested.disconnect(self.choose_project_video)
        self.project_preview_panel.choose_requested.connect(lambda: self.add_preview_video())
        self.project_preview_dock.setWidget(self.project_preview_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.project_preview_dock)
        self.project_preview_dock.dockLocationChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_preview_dock.topLevelChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_preview_dock.visibilityChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_preview_dock.visibilityChanged.connect(self.project_preview_panel.set_preview_visible)
        self.project_preview_dock.hide()

    def _build_project_files_dock(self) -> None:
        self.project_files_dock = QDockWidget("PROJECT FILES", self)
        self.project_files_dock.setObjectName("projectFilesDock")
        self.project_files_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.TopDockWidgetArea | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.project_files_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.project_files_panel = ProjectFilesPanel(self.project_files_dock)
        self.project_files_panel.add_requested.connect(self.choose_project_workflow)
        self.project_files_panel.file_dropped.connect(self.attach_project_workflow)
        self.project_files_panel.export_requested.connect(self.export_project_workflow)
        self.project_files_panel.remove_requested.connect(self.remove_project_workflow)
        self.project_files_dock.setWidget(self.project_files_panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.project_files_dock)
        self.project_files_dock.dockLocationChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_files_dock.topLevelChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_files_dock.visibilityChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_files_dock.hide()

    def _build_project_properties_dock(self) -> None:
        self.project_properties_dock = QDockWidget("PROJECT PROPERTIES", self)
        self.project_properties_dock.setObjectName("projectPropertiesDock")
        self.project_properties_dock.setAllowedAreas(
            Qt.DockWidgetArea.AllDockWidgetAreas
        )
        self.project_properties_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.project_properties_panel = ProjectPropertiesPanel(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.project_properties_panel)
        self.project_properties_dock.setWidget(scroll)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.project_properties_dock)
        self.project_properties_dock.dockLocationChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_properties_dock.topLevelChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_properties_dock.visibilityChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_properties_dock.hide()

    def _build_project_dock(self) -> None:
        self.project_dock = ProjectLibraryDock("PROJECT LIBRARY", self)
        self.project_dock.user_resized.connect(self.remember_project_panel_width)
        self.project_dock.setObjectName("projectDock")
        self.project_dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        self.project_dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.project_dock.setMinimumWidth(180)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setContentsMargins(9, 9, 9, 9)
        layout.setSpacing(8)
        library_controls = QFrame()
        library_controls.setObjectName("libraryControls")
        header = QHBoxLayout(library_controls)
        header.setContentsMargins(6, 5, 6, 5)
        header.setSpacing(6)
        self.collection_up = QPushButton("↑ UP")
        self.collection_up.setVisible(False)
        self.collection_up.clicked.connect(self.leave_collection)
        self.project_library_title = QLabel("Saved projects")
        self.project_library_title.setObjectName("projectLibraryTitle")
        self.project_library_title.setWordWrap(True)
        self.project_library_title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.project_library_title.setMinimumWidth(0)
        self.project_library_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.project_library_title)
        self.project_sort = QComboBox()
        self.project_sort.addItem("Title A–Z", "title_asc")
        self.project_sort.addItem("Title Z–A", "title_desc")
        self.project_sort.addItem("Custom", "custom")
        saved_sort = self.settings.value("project_sort_mode", "title_asc")
        self.project_sort.setCurrentIndex(max(0, self.project_sort.findData(saved_sort)))
        self.project_sort.setToolTip("Sort projects by title or drag tiles in Custom mode")
        self.project_sort.currentIndexChanged.connect(self.project_sort_changed)
        header.addWidget(self.project_sort)
        self.project_icon_button = QPushButton()
        self.project_icon_button.setObjectName("projectIconButton")
        self.project_icon_button.setToolTip("Set project and collection thumbnail size")
        icon_menu = QMenu(self.project_icon_button)
        self.project_icon_actions: dict[int, QAction] = {}
        for label, size in (("Small", 96), ("Medium", 156), ("Large", 230)):
            action = icon_menu.addAction(label)
            action.setCheckable(True)
            action.triggered.connect(lambda checked=False, value=size: self.set_project_icon_size(value))
            self.project_icon_actions[size] = action
        self.project_icon_button.setMenu(icon_menu)
        header.addWidget(self.project_icon_button)
        header.addWidget(self.collection_up)
        header.addStretch()
        layout.addWidget(library_controls)
        self.project_search = QLineEdit()
        self.project_search.setObjectName("projectSearch")
        self.project_search.setPlaceholderText("Search projects…")
        self.project_search.setClearButtonEnabled(True)
        self.project_search.textChanged.connect(self.filter_projects)
        self.project_filter_box = QFrame()
        self.project_filter_box.setObjectName("projectFilters")
        self.project_filter_box.setMinimumWidth(0)
        self.project_filter_box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.project_filter_layout = QHBoxLayout(self.project_filter_box)
        self.project_filter_layout.setContentsMargins(3, 3, 3, 3)
        self.project_filter_layout.setSpacing(3)
        self.project_filter_buttons: dict[str, QPushButton] = {}
        self.rebuild_project_filter_buttons()
        layout.addWidget(self.project_filter_box)
        layout.addWidget(self.project_search)

        self.project_list = ProjectListWidget()
        self.project_list.viewport_painted.connect(self.schedule_library_covers)
        self.project_list.setObjectName("projectList")
        self.project_list.setMouseTracking(True)
        self.project_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.project_list.setItemDelegate(ProjectTileDelegate(self.project_list))
        self.project_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.project_list.setFlow(QListWidget.Flow.LeftToRight)
        self.project_list.setWrapping(True)
        self.project_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.project_list.setMovement(QListWidget.Movement.Static)
        self.project_list.setSpacing(4)
        self.project_list.itemClicked.connect(self.activate_clicked_project)
        self.project_list.itemDoubleClicked.connect(self.activate_double_clicked_project)
        self.project_list.drag_started.connect(self.activate_custom_sort_for_drag)
        self.project_list.order_changed.connect(self.save_custom_project_order)
        self.project_list.files_dropped.connect(self.project_files_dropped)
        self.project_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.project_list.customContextMenuRequested.connect(self.project_library_menu)
        self.project_list.currentItemChanged.connect(lambda *_: self.sync_project_properties())
        layout.addWidget(self.project_list, 1)

        self.update_project_icon_controls()
        from .panel_design import ProjectLibrarySurface
        self.library_surface = ProjectLibrarySurface(self, panel, layout, library_controls)
        self.project_dock.setWidget(panel)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.project_dock)
        self.project_dock.visibilityChanged.connect(self.project_dock_visibility_changed)
        self.project_dock.dockLocationChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_dock.topLevelChanged.connect(lambda *_: self.save_window_panel_state())
        self.project_dock.hide()
        self.refresh_project_library()

    def project_status_tags(self) -> list[dict[str, str]]:
        tags = load_project_tags(self.settings.value("project_status_tags", self.settings.value("project_tags", "")))
        if not self.settings.value('project_status_defaults_v2', False, bool):
            self.settings.setValue('project_status_defaults_v2', True)
            if tags == DEFAULT_PROJECT_TAGS[-3:]:
                tags = [dict(tag) for tag in DEFAULT_PROJECT_TAGS]
                self.settings.setValue('project_status_tags', json.dumps(tags))
        return tags

    def project_other_tags(self) -> list[dict[str, str]]:
        return load_other_tags(self.settings.value("project_other_tags", ""))

    def saved_project_filters(self) -> set[str]:
        try:
            value = json.loads(str(self.settings.value("project_tag_filters", "")))
            if isinstance(value, list):
                return {str(item) for item in value}
        except (TypeError, ValueError):
            pass
        return {"__untagged__", *(f"status:{tag['name']}" for tag in self.project_status_tags())}

    def rebuild_project_filter_buttons(self) -> None:
        for old_button in self.project_filter_buttons.values():
            old_button.deleteLater()
        while self.project_filter_layout.count():
            item = self.project_filter_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        selected = self.saved_project_filters()
        self.project_filter_buttons = {}
        status_names = {tag["name"] for tag in self.project_status_tags()}
        selected |= {f"status:{name}" for name in status_names if name in selected}
        definitions = [
            ("__untagged__", "No status", "#56616a"),
            *((f"status:{tag['name']}", tag["name"], tag["color"]) for tag in self.project_status_tags()),
            *((f"tag:{tag['name']}", tag["name"], tag["color"]) for tag in self.project_other_tags()),
            ("__archive__", "Archive", ARCHIVE_COLOR),
        ]
        for key, label, color in definitions:
            button = QPushButton(label, self.project_filter_box)
            button.setObjectName("projectFilterButton")
            button.setCheckable(True)
            button.setChecked(key in selected)
            button.setStyleSheet(f"QPushButton:checked{{background:{color};border-color:{color};color:white}}")
            button.toggled.connect(self.project_filter_changed)
            button.hide()
            self.project_filter_buttons[key] = button
        if hasattr(self, 'library_surface'):
            self.library_surface.rebuild_filters()

    def project_filter_changed(self, *_args) -> None:
        selected = [key for key, button in self.project_filter_buttons.items() if button.isChecked()]
        self.settings.setValue("project_tag_filters", json.dumps(selected))
        self.queue_settings_sync()
        if hasattr(self, "project_list"):
            self.filter_projects(self.project_search.text())

    def project_dock_visibility_changed(self, visible: bool) -> None:
        if visible:
            QTimer.singleShot(0, self.restore_project_panel_width)

    def remember_project_panel_width(self, width: int, height: int) -> None:
        if self._restoring_layout or self._loading:
            return
        bottom = self.dockWidgetArea(self.project_dock) in {Qt.DockWidgetArea.TopDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea}
        if bottom and not self.project_dock.isFloating():
            self.project_panel_height = max(160, height)
            self.settings.setValue("project_panel_height", self.project_panel_height)
        else:
            self.project_panel_width = max(180, width)
            self.settings.setValue("project_panel_width", self.project_panel_width)
        self.queue_settings_sync()

    def queue_project_panel_width_restore(self) -> None:
        if self._restoring_layout or self.project_dock.isHidden():
            return
        QTimer.singleShot(0, self.restore_project_panel_width)

    def restore_project_panel_width(self) -> None:
        """Preserve the user's extent for side or bottom dock layouts."""
        if self.project_dock.isFloating():
            return
        area = self.dockWidgetArea(self.project_dock)
        if area in {Qt.DockWidgetArea.TopDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea}:
            tab_height = 0
            if self.tabifiedDockWidgets(self.project_dock):
                title = self.project_dock.windowTitle().replace('&', '')
                for bar in self.findChildren(QTabBar):
                    if any(bar.tabText(index).replace('&', '') == title for index in range(bar.count())):
                        tab_height = bar.height()
                        break
            self.resizeDocks([self.project_dock], [self.project_panel_height + tab_height], Qt.Orientation.Vertical)
        else:
            self.set_project_panel_width(self.project_panel_width, persist=False)

    def prepare_startup_layout(self) -> None:
        if not self._restoring_layout:
            return
        self.ensurePolished()
        self.layout().activate()
        self.restore_project_panel_width()
        self.restore_timeline_panel_height()
        self.restore_mode_dock_sizes()
        self.fit_internal_panels()
        self.layout().activate()
        self._restoring_layout = False

    def restore_startup_workspace(self) -> None:
        """Open the previous project after the initial window layout is ready."""
        self.prepare_startup_layout()
        splash = getattr(QApplication.instance(), '_director_splash', None)
        if splash:
            splash.set_status('Opening the last workspace…')
            splash.finish(self)
            QApplication.instance()._director_splash = None
        if self.startup_project is not None:
            path=self.startup_project;self.startup_project=None
            self.open_project(path=str(path),on_loaded=(lambda:self.generate_local_video(force_render=True)) if self.startup_render else None)
        else:
            QTimer.singleShot(0, self.restore_last_project)
            QTimer.singleShot(600, self.maybe_show_onboarding)

    def set_project_panel_width(self, width: int, persist: bool = True) -> None:
        width = max(180, int(width))
        self.project_panel_width = width
        if self.project_dock.isFloating():
            self.project_dock.resize(width, self.project_dock.height())
        else:
            self.resizeDocks([self.project_dock], [width], Qt.Orientation.Horizontal)
        if persist:
            self.settings.setValue("project_panel_width", width)
            self.queue_settings_sync()

    def update_project_icon_controls(self) -> None:
        labels = {96: "Small", 156: "Medium", 230: "Large"}
        self.project_icon_button.setText(f"Icons: {labels[self.project_icon_size]}")
        for size, action in self.project_icon_actions.items():
            action.setChecked(size == self.project_icon_size)
        card_width = self.project_icon_size + 28
        card_height = self.project_icon_size + 76
        self.project_list.setIconSize(QSize(self.project_icon_size, self.project_icon_size))
        self.project_list.setGridSize(QSize(card_width, card_height))
        if hasattr(self, 'library_surface'):
            size = self.library_surface.card_size()
            self.project_list.setGridSize(size if self.project_list.viewMode() == QListWidget.ViewMode.IconMode else QSize())

    def set_project_icon_size(self, size: int) -> None:
        size = min((96, 156, 230), key=lambda value: abs(value - int(size)))
        if size == self.project_icon_size:
            return
        self.project_icon_size = size
        self.settings.setValue("project_icon_size", size)
        self.update_project_icon_controls()
        self.refresh_project_library(preserve_scroll=False)

    def queue_settings_sync(self) -> None:
        self._settings_sync_timer.start()

    def save_window_panel_state(self) -> None:
        if self._restoring_layout or getattr(self, '_restoring_mode_sizes', False):
            return
        self.settings.setValue("window/state", self.saveState())
        self.queue_settings_sync()

    def _workspace_scale(self) -> float:
        return max(75, min(200, self.settings.value("ui_text_scale", 100, int))) / 100

    def _workspace_css(self, scale: float) -> str:

        def scaled(size: int) -> int:
            return max(7, round(size * scale))

        def metric(size: int) -> int:
            return max(1, round(size * scale))

        theme = """
        QMainWindow,QWidget{background:#24292c;color:#d9dcde;font:11px Arial} QMainWindow::separator{width:__DOCK_GRIP_WIDTH__px;height:__DOCK_GRIP_WIDTH__px;background:transparent;background-repeat:no-repeat;background-position:center} QMainWindow::separator:vertical{background-image:url("__DOCK_GRIP_IMAGE__")} QMainWindow::separator:horizontal{background-image:url("__DOCK_GRIP_HORIZONTAL_IMAGE__")} QMainWindow::separator:hover{background-color:rgba(88,118,134,35)} QToolBar{background:#1b2023;border:0;border-bottom:1px solid #111517;spacing:3px;padding:5px} QToolBar::separator{background:#394247;width:1px;margin:7px 5px}
        QToolButton,QPushButton,QComboBox,QSpinBox,QDoubleSpinBox,QLineEdit{background:#303436;border:1px solid #101213;border-radius:3px;padding:3px 7px;min-height:19px}
        #mainToolbar QToolButton{background:transparent;border:1px solid transparent;border-radius:4px;padding:5px 9px;color:#c5cdd1} #mainToolbar QToolButton:hover{background:#2b3438;border-color:#3a464c;color:#f3f7f9} #mainToolbar QToolButton:pressed{background:#17232a;border-color:#477d99;color:#bde6fb} #toolbarButton{background:#23343d;border:1px solid #385667;border-radius:5px;color:#c4e8fb;font-weight:bold}
        #minimaxPromptToolbar{background:#1b2023;border:1px solid #354047;border-radius:6px} #minimaxCacheState{background:#283740;color:#afc0ca;border:0;border-radius:8px;padding:2px 7px;font-size:9px} #minimaxCacheState[active="true"]{background:#102f4b;color:#d8f2ff} #minimaxCacheState[cached="true"]{background:#244d37;color:#c9f4d6} #minimaxInstructions{background:#1b2023;border:1px solid #37464d;border-radius:4px;color:#d8e1e5;padding:7px} #minimaxMessagePanel{background:#20313a;border:1px solid #49758a;border-radius:6px} #minimaxMessagePanel[level="success"]{background:#20392c;border-color:#4b8962} #minimaxMessagePanel[level="warning"]{background:#3a321f;border-color:#8a7340} #minimaxMessagePanel[level="timeline"]{background:#3a321f;border-color:#b4974a} #minimaxMessagePanel[level="error"]{background:#3a2325;border-color:#94555a} #minimaxMessageBanner{background:transparent;color:#ccecf8;border:0;padding:1px} #minimaxMessagePanel[level="success"] #minimaxMessageBanner{color:#cef2d9} #minimaxMessagePanel[level="warning"] #minimaxMessageBanner{color:#f2dfb0} #minimaxMessagePanel[level="timeline"] #minimaxMessageBanner{color:#f2dfb0} #minimaxMessagePanel[level="error"] #minimaxMessageBanner{color:#f2c5c8} #minimaxRetryButton{background:#5b451b;color:#ffe7a1;border:1px solid #c79a39;border-radius:4px;font-weight:bold;padding:4px 10px} #minimaxRetryButton:hover{background:#755b25;border-color:#e2bc5a;color:#fff5cf} #minimaxBusyCard{background:#17262d;border:1px solid #65a7c7;border-radius:8px} #minimaxBusyStatus{background:transparent;color:#d9f2ff;font-weight:bold;padding:2px}
        QToolButton:hover,QPushButton:hover{background:#41474a} QToolButton:pressed,QPushButton:pressed{background:#202729;border-color:#79a8c5} QLineEdit{background:#1e2122}
        QSpinBox,QDoubleSpinBox{padding-right:__SPIN_PAD__px} QSpinBox::up-button,QDoubleSpinBox::up-button{subcontrol-origin:border;subcontrol-position:top right;width:__SPIN_BUTTON__px;background:#3b4347;border:0;border-left:1px solid #171a1c;border-bottom:1px solid #202527;border-top-right-radius:3px} QSpinBox::down-button,QDoubleSpinBox::down-button{subcontrol-origin:border;subcontrol-position:bottom right;width:__SPIN_BUTTON__px;background:#343b3f;border:0;border-left:1px solid #171a1c;border-top:1px solid #202527;border-bottom-right-radius:3px}
        QSpinBox::up-button:hover,QDoubleSpinBox::up-button:hover,QSpinBox::down-button:hover,QDoubleSpinBox::down-button:hover{background:#506471} QSpinBox::up-button:pressed,QDoubleSpinBox::up-button:pressed,QSpinBox::down-button:pressed,QDoubleSpinBox::down-button:pressed{background:#274e66} QSpinBox::up-arrow,QDoubleSpinBox::up-arrow,QSpinBox::down-arrow,QDoubleSpinBox::down-arrow{width:__ARROW_SIZE__px;height:__ARROW_SIZE__px}
        QComboBox{padding-right:__COMBO_PAD__px} QComboBox::drop-down{subcontrol-origin:padding;subcontrol-position:top right;width:__COMBO_BUTTON__px;background:#394145;border:0;border-left:1px solid #171a1c;border-top-right-radius:3px;border-bottom-right-radius:3px} QComboBox::drop-down:hover{background:#506471} QComboBox::drop-down:pressed{background:#274e66} QComboBox::down-arrow{width:__ARROW_SIZE__px;height:__ARROW_SIZE__px} QComboBox QAbstractItemView{background:#202527;color:#e1e5e7;border:1px solid #52616a;outline:0;padding:4px;selection-background-color:#3b6f9c;selection-color:#fff}
        QSlider::groove:horizontal{height:__SLIDER_GROOVE__px;background:#161b1d;border:1px solid #0d1011;border-radius:__SLIDER_RADIUS__px} QSlider::sub-page:horizontal{background:#367da6;border:1px solid #4b9ac6;border-radius:__SLIDER_RADIUS__px} QSlider::add-page:horizontal{background:#161b1d;border-radius:__SLIDER_RADIUS__px} QSlider::handle:horizontal{width:__SLIDER_HANDLE__px;margin:-__SLIDER_MARGIN__px 0;background:#607883;border:2px solid #8fb9cd;border-radius:__SLIDER_HANDLE_RADIUS__px} QSlider::handle:horizontal:hover{background:#78a8be;border-color:#c5ebff} QSlider::handle:horizontal:pressed{background:#4aa3d2;border-color:#e1f6ff}
        #timelineShell{background:#0d0f10;border:1px solid #323638;border-radius:3px} #mainTrackLabel{background:#191c1d;border-right:1px solid #34383a;font-weight:bold}
        #timelineTitle{background:#19262d;color:#b9def2;border:1px solid #304955;border-radius:4px;padding:4px 8px;font-weight:bold;letter-spacing:1px} #timelineControlLabel{background:transparent;color:#7f9099;border:0;font-size:9px;font-weight:bold;letter-spacing:1px}
        #outputSizeControl{background:#1a2023;border:1px solid #354047;border-radius:5px} #timelineSpin{background:transparent;border:0;border-radius:0;padding-left:9px;padding-right:__TIMELINE_SPIN_PAD__px;color:#e6edf1;font-weight:bold;selection-background-color:#3b6f9c} #timelineSpin:hover{background:#20292d} #timelineSpin:focus{background:#202b30;color:#fff}
        #timelineSpin::up-button{width:__TIMELINE_SPIN_BUTTON__px;background:transparent;border:0;border-radius:2px;subcontrol-origin:border;subcontrol-position:top right} #timelineSpin::down-button{width:__TIMELINE_SPIN_BUTTON__px;background:transparent;border:0;border-radius:2px;subcontrol-origin:border;subcontrol-position:bottom right} #timelineSpin::up-button:hover,#timelineSpin::down-button:hover{background:#344b57} #timelineSpin::up-button:pressed,#timelineSpin::down-button:pressed{background:#1f668b} #timelineSpin::up-arrow{image:url("__SPIN_UP_IMAGE__");width:__TIMELINE_ARROW__px;height:__TIMELINE_ARROW__px} #timelineSpin::down-arrow{image:url("__SPIN_DOWN_IMAGE__");width:__TIMELINE_ARROW__px;height:__TIMELINE_ARROW__px}
        #resolutionSeparator{background:transparent;color:#60717a;border:0;padding:0 3px;font-weight:bold}
        #promptAction,#quickFixAction{background:#303436;color:#dbe7ee;border:1px solid #101213;border-radius:3px;padding:2px 6px;min-height:0;font-weight:bold}
        #promptAction:hover,#quickFixAction:hover{background:#385062;border-color:#668da7;color:#f4fbff}
        #promptAction:pressed,#quickFixAction:pressed{background:#1e3442;color:#b9e9ff}
        #promptAction:disabled,#quickFixAction:disabled{background:#293033;border-color:#22282b;color:#6b7a81}
        #timelineButton{background:transparent;color:#acd8ef;border:1px solid #3f6679;border-radius:5px;padding:4px 10px;font-weight:bold} #timelineButton:hover{background:#243b46;color:#e0f5ff;border-color:#65a7c7} #timelineButton:pressed{background:#172b35;color:#85c9eb;border-color:#347898}
        QListWidget{background:#0d0f10;border:0;padding:0} QListWidget::item{border:1px solid #696b6c;background:#252728;margin:0} QListWidget::item:selected{border:2px solid #f1f1f1;background:#293034}
        #conditioningGuide{background:#141b1f;border:1px solid #354047;border-radius:4px}
        #conditioningGuide QWidget{background:transparent}
        #conditioningHeading{color:#8ebbd1;font-size:11px;font-weight:bold}
        #conditioningGuide #conditioningTile{background:#17191a;border:1px solid #354047;border-radius:4px}
        #conditioningGuide #conditioningPreview{background:#17191a}
        #conditioningGuide #conditioningFooter{background:#252728;border:0}
        #conditioningLabel{color:#79b8d7;font-size:10px}
        #conditioningValue{color:#a2a7a9;font-size:10px}
        #conditioningGuide #conditioningTitle{background:#242627;color:#d7e9f3;font-size:11px;font-weight:bold;padding:3px 5px}
        #conditioningFix{color:#f2cd86;font-size:10px}
        #catalogLightbox{background:#0b1014} #catalogLightbox QLabel{background:transparent}
        #referenceImageSlot{background:#191d1f;border:1px solid #323638;border-radius:4px}
        #referenceImagePreview{background:#10171c;border:1px solid #40515b;border-radius:4px}
        #referenceImagePreview:hover{background:#20343f;border-color:#68b9ee}
        #referenceImageSlot[dropActive="true"]{border:3px solid #68b9ee;background:#13232c}
        #catalogTiles::item{background:#22282b;border:1px solid #3b464b;border-radius:6px}
        #catalogTiles::item:hover{background:#2d3d47;border-color:#68b9ee}
        #catalogTiles::item:selected{background:#294356;border:2px solid #69a5d0}
        #mediaCatalogPanel{border:1px solid transparent} #mediaCatalogPanel[dropActive="true"]{border:3px solid #68b9ee;background:#13232c}
        #timeline{padding:3px;background:#0d0f10;outline:0} #timeline::item,#timeline::item:selected,#timeline::item:focus{background:#0d0f10;border:0;outline:0} #timeline[dropActive="true"]{border:3px solid #68b9ee;background:#13232c} #timeline[dropActive="false"]{border:1px solid #323638}
        #shotTimeline[dropActive="true"]{border:3px solid #68b9ee;background:#13232c} #shotTimeline[dropActive="false"]{border:1px solid #323638}
        #segmentCard{background:transparent;border:1px solid transparent} #segmentCard[selected="true"]{background:#17262e;border:1px solid #73a9c4} #segmentCardBody{background:#252728;border:0} #mediaBadge{background:#e5e5e5;color:#262626;font-weight:bold;padding:2px} #roleBadge{background:#36393a;color:#eee;padding:2px}
        #tileDelete{padding:0;min-height:0;max-height:20px;background:#454849;color:#ddd;border:0} #tileDelete:hover{background:#a94444;color:#fff;border:1px solid #e07878} #tileTitle{background:#242627;padding:3px;font-size:9px} #tileStartTime{color:#79b8d7;font-size:8px;font-weight:bold} #tileDuration{color:#a2a7a9;font-size:8px}
        #resizeHandle{background:transparent;border:0} #resizeHandle:hover{background:rgba(88,118,134,35);border:0}
        #timelineHeightHandle,#conditioningHeightHandle{background:transparent;border:0}
        #timelineHeightHandle:hover,#conditioningHeightHandle:hover{background:rgba(88,118,134,35);border:0}
        #promptSplitter::handle{background:transparent;border:0} #promptSplitter::handle:hover{background:rgba(88,118,134,35);border:0}
        #segmentPreview{background:#17191a;border-top:1px solid #34383a}
        #addTileBox{border:0;border-left:1px solid #35424b;background:#141b20} #addTile,#addTextTile{min-height:0;border:1px solid #365366;border-radius:5px;background:#1a2b35;color:#c1e5f7;font-size:12px;font-weight:bold;text-align:center;padding:0} #addTile:hover,#addTextTile:hover{background:#254357;border-color:#71a7c4;color:#fff} #sequenceBar{background:#182935;border:0;border-radius:4px;padding:3px 7px;color:#bcd6e6;font-weight:bold}
        #directorPanel{background:#1d2326;border:1px solid #354047;border-radius:6px} #panelTitle{background:transparent;color:#b8d9e9;border:0;font-size:10px;font-weight:bold;letter-spacing:1px} #groupLabel{background:transparent;color:#71838c;border:0;font-size:8px;font-weight:bold;letter-spacing:1px;padding-right:4px}
        #sectionLabel{color:#8ebbd1;font-size:8px;font-weight:bold;letter-spacing:1px} #muted{color:#879095;font-size:9px} #promptPanel{background:#202527;border:1px solid #374044;border-radius:6px} #segmentMetaBar{background:#1a2023;border:0;border-radius:4px} #refineButton{background:#252d31;border:1px solid #45545b;color:#c9dce5;padding-left:9px;padding-right:9px} #refineButton:hover{background:#31414a;border-color:#6590a7;color:#f2fbff} #refineButton:pressed{background:#1d2b32;border-color:#7ca9bf} #refineButton:disabled{background:#202527;border-color:#31393d;color:#606a6f}
        QTextEdit{background:#252728;border:0;color:#e1e4e5;font:11px 'Courier New';padding:4px} #promptEditor{background:#202527;border:0;color:#e1e4e5;padding:7px} #magicButton{background:#3b78a5;border:1px solid #5b9bc6;border-radius:5px;color:#f4fbff;font-weight:bold;padding-left:12px;padding-right:12px} #magicButton:hover{background:#4b8dbd;border-color:#8bc6ea} #magicButton:pressed{background:#285b7c}
        #audioToggle,#qualityToggle,#frameToggle{background:transparent;border:1px solid #455057;color:#b8c0c4} #audioToggle:hover,#qualityToggle:hover,#frameToggle:hover{background:#293236;border-color:#65747c;color:#eef3f5} #audioToggle:checked,#qualityToggle:checked,#frameToggle:checked{background:#244d37;border-color:#4c9b6a;color:#c9f4d6} #copyButton{min-height:0;padding:1px 4px;margin:0;border:0;background:transparent;color:#aeb5b8} #copyButton:hover{background:#303a3f;color:#e5f4fc;border:0} #copyButton:pressed{background:#1b2429;color:#8fd3f7;border:0} QStatusBar{background:#171c1e;color:#7f898d;border-top:1px solid #30383c}
        QDockWidget{background:#191d1f;color:#d9dcde;font-weight:bold} QDockWidget::title{background:#1b2022;border-bottom:1px solid #0e1011;padding:8px;text-align:left}
        #projectLibraryTitle,#magicOverlayTitle{font-size:15px;font-weight:bold;color:#f0f2f3} #libraryControls{background:#1c2225;border:1px solid #343e43;border-radius:5px} #projectSearch{background:#171c1e;border:1px solid #343d41;border-radius:5px;padding-left:10px} #projectSearch:focus{border-color:#4d829d;background:#1b2225} #projectList{background:#15191b;border:1px solid #30383c;border-radius:5px;padding:10px} #projectList[dropActive="true"]{border:3px solid #68b9ee;background:#13232c}
        #projectList::item{background:transparent;border:1px solid #363f43;border-radius:6px;margin:4px;padding:7px;color:#dce0e2} #projectList::item:hover{border-color:#6488a1} #projectList::item:selected{border:2px solid #69a5d0}
        #projectFilters{background:#171c1e;border:1px solid #30383c;border-radius:5px} #projectFilterButton{min-height:17px;padding:2px 6px;background:#23292c;border-color:#394348;color:#aeb8bd} #projectFilterButton:hover{background:#303a3f;color:#fff} #projectNotesList{background:#171b1d;border:1px solid #3a4449;border-radius:4px;padding:3px} #projectNotesList::item{background:transparent;border:0;margin:2px;padding:0} #projectNoteRow{background:#22282b;border:1px solid #394348;border-radius:4px} #projectNoteRow:hover{border-color:#5e8295;background:#283136} #projectNoteDate{color:#86a9ba;font-size:9px} #projectNoteDelete{min-height:0;padding:0;background:transparent;border:0;color:#bca6a6;font-size:15px} #projectNoteDelete:hover{background:#713d3d;color:white}
        #projectPreviewPanel{border:1px solid transparent;background:#191d1f} #projectPreviewPanel[dropActive="true"]{border:3px solid #68b9ee;background:#13232c} #previewTitle{background:#1a2023;border:1px solid #354047;border-radius:4px;padding:5px;color:#d7ebf5;font-weight:bold} #previewEmpty{background:#101314;border:1px dashed #4a565c;border-radius:4px;padding:24px;color:#87959c} #previewSectionTitle{color:#8ebbd1;font-size:8px;font-weight:bold;letter-spacing:1px} #projectWorkflowList{background:#171b1d;border:1px solid #354047;border-radius:4px;padding:3px} #projectWorkflowList[dropActive="true"]{border:3px solid #68b9ee;background:#13232c} #projectWorkflowList::item{background:#22282b;border:1px solid #394348;border-radius:3px;margin:2px;padding:4px} #projectWorkflowList::item:selected{background:#294356;border-color:#69a5d0}
        #librarySave{background:#3b78a5;border-color:#5994bd;font-weight:bold} #librarySave:hover{background:#5596ca;border-color:#8bc8f5;color:#fff} #librarySave:pressed{background:#214865;border:1px solid #b9e1ff;color:#fff} #librarySecondary{background:transparent;border-color:#3d484e;color:#bfc7cb} #librarySecondary:hover{background:#30393d;border-color:#596a73;color:#fff} #libraryDelete{background:transparent;border-color:#4b3b3b;color:#c8b7b7} #libraryDelete:hover{background:#713d3d;border-color:#9b5656;color:#fff}
        QMenu{background:#252a2c;border:1px solid #596267;padding:4px} QMenu::item{padding:7px 28px 7px 12px;border-radius:3px} QMenu::item:selected{background:#3b6f9c;color:#fff} QMenu::separator{height:1px;background:#4b5255;margin:4px 7px}
        QScrollBar:vertical{background:#171b1d;width:12px;margin:0;border:0;border-radius:6px} QScrollBar::handle:vertical{background:#46545c;min-height:28px;margin:2px;border-radius:4px} QScrollBar::handle:vertical:hover{background:#63869b} QScrollBar::handle:vertical:pressed{background:#74a8c6}
        QScrollBar:horizontal{background:#171b1d;height:12px;margin:0;border:0;border-radius:6px} QScrollBar::handle:horizontal{background:#46545c;min-width:28px;margin:2px;border-radius:4px} QScrollBar::handle:horizontal:hover{background:#63869b} QScrollBar::handle:horizontal:pressed{background:#74a8c6}
        QScrollBar::add-line,QScrollBar::sub-line{width:0;height:0;background:transparent;border:0} QScrollBar::up-arrow,QScrollBar::down-arrow,QScrollBar::left-arrow,QScrollBar::right-arrow{width:0;height:0;background:transparent} QScrollBar::add-page,QScrollBar::sub-page{background:transparent} QAbstractScrollArea::corner{background:#171b1d;border:0}
        """
        # Compact controls: retain visible checked/hover states without
        # consuming another line of writing space for padded buttons.
        theme += """
        #voiceOptions{background:transparent;border:1px solid #455057;border-radius:4px;
                      color:#bfccd2;padding:0;min-height:0}
        #voiceOptions:hover{background:#2b3940;border-color:#7195a8;color:#f0f8fb}
        #voiceOptions:disabled{color:#5b6871;border-color:#333d42}
        #directorOption{background:transparent;border:1px solid #46535b;border-radius:4px;
                        color:#b9c5cb;padding:1px 6px;min-height:16px}
        #directorOption:hover{background:#2b3940;border-color:#7195a8;color:#f0f8fb}
        #directorOption:checked{background:#244c38;border-color:#4a9970;color:#d2f3dd}
        #directorOption:disabled{color:#68757b;border-color:#39454a}
        #toolbarDownloads,#toolbarDownloads:hover,#toolbarDownloads:pressed{background:transparent;border:0;padding:5px 9px}
        #workspacePicker,#toolbarAspectPicker,#toolbarScaleSpin,#toolbarResolutionSpin{background:#222e35;border:1px solid #395462;border-radius:4px;
                         padding-top:1px;padding-bottom:1px;min-height:18px}
        #toolbarRefs{background:transparent;border:1px solid #425b67;border-radius:4px;
                     color:#c2deeb;padding:1px 5px;min-height:17px}
        #toolbarRefs:hover{background:#2b404b;border-color:#659cb8}
        """
        theme = theme.replace("font:11px Arial", f"font:{scaled(11)}px Arial")
        theme = theme.replace("font:11px 'Courier New'", f"font:{scaled(11)}px 'Courier New'")
        theme = theme.replace("spacing:6px;padding:5px", f"spacing:{metric(6)}px;padding:{metric(5)}px")
        theme = theme.replace("padding:3px 7px;min-height:19px", f"padding:{metric(3)}px {metric(7)}px;min-height:{metric(19)}px")
        theme = theme.replace("width:12px;margin:0", f"width:{metric(12)}px;margin:0")
        theme = theme.replace("height:12px;margin:0", f"height:{metric(12)}px;margin:0")
        theme = theme.replace("min-height:28px;margin:2px", f"min-height:{metric(28)}px;margin:{metric(2)}px")
        theme = theme.replace("min-width:28px;margin:2px", f"min-width:{metric(28)}px;margin:{metric(2)}px")
        theme = theme.replace("__SPIN_PAD__", str(metric(30))).replace("__SPIN_BUTTON__", str(metric(23)))
        theme = theme.replace("__COMBO_PAD__", str(metric(30))).replace("__COMBO_BUTTON__", str(metric(25)))
        theme = theme.replace("__ARROW_SIZE__", str(metric(8)))
        theme = theme.replace("__SLIDER_GROOVE__", str(metric(6))).replace("__SLIDER_RADIUS__", str(metric(3)))
        theme = theme.replace("__SLIDER_HANDLE__", str(metric(16))).replace("__SLIDER_MARGIN__", str(metric(6))).replace("__SLIDER_HANDLE_RADIUS__", str(metric(8)))
        dock_grip = str(files("ltx_prompt_director").joinpath("assets/dock-grip.png")).replace("\\", "/")
        dock_grip_horizontal = str(files("ltx_prompt_director").joinpath("assets/dock-grip-horizontal.png")).replace("\\", "/")
        theme = theme.replace("__DOCK_GRIP_WIDTH__", str(metric(14))).replace("__DOCK_GRIP_IMAGE__", dock_grip).replace("__DOCK_GRIP_HORIZONTAL_IMAGE__", dock_grip_horizontal)
        spin_up = str(files("ltx_prompt_director").joinpath("assets/spin-up.svg")).replace("\\", "/")
        spin_down = str(files("ltx_prompt_director").joinpath("assets/spin-down.svg")).replace("\\", "/")
        theme = theme.replace("__SPIN_UP_IMAGE__", spin_up).replace("__SPIN_DOWN_IMAGE__", spin_down)
        theme = theme.replace("__TIMELINE_SPIN_PAD__", str(metric(16))).replace("__TIMELINE_SPIN_BUTTON__", str(metric(13))).replace("__TIMELINE_ARROW__", str(metric(7)))
        for size in (15, 10, 9, 8):
            theme = theme.replace(f"font-size:{size}px", f"font-size:{scaled(size)}px")
        from .workspace_style import workspace_style
        from .window_chrome import chrome_style
        from .dock_panels import panel_style
        from .scope_style import scope_style
        studio_style = STUDIO_STYLE.replace('font:12px Arial', f'font:{scaled(12)}px Arial')
        return workspace_style(theme, scale) + chrome_style(scale) + panel_style(scale) + scope_style(scale) + studio_style

    def _apply_theme(self) -> None:
        scale = self._workspace_scale()
        self.setStyleSheet(self._workspace_css(scale))
        self._apply_theme_metrics(scale)

    def _apply_theme_metrics(self, scale: float) -> None:
        def metric(size: int) -> int:
            return max(1, round(size * scale))

        if hasattr(self,'effects_panel'):
            self.effects_panel.apply_scale()
        self.render_queue_panel.list.ui_scale = scale
        self.render_queue_panel.list.doItemsLayout()
        self.findChild(QToolBar,'mainToolbar').setIconSize(QSize(metric(24),metric(24)))
        if hasattr(self,'chrome'):self.chrome.update_metrics(scale)
        if hasattr(self,'panel_rails'):self.panel_rails.update_metrics(scale)
        self.minimax_panel.cache_state.setMinimumWidth(metric(90))
        for target in self.minimax_panel.reference_targets:target.preview.setFixedSize(metric(116),metric(112))
        self.timeline_scale.setFixedWidth(metric(98))
        self.output_width.setFixedWidth(metric(75))
        self.output_height.setFixedWidth(metric(75))
        self.ui_scale_spin.setFixedWidth(metric(90))
        self.intent.setMinimumHeight(metric(40))
        self.intent.setMaximumHeight(16777215)
        self.requested_length.setFixedWidth(metric(68))
        self.speaker_language.setMinimumWidth(metric(170))
        self.speaker_accent.setMinimumWidth(metric(170))
        for field in (self.speaker_language,self.speaker_accent):
            field.setMinimumWidth(90);field.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.director_controls.setContentsMargins(metric(6), metric(4), metric(6), metric(4))
        self.director_controls.setSpacing(metric(3))
        self.director_intent_row.setSpacing(metric(4))
        self.options_row.setSpacing(metric(4))
        self.segment_header.setSpacing(metric(6))
        self.project_type_combo.setFixedWidth(min(252, max(160, metric(198))))
        self.project_type_combo.setFixedHeight(max(metric(24), self.project_type_combo.fontMetrics().height() + metric(7)))
        self.canvas_selector.aspect.setFixedWidth(metric(90))
        self.canvas_selector.aspect.setFixedHeight(self.project_type_combo.height())
        self.ui_scale_spin.setFixedHeight(self.project_type_combo.height())
        self.output_width.setFixedHeight(self.project_type_combo.height())
        self.output_height.setFixedHeight(self.project_type_combo.height())
        self.references_button.setFixedSize(metric(32), metric(30))
        self.references_button.setIconSize(QSize(metric(22), metric(22)))
        content_height = metric(26) - 2
        compact_height = f'border-width:1px;min-height:{content_height}px;max-height:{content_height}px'
        for option in (self.hdr, self.sfx, self.spoken_dialog, self.reduce_music):
            option.setStyleSheet(f'padding:0 {metric(5)}px;{compact_height}')
            option.setMinimumWidth(0)
            option.setFixedWidth(option.fontMetrics().horizontalAdvance(option.text()) + metric(12))
        sound_buttons = (self.hdr, self.sfx, self.spoken_dialog)
        choice_width = max(button.width() for button in sound_buttons)
        for button in sound_buttons:
            button.setFixedWidth(choice_width)
        self.voice_options_button.setStyleSheet(
            f'QToolButton{{padding:0;{compact_height}}} QToolButton::menu-indicator{{image:none;width:0}}')
        self.voice_options_button.setFixedSize(metric(26), metric(26))
        self.voice_options_button.setIconSize(QSize(metric(15), metric(15)))
        self.segment_meta.layout().setContentsMargins(0, 0, 0, 0)
        self.segment_meta.layout().setSpacing(metric(3))
        self.duration_control.setStyleSheet('#outputSizeControl{background:transparent;border:0}')
        for spinner in (self.requested_length, self.duration_spin):
            spinner.setStyleSheet(f'background:#252733;border:1px solid #444956;border-radius:{metric(4)}px;'
                                  f'padding-top:0;padding-bottom:0;padding-left:{metric(6)}px;{compact_height}')
        frame_width = max(button.fontMetrics().horizontalAdvance(button.text()) for button in (self.start_button, self.end_button))
        for button in (self.start_button, self.end_button):
            button.setStyleSheet(f'padding:0 {metric(6)}px;{compact_height}')
            button.setFixedWidth(frame_width + metric(14))
        for widget in (self.sequence_bar, self.requested_length, self.segment_meta,
                       self.hdr, self.sfx, self.spoken_dialog, self.voice_options_button, self.reduce_music,
                       self.start_button, self.end_button, self.duration_spin, self.timeline_approve_all, self.timeline_deny_all):
            widget.setFixedHeight(metric(26))
        self.prompt_scope.setFixedWidth(metric(94))
        self.prompt_scope.setFixedHeight(metric(28))
        self.ruler.setFixedHeight(metric(28))
        self.ruler_spacer.setFixedHeight(metric(28))
        self.timeline_navigation.setFixedHeight(metric(28))
        if hasattr(self, 'studio'):
            self.studio.update_metrics(scale)
            self.studio.dialogue.update_metrics(scale)
            self.audio_panel.canvas.ROW = metric(32)
        panel = self.project_preview_panel
        for surface in (panel, self.project_files_panel):
            surface.layout().setContentsMargins(*([metric(6)] * 4))
            surface.layout().setSpacing(metric(5))
        panel.preview_header.layout().setSpacing(metric(4))
        panel.embedded_buttons.setSpacing(metric(4))
        panel.embedded_transport.layout().setContentsMargins(metric(3), 0, metric(3), metric(2))
        for action in (panel.play, panel.stop, self.local_video_log.copy_button):
            action.setFixedHeight(metric(28))
        for action in (panel.choose, panel.clear_video, panel.export, panel.combined_export, panel.fullscreen, self.cast_preview.button,
                       panel.embedded_play, panel.embedded_stop, panel.embedded_copy):
            action.setFixedSize(metric(28), metric(28))
            action.setIconSize(QSize(metric(17), metric(17)))
        panel.controls_overlay.set_scale(scale)
        if not self.local_video_log.toggle.isChecked():
            self.update_preview_log_split(False)
        self.timeline_height_handle.set_scale(scale)
        self.conditioning_height_handle.set_scale(scale)
        self.project_list.setSpacing(metric(4))
        for button in (self.provider_button, self.refine_timing_button, self.refine_prompt_button):
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(button.text()) + metric(18))
        for action, image in (
            (self.magic_button, "action-generate"),
            (self.prompt_refine_button, "action-refine"),
            (self.combined_generate_button, "action-generate"),
            (self.combined_refine_button, "action-refine"),
        ):
            action.setIcon(prompt_action_icon(image))
            action.setIconSize(QSize(metric(15), metric(15)))
            action.setFixedHeight(metric(28))
            action.setMinimumWidth(0)
            action.setFixedWidth(max(
                metric(71),
                action.fontMetrics().horizontalAdvance(action.text()) + metric(26)))
        for action, image in (
            (self.sync_combined_button, "sync-up"),
        ):
            action.setIcon(prompt_action_icon(image))
            action.setIconSize(QSize(metric(18), metric(18)))
            action.setFixedSize(metric(30), metric(28))
        for button in (self.segment_quick_fix_button, self.combined_quick_fix_button):
            button.setFixedHeight(metric(28))
            button.setFixedWidth(button.fontMetrics().horizontalAdvance(button.text()) + metric(27))
        self.output_width.setMinimumWidth(metric(74))
        self.output_height.setMinimumWidth(metric(74))
        self.duration_spin.setFixedWidth(metric(68))
        self.ruler_spacer.setFixedWidth(metric(216))
        self.main_track_label.setFixedWidth(metric(216))
        self.add_tile_wrap.setFixedWidth(metric(44))
        self.add_tile.setFixedSize(metric(32), metric(32))
        self.add_text_tile.setFixedSize(metric(32), metric(32))
        self.sync_timeline_button.setIcon(toolbar_icon("rewrite-timeline"))
        self.sync_timeline_button.setIconSize(QSize(metric(20), metric(20)))
        self.sync_timeline_button.setFixedSize(metric(32), metric(32))
        self.retime_all_button.setIcon(toolbar_icon("retime"))
        self.retime_all_button.setIconSize(QSize(metric(20), metric(20)))
        self.retime_all_button.setFixedSize(metric(32), metric(32))
        self.add_tile_layout.setContentsMargins(metric(3), metric(4), metric(3), metric(4))
        self.segment_ai_marquee.setMinimumWidth(0)
        for button in (self.copy_segment,):
            button.setFixedHeight(button.fontMetrics().height() + metric(4))
            button.setMinimumWidth(button.fontMetrics().horizontalAdvance(button.text()) + metric(10))
        if hasattr(self, "magic_overlay"):
            self.magic_overlay.set_scale(scale)
        if hasattr(self, 'prompt_surface'):
            self.prompt_surface.update_metrics(scale)
            self.prompt_surface.rail.setFixedWidth(metric(76))
            self.prompt_surface.setMinimumHeight(metric(210))
            for control in (self.prompt_surface.quick,self.prompt_surface.generate,self.prompt_surface.refine,self.prompt_surface.scope):
                control.setFixedHeight(max(metric(23),control.fontMetrics().height()+metric(5)))

    def refresh_project_library(self, select_id: str | None = None, preserve_scroll: bool = True, *,
                                reveal: bool = False) -> None:
        self._refreshing_project_library = True
        selected = select_id or self.current_project_id
        if reveal:
            self._revealed_project_id = selected
        selection = self.selected_projects_in_order() if preserve_scroll and not reveal else []
        selected_keys = {self.project_entry_key(meta) for meta in selection} if len(selection) > 1 else set()
        anchor = self.project_list.currentItem()
        anchor_key = self.project_entry_key(anchor.data(Qt.ItemDataRole.UserRole)) if selected_keys and anchor else None
        previous_scroll = self.project_list.verticalScrollBar().value() if preserve_scroll else 0
        if self.project_list._scroll_animation:
            self.project_list._scroll_animation.stop()
            self.project_list._scroll_animation.deleteLater()
            self.project_list._scroll_animation = None
        self.project_list._scroll_target = previous_scroll
        self.project_list.clear()
        covers = {}
        self._library_cover_queue = covers
        records = self.library_records()
        records.extend(ensure_collection_sequences(project_library_path(), records))
        if hasattr(self, 'library_surface'):
            self.library_surface.refresh(records)
        self.collection_up.setVisible(bool(self.current_collection))
        self.project_library_title.setText(self.current_collection or "Saved projects")
        visible_records = [record for record in records if record.get("collection", "") == (self.current_collection or "")]
        entries: list[dict] = [{**record, "kind": "project"} for record in visible_records]
        parent = (self.current_collection + COLLECTION_SEPARATOR) if self.current_collection else ""
        collections: dict[str, list[dict]] = {}
        for record in records:
            path = str(record.get("collection") or "")
            if path.startswith(parent) and path != (self.current_collection or ""):
                child = path[len(parent):].split(COLLECTION_SEPARATOR, 1)[0]
                if child:
                    collections.setdefault(parent + child, []).append(record)
        for path, members in collections.items():
            members.sort(key=lambda value: value.get("savedAt", ""), reverse=True)
            entries.append({"kind": "collection", "name": path.removeprefix(parent), "collection": path,
                            "description": f"{len(members)} projects", "members": members})
        mode = self.project_sort.currentData() if hasattr(self, "project_sort") else "title_asc"
        reverse = mode == "title_desc"
        if mode in {"title_asc", "title_desc"}:
            entries.sort(key=lambda value: str(value.get("name", "")).casefold(), reverse=reverse)
        else:
            order = self.custom_project_order()
            positions = {key: index for index, key in enumerate(order)}
            entries.sort(key=lambda value: (positions.get(self.project_entry_key(value), len(positions)), str(value.get("name", "")).casefold()))
        self.project_list.setDragDropMode(QListWidget.DragDropMode.NoDragDrop)
        self.project_list.setMovement(QListWidget.Movement.Static)
        selected_item = None
        restored_selection = {}
        placeholder_pixmap = QPixmap(self.project_icon_size, self.project_icon_size)
        placeholder_pixmap.fill(QColor("#171a1b"))
        placeholder = QIcon(placeholder_pixmap)
        shot_icon = QIcon(str(files("ltx_prompt_director").joinpath("assets/shot-sequence.svg")))
        other_colors = {tag["name"].casefold(): tag["color"] for tag in self.project_other_tags()}
        for meta in entries:
            if meta.get("kind") == "collection":
                name = str(meta["name"])
                members = meta["members"]
                item = QListWidgetItem(f"{name}\n{len(members)} project{'s' if len(members) != 1 else ''}")
                item.setBackground(QColor("#22282b"))
                from .project_data import ProjectMetadata
                item.setData(Qt.ItemDataRole.UserRole, ProjectMetadata(meta))
                item.setToolTip(f"Collection: {name}")
                item.setSizeHint(QSize(self.project_icon_size + 28, self.project_icon_size + 76))
                self.project_list.addItem(item)
                covers[id(item)] = (item, tuple(str(member.get("thumbnailData", "")) for member in members[:4]),
                                    members[:4], [])
                continue
            name = str(meta.get("name") or "Untitled project")
            description = " ".join(str(meta.get("description") or "No description").split())
            if len(description) > 105:
                description = description[:102] + "…"
            item = QListWidgetItem(f"{name}\n{description}")
            item.setBackground(QColor("#22282b"))
            from .project_data import ProjectMetadata
            item.setData(Qt.ItemDataRole.UserRole, ProjectMetadata({**meta, "kind": "project"}))
            item.setToolTip(f"{name}\n\n{meta.get('description', '')}")
            labels_text=', '.join(str(tag) for tag in meta.get('tags', []))
            item.setToolTip(item.toolTip()+f"\n\nStatus: {meta.get('status') or 'No status'}"+(f"\nTags: {labels_text}" if labels_text else ''))
            item.setSizeHint(QSize(self.project_icon_size + 28, self.project_icon_size + 76))
            tile_color = self.project_state_color(meta)
            if tile_color:
                item.setData(PROJECT_CARD_COLOR_ROLE, tile_color)
            labels = []
            for label in meta.get("tags", []):
                labels.append((str(label), other_colors.get(str(label).casefold(), "#56616a")))
            if meta.get("archived"):
                labels.append(("Archive", ARCHIVE_COLOR))
            value = str(meta.get("thumbnailData") or "")
            if meta.get("projectType") == "shot_sequence" and not value:
                item.setIcon(shot_icon)
            else:
                item.setIcon(placeholder)
            self.project_list.addItem(item)
            if value or labels and meta.get("projectType") != "shot_sequence":
                covers[id(item)] = (item, (value,), None, labels)
            key = self.project_entry_key(meta)
            if key in selected_keys:
                restored_selection[key] = item
            if meta.get("id") == selected:
                selected_item = item
        if hasattr(self, 'library_surface'):
            for row in range(self.project_list.count()):
                self.project_list.item(row).setSizeHint(self.library_surface.card_size())
        if len(restored_selection) > 1:
            current = restored_selection.get(anchor_key, next(iter(restored_selection.values())))
            self.project_list.setCurrentItem(current, QItemSelectionModel.SelectionFlag.NoUpdate)
            for item in restored_selection.values():
                item.setSelected(True)
        elif selected_item:
            self.project_list.setCurrentItem(selected_item)
        self.filter_projects(self.project_search.text(), keep_revealed=True)
        self._refreshing_project_library = False
        self.sync_project_properties()
        if reveal and selected_item is not None:
            self.project_list.scrollToItem(selected_item)

            def scroll_to_project():
                if self.project_list.currentItem() is selected_item and not selected_item.isHidden():
                    self.project_list.scrollToItem(selected_item)

            QTimer.singleShot(0, scroll_to_project)
        else:
            QTimer.singleShot(0, lambda: self.project_list.verticalScrollBar().setValue(previous_scroll))

    def schedule_library_covers(self) -> None:
        if (self._library_cover_queue and not self._library_cover_running
                and not self._library_cover_timer.isActive() and not self._close_after_jobs):
            self._library_cover_timer.start()

    def load_library_cover_batch(self) -> None:
        if self._close_after_jobs or not self.project_list.isVisible():
            return
        queue = self._library_cover_queue
        viewport = self.project_list.viewport().rect()
        batch = []
        for entry in queue.values():
            item = entry[0]
            if not item.isHidden() and viewport.intersects(self.project_list.visualItemRect(item)):
                batch.append(entry)
                if len(batch) == 8:
                    break
        if not batch:
            return
        for item, *_ in batch:
            del queue[id(item)]
        self._library_cover_running = True
        size = self.project_icon_size

        def complete(groups):
            self._library_cover_running = False
            if queue is self._library_cover_queue:
                for (item, _, members, labels), images in zip(batch, groups):
                    if self.project_list.row(item) < 0:
                        continue
                    if members is not None:
                        pixmap = self.collection_pixmap(members, size, images)
                    else:
                        pixmap = QPixmap.fromImage(images[0])
                        if pixmap.isNull():
                            pixmap = QPixmap(size, size)
                            pixmap.fill(QColor("#171a1b"))
                        if labels:
                            pixmap = self.add_thumbnail_labels(pixmap, labels)
                    item.setIcon(QIcon(pixmap))
            self.schedule_library_covers()

        self.start_disk_job(read_library_covers, (tuple(entry[1] for entry in batch),),
                            complete, lambda _: complete(()), activity=False, allow_close_on_error=True)

    def sync_project_properties(self) -> None:
        if not hasattr(self, "project_properties_panel") or getattr(self, "_refreshing_project_library", False):
            return
        chosen = self.selected_library_project()
        if chosen and chosen.get("kind") != "collection":
            self.project_properties_panel.set_project(chosen)
        elif self.current_project_id:
            self.project_properties_panel.set_project(self.current_library_metadata())
        else:
            self.project_properties_panel.set_project(None)

    @staticmethod
    def project_entry_key(meta: dict) -> str:
        return f"collection:{meta.get('collection', meta.get('name', ''))}" if meta.get("kind") == "collection" else f"project:{meta.get('id', '')}"

    def project_state_color(self, meta: dict) -> str | None:
        colors = {tag["name"].casefold(): tag["color"] for tag in self.project_status_tags()}
        return colors.get(str(meta.get("status", meta.get("tag", ""))).casefold()) or (ARCHIVE_COLOR if meta.get('archived') else None)

    @staticmethod
    def add_thumbnail_labels(pixmap: QPixmap, labels: list[tuple[str, str]]) -> QPixmap:
        return add_thumbnail_labels(pixmap, labels)

    def custom_order_settings_key(self) -> str:
        return f"project_custom_order/{self.current_collection or '__root__'}"

    def custom_project_order(self, order_key: str | None = None) -> list[str]:
        try:
            value = json.loads(str(self.settings.value(order_key or self.custom_order_settings_key(), "[]")))
            return value if isinstance(value, list) else []
        except (ValueError, TypeError):
            return []

    def save_custom_project_order(self) -> None:
        if not hasattr(self, "project_sort") or self.project_sort.currentData() != "custom":
            return
        self.settings.setValue(self.custom_order_settings_key(), json.dumps(self.project_card_order()))

    def project_card_order(self) -> list[str]:
        return [
            self.project_entry_key(self.project_list.item(row).data(Qt.ItemDataRole.UserRole) or {})
            for row in range(self.project_list.count())
        ]

    def insert_project_in_order(self, project_id: str, anchor_id: str, order_key: str, order: list[str]) -> None:
        project_key = f"project:{project_id}"
        anchor_key = f"project:{anchor_id}"
        order = [key for key in order if key != project_key]
        position = order.index(anchor_key) + 1 if anchor_key in order else len(order)
        order.insert(position, project_key)
        self.settings.setValue(order_key, json.dumps(order))

    def project_sort_changed(self) -> None:
        self.settings.setValue("project_sort_mode", self.project_sort.currentData())
        self.refresh_project_library()

    def activate_custom_sort_for_drag(self) -> None:
        if self.project_search.text():
            self.project_search.clear()
        self.activate_custom_project_sort()

    def activate_custom_project_sort(self) -> None:
        if self.project_sort.currentData() == "custom":
            return
        self.settings.setValue(self.custom_order_settings_key(), json.dumps(self.project_card_order()))
        self.project_sort.blockSignals(True)
        self.project_sort.setCurrentIndex(self.project_sort.findData("custom"))
        self.project_sort.blockSignals(False)
        self.settings.setValue("project_sort_mode", "custom")

    def activate_clicked_project(self, item: QListWidgetItem) -> None:
        if QApplication.keyboardModifiers() & (Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.ShiftModifier) or len(self.project_list.selectedItems())>1:
            self._project_open_timer.stop();self._pending_project_id=None
            return
        meta = item.data(Qt.ItemDataRole.UserRole) or {}
        if meta.get("kind") == "project":
            self.advance_project_open()
            self._pending_project_id = str(meta.get("id", ""))
            self._project_open_timer.start()

    def activate_double_clicked_project(self, item: QListWidgetItem) -> None:
        """Open either a project or a collection from the same tile gesture."""
        meta = item.data(Qt.ItemDataRole.UserRole) or {}
        if meta.get("kind") == "collection":
            self._project_open_timer.stop()
            self._pending_project_id = None
            self.project_list.setCurrentItem(item)
            self.open_library_project()
            return
        self.activate_clicked_project(item)

    def open_pending_library_project(self) -> None:
        project_id = self._pending_project_id
        self._pending_project_id = None
        if project_id:
            self.open_library_project(project_id=project_id)

    def project_files_dropped(self, paths: list[str]) -> None:
        if not paths:
            return
        path = paths[0]
        if Path(path).suffix.casefold() in {".ltxd", *TIMELINE_VIDEO_SUFFIXES}:
            self.open_project(path=path)
        else:
            self.import_ltx(path=path)

    def dragEnterEvent(self, event):
        if TimelineListWidget._project_paths(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if TimelineListWidget._project_paths(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = TimelineListWidget._project_paths(event)
        if paths:
            self.project_files_dropped(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def append_project_groups(self, paths, index):
        scope = self.workspace_revision, self.current_project_id, self.project_type
        before_id = self.segments[index].id if index < len(self.segments) else None
        self.statusBar().showMessage('Reading project timeline…')

        def ready(projects):
            if scope != (self.workspace_revision, self.current_project_id, self.project_type):
                return
            row = next((i for i, segment in enumerate(self.segments) if segment.id == before_id), None)
            if before_id is not None and row is None:
                self.statusBar().showMessage('The drop boundary changed. Drop the project again.', 6000)
                return
            if row is None:
                row = len(self.segments)
            self.store_render_group()
            from .project_archive import single_group_attachment
            if all(len(data.get('renderGroupOptions', {})) == 1 and
                   (data.get('groupExport') or single_group_attachment(data)[1]
                    or ('library' not in data and 'clip' in data['renderGroupOptions'].get('0', {})))
                   for data, _, _ in projects):
                self.timeline_groups.insert_exports(projects, row)
                return
            group = max(self.render_groups()) + 1
            payload = projects[0][0]
            context = self.capture_render_group()
            for name in ('globalPrompt', 'directorIntent', 'directionOptions', 'minimaxH3', 'magicBuild'):
                if name in payload:
                    context[name] = copy.deepcopy(payload[name])
            imported = []
            audio = [clip.to_dict() for clip in self.audio_panel.clips]
            audio_offsets = []
            elapsed = 0.0
            for payload, segments, imported_audio in projects:
                source_id = payload.get('library', {}).get('id', '')
                for segment in segments:
                    segment.id = uuid4().hex
                    segment.pending_prompt_change = None
                    segment.render_group = group
                    segment.source_project_id = segment.source_project_id or source_id
                imported.extend(segments)
                audio_offsets.extend((clip, round(elapsed * FPS) + int(clip.get('start_frame', 0)))
                                     for clip in imported_audio)
                elapsed += sum(segment.duration for segment in segments)
            context['directionOptions']['requestedLength'] = elapsed
            self.render_group_options[str(group)] = dict(
                context=context, requestedLength=elapsed, timelineLengthEdited=True)
            self.segments[row:row] = imported
            options = self.render_group_options
            self.render_group_options = {str(key): options[str(key)] for key in self.render_groups() if str(key) in options}
            self.render_group_options.update(options)
            start = round(sum(self.grouped_sequence.display_durations()[:row]) * FPS)
            audio.extend({**clip, 'id': uuid4().hex, 'start_frame': start + offset}
                         for clip, offset in audio_offsets)
            self.audio_panel.set_project(audio, self.audio_panel.enabled.isChecked())
            self.mark_dirty()
            self.refresh_timeline(row)
            self.statusBar().showMessage(f'Inserted one group with {len(imported)} clips', 6000)

        self.start_disk_job(read_project_groups, (paths, self.project_media_directory()), ready,
                            lambda error: QMessageBox.warning(self, 'Insert project group', str(error)))

    def library_records(self) -> list[dict]:
        records = []
        for path in storage_paths.metadata_files(project_library_path()):
            try:
                meta = json.loads(path.read_text(encoding="utf-8"))
                if meta.get('mergedInto'):
                    continue
                if path.name == "Project.meta.json":
                    meta["projectPath"] = str(path.with_name("Project.LTXD"))
                if Path(meta.get("projectPath", "")).is_file():
                    normalize_project_labels(meta)
                    meta.setdefault("archived", False)
                    meta["notes"] = normalize_notes(meta.get("notes", []))
                    records.append(meta)
            except (OSError, ValueError, TypeError):
                continue
        records.sort(key=lambda value: value.get("savedAt", ""), reverse=True)
        return records

    @staticmethod
    def square_pixmap(pixmap: QPixmap, size: int) -> QPixmap:
        scaled = pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        return scaled.copy(max(0, (scaled.width() - size) // 2), max(0, (scaled.height() - size) // 2), size, size)

    def collection_pixmap(self, members: list[dict], size: int, images: list[QImage]) -> QPixmap:
        result = QPixmap(size, size)
        result.fill(QColor("#101314"))
        painter = QPainter(result)
        gap = max(2, round(size * .017))
        cell = (size - gap) // 2
        second = cell + gap
        cells = ((0, 0), (second, 0), (0, second), (second, second))
        line = max(3, round(size * .025))
        for member, (x, y), image in zip(members, cells, images):
            pixmap = QPixmap.fromImage(image)
            if not pixmap.isNull():
                painter.drawPixmap(x, y, self.square_pixmap(pixmap, cell))
            color = self.project_state_color(member) or "#657078"
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(color).lighter(125), line))
            inset = max(1, line // 2)
            painter.drawRect(x + inset, y + inset, cell - line, cell - line)
        painter.end()
        return result

    def filter_projects(self, query: str, *, keep_revealed: bool = False) -> None:
        if not keep_revealed:
            self._revealed_project_id = None
        terms = query.casefold().split()
        selected = {key for key, button in self.project_filter_buttons.items() if button.isChecked()}
        statuses = {tag["name"].casefold(): tag["name"] for tag in self.project_status_tags()}
        selected_other = {key.removeprefix("tag:").casefold() for key in selected if key.startswith("tag:")}

        def visible(meta: dict) -> bool:
            notes = " ".join(str(note.get("text", "")) for note in meta.get("notes", []) if isinstance(note, dict))
            haystack = f"{meta.get('name', '')} {meta.get('description', '')} {meta.get('status', '')} {' '.join(meta.get('tags', []))} {notes}".casefold()
            if not all(term in haystack for term in terms):
                return False
            if meta.get("archived"):
                return "__archive__" in selected
            status = str(meta.get("status", "")).casefold()
            status_key = f"status:{statuses[status]}" if status in statuses else "__untagged__"
            if status_key not in selected:
                return False
            labels = {str(tag).casefold() for tag in meta.get("tags", [])}
            return not selected_other or bool(labels & selected_other)

        for row in range(self.project_list.count()):
            item = self.project_list.item(row)
            meta = item.data(Qt.ItemDataRole.UserRole) or {}
            if meta.get("kind") == "collection":
                item.setHidden(not any(visible(member) for member in meta.get("members", [])))
            else:
                revealed = meta.get("id") == self._revealed_project_id == self.current_project_id
                item.setHidden(not (revealed or visible(meta)))
        if hasattr(self,'library_surface'):
            self.library_surface.refresh_selection()

    def selected_library_project(self) -> dict | None:
        item = self.project_list.currentItem()
        return dict(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def current_library_metadata(self) -> dict | None:
        if not self.current_project_id:
            return None
        path = storage_paths.metadata(project_library_path(), self.current_project_id)
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
            normalize_project_labels(meta)
            return meta
        except (OSError, ValueError, TypeError):
            return None

    def update_project_preview(self) -> None:
        if hasattr(self,'timeline_preview'):self.timeline_preview.cancel()
        key = self.video_preview_key()
        if getattr(self.project_preview_panel, '_render_workspace_key', None) != key:
            self.project_preview_panel.clear_project()
            self.project_preview_panel._render_workspace_key = key
        self.update_render_controls()
        restored=self._preview_is_pinned()
        if not restored and hasattr(self,'grouped_sequence') and self.workspace_engine.startswith('minimax') and self.grouped_sequence.selected_clip().get('path'):
            self.grouped_sequence.show_group();restored=True
        meta = self.current_library_metadata()
        if not meta:
            if not restored:self.project_preview_panel.clear_project()
            self.project_files_panel.clear_project()
            return
        project_files = meta.get("projectFiles", meta.get("workflowFiles", []))
        project_files = [value for value in project_files if isinstance(value, dict) and Path(str(value.get("path", ""))).is_file()]
        name = str(meta.get("name") or "Untitled project")
        if not restored:self.project_preview_panel.set_project(name, str(meta.get("previewVideoPath", "")))
        self.project_files_panel.set_project(name, project_files)

    def group_attachment_revision_matches(self, group, revision):
        options = self.render_group_options.get(str(group), {})
        return options.get('attachmentRevision', 0) == revision

    def update_clear_preview_group_video(self, *_):
        panel = self.project_preview_panel
        group = self._active_render_group
        options = self.render_group_options.get(str(group), {})
        has_attachment = self.workspace_engine.startswith('minimax') and bool((options.get('clip') or {}).get('path'))
        panel.clear_video.setVisible(has_attachment and not options.get('projectLink'))
        if has_attachment:
            number = next((index for index, key in enumerate(self.render_groups(), 1) if key == group), group + 1)
            panel.clear_video.setToolTip(
                f'Detach the stored video for Group {number}. '
                'Keep authored images and let any running take finish.')

    def clear_preview_group_video(self):
        panel = self.project_preview_panel
        self.update_clear_preview_group_video()
        if panel.clear_video.isHidden():
            return
        group = str(self._active_render_group)
        options = self.render_group_options[group]
        showing_attachment = (not panel._rendering and not self._preview_is_pinned()
                              and panel.pending_preview_path == options['clip']['path'])
        options['clip'] = {}
        options['attachmentRevision'] = options.get('attachmentRevision', 0) + 1
        self.video_render_cache.pop(group, None)
        key = self.video_preview_key()
        if self._video_preview_cache.get(key, {}).get('kind') != 'preview':
            self._video_preview_cache.pop(key, None)
        self._video_block_frames.get(key, {}).pop(group, None)
        self._local_result_video = None
        meta = self.current_library_metadata()
        if meta:
            meta.setdefault('groupAttachments', {})[group] = {
                'clip': {}, 'revision': options['attachmentRevision']}
            meta['videoRenderCache'] = copy.deepcopy(self.video_render_cache)
            self.persist_library_metadata(meta)
        if showing_attachment:
            self.timeline_preview.cancel()
            self.grouped_sequence.timeline_active = False
            self.shot_sequence_panel.deactivate()
            panel.set_project(self.current_project_name)
        self.update_clear_preview_group_video()
        self.extension_brackets.update()
        self.grouped_sequence.changed()
        self.position_extension_boxes()
        self.mark_dirty()
        self.cache_current_workspace()
        self.save_library_project(automatic=True, quiet=True)
        self.statusBar().showMessage('Group video detached.', 8000)

    def attach_group_video(self,source_path,group,workspace=None,expected_revision=None,*,imported_shots=None,after_attach=None):
        from .shot_sequence_widgets import import_shots
        target=workspace or (self.workspace_revision,self.current_project_id,self.project_type)
        project_id=target[1]
        if not project_id:
            self.statusBar().showMessage('Save the project before attaching video.',8000);return
        if self.current_project_id == project_id and self.linked_group(group):
            return
        manual=expected_revision is None
        options=self.render_group_options.setdefault(str(group),{})
        if manual:
            options['attachmentRevision']=options.get('attachmentRevision',0)+1
            expected_revision=options['attachmentRevision']
        def ready(shots):
            if not shots:return
            shot=shots[0]
            clip_length=shot.duration if manual else min(shot.duration,self.render_group_duration(group)) if self.current_project_id==project_id else shot.duration
            clip=dict(path=shot.media_path,preview_path=shot.preview_path,duration=clip_length,source_duration=shot.duration,
                trim_start=0,media_duration_frames=shot.media_duration_frames,mediaDigest=getattr(shot,'_media_digest',''))
            active=self.current_project_id==project_id
            state=self.project_sessions.get(project_id,{}).get('state',{})
            mapping=self.render_group_options if active else state.get('renderGroupOptions',{})
            latest=mapping.get(str(group))
            if latest and latest.get('projectLink'):
                return
            metadata_path=storage_paths.metadata(project_library_path(), project_id)
            try:metadata=json.loads(metadata_path.read_text(encoding='utf-8'))
            except (OSError,ValueError):metadata={}
            if latest is None and (active or state):return
            persisted=metadata.get('groupAttachments',{}).get(str(group),{})
            revision=latest.get('attachmentRevision',0) if latest is not None else persisted.get('revision',0)
            if revision!=expected_revision:return
            # A replacement invalidates completed render results that borrowed
            # either edge of this group, including their saved latents and frames.
            previous_clip = (latest or persisted).get('clip') or {}
            same_movie = (bool(clip['mediaDigest']) and
                          previous_clip.get('mediaDigest') == clip['mediaDigest'])
            same_window = all(previous_clip.get(k) == clip.get(k) for k in ('trim_start', 'duration'))
            if not (same_movie and same_window):
                order = ([str(k) for k in self.render_groups()] if active else list(mapping))
                key = str(group)
                neighbors = set()
                if key in order:
                    pos = order.index(key)
                    neighbors.update(order[max(0, pos-1):pos] + order[pos+1:pos+2])
                for cache in (self.video_render_cache if active else state.get('videoRenderCache'),
                              metadata.get('videoRenderCache')):
                    if isinstance(cache, dict):
                        for neighbor in neighbors:
                            cache.pop(neighbor, None)
                        current = cache.get(key, {}).get('result', {})
                        if not clip['mediaDigest'] or current.get('render_token') != clip['mediaDigest']:
                            cache.pop(key, None)
            if latest is not None:
                latest['clip']=clip;latest['attachmentRevision']=expected_revision
                sequence_view = (self.workspace_engine == 'shot_sequence' if active else
                                 state.get('workspaceDefinition', {}).get('engine') == 'shot_sequence')
                if sequence_view:
                    for existing in (self.segments if active else state.get('segments', [])):
                        if existing.render_group==group:
                            clear_archived_source(existing)
                            existing._media_digest = clip['mediaDigest']
                            existing.kind = shot.kind
                            existing.media_path=shot.media_path;existing.preview_path=shot.preview_path
                            existing.duration=clip_length;existing.trim_start=0;existing.media_duration_frames=shot.media_duration_frames;existing.shot_trimmed=True
                    if active:self.refresh_timeline(self.timeline.currentRow())
                if manual:
                    latest.pop('timelineLengthEdited', None)
                    if active and self.workspace_engine!='shot_sequence':
                        items=[item for item in self.segments if item.render_group==group]
                        length=sum(item.duration for item in items)
                        if length:
                            for item in items:item.duration*=clip_length/length
                        latest['requestedLength']=clip_length
                        if group==self._active_render_group:
                            self.requested_length.blockSignals(True);self.requested_length.setValue(clip_length);self.requested_length.blockSignals(False)
                        self.refresh_timeline(self.timeline.currentRow())
                    ordered=list(mapping);position=ordered.index(str(group))
                    for key in ordered[position+1:]:mapping[key]['dependencyRevision']=mapping[key].get('dependencyRevision',0)+1
            if metadata:
                metadata.setdefault('groupAttachments',{})[str(group)]={'clip':clip,'revision':expected_revision}
                self.persist_library_metadata(metadata)
            if not active:
                if state:self.project_sessions[project_id]['dirty']=True
                return
            preview_key = self.video_preview_key()
            self._video_block_frames.setdefault(preview_key,{})[str(group)] = getattr(shot, '_edge_frames', {})
            self._video_preview_cache.pop(preview_key,None)
            self._local_result_video=None
            self.extension_brackets.update()
            self.grouped_sequence.refresh();self.mark_dirty()
            if group==self._active_render_group:
                if manual and not self.project_preview_panel._rendering:
                    self.open_clip_preview(clip['path'],f'Group {list(self.render_groups()).index(group)+1}')
                else:
                    self.grouped_sequence.show_group()
            self.cache_current_workspace()
            self.save_library_project(automatic=True)
            return True
        def attached(shots):
            committed=ready(shots)
            if after_attach and committed and self.current_project_id==project_id:after_attach()
        if imported_shots is not None:attached(imported_shots)
        else:self.start_disk_job(import_shots,([str(source_path)],storage_paths.assets(project_library_path(), project_id)/'Video'),attached,
            lambda message:self.statusBar().showMessage('Video attachment failed: '+str(message),12000),serialized=True)

    def choose_project_video(self) -> None:
        initial = str(Path.home())
        meta = self.current_library_metadata()
        if meta and meta.get("previewVideoPath"):
            initial = str(Path(meta["previewVideoPath"]).parent)
        path = choose_document_open(self, "Choose rendered project video", initial, "Videos (*.mp4 *.webm *.mov *.mkv *.avi *.m4v)")
        if path:
            self.attach_project_video(path)

    def attach_local_generated_video(self, source_path, workspace):
        project_id=workspace[1]
        metadata_path=storage_paths.metadata(project_library_path(), project_id)
        if not project_id or not metadata_path.is_file():return
        source = Path(source_path)
        media_directory = storage_paths.assets(project_library_path(), project_id) / 'Video'
        def copy_render():
            if source.parent.name == 'Outputs' and source.resolve().is_relative_to(project_library_path()):
                return str(source)
            return str(store_project_media(source, media_directory))
        def ready(path):
            try:latest=json.loads(metadata_path.read_text(encoding='utf-8'))
            except (OSError,ValueError):return
            latest["previewVideoPath"] = path
            latest["previewVideoName"] = "Generated video.mp4"
            self.persist_library_metadata(latest)
            if self.video_preview_key(workspace)==self.video_preview_key():
                cached=self._video_preview_cache.get(self.video_preview_key(workspace))
                scrubbing=hasattr(self,'timeline_preview') and (self.timeline_preview.dragging or self.timeline_preview.scrubber.active or self.timeline_preview.pending_seek is not None)
                if not scrubbing and (not cached or cached.get('path')==source_path):
                    if not self._preview_is_pinned():
                        self.project_preview_panel.set_project(str(latest.get("name") or "Generated video"), path)
        self.start_disk_job(copy_render, (), ready,
            lambda message: self.statusBar().showMessage("Video remains in the generation folder: " + str(message), 12000), serialized=True)

    def attach_project_video(self, source_path: str) -> None:
        if self.workspace_engine.startswith('minimax') or self.workspace_engine=='shot_sequence' and self.grouped_sequence.data.get('authoring'):
            self.attach_group_video(source_path,self._active_render_group)
            return
        self._video_preview_cache.pop(self.video_preview_key(),None)
        self._local_result_video = None
        meta = self.current_library_metadata()
        source = Path(source_path)
        if not meta:
            QMessageBox.information(self, "Save project first", "Save or open a project before adding its rendered video.")
            return
        if not source.is_file() or source.suffix.lower() not in ProjectVideoWidget.VIDEO_SUFFIXES:
            QMessageBox.warning(self, "Unsupported video", "Choose an MP4, WebM, MOV, MKV, AVI, or M4V video.")
            return
        project_id = self.current_project_id
        directory = self.project_media_directory() / "Video"
        def attached(destination):
            if self.current_project_id != project_id:
                return
            latest = self.current_library_metadata()
            if not latest:
                return
            latest["previewVideoPath"] = str(destination)
            latest["previewVideoName"] = source.name
            self.persist_library_metadata(latest)
            self.project_preview_panel.set_project(str(latest.get("name") or "Untitled project"), str(destination))
            self.project_preview_dock.show()
            self.statusBar().showMessage(f"Rendered video saved to project: {latest.get('name', 'Untitled project')}")
        self.start_disk_job(store_project_media, (source, directory), attached,
                            lambda message: QMessageBox.critical(self, "Video import failed", message),
                            serialized=True)

    def cast_display_position(self, position):
        if getattr(self, '_editing_preview', False) and not self.shot_sequence_panel.owns_preview:
            return position + (getattr(self.timeline_preview, 'media_offset', None) or 0)
        return position

    def completed_preview_timeline_span(self):
        """Map a completed group video only when its timeline association is known."""
        panel = self.project_preview_panel
        path = panel.pending_preview_path
        if not path or panel._rendering or getattr(self, '_editing_preview', False):
            return None
        group = next((str(group) for group, options in self.render_group_options.items()
                      if options.get('clip', {}).get('path') == path), None)
        job = getattr(self, '_queue_video_job', None)
        if (group is None and getattr(self, '_queue_preview', False) and job
                and job.state == 'Complete' and job.output_path == path
                and job.workspace_key and self.resolve_video_key(job.workspace_key) == self.video_preview_key()):
            group = str(job.render_group)
        if group is None:
            return None
        lengths = self.grouped_sequence.display_durations()
        cursor = 0.0
        matched = []
        for segment, duration in zip(self.segments, lengths):
            if str(segment.render_group) == group:
                matched.append((cursor, cursor + duration))
            cursor += duration
        if matched:
            start = round(matched[0][0] * 1000)
            return start, max(start, min(start + panel.duration, round(matched[-1][1] * 1000)))

    def sync_cast_playhead(self, position):
        if self.shot_sequence_panel.owns_preview:
            self.shot_sequence_panel.shots.set_playhead(position, follow=True)
            self.shot_sequence_panel._pending_position = position
        elif getattr(self, '_editing_preview', False):
            local = getattr(self.timeline_preview, 'media_offset', None)
            if local is None:
                return
            position += local
            self.timeline_preview.latest = position / 1000
        else:
            return
        self.audio_panel.transport.position = position
        self.audio_panel.transport.position_changed.emit(position)

    def _preview_is_pinned(self):
        return getattr(self, '_editing_preview', False) or getattr(self, '_queue_preview', False) or getattr(self,'_clip_preview',False)

    def activate_editing_preview(self):
        if getattr(self, '_editing_preview', False) and not self.project_preview_panel._rendering:
            return
        leaving_queue = getattr(self, '_queue_preview', False) or getattr(self,'_clip_preview',False)
        self._clip_preview=False
        self._queue_preview = False
        self._queue_preview_signature = None
        self._editing_preview = True
        panel = self.project_preview_panel
        if panel._rendering or leaving_queue:
            self.audio_panel.transport.pause()
            self.shot_sequence_panel._desired_playing = False
            panel.clear_project()
            panel.empty.setText('Seeking timeline preview…')
        panel.set_rendering(False)
        sequence = self.workspace_engine == 'shot_sequence'
        if sequence:
            self.project_preview_panel.choose.hide()
        self.project_preview_panel.set_export_bake(sequence)

    def add_preview_video(self, path=None):
        if (self.workspace_engine == 'shot_sequence' and self.shot_sequence_panel.owns_preview
                and not self.grouped_sequence.data.get('authoring')):
            self.shot_sequence_panel.add_paths([path]) if path else self.shot_sequence_panel.choose()
        elif path:
            self.attach_project_video(path)
        else:
            self.choose_project_video()

    def stop_visible_preview(self):
        if (self.project_preview_panel._rendering and not getattr(self, '_queue_preview', False)
                and not self.prompt_only_workspace):
            self.activate_editing_preview()
            self.audio_panel.transport.pause()
            self.audio_panel.seek(0)
            return
        cast = getattr(self, 'cast_preview', None)
        if cast and cast.command('stop'):
            return
        self.timeline_preview.scrubber.cancel()
        self.shot_sequence_panel._audio_scrub.cancel()
        panel = self.project_preview_panel
        if panel.latent_player.active:
            panel.latent_player.set_playing(False)
            panel.latent_player.seek(0)
        panel._initial_media_autoplay = False
        panel._initial_media_pending = False
        panel.player.pause()
        self.audio_panel.transport.pause()
        if self.shot_sequence_panel.owns_preview:
            self.shot_sequence_panel._desired_playing = False
            self.shot_sequence_panel.seek_sequence(0)
        elif getattr(self, '_editing_preview', False):
            self.timeline_preview.seek(0)
        else:
            panel.seek_to(0)

    def export_visible_preview(self):
        panel = self.project_preview_panel
        if panel._rendering:
            return
        if self.workspace_engine == 'shot_sequence' and self.shot_sequence_panel.owns_preview:
            timeline = self.shot_sequence_panel.shots
            for clip in reversed(timeline.clips):
                if timeline.playhead >= clip['start']:
                    self.shot_sequence_panel.export_segment(clip['id'])
                    return
            return
        self.export_project_video()

    def preview_export_sources(self):
        """Yield original files in playback order, loading library metadata only as a fallback."""
        panel = self.project_preview_panel
        if getattr(self, '_queue_preview', False):
            job = getattr(self, '_queue_video_job', None)
            if job and job.kind == 'Video' and job.state == 'Complete':
                yield job.output_path, None
            return
        if self.grouped_sequence.timeline_active and self.segments:
            position = self.shot_sequence_panel.shots.playhead
            end = 0.0
            for segment, length in zip(self.segments, self.grouped_sequence.display_durations()):
                end += length
                if position < end or segment is self.segments[-1]:
                    options = self.render_group_options.get(str(segment.render_group), {})
                    yield (options.get('clip') or {}).get('path'), None
                    break
            return
        yield panel.pending_preview_path, None
        yield self.grouped_sequence.selected_clip().get('path'), None
        generated = getattr(self, '_local_result_video', None)
        scope = (self.workspace_revision, self.current_project_id, self.project_type)
        if generated and generated['scope'] == scope:
            path = Path(generated['path'])
            yield path, 'Generated video' + path.suffix
        meta = self.current_library_metadata() or {}
        yield meta.get('previewVideoPath'), meta.get('previewVideoName')

    def export_project_video(self) -> None:
        for path, name in self.preview_export_sources():
            if path and Path(path).is_file():
                source = Path(path)
                original = name or source.name
                break
        else:
            QMessageBox.information(self, "No project video", "No video file is available for the current preview.")
            return
        self.download_video_file(source, original)

    def download_video_file(self, source, filename):
        target = self.next_export_path(filename)
        self.start_disk_job(shutil.copy2, (source, target), lambda _result: self.record_export(target),
                            lambda message: self.export_failed(target, message), serialized=True)

    def choose_project_workflow(self) -> None:
        source_name = choose_document_open(self, "Add project file", str(Path.home()), "All files (*)")
        if source_name:
            self.attach_project_workflow(source_name)

    def attach_project_workflow(self, source_name: str) -> None:
        meta = self.current_library_metadata()
        if not meta:
            QMessageBox.information(self, "Save project first", "Save or open a project before adding project files.")
            return
        source = Path(source_name)
        if not source.is_file():
            QMessageBox.warning(self, "Project file missing", "The dropped project file could not be found.")
            return
        workflow_dir = storage_paths.assets(project_library_path(), meta["id"]) / "Project Files"
        workflow_dir.mkdir(parents=True, exist_ok=True)
        destination = workflow_dir / f"{meta['id']}_{uuid4().hex[:8]}_{safe_media_filename(source.name, 'project_file')}"
        try:
            shutil.copy2(source, destination)
        except OSError as error:
            QMessageBox.critical(self, "Project file import failed", str(error))
            return
        workflows = [value for value in meta.get("projectFiles", meta.get("workflowFiles", [])) if isinstance(value, dict)]
        workflows.append({"name": source.name, "path": str(destination)})
        meta["projectFiles"] = workflows
        meta.pop("workflowFiles", None)
        self.persist_library_metadata(meta)
        self.update_project_preview()
        self.project_files_dock.show()
        self.statusBar().showMessage(f"Project file added: {source.name}")

    def export_project_workflow(self) -> None:
        workflow = self.project_files_panel.selected_file()
        source = Path(str(workflow.get("path", ""))) if workflow else Path()
        if not workflow or not source.is_file():
            return
        target = self.next_export_path(str(workflow.get("name") or source.name))
        self.start_disk_job(shutil.copy2, (source, target), lambda _result: self.record_export(target),
                            lambda message: self.export_failed(target, message), serialized=True)

    def remove_project_workflow(self) -> None:
        meta = self.current_library_metadata()
        selected = self.project_files_panel.selected_file()
        if not meta or not selected:
            return
        selected_path = Path(str(selected.get("path", "")))
        meta["projectFiles"] = [
            value for value in meta.get("projectFiles", meta.get("workflowFiles", []))
            if not isinstance(value, dict) or str(value.get("path", "")) != str(selected_path)
        ]
        meta.pop("workflowFiles", None)
        try:
            if selected_path.is_file() and selected_path.parent in {storage_paths.assets(project_library_path(), meta["id"]) / "Project Files", project_library_path() / "workflows"}:
                selected_path.unlink()
        except OSError as error:
            QMessageBox.warning(self, "Project file removal warning", str(error))
        self.persist_library_metadata(meta)
        self.update_project_preview()
        self.statusBar().showMessage(f"Project file removed: {selected.get('name', selected_path.name)}")

    def add_project_save_actions(self, menu):
        menu.addAction(self.save_project_action)
        menu.addAction(self.save_all_action)

    def project_library_menu(self, point) -> None:
        menu = self.library_item_menu(self.project_list.itemAt(point))
        menu.exec(self.project_list.viewport().mapToGlobal(point))
        menu.deleteLater()

    def check_project_cleanup(self, selected=()):
        try:
            from .merge_dialog import MergeDialog
            dialog = MergeDialog(self,selected)
            dialog.open()
        except Exception as error:
            QMessageBox.warning(self,'Project cleanup',str(error))

    def library_item_menu(self, item):
        self._project_open_timer.stop()
        self._pending_project_id = None
        menu = QMenu(self.project_list)
        menu.setToolTipsVisible(True)
        menu.setProperty("directorScope", "Library")
        self.add_project_save_actions(menu)
        menu.addSeparator()
        if not item:
            menu.addAction(MENU_TEXT['library_import_projects'], self.import_project_library_archive)
            menu.addAction(MENU_TEXT['library_import_timeline_json'], self.import_ltx)
            return menu
        anchor = self.project_list.currentItem()
        if not item.isSelected():
            self.project_list.setCurrentItem(item)
            anchor = item
        else:
            self.project_list.setCurrentItem(item, QItemSelectionModel.SelectionFlag.NoUpdate)
        meta = item.data(Qt.ItemDataRole.UserRole) or {}
        take_action = None
        selected_projects = self.selected_projects_in_order()
        if meta.get('kind') == 'project':
            anchor_key = self.project_entry_key(anchor.data(Qt.ItemDataRole.UserRole) or {}) if anchor else ''
            collection = self.current_collection
            take_action = menu.addAction(MENU_TEXT['library_combine_as_shot_take'])
            take_action.setProperty("directorKey", "take")
            take_action.setShortcut(self.library_surface.shot_take_action.shortcut())
            take_action.setToolTip(self.library_surface.shot_take_action.toolTip())
            take_action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            take_action.setShortcutVisibleInContextMenu(True)
            take_action.setEnabled(len(selected_projects) >= 2)

            def combine_selection():
                if collection == self.current_collection:
                    self.combine_as_shot_take(anchor_key, members=selected_projects)

            take_action.triggered.connect(combine_selection)
            merge = menu.addAction(MENU_TEXT['library_merge_versions'])
            merge.setEnabled(len(selected_projects)>=2)
            merge.triggered.connect(lambda checked=False: self.check_project_cleanup(
                [str(project['id']) for project in selected_projects]))
        if self.current_collection:
            group_action = menu.addAction(MENU_TEXT['library_group_selected_projects'], self.group_selected_projects)
            group_action.setEnabled(len(selected_projects) >= 2)
        if take_action is not None or self.current_collection:
            menu.addSeparator()
        menu.addAction(self.library_surface.rename_action)
        from .panel_design import dot_icon
        is_collection = meta.get("kind") == "collection"
        members = meta.get("members", []) if is_collection else [meta]
        state_menu = menu.addMenu(MENU_TEXT['library_group_status'] if is_collection else MENU_TEXT['library_status'])
        status_group = QActionGroup(state_menu)
        status_group.setExclusive(True)
        clear = state_menu.addAction(MENU_TEXT['library_no_status'])
        clear.setCheckable(True)
        status_group.addAction(clear)
        clear.setChecked(all(not member.get("status") for member in members))
        clear.triggered.connect(lambda: self.set_selected_project_status(""))
        for tag in self.project_status_tags():
            action = state_menu.addAction(dot_icon(tag['color']),tag["name"])
            action.setIconVisibleInMenu(True)
            action.setCheckable(True)
            status_group.addAction(action)
            action.setChecked(bool(members) and all(str(member.get("status", "")).casefold() == tag["name"].casefold() for member in members))
            action.triggered.connect(lambda checked=False, name=tag["name"]: self.set_selected_project_status(name))

        other_definitions = self.project_other_tags()
        if other_definitions:
            labels_menu = menu.addMenu(MENU_TEXT['library_group_tags'] if is_collection else MENU_TEXT['library_tags'])
            for tag in other_definitions:
                action = labels_menu.addAction(tag["name"])
                action.setCheckable(True)
                action.setChecked(bool(members) and all(tag["name"].casefold() in {str(value).casefold() for value in member.get("tags", [])} for member in members))
                action.triggered.connect(lambda checked, name=tag["name"]: self.set_selected_project_label(name, checked))

        menu.addSeparator()
        all_archived = bool(members) and all(member.get("archived") for member in members)
        archive = menu.addAction(
            MENU_TEXT['library_restore_entire_group'] if is_collection and all_archived else
            MENU_TEXT['library_archive_entire_group'] if is_collection else
            MENU_TEXT['library_restore_from_archive'] if all_archived else MENU_TEXT['library_archive_project']
        )
        archive.triggered.connect(self.toggle_archive_selected)
        menu.addSeparator()
        if not is_collection:
            menu.addAction(MENU_TEXT['library_open_project'], self.open_library_project)
            menu.addAction(MENU_TEXT['library_duplicate_project'], self.duplicate_library_project)
            menu.addAction(MENU_TEXT['library_edit_project_details'], self.edit_library_project)
        menu.addAction(MENU_TEXT['library_export_collection'] if is_collection else MENU_TEXT['library_export_project'],
                       lambda: self.export_project_library_archive(meta))
        if not is_collection and len(selected_projects) > 1:
            menu.addAction(MENU_TEXT['library_export_selected_projects'], lambda: self.export_project_library_archive({
                "kind": "selection", "name": "Selected Projects", "members": selected_projects,
            }))
        if not is_collection:
            menu.addAction(MENU_TEXT['library_delete_project'], self.delete_library_project)
        return menu

    def export_project_library_archive(self, meta: dict) -> None:
        is_collection = meta.get("kind") == "collection"
        is_bundle = is_collection or meta.get("kind") == "selection"
        records = meta["members"] if is_bundle else [meta]
        suffix = ".tar" if is_bundle else ".LTXD"
        directory = self.export_directory("" if is_bundle else str(meta.get("downloadDirectory") or ""))
        try:
            target = self.next_export_path(str(meta["name"]) + suffix, directory=directory)
        except OSError as error:
            QMessageBox.critical(self, "Export failed", str(error))
            return
        collection = meta["collection"] if is_collection else ""
        orders = {}
        if is_collection:
            paths = {collection}
            for record in records:
                parts = record["collection"][len(collection):].split(COLLECTION_SEPARATOR)[1:]
                for depth in range(1, len(parts) + 1):
                    paths.add(COLLECTION_SEPARATOR.join([collection, *parts[:depth]]))
            for path in sorted(paths):
                order = self.custom_project_order(f"project_custom_order/{path}")
                if order:
                    orders[path] = order
        self.start_disk_job(export_library_archive, (target, records, collection, orders),
                            lambda _result: self.record_export(target),
                            lambda message: self.export_failed(target, message), serialized=True)

    def import_project_library_archive(self) -> None:
        collection = self.current_collection or ""
        projects = "*.LTXD *.ltxd"
        bundles = "*.tar *.TAR *.tar.gz *.TAR.GZ *.tgz *.TGZ"
        filters = f"All Director Imports ({projects} {bundles});;Director Projects ({projects});;Project Bundles ({bundles})"
        paths = choose_files(self, "Import Projects", self.settings.value("last_document_dir", str(Path.home())), filters,
                             multiple=True)
        if not paths:
            return
        sources = [Path(path) for path in paths]
        self.settings.setValue("last_document_dir", str(sources[0].parent))
        self.statusBar().showMessage("Importing projects…")

        def imported(result):
            count, orders, errors = result
            for path, entries in orders.items():
                key = f"project_custom_order/{path}"
                order = list(dict.fromkeys([*self.custom_project_order(key), *entries]))
                self.settings.setValue(key, json.dumps(order))
            if count:
                self.refresh_project_library()
                self.statusBar().showMessage(f"Imported {count} project{'s' if count != 1 else ''}", 5000)
            if errors:
                QMessageBox.warning(self, "Project import errors", "\n".join(errors))

        self.start_disk_job(import_library_archives, (sources, project_library_path(), collection), imported,
                            lambda message: QMessageBox.critical(self, "Import failed", message), serialized=True)

    def selected_projects_in_order(self):
        return [item.data(Qt.ItemDataRole.UserRole) for row in range(self.project_list.count())
                if (item:=self.project_list.item(row)).isSelected() and not item.isHidden()
                and (item.data(Qt.ItemDataRole.UserRole) or {}).get('kind')=='project']

    def combine_as_shot_take(self, anchor_key: str | None = None, *, members: list[dict] | None = None) -> None:
        if members is None:
            members = self.selected_projects_in_order()
        if len(members) < 2:
            return
        member_keys = {self.project_entry_key(member) for member in members}
        if anchor_key is None:
            anchor = self.project_list.currentItem()
            anchor_key = self.project_entry_key(anchor.data(Qt.ItemDataRole.UserRole) or {}) if anchor else ''
        if anchor_key not in member_keys:
            anchor_key = self.project_entry_key(members[-1])
        self._project_open_timer.stop()
        self._pending_project_id = None
        parent = (self.current_collection + COLLECTION_SEPARATOR) if self.current_collection else ""
        used = {str(record.get("collection") or "").removeprefix(parent).split(COLLECTION_SEPARATOR, 1)[0].casefold()
                for record in self.library_records()
                if str(record.get("collection") or "").startswith(parent)}
        name, number = "Shot Take", 2
        while name.casefold() in used:
            name = f"Shot Take ({number})"
            number += 1
        path = parent + name
        take_key = self.project_entry_key({"kind": "collection", "collection": path})
        order = []
        for row in range(self.project_list.count()):
            item = self.project_list.item(row)
            key = self.project_entry_key(item.data(Qt.ItemDataRole.UserRole) or {})
            if key == anchor_key:
                order.append(take_key)
            elif key not in member_keys:
                order.append(key)
        for member in members:
            self.persist_library_metadata({**member, "collection": path})
        self.activate_custom_sort_for_drag()
        self.settings.setValue(self.custom_order_settings_key(), json.dumps(order))
        self.refresh_project_library()
        for row in range(self.project_list.count()):
            item = self.project_list.item(row)
            meta = item.data(Qt.ItemDataRole.UserRole) or {}
            if meta.get("kind") == "collection" and meta.get("collection") == path:
                self.project_list.setCurrentItem(item)
                break
        self.statusBar().showMessage(f"Created {name}", 4000)

    def ordered_collection_projects(self,collection=None):
        collection=self.current_collection if collection is None else collection
        records=[r for r in self.library_records() if r.get('collection','')==(collection or '')]
        mode=self.project_sort.currentData()
        if mode in {'title_asc','title_desc'}:
            return sorted(records,key=lambda r:str(r.get('name','')).casefold(),reverse=mode=='title_desc')
        order=json.loads(str(self.settings.value(f'project_custom_order/{collection or "__root__"}','[]')))
        positions={key:index for index,key in enumerate(order)}
        return sorted(records,key=lambda r:(positions.get('project:'+str(r['id']),len(positions)),str(r.get('name','')).casefold()))

    def group_selected_projects(self):
        records=copy.deepcopy(self.selected_projects_in_order())
        if not self.current_collection or len(records)<2:return
        self._project_open_timer.stop();self._pending_project_id=None
        self.cache_current_workspace()
        snapshots={str(r['id']):copy.deepcopy(self.project_sessions[str(r['id'])]['state']) for r in records
                   if self.project_sessions.get(str(r['id']),{}).get('dirty')}
        ident=uuid4().hex
        base='Grouped prompts';names={str(r.get('name','')) for r in self.library_records()}
        name=base;number=2
        while name in names:name=f'{base} ({number})';number+=1
        from .collection_combine import combine_projects
        def ready(meta):
            self.refresh_project_library(meta['id'])
            self.open_library_project(project_id=meta['id'])
        self.start_disk_job(combine_projects,(records,project_library_path(),ident,name,snapshots),ready,
                            lambda error:QMessageBox.warning(self,'Group projects failed',str(error)),serialized=True)

    def open_combined_source(self):
        row=self.shot_sequence_panel.shots.currentRow()
        if not 0<=row<len(self.segments):return
        ident=self.segments[row].source_project_id
        source=next((record for record in self.combined_sources if record.get('shotId')==self.segments[row].id),None) or next((record for record in self.combined_sources if record['id']==ident),None)
        if source and Path(source.get('projectPath','')).is_file():self.open_project(path=source['projectPath'],display_name=source.get('name'))

    def duplicate_library_project(self) -> None:
        """Make an independently editable copy of the right-clicked project."""
        meta = self.selected_library_project()
        if not meta or meta.get("kind") != "project":
            return
        project_id = str(meta["id"])
        self._project_open_timer.stop()
        self._pending_project_id = None
        self.advance_project_open()
        request = self._open_serial
        if project_id == self.current_project_id and self.project_dirty:
            # The serialized disk pool saves this snapshot before it copies the archive.
            self.save_library_project(automatic=True)
        new_id = uuid4().hex
        collection = self.current_collection
        order_key = self.custom_order_settings_key()
        original_order = self.project_card_order()
        self.statusBar().showMessage(f"Duplicating project in background: {meta.get('name', 'Untitled project')}…")

        def finished(clone: dict) -> None:
            # Keep the current arrangement, including changes made while copying.
            self.activate_custom_project_sort()
            if self.current_collection == collection:
                order = self.project_card_order()
            else:
                order = self.custom_project_order(order_key)
                order.extend(key for key in original_order if key not in order)
            self.insert_project_in_order(new_id, project_id, order_key, order)
            if request == self._open_serial and not self._pending_project_id and not self._close_after_jobs:
                self.open_library_project(project_id=new_id, reveal=True)
            else:
                self.refresh_project_library()
                self.statusBar().showMessage(f"Project duplicated: {clone['name']}")

        def failed(message: str) -> None:
            QMessageBox.critical(self, "Project duplication failed", message)

        self.start_disk_job(
            _duplicate_library_project_files,
            (copy.deepcopy(meta), project_library_path(), new_id),
            finished, failed, serialized=True
        )

    def sync_library_folder(self, key, ready=None):
        from .library_folders import sync
        root = project_library_path()
        if any(j.project_id == key and j.state not in ('Complete','Failed','Cancelled')
               for j in self.render_queue.jobs):
            waiting = self.__dict__.setdefault('_deferred_folders',set())
            if key not in waiting:
                waiting.add(key)
                def retry():
                    waiting.discard(key)
                    if not getattr(self,'_close_after_jobs',False):
                        self.sync_library_folder(key)
                QTimer.singleShot(5000,self,retry)
            if ready:
                ready()
            return
        def finished(change):
            if change:
                from .group_storage import remap_live
                remap_live(self,change[0],{},change[1])
                self.refresh_project_library(self.current_project_id)
            if ready:
                ready()
        def failed(message):
            self.statusBar().showMessage('Project folder sync failed · '+message,20000)
            if ready:
                ready()
        self.start_disk_job(sync,(root,key),finished,failed,serialized=True,
                            activity=('Projects','Check project folder'))

    def persist_library_metadata(self, meta: dict) -> None:
        clean = {key: value for key, value in meta.items() if key not in {"kind", "members"}}
        path=storage_paths.metadata(project_library_path(), clean['id'])
        if path.name=='Project.meta.json':
            clean['projectPath']=str(path.with_name('Project.LTXD'))
        try:previous=json.loads(path.read_text(encoding='utf-8'))
        except (OSError,ValueError):previous={}
        if previous and previous.get('name')!=clean.get('name') and int(clean.get('nameRevision') or 0)<=int(previous.get('nameRevision') or 0):
            clean.update(nameOrigin='manual',nameRevision=int(previous.get('nameRevision') or 0)+1)
            meta.update(nameOrigin=clean['nameOrigin'],nameRevision=clean['nameRevision'])
        normalize_project_labels(clean)
        root = project_library_path()
        if previous.get('mergedInto'):
            return
        (storage_paths.metadata(root, clean['id'])).write_text(json.dumps(clean, indent=2), encoding="utf-8")
        self.start_disk_job(_persist_library_archive, (copy.deepcopy(clean), storage_paths.metadata(root, clean['id'])),
                            lambda _result: self.sync_library_folder(str(clean['id'])),
                            lambda message: QMessageBox.warning(self, "Project metadata save failed", message), serialized=True)
        if getattr(self, "project_properties_panel", None) and str(clean["id"]) == self.current_project_id:
            self.project_properties_panel.set_project(clean)

    def selected_project_members(self) -> tuple[dict | None, list[dict]]:
        meta = self.selected_library_project()
        return meta, (meta.get("members", []) if meta and meta.get("kind") == "collection" else [meta] if meta else [])

    def set_selected_project_status(self, name: str) -> None:
        meta, members = self.selected_project_members()
        if not meta:
            return
        for member in members:
            member["status"] = name
            member["tag"] = name
            member.pop('color',None)
            self.persist_library_metadata(member)
        self.refresh_project_library(str(meta.get("id", "")) or None)
        subject = f"group {meta.get('name', 'Collection')} ({len(members)} projects)" if meta.get("kind") == "collection" else f"project {meta.get('name', 'Untitled project')}"
        self.statusBar().showMessage(f"Status set to {name or 'No status'} for {subject}")

    def set_selected_project_label(self, name: str, enabled: bool) -> None:
        meta, members = self.selected_project_members()
        if not meta:
            return
        for member in members:
            labels = [str(value) for value in member.get("tags", []) if str(value).casefold() != name.casefold()]
            if enabled:
                labels.append(name)
            member["tags"] = labels
            self.persist_library_metadata(member)
        self.refresh_project_library(str(meta.get("id", "")) or None)
        self.statusBar().showMessage(f"Tag {'added to' if enabled else 'removed from'} {len(members)} project{'s' if len(members) != 1 else ''}: {name}")

    def toggle_archive_selected(self) -> None:
        meta, members = self.selected_project_members()
        if not meta:
            return
        archived = not (bool(members) and all(member.get("archived") for member in members))
        for member in members:
            member["archived"] = archived
            self.persist_library_metadata(member)
        self.refresh_project_library(str(meta.get("id", "")) or None)
        action = "Archived" if archived else "Restored"
        subject = f"group: {meta.get('name', 'Collection')} ({len(members)} projects)" if meta.get("kind") == "collection" else f"project: {meta.get('name', 'Untitled project')}"
        self.statusBar().showMessage(f"{action} {subject}")

    def project_is_dirty(self, project_id: str) -> bool:
        if project_id == self.current_project_id:
            return self.project_dirty
        return bool(self.project_sessions.get(project_id, {}).get("dirty"))

    def capture_workspace_state(self) -> dict:
        self.prompt_surface.structured.refresh()
        self.store_render_group()
        return {
            "projectType": self.project_type,
            "workspaceDefinition": copy.deepcopy(self.workspace_definition),
            "shotSequence": dict(self.shot_sequence_settings),
            "downloadDirectory": self.download_directory,
            "minimaxDrafts": {key: dict(value) for key, value in self.minimax_drafts.items()},
            "segments": self.segments,
            "videoRenderCache": self.video_render_cache,
            "combinedSources": copy.deepcopy(self.combined_sources),
            "videoExtensions": self.video_extensions,
            "renderGroupOptions": copy.deepcopy(self.render_group_options),
            "activeRenderGroup": self._active_render_group,
            "projectNarrative": self.narrative_panel.settings(),
            "renderDestination": self.network_render.destination_name,
            "groupedSequence": self.grouped_sequence.record() if hasattr(self,'grouped_sequence') else {},
            "conditioningAudio": {'modes': self.audio_panel.track_modes.copy(), 'enabled': self.audio_panel.enabled.isChecked(), 'clips': self.audio_panel.records()},
            "promptTemplateStates": copy.deepcopy(self.prompt_template_states),
            "globalPrompt": self.global_prompt.toPlainText(),
            "directorIntent": self.intent.toPlainText(),
            "requestedLength": self.requested_length.value(),
            "speakerLanguage": self.speaker_language.currentText(),
            "speakerAccent": self.speaker_accent.currentText(),
            "sfx": self.sfx.isChecked(),
            "spokenDialog": self.spoken_dialog.isChecked(),
            "hdr": self.hdr.isChecked(),
            "reduceMusic": self.reduce_music.isChecked(),
            "outputWidth": self.output_width.value(),
            "outputHeight": self.output_height.value(),
            "timelineScale": self.pixels_per_second,
            "timelineAutoFit": self.timeline_fit_mode,
            "timelineHeight": self.timeline_height,
            "minimaxPrompt": self.minimax_prompt_text,
            "minimaxRefinementInstructions": self.minimax_refinement_instructions,
            "minimaxPromptCacheKey": self.minimax_prompt_cache_key,
            "minimaxPromptUpdatedAt": self.minimax_prompt_updated_at,
            "minimaxPromptMode": self.minimax_prompt_mode,
            "minimaxReferenceImages": reference_slots(self.minimax_reference_images),
        }

    def cache_current_workspace(self) -> None:
        if not self.current_project_id:
            return
        self.project_sessions[self.current_project_id] = {
            "name": self.current_project_name,
            "dirty": self.project_dirty,
            "state": self.capture_workspace_state(),
        }

    def restore_workspace_state(self, state: dict) -> None:
        state = resolve_project_workflows(state, self.workspace_definitions)
        self.reject_segment_prompt_review()
        self.finish_prompt_reviews()
        self.shot_sequence_settings = shot_settings(state.get("shotSequence"))
        self._loading = True
        self.workspace_revision += 1
        self.prompt_template_states = copy.deepcopy(state.get("promptTemplateStates", {}))
        self.segments = state.get("segments", [])
        from .render_cache import render_cache_from
        self.video_render_cache = render_cache_from(state.get('videoRenderCache'))
        self.combined_sources = copy.deepcopy(state.get("combinedSources",[]))
        self.restore_video_extensions(state)
        audio = state.get('conditioningAudio', {})
        self.audio_panel.set_project(audio.get('clips', []), audio.get('enabled', True), audio.get('modes'))
        self.download_directory = str(state.get("downloadDirectory", ""))
        self.global_prompt.setPlainText(str(state.get("globalPrompt", "")))
        self.intent.setPlainText(str(state.get("directorIntent", "")))
        render_prompt_notes(self.intent)
        self.requested_length.setValue(requested_length_value(state.get("requestedLength")))
        self.speaker_language.setCurrentText(str(state.get("speakerLanguage", "(Image/context provided)")))
        self.speaker_accent.setCurrentText(str(state.get("speakerAccent", state.get("speakerNationality", "(Image/context provided)"))))
        self.sfx.setChecked(bool(state.get("sfx")))
        self.spoken_dialog.setChecked(bool(state.get("spokenDialog")))
        self.hdr.setChecked(bool(state.get("hdr")))
        self.reduce_music.setChecked(bool(state.get("reduceMusic")))
        self.output_width.setValue(int(state.get("outputWidth", 1280)))
        self.output_height.setValue(int(state.get("outputHeight", 704)))
        self.timeline_height = max(122, min(430, int(state.get("timelineHeight", 122))))
        self.minimax_prompt_text = str(state.get("minimaxPrompt", ""))
        self.minimax_refinement_instructions = str(state.get("minimaxRefinementInstructions", ""))
        self.minimax_prompt_cache_key = str(state.get("minimaxPromptCacheKey", ""))
        self.minimax_prompt_updated_at = str(state.get("minimaxPromptUpdatedAt", ""))
        self.minimax_prompt_mode = "references" if state.get("minimaxPromptMode") == "references" else "frames"
        self.minimax_reference_images = reference_slots(state.get("minimaxReferenceImages"))
        self.restore_project_type(state.get("projectType"), state.get("minimaxDrafts"))
        self.timeline_height_handle.current_height = self.timeline_height
        self.set_timeline_height(self.timeline_height)
        auto_fit = bool(state.get("timelineAutoFit", False))
        scale = max(1, min(160, int(state.get("timelineScale", 65))))
        self.timeline_scale.blockSignals(True)
        self.timeline_scale.setValue(0 if auto_fit else scale)
        self.timeline_scale.blockSignals(False)
        self.pixels_per_second = scale
        self.timeline_fit_mode = auto_fit
        self.ruler.set_scale(scale)
        self._loading = False
        self._timeline_signature = tuple((item.id, item.duration, item.prompt, item.kind, item.role, item.name) for item in self.segments)
        self.sync_minimax_panel()
        self.refresh_timeline()
        if auto_fit:
            self.apply_timeline_fit()
        self.queue_project_panel_width_restore()

    def leave_collection(self) -> None:
        parent = (self.current_collection or "").rpartition(COLLECTION_SEPARATOR)[0] or None
        if hasattr(self, 'library_surface'):
            self.library_surface.navigate(parent)
            return
        self.current_collection = parent
        self.refresh_project_library(preserve_scroll=False)

    def save_library_project(self, automatic: bool = False, source_filename: str | None = None, *, quiet: bool = False, backup_title=None, parent=None, done=None, restored_group=None) -> None:
        if not self.has_project_content and not self.current_project_id:
            if not automatic:
                QMessageBox.information(self, "Nothing to save", "Write a prompt or add an image, video or text segment first.")
            return
        root = project_library_path()
        meta = None
        if self.current_project_id:
            meta_path = storage_paths.metadata(root, self.current_project_id)
            if meta_path.exists():
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    normalize_project_labels(meta)
                except (OSError, ValueError):
                    meta = None
        if not meta:
            project_id = self.current_project_id or uuid4().hex
            if automatic:
                intent = " ".join(self.intent.toPlainText().split())
                source_name = Path(self.segments[0].name).stem if self.segments else "Sequence"
                suggested = Path(source_filename).stem.strip() if source_filename else (re.split(r"[.!?]", intent, maxsplit=1)[0].strip() if intent else source_name)
                suggested = suggested[:52].rstrip(" -—,:;") or "Magic Build"
                existing_names = {str(record.get("name", "")).casefold() for record in self.library_records()}
                name = suggested
                suffix = 2
                while name.casefold() in existing_names:
                    name = f"{suggested} ({suffix})"
                    suffix += 1
                meta = {
                    "id": project_id,
                    "name": name,
                    "description": f"Imported from {Path(source_filename).name}." if source_filename else (intent or f"Magic Build sequence generated from {source_name}."),
                    "collection": self.current_collection or "",
                    "projectPath": str(storage_paths.archive(root, project_id)),
                    "status": "", "tags": [], "tag": "", "archived": False, "notes": [],
                }
            else:
                collections = [str(record.get("collection")) for record in self.library_records() if record.get("collection")]
                dialog = ProjectDetailsDialog(self.intent.toPlainText(), self, collection=self.current_collection or "", collections=collections, download_directory=self.download_directory)
                if not dialog.exec():
                    return
                self.download_directory = dialog.download_folder.text().strip()
                meta = {
                    "id": project_id,
                    "name": dialog.name.text().strip(),
                    "description": dialog.description.toPlainText().strip(),
                    "collection": dialog.collection_name(),
                    "projectPath": str(storage_paths.archive(root, project_id)),
                    "status": "", "tags": [], "tag": "", "archived": False, "notes": dialog.notes_value(),
                }
            self.current_project_id = project_id
            self.current_project_name = meta["name"]
            if "downloadDirectory" in meta:
                self.download_directory = str(meta["downloadDirectory"])
            self.update_window_title()
        meta["downloadDirectory"] = self.download_directory
        meta["savedAt"] = datetime.now(timezone.utc).isoformat()
        meta["projectType"] = self.project_type
        meta["duration"] = (shot_layout(self.segments,self.shot_sequence_settings)[1]/FPS
                            if self.workspace_engine == "shot_sequence" else self.total_duration())
        meta["segmentCount"] = len(self.segments)
        if not meta.get("thumbnailSource"):
            visual = next((segment for segment in self.segments if segment.kind != "text" and segment.preview_path), None)
            meta["thumbnailData"] = data_url(visual.preview_path, max_edge=360, quality=84) if visual else ""
        payload = self.project_payload(include_media=False)
        normalize_project_labels(meta)
        if restored_group is not None:
            restored = payload["renderGroupOptions"][str(restored_group)]
            meta.setdefault("groupAttachments", {})[str(restored_group)] = {
                "clip": copy.deepcopy(restored.get("clip") or {}),
                "revision": restored["attachmentRevision"],
            }
        payload["library"] = {key: meta.get(key, "") for key in ("id", "name", "description", "collection", "savedAt", "status", "color", "tags", "tag", "archived", "notes", "previewVideoPath", "previewVideoName", "projectFiles", "workflowFiles", "downloadDirectory", "nameOrigin", "nameRevision")}
        self.queue_project_snapshot(meta,payload,self.capture_workspace_state(),quiet=quiet, title=backup_title, parent=parent, done=done)

    def queue_project_snapshot(self,meta,payload,workspace,*,done=None,quiet=False,title=None,parent=None):
        root=project_library_path()
        payload=copy.deepcopy(payload);meta=copy.deepcopy(meta)
        groups = {str(s.render_group) for s in workspace.get('segments', [])}
        if 'groupAttachments' in meta:
            meta['groupAttachments'] = {key: entry for key, entry in meta['groupAttachments'].items()
                                        if key in groups and not payload.get('renderGroupOptions', {}).get(key, {}).get('projectLink')}
        meta['videoRenderCache'] = copy.deepcopy(payload.get('videoRenderCache', {}))
        payload['library']=copy.deepcopy(meta)
        project_id = str(meta["id"])
        save_id = uuid4().hex
        self._latest_save_id[project_id] = save_id
        edit_serial = self._edit_serial
        snapshot = copy.deepcopy(workspace.get("segments",[]))
        workspace = copy.deepcopy(workspace)
        self.statusBar().showMessage(f"Saving project in background: {meta['name']}…")

        defer = any(j.project_id==project_id and j.state not in ('Complete','Failed','Cancelled')
                    for j in self.render_queue.jobs)

        def saved(paths):
            if defer:
                self.sync_library_folder(project_id)
            paths = {} if paths is None else paths
            def relocate_workspace():
                if getattr(paths,'relocation',None):
                    from .group_storage import remap_live
                    remap_live(self,paths.relocation[0],{},paths.relocation[1])
            if self._latest_save_id.get(project_id) != save_id:
                relocate_workspace()
                if done:done(True,meta["name"])
                return
            if self.current_project_id == project_id and self._edit_serial == edit_serial and self.current_project_name == meta["name"] and self.capture_workspace_state() == workspace:
                self.project_dirty = False
                _remap_media_paths(workspace, paths)
                self.project_sessions[project_id] = {"name": meta["name"], "dirty": False, "state": workspace}
            elif self.current_project_id != project_id:
                session = self.project_sessions.get(project_id)
                if session and session.get("state") == workspace:
                    session["dirty"] = False
                    _remap_media_paths(session['state'], paths)
            if self.current_project_id == project_id and paths:
                _remap_media_paths(self.segments, paths)
                _remap_media_paths(self.render_group_options, paths)
                _remap_media_paths(self.grouped_sequence.data, paths)
                _remap_media_paths(self.video_render_cache, paths)
                current_references = copy.deepcopy(self.minimax_reference_images)
                _remap_media_paths(self.minimax_reference_images, paths)
                _remap_media_paths(self.minimax_drafts, paths)
                if current_references != self.minimax_reference_images:
                    self.minimax_panel.refresh_references()
            relocate_workspace()
            if getattr(paths,'moves',None):
                from .group_storage import remap_live
                remap_live(self,paths.folder,paths.moves)
            self.refresh_project_library(self.current_project_id)
            if self.current_project_id == project_id:
                self.update_project_preview()
                self.settings.setValue("last_project_id", project_id)
                self.queue_settings_sync()
            self.statusBar().showMessage(f"Project saved to library: {meta['name']}")
            if done:done(True,meta["name"])

        def failed(message):
            self._close_after_jobs = False
            self._close_saves_queued = False
            if self._closing_progress:
                self._closing_progress.close()
                self._closing_progress = None
                self.show()
            if self.current_project_id==project_id:self.project_dirty=True
            elif project_id in self.project_sessions:self.project_sessions[project_id]["dirty"]=True
            if quiet:self.statusBar().showMessage("Project save failed: "+str(message),15000)
            else:QMessageBox.critical(self, "Save failed", message)
            if done:done(False,str(message))

        self.start_disk_job(_write_library_archive,
                            (str(meta["projectPath"]), payload, snapshot, storage_paths.metadata(root, project_id), copy.deepcopy(meta), title, parent, root, defer),
                            saved, failed, serialized=True)

    def save_all_projects(self):
        if getattr(self,'_save_all_pending',False):return
        if not self.current_project_id:
            if not self.has_project_content:return
            self.initialize_empty_library_project(None)
        self.cache_current_workspace()
        from .project_saves import payload_from_state
        snapshots=[(ident,copy.deepcopy(session)) for ident,session in self.project_sessions.items()
                   if session.get('dirty') and session.get('state')]
        if not snapshots:
            self.statusBar().showMessage('All projects are saved.',5000);return
        self._save_all_pending=len(snapshots);self._save_all_errors=[]
        def done(success,message):
            if not success:self._save_all_errors.append(message)
            self._save_all_pending-=1
            if not self._save_all_pending:
                self.statusBar().showMessage('Save All finished'+(': '+ '; '.join(self._save_all_errors) if self._save_all_errors else ''),12000)
        for ident,session in snapshots:
            try:
                path=storage_paths.metadata(project_library_path(), ident)
                meta=(json.loads(path.read_text(encoding='utf-8')) if path.is_file() else
                      dict(id=ident,name=session['name'],nameOrigin='placeholder' if session['name'].startswith('Untitled') else 'manual',
                           projectPath=str(storage_paths.archive(project_library_path(), ident)),description='',collection=self.current_collection or ''))
                state=session['state'];meta.update(name=session['name'],savedAt=datetime.now(timezone.utc).isoformat(),
                    projectType=state.get('projectType'),segmentCount=len(state.get('segments',[])),
                    duration=sum(item.duration for item in state.get('segments',[])))
                self.queue_project_snapshot(meta,payload_from_state(state),state,done=done,quiet=True)
            except (OSError,ValueError) as error:done(False,str(error))

    def open_library_project(self, checked: bool = False, project_id: str | None = None, *,
                             reveal: bool = False, on_open=None) -> None:
        self._project_open_timer.stop()
        self._pending_project_id = None
        meta = self.selected_library_project()
        if project_id and (not meta or str(meta.get('id')) != project_id):
            path = storage_paths.metadata(project_library_path(), project_id)
            try:
                meta = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                return
        if not meta:
            return
        if meta.get('mergedInto'):
            self.open_library_project(project_id=meta['mergedInto'],reveal=reveal,on_open=on_open)
            return
        if meta.get("kind") == "collection":
            self.advance_project_open()
            if hasattr(self, 'library_surface'):
                self.library_surface.navigate(str(meta.get('collection', meta['name'])))
                return
            self.current_collection = str(meta.get("collection", meta["name"]))
            self.project_search.clear()
            self.refresh_project_library(preserve_scroll=False)
            return
        project_id = str(meta["id"])
        if project_id == self.current_project_id:
            self.advance_project_open()
            self.sync_library_folder(project_id)
            return
        self.advance_project_open()
        request = self._open_serial

        def apply_project(payload=None, loaded=None, audio_clips=None):
            if request != self._open_serial:
                return
            try:
                self.stage_current_workspace()
                self.cache_current_workspace()
                session = self.project_sessions.get(project_id)
                if payload is None and session and session.get("state"):
                    self.restore_workspace_state(session["state"])
                    dirty = bool(session.get("dirty"))
                else:
                    self.load_project_payload(payload, loaded, audio_clips)
                    preview = payload.get('library', {}).get('previewVideoPath')
                    if preview and meta.get('previewVideoPath') and preview != meta['previewVideoPath']:
                        meta['previewVideoPath'] = preview
                        self.persist_library_metadata(meta)
                    dirty = False
                self.download_directory = str(meta.get("downloadDirectory", self.download_directory))
                self.current_project_id = project_id
                self.current_project_name = str(meta["name"])
                self.network_render.restore_destination(self.network_render.destination_name, project_id)
                self.refresh_group_status_colors()
                self.render_queue_panel.refresh()
                self.prompt_surface.clear_refinement_feedback()
                self.project_dirty = dirty
                self.project_sessions[project_id] = {
                    "name": self.current_project_name,
                    "dirty": dirty,
                    "state": self.capture_workspace_state(),
                }
                self.update_window_title()
                if reveal:
                    collection = str(meta.get("collection") or "") or None
                    if self.current_collection != collection:
                        self.library_surface.navigate(collection)
                selected = self.selected_library_project() or {}
                if reveal or selected.get('id') != project_id:
                    self.refresh_project_library(project_id, reveal=reveal)
                else:
                    self.project_list.viewport().update()
                self.update_project_preview()
                self.settings.setValue("last_project_id", project_id)
                self.queue_settings_sync()
                self.project_history.reset()
                self.sync_segment_ai_banner()
                self.restore_segment_proposal()
                self.prompt_surface.structured.schedule()
                self.statusBar().showMessage(f"Project opened: {meta['name']}")
                if on_open:
                    on_open()
            except Exception as error:
                self._loading = False
                QMessageBox.critical(self, "Project open failed", str(error))

        def open_synced():
            if request != self._open_serial:
                return
            session = self.project_sessions.get(project_id)
            if session and session.get("state"):
                self.reveal_project(apply_project)
                return
            root = project_library_path()
            path = storage_paths.archive(root,project_id)
            self.open_with_timeline(str(path) if path.is_file() else meta["projectPath"],
                                    storage_paths.assets(root, project_id), apply_project,
                                    lambda message: QMessageBox.critical(self, "Project open failed", message))
        self.statusBar().showMessage(f"Opening project in background: {meta['name']}…")
        self.sync_library_folder(project_id,open_synced)

    def delete_library_project(self) -> None:
        meta = self.selected_library_project()
        if not meta:
            return
        if meta.get("kind") == "collection":
            QMessageBox.information(self, "Collection contains projects", "Open the collection and move or delete its projects individually.")
            return
        answer = QMessageBox.question(
            self,
            "Delete project",
            f"Delete ‘{meta.get('name', 'this project')}’ from the local project library?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        project_path = Path(meta.get("projectPath", ""))
        meta_path = storage_paths.metadata(project_library_path(), meta.get('id'))
        if self.current_project_id == meta.get("id"):
            self.project_preview_panel.player.stop()
            self.project_preview_panel.player.setSource(QUrl())
        attached_paths = [Path(str(meta.get("previewVideoPath", "")))]
        attached_paths.extend(Path(str(value.get("path", ""))) for value in meta.get("projectFiles", meta.get("workflowFiles", [])) if isinstance(value, dict))
        for attached in attached_paths:
            if attached.is_file() and attached.parent in {project_library_path() / "previews", storage_paths.assets(project_library_path(), meta["id"]) / "Project Files", project_library_path() / "workflows"}:
                attached.unlink()
        if project_path.is_file():
            project_path.unlink()
        if meta_path.is_file():
            meta_path.unlink()
        self.project_sessions.pop(str(meta.get("id", "")), None)
        if self.current_project_id == meta.get("id"):
            self.current_project_id = None
            self.project_dirty = True
            self.update_project_preview()
        self.refresh_project_library()
        self.statusBar().showMessage(f"Project deleted: {meta.get('name', 'Untitled project')}")

    def restore_last_project(self) -> None:
        """Open the saved library project that was active at the previous shutdown."""
        project_id = str(self.settings.value("last_project_id", "") or "")
        if not project_id:
            return
        if not (storage_paths.metadata(project_library_path(), project_id)).is_file():
            self.settings.remove("last_project_id")
            return
        self.open_library_project(project_id=project_id, reveal=True)

    def edit_library_project(self) -> None:
        meta = self.selected_library_project()
        if not meta or meta.get("kind") != "project":
            return
        collections = [str(record.get("collection")) for record in self.library_records() if record.get("collection")]
        try:
            thumbnail_options = project_thumbnail_data(meta["projectPath"])
        except (OSError, ValueError, TypeError):
            thumbnail_options = []
        dialog = ProjectDetailsDialog(
            str(meta.get("description", "")), self, name=str(meta.get("name", "")),
            collection=str(meta.get("collection", "")), collections=collections,
            thumbnail_options=thumbnail_options, thumbnail_data=str(meta.get("thumbnailData", "")),
            thumbnail_source=str(meta.get("thumbnailSource", "")),
            notes=meta.get("notes", []),
            download_directory=self.download_directory if meta["id"] == self.current_project_id else str(meta.get("downloadDirectory", "")),
        )
        if not dialog.exec():
            return
        thumbnail_source, thumbnail_data = dialog.selected_thumbnail()
        meta.update({
            "nameOrigin":"manual", "nameRevision":int(meta.get("nameRevision") or 0)+1,
            "name": dialog.name.text().strip(),
            "description": dialog.description.toPlainText().strip(),
            "collection": dialog.collection_name(),
            "thumbnailSource": thumbnail_source,
            "thumbnailData": thumbnail_data,
            "notes": dialog.notes_value(),
            "downloadDirectory": dialog.download_folder.text().strip(),
            "savedAt": datetime.now(timezone.utc).isoformat(),
        })
        self.persist_library_metadata(meta)
        if self.current_project_id == meta["id"]:
            self.current_project_name = meta["name"]
            if "downloadDirectory" in meta:
                self.download_directory = str(meta["downloadDirectory"])
            self.update_window_title()
            self.update_project_preview()
        if str(meta["id"]) in self.project_sessions:
            self.project_sessions[str(meta["id"])]["name"] = meta["name"]
        self.refresh_project_library(meta["id"])
        self.statusBar().showMessage(f"Project details updated: {meta['name']}")

    def update_window_title(self) -> None:
        self.setWindowTitle(application_window_title(self.current_project_name))
        self.project_list.viewport().update()
        self.sync_minimax_panel()
        self.update_render_controls()

    def queue_closing_projects(self) -> None:
        """Save every dirty workspace only after the user requests app close."""
        self.save_all_projects()
        self._close_saves_queued = True

    def update_closing_progress(self) -> None:
        if self._closing_progress:
            if self._close_after_jobs:
                self._closing_progress.refresh()
            else:
                # A failed disk operation cancelled the close request.
                self._closing_progress.close()
                self._closing_progress = None
                self._close_saves_queued = False
                self.show()

    def show_closing_progress(self) -> None:
        if not self.isVisible() or self._closing_progress:
            return
        from .task_activity import ClosingProgress
        dialog = self._closing_progress = ClosingProgress(self)
        dialog.show()
        self.hide()
        dialog.raise_()

    def closeEvent(self, event) -> None:
        self.advance_project_open()
        if hasattr(self,"queue_store"):self.queue_store.freeze()
        self.audio_panel.transport.pause()
        if hasattr(self, 'prompt_surface'):self.prompt_surface.structured.cancel_definition_generation()
        for panel in getattr(self, 'audio_generation_panels', {}).values():
            panel.dispose()
        if hasattr(self,'timeline_preview'):self.timeline_preview.cancel()
        if hasattr(self,'network_render'):self.network_render.close()
        if hasattr(self,'cast_preview'):self.cast_preview.close()
        if hasattr(self,'render_queue'):self.render_queue.shutdown()
        self.reject_segment_prompt_review()
        if hasattr(self, "shot_sequence_panel"):
            self.shot_sequence_panel.deactivate()
        if not self._close_saves_queued:
            needs_save = self.project_dirty or any(session.get("dirty") for session in self.project_sessions.values())
            self.queue_closing_projects()
            self.update_closing_progress()
        if getattr(self, "_local_video_busy", False): self._local_video_cancel.set()
        if hasattr(self, "_local_artwork_cancel"): self.cancel_local_artwork()
        if hasattr(self, "effects_panel"): self.effects_panel.dispose()
        if self._pending_disk_jobs:
            if getattr(self,'_organizing_projects',False):
                self._pause_organization.set()
            self._close_after_jobs = True
            self.statusBar().showMessage("Finishing background tasks before closing…")
            self.show_closing_progress()
            event.ignore()
            return
        if self._closing_progress:
            self._closing_progress.close()
            self._closing_progress = None
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        if hasattr(self, "effects_panel"):
            self.effects_panel.stop_preview()
        if hasattr(self, "project_preview_panel"):
            self.project_preview_panel.player.stop()
            if self.project_preview_panel.fullscreen_window.isVisible():
                self.project_preview_panel.fullscreen_window.reject()
        if hasattr(self, "project_dock"):
            self.settings.setValue("project_panel_width", self.project_panel_width)
            self.settings.setValue("project_panel_height", self.project_panel_height)
        if self.current_project_id:
            self.settings.setValue("last_project_id", self.current_project_id)
        else:
            self.settings.remove("last_project_id")
        if hasattr(self,"panel_rails"):self.panel_rails.save()
        self.save_mode_dock_sizes()
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/state", self.saveState())
        self.settings.sync()
        super().closeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "magic_overlay") and self.magic_overlay.isVisible():
            self.magic_overlay.setGeometry(self.rect())
        if getattr(self, "timeline_fit_mode", False) and hasattr(self, "_timeline_fit_timer"):
            self._timeline_fit_timer.start()
        if hasattr(self,'_viewport_timer'):self._viewport_timer.start()

    def showEvent(self,event) -> None:
        super().showEvent(event)
        self._viewport_timer.start()
        if hasattr(self,"effects_panel"):self.effects_panel.schedule_media_audit(1000)
        handle=self.windowHandle()
        if handle and not getattr(self,'_screen_connected',False):
            handle.screenChanged.connect(lambda *_:self._viewport_timer.start())
            self._screen_connected=True

    def keep_window_on_screen(self) -> None:
        if not self.isVisible():return
        self.fit_internal_panels()
        for dock in self.findChildren(QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if dock.isFloating() and dock.isVisible():
                self.clamp_window_frame(dock)
        if self.isMaximized() or self.isFullScreen():return
        self.clamp_window_frame(self)

    @staticmethod
    def clamp_window_frame(window):
        screen = window.screen() or QApplication.primaryScreen()
        if not screen:
            return
        available=screen.availableGeometry();frame=window.frameGeometry()
        border_x=max(0,frame.width()-window.width());border_y=max(0,frame.height()-window.height())
        width=min(window.width(),max(1,available.width()-border_x))
        height=min(window.height(),max(1,available.height()-border_y))
        if width!=window.width() or height!=window.height():window.resize(width,height)
        frame=window.frameGeometry()
        x=max(available.left(),min(frame.left(),available.right()-frame.width()+1))
        y=max(available.top(),min(frame.top(),available.bottom()-frame.height()+1))
        if x!=frame.left() or y!=frame.top():window.move(window.pos()+QPoint(x-frame.left(),y-frame.top()))

    def eventFilter(self,watched,event):
        if watched is getattr(getattr(self,'timeline',None),'viewport',lambda:None)() and event.type() in (QEvent.Type.Resize,QEvent.Type.Show):
            QTimer.singleShot(0,self.position_extension_boxes)
        targets = getattr(self, "_effect_drop_targets", {})
        if watched in targets:
            kind = event.type()
            if kind == QEvent.Type.DragLeave:
                watched.setStyleSheet("")
            elif kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop) and event.mimeData().hasFormat(EFFECT_MIME):
                try:
                    eid = bytes(event.mimeData().data(EFFECT_MIME)).decode("utf-8")
                except UnicodeDecodeError:
                    eid = ""
                entry = next((e for e in load_effects(self.settings) if e["id"] == eid), None)
                editor = targets[watched]
                row = self.timeline.row(self.timeline.itemAt(event.position().toPoint())) if editor == "timeline" else -1
                if editor == "timeline":
                    allowed = (not self.ai_busy and not self.prompt_only_workspace
                               and self.workspace_engine != "shot_sequence" and 0 <= row < len(self.segments)
                               and bool(self.segments[row].prompt.strip()))
                    editor = "segment"
                elif editor == 'global':
                    allowed = (not self.ai_busy and not self.prompt_only_workspace
                               and self.workspace_engine != 'shot_sequence' and bool(self.segments))
                else:
                    allowed = self.quick_fix_available(editor)
                target_scope = 'segment' if editor == 'global' else editor
                allowed = bool(allowed and entry and entry.get("prompt") and entry.get("target") in (target_scope, "both"))
                if kind == QEvent.Type.Drop:
                    watched.setStyleSheet("")
                    if allowed:
                        part_id = getattr(self, '_effect_part_segments', {}).get(watched)
                        if part_id:
                            part_row = next((i for i, segment in enumerate(self.segments) if segment.id == part_id), -1)
                            if part_row >= 0:
                                self.timeline.setCurrentRow(part_row)
                        if row >= 0: self.timeline.setCurrentRow(row)
                        if editor == 'global':
                            self.prompt_surface.select('global')
                            self.prompt_surface.global_quick_fix({**entry, 'prompt': refinement(entry)})
                        else:
                            self.apply_library_effect(entry, editor)
                else:
                    watched.setStyleSheet("border:2px solid " + ("#56cda3" if allowed else "#d47777") + ";")
                if allowed: event.acceptProposedAction()
                else: event.ignore()
                return True
        if watched is getattr(self,'editor_root',None) and event.type()==QEvent.Type.LayoutRequest:
            self._viewport_timer.start()
        return super().eventFilter(watched,event)

    def fit_internal_panels(self):
        if not hasattr(self,'editor_root') or getattr(self,'_fitting_panels',False):return
        self._fitting_panels=True
        try:
            self.toolbar_brand_action.setVisible(self.width()>=1450)
            anchor = self.centralWidget()
            if anchor is not None and anchor.objectName() == 'dockLayoutAnchor':
                horizontal_docks = any(not dock.isHidden() and not dock.isFloating()
                    and self.dockWidgetArea(dock) in (Qt.DockWidgetArea.TopDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea)
                    for dock in self.findChildren(QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly))
                minimum, maximum = (160, 16777215) if horizontal_docks else (0, 0)
                if anchor.minimumWidth() != minimum or anchor.maximumWidth() != maximum:
                    anchor.setMinimumWidth(minimum); anchor.setMaximumWidth(maximum)
                anchor.setVisible(horizontal_docks)
            self.fit_sequence_options()
            self.editor_root.layout().activate()
            timeline_resized=False
            if not self.timeline_shell.isHidden() and not hasattr(self,'timeline_sections'):
                limit=self.maximum_safe_timeline_height()
                height=min(self.timeline_height,limit)
                if self.timeline.height()!=height:
                    timeline_resized=True
                    self.timeline.setFixedHeight(height)
                    self.add_tile_wrap.setFixedHeight(height)
                    self.update_timeline_layout()
            self.editor_root.layout().activate()
            if self.editor_root.maximumHeight() != 16777215:
                self.editor_root.setMaximumHeight(16777215)
            if timeline_resized:
                self.set_director_intent_expanded(self.settings.value('director_intent_expanded',True,bool),persist=False)
        finally:self._fitting_panels=False

    def fit_sequence_options(self, *_, width=None):
        if not hasattr(self, 'sequence_options_scroll'):
            return
        scroll = self.sequence_options_scroll
        width = max(1, scroll.viewport().width() if width is None else width)
        if hasattr(self, 'prompt_surface'):
            self.prompt_surface.fit_segment_controls(width)
        height = self.sequence_controls.heightForWidth(width)
        if scroll.maximumHeight() != height:
            scroll.setFixedHeight(height)

    def mark_dirty(self, *_args, prompt_edit=False) -> None:
        if not prompt_edit and hasattr(self, 'grouped_sequence'):
            self.grouped_sequence.changed()
        if self._loading:
            return
        if hasattr(self, "prompt_surface"):
            self.prompt_surface.schedule_sync()
        if hasattr(self, "timeline_groups"):
            self.timeline_groups.protect_segments()
        if hasattr(self, "project_history"):
            self.project_history.changed(typing=prompt_edit)
        self._edit_serial += 1
        was_dirty = self.project_dirty
        self.project_dirty = True
        if not prompt_edit:
            self.update_conditioning_guide()
        # Segment edits remain authoritative. Do not occupy writing space with
        # a persistent "Segment changes available" warning or extra button.
        if self.current_project_id:
            session = self.project_sessions.setdefault(self.current_project_id, {"name": self.current_project_name})
            session["dirty"] = True
            if not was_dirty and hasattr(self, "project_list"):
                self.refresh_project_library(self.current_project_id)

    def new_project(self) -> None:
        self.reject_segment_prompt_review()
        self.prompt_surface.clear_refinement_feedback()
        self._project_open_timer.stop()
        self._pending_project_id = None
        self.advance_project_open()
        anchor = self.current_library_metadata()
        self.stage_current_workspace()
        if self.current_project_id:
            self.cache_current_workspace()
        self.download_directory = ""
        self._loading = True
        self.segments = []
        self.audio_panel.set_project([])
        self.current_project_id = None
        self.current_project_name = "Untitled"
        self.workspace_revision += 1
        self.update_project_preview()
        self.narrative_panel.restore({})
        self.intent.clear()
        self.requested_length.setValue(0)
        self.speaker_language.setCurrentText("(Image/context provided)")
        self.speaker_accent.setCurrentText("(Image/context provided)")
        self.segment_prompt.clear()
        self.global_prompt.clear()
        self.minimax_prompt_text = ""
        self.prompt_template_states = {}
        self.minimax_refinement_instructions = ""
        self.minimax_prompt_cache_key = ""
        self.minimax_prompt_updated_at = ""
        self.minimax_prompt_mode = "frames"
        self.minimax_reference_images = [None] * 4
        self.minimax_drafts = {}
        self.video_extensions = 0
        self.video_render_cache = {}
        self.combined_sources = []
        self.render_group_options = {}
        self._active_render_group = 0
        self.shot_sequence_settings = dict(SHOT_DEFAULTS)
        if hasattr(self,'grouped_sequence'):self.grouped_sequence.load({})
        self.project_type = "ltx" if "ltx" in self.workspace_definitions else next(iter(self.workspace_definitions), "")
        self.workspace_revision += 1
        self.apply_project_type_ui()
        self.sfx.setChecked(False)
        self.spoken_dialog.setChecked(False)
        self.hdr.setChecked(False)
        self.reduce_music.setChecked(False)
        self.output_width.setValue(1280)
        self.output_height.setValue(704)
        self._loading = False
        self.project_dirty = False
        self.refresh_timeline()
        self.initialize_empty_library_project(anchor)
        self.project_history.reset()
        self.update_window_title()
        self.statusBar().showMessage("New project ready")

    def initialize_empty_library_project(self, anchor: dict | None) -> None:
        """Give a new, empty workspace a durable library identity immediately."""
        root = project_library_path()
        project_id = uuid4().hex
        names = {str(record.get("name", "")).casefold() for record in self.library_records()}
        name, index = "Untitled project", 2
        while name.casefold() in names:
            name = f"Untitled project ({index})"
            index += 1
        collection = (anchor.get("collection") if anchor else self.current_collection) or None
        meta = {"id": project_id, "name": name, "nameOrigin":"placeholder", "nameRevision":0, "description": "",
                "collection": collection or "", "projectType": self.project_type,
                "projectPath": str(storage_paths.archive(root, project_id)),
                "savedAt": datetime.now(timezone.utc).isoformat(),
                "segmentCount": 0, "duration": 0, "thumbnailData": "",
                "status": "", "tags": [], "archived": False, "notes": []}
        self.current_project_id=project_id
        self.current_project_name=name
        payload = self.project_payload(include_media=False)
        payload["library"] = dict(meta)
        # This writes only an empty manifest and metadata, never media. Later
        # content saves continue through the existing background save worker.
        try:
            _write_library_archive(meta["projectPath"], payload, [], storage_paths.metadata(root, project_id), meta)
        except OSError as error:
            self.current_project_id=None
            self.current_project_name="Untitled"
            QMessageBox.critical(self, "New project failed", str(error))
            return
        self.current_project_id = project_id
        self.current_project_name = name
        self.project_dirty=False
        self.cache_current_workspace()
        if self.current_collection != collection:
            self.library_surface.navigate(collection)
        if anchor:
            self.activate_custom_project_sort()
            self.insert_project_in_order(project_id, str(anchor["id"]), self.custom_order_settings_key(),
                                         self.project_card_order())
        self.refresh_project_library(project_id, reveal=True)
        self.settings.setValue("last_project_id", project_id)
        self.queue_settings_sync()
        self.project_dirty=False
        self.cache_current_workspace()

    def set_timeline_scale(self, value: int) -> None:
        if value == 0:
            self.autofit_timeline()
            return
        self.timeline_fit_mode = False
        self.autofit_tail_extension = 0
        self.pixels_per_second = float(value)
        self.ruler.set_scale(value)
        self.update_timeline_layout()
        self.mark_dirty()

    def preserve_timeline_scale_for_growth(self, target_total: float) -> None:
        """Keep expanded AI/manual segments visibly wider instead of squeezing Auto fit."""
        if target_total > self.total_duration() + .005:
            self.keep_timeline_scale()

    def keep_timeline_scale(self) -> None:
        if not self.timeline_fit_mode:
            return
        self.timeline_fit_mode = False
        scale = max(1, round(self.pixels_per_second))
        self.timeline_scale.blockSignals(True)
        self.timeline_scale.setMaximum(max(self.timeline_scale.maximum(), scale))
        self.timeline_scale.setValue(scale)
        self.timeline_scale.blockSignals(False)
        self.timeline_scale.setToolTip('Timeline scale; Auto fit is available from the button when you want all segments visible')

    def autofit_timeline(self) -> None:
        self.timeline_fit_mode = True
        self.timeline_scale.blockSignals(True)
        self.timeline_scale.setValue(0)
        self.timeline_scale.blockSignals(False)
        self.apply_timeline_fit()
        self.mark_dirty()

    def apply_timeline_fit(self) -> None:
        if not self.timeline_fit_mode:
            return
        total = self.total_duration()
        if total <= 0:
            return
        available = max(1, self.timeline.viewport().width() - 6 - sum(self.extension_chrome()))
        self.pixels_per_second = available / total
        self.ruler.set_scale(self.pixels_per_second)
        self.autofit_tail_extension = 0
        self.update_timeline_layout()
        self.timeline.horizontalScrollBar().setValue(0)

    def timeline_item_widths(self, durations: list[float] | None = None) -> list[int]:
        values = durations
        if durations is None:
            self.ruler.group_starts = {}
            values = (self.grouped_sequence.display_durations(card_starts=self.ruler.group_starts)
                      if hasattr(self, 'grouped_sequence') else [segment.duration for segment in self.segments])
            self.ruler.set_tiles(self.timeline, values)
        chrome=self.extension_chrome() if len(values)==len(self.segments) else [0]*len(values)
        scale = self.pixels_per_second
        if self.timeline_fit_mode:
            available = max(1, self.timeline.viewport().width() - 6 - sum(chrome))
            total = max(sum(values), self.audio_panel.audio_extent if not self.prompt_only_workspace else 0)
            if total > 0:
                scale = available / total
                if durations is None:
                    self.pixels_per_second = scale
                    self.ruler.set_scale(scale)
        widths = []
        end = 0.0
        for duration, gap in zip(values, chrome):
            start = end
            end += duration
            widths.append(max(1, round(end * scale) - round(start * scale)) + gap)
        return widths

    def maximum_safe_timeline_height(self) -> int:
        """Keep timeline growth inside the current desktop-sized client area."""
        if not hasattr(self, "timeline"):
            return 430
        central = self.editor_root
        current = max(1, self.timeline.height())
        other_minimum = max(0, self.editor_root.minimumSizeHint().height() - current)
        if hasattr(getattr(self, 'prompt_surface', None), 'structured'):
            header = self.menuWidget().height() if self.menuWidget() else 90
            available = self.height() - header - self.statusBar().height() - other_minimum - 160
            return max(122, min(430, available))
        available_client_height = central.height()
        screen = self.screen() or QApplication.primaryScreen()
        if screen:
            window_overhead = max(0, self.frameGeometry().height() - central.height())
            desktop_client_height = max(0, screen.availableGeometry().height() - window_overhead)
            available_client_height = min(available_client_height, desktop_client_height)
        reserve=min(100,max(40,round(available_client_height*.14)))
        return max(122, min(430, available_client_height - other_minimum - reserve))

    def set_timeline_height(self, value: int) -> None:
        if hasattr(self,'timeline_sections'):
            self.timeline_height = self.timeline.height()
            return
        value = max(122, min(int(value), 430))
        self.timeline_height = value
        self.timeline_height_handle.current_height = value
        effective=min(value,self.maximum_safe_timeline_height())
        self.timeline.setFixedHeight(effective)
        self.add_tile_wrap.setFixedHeight(effective)
        self.update_timeline_layout()
        self.mark_dirty()

    def restore_timeline_panel_height(self) -> None:
        previous_loading = self._loading
        self._loading = True
        try:
            self.set_timeline_height(self.settings.value("timeline_panel_height", self.timeline_height, int))
        finally:
            self._loading = previous_loading

    def finish_timeline_height_resize(self) -> None:
        self.settings.setValue("timeline_panel_height", self.timeline_height)
        self.queue_settings_sync()
        self.update_timeline_layout()

    def apply_global_prefixes(self) -> None:
        text = self.global_prompt.toPlainText().strip()
        quality = "(4K, HDR, Realistic)"
        if self.hdr.isChecked() and not text.startswith(quality):
            text = f"{quality}\n{text}".strip()
        elif not self.hdr.isChecked() and text.startswith(quality):
            text = text[len(quality):].lstrip("\n ")
        self.global_prompt.setPlainText(text)

    def render_group_limit(self, group=None):
        group = self._active_render_group if group is None else group
        options = self.render_group_options.get(str(group), {})
        clip = options.get('clip') or {}
        if clip.get('path'):
            first = max(0, int(clip.get('trim_start') or 0))
            alignment=options.get('playbackAlignment',{})
            if 'destinationOriginalTrim' in alignment:
                from .timeline_alignment import alignment_sources_current
                groups=list(self.render_groups());index=groups.index(group) if group in groups else 0
                previous=groups[index-1] if index else None
                source=self.render_group_options.get(str(previous),{}).get('clip',{})
                if alignment_sources_current(alignment,source,clip,previous):
                    first=int(alignment['destinationOriginalTrim'])
            count = int(clip.get('media_duration_frames') or 0)
            if count > 0:
                return max(1, count-first) / FPS
            source_duration = float(clip.get('source_duration') or 0)
            if source_duration > 0:
                return max(1/FPS, source_duration-first/FPS)
            if clip.get('duration'):
                return float(clip['duration'])
        definition = self.render_group_definition(group)
        if definition.get('engine', '').startswith('minimax'):
            network = getattr(self, 'network_render', None)
            profile = network.client_profile('video') if network and network.target else load_profile(self.settings)
            from .local_generation import video_limit_frames
            return video_limit_frames(profile)/24
        return sequence_limit(definition)

    @property
    def maximum_sequence_duration(self) -> float | None:
        # Completed-shot editing must never inherit a generation duration budget.
        limit = None if self.workspace_engine == "shot_sequence" else self.render_group_limit()
        if self.video_extensions:
            limits=[self.render_group_limit(group) for group in self.render_groups()]
            return sum(limits) if all(value is not None for value in limits) else None
        return limit

    def available_segment_duration(self, segment: Segment | None) -> float:
        maximum = self.maximum_sequence_duration
        if maximum is None or segment is None:
            return sys.float_info.max
        return max(MIN_DURATION, (self.render_group_limit(segment.render_group) or maximum) - sum(item.duration for item in self.segments if item.id != segment.id and item.render_group==segment.render_group))

    def timeline_count_allowed(self, count: int, *, report: bool = True) -> bool:
        maximum = shot_limit(self.workspace_definition)
        budget=maximum * len(self.render_groups()) if maximum is not None and self.video_extensions else maximum
        allowed = budget is None or count <= max(budget, len(self.segments))
        if not allowed and report:
            self.statusBar().showMessage(
                f"This workspace allows {maximum} shots. Adjust Maximum shots in Settings → Workspaces to add more.", 8000)
        return allowed

    def total_duration(self) -> float:
        return sum(item.duration for item in self.segments)

    def normalize_output_dimensions(self) -> None:
        for field in (self.output_width, self.output_height):
            normalized = max(256, min(4096, round(field.value() / 2) * 2))
            if field.value() != normalized:
                field.setValue(normalized)

    def timeline_media_kinds(self) -> set[str]:
        if self.prompt_only_workspace:
            return set()
        kinds = {"image", "video"}
        if self.workspace_engine == "minimax_frames":
            return kinds
        references = self.workspace_definition.get("references", {})
        return kinds.intersection(references.get("kinds", ())) if references.get("enabled") else set()

    def add_media(self) -> None:
        kinds = self.timeline_media_kinds()
        if not kinds:
            return
        paths = choose_media_files(self, True, self.settings.value("last_media_dir", str(Path.home())), kinds=kinds)
        if paths:
            self.add_media_paths(paths)

    def linked_group(self, group=None):
        key = self._active_render_group if group is None else group
        return self.render_group_options.get(str(key), {}).get('projectLink')

    def lock_linked_editors(self):
        if not getattr(self, "minimax_panel", None) or not hasattr(self, "prompt_surface"):
            return
        locked = bool(self.linked_group())
        controls = (self.minimax_panel, self.minimax_panel.reference_dock.widget(),
                    *(dock.widget() for dock in self.prompt_surface.docks.values()),
                    self.requested_length, self.speaker_language, self.speaker_accent,
                    self.sfx, self.spoken_dialog, self.reduce_music, self.hdr)
        for control in controls:
            if locked:
                if control.property('beforeLinkDisabled') is None:
                    control.setProperty('beforeLinkDisabled', control.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled))
                control.setDisabled(True)
            elif control.property('beforeLinkDisabled') is not None:
                control.setDisabled(control.property('beforeLinkDisabled'))
                control.setProperty('beforeLinkDisabled', None)
        self.duration_spin.setEnabled(bool(self.current_segment()) and not locked)

    def render_group_definition(self,group):
        context=self.render_group_options.get(str(group),{}).get('context',{})
        return context.get('workspaceDefinition') or self.workspace_definitions.get(context.get('projectType'),self.workspace_definition)

    def active_group_segments(self):
        return [s for s in self.segments if s.render_group==self._active_render_group] if self.video_extensions else self.segments

    def render_groups(self):
        groups = {}
        for segment in self.segments:
            groups.setdefault(segment.render_group, []).append(segment)
        return groups or {0: []}

    def refresh_extension_boxes(self):
        for box in self._extension_boxes.values():box.hide();box.deleteLater()
        self._extension_boxes={};self.ruler.gaps=[]
        if not self.workspace_engine.startswith('minimax') and not self.video_extensions:return
        from .extension_timeline import BlendControl
        for group in list(self.render_groups())[1:]:
            box=BlendControl(self,group,self.timeline.viewport())
            box.setDisabled(bool(self.linked_group(group)))
            self._extension_boxes[group]=box
        self.timeline.doItemsLayout();self.position_extension_boxes()

    def position_extension_boxes(self, *, scrolling=False):
        boxes = getattr(self, '_extension_boxes', {})
        rows = {}
        if boxes:
            for index, segment in enumerate(self.segments):
                rows.setdefault(segment.render_group, index)
        for group,box in boxes.items():
            row=rows.get(group)
            if row is None or not (self.workspace_engine.startswith('minimax') or self.video_extensions):
                box.snap_boundaries = ()
                box.hide()
                continue
            rect=self.timeline.visualItemRect(self.timeline.item(row))
            from .blend_timing import FPS, playback_overlap
            times = getattr(self.ruler, 'tile_times', ())
            if row >= len(times):
                box.hide()
                continue
            first = getattr(self.ruler, 'group_starts', {}).get(group, round(times[row] * FPS))
            start = round(self.ruler.x_at(first / FPS) - self.ruler._origin())
            if scrolling:
                box.scroll_to(start)
                continue
            setting = self.extension_transition(group)
            frames = min(round(playback_overlap(setting) * FPS), box.maximum_frames())
            end = (first + frames) / FPS
            width = round(self.ruler.x_at(end) - self.ruler.x_at(first / FPS))
            from .extension_timeline import preview_bounds
            before=self.timeline.itemWidget(self.timeline.item(max(0,row-1)))
            after=self.timeline.itemWidget(self.timeline.item(row))
            bounds=[preview_bounds(card,self.timeline.viewport()) for card in (before,after) if isinstance(card,SegmentCard)]
            top=max(value[0] for value in bounds) if bounds else rect.top()+24
            bottom=min(value[1] for value in bounds) if bounds else rect.bottom()-20
            box.group_width = max(1, rect.width())
            if isinstance(before, SegmentCard):
                before.resize_handle.hide()
            box.place(start, top, width, max(1, bottom - top), first, frames, setting)
        if scrolling:
            self.extension_brackets.update()
        else:
            self.extension_brackets.update_tracks()
            keys = list(self.render_groups())
            for previous, group in zip(keys, keys[1:]):
                if group in boxes:
                    rows = self.extension_brackets.rows
                    boxes[group].band.rows = (rows.get(previous, 0), rows.get(group, 1))
                    boxes[group].band.update()

    def extension_chrome(self,segments=None):
        return [0]*len(self.segments if segments is None else segments)

    def extension_transition(self,group):
        options=self.render_group_options.get(str(group),{})
        groups=list(self.render_groups())
        index=groups.index(group) if group in groups else 0
        maximum=min(self.render_group_duration(group),self.render_group_duration(groups[index-1])) if index else 15
        from .blend_timing import group_transition
        previous = groups[index-1] if index else None
        fallback = self.settings.value('playback_alignments', {}).get(str(self.current_project_id), {}).get(str(group))
        return group_transition(options, self.render_group_options.get(str(previous), {}),
                                previous, maximum, fallback)

    def set_extension_side(self,group,side):
        current = self.extension_transition(group)
        options = self.render_group_options.setdefault(str(group), {})
        if 'playback_frames' in current:
            options['blendLength'] = current['playback_frames'] / FPS
            if options.get('playbackAlignment'):
                options['playbackAlignment'].update(blendLength=options['blendLength'], blendSide=side)
        options['blendSide'] = side
        self.mark_dirty()
        self.update_timeline_layout(geometry_only=True, keep_scroll=True)

    def set_extension_transition(self,group,length,mode):
        from .blend_timing import blend_seconds
        groups=list(self.render_groups());index=groups.index(group)
        maximum=min(self.render_group_duration(group),self.render_group_duration(groups[index-1])) if index else 15
        options=self.render_group_options.setdefault(str(group),{})
        value = blend_seconds(length,maximum)
        current = self.extension_transition(group)
        if 'playback_frames' in current and round(value*FPS) == current['playback_frames']:
            if options.get('playbackAlignment'):
                options['playbackAlignment']['blendLength'] = value
        else:
            options.pop('playbackAlignment', None)
        options.update(blend=mode,blendLength=value)
        self.mark_dirty()
        self.extension_brackets.update()
        self.position_extension_boxes()

    def render_group_duration(self,group):
        options = self.render_group_options.get(str(group), {})
        authored = sum(segment.duration for segment in self.segments if segment.render_group == group)
        if authored and (options.get('timelineLengthEdited')
                         or self.render_group_definition(group).get('engine') == 'minimax_references'):
            return round(authored * FPS) / FPS
        if group == self._active_render_group:
            requested = self.requested_length.value()
        elif (options.get('requestedFrames') and
              round(float(options.get('requestedLength', 0)) * FPS) == int(options['requestedFrames'])):
            return int(options['requestedFrames']) / FPS
        else:
            requested = options.get('requestedLength', 0)
        return round(float(requested or authored or 0) * FPS) / FPS

    def render_group_settings_changed(self,*_):
        if self.linked_group():
            return
        if self._loading or not (self.workspace_engine.startswith('minimax') or self.video_extensions):
            return
        group = self._active_render_group
        options = self.render_group_options.setdefault(str(group), {})
        items = self.active_group_segments()
        length = self.requested_length.value()
        if length and items:
            maximum = self.render_group_limit(group)
            reference = self.render_group_definition(group).get('engine') == 'minimax_references'
            minimum = (1 / FPS if reference else MIN_DURATION) * len(items)
            length = max(minimum, min(maximum, length) if maximum else length)
            frames = max(math.ceil(minimum * FPS), round(length * FPS))
            if maximum:
                frames = min(frames, math.floor(maximum * FPS + 1e-6))
            if h3_snap_enabled(self, group) and maximum:
                frames = h3_target(frames, len(items), math.floor(maximum * FPS + 1e-6)) or frames
            length = frames / FPS
            options['requestedFrames'] = frames
            if length != self.requested_length.value():
                previous = self.requested_length.blockSignals(True)
                self.requested_length.setValue(length)
                self.requested_length.blockSignals(previous)
            total = sum(item.duration for item in items)
            if abs(length - total) > 1e-6:
                self.keep_timeline_scale()
                if reference and frames >= len(items):
                    # Round cumulative edges so rounding errors never add frames.
                    cursor = 0
                    elapsed = 0.0
                    for position, item in enumerate(items, 1):
                        elapsed += item.duration
                        end = min(frames - len(items) + position,
                                  max(cursor + 1, round(elapsed * frames / total)))
                        item.duration = (end - cursor) / FPS
                        cursor = end
                else:
                    available = total - minimum
                    remaining = length - minimum
                    for item in items:
                        share = (item.duration - MIN_DURATION) / available if available > 0 else 1 / len(items)
                        item.duration = MIN_DURATION + share * remaining
            elif abs(length - float(options.get('clip', {}).get('duration') or length)) > 1e-6:
                self.keep_timeline_scale()
            items[-1].duration = length - sum(item.duration for item in items[:-1])
            options['timelineLengthEdited'] = True
        if not length:
            options.pop('requestedFrames', None)
        options['requestedLength'] = length
        self.update_timeline_layout()
        self.sync_selected_duration_control()

    def capture_render_group(self):
        self.store_minimax_draft()
        return dict(projectType=self.project_type,workspaceDefinition=copy.deepcopy(self.workspace_definition),
            globalPrompt=self.global_prompt.toPlainText(),directorIntent=self.intent.toPlainText(),
            directionOptions=dict(requestedLength=self.requested_length.value(),speakerLanguage=self.speaker_language.currentText(),speakerAccent=self.speaker_accent.currentText()),
            magicBuild=dict(sfx=self.sfx.isChecked(),spokenDialog=self.spoken_dialog.isChecked(),hdr=self.hdr.isChecked(),reduceMusic=self.reduce_music.isChecked()),
            minimaxH3=dict(prompt=self.minimax_prompt_text,refinementInstructions=self.minimax_refinement_instructions,sourceHash=self.minimax_prompt_cache_key,
                updatedAt=self.minimax_prompt_updated_at,mode=self.minimax_prompt_mode,referenceImages=reference_slots(self.minimax_reference_images),drafts=copy.deepcopy(self.minimax_drafts)))

    def sync_reference_length(self, group, items):
        """Keep the duration control and stored group in step with structural edits."""
        if not items or self.render_group_definition(group).get('engine') != 'minimax_references':
            return
        options = self.render_group_options.get(str(group), {})
        if options.get('projectLink') or options.get('attachedVideoOnly'):
            return
        active = group == self._active_render_group
        frames = round(sum(item.duration for item in items) * FPS)
        if frames <= 0:
            return
        requested = self.requested_length.value() if active else options.get('requestedLength', 0)
        if not requested and not options.get('requestedFrames'):
            return  # Automatic length already follows the timeline.
        if round(requested * FPS) == frames and options.get('requestedFrames', frames) == frames:
            return
        length = frames / FPS
        options = self.render_group_options.setdefault(str(group), {})
        options.update(requestedFrames=frames, requestedLength=length, timelineLengthEdited=True)
        if options.get('context'):
            options['context'].setdefault('directionOptions', {})['requestedLength'] = length
        if active:
            from PySide6.QtCore import QSignalBlocker
            with QSignalBlocker(self.requested_length):
                self.requested_length.setValue(length)

    def store_render_group(self):
        if self.workspace_engine=='shot_sequence' or self.linked_group():return
        self.sync_reference_length(self._active_render_group, self.active_group_segments())
        context=self.capture_render_group()
        options=self.render_group_options.setdefault(str(self._active_render_group),{})
        length = self.requested_length.value()
        frames = round(length * FPS)
        options.update(context=context,requestedLength=frames / FPS if length else 0)
        if length:
            options['requestedFrames'] = frames
        else:
            options.pop('requestedFrames', None)

    def select_render_group(self,group):
        if not self.video_extensions or group==self._active_render_group:return
        self.finish_prompt_reviews()
        self.store_render_group()
        options=self.render_group_options.setdefault(str(group),{})
        context=copy.deepcopy(options.get('context') or self.capture_render_group())
        context.setdefault('directionOptions',{})['requestedLength']=options.get('requestedLength',0)
        self._active_render_group=group
        self.apply_render_group(context)
        self.extension_brackets.update();self.update_summary();self.update_render_controls()
        if hasattr(self,'grouped_sequence'):self.grouped_sequence.show_group()

    def apply_render_group(self,context):
        context = resolve_project_workflows(context, self.workspace_definitions)
        previous=self._loading;self._loading=True
        scope=self.prompt_surface.scope.currentData();previous_type=self.project_type
        audio_visible=self.studio.supports_conditioning_audio()
        if hasattr(self,'timeline_preview'):self.timeline_preview.cancel()
        try:
            definition=context.get('workspaceDefinition',{})
            if definition.get('id') and definition['id'] not in self.workspace_definitions:
                self.workspace_definitions[definition['id']]=copy.deepcopy(definition)
                self.project_type_combo.addItem(definition.get('name',definition['id']),definition['id'])
            production=context.get('minimaxH3',{})
            self.minimax_prompt_text=str(production.get('prompt',''))
            self.minimax_refinement_instructions=str(production.get('refinementInstructions',''))
            self.minimax_prompt_cache_key=str(production.get('sourceHash',''))
            self.minimax_prompt_updated_at=str(production.get('updatedAt',''))
            self.minimax_prompt_mode=production.get('mode','frames')
            self.minimax_reference_images=reference_slots(production.get('referenceImages',[]))
            self.restore_project_type(context.get('projectType'),production.get('drafts',{}))
            self.global_prompt.setPlainText(str(context.get('globalPrompt','')))
            self.intent.setPlainText(str(context.get('directorIntent','')))
            direction=context.get('directionOptions',{})
            self.requested_length.setValue(requested_length_value(direction.get('requestedLength')))
            self.speaker_language.setCurrentText(str(direction.get('speakerLanguage','(Image/context provided)')))
            self.speaker_accent.setCurrentText(str(direction.get('speakerAccent','(Image/context provided)')))
            for key,widget in [('sfx',self.sfx),('spokenDialog',self.spoken_dialog),('hdr',self.hdr),('reduceMusic',self.reduce_music)]:widget.setChecked(bool(context.get('magicBuild',{}).get(key)))
            self.workspace_revision+=1
            if previous_type!=self.project_type:self.apply_project_type_ui()
            self.audio_panel.setVisible(audio_visible and self.workspace_engine!='minimax_frames')
            self.minimax_panel.set_project(self.current_project_name,self.minimax_prompt_text,self.minimax_refinement_instructions,'Saved group prompt')
            self.prompt_surface.select(scope)
            self._conditioning_signature=None
            self.update_conditioning_guide()
        finally:self._loading=previous

    def restore_video_extensions(self,record):
        if hasattr(self, 'network_render'):
            self.network_render.restore_destination(record.get('renderDestination'),
                                                    (record.get('library') or {}).get('id'))
        if hasattr(self, 'narrative_panel'):
            self.narrative_panel.restore(record.get('projectNarrative') or {})
        self.video_extensions = max(0,min(100,int(record.get('videoExtensions',0))))
        from .render_groups import normalize_context
        self.render_group_options = copy.deepcopy(record.get('renderGroupOptions',{}))
        for options in self.render_group_options.values():
            if options.get('context'):
                options['context'] = normalize_context(options['context'])
                options['context'].pop('output', None)
        self._active_render_group = max(0,int(record.get("activeRenderGroup",0)))
        if hasattr(self,'grouped_sequence'):self.grouped_sequence.load(record.get('groupedSequence'))
        self._group_video_revision=self.workspace_revision

    def complete_timeline_reference_context(self):
        if self.ai_busy or self.workspace_engine!='minimax_references' or not self.segments:return
        credentials=self.ai_credentials()
        if not credentials:return
        self.finish_prompt_reviews()
        self.prompt_surface.structured.refresh()
        self.store_render_group()
        from .timeline_reference_context import snapshot,fingerprint,reassess_timeline_context
        baseline=snapshot(self);signature=fingerprint(baseline)
        def finished(result):
            self.set_ai_controls_enabled(True)
            if fingerprint(snapshot(self))!=signature:
                self.statusBar().showMessage('Timeline or references changed; context review discarded.',10000);return
            if not result['groups']:
                message='No additional references needed or no free reference slots.'
                if result['unavailable']:message+=' Some source media could not be read.'
                self.statusBar().showMessage(message,12000);return
            for group,update in result['groups'].items():
                self.render_group_options[group]['context']=copy.deepcopy(update['context'])
                self.prompt_template_states[update['state_key']]=copy.deepcopy(update['state'])
            active=result['groups'].get(str(self._active_render_group))
            if active:
                self.apply_render_group(active['context'])
                self.unified_prompt.setPlainText(active['state']['last_render'])
                self.minimax_panel.refresh_references()
                self.prompt_surface.structured.refresh()
            if hasattr(self,'grouped_sequence'):self.grouped_sequence.refresh()
            self.mark_dirty();self.save_library_project(automatic=True,quiet=True)
            self.statusBar().showMessage(f"Added {result['added']} context references across {len(result['groups'])} groups; Unified prompts refined."
                + (' Some source media could not be read.' if result['unavailable'] else ''),15000)
        self.start_ai_worker(reassess_timeline_context,
            (baseline,*credentials,self.settings.value('api_timeout',400,int)),
            'Reviewing reference context across the entire timeline…',finished,review_text=False)

    def capture_extension_group(self):
        return self.new_group_context(self.capture_render_group())

    def new_group_context(self, context):
        context = copy.deepcopy(context)
        if context['workspaceDefinition'].get('engine') == 'minimax_references':
            for key in ('minimax_official_skill_base', 'minimax_frames', *self.workspace_definitions):
                definition = self.workspace_definitions.get(key, {})
                if definition.get('engine') == 'minimax_frames':
                    context.update(projectType=key, workspaceDefinition=copy.deepcopy(definition))
                    break
        if context['workspaceDefinition'].get('engine') == 'minimax_frames':
            context.setdefault('minimaxH3', {})['mode'] = 'frames'
        return context

    def insert_video_for_blend(self):
        if not self.workspace_engine.startswith('minimax') or self.ai_busy or getattr(self,'_blend_video_importing',False):return
        path=choose_document_open(self,'Insert video for blend',str(Path.home()),'Videos (*.mp4 *.webm *.mov *.mkv *.avi *.m4v)')
        if not path:return
        if not self.current_project_id:
            self.initialize_empty_library_project(None)
            if not self.current_project_id:return
        self.finish_prompt_reviews();self.store_render_group()
        scope=(self.current_project_id,self.workspace_revision)
        before=[s.to_dict() for s in self.segments]
        self._blend_video_importing=True;self.insert_blend_video_tile.setEnabled(False)
        from .shot_sequence_widgets import import_shots
        def failed(message):
            self._blend_video_importing=False
            self.insert_blend_video_tile.setEnabled(not self.ai_busy)
            self.statusBar().showMessage('Video insertion failed: '+str(message),12000)
        def imported(shots):
            self._blend_video_importing=False
            self.insert_blend_video_tile.setEnabled(not self.ai_busy)
            if not shots:return
            if (scope!=(self.current_project_id,self.workspace_revision) or self.ai_busy
                    or before!=[s.to_dict() for s in self.segments]):
                self.statusBar().showMessage('Video insertion discarded because the project or timeline changed.',10000);return
            from .blend_timing import DEFAULT_SECONDS
            first_video=not self.segments
            next_group=max((s.render_group for s in self.segments),default=-1)+1
            video_group=next_group if first_video else next_group+1
            bridge_group=next_group+1 if first_video else next_group
            prompt=('Continue naturally from the attached video ending, preserving its visual state and motion.' if first_video else
                    'Continue naturally from the preceding scene and transition smoothly into the following video, preserving visual continuity.')
            context=self.capture_extension_group()
            def group_context(length,text):
                result=copy.deepcopy(context)
                result.setdefault('directionOptions',{})['requestedLength']=length
                production=result.setdefault('minimaxH3',{})
                production.update(prompt=text,sourceHash='',updatedAt='',drafts={})
                return result
            bridge_context=group_context(3,prompt)
            bridge=Segment('Video blend bridge','','','text','text',prompt,3,render_group=bridge_group)
            movie=copy.deepcopy(shots[0]);movie.render_group=video_group
            self.render_group_options[str(bridge_group)]=dict(requestedLength=3,context=bridge_context,
                blend='perceptual_crossfade',blendLength=DEFAULT_SECONDS,blendSide='source')
            self.render_group_options[str(video_group)]=dict(requestedLength=movie.duration,
                context=group_context(movie.duration,'Use the attached video unchanged.'),attachedVideoOnly=True,
                blend='cut' if first_video else 'perceptual_crossfade',
                blendLength=0 if first_video else DEFAULT_SECONDS,blendSide='source')
            row=len(self.segments)+(1 if first_video else 0)
            self.segments.extend([movie,bridge] if first_video else [bridge,movie])
            self.video_extensions=max(0,len(self.render_groups())-1);self._group_video_revision=self.workspace_revision
            self._active_render_group=bridge_group;self.apply_render_group(bridge_context)
            self.refresh_video_extensions();self.refresh_timeline(row);self.mark_dirty()
            self.render_scope.setCurrentIndex(self.render_scope.findData(bridge_group))
            def refine():
                self.grouped_sequence.refresh()
                credentials=self.ai_credentials(interactive=False)
                if not credentials:
                    self.statusBar().showMessage('Video and bridge inserted. Configure a writing provider to refine the bridge.',12000);return
                if self.current_segment() is None or self.current_segment().id!=bridge.id:return
                provider,model,key=credentials
                self.refinement_segment_id=bridge.id
                instruction=('Refine only this 3-second text continuation after observing the incoming continuity frame from the attached video ending. '
                             'Continue from that ending appearance and motion; there is no following video to lead into. '
                             'Preserve all timing, media and other groups.' if first_video else
                             'Refine only this 3-second text bridge after observing its incoming and outgoing continuity frames. '
                             'Connect the existing ending appearance to the picked video opening. Preserve all timing, media and other groups.')
                self.start_ai_worker(refine_segment_prompt,
                    (copy.deepcopy(self.segments),row,provider,model,key,instruction,3,self.settings.value('api_timeout',400,int)),
                    'Refining the 3-second video bridge from boundary frames…',
                    lambda result:self.refine_prompt_finished(result,preserve_timing=True),
                    refinement_scope='segment', preserve_segment_timing=True)
            self.attach_group_video(path,video_group,imported_shots=shots,after_attach=refine)
        self.start_disk_job(import_shots,([path],self.project_media_directory()/'Video'),imported,failed,serialized=True)

    def add_video_extension(self) -> None:
        if not self.workspace_engine.startswith('minimax') or not self.segments:return
        if not self.video_extensions:self._group_video_revision=self.workspace_revision
        self.store_render_group()
        self.render_group_settings_changed()
        group = max(s.render_group for s in self.segments)+1
        length = min(15.,max(0.01,self.requested_length.value() or sum(s.duration for s in self.segments if s.render_group==self._active_render_group)))
        self.render_group_options[str(group)] = {'requestedLength':length,'context':self.capture_extension_group()}
        segment = Segment(f'Extension {group}', '', '', 'text', 'text', '', length, render_group=group)
        self.segments.append(segment)
        self.video_extensions = len(self.render_groups())-1
        self.refresh_video_extensions()
        self.refresh_timeline(len(self.segments)-1)
        self.mark_dirty()

    def refresh_video_extensions(self) -> None:
        if not hasattr(self,'extension_brackets'):return
        enabled = self.workspace_engine.startswith('minimax')
        self.add_extension_tile.setVisible(enabled)
        self.insert_blend_video_tile.setVisible(enabled)
        self.timeline_context_tile.setVisible(self.workspace_engine=='minimax_references')
        self.extension_brackets.setVisible(bool(self.segments) and not self.prompt_only_workspace and self.workspace_engine != 'shot_sequence')
        self.extension_brackets.update();self.position_extension_boxes()
        if hasattr(self, 'grouped_sequence'):
            self.grouped_sequence.warning()

    def add_text_segment(self) -> None:
        if self.linked_group():
            return
        if self.prompt_only_workspace or not self.timeline_count_allowed(len(self.segments) + 1):
            return
        number = sum(segment.kind == "text" for segment in self.segments) + 1
        segment = Segment(f"Text {number}", "", "", "text", "text", "", 5.0, render_group=self._active_render_group)
        rows=[i for i,s in enumerate(self.segments) if s.render_group==self._active_render_group]
        index=rows[-1]+1 if rows else len(self.segments)
        self.segments.insert(index,segment)
        self.mark_dirty()
        self.refresh_timeline(index)
        self.segment_prompt.setFocus()
        self.statusBar().showMessage("Text-only segment added; enter its prompt or use Magic Build")


    def add_media_paths(self, paths: list[str], insert_index: int | None = None) -> None:
        if self.workspace_engine == "shot_sequence":
            self.shot_sequence_panel.add_paths(paths,insert_index)
            return
        if self.prompt_only_workspace:
            return
        paths = [path for path in paths if Path(path).is_file()]
        if not paths:
            return
        kinds = self.timeline_media_kinds()
        allowed_paths = [path for path in paths if ("video" if Path(path).suffix.lower() in TIMELINE_VIDEO_SUFFIXES else "image") in kinds]
        if len(allowed_paths) != len(paths):
            self.statusBar().showMessage("Media types unsupported by this workspace were skipped.")
        paths = allowed_paths
        if not paths:
            return
        if not self.timeline_count_allowed(len(self.segments) + len(paths)):
            return
        self.settings.setValue("last_media_dir", str(Path(paths[0]).parent))
        target_group = self._active_render_group if self.video_extensions else 0
        group_rows = [i for i,s in enumerate(self.segments) if s.render_group==target_group]
        target = (group_rows[-1]+1 if group_rows else len(self.segments)) if insert_index is None else max(0,min(insert_index,len(self.segments)))
        if insert_index is not None and target<len(self.segments):target_group=self.segments[target].render_group
        if self.linked_group(target_group):
            return
        before_id = self.segments[target].id if target < len(self.segments) else None
        workspace = (self.workspace_revision, self.current_project_id)
        self.statusBar().showMessage(f"Preparing {len(paths)} media file(s) in background…")

        def ready(result):
            if workspace != (self.workspace_revision, self.current_project_id):
                return
            prepared, errors = result
            if not self.timeline_count_allowed(len(self.segments) + len(prepared)):
                return
            index = next((i for i, segment in enumerate(self.segments) if segment.id == before_id), len(self.segments))
            for path, kind, preview, frames, trim, name in prepared:
                duration = 1.0 if kind == "video" else 5.0
                self.segments.insert(index, Segment(name, path, preview, kind, "end" if index % 2 else "start", duration=duration, media_duration_frames=frames, trim_start=trim, render_group=target_group))
                index += 1
            if prepared:
                self.mark_dirty()
                self.refresh_timeline(max(0, index - 1))
            if errors:
                QMessageBox.warning(self, "Media error", "\n".join(errors))
            self.statusBar().showMessage(f"Added {len(prepared)} media file{'s' if len(prepared) != 1 else ''}")

        self.start_disk_job(_prepare_media_batch, (paths, self.project_media_directory()), ready,
                            lambda message: QMessageBox.warning(self, "Media error", message))

    def project_output(self):
        return dict(width=self.output_width.value(), height=self.output_height.value())

    def set_project_canvas(self, width, height):
        from PySide6.QtCore import QSignalBlocker
        with QSignalBlocker(self.output_width), QSignalBlocker(self.output_height):
            self.output_width.setValue(width)
            self.output_height.setValue(height)
        self.project_canvas_changed()

    def project_canvas_changed(self):
        self.canvas_selector.sync_size(self.output_width.value(), self.output_height.value())
        self.mark_dirty()
        if self._loading:
            return
        self.schedule_frame_crops()
        self.refresh_segment_resolution_badges()
        self.update_timeline_layout()
        if self.workspace_engine == 'shot_sequence':
            self.shot_sequence_panel.refresh()

    def conditioning_encoder_size(self):
        return self.output_width.value(), self.output_height.value()

    def refresh_segment_resolution_badges(self, dimensions=None):
        dimensions = dimensions or {}
        encoder_size = self.conditioning_encoder_size()
        for row in range(self.timeline.count()):
            card = self.timeline.itemWidget(self.timeline.item(row))
            if not isinstance(card, SegmentCard):
                continue
            if not card.source_resolution:
                segment = card.segment
                size = dimensions.get((segment.id, segment.media_path, getattr(segment, "_archive_source", None)))
                if size:
                    segment._source_size = card.source_resolution = size
            card.update_resolution_badge(encoder_size if card.resolution_engine in {
                "minimax_frames", "minimax_references"} else None)

    def group_tile_starts(self):
        elapsed = {}
        starts = {}
        for segment in self.segments:
            start = elapsed.get(segment.render_group, 0.0)
            starts[segment.id] = start
            elapsed[segment.render_group] = start + segment.duration
        return starts

    def refresh_timeline(self, selected: int = 0) -> None:
        if self.workspace_engine == "shot_sequence":
            self._segment_previews = {}
            # Recover full imported movies if an older build applied a generation cap.
            for shot in self.segments:
                if shot.media_duration_frames and not shot.shot_trimmed:
                    shot.duration = shot.media_duration_frames / 24
                    shot.trim_start = 0
            if hasattr(self,'grouped_sequence'):self.grouped_sequence.from_sequence()
            self.shot_sequence_panel.refresh()
            self.update_summary()
            return
        if hasattr(self, 'timeline_groups'):
            self.timeline_groups.protect_segments()
        for group,items in self.render_groups().items():
            options = self.render_group_options.get(str(group), {})
            if options.get('projectLink') or (options.get('attachedVideoOnly') and len(items)==1 and items[0].kind=='video'):
                continue
            targets = fit_sequence([item.duration for item in items], self.render_group_limit(group))
            for item, duration in zip(items, targets): item.duration = duration
            self.sync_reference_length(group, items)
        self.video_extensions = max(0,len(self.render_groups())-1)
        self.refresh_video_extensions()
        if hasattr(self, "shot_sequence_panel") and self.workspace_engine == "shot_sequence":
            self.shot_sequence_panel.refresh()
        self.update_conditioning_guide()
        for segment in self.segments:
            segment.prompt_detached = False
        self.autofit_tail_extension = 0
        previews = {}
        self._segment_previews = previews
        self._loading = True
        try:
            for box in self._extension_boxes.values():box.hide();box.deleteLater()
            self._extension_boxes={}
            self.timeline.clear()
            card_height = max(100, self.timeline.viewport().height() - 2)
            preview_height = max(24, card_height - 55)
            widths = self.timeline_item_widths()
            starts = self.group_tile_starts()
            encoder_size = self.conditioning_encoder_size()
            missing_media_sizes = {}
            for index, segment in enumerate(self.segments):
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, segment.id)
                item.setData(Qt.ItemDataRole.UserRole + 1, segment.render_group)
                item.setSizeHint(QSize(widths[index], card_height))
                self.timeline.addItem(item)
            # Let Qt lay out the complete row once before installing card widgets.
            for index, segment in enumerate(self.segments):
                item = self.timeline.item(index)
                engine = self.render_group_definition(segment.render_group).get("engine", "")
                card = SegmentCard(segment, starts[segment.id], preview_height, self.pixels_per_second,
                                   encoder_size=encoder_size if engine in {"minimax_frames", "minimax_references"} else None,
                                   engine=engine, defer_media=True, parent=self.timeline.viewport())
                if hasattr(self, 'render_queue_panel'):
                    tag = self.timeline_group_status(self.current_project_id, segment.render_group)
                    card.set_group_color(self.render_queue_panel.status_colors.get(tag.casefold()))
                archive = getattr(segment, "_archive_source", None)
                if segment.kind in {"image", "video"} and not card.source_resolution and (segment.media_path or archive):
                    missing_media_sizes[(segment.id, segment.media_path, archive)] = copy.copy(segment)
                card.resize_handle.snapper = lambda duration, sid=segment.id: self.snap_visual_duration(sid, duration)
                if segment.render_group and (index==0 or self.segments[index-1].render_group!=segment.render_group):
                    card.role_badge.setText('EXTENSION')
                    card.role_badge.setToolTip('Previous block trailing second conditions this block at time 0; frame blend included in marked duration.')
                card.duration_changed.connect(lambda value, sid=segment.id: self.resize_timeline_edge(sid, value))
                card.resize_started.connect(lambda sid=segment.id: self.begin_timeline_edge_drag(sid))
                card.delete_requested.connect(lambda sid=segment.id: self.delete_by_id(sid))
                card.resize_finished.connect(lambda sid=segment.id: self.finish_resize(sid))
                card.review_decision.connect(self.resolve_segment_review)
                card.set_timeline_edges(index == 0, index == len(self.segments) - 1)
                card.resize_handle.setEnabled(self.timeline_boundary_available(index))
                self.timeline.setItemWidget(item, card)
                if segment.kind in {"image", "video"} and segment.preview_path:
                    previews.setdefault(segment.preview_path, []).append((item, card))
                if self.linked_group(segment.render_group):
                    from PySide6.QtWidgets import QGraphicsColorizeEffect
                    tint = QGraphicsColorizeEffect(card)
                    tint.setColor(QColor('#808080'))
                    card.setGraphicsEffect(tint)
                    card.setToolTip('Linked group · edit in the source project')
                    card.setEnabled(False)
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)

            self._loading = False
            if self.segments:
                self.timeline.setCurrentRow(max(0, min(selected, len(self.segments) - 1)))
            self.update_summary()
            if hasattr(self, "timeline_review_pending"):
                self._show_segment_review_controls()
        finally:
            self._loading = False
        if missing_media_sizes:
            self.start_disk_job(
                lambda media: {key: source_dimensions(segment) for key, segment in media.items()},
                (missing_media_sizes,), self.refresh_segment_resolution_badges, lambda _message: None)
        self.refresh_extension_boxes()
        self.lock_linked_editors()
        self.schedule_frame_crops()

    def schedule_frame_crops(self):
        from .segment_crop import FramePreparation
        if not hasattr(self, 'frame_preparation'):
            self.frame_preparation = FramePreparation(self)
        self.frame_preparation.schedule()

    def schedule_segment_previews(self) -> None:
        if (self._segment_previews and not self._segment_preview_running
                and not self._segment_preview_timer.isActive() and not self._close_after_jobs):
            self._segment_preview_timer.start()

    def load_segment_preview_batch(self) -> None:
        if self._close_after_jobs or not self.timeline.isVisible():
            return
        queue = self._segment_previews
        viewport = self.timeline.viewport().rect()
        paths = []
        for path, cards in queue.items():
            if any(viewport.intersects(self.timeline.visualItemRect(item)) for item, _ in cards):
                paths.append(path)
                if len(paths) == 4:
                    break
        if not paths:
            return
        batch = {path: queue.pop(path) for path in paths}
        for cards in batch.values():
            for item, card in cards:
                if viewport.intersects(self.timeline.visualItemRect(item)):
                    card.preview.show_loading()
        self._segment_preview_running = True

        def complete(images):
            self._segment_preview_running = False
            if queue is self._segment_previews:
                encoder_size = self.conditioning_encoder_size()
                preview_height = max(24, self.timeline.viewport().height() - 57)
                viewport = self.timeline.viewport().rect()
                for path, cards in batch.items():
                    pixmap = QPixmap.fromImage(images[path]) if path in images else QPixmap()
                    for item, card in cards:
                        if card.segment.preview_path != path:
                            continue
                        if pixmap.isNull():
                            card.preview.show_image(pixmap)
                            continue
                        card.source_pixmap = pixmap
                        card.update_resolution_badge(encoder_size if card.resolution_engine in
                                                     {"minimax_frames", "minimax_references"} else None)
                        card.update_layout(preview_height, self.pixels_per_second,
                                           reveal_preview=viewport.intersects(self.timeline.visualItemRect(item)))
            self.schedule_segment_previews()

        self.start_disk_job(lambda paths: {path: read_tile_image(path) for path in paths},
                            (paths,), complete, lambda _: complete({}), activity=False,
                            allow_close_on_error=True)

    def update_timeline_layout(self, *, geometry_only=False, keep_scroll=False) -> None:
        """Resize existing cards in place without rebuilding media-backed widgets."""
        if not hasattr(self, "timeline"):
            return
        if not keep_scroll:
            self.timeline._cancel_smooth_scroll()
        previous_loading = self._loading
        self._loading = True
        try:
            card_height = max(100, self.timeline.viewport().height() - 2)
            preview_height = max(80, card_height - 55)
            by_id = {segment.id: segment for segment in self.segments}
            widths = self.timeline_item_widths()
            starts = self.group_tile_starts()
            for row in range(self.timeline.count()):
                item = self.timeline.item(row)
                segment = by_id.get(item.data(Qt.ItemDataRole.UserRole))
                if not segment:
                    continue
                width = widths[row] if row < len(widths) else 1
                item.setSizeHint(QSize(width, card_height))
                card = self.timeline.itemWidget(item)
                if isinstance(card, SegmentCard):
                    card.set_timeline_edges(row == 0, row == self.timeline.count() - 1)
                    card.resize_handle.setEnabled(self.timeline_boundary_available(row))
                    card.set_start_time(starts[segment.id])
                    card.update_layout(preview_height, self.pixels_per_second)

            self.timeline.doItemsLayout()
            if geometry_only:
                self.sync_audio_timeline()
            else:
                self.update_summary()
        finally:
            self._loading = previous_loading
        self.extension_brackets.update()
        self.position_extension_boxes()
        self.ruler.update()
        self.timeline_cache_coverage.update()
        self.studio.update_playhead()

    def timeline_selected_groups(self):
        ids={item.data(Qt.ItemDataRole.UserRole) for item in self.timeline.selectedItems()}
        return {segment.render_group for segment in self.segments if segment.id in ids}

    def select_timeline_group(self,group,modifiers=Qt.KeyboardModifier.NoModifier,row=None):
        from PySide6.QtCore import QItemSelectionModel,QSignalBlocker
        rows=[i for i,s in enumerate(self.segments) if s.render_group==group]
        if not rows:return
        wanted={item.data(Qt.ItemDataRole.UserRole) for item in self.timeline.selectedItems()}
        ids={self.segments[i].id for i in rows}
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            anchor=self.current_segment()
            groups=list(self.render_groups());a,b=sorted((groups.index(anchor.render_group if anchor else group),groups.index(group)))
            wanted={s.id for s in self.segments if s.render_group in groups[a:b+1]}
        elif modifiers & Qt.KeyboardModifier.ControlModifier:
            wanted=wanted-ids if ids & wanted else wanted|ids
        else:wanted=ids
        self.timeline.setCurrentItem(self.timeline.item(rows[0] if row is None else row),QItemSelectionModel.SelectionFlag.NoUpdate)
        with QSignalBlocker(self.timeline):
            for i in range(self.timeline.count()):
                item=self.timeline.item(i);item.setSelected(item.data(Qt.ItemDataRole.UserRole) in wanted)
        self.update_timeline_selection_style(self.timeline.currentRow())

    def update_timeline_selection_style(self, selected_row: int) -> None:
        """Use the same enabled, editable segment cards in every workspace."""
        groups=self.timeline_selected_groups()
        for row in range(self.timeline.count()):
            card = self.timeline.itemWidget(self.timeline.item(row))
            if not isinstance(card, SegmentCard):
                continue
            selected = card.segment.render_group in groups
            working = selected and row == selected_row
            card.working_outline.setVisible(working)
            if working:
                card.working_outline.raise_()
            if card.property('selected')==selected:continue
            card.setProperty("selected", selected)
            card.style().unpolish(card)
            card.style().polish(card)
            card.update()
        if hasattr(self,'extension_brackets'):self.extension_brackets.update()
        if hasattr(self, 'studio') and not self._loading:
            self.studio.frame_warning.refresh()

    def sync_order(self) -> None:
        if self._loading:
            return
        self.reject_segment_prompt_review()
        ordered_ids = [self.timeline.item(row).data(Qt.ItemDataRole.UserRole) for row in range(self.timeline.count())]
        ordered=order_segments_by_ids(self.segments,ordered_ids)
        groups=list(dict.fromkeys(segment.render_group for segment in ordered))
        self.segments=[segment for group in groups for segment in ordered if segment.render_group==group]
        self.retime_unified_prompt()
        self.refresh_timeline(self.timeline.currentRow())
        self.mark_dirty()

    def update_segment_start_times(self) -> None:
        starts = self.group_tile_starts()
        by_id = {segment.id: segment for segment in self.segments}
        for row in range(self.timeline.count()):
            item = self.timeline.item(row)
            segment = by_id.get(item.data(Qt.ItemDataRole.UserRole))
            if not segment:
                continue
            card = self.timeline.itemWidget(item)
            if isinstance(card, SegmentCard):
                card.set_start_time(starts[segment.id])


    def current_segment(self) -> Segment | None:
        row = self.timeline.currentRow()
        return self.segments[row] if 0 <= row < len(self.segments) else None

    def load_editor(self, row: int) -> None:
        self.reject_segment_prompt_review()
        self._loading = True
        segment = self.current_segment()
        if segment:self.select_render_group(segment.render_group)
        self.duration_spin.setMaximum(self.available_segment_duration(segment))
        self.duration_spin.setToolTip("Segment duration in seconds")
        self.duration_spin.setEnabled(bool(segment))
        self.refresh_shared_editor()
        visual = bool(segment and segment.kind != "text")
        self.start_button.setEnabled(visual)
        self.end_button.setEnabled(visual)
        self.start_button.setVisible(visual)
        self.end_button.setVisible(visual)
        self.refine_timing_button.setEnabled(not self.ai_busy and not self.prompt_only_workspace and bool(segment))
        self.update_refine_prompt_enabled()
        if segment:
            self.start_button.setChecked(segment.role == "start" if visual else False)
            self.end_button.setChecked(segment.role == "end" if visual else False)
            self.duration_spin.setValue(segment.duration)
            self.frame_number.setText(f"{'Text' if segment.kind == 'text' else 'Frame'} {row + 1}")
            self.segment_meta.setToolTip(self.frame_number.text() + " · duration and frame role")
        else:
            self.frame_number.setText("Frame —")
        self._loading = False
        self.update_counts()
        self.highlight_selected_prompt_timecode()
        self.lock_linked_editors()
        self.sync_segment_ai_banner()
        self.restore_segment_proposal()

    def seek_timeline_point(self, global_pos):
        seconds = self.ruler.time_at(self.ruler.mapFromGlobal(global_pos).x())
        self.timeline_preview.seek(seconds)

    def reload_clicked_segment(self, item: QListWidgetItem) -> None:
        """Refresh the selected segment while keeping the chosen prompt scope."""
        row = self.timeline.row(item)
        if 0 <= row < len(self.segments) and self.grouped_sequence.enabled:
            point = getattr(self.timeline, 'click_global_pos', None)
            if point is None:
                point = self.timeline.viewport().mapToGlobal(self.timeline.visualItemRect(item).center())
            self.seek_timeline_point(point)
        if self.ai_busy or not 0 <= row < len(self.segments):
            return
        self.refresh_segment_prompt_box(row)
        self.highlight_selected_prompt_timecode(scroll=True)

    def refresh_segment_prompt_box(self, row: int) -> None:
        """Update only the segment prompt box, preserving all other editor state."""
        if not 0 <= row < len(self.segments):
            return
        previous_loading = self._loading
        self._loading = True
        try:
            self.refresh_shared_editor()
        finally:
            self._loading = previous_loading
        self.update_counts()

    def sync_selected_duration_control(self) -> None:
        """Keep the selected duration control synchronized with AI timing changes."""
        segment = self.current_segment()
        if not segment:
            return
        self.duration_spin.blockSignals(True)
        self.duration_spin.setMaximum(self.available_segment_duration(segment))
        self.duration_spin.setToolTip("Segment duration in seconds")
        self.duration_spin.setValue(segment.duration)
        self.duration_spin.blockSignals(False)

    def save_prompt(self) -> None:
        if self.linked_group():
            return
        if self._loading or self.prompt_only_workspace:
            return
        if self.prompt_scope.currentData() == "global" and not hasattr(self, "prompt_surface"):
            self.global_prompt.blockSignals(True)
            self.global_prompt.setPlainText(self.segment_prompt.toPlainText())
            self.global_prompt.blockSignals(False)
            self.update_refine_prompt_enabled()
            self.mark_dirty(prompt_edit=True)
            self.update_counts()
            return
        if self.current_segment():
            self.current_segment().prompt = self.segment_prompt.toPlainText()
            if not getattr(getattr(self, 'paragraph_review', None), '_applying', False):
                self.current_segment().pending_prompt_change = None
            self.refine_prompt_button.setEnabled(not self.ai_busy and bool(self.current_segment().prompt.strip()))
            if self.current_segment().kind == "text":
                item = self.timeline.currentItem()
                card = self.timeline.itemWidget(item) if item else None
                if isinstance(card, SegmentCard):
                    card.set_text_preview(self.current_segment().prompt)
            self.mark_dirty(prompt_edit=True)
            self.update_counts()
            self.preview_segment_in_unified(self.segment_prompt)

    def refresh_text_segment_preview(self, segment):
        if segment.kind != "text":
            return
        for row in range(self.timeline.count()):
            item = self.timeline.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == segment.id:
                card = self.timeline.itemWidget(item)
                if isinstance(card, SegmentCard):
                    card.set_text_preview(segment.prompt)
                break

    def refresh_text_segment_previews(self) -> None:
        by_id = {segment.id: segment for segment in self.segments}
        for row in range(self.timeline.count()):
            item = self.timeline.item(row)
            segment = by_id.get(item.data(Qt.ItemDataRole.UserRole))
            card = self.timeline.itemWidget(item)
            if segment and segment.kind == "text" and isinstance(card, SegmentCard):
                card.set_text_preview(segment.prompt)

    def editor_duration_changed(self, value: float) -> None:
        if not self._loading and self.current_segment():
            self.change_duration(self.current_segment().id, value)
            self.update_timeline_layout()

    def set_role(self, role: str) -> None:
        if self.linked_group():
            return
        segment = self.current_segment()
        if not segment or segment.kind == "text":
            return
        segment.role = role
        row = self.timeline.currentRow()
        item = self.timeline.item(row)
        card = self.timeline.itemWidget(item) if item else None
        if isinstance(card, SegmentCard):
            card.set_role(role)
        self.start_button.blockSignals(True)
        self.end_button.blockSignals(True)
        self.start_button.setChecked(role == "start")
        self.end_button.setChecked(role == "end")
        self.start_button.blockSignals(False)
        self.end_button.blockSignals(False)
        self.retime_unified_prompt()
        self.mark_dirty()

    def change_duration(self, segment_id: str, value: float, *, exact=False) -> None:
        self.autofit_tail_extension = 0
        segment = next(item for item in self.segments if item.id == segment_id)
        if self.linked_group(segment.render_group):
            return
        value = min(max(MIN_DURATION, value if exact else round(value, 2)), self.available_segment_duration(segment))
        self.preserve_timeline_scale_for_growth(sum(item.duration for item in self.segments) - segment.duration + value)
        length_changed = value != segment.duration
        segment.duration = value
        if (length_changed and self.workspace_engine != 'shot_sequence'
                and (self.workspace_engine.startswith('minimax') or self.video_extensions)):
            group = segment.render_group
            options = self.render_group_options.setdefault(str(group), {})
            options['timelineLengthEdited'] = True
            active = group == self._active_render_group
            requested = self.requested_length.value() if active else options.get('requestedLength', 0)
            if requested:
                length = round(self.render_group_duration(group), self.requested_length.decimals())
                options['requestedLength'] = length
                if active:
                    previous = self.requested_length.blockSignals(True)
                    self.requested_length.setValue(length)
                    self.requested_length.blockSignals(previous)
                if 'context' in options:
                    options['context'].setdefault('directionOptions', {})['requestedLength'] = length
        self.retime_unified_prompt()
        self.mark_dirty()
        for row in range(self.timeline.count()):
            item = self.timeline.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == segment_id:
                self.timeline.setUpdatesEnabled(False)
                try:
                    item.setSizeHint(QSize(max(48, int(segment.duration * self.pixels_per_second)), max(100, self.timeline.height() - 2)))
                    self.timeline.doItemsLayout()
                finally:
                    self.timeline.setUpdatesEnabled(True)
                card = self.timeline.itemWidget(item)
                if isinstance(card, SegmentCard):
                    card.resize_handle.duration = segment.duration
                    card.update_trim_labels()
                    card.update()
                    card.content.update()
                break
        self.timeline.viewport().update()
        self.extension_brackets.update()
        self.update_segment_start_times()
        self.update_summary()
        self.sync_selected_duration_control()

    def snap_visual_duration(self, segment_id, duration):
        cursor = 0.
        for segment in self.segments:
            if segment.id == segment_id:
                if segment is self.segments[-1] and h3_snap_enabled(self, segment.render_group):
                    prefix = sum(s.duration for s in self.segments[:-1] if s.render_group == segment.render_group)
                    maximum = self.render_group_limit(segment.render_group)
                    if maximum:
                        target = h3_target(round((prefix + duration) * FPS), round(prefix * FPS) + 1,
                                           math.floor(maximum * FPS + 1e-6))
                        if target is not None:
                            end = cursor + target / FPS - prefix
                            self.studio.snap_guide.place(self.ruler, self.ruler.x_at(end), round(end * FPS))
                            return target / FPS - prefix
                return max(MIN_DURATION, studio_snap_time(self, cursor + duration, guide=True) - cursor)
            cursor += segment.duration
        return duration

    def finish_resize(self, segment_id: str) -> None:
        self.studio.snap_guide.hide()
        self._timeline_edge_drag = None
        self.update_timeline_layout()
        self.sync_selected_duration_control()
        self.update_conditioning_guide()

    def timeline_boundary_available(self, row: int) -> bool:
        return (0 <= row < len(self.segments) and not self.linked_group(self.segments[row].render_group)
                and not self.ai_busy and not getattr(self, "timeline_review_pending", set())
                and (row>=len(self.segments)-1 or self.segments[row].render_group==self.segments[row+1].render_group)
                and all(item.artwork_status != "generating" for item in self.segments[row:row + 2]))

    def begin_timeline_edge_drag(self, segment_id: str) -> None:
        self._timeline_edge_drag = None
        row = next((i for i, item in enumerate(self.segments) if item.id == segment_id), -1)
        if row < 0 or not self.timeline_boundary_available(row):
            return
        # Resize handles consume the press before the timeline selects its row.
        group = self.segments[row].render_group
        if self.timeline.currentRow() != row or group not in self.timeline_selected_groups():
            self.select_timeline_group(group, row=row)
        animation = getattr(self, "duration_animation", None)
        if animation is not None:
            animation.stop()
            self.update_timeline_layout()
        self._timeline_edge_drag = (
            (self.workspace_revision, self.current_project_id, self.project_type),
            copy.deepcopy(self.segments[row]),
            copy.deepcopy(self.segments[row + 1]) if row + 1 < len(self.segments) else None)

    def resize_timeline_edge(self, segment_id: str, value: float) -> None:
        row = next((i for i, item in enumerate(self.segments) if item.id == segment_id), -1)
        if row < 0 or not self.timeline_boundary_available(row):
            return
        snapshot = getattr(self, "_timeline_edge_drag", None)
        if snapshot is None:
            return
        workspace, before_left, before_right = snapshot
        if (workspace != (self.workspace_revision, self.current_project_id, self.project_type)
                or segment_id != before_left.id):
            return
        if row == len(self.segments) - 1:
            if before_right is None:
                self.change_duration(segment_id, value, exact=True)
            return
        left, right = self.segments[row:row + 2]
        if before_right is None or right.id != before_right.id:
            return
        try:
            updated = roll_segment_boundary(before_left, before_right, value - before_left.duration, FPS)
        except ValueError:
            return
        changed = False
        for segment, target in zip((left, right), updated):
            for field in ("duration", "trim_start", "shot_trimmed"):
                if getattr(segment, field) != getattr(target, field):
                    setattr(segment, field, getattr(target, field))
                    changed = True
        if not changed:
            return
        self.retime_unified_prompt()
        self.mark_dirty()
        self.update_timeline_layout()
        self.sync_selected_duration_control()
        boundary = sum(item.duration for item in self.segments[:row + 1])
        self.statusBar().showMessage(
            f"Boundary {boundary:.2f}s · {left.duration:.2f}s / {right.duration:.2f}s · total length preserved")

    def update_summary(self) -> None:
        self.sync_audio_timeline()
        if hasattr(self, 'studio'):
            self.studio.refresh()
        if self.workspace_engine == "shot_sequence":
            self.workflow_label.setText("Completed shots · RAM playback · source audio")
            self.magic_button.hide()
            self.statusBar().showMessage("Shot Sequence · completed movies with source audio")
            return
        if self.prompt_only_workspace:
            self.add_tile.setEnabled(False)
            self.add_text_tile.setEnabled(False)
            self.statusBar().showMessage("Prompt refinement · annotations only")
            return
        if self.minimax_panel:
            self.minimax_panel.refresh_references()
        total = self.total_duration()
        scoped=[s for s in self.segments if s.render_group==self._active_render_group] if self.video_extensions else self.segments
        self.sequence_bar.setText(f"{sum(s.duration for s in scoped):.2f}s · {len(scoped)}")
        self.sequence_bar.setToolTip(
            f"Sequence begins at 0.00 seconds and ends at {total:.2f} seconds "
            f"({len(self.segments)} segments)."
        )
        self.add_tile.setText("＋")
        self.add_tile.setEnabled(True)
        self.add_text_tile.setEnabled(True)
        self.applied_label.setText(f"Applied across all {len(self.segments)} segments")
        visual_count = sum(segment.kind != "text" for segment in self.segments)
        text_count = len(self.segments) - visual_count
        self.statusBar().showMessage(f"{visual_count} visual · {text_count} text · {total:.2f}s")

    def update_counts(self) -> None:
        self.segment_count.setText(f"{len(self.segment_prompt.toPlainText()):,} chars")
        self.unified_count.setText(f"{len(self.minimax_prompt_text):,} chars")
        self.global_count.setText(f"{len(self.global_prompt.toPlainText())} characters")

    def update_provider_button(self) -> None:
        provider = self.settings.value("provider", "gemini")
        label = (
            self.settings.value("gemini_model", GEMINI_MODELS[0]) if provider == "gemini" else
            self.settings.value("chatgpt_model", "ChatGPT") if provider == "chatgpt" else
            "Local writing model" if provider == "local" else "OpenAI"
        )
        self.provider_button.setText(f"✦ {label.replace('gemini-', 'Gemini ').replace('-', ' ').title() if provider == 'gemini' else label}")

    def timeline_menu(self, point) -> None:
        from .timeline_menus import show_segment_menu
        show_segment_menu(self, point)

    def split_timeline_segment(self, segment_id: str, offset: float) -> None:
        if (self.ai_busy or getattr(self, "timeline_review_pending", set())
                or not self.timeline_count_allowed(len(self.segments) + 1)):
            return
        row = next((i for i, segment in enumerate(self.segments) if segment.id == segment_id), -1)
        if row < 0 or self.segments[row].artwork_status == "generating":
            return
        try:
            halves = split_segment(self.segments[row], offset, FPS)
        except ValueError:
            return
        self.segments[row:row + 1] = halves
        self.mark_dirty()
        self.refresh_timeline(row + 1)
        self.statusBar().showMessage("Segment split; media, prompts and total sequence duration preserved")

    def split_timeline_segment_parts(self, segment_id: str, count: int, style: str = "keep") -> None:
        if (self.ai_busy or getattr(self, "timeline_review_pending", set())
                or style not in {"keep", "divide", "cuts"}
                or not self.timeline_count_allowed(len(self.segments) + count - 1)):
            return
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        row = next((i for i, item in enumerate(self.segments) if item.id == segment_id), -1)
        if row < 0 or self.segments[row].artwork_status == "generating":
            return
        try:
            parts = split_segment_parts(self.segments[row], count, FPS)
        except ValueError:
            return
        if style == "keep":
            self.segments[row:row + 1] = parts
            self.mark_dirty()
            self.refresh_timeline(row + 1)
            self.statusBar().showMessage(f"Segment split into {count} equal parts; total duration preserved")
            return
        if not self.segments[row].prompt.strip():
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        self.timeline.setCurrentRow(row)
        before = copy.deepcopy(self.segments)
        provider, model, key = credentials
        self.start_ai_worker(
            divide_segment_prompt,
            (before, row, count, style, provider, model, key,
             self.settings.value("api_timeout", 400, int)),
            f"Splitting segment into {count} {'shots with close-ups' if style == 'cuts' else 'action beats'}…",
            lambda result: self.finish_segment_split(before, row, count, result),
            review_text=False,
        )

    def finish_segment_split(self, before: list[Segment], row: int, count: int, prompts: list[str]) -> None:
        self.set_ai_controls_enabled(True)
        if [item.to_dict() for item in self.segments] != [item.to_dict() for item in before]:
            self.statusBar().showMessage("Split discarded because the timeline changed. Try again from the current segment.")
            return
        if not self.timeline_count_allowed(len(self.segments) + count - 1):
            return
        parts = split_segment_parts(before[row], count, FPS)
        if (not isinstance(prompts, list) or len(prompts) != count
                or any(not isinstance(prompt, str) or not prompt.strip() for prompt in prompts)):
            self.statusBar().showMessage("Split returned invalid prompts; timeline preserved.")
            return
        for part, prompt in zip(parts, prompts):
            part.prompt = prompt
        self.segments[row:row + 1] = parts
        self.mark_dirty()
        self.refresh_timeline(row)
        self._start_segment_review(before, self.segments, [{"kind": "split", "id": parts[0].id}])
        # All parts form one edit: accepting or denying one card resolves the
        # entire split so partial rejection cannot leave gaps or duplicate time.
        self.timeline_split_review_ids = {part.id for part in parts}
        self.timeline_review_pending = set(self.timeline_split_review_ids)
        self._show_segment_review_controls()
        self.statusBar().showMessage("Review split: approve any part to keep all parts, or deny to restore the original segment.")

    def focus_segment_prompt(self) -> None:
        if hasattr(self, 'prompt_surface'):
            self.prompt_surface.docks['segment'].show()
            self.prompt_surface.docks['segment'].raise_()
        self.prompt_scope.setCurrentIndex(1)
        (self.intent_segment_prompt if self.unified_workspace
         else self.segment_prompt).setFocus()

    def copy_selected_image(self) -> None:
        segment = self.current_segment()
        if not segment or segment.kind != "image":
            return
        source = Path(materialize_source(segment))
        if not source.is_file():
            QMessageBox.warning(self, "Image missing", "The full-resolution source image could not be found.")
            return
        reader = QImageReader(str(source))
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            QMessageBox.warning(self, "Copy failed", "The full-resolution source image could not be decoded.")
            return
        QApplication.clipboard().setImage(image)
        self.statusBar().showMessage(f"Full-resolution image copied: {image.width()} × {image.height()}")

    def paste_image_to_replace(self) -> None:
        segment = self.current_segment()
        if not segment or segment.kind != "image":
            return
        image = QApplication.clipboard().image()
        if image.isNull():
            QMessageBox.information(self, "No clipboard image", "Copy an image to the clipboard first.")
            return
        folder = self.project_media_directory() / "clipboard"
        folder.mkdir(parents=True, exist_ok=True)
        destination = folder / f"clipboard-{uuid4().hex}.png"
        if not image.save(str(destination), "PNG"):
            QMessageBox.warning(self, "Paste failed", "The clipboard image could not be saved.")
            return
        row = self.timeline.currentRow()
        segment.name = f"clipboard-{datetime.now().strftime('%Y%m%d-%H%M%S')}.png"
        segment.media_path = str(destination)
        segment.preview_path = thumbnail_for_image(str(destination))
        segment.media_duration_frames = None
        segment.trim_start = None
        clear_archived_source(segment)
        self.mark_dirty()
        self.refresh_timeline(row)
        self.statusBar().showMessage(f"Image replaced from clipboard at full resolution: {image.width()} × {image.height()}")

    def convert_text_segment_to_image(self) -> None:
        segment = self.current_segment()
        if not segment or segment.kind != "text":
            return
        initial = str(self.settings.value("last_media_dir", str(Path.home())))
        path = choose_document_open(self, "Choose image for text segment", initial, "Images (*.png *.jpg *.jpeg *.webp *.gif)")
        if not path:
            return
        self.settings.setValue("last_media_dir", str(Path(path).parent))
        self.replace_timeline_media([path], self.timeline.currentRow(), convert_text=True)

    def convert_selected_segment_to_text(self) -> None:
        if self.linked_group():
            return
        segment = self.current_segment()
        if (self.ai_busy or not segment or segment.kind not in {"image", "video"}
                or segment.artwork_status == "generating"
                or getattr(self, "timeline_review_pending", set())):
            return
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        segment.media_path = segment.preview_path = ""
        segment.kind = segment.role = "text"
        segment.media_duration_frames = segment.trim_start = None
        segment.shot_trimmed = False
        segment.artwork_prompt = segment.artwork_status = ""
        segment.artwork_target_role = "start"
        clear_archived_source(segment)
        self.mark_dirty()
        self.refresh_timeline(self.timeline.currentRow())
        self.statusBar().showMessage("Converted to text segment; prompt and timing preserved")

    def export_selected_segment(self) -> None:
        segment = self.current_segment()
        if not segment:
            return
        row = max(0, self.timeline.currentRow()) + 1
        self.export_segment(segment,row)

    def export_segment(self,segment: Segment,row: int) -> None:
        suffix = segment_media_suffix(segment)
        target = self.next_export_path(f"{self.current_project_name} - Segment {row:02d}{suffix}")
        self.start_disk_job(_export_segment_source, (copy.deepcopy(segment), target), lambda _result: self.record_export(target),
                            lambda message: self.export_failed(target, message), serialized=True)

    def replace_selected(self) -> None:
        if self.linked_group():
            return
        segment = self.current_segment()
        if not segment:
            return
        paths = choose_media_files(self, False, self.settings.value("last_media_dir", str(Path.home())))
        if not paths:
            return
        path = paths[0]
        self.settings.setValue("last_media_dir", str(Path(path).parent))
        self.replace_timeline_media([path], self.timeline.currentRow())

    def delete_selected(self) -> None:
        if self.linked_group():
            return
        if self.prompt_only_workspace:
            return
        row = self.timeline.currentRow()
        if 0 <= row < len(self.segments):
            self.segments.pop(row)
            self.mark_dirty()
            self.refresh_timeline(max(0, row - 1))

    def delete_by_id(self, segment_id: str) -> None:
        row = next((index for index, segment in enumerate(self.segments) if segment.id == segment_id), -1)
        if row >= 0 and not self.linked_group(self.segments[row].render_group):
            self.segments.pop(row)
            self.mark_dirty()
            self.refresh_timeline(max(0, row - 1))

    def open_interactive_help(self):
        from .onboarding import open_manual
        open_manual()

    def show_onboarding(self):
        from .onboarding import OnboardingWizard
        wizard = getattr(self, "onboarding_wizard", None)
        if wizard and wizard.isVisible(): wizard.raise_(); return
        self.onboarding_wizard = OnboardingWizard(self)
        self.onboarding_wizard.show()

    def maybe_show_onboarding(self):
        if (not self.settings.value("onboarding/seen", False, bool)
                and not self.settings.contains("provider") and not self.settings.contains("last_project_id")):
            self.show_onboarding()

    def open_settings(self) -> None:
        if SettingsDialog(self.settings, self).exec():
            self.timeline_keys.reload()
            value = self.settings.value("ui_text_scale", 100, int)
            self.ui_scale_spin.blockSignals(True)
            self.ui_scale_spin.setValue(value)
            self.ui_scale_spin.blockSignals(False)
            self._apply_theme()
            self.update_provider_button()
            self.rebuild_project_filter_buttons()
            self.refresh_project_library()
            self.render_queue_panel.reload_status_tags()
            self.render_quality.set_sampling_steps(load_profile(self.settings)['video_steps'])
            self.refresh_group_status_colors()
            self.render_queue_panel.refresh()
            self.refresh_segment_resolution_badges()

    def set_render_sampling_steps(self, steps):
        profile=load_profile(self.settings)
        profile['video_steps']=int(steps)
        save_profile(self.settings,profile)

    def set_ui_text_scale(self, value: int) -> None:
        value = max(75, min(200, value))
        self.settings.setValue("ui_text_scale", value)
        self._apply_theme()

    def update_spoken_dialog_controls(self, checked: bool) -> None:
        self.update_spoken_dialog_visibility()
        self.speaker_language.setEnabled(checked)
        self.speaker_accent.setEnabled(checked)
        self.mark_dirty()

    def build_director_request(self, *, include_requested_length: bool = True) -> str:
        """Compose focused planning controls into the authoritative model request."""
        lines = []
        creative_intent = self.intent.toPlainText().strip()
        if creative_intent:
            lines.append(creative_intent)
        if self.unified_workspace and self.hdr.isChecked():
            lines.append("HDR: preserve a high dynamic range cinematic look and visible highlight and shadow detail.")
        if not self.unified_workspace and not self.workspace_definition.get("global_prompt", True):
            lines.append("This workspace uses per-segment prompts only. Return an empty globalPrompt and keep required continuity in each segment prompt.")
        if not self.workspace_definition.get("audio_generation", True):
            lines.append("This workspace does not generate audio. Omit sound, music, speech and dialogue generation instructions.")
        requested_length = self.requested_length.value()
        if include_requested_length and requested_length > 0:
            if len(self.segments) == 1:
                item_label = "single text-only segment" if self.segments[0].kind == "text" else "single-frame sequence"
                lines.append(
                    f"Requested total sequence length: {requested_length:.1f} seconds. "
                    f"Because this is a {item_label}, return this exact duration for its one segment."
                )
            else:
                lines.append(
                    f"Requested total sequence length: {requested_length:.1f} seconds. "
                    "Distribute this duration across the supplied segments according to action complexity; the returned segment durations must add up to exactly this total."
                )
        if self.spoken_dialog.isChecked():
            context_default = "(Image/context provided)"
            language = self.speaker_language.currentText().strip() or context_default
            accent = self.speaker_accent.currentText().strip() or context_default
            lines.append(f"Speaker language selection: {language}. Speaker accent selection: {accent}.")
            if language.casefold() == context_default.casefold():
                lines.append(
                    "Determine the spoken language only from reliable context explicitly visible in the image or stated in Director's Intent, such as readable language or an unambiguous setting; otherwise use a culturally neutral language appropriate to the request."
                )
            if accent.casefold() == context_default.casefold():
                lines.append(
                    "Determine the accent only from reliable explicit context, never from physical appearance alone; when context is insufficient, use a neutral natural accent for the selected language."
                )
            lines.append(
                "In every Spoken Dialog clause, state the selected or context-supported language and accent directly beside the quoted words. Do not leave language or accent inference to the video model, and avoid stereotypes or caricature."
            )
        return "\n\n".join(lines)

    def build_refinement_request(self) -> str:
        lines = [self.build_director_request(include_requested_length=False)]
        lines.append(
            "SFX option is ON: preserve and improve the selected prompt's required `SFX:` clause."
            if self.sfx.isChecked() else
            "SFX option is OFF: do not invent a new SFX clause, but do not delete deliberate existing prompt content."
        )
        lines.append(
            "Spoken Dialog option is ON: preserve or improve appropriate `Spoken Dialog:` wording, explicit language and accent, performance, and accurate lip-sync direction."
            if self.spoken_dialog.isChecked() else
            "Spoken Dialog option is OFF: do not invent new spoken dialog, but do not delete deliberate existing prompt content."
        )
        return "\n\n".join(line for line in lines if line)

    def ai_credentials(self, *, interactive=True) -> tuple[str, str, object] | None:
        override = getattr(self, '_effect_ai_choice', None) or {}
        provider = override.get('provider') or self.settings.value("provider", "gemini")
        if provider == "local":
            network = getattr(self, 'network_render', None)
            if network and network.target:
                model = network.target.get('profile', {}).get('llm_model')
                if model:
                    return "local", model, {'remote_writer': copy.deepcopy(network.target)}
                if interactive:
                    self.statusBar().showMessage('Configure the writing model on ' + network.target['name'], 8000)
                return None
            profile = load_profile(self.settings)
            try: validate_profile(profile, "text")
            except ValueError:
                if not interactive:return None
                self.open_settings()
                profile = load_profile(self.settings)
                try: validate_profile(profile, "text")
                except ValueError: return None
            return "local", profile["llm_model"], profile
        if provider == "chatgpt":
            profile = self.chatgpt_auth.active_profile()
            model = str(override.get('model') or self.settings.value("chatgpt_model", ""))
            if not (profile and profile["connected"] and profile["enabled"] and model):
                if not interactive:return None
                self.open_settings()
                profile = self.chatgpt_auth.active_profile()
                model = str(override.get('model') or self.settings.value("chatgpt_model", ""))
            if not (profile and profile["connected"] and profile["enabled"] and model):
                return None
            # Access tokens are refreshed by the AI worker to avoid blocking Qt.
            return provider, model, self.chatgpt_auth
        key = self.session_keys.get(provider) or self.settings.value(f"{provider}_key", "")
        if not key:
            if not interactive:return None
            self.open_settings()
            key = self.session_keys.get(provider) or self.settings.value(f"{provider}_key", "")
        if not key:
            return None
        return provider, (
            override['model'] if override.get('model') else
            self.settings.value("openai_model", "gpt-5.4-mini") if provider == "openai"
            else self.settings.value("gemini_model", GEMINI_MODELS[0])
        ), key

    def finish_prompt_reviews(self) -> None:
        structured = getattr(getattr(self, 'prompt_surface', None), 'structured', None)
        if structured is not None:
            structured.finish_reviews()
        review = getattr(self, "paragraph_review", None)
        if review is not None:
            review.finish()

    def make_quick_fix_button(self, accessible_name: str, editor: str) -> QPushButton:
        button = QPushButton("Quick Fix")
        button.setObjectName("quickFixAction")
        button.setAccessibleName(accessible_name)
        button.setToolTip("Insert a saved instruction and refine this editor only")
        menu = QMenu(button)
        menu.aboutToShow.connect(lambda: self.populate_quick_fix_menu(menu, editor))
        button.setMenu(menu)
        return button

    def quick_fix_available(self, editor: str) -> bool:
        if self.ai_busy or self.workspace_engine == "shot_sequence":
            return False
        if editor == "segment":
            segment = self.current_segment()
            return not self.prompt_only_workspace and segment is not None and bool(segment.prompt.strip())
        if editor == "unified":
            text = self.minimax_prompt_text if self.unified_workspace else self.global_prompt.toPlainText()
            return bool(text.strip()) and (bool(self.segments) or self.prompt_only_workspace)
        return False

    def populate_quick_fix_menu(self, menu: QMenu, editor: str) -> None:
        menu.clear()
        for index, (category, presets) in enumerate(preset_groups([e for e in load_effects(self.settings) if e.get("show_in_menu") and e.get("prompt")], editor)):
            if index:
                menu.addSeparator()
            heading = menu.addAction(category)
            heading.setEnabled(False)
            for preset in presets:
                action = menu.addAction(preset["name"])
                action.setToolTip(preset["prompt"])
                action.setEnabled(self.quick_fix_available(editor))
                action.triggered.connect(lambda _=False, value=preset: self.apply_quick_fix(value, editor))
        if menu.actions():
            menu.addSeparator()
        menu.addAction(MENU_TEXT['mainwindow_instructions_effects'], lambda: self.open_effects_library(editor))
        menu.setToolTipsVisible(True)

    def edit_quick_fixes(self) -> None:
        self.open_effects_library("segment")

    def apply_library_effect(self, entry, editor):
        if hasattr(self, 'prompt_surface'):
            self.prompt_surface.select(editor)
        self.apply_quick_fix({**entry, "prompt": refinement(entry)}, editor)

    def open_effects_library(self, editor="segment"):
        self.effects_dock.show()
        self.effects_dock.raise_()

    def apply_quick_fix(self, preset: dict, editor: str) -> None:
        if self.linked_group():
            return
        previous = getattr(self, '_effect_ai_choice', None)
        self._effect_ai_choice = preset.get('refinement_model')
        try:
            self._apply_quick_fix(preset, editor)
        finally:
            self._effect_ai_choice = previous

    def _apply_quick_fix(self, preset: dict, editor: str) -> None:
        instruction = str(preset.get("prompt") or "").strip()
        if (preset.get("target") not in (editor, "both") or not instruction
                or not self.quick_fix_available(editor)):
            return
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        if editor == "segment":
            self.prompt_scope.setCurrentIndex(self.prompt_scope.findData("segment"))
            target = self.intent_segment_prompt if self.unified_workspace else self.segment_prompt
        else:
            target = self.unified_prompt if self.unified_workspace else self.global_prompt
        baseline = target.toPlainText()
        cursor = QTextCursor(target.document())
        cursor.movePosition(QTextCursor.MoveOperation.End if editor == "segment" else QTextCursor.MoveOperation.Start)
        if editor == "segment":
            cursor.insertText("\n\n")
        insert_note(target, cursor, "/refine-global", instruction)
        if editor == "segment":
            self.refine_selected_prompt()
        else:
            if self.unified_workspace:
                self.refine_minimax_prompt()
            else:
                self.prompt_surface.run_shared_production(True)
        if self.ai_busy:
            # Review the prose change, not deletion of the injected instruction.
            self.ai_review_baseline = baseline

    def set_ai_controls_enabled(self, enabled: bool) -> None:
        if not enabled:
            self.reject_segment_prompt_review()
        self.ai_busy = not enabled
        if hasattr(self, 'narrative_panel'):
            self.narrative_panel.generate.setEnabled(enabled)
            self.narrative_panel.refine.setEnabled(enabled)
        self.update_sync_timeline_enabled()
        # While streaming, every text source and timeline mutation control is
        # locked. Viewing/scrolling the timeline is still allowed.
        for editor in (self.unified_prompt, self.segment_prompt,
                       self.global_prompt, self.intent, self.intent_segment_prompt):
            editor.setReadOnly(not enabled)
        for widget in (self.prompt_scope, self.project_type_combo, self.duration_spin,
                       self.start_button, self.end_button, self.voice_options_button, self.requested_length,
                       self.timeline_approve_all, self.timeline_deny_all,
                       self.add_tile, self.add_text_tile, self.insert_blend_video_tile, self.timeline_context_tile,
                       self.hdr, self.sfx, self.spoken_dialog, self.reduce_music,
                       self.output_width, self.output_height, self.canvas_selector, self.references_button):
            widget.setEnabled(enabled)
        self.insert_blend_video_tile.setEnabled(enabled and not getattr(self,'_blend_video_importing',False))
        self.timeline.setDragEnabled(enabled)
        self.timeline.setAcceptDrops(enabled)
        for row in range(self.timeline.count()):
            card = self.timeline.itemWidget(self.timeline.item(row))
            if isinstance(card, SegmentCard):
                card.resize_handle.setEnabled(enabled and self.timeline_boundary_available(row))
                card.review_accept.setEnabled(enabled)
                card.review_reject.setEnabled(enabled)
                for button in card.findChildren(QPushButton, "tileDelete"):
                    button.setEnabled(enabled)
        if enabled:
            self.update_summary()
        segment = self.current_segment()
        self.refine_timing_button.setEnabled(enabled and not self.prompt_only_workspace and bool(segment))
        self.update_refine_prompt_enabled()
        target = getattr(self, "ai_request_editor", None)
        if not hasattr(self, "ai_request_editor"):
            target = self.unified_prompt if self.unified_workspace else self.segment_prompt
        if self.minimax_panel:
            self.minimax_panel.set_busy(not enabled, show_progress=target is self.unified_prompt)
        if target is self.intent and not enabled:
            self.director_ai_marquee.begin(getattr(self, "ai_request_activity", "✦ AI working…"))
        else:
            self.director_ai_marquee.finish()
        self.sync_segment_ai_banner()
        self.refresh_primary_ai_action()

    def ai_editor_target(self, operation):
        """Choose the editor that owns streaming, progress, and final approvals."""
        if operation is refine_editor_text:
            if self.ai_refinement_scope == "segment":
                return (self.intent_segment_prompt if self.unified_workspace else self.segment_prompt), "segment", 0
            return (self.unified_prompt if self.unified_workspace else self.global_prompt), "unified", 0
        if (hasattr(self, 'prompt_surface') and not self.unified_workspace
                and self.prompt_surface.scope.currentData() == 'unified'
                and operation in {generate_global_direction, refine_shared_production_prompt}):
            return self.global_prompt, 'unified', 0
        if operation in {
            generate_combined, sync_combined_from_timeline,
            build_minimax_h3_prompt, build_minimax_h3_reference_prompt,
            refine_minimax_h3_prompt, refine_minimax_h3_reference_prompt,
            refine_minimax_text_prompt, build_generic_prompt, refine_generic_prompt,
        } and self.unified_workspace:
            if hasattr(self, 'prompt_surface'):
                self.prompt_surface.select('unified')
            return self.unified_prompt, "unified", 0
        if operation in {refine_segment_prompt, generate_segment_prompt, refine_generic_segment, refine_timing, divide_segment_prompt}:
            if self.unified_workspace:
                self.prompt_scope.setCurrentIndex(self.prompt_scope.findData("segment"))
            if hasattr(self, 'prompt_surface'):
                self.prompt_surface.select('segment')
            return (self.intent_segment_prompt if self.unified_workspace else self.segment_prompt), "segment", 0
        if operation in {refine_global_prompt, generate_global_direction, refine_sequence_prompts,
                         build_prompts, build_generic_segments}:
            kind = "global" if self.prompt_scope.currentData() == "global" else "segment"
            target = (self.intent if kind == "global" else self.intent_segment_prompt) if self.unified_workspace else self.segment_prompt
            if hasattr(self, 'prompt_surface') and kind == 'global':
                target = self.intent
            return target, kind, max(0, self.timeline.currentRow()) if kind == "segment" else 0
        return None, "unified", 0

    def start_ai_worker(self, operation, args: tuple, activity: str, finished, show_main_overlay: bool = True,
                        *, review_text: bool = True, refinement_scope=None, refinement_intent="",
                        preserve_segment_timing=False) -> None:
        if self.ai_busy:
            return
        if not self.current_project_id:
            self.initialize_empty_library_project(None)
            if not self.current_project_id:return
            self.save_library_project(automatic=True)
        if refinement_scope is None:
            if operation in {refine_segment_prompt, refine_generic_segment}:
                refinement_scope = 'segment'
            elif operation in {refine_global_prompt, refine_sequence_prompts}:
                refinement_scope = 'global'
            elif operation in {refine_minimax_h3_prompt, refine_minimax_h3_reference_prompt,
                               refine_generic_prompt, refine_minimax_text_prompt}:
                refinement_scope = 'unified'
        self.ai_refinement_scope = refinement_scope
        self.ai_text_only = operation is refine_editor_text
        self.ai_refinement_intent = refinement_intent
        self.ai_request_effect_choice = copy.deepcopy(getattr(self, '_effect_ai_choice', None))
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        target, kind, selected_index = self.ai_editor_target(operation)
        self.ai_request_editor = target
        self.ai_request_activity = activity
        self.pending_prompt_request = self.prompt_proposal_target(operation)
        if self.pending_prompt_request is not None:
            self.pending_prompt_request['preserve_timing'] = preserve_segment_timing
        self.ai_review_text = review_text
        self.ai_review_baseline = (self.minimax_prompt_text if target is self.unified_prompt
                                   else target.toPlainText() if target is not None else "")
        self.ai_review_segment_id = self.current_segment().id if kind == "segment" and self.current_segment() else None
        if refinement_scope:
            self.prompt_surface.refinement_toasts[refinement_scope][0].hide()
        retries = self.settings.value("api_retries", 2, int)
        retry_cooldown = self.settings.value("api_retry_cooldown", 10, int)
        self.set_ai_controls_enabled(False)
        from .unified_sections import write_unified_section
        self.ai_activity_title = (
            activity if operation is write_unified_section else
            "Refine text only" if self.ai_text_only else
            "Project narrative" if operation.__name__ == "write_narrative" else
            "Reference reassessment" if getattr(operation, "__name__", "") == "reassess_references" else
            "Generic Generate" if operation in {build_generic_prompt, build_generic_segments} else
            "Generic Refine" if operation in {refine_generic_prompt, refine_generic_segment} else
            "Magic Build" if operation is build_prompts else
            "MiniMax H3 Reference Generate" if operation is build_minimax_h3_reference_prompt else
            "MiniMax H3 Frame Generate" if operation is build_minimax_h3_prompt else
            "MiniMax H3 Reference Refine" if operation is refine_minimax_h3_reference_prompt else
            "MiniMax H3 Frame Refine" if operation is refine_minimax_h3_prompt else
            "Prompt refinement" if operation is refine_minimax_text_prompt else
            "MiniMax Timeline Sync" if operation is sync_timeline_to_prompt else
            "MiniMax Combined Sync" if operation is sync_combined_from_timeline else
            "Selected Segment Generate" if operation is generate_segment_prompt else
            "Segment Split" if operation is divide_segment_prompt else
            "Timeline Timing" if operation is plan_sequence_timing else
            "Global Direction Generate" if operation is generate_global_direction else
            "Sequence-Wide Magic Build Refine" if operation is refine_sequence_prompts else
            "Refine Timing" if operation is refine_timing else
            "Refine Prompt"
        )
        self.ai_activity_in_minimax = not show_main_overlay
        # Never cover the real prompt editor with a duplicate streaming window.
        # All text edits animate inline; reasoning is in a dockable side panel.
        self.magic_overlay.hide_overlay()
        from .group_prompt_context import snapshot as prompt_context_snapshot, fingerprint as prompt_context_fingerprint, GROUP_PROMPT_CONTEXT
        group_targets=None
        if args and isinstance(args[0],list) and args[0] and all(isinstance(item,Segment) for item in args[0]):
            group_targets=list(dict.fromkeys(item.render_group for item in args[0]))
            if kind=='segment' and self.current_segment() is not None:group_targets=[self.current_segment().render_group]
        use_context=group_targets is not None and not any(word in operation.__name__ for word in ('timing','definition'))
        context_segments=([self.current_segment().id] if kind=='segment' and self.current_segment() is not None
                          else [item.id for item in args[0]] if group_targets is not None else None)
        self.ai_request_group_segment_ids=context_segments
        continuity_context=prompt_context_snapshot(self,group_targets,context_segments) if use_context else None
        self.ai_request_group_targets=group_targets if continuity_context else None
        self.ai_request_group_fingerprint=prompt_context_fingerprint(continuity_context)
        instructions = copy.deepcopy(self.workspace_definition.get("generation_prompts", {}))
        from .effects_library import active_instructions
        if target is not None and operation is not refine_timing:
            instructions['_active'] = active_instructions(self.settings, refinement_scope or kind)
        if not self.unified_workspace or self.prompt_only_workspace:
            from .output_templates import layout_for
            instructions['output_layout'] = layout_for(self.workspace_definition)
        instruction_engine = self.workspace_engine if self.workspace_engine in {"minimax_frames", "minimax_references"} else None
        instruction_kind = "refine" if "refine" in operation.__name__ or "reassess" in operation.__name__ else "generate"
        maximum_shots = shot_limit(self.workspace_definition)
        from .output_templates import ACTIVE_OUTPUT, request_context
        template_context = (request_context(self.workspace_definition, self.prompt_surface.structured.segments(),
                            self.prompt_surface.structured.subjects())
                            if self.unified_workspace and not self.prompt_only_workspace
                            and ((self.ai_text_only and kind == "unified") or operation in {
                                build_minimax_h3_prompt, build_minimax_h3_reference_prompt,
                                refine_minimax_h3_prompt, refine_minimax_h3_reference_prompt,
                                build_generic_prompt, refine_generic_prompt, generate_combined,
                                sync_combined_from_timeline}) else None)
        from .project_saves import name_origin
        naming=None
        meta=self.current_library_metadata()
        if operation is not write_unified_section and not self.ai_text_only and meta and name_origin(meta)=='placeholder' and not any(word in operation.__name__ for word in ('timing','definition','reassess')):
            baseline=copy.deepcopy(self.capture_workspace_state())
            naming=dict(project_id=self.current_project_id,revision=int(meta.get('nameRevision') or 0),baseline=baseline,
                context=json.dumps(dict(globalPrompt=baseline.get('globalPrompt'),directorIntent=baseline.get('directorIntent'),
                    unified=baseline.get('minimaxPrompt'),segments=[dict(name=item.name,prompt=item.prompt) for item in baseline.get('segments',[])]),ensure_ascii=False))
        def workspace_operation(*values):
            from .project_naming import ACTIVE_NAME,NamedResult
            naming_token=ACTIVE_NAME.set(naming)
            continuity_token=GROUP_PROMPT_CONTEXT.set(continuity_context)
            output_token = ACTIVE_OUTPUT.set(template_context)
            from .prompt_templates import WORKSPACE_ENGINE, WORKSPACE_OPERATION
            engine_token = WORKSPACE_ENGINE.set(instruction_engine)
            kind_token = WORKSPACE_OPERATION.set(instruction_kind)
            token = WORKSPACE_INSTRUCTIONS.set(instructions)
            shot_token = SHOT_COUNT_LIMIT.set(maximum_shots)
            from time import monotonic
            buffered = []
            buffered_kind = None
            flushed_at = monotonic()

            def flush():
                nonlocal flushed_at
                if buffered:
                    worker.signals.stream.emit(buffered_kind, ''.join(buffered))
                    buffered.clear()
                    flushed_at = monotonic()

            def stream(kind, text):
                nonlocal buffered_kind
                if kind not in {'output', 'reasoning'}:
                    flush()
                    worker.signals.stream.emit(kind, text)
                    return
                if kind != buffered_kind:
                    flush()
                    buffered_kind = kind
                buffered.append(text)
                if monotonic() - flushed_at >= .045:
                    flush()

            stream_token = STREAM_SINK.set(stream)
            try:
                result=operation(*values)
                return NamedResult(result,naming) if naming is not None else result
            finally:
                flush()
                ACTIVE_NAME.reset(naming_token)
                STREAM_SINK.reset(stream_token)
                SHOT_COUNT_LIMIT.reset(shot_token)
                WORKSPACE_INSTRUCTIONS.reset(token)
                WORKSPACE_ENGINE.reset(engine_token)
                WORKSPACE_OPERATION.reset(kind_token)
                ACTIVE_OUTPUT.reset(output_token)
                GROUP_PROMPT_CONTEXT.reset(continuity_token)
        if operation.__name__ == 'write_narrative':
            retries = 0  # Each narrative request handles its own validation retry.
        worker = MagicWorker(workspace_operation, args, retries, retry_cooldown, activity)
        # Internal/custom worker calls may legitimately have no model args.
        model = (
            str(args[4]) if getattr(operation, '__name__', '') == 'generate_definitions' else
            str(args[4]) if getattr(operation, '__name__', '') == 'reassess_references' else
            str(args[5]) if operation is divide_segment_prompt else
            str(args[1]) if len(args) >= 2 and isinstance(args[0], str) else
            str(args[2]) if len(args) >= 3 else
            "Background task"
        )
        self.active_live_panel = self.reasoning_dock.begin(activity, model, title=self.ai_activity_title)
        self.active_live_panel.before = self.ai_review_baseline
        self.active_live_panel.surface = (kind, selected_index)
        if review_text and target is not None and target.isVisible():
            # Save the authoritative text before any temporary red diff is shown.
            self.inline_typing.start(target, self.ai_review_baseline, kind, selected_index)
        worker.signals.stream.connect(self.ai_stream_received)
        worker.signals.progress.connect(self.magic_progress)
        self.ai_request_workspace = (self.workspace_revision, self.current_project_id, self.project_type)
        self.ai_finished_callback = finished
        # Bound QObject receivers keep all UI updates on the main Qt thread.
        worker.signals.finished.connect(self.ai_result_received)
        worker.signals.failed.connect(self.ai_failure_received)
        self._writing_activity = self.task_activity.begin("Writing", self.ai_activity_title)
        self.task_activity.update_task(self._writing_activity, {"kind": "started", "message": activity})
        self.thread_pool.start(worker)

    def start_render_worker(self, *args, **options):
        # Long-running renders must leave the media pool free to stage inputs.
        slots = len(self.render_queue.running_jobs)
        if slots > self.render_pool.maxThreadCount():
            self.render_pool.setMaxThreadCount(slots)
        self.start_disk_job(*args, **options, pool=self.render_pool, allow_close_on_error=True, activity=False)

    def start_disk_job(self, operation, args: tuple, finished, failed, *, serialized: bool = False, progress=None, cancel=None, allow_close_on_error=False, activity=None, pool=None) -> None:
        """Execute filesystem work without touching widgets outside the GUI thread."""
        job_name = getattr(operation, "__name__", "")
        destination = next((Path(value) for value in args if isinstance(value, (str, Path))
                            and str(value) in self._reserved_exports), None)
        task = None
        if hasattr(self, "task_activity") and activity is not False and job_name not in SYSTEM_JOBS:
            if activity is None:
                if destination:
                    activity = ("Export", destination.name)
                else:
                    activity = JOB_LABELS.get(job_name, ("Background", job_name.strip("_").replace("_", " ").capitalize() or "Work in progress"))
            task = self.task_activity.begin(*activity, export_path=str(destination) if destination else "", disk=True)
        if destination and operation is shutil.copy2:
            operation = copy_with_progress
        callbacks = BackgroundCallbacks(self, finished, failed, progress, allow_close_on_error, task, cancel)
        worker = BackgroundWorker(operation, args, cancel, signals_parent=callbacks)
        callbacks.worker_done = worker.done
        self._pending_disk_jobs += 1
        worker.signals.finished.connect(callbacks.on_finished)
        worker.signals.failed.connect(callbacks.on_failed)
        worker.signals.local_event.connect(callbacks.on_local_event)
        if pool is None:
            pool = self.disk_pool if serialized else self.media_pool
        if job_name in {"opening_timeline", "read_project", "prepare_project_open"}:
            pool = self.project_open_pool
        pool.start(worker)

    def ai_request_is_current(self) -> bool:
        return getattr(self, "ai_request_workspace", None) == (self.workspace_revision, self.current_project_id, self.project_type)

    def discard_obsolete_ai_result(self) -> None:
        if getattr(self, "active_live_panel", None) is not None:
            self.reasoning_dock.completed_page(self.active_live_panel, "Discarded")
        self.inline_typing.finish()
        self.ai_plan_stream_active = False
        if hasattr(self, "_ai_plan_timer"):
            self._ai_plan_timer.stop()
        self._clear_ai_timeline_preview()
        self.set_ai_controls_enabled(True)
        self.magic_overlay.hide_overlay()
        self.statusBar().showMessage("AI result discarded because the project or workflow changed.")

    def _flush_ai_plan_preview(self) -> None:
        if not getattr(self, "ai_plan_stream_active", False):
            return
        records = completed_stream_records(self.ai_plan_raw)
        if len(records) != getattr(self, "ai_plan_record_count", 0):
            self.ai_plan_record_count = len(records)
            self.preview_ai_timeline_operations(
                stream_operations(self.ai_segment_snapshot, self.ai_plan_raw)
            )

    def ai_stream_received(self, kind: str, text: object) -> None:
        if not self.ai_request_is_current():
            return
        pane = getattr(self, "active_live_panel", None)
        if pane is not None:
            pane.receive_stream(kind, text)
            if kind == "reasoning" and text and not self.reasoning_dock.isVisible():
                self.reasoning_dock.show()
        if kind in ("inputs", "usage"): return
        self.inline_typing.receive(kind, text)
        if kind == "reset" and getattr(self, "ai_plan_stream_active", False):
            # An automatic format repair is a fresh provider stream. Do not
            # concatenate its JSON with the previous incomplete reply.
            self.ai_plan_raw = ""
            self.ai_plan_record_count = 0
            if hasattr(self, "_ai_plan_timer"):
                self._ai_plan_timer.stop()
            self._clear_ai_timeline_preview()
        if kind == "output" and getattr(self, "ai_plan_stream_active", False):
            self.ai_plan_raw += text
            if '"segments"' in self.ai_plan_raw and not self._ai_plan_timer.isActive():
                self._ai_plan_timer.start()

    def segment_review_decided(self,editor,approved):
        from .diff_review import approve_corresponding_section
        approve_corresponding_section(self,editor,approved)

    def prompt_proposal_target(self, operation):
        text_only = operation is refine_editor_text
        project = self.current_project_id
        workspace = self.project_type
        segment = self.current_segment()
        if segment and ((text_only and self.ai_refinement_scope == "segment") or
                        operation in {refine_segment_prompt, refine_generic_segment, generate_segment_prompt}):
            return dict(project=project, workspace=workspace, segment=segment.id,
                        before=(segment.prompt, segment.image_prompt, segment.duration, segment.render_group),
                        generate=operation is generate_segment_prompt, preserve_timing=False)
        if not self.prompt_only_workspace and (
                (text_only and self.unified_workspace and self.ai_refinement_scope == "unified") or
                operation in {refine_minimax_h3_prompt, refine_minimax_h3_reference_prompt, refine_generic_prompt}):
            from .output_templates import layout_for
            panel = self.prompt_surface.structured
            panel.refresh()
            segments = panel.segments()
            return dict(project=project, workspace=workspace, group=self._active_render_group,
                        baseline=dict(panel.review_snapshot()),
                        layout=layout_for(self.workspace_definition), segments=copy.deepcopy(segments),
                        subjects=copy.deepcopy(panel.subjects()),
                        direction=None if text_only else copy.deepcopy(getattr(self, "minimax_direction_sources", None)),
                        references=copy.deepcopy(self.active_reference_images()))
        return None

    def sync_segment_ai_banner(self):
        if not hasattr(self, 'segment_ai_marquee'):
            return
        request = getattr(self, 'pending_prompt_request', None)
        segment = self.current_segment()
        if (self.ai_busy and request and segment and request.get('segment') == segment.id
                and (request['project'], request['workspace']) == (self.current_project_id, self.project_type)):
            self.segment_ai_marquee.begin("✦ Generating segment…" if request['generate'] else "✦ Refining segment…")
        else:
            self.segment_ai_marquee.finish()

    def store_prompt_proposal(self, request, result):
        from .prompt_proposals import proposal_parts
        from .output_templates import layout_for, parse_rendered
        project = request['project']
        current = project == self.current_project_id
        session = self.project_sessions.get(project, {})
        state = session.get('state', {})
        segments = self.segments if current else state.get('segments', [])
        if request['workspace'] != (self.project_type if current else state.get('projectType')):
            return False
        if 'segment' in request:
            target = next((item for item in segments if item.id == request['segment']), None)
            if target is None or (target.prompt, target.image_prompt, target.duration, target.render_group) != request['before']:
                return False
            after = consume_global_refinements(str(result['prompt']))
            if after == target.prompt:
                return False
            target.pending_prompt_change = dict(parts=proposal_parts(target.prompt, after),
                image_prompt=str(result.get('imagePrompt') or target.image_prompt).strip(),
                original_image_prompt=target.image_prompt, original_duration=target.duration,
                duration=None if request['preserve_timing'] else result.get('duration'))
        else:
            definition = self.workspace_definition if current else state.get('workspaceDefinition', {})
            if layout_for(definition) != request['layout']:
                return False
            live = {item.id: (item.prompt, item.duration) for item in segments if item.render_group == request['group']}
            if live != {item.id: (item.prompt, item.duration) for item in request['segments']}:
                return False
            body = consume_global_refinements(result, preserve_spacing=True)
            parsed = parse_rendered(body, request['layout'], request['segments'], request['subjects'])
            if not parsed:
                return False
            states = self.prompt_template_states if current else state.get('promptTemplateStates', {})
            draft = states.get(f"{request['workspace']}:{request['group']}")
            if draft is None:
                return False
            fields = {'global': draft.get('global', ''), **draft.get('subjects', {}), **draft.get('prompts', {})}
            fields.update({f'field:{key}': value for key, value in draft.get('fields', {}).items()})
            proposals = {key: proposal_parts(before, parsed[key]) for key, before in request['baseline'].items()
                         if key in parsed and before != parsed[key] and fields.get(key, '') == before}
            if not proposals:
                return False
            if current and request['group'] == self._active_render_group:
                if self.active_reference_images() != request['references']:
                    return False
            draft.setdefault('pending_changes', {}).update(proposals)
            if request.get('direction') is not None:
                draft['pending_change_direction'] = request['direction']
        if current:
            self.mark_dirty()
        else:
            session['dirty'] = True
        return True

    def restore_segment_proposal(self):
        from .prompt_proposals import pending_review, unpack_parts
        segment = self.current_segment()
        if self.ai_busy or segment is None or not segment.pending_prompt_change:
            return
        editor = self.intent_segment_prompt if self.unified_workspace else self.segment_prompt
        if self.paragraph_review.editor is None:
            pending_review(self.paragraph_review, editor, unpack_parts(segment.pending_prompt_change['parts']))

    def save_segment_proposal_decisions(self, editor, parts):
        from dataclasses import asdict
        from .diff_review import reviewed_text
        segment = self.current_segment()
        if editor not in (self.segment_prompt, self.intent_segment_prompt) or segment is None:
            return
        proposal = segment.pending_prompt_change
        if not proposal:
            return
        segment.prompt = reviewed_text(parts, staged=True)
        if any(part.decision == 'pending' for part in parts):
            proposal['parts'] = [asdict(part) for part in parts]
        else:
            segment.pending_prompt_change = None
            if any(part.decision == 'approved' for part in parts):
                if segment.image_prompt == proposal.get('original_image_prompt', segment.image_prompt):
                    segment.image_prompt = proposal.get('image_prompt', segment.image_prompt)
                duration = proposal.get('duration')
                if duration is not None and segment.duration == proposal.get('original_duration', segment.duration):
                    project = self.current_project_id

                    def apply_timing():
                        if self.current_project_id != project or not any(item is segment for item in self.segments):
                            return
                        self.animate_timeline_durations([
                            float(duration) if item is segment else item.duration for item in self.segments
                        ])

                    QTimer.singleShot(0, self, apply_timing)
        self.refresh_text_segment_previews()
        self.mark_dirty()

    def ai_result_received(self, result) -> None:
        proposal = getattr(self, 'pending_prompt_request', None)
        if proposal is not None:
            from .project_naming import NamedResult
            self.pending_prompt_request = None
            self.inline_typing.finish()
            value = result.value if isinstance(result, NamedResult) else result
            stored = self.store_prompt_proposal(proposal, value)
            self.task_activity.finish(getattr(self, "_writing_activity", None),
                                      "Ready for review" if stored else "Complete")
            if getattr(self, "active_live_panel", None) is not None:
                self.active_live_panel.finish(True)
            self.set_ai_controls_enabled(True)
            self.magic_overlay.hide_overlay()
            self.restore_segment_proposal()
            self.prompt_surface.structured.refresh()
            self.statusBar().showMessage(
                "Prompt changes ready for review in the originating project"
                if stored else "No compatible prompt changes to review", 8000)
            return
        self.task_activity.finish(getattr(self, "_writing_activity", None),
                                  "Complete" if self.ai_request_is_current() else "Discarded")
        from .project_naming import NamedResult
        naming=result.naming if isinstance(result,NamedResult) else None
        if isinstance(result,NamedResult):result=result.value
        # Keep the exact pre-generation draft for paragraph-level review.
        review_editor = getattr(self, "ai_request_editor", None)
        review_baseline = getattr(self, "ai_review_baseline", "")
        if review_editor is None and self.inline_typing.active:
            review_editor = self.inline_typing.editor
            review_baseline = self.inline_typing.baseline
        segment_id = getattr(self, "ai_review_segment_id", None)
        if (self.inline_typing.suspended or (segment_id and
                (self.current_segment() is None or self.current_segment().id != segment_id))):
            review_editor = None
        self.inline_typing.finish()
        self.ai_plan_stream_active = False
        if hasattr(self, "_ai_plan_timer"):
            self._ai_plan_timer.stop()
        if not self.ai_request_is_current():
            self.discard_obsolete_ai_result()
            return
        targets=getattr(self,'ai_request_group_targets',None)
        if targets is not None:
            from .group_prompt_context import snapshot as prompt_context_snapshot, fingerprint as prompt_context_fingerprint
            if prompt_context_fingerprint(prompt_context_snapshot(self,targets,getattr(self,'ai_request_group_segment_ids',None)))!=self.ai_request_group_fingerprint:
                self.discard_obsolete_ai_result()
                self.statusBar().showMessage('AI result discarded because its group anchor or earlier source context changed.',9000)
                return
        if getattr(self, "active_live_panel", None) is not None:
            self.active_live_panel.finish(True)
        previous_effect_choice = getattr(self, '_effect_ai_choice', None)
        self._effect_ai_choice = getattr(self, 'ai_request_effect_choice', None)
        try:
            self.ai_finished_callback(result)
        finally:
            self._effect_ai_choice = previous_effect_choice
        if (getattr(self, "ai_review_text", True) and review_editor is not None
                and review_editor.isVisible() and not self.ai_busy
                and self.ai_request_is_current()):
            self._segment_review_context=(self.workspace_revision,self.current_project_id,self.project_type,segment_id or (self.current_segment().id if self.current_segment() else None))
            self.paragraph_review.begin(
                review_editor, review_baseline, review_editor.toPlainText()
            )

        if naming:self.finish_project_naming(naming)

    def finish_project_naming(self,naming):
        from .project_saves import name_origin,payload_from_state
        if self.current_project_id!=naming['project_id']:return
        meta=self.current_library_metadata()
        if not meta or name_origin(meta)!='placeholder' or int(meta.get('nameRevision') or 0)!=naming['revision']:return
        title=naming.get('title')
        if title:
            existing={record.get('name','').casefold() for record in self.library_records() if record.get('id')!=meta['id']}
            name=title;number=2
            while name.casefold() in existing:name=f'{title} ({number})';number+=1
            meta.update(name=name,nameOrigin='ai',nameRevision=naming['revision']+1)
            self.current_project_name=name;self.update_window_title();self.persist_library_metadata(meta)
        # Persist accepted content. Refine proposals remain in their existing review flow.
        reviewing=bool(getattr(self,'timeline_review_pending',None) or self.paragraph_review.pending_count)
        state=copy.deepcopy(naming['baseline'] if reviewing else self.capture_workspace_state())
        self.queue_project_snapshot(meta,payload_from_state(state),state,quiet=True)

    def show_refinement_feedback(self, message="Refinement complete", *, retry=False):
        scope = getattr(self, 'ai_refinement_scope', None)
        if scope is None:
            return False
        action = None
        if retry:
            context = (self.workspace_revision, self.current_project_id, self.project_type)
            segment_id = self.ai_review_segment_id
            intent = self.ai_refinement_intent
            text_only = self.ai_text_only
            retry_combined = self.ai_activity_title == "MiniMax Combined Sync"

            def action():
                if context != (self.workspace_revision, self.current_project_id, self.project_type):
                    return
                if retry_combined:
                    self.sync_combined_from_segments(refinement_scope=scope)
                    return
                if scope == 'segment':
                    row = next((row for row in range(self.timeline.count())
                                if self.timeline.item(row).data(Qt.ItemDataRole.UserRole) == segment_id), None)
                    if row is None:
                        return
                    self.timeline.setCurrentRow(row)
                if text_only:
                    self.prompt_surface.refine_text_only(scope, intent)
                    return
                self.prompt_surface.run_panel(scope, True, intent)
        self.prompt_surface.show_refinement_result(scope, message, action)
        return True

    def ai_failure_received(self, error: str) -> None:
        self.pending_prompt_request = None
        self.task_activity.finish(getattr(self, "_writing_activity", None), "Failed")
        self.inline_typing.finish()
        self.ai_plan_stream_active = False
        if hasattr(self, "_ai_plan_timer"):
            self._ai_plan_timer.stop()
        self._clear_ai_timeline_preview()
        if not self.ai_request_is_current():
            self.discard_obsolete_ai_result()
            return
        if getattr(self, "active_live_panel", None) is not None:
            self.active_live_panel.finish(False)
        if self.show_refinement_feedback(error, retry=True):
            self.global_build_cascade_requested = False
            self.set_ai_controls_enabled(True)
            self.magic_overlay.hide_overlay()
        else:
            self.magic_failed(error)

    def refine_selected_timing(self) -> None:
        if self.linked_group():
            return
        if self.prompt_only_workspace:
            return
        segment = self.current_segment()
        if not segment:
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        provider, model, key = credentials
        row = self.timeline.currentRow()
        self.refinement_segment_id = segment.id
        timeout = self.settings.value("api_timeout", 400, int)
        self.statusBar().showMessage(f"Refining timing for segment {row + 1}…")
        self.start_ai_worker(
            refine_timing,
            (self.segments.copy(), row, provider, model, key, self.build_refinement_request(), self.requested_length.value(), timeout),
            "Analyzing sequence context and refining selected timing…",
            self.refine_timing_finished,
        )

    def retime_all_segments(self) -> None:
        if (self.ai_busy or self.prompt_only_workspace or self.workspace_engine == "shot_sequence"
                or len(self.segments) < 2 or getattr(self, "timeline_review_pending", set())
                or any(item.artwork_status == "generating" for item in self.segments)):
            return
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        target = self.requested_length.value() or self.total_duration()
        maximum = self.maximum_sequence_duration
        if maximum is not None and target > maximum + .000001:
            self.statusBar().showMessage(
                f"Requested {target:.2f}s exceeds this workspace's {maximum:.2f}s limit. Adjust sequence length or workspace settings.", 9000)
            return
        try:
            retimed_segments(self.segments, [item.duration for item in self.segments], target)
        except ValueError as error:
            self.statusBar().showMessage(str(error), 9000)
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        before = copy.deepcopy(self.segments)
        references = copy.deepcopy(self.active_reference_images())
        provider, model, key = credentials
        self.ai_timeline_status.setText("◷ Analyzing all timing…")
        self.ai_timeline_status.show()
        self.start_ai_worker(
            plan_sequence_timing,
            (before, provider, model, key, target, self.build_refinement_request(),
             self.minimax_prompt_text, references, self.settings.value("api_timeout", 400, int)),
            f"Analyzing dialogue, action and shot pacing for {target:.2f}s; timing only…",
            lambda result: self.finish_sequence_timing(before, references, target, result),
            review_text=False,
        )

    def finish_sequence_timing(self, before: list[Segment], references: list, target: float, result: dict) -> None:
        self.set_ai_controls_enabled(True)
        self.ai_timeline_status.hide()
        if ([item.to_dict() for item in self.segments] != [item.to_dict() for item in before]
                or self.active_reference_images() != references):
            self.statusBar().showMessage("Timing proposal discarded because the timeline or references changed. Try again.", 9000)
            return
        try:
            updated = retimed_segments(before, result.get("durations") if isinstance(result, dict) else None, target)
        except ValueError as error:
            self.statusBar().showMessage(str(error), 9000)
            return
        changes = [{"kind": "resize", "id": old.id} for old, new in zip(before, updated)
                   if any(getattr(old, field) != getattr(new, field) for field in TIMING_FIELDS)]
        if not changes:
            self.statusBar().showMessage("Timing already matches this proposal; prompt text preserved.", 7000)
            return
        for item, proposed in zip(self.segments, updated):
            item.trim_start, item.shot_trimmed = proposed.trim_start, proposed.shot_trimmed
        self.animate_timeline_durations([item.duration for item in updated])
        self._start_segment_review(before, self.segments, changes)
        self.timeline_timing_review_ids = {change["id"] for change in changes}
        self._show_segment_review_controls()
        self.update_conditioning_guide()
        self.statusBar().showMessage(
            f"Timing adjusted to {target:.2f}s. Review or revert the timing changes; all prompt text preserved.", 10000)

    def refine_selected_prompt(self, intent: str = "") -> None:
        if self.linked_group():
            return
        if self.ai_busy:
            return
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        if self.prompt_only_workspace:
            self.refine_minimax_prompt()
            return
        if self.prompt_scope.currentData() == "global":
            self.refine_global_direction()
            return
        segment = self.current_segment()
        if not segment:
            return
        # Commit the editor value synchronously before snapshotting the timeline
        # for the background refinement worker.
        segment.prompt = (self.intent_segment_prompt.toPlainText()
                          if self.unified_workspace else self.segment_prompt.toPlainText())
        if not segment.prompt.strip():
            QMessageBox.information(self, "Refine Prompt", "Write or generate a segment prompt before refining it.")
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        provider, model, key = credentials
        row = self.timeline.currentRow()
        self.refinement_segment_id = segment.id
        timeout = self.settings.value("api_timeout", 400, int)
        self.statusBar().showMessage(f"Refining prompt for segment {row + 1}…")
        self.start_ai_worker(
            refine_generic_segment if self.workspace_engine == "generic" else refine_segment_prompt,
            (copy.deepcopy(self.segments), row, provider, model, key, "\n\n".join(filter(None, (self.build_refinement_request(), intent))), self.requested_length.value(), timeout) + ((self.active_reference_images(),) if self.workspace_engine == "generic" else ()),
            "Refining the selected prompt with adjacent-frame context…",
            self.refine_prompt_finished, refinement_intent=intent,
        )

    def refine_global_direction(self) -> None:
        if self.ai_busy or not self.segments:
            return
        current = self.global_prompt.toPlainText()
        if not current.strip():
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        provider, model, key = credentials
        self.global_refinement_snapshot = (current, tuple((s.id, s.duration, s.prompt) for s in self.segments))
        self.start_ai_worker(refine_global_prompt,
                             (copy.deepcopy(self.segments), provider, model, key,
                              self.build_refinement_request(), current,
                              self.settings.value("api_timeout", 400, int)),
                             "Refining global direction and requested sequence timing…",
                             self.refine_global_finished)

    def refine_global_finished(self, result: dict) -> None:
        current = (self.global_prompt.toPlainText(), tuple((s.id, s.duration, s.prompt) for s in self.segments))
        applied = current == getattr(self, 'global_refinement_snapshot', None)
        if not applied:
            self.statusBar().showMessage("Global refinement was not applied because the prompt or timeline changed")
        else:
            self.global_prompt.setPlainText(consume_global_refinements(result['globalPrompt']))
            self.animate_timeline_durations(result['durations'])
            self.refresh_shared_editor()
            self.statusBar().showMessage("Global direction and requested sequence timing refined")
            self.show_refinement_feedback()
        self.set_ai_controls_enabled(True)
        self.magic_overlay.hide_overlay()
        if applied and self.unified_workspace:
            self._generate_minimax_prompt(self.minimax_prompt_mode)

    def refinement_target(self) -> tuple[int, Segment] | None:
        segment_id = getattr(self, "refinement_segment_id", "")
        for index, segment in enumerate(self.segments):
            if segment.id == segment_id:
                return index, segment
        return None

    def refine_timing_finished(self, result: dict) -> None:
        target = self.refinement_target()
        if target:
            index, segment = target
            durations = [item.duration for item in self.segments]
            durations[index] = float(result["duration"])
            self.animate_timeline_durations(durations)
            self.statusBar().showMessage(f"Segment {index + 1} timing refined to {self.segments[index].duration:.2f}s; prompt text unchanged")
        self.set_ai_controls_enabled(True)
        self.magic_overlay.hide_overlay()

    def refine_prompt_finished(self, result: dict, *, preserve_timing=False) -> None:
        target = self.refinement_target()
        if target:
            index, segment = target
            structured = self.prompt_surface.structured
            baseline = structured.review_snapshot() if self.unified_workspace else {}
            segment.prompt = consume_global_refinements(str(result["prompt"]))
            segment.image_prompt = str(result.get("imagePrompt") or segment.image_prompt).strip()
            durations = [item.duration for item in self.segments]
            durations[index] = segment.duration if preserve_timing else float(result["duration"])
            if preserve_timing:
                self.minimax_prompt_text=segment.prompt
                self.store_minimax_draft();self.store_render_group()
            if self.timeline.currentRow() == index:
                self.refresh_segment_prompt_box(index)
            self.refresh_text_segment_previews()
            if not preserve_timing:self.animate_timeline_durations(durations)
            self.statusBar().showMessage(f"Segment {index + 1} prompt refined")
            self.mark_dirty()
        self.set_ai_controls_enabled(True)
        if target:
            structured.refresh()
            if getattr(self, 'ai_refinement_scope', None) == 'segment':
                structured.review_refinement({segment.id: baseline[segment.id]} if segment.id in baseline else {})
            self.show_refinement_feedback()
        self.magic_overlay.hide_overlay()
        # Segment-only actions remain isolated; Global runs the cascade in magic_finished().

    def magic_build(self) -> None:
        if self.linked_group():
            return
        if self.prompt_only_workspace:
            self.refine_minimax_prompt()
            return
        if not self.segments:
            self.add_media()
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        provider, model, key = credentials
        self.statusBar().showMessage("Magic Build is analyzing ordered timeline items…")
        timeout = self.settings.value("api_timeout", 400, int)
        self.start_ai_worker(build_generic_segments if self.workspace_engine == "generic" else build_prompts, (
            self.segments.copy(), provider, model, key,
            self.build_director_request(), self.sfx.isChecked(), self.spoken_dialog.isChecked(), self.hdr.isChecked(), self.reduce_music.isChecked(), timeout,
        ) + ((self.active_reference_images(),) if self.workspace_engine == "generic" else ()), "Analyzing timeline context and directing motion…", self.magic_finished)

    def magic_progress(self, attempt: int, total: int, detail: str) -> None:
        self.task_activity.update_task(getattr(self, "_writing_activity", None), {"kind": "progress", "message": detail})
        if not self.ai_request_is_current():
            return
        if attempt > 1:
            self.statusBar().showMessage(f"{self.ai_activity_title}: {detail} (attempt {attempt}/{total})")
        if getattr(self, "ai_activity_in_minimax", False) and self.minimax_panel:
            action = "Refining" if str(getattr(self, "minimax_operation_kind", "")).startswith("refine_") else "Generating"
            self.minimax_panel.set_busy(
                True, f"{detail}  •  attempt {attempt}/{total}",
                show_progress=getattr(self, "ai_request_editor", None) is self.unified_prompt)
            self.minimax_panel.set_cache_state(f"{action}… attempt {attempt}/{total}")
        else:
            self.magic_overlay.update_attempt(attempt, total, detail)

    def magic_finished(self, result: dict) -> None:
        target_durations = []
        generated_segments = result["segments"]
        for segment, generated in zip(self.segments, generated_segments):
            segment.prompt = str(generated.get("prompt", segment.prompt))
            segment.image_prompt = str(generated.get("imagePrompt") or segment.image_prompt).strip()
            recommended = max(MIN_DURATION, round(float(generated.get("duration", segment.duration)), 2))
            target_durations.append(recommended)
        global_prompt = str(result.get("globalPrompt", "")).strip()
        quality = "(4K, HDR, Realistic)"
        if self.hdr.isChecked() and not global_prompt.startswith(quality):
            global_prompt = f"{quality}\n{global_prompt}"
        if self.reduce_music.isChecked() and "[SOUND]:" not in global_prompt:
            lines = global_prompt.splitlines()
            insertion = 1 if lines and lines[0].strip() == quality else 0
            lines.insert(insertion, "[SOUND]: Ambient environmental room tone matching the visible setting.")
            global_prompt = "\n".join(lines)
        self.global_prompt.setPlainText(global_prompt)
        self.refresh_segment_prompt_box(self.timeline.currentRow())
        current = self.current_segment()
        self.refresh_text_segment_previews()
        self.mark_dirty()
        self.set_ai_controls_enabled(True)
        self.magic_overlay.hide_overlay()
        self.animate_timeline_durations(target_durations)
        cascade = bool(getattr(self, "global_build_cascade_requested", False))
        self.global_build_cascade_requested = False
        self.statusBar().showMessage(
            "Sequence updated; rebuilding combined prompt…" if cascade
            else "Magic Build complete")
        if cascade and self.unified_workspace:
            # A one-way rebuild preserves the sequence JUST produced by Magic
            # Build. Never run another combined-plan rewrite over these edits.
            if getattr(self, 'ai_refinement_scope', None) == 'global':
                self.sync_combined_from_segments(refinement_scope='global')
            else:
                self.sync_combined_from_segments()
        else:
            self.show_refinement_feedback()

    def store_minimax_draft(self) -> None:
        self.minimax_drafts[self.workspace_draft_key] = {
            "prompt": self.minimax_prompt_text,
            "instructions": self.minimax_refinement_instructions,
            "sourceHash": self.minimax_prompt_cache_key,
            "updatedAt": self.minimax_prompt_updated_at,
        }

    def restore_project_type(self, value, drafts) -> None:
        self.minimax_drafts = {
            key: {**{field: str(item.get(field, "")) for field in ("prompt", "instructions", "sourceHash", "updatedAt")}}
            for key, item in (drafts.items() if isinstance(drafts, dict) else [])
            if isinstance(item, dict)
        }
        aliases = {'minimax_frames': 'minimax_official_skill_base', 'minimax_references': 'minimax_official_skill_reference',
                   'minimax_base_guide': 'minimax_official_skill_base', 'minimax_full_reference_guide': 'minimax_official_skill_reference'}
        for old, new in aliases.items():
            old_key = old.removeprefix('minimax_')
            if new not in self.minimax_drafts and old_key in self.minimax_drafts:
                self.minimax_drafts[new] = dict(self.minimax_drafts[old_key])
        legacy = "minimax_" + self.minimax_prompt_mode if self.minimax_prompt_text else "ltx"
        requested = value or legacy
        if requested not in self.workspace_definitions:
            requested = aliases.get(requested, requested)
        self.project_type = requested if requested in self.workspace_definitions else next(iter(self.workspace_definitions), "")
        if self.minimax_prompt_text:
            self.store_minimax_draft()
        if self.unified_workspace:
            self.load_minimax_draft(("frames" if self.workspace_engine == "generic" else self.workspace_engine.removeprefix("minimax_")))
        self.prompt_scope.setCurrentIndex(0 if self.unified_workspace else 1)
        self.sync_reference_panel_visibility()

    def load_minimax_draft(self, mode: str) -> None:
        self.minimax_prompt_mode = mode
        draft = self.minimax_drafts.get(self.workspace_draft_key, {})
        self.minimax_prompt_text = draft.get("prompt", "")
        self.minimax_refinement_instructions = draft.get("instructions", "")
        self.minimax_prompt_cache_key = draft.get("sourceHash", "")
        self.minimax_prompt_updated_at = draft.get("updatedAt", "")

    def project_type_changed(self, _index: int) -> None:
        if not self._loading:
            self.set_project_type(self.project_type_combo.currentData())

    @property
    def workspace_definition(self) -> dict:
        return self.workspace_definitions.get(self.project_type, {})

    @property
    def workspace_engine(self) -> str:
        return self.workspace_definition.get("engine", "ltx")

    @property
    def unified_workspace(self) -> bool:
        return self.workspace_definition.get("prompt_mode") in {"unified", "prompt_only"}

    @property
    def prompt_only_workspace(self) -> bool:
        return self.workspace_definition.get("prompt_mode") == "prompt_only"

    @property
    def supports_untimed_references(self) -> bool:
        references=self.workspace_definition.get('references',{})
        return (self.workspace_engine in {'minimax_references','generic'}
                and bool(references.get('enabled')) and references.get('untimed_slots',0)>0)

    @property
    def has_project_content(self) -> bool:
        return bool(self.audio_panel.clips) or self.workspace_engine == "shot_sequence" or bool(self.segments) or (self.prompt_only_workspace and bool(self.minimax_prompt_text.strip()))

    @property
    def workspace_draft_key(self) -> str:
        return self.minimax_prompt_mode if self.project_type in {"minimax_frames", "minimax_references", "ltx"} else self.project_type

    def reload_workspace_definitions(self, previous_id=None, new_id=None) -> None:
        self.store_minimax_draft()
        old_draft_key = self.workspace_draft_key
        if previous_id == self.project_type and new_id:
            self.project_type = new_id
            if new_id not in {"ltx", "minimax_frames", "minimax_references"} and old_draft_key in self.minimax_drafts:
                self.minimax_drafts[new_id] = self.minimax_drafts.pop(old_draft_key)
        self.workspace_definitions = self.workspace_store.load()
        self.project_type_combo.blockSignals(True)
        self.project_type_combo.clear()
        for key, value in self.workspace_definitions.items():
            self.project_type_combo.addItem(value["name"], key)
        self.project_type_combo.blockSignals(False)
        if self.project_type not in self.workspace_definitions:
            self.project_type = next(iter(self.workspace_definitions), "")
        if self.unified_workspace:
            self.load_minimax_draft(("frames" if self.workspace_engine == "generic" else self.workspace_engine.removeprefix("minimax_")))
        self.workspace_revision += 1
        self.apply_project_type_ui()
        self.mark_dirty()
        if self.workspace_store.errors:
            self.statusBar().showMessage("Some workspace definitions could not be loaded. Review Settings → Workspaces.")

    def save_mode_dock_sizes(self):
        if not hasattr(self, 'timeline_dock') or getattr(self, '_restoring_mode_sizes', False):
            return
        sizes = {dock.objectName(): [dock.width(), dock.height()]
                 for dock in self.findChildren(QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
                 if not dock.isFloating() and not dock.isHidden() and not dock.visibleRegion().isEmpty()}
        if sizes:
            self.settings.setValue('window/modeSizes/' + self.project_type, sizes)

    def restore_mode_dock_sizes(self):
        sizes = self.settings.value('window/modeSizes/' + self.project_type, {})
        if not isinstance(sizes, dict):
            return
        self._restoring_mode_sizes = True
        try:
            for dock in self.findChildren(QDockWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
                size = sizes.get(dock.objectName())
                if not size or dock.isHidden() or dock.isFloating():
                    continue
                area = self.dockWidgetArea(dock)
                if area in (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea):
                    self.resizeDocks([dock], [int(size[0])], Qt.Orientation.Horizontal)
                elif area in (Qt.DockWidgetArea.TopDockWidgetArea, Qt.DockWidgetArea.BottomDockWidgetArea):
                    self.resizeDocks([dock], [int(size[1])], Qt.Orientation.Vertical)
        finally:
            self._restoring_mode_sizes = False
        self.update_preview_log_split(self.local_video_log.toggle.isChecked())
        self._viewport_timer.start()

    def set_project_type(self, project_type: str) -> None:
        self.reject_segment_prompt_review()
        if project_type not in self.workspace_definitions:
            project_type = {'minimax_frames': 'minimax_official_skill_base', 'minimax_references': 'minimax_official_skill_reference',
                            'minimax_base_guide': 'minimax_official_skill_base', 'minimax_full_reference_guide': 'minimax_official_skill_reference'}.get(project_type, project_type)
        if project_type not in self.workspace_definitions or project_type == self.project_type:
            return
        studio=getattr(self,'studio',None)
        view=studio.capture_timeline_view() if studio and not self._loading else None
        if getattr(self, "duration_animation", None):
            self.duration_animation.stop()
        self.save_mode_dock_sizes()
        was_sequence = self.workspace_engine == "shot_sequence"
        target_engine=self.workspace_definitions[project_type].get('engine','')
        self.grouped_sequence.switch(self.workspace_engine,target_engine)
        self.audio_panel.transport.pause()
        self.store_minimax_draft()
        self.project_type = project_type
        if was_sequence and self.workspace_engine!='shot_sequence' and self.grouped_sequence.data.get('authoring'):
            length=self.render_group_options.get(str(self._active_render_group),{}).get('requestedLength',0)
            self.requested_length.blockSignals(True);self.requested_length.setValue(length);self.requested_length.blockSignals(False)
        self._editing_preview = False
        self._queue_preview = False
        self._clip_preview = False
        self.workspace_revision += 1
        if self.unified_workspace:
            self.load_minimax_draft(("frames" if self.workspace_engine == "generic" else self.workspace_engine.removeprefix("minimax_")))
        self.prompt_scope.blockSignals(True)
        self.prompt_scope.setCurrentIndex(0 if self.unified_workspace else 1)
        self.prompt_scope.blockSignals(False)
        self.minimax_panel.clear_message()
        self.sync_minimax_panel()
        self.sync_reference_panel_visibility()
        if was_sequence or self.workspace_engine == "shot_sequence":self.refresh_timeline()
        if self.workspace_engine!='shot_sequence' and self.grouped_sequence.enabled:self.grouped_sequence.show_group()
        self.mark_dirty()
        if view:studio.restore_timeline_view(view)
        expected=(self.current_project_id,self.workspace_revision,self.project_type)
        def finish_mode_layout():
            if expected!=(self.current_project_id,self.workspace_revision,self.project_type):return
            self.restore_mode_dock_sizes()
            if view:studio.restore_timeline_view(view)
        QTimer.singleShot(0,finish_mode_layout)

    def apply_project_type_ui(self) -> None:
        minimax = self.workspace_engine.startswith('minimax')
        self.project_preview_panel.combined_export.setVisible(minimax or self.workspace_engine == 'shot_sequence')
        self.ruler.bake_options = (lambda: self.shot_sequence_settings) if minimax else None
        if hasattr(self,'timeline_preview'):self.timeline_preview.cancel()
        self.refresh_video_extensions()
        if hasattr(self, "timeline") and self.segments and not self._loading:
            current = [item.duration for item in self.segments]
            if fit_sequence(current, self.maximum_sequence_duration) != current:
                self.refresh_timeline(self.timeline.currentRow())
        prompt_only = self.prompt_only_workspace
        ltx = not self.unified_workspace
        refs = self.supports_untimed_references
        self.project_type_combo.blockSignals(True)
        self.project_type_combo.setCurrentIndex(self.project_type_combo.findData(self.project_type))
        self.project_type_combo.blockSignals(False)
        self.project_type_combo.setToolTip(
            f"Project type: {self.project_type_combo.currentText()} — choose another workspace"
        )
        self.prompt_label.setText("SEGMENT PROMPT")
        self.segment_prompt.inline_cue_mode = False
        self.prompt_scope.setVisible(self.unified_workspace and not prompt_only)
        if not self.unified_workspace and self.prompt_scope.currentData() != "segment":
            self.prompt_scope.blockSignals(True)
            self.prompt_scope.setCurrentIndex(1)
            self.prompt_scope.blockSignals(False)
        self.refresh_director_scope_editor()
        self.unified_panel.setVisible(not ltx)
        self.timeline_shell.setVisible(not prompt_only)
        self.sequence_bar.setVisible(not prompt_only)
        self.sequence_options_scroll.setVisible(not prompt_only and self.workspace_engine != "shot_sequence")
        self.segment_meta.setVisible(not prompt_only)
        self.segment_panel.setVisible(ltx and not prompt_only)
        self.director_panel.setVisible(not prompt_only)
        # Two independent pairs. Upper pair belongs to the selected segment /
        # global direction box; lower pair always belongs to combined prompt.
        for action in (self.segment_quick_fix_button, self.magic_button, self.prompt_refine_button):
            self.director_intent_row.removeWidget(action)
            self.segment_header.removeWidget(action)
        if ltx:
            self.segment_header.addWidget(self.segment_quick_fix_button)
            self.segment_header.addWidget(self.magic_button)
            self.segment_header.addWidget(self.prompt_refine_button)
        else:
            insert_at = self.director_intent_row.indexOf(self.prompt_scope)
            self.director_intent_row.insertWidget(insert_at, self.segment_quick_fix_button)
            self.director_intent_row.insertWidget(insert_at + 1, self.magic_button)
            self.director_intent_row.insertWidget(insert_at + 2, self.prompt_refine_button)
        self.segment_quick_fix_button.setVisible(not prompt_only)
        self.combined_quick_fix_button.setVisible(not ltx)
        self.magic_button.setVisible(not prompt_only)
        self.prompt_refine_button.setVisible(not prompt_only)
        self.combined_generate_button.setVisible(not ltx)
        self.combined_refine_button.setVisible(not ltx)
        self.update_sync_timeline_enabled()
        self.refine_prompt_button.hide()
        self.refine_timing_button.hide()
        if hasattr(self, "paragraph_review"):
            self.finish_prompt_reviews()
        self.minimax_panel.prompt_label.setText("PROMPT REFINEMENT" if prompt_only else "UNIFIED PROMPT")
        self.unified_prompt.setPlaceholderText("Write or paste a prompt for any model. Use / to add refinement annotations…" if prompt_only else
            "Generate the unified prompt from your segments, or write and refine your own…")
        self.references_button.setVisible(refs)
        self.minimax_panel.reference_dock.toggleViewAction().setVisible(refs)
        self.sync_reference_panel_visibility()
        audio = self.workspace_definition.get("audio_generation", True)
        for control in (self.sfx, self.spoken_dialog, self.reduce_music):
            control.setVisible(audio)
        if not audio and not prompt_only:
            for control in (self.sfx, self.spoken_dialog, self.reduce_music):
                control.setChecked(False)
        self.hdr.setVisible(True)
        self.requested_length.setVisible(True)
        self.length_label.hide()
        self.voice_options_button.setVisible(audio and not prompt_only)
        self.update_spoken_dialog_visibility()
        self.output_size_control.setVisible(True)
        self.refine_timing_button.hide()
        self.magic_button.setToolTip(
            "Segment: generate only the selected segment. Global: Magic Build the entire sequence "
            "from Director's Intent, then rebuild the combined prompt.")
        self.prompt_refine_button.setToolTip(
            "Segment: refine only the selected segment. Global: refine every segment "
            "from Director's Intent, then rebuild the combined prompt.")
        self.comfy_export_action.setVisible(self.workspace_engine in {"minimax_frames","minimax_references"})
        self.workflow_export_action.setVisible(ltx)
        self.timeline_import_action.setVisible(not prompt_only)
        self.delete_segment_action.setVisible(not prompt_only)
        self.refresh_primary_ai_action()
        visual = bool(self.current_segment() and self.current_segment().kind != "text")
        self.start_button.setVisible(visual)
        self.end_button.setVisible(visual)
        self.update_spoken_dialog_visibility()
        self.minimax_panel.refresh_references()
        reference_options = self.workspace_definition.get("references", {})
        for index, target in enumerate(self.minimax_panel.reference_targets):
            target.setVisible(self.supports_untimed_references and index < reference_options.get("untimed_slots", 0))
            for row in range(target.role.count()):
                target.role.model().item(row).setEnabled(target.role.itemData(row) in reference_options.get("kinds", []))
        self.refresh_shared_editor()
        self.update_conditioning_guide()
        QTimer.singleShot(0, self.restore_director_intent_splitter)

        self.queue_project_panel_width_restore()
        self.update_summary()

        if hasattr(self, "shot_sequence_panel"):
            sequence = self.workspace_engine == "shot_sequence"
            self.shot_sequence_panel.setVisible(sequence)
            for widget in self.prompt_surface.sequence_widgets:
                if widget:
                    visible = not sequence and not prompt_only
                    if widget in (self.timeline_approve_all, self.timeline_deny_all):
                        visible = visible and bool(getattr(self, 'timeline_review_pending', ()))
                    if widget in (self.sfx,self.spoken_dialog,self.reduce_music,self.voice_options_button):
                        visible = visible and audio
                    widget.setVisible(visible)
            self.intent_prompt_splitter.hide()
            if sequence:
                self.segment_quick_fix_button.hide()
                self.combined_quick_fix_button.hide()
                for widget in (self.timeline_shell,self.conditioning_guide,self.sequence_bar,self.references_button):widget.hide()
                self.magic_button.setEnabled(False)
                self.magic_button.hide()
                self.prompt_refine_button.hide()
                self.combined_generate_button.hide()
                self.combined_refine_button.hide()
                self.workflow_export_action.setVisible(False)
                self.timeline_import_action.setVisible(False)
                self.delete_segment_action.setVisible(False)
                self.shot_sequence_panel.refresh()
                self.workflow_label.setText("Completed shots · RAM playback · source audio")
            else:
                self.shot_sequence_panel.deactivate()
        if hasattr(self, 'prompt_surface'):
            self.prompt_surface.sync_workspace()
        if hasattr(self, 'timeline_dock'):
            available = not prompt_only
            previous = getattr(self, '_timeline_dock_available', True)
            if not available and previous:
                self._timeline_dock_was_open = not self.timeline_dock.isHidden()
                self.timeline_dock.hide()
            elif available and not previous:
                self.timeline_dock.setVisible(getattr(self, '_timeline_dock_was_open', True))
            self._timeline_dock_available = available
            self.timeline_dock.toggleViewAction().setVisible(available)
            self.timeline_dock.toggleViewAction().setEnabled(available)
        if self.workspace_engine == 'shot_sequence' and not self._preview_is_pinned():
            self.project_preview_panel.set_rendering(False)
        if hasattr(self,'timeline_sections'):
            self.timeline_sections.sync_workspace()
            self.sync_audio_timeline()
        if hasattr(self,'grouped_sequence'):self.grouped_sequence.warning()
        if hasattr(self, 'editor_root'):
            self.editor_root.layout().invalidate()
            QTimer.singleShot(0, self.fit_internal_panels)

    def sync_audio_timeline(self):
        if not hasattr(self, 'audio_panel'):
            return
        if self.workspace_engine == 'shot_sequence' and hasattr(self, 'shot_sequence_panel'):
            shots = self.shot_sequence_panel.shots
            self.audio_panel.set_timeline(shots.total, shots.scale, shots.LEFT)
        else:
            visual_origin = self.timeline.viewport().mapTo(self.editor_root, QPoint()).x()
            audio_origin = self.audio_panel.scroll.viewport().mapTo(self.editor_root, QPoint()).x()
            duration = sum(self.grouped_sequence.display_durations()) if hasattr(self,'grouped_sequence') and self.grouped_sequence.enabled else self.total_duration()
            self.audio_panel.set_timeline(duration, self.pixels_per_second, max(0, visual_origin-audio_origin))

    def audio_scroll_from_sequence(self, offset):
        if not getattr(self, '_syncing_audio_scroll', False):
            self._syncing_audio_scroll = True
            if self.workspace_engine != "shot_sequence":
                self.audio_panel.scroll.horizontalScrollBar().setValue(offset)
            self._syncing_audio_scroll = False

    def sequence_scroll_from_audio(self, offset):
        if not getattr(self, '_syncing_audio_scroll', False):
            self._syncing_audio_scroll = True
            timeline = self.shot_sequence_panel.shots if self.workspace_engine == 'shot_sequence' else self.timeline
            timeline.horizontalScrollBar().setValue(offset)
            self._syncing_audio_scroll = False

    def seek_conditioning_audio(self, milliseconds, audible):
        if self.workspace_engine == 'shot_sequence':
            self.shot_sequence_panel.seek_sequence(milliseconds, audible=audible)
        elif hasattr(self,'timeline_preview'):
            self.timeline_preview.seek_audio(milliseconds,audible)

    def show_audio_playhead(self, milliseconds, *, stepping=False):
        self.ruler.set_playhead(milliseconds / 1000)
        if not hasattr(self, 'shot_sequence_panel'):
            return
        playing = (self.audio_panel.transport.playing or
                   self.project_preview_panel.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState)
        follow = (playing or stepping) and not (self.audio_panel.canvas.scrubbing or self.ruler._scrubbing)
        if self.workspace_engine == 'shot_sequence':
            self.shot_sequence_panel.shots.set_playhead(milliseconds, follow=follow)
        elif follow and self.timeline.isVisible():
            viewport = self.timeline.viewport()
            x = viewport.mapFromGlobal(self.ruler.mapToGlobal(QPoint(round(self.ruler.x_at(milliseconds / 1000)), 0))).x()
            width = viewport.width()
            if width > 0 and not 0 <= x < width:
                bar = self.timeline.horizontalScrollBar()
                bar.setValue(bar.value() + x - width // 4)

    def update_conditioning_guide(self) -> None:
        if not hasattr(self, "conditioning_guide"):
            return
        available = self.unified_workspace and not self.prompt_only_workspace
        self.conditioning_guide.setVisible(available and bool(self.active_group_segments()))
        self.conditioning_height_handle.setVisible(available)
        if self.prompt_only_workspace:
            return
        signature = (self.unified_workspace, self.project_type,
                     tuple((s.id, s.name, s.kind, s.role, s.duration, s.preview_path, s.trim_start) for s in self.active_group_segments()),
                     tuple(str(r) for r in self.active_reference_images()))
        if signature == getattr(self, '_conditioning_signature', None):
            # Prompt edits update text previews without rebuilding media tiles.
            for segment in self.active_group_segments():
                preview=getattr(self,'_conditioning_text_previews',{}).get(segment.id)
                if preview is not None:
                    preview.setText(segment.prompt or 'Text-only segment')
            return
        self._conditioning_signature = signature
        self._conditioning_previews = []
        self._conditioning_text_previews = {}
        while self.conditioning_row.count():
            item = self.conditioning_row.takeAt(0)
            widget=item.widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        if not self.unified_workspace:
            return
        inventory = reference_inventory(self.active_group_segments(), self.active_reference_images())
        timed_images = [r for r in inventory if r['kind'] == 'image' and 'checkpoint_time' in r]
        videos = [r for r in inventory if r['kind'] == 'video' and 'timeline_index' in r]
        total = sum(segment.duration for segment in self.active_group_segments())
        mode = ('V2V' if videos else 'T2V' if not timed_images else
                'L2V' if len(timed_images) == 1 and timed_images[0]['role'] == 'end' else
                'I2V' if len(timed_images) == 1 else
                'FL2V' if len(timed_images) == 2 and timed_images[0]['role'] == 'start' and timed_images[1]['role'] == 'end'
                else 'Keyframes')
        self.conditioning_records = inventory
        self.conditioning_fixes = []
        heading = QLabel(f"{mode}\n{total:.2f}s")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.setMinimumWidth(68)
        heading.setToolTip("Conditioning setup: click the timeline to edit frames and roles")
        heading.setObjectName("conditioningHeading")
        self.conditioning_row.addWidget(heading)
        for record in inventory:
            is_text=record['kind']=='text' and 'timeline_index' in record
            if not record['label'] and not is_text:
                continue
            tile = QFrame()
            tile.setObjectName("conditioningTile")
            tile.setFixedWidth(176)
            row = QVBoxLayout(tile)
            row.setContentsMargins(1, 1, 1, 1)
            row.setSpacing(0)
            title = QLabel(record['label'] or record['name'] or 'Text')
            title.setObjectName("conditioningTitle")
            row.addWidget(title)
            if is_text:
                segment=self.active_group_segments()[record['timeline_index']]
                thumbnail=ConditioningTilePreview(segment.prompt or 'Text-only segment')
                thumbnail.setObjectName('conditioningTextPreview')
                thumbnail.setTextFormat(Qt.TextFormat.PlainText)
                thumbnail.setWordWrap(True);thumbnail.setMargin(6)
                thumbnail.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop)
                thumbnail.setMinimumSize(1,1)
                thumbnail.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
                self._conditioning_text_previews[segment.id]=thumbnail
            elif 'timeline_index' in record:
                segment = self.active_group_segments()[record['timeline_index']]
                preview = QPixmap()
            else:
                reference = reference_slots(self.minimax_reference_images)[record['reference_slot']]
                preview = pixmap_from_data_url(reference['image']) if reference.get('image') else QPixmap()
            if not is_text:
                if preview.isNull():
                    preview = toolbar_icon('preview' if record['kind'] == 'video' else 'import').pixmap(64, 48)
                thumbnail = ConditioningPreview(preview)
                if 'timeline_index' in record and segment.preview_path:
                    def install(image, tile=thumbnail):
                        from shiboken6 import isValid
                        if isValid(tile) and not image.isNull():
                            tile.source_pixmap = QPixmap.fromImage(image)
                            tile.setPixmap(tile.source_pixmap.scaled(tile.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                                    Qt.TransformationMode.SmoothTransformation))
                    self.start_disk_job(read_tile_image, (segment.preview_path,), install, lambda _:None, activity=False)
                self._conditioning_previews.append((thumbnail, preview))
            row.addWidget(thumbnail, 1)
            fix = ''
            if 'checkpoint_time' in record:
                time = record['checkpoint_time']
                role = 'End' if record['role'] == 'end' else 'Start'
                detail = f"{role} · {time:.2f}s"
                if mode in {'I2V', 'FL2V'} and record is timed_images[0] and abs(time) > .5 / FPS:
                    fix = 'Move opening to 0.00s'
                if mode in {'L2V', 'FL2V'} and record is timed_images[-1] and abs(time - total) > .5 / FPS:
                    fix = f'Move ending to {total:.2f}s'
            elif record['kind'] == 'video' and 'timeline_index' in record:
                detail = f"Source {record['source_start']:.2f}–{record['source_end']:.2f}s"
            elif is_text:
                detail = f"Text segment · {record['start_time']:.2f}–{record['end_time']:.2f}s"
            else:
                detail = f"{record['role'].title()} · untimed"
            footer = QFrame()
            footer.setObjectName("conditioningFooter")
            footer_row = QHBoxLayout(footer)
            footer_row.setContentsMargins(5, 4, 5, 4)
            footer_row.setSpacing(4)
            label = QLabel(f"Start {record['start_time']:.2f}s" if 'timeline_index' in record else detail)
            label.setObjectName("conditioningLabel")
            footer_row.addWidget(label)
            footer_row.addStretch()
            if 'timeline_index' in record:
                value = QLabel(f"End {record['end_time']:.2f}s")
                value.setObjectName("conditioningValue")
                footer_row.addWidget(value)
            if fix:
                warning = QLabel(f"⚠ {fix}")
                warning.setObjectName("conditioningFix")
                warning.setContentsMargins(5, 2, 5, 2)
                row.addWidget(warning)
            row.addWidget(footer)
            tile.setToolTip(f"{record['name']}\n{detail}" +
                            (f"\nMiniMaxCondFrame value: {record['checkpoint_time']:.2f} seconds" if 'checkpoint_time' in record else '') + (f"\n{fix}. Change the segment order or duration above." if fix else ''))
            self.conditioning_row.addWidget(tile)
            if fix:
                self.conditioning_fixes.append(fix)
        if not inventory:
            self.conditioning_row.addWidget(QLabel("Add a timeline segment to begin"))
        self.conditioning_row.addStretch()

    def set_conditioning_height(self, height: int):
        if hasattr(self,'timeline_sections'):
            self.conditioning_height=0 if height<48 else max(96,min(260,height))
            self.conditioning_guide.setVisible(self.conditioning_height>0 and self.unified_workspace and not self.prompt_only_workspace)
            self.timeline_sections.sync_workspace()
            if self.conditioning_height:
                self.conditioning_guide.setFixedHeight(self.conditioning_height)
            return
        self.conditioning_height = 0 if height < 48 else max(96, min(260, height))
        self.conditioning_height_handle.current_height = self.conditioning_height
        if self.conditioning_height:
            self.conditioning_height_handle.last_height = self.conditioning_height
        self.conditioning_guide.setFixedHeight(self.conditioning_height)
        for tile in self.conditioning_content.findChildren(QFrame, options=Qt.FindChildOption.FindDirectChildrenOnly):
            tile.setMinimumHeight(0);tile.setMaximumHeight(16777215)
        self.conditioning_content.setMinimumHeight(0)
        self.conditioning_guide.setVisible(
            self.conditioning_height > 0 and self.unified_workspace and not self.prompt_only_workspace)

    def finish_conditioning_height_resize(self):
        self.settings.setValue("conditioning_panel_height", self.conditioning_height)
        self.settings.setValue("conditioning_panel_last_height", self.conditioning_height_handle.last_height)

    def restore_director_intent_splitter(self) -> None:
        if hasattr(self, 'prompt_surface'):
            self.director_panel.hide()
            self.prompt_splitter.hide()
            self.intent_prompt_splitter.setSizes([0, 0, max(100, self.intent_prompt_splitter.height())])
            return
        self.set_director_intent_expanded(self.settings.value("director_intent_expanded", True, bool), persist=False)
        if not self.unified_panel.isHidden() and not self.segment_panel.isHidden():
            total=max(1,sum(self.prompt_splitter.sizes()))
            fraction=max(.05,min(.95,self.settings.value('prompt_splitter_fraction',.35,float)))
            self.prompt_splitter.setSizes([round(total*fraction),round(total*(1-fraction))])

    def set_director_intent_expanded(self, expanded: bool, *, persist: bool = True) -> None:
        if hasattr(self, 'prompt_surface'):
            collapsed=not expanded if persist else self.settings.value('prompt_surface_collapsed',False,bool)
            self.prompt_surface.collapse.setChecked(collapsed)
            return
        if self.prompt_only_workspace:
            return
        sizes = self.intent_prompt_splitter.sizes()
        height = self.settings.value("director_intent_height", 164, int)
        if not self.settings.value("director_intent_fullwidth_v2", False, bool):
            # One-time upgrade: the old 164px split left almost no readable
            # editor below the two lines of controls. Keep larger custom
            # heights and the user's collapsed/expanded preference.
            height = max(240, height)
            self.settings.setValue("director_intent_height", height)
            self.settings.setValue("director_intent_fullwidth_v2", True)
            self.queue_settings_sync()
        # Let the native splitter allocate the current viewport; saved sizes
        # must never impose a minimum height on the whole window.
        self.intent_prompt_splitter.setMinimumHeight(0)
        total = max(1,sum(sizes), self.intent_prompt_splitter.height())
        self.intent_prompt_splitter.setSizes([height if expanded else 0, max(1, total - height if expanded else total)])
        if persist:
            self.director_intent_splitter_moved()

    def prompt_splitter_moved(self,*_):
        sizes=self.prompt_splitter.sizes()
        if all(sizes):
            self.settings.setValue('prompt_splitter_fraction',sizes[0]/sum(sizes))
            self.queue_settings_sync()

    def director_intent_splitter_moved(self, *_args) -> None:
        if hasattr(self, 'prompt_surface'):
            return
        if self.prompt_only_workspace:
            return
        height = self.intent_prompt_splitter.sizes()[0]
        self.settings.setValue("director_intent_expanded", height > 0)
        if height > 0:
            self.settings.setValue("director_intent_height", height)
        self.queue_settings_sync()

    def prompt_scope_changed(self, _index: int) -> None:
        self.reject_segment_prompt_review()
        # This selects the displayed Director's Intent editor, NOT an AI action.
        self.refresh_director_scope_editor()
        self.refresh_primary_ai_action()

    def save_director_segment_prompt(self) -> None:
        if self._loading or self.ai_busy or not self.unified_workspace:
            return
        segment = self.current_segment()
        if segment is None:
            return
        text = self.intent_segment_prompt.toPlainText()
        if text == segment.prompt:
            return
        segment.prompt = text
        if not getattr(getattr(self, 'paragraph_review', None), '_applying', False):
            segment.pending_prompt_change = None
        self.segment_prompt.blockSignals(True)
        self.segment_prompt.setPlainText(text)
        self.segment_prompt.blockSignals(False)
        item = self.timeline.currentItem()
        card = self.timeline.itemWidget(item) if item is not None else None
        if segment.kind == "text" and isinstance(card, SegmentCard):
            card.set_text_preview(text)
        self.mark_dirty(prompt_edit=True)
        self.refresh_primary_ai_action()
        self.update_counts()
        self.preview_segment_in_unified(self.intent_segment_prompt)

    def refresh_director_scope_editor(self) -> None:
        if not hasattr(self, "director_intent_stack"):
            return
        show_segment = (
            self.unified_workspace and not self.prompt_only_workspace
            and (hasattr(getattr(self, 'prompt_surface', None), 'docks') or self.prompt_scope.currentData() == "segment")
        )
        self.director_intent_stack.setCurrentIndex(1 if show_segment else 0)
        self.director_intent_label.setText(
            "SEGMENT PROMPT" if show_segment else "DIRECTOR'S INTENT"
        )
        if show_segment:
            current = self.current_segment()
            content = current.prompt if current else ""
            if content != self.intent_segment_prompt.toPlainText():
                self.intent_segment_prompt.blockSignals(True)
                self.intent_segment_prompt.setPlainText(content)
                render_prompt_notes(self.intent_segment_prompt)
                self.intent_segment_prompt.blockSignals(False)
            self.intent_segment_prompt.setReadOnly(self.ai_busy or current is None)
        if hasattr(self, 'prompt_surface') and not self.prompt_surface.updating:
            self.prompt_surface.refresh_editor()

    def update_refine_prompt_enabled(self) -> None:
        text = self.unified_prompt.toPlainText() if self.prompt_only_workspace else self.segment_prompt.toPlainText()
        self.refine_prompt_button.setEnabled(not self.ai_busy and bool(text.strip()) and
                                            (self.prompt_only_workspace or bool(self.segments)))
        self.refresh_primary_ai_action()

    def refresh_shared_editor(self) -> None:
        self.reject_segment_prompt_review()
        if hasattr(self, "paragraph_review"):
            self.paragraph_review.finish()
        # Workspace navigation and prompt-scope changes must never replace an
        # editor's live diff projection and later restore the wrong document.
        if hasattr(self, "inline_typing") and self.inline_typing.active:
            self.inline_typing.suspend()
        if self.prompt_scope.currentData() == "global" and not hasattr(self, 'prompt_surface'):
            value = self.global_prompt.toPlainText()
        else:
            segment = self.current_segment()
            value = segment.prompt if segment else ""
        if self.segment_prompt.toPlainText() != value:
            self.segment_prompt.blockSignals(True)
            self.segment_prompt.setPlainText(value)
            render_prompt_notes(self.segment_prompt)
            self.segment_prompt.blockSignals(False)
        self.segment_prompt.setPlaceholderText("Select a timeline segment to edit its prompt…")
        self.update_refine_prompt_enabled()
        if self.unified_prompt.toPlainText() != self.minimax_prompt_text:
            self.unified_prompt.blockSignals(True)
            self.unified_prompt.setPlainText(self.minimax_prompt_text)
            render_prompt_notes(self.unified_prompt)
            self.unified_prompt.blockSignals(False)
        self.minimax_panel.update_actions()
        self.refresh_director_scope_editor()
        self.update_refine_prompt_enabled()
        self.update_counts()
        if not self._loading:
            self.restore_segment_proposal()

    def global_prompt_changed(self) -> None:
        self.mark_dirty()
        if self.prompt_scope.currentData() == "global":
            self.refresh_shared_editor()

    def update_spoken_dialog_visibility(self) -> None:
        if not hasattr(self, "voice_options_button"):
            return
        self.voice_options_button.setEnabled(
            self.spoken_dialog.isChecked() and not self.ai_busy
        )
        # isVisible() is false until the whole main window is shown.
        # Use the explicit hidden flag so this gear remains on the toolbar.
        self.voice_options_button.setVisible(not self.spoken_dialog.isHidden())

    def set_reference_panel_open(self, opened: bool) -> None:
        self.settings.setValue("reference_panel_open", bool(opened))
        self.queue_settings_sync()
        self.sync_reference_panel_visibility()

    def sync_reference_panel_visibility(self) -> None:
        available = self.supports_untimed_references
        opened = self.settings.value("reference_panel_open", False, bool)
        dock = self.minimax_panel.reference_dock
        if dock.isHidden() == bool(available and opened):
            dock.setVisible(bool(available and opened))
            self.queue_project_panel_width_restore()

    def show_reference_images(self) -> None:
        self.set_reference_panel_open(True)
        self.minimax_panel.reference_dock.raise_()

    def _has_inline_refinement(self) -> bool:
        """Slash annotations in any prompt are the user's edit instructions."""
        sources = [
            self.minimax_prompt_text, self.global_prompt.toPlainText(),
            self.intent.toPlainText(),
            *(item.prompt for item in self.segments),
        ]
        return any("/refine" in text.lower() for text in sources if text)


    def update_sync_timeline_enabled(self) -> None:
        """One dedicated sync action in any unified+timeline workspace."""
        if not hasattr(self, "sync_timeline_button"):
            return
        timing_available = not self.prompt_only_workspace and self.workspace_engine != "shot_sequence"
        self.retime_all_button.setVisible(timing_available)
        self.retime_all_button.setEnabled(
            timing_available and not self.ai_busy and len(self.segments) > 1
            and not getattr(self, "timeline_review_pending", set())
            and not any(item.artwork_status == "generating" for item in self.segments))
        available = (
            self.unified_workspace and not self.prompt_only_workspace
            and self.workspace_engine != "shot_sequence"
        )
        self.sync_timeline_button.setVisible(available)
        self.sync_timeline_button.setEnabled(
            available and not self.ai_busy and bool(self.minimax_prompt_text.strip())
        )
        if hasattr(self, "sync_combined_button"):
            self.sync_combined_button.setVisible(available)
            self.sync_combined_button.setEnabled(
                available and not self.ai_busy and bool(self.segments)
            )

    def sync_combined_from_segments(self, *, refinement_scope=None) -> None:
        """Sync the combined prompt from ALL timeline segments in this project."""
        if self.ai_busy or not self.unified_workspace or self.prompt_only_workspace:
            return
        self.finish_prompt_reviews()
        self.prompt_surface.structured.refresh()
        self.minimax_editor_changed()
        if not self.segments:
            self.minimax_panel.show_message(
                "Add timeline sequences before synchronizing the combined prompt.",
                "warning")
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        provider, model, key = credentials
        # This snapshot deliberately uses the entire project timeline, not
        # currentRow(), selected tiles, or the active viewport.
        self.sync_combined_source = self.minimax_prompt_text
        self.sync_combined_segments = copy.deepcopy(self.active_group_segments())
        self.sync_combined_signature = tuple(
            (s.id, s.name, s.kind, s.role, s.duration, s.prompt,
             s.image_prompt, s.media_path) for s in self.active_group_segments())
        final_notes = (
            self.build_director_request(include_requested_length=False)
            + "\\n\\nFINAL REFINEMENT NOTES:\\n"
            + self.minimax_refinement_instructions
        )
        self.start_ai_worker(
            sync_combined_from_timeline,
            (self.sync_combined_segments, provider, model, key,
             self.sync_combined_source,
             self.settings.value("api_timeout", 400, int),
             self.active_reference_images(), self.workspace_engine,
             self.minimax_prompt_mode, final_notes),
            "Syncing combined prompt from ALL project timeline segments…",
            self.sync_combined_finished,
            show_main_overlay=False, refinement_scope=refinement_scope,
        )

    def sync_combined_finished(self, result: dict) -> None:
        """Apply new combined prose; never update the original timeline data."""
        signature = tuple(
            (s.id, s.name, s.kind, s.role, s.duration, s.prompt,
             s.image_prompt, s.media_path) for s in self.active_group_segments())
        if (signature != getattr(self, "sync_combined_signature", None)
                or self.minimax_prompt_text != self.sync_combined_source
                or self.unified_prompt.toPlainText() != self.sync_combined_source):
            self.set_ai_controls_enabled(True)
            if self.show_refinement_feedback("The timeline or prompt changed. Retry with the latest edits.", retry=True):
                return
            self.minimax_panel.show_message(
                "The timeline or combined prompt changed during reverse sync; "
                "nothing was replaced.", "warning")
            return
        new_prompt = str(result.get("prompt") or "")
        if not new_prompt.strip():
            self.set_ai_controls_enabled(True)
            if self.show_refinement_feedback("The combined prompt came back empty.", retry=True):
                return
            self.minimax_panel.show_message(
                "Reverse sync returned an empty combined prompt.", "warning")
            return
        self.minimax_prompt_text = new_prompt
        self.minimax_prompt_updated_at = datetime.now(timezone.utc).isoformat()
        self.unified_prompt.setPlainText(new_prompt)
        self.minimax_panel.set_cache_state("Combined prompt synchronized")
        self.mark_dirty()
        self.set_ai_controls_enabled(True)
        structured = self.prompt_surface.structured
        if getattr(self, 'ai_refinement_scope', None) == 'global':
            # The Global pass already produced the final segment text.
            structured.state()['sources'] = {}
        structured.refresh()
        self.show_refinement_feedback()
        self.statusBar().showMessage(
            f"⇄ Combined prompt synchronized from ALL {len(self.active_group_segments())} "
            "timeline segments; segment prompts and media unchanged", 9000)

    def sync_timeline_from_prompt(self) -> None:
        """Run an AI-backed one-way alignment, never a unified refinement."""
        if self.ai_busy or not self.unified_workspace or self.prompt_only_workspace:
            return
        # Finish any visual diff projection before reading the authoritative
        # editor; rejected paragraphs must not leak into the AI request.
        self.finish_prompt_reviews()
        self.minimax_editor_changed()
        if not self.minimax_prompt_text.strip():
            self.minimax_panel.show_message(
                "Write a combined prompt before syncing the timeline.",
                "warning")
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        provider, model, key = credentials
        if not supports_structured_edit(provider, model):
            self.minimax_panel.show_message(
                "Timeline synchronization requires a structured-capable GPT-6+ "
                "or Gemini Flash model. Choose one in Settings.", "warning")
            return
        self.sync_timeline_source = self.minimax_prompt_text
        self.ai_segment_snapshot = copy.deepcopy(self.active_group_segments())
        self.ai_plan_raw = ""
        self.ai_plan_record_count = 0
        self.ai_plan_stream_active = True
        if not hasattr(self, "_ai_plan_timer"):
            self._ai_plan_timer = QTimer(self)
            self._ai_plan_timer.setSingleShot(True)
            self._ai_plan_timer.setInterval(90)
            self._ai_plan_timer.timeout.connect(self._flush_ai_plan_preview)
        self._clear_ai_timeline_preview()
        self.ai_timeline_status.setText("⇄ Syncing timeline…")
        self.ai_timeline_status.setToolTip(
            "Aligning timeline wording and timecodes with the read-only combined prompt")
        self.ai_timeline_status.show()
        self.start_ai_worker(
            sync_timeline_to_prompt,
            (self.ai_segment_snapshot, provider, model, key,
             self.sync_timeline_source,
             self.settings.value("api_timeout", 400, int),
             self.active_reference_images(), self.workspace_engine,
             self.minimax_prompt_mode),
            "Matching timeline timings and wording to the combined prompt…",
            self.sync_timeline_finished, show_main_overlay=False,
        )

    def replace_group_segments(self,before,updated):
        if self.video_extensions and {item.id for item in before}=={item.id for item in self.active_group_segments()}:
            group=self._active_render_group
            start=next(i for i,item in enumerate(self.segments) if item.render_group==group)
            for item in updated:item.render_group=group
            remaining=[item for item in self.segments if item.render_group!=group]
            return remaining[:start]+updated+remaining[start:]
        return updated

    def sync_timeline_finished(self, result: dict) -> None:
        """Reload AI-produced timeline JSON without touching the combined prompt."""
        before = self.ai_segment_snapshot
        self._clear_ai_timeline_preview()
        if (self.minimax_prompt_text != self.sync_timeline_source
                or self.unified_prompt.toPlainText() != self.sync_timeline_source):
            self.set_ai_controls_enabled(True)
            self.minimax_panel.show_message(
                "The combined prompt changed during synchronization; no timeline "
                "edits were applied.", "warning")
            return
        records = result["segments"]
        changes = preview_operations(before, records)
        updated = build_segment_objects(before, records)
        if not self.timeline_count_allowed(len(updated)):
            self.set_ai_controls_enabled(True)
            return
        durations = [item.duration for item in updated]
        if fit_sequence(durations, self.maximum_sequence_duration) != durations:
            self.set_ai_controls_enabled(True)
            self.minimax_panel.show_message(
                "Synchronized timing exceeds the workspace limit. "
                "The existing timeline and combined prompt were not changed.",
                "warning")
            return
        current = self.current_segment()
        selected_id = current.id if current else None
        original_ids = {item.id for item in before}
        inserted = {item.id for item in updated} - original_ids

        # Rendering is optional and ONLY for newly proposed image checkpoints.
        # Retimed existing image segments keep precisely their original pixels.
        requests = []
        for row, item in zip(records, updated):
            if row["id"] not in original_ids and str(row.get("artworkPrompt") or "").strip():
                item.artwork_prompt = row["artworkPrompt"]
                requests.append((item, row))
        tool = None
        to_render = []
        if requests:
            candidates = self._available_artwork_tools()
            tool = candidates[0] if candidates else None
            allow = bool(tool and self._approve_artwork_cost(tool))
            for item, row in requests:
                auto = allow and len(to_render) < 4
                item.artwork_status = "generating" if auto else "awaiting"
                if auto:
                    to_render.append((item.id, dict(row)))

        self.timeline_review_pending = set()
        self.segments = self.replace_group_segments(before,updated)
        selected = next(
            (i for i, item in enumerate(self.segments) if item.id == selected_id), 0)
        self.refresh_timeline(selected)
        self._animate_ai_timeline(before, inserted)
        self._start_segment_review(before, updated, changes)
        self.set_ai_controls_enabled(True)
        self.ai_timeline_status.hide()
        self.ai_edit_feed.hide()
        self.mark_dirty()
        self.statusBar().showMessage(
            f"⇄ Timeline synchronized: {len(changes)} proposed changes; "
            "combined prompt unchanged", 8000)
        for segment_id, row in to_render:
            self._start_segment_artwork(segment_id, row, tool)
        waiting = sum(item.artwork_status == "awaiting" for item in updated)
        if waiting:
            self.ai_edit_feed.setText(
                f"✦ {waiting} new image checkpoint(s) awaiting rendering"
                + (f" · {len(to_render)} rendering" if to_render else "")
            )
            self.ai_edit_feed.show()

    def refresh_primary_ai_action(self) -> None:
        """Each editor has its own fixed Generate and Refine controls."""
        if not hasattr(self, "combined_quick_fix_button") or not hasattr(self, "prompt_scope"):
            return
        available = not self.ai_busy and self.workspace_engine != "shot_sequence"
        self.segment_quick_fix_button.setEnabled(available)
        self.combined_quick_fix_button.setEnabled(available)
        selected = self.current_segment()
        segment_text = (self.intent_segment_prompt.toPlainText()
                        if self.unified_workspace else self.segment_prompt.toPlainText())
        global_text = (self.intent.toPlainText()
                       if self.unified_workspace else self.global_prompt.toPlainText())
        global_scope = self.prompt_scope.currentData() == "global"
        selected_text = global_text if global_scope else segment_text
        upper_has_target = bool(self.segments) and (global_scope or selected is not None)
        self.primary_ai_command = "refine" if self.minimax_prompt_text.strip() else "generate"
        self.magic_button.setEnabled(available and upper_has_target)
        self.prompt_refine_button.setEnabled(
            available and upper_has_target
            and (bool(selected_text.strip()) if not global_scope else bool(
                selected_text.strip() or any(item.prompt.strip() for item in self.segments))))
        self.combined_generate_button.setEnabled(
            available and self.unified_workspace and not self.prompt_only_workspace
            and bool(self.segments))
        self.combined_refine_button.setEnabled(
            available and self.unified_workspace and bool(self.minimax_prompt_text.strip())
            and (bool(self.segments) or self.prompt_only_workspace))
        self.update_sync_timeline_enabled()

        if hasattr(self, 'prompt_surface'):
            self.prompt_surface.refresh_actions(segment_text=segment_text,
                                                global_text=global_text if self.unified_workspace else None)

    def generate_upper_prompt(self) -> None:
        if self.linked_group():
            return
        """Global runs Magic Build for all segments; Segment targets one tile."""
        if self.ai_busy or self.prompt_only_workspace or not self.segments:
            return
        if self.prompt_scope.currentData() == "global":
            self._generate_or_refine_upper_global(False)
        else:
            self.generate_selected_segment()

    def refine_upper_prompt(self) -> None:
        if self.linked_group():
            return
        """Global refines all segments; Segment refines only itself."""
        if self.ai_busy or self.prompt_only_workspace:
            return
        if self.prompt_scope.currentData() == "global":
            self._generate_or_refine_upper_global(True)
        else:
            self.refine_selected_prompt()

    def generate_selected_segment(self) -> None:
        if self.linked_group():
            return
        if self.ai_busy:
            return
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        segment = self.current_segment()
        if segment is None:
            return
        if self.unified_workspace:
            segment.prompt = self.intent_segment_prompt.toPlainText()
        credentials = self.ai_credentials()
        if not credentials:
            return
        provider, model, key = credentials
        index = self.timeline.currentRow()
        self.refinement_segment_id = segment.id
        self.start_ai_worker(
            generate_segment_prompt,
            (copy.deepcopy(self.segments), index, provider, model, key,
             self.build_refinement_request(), self.requested_length.value(),
             self.settings.value("api_timeout", 400, int)),
            f"Generating only timeline segment {index + 1}…",
            self.refine_prompt_finished,
        )

    def _generate_or_refine_upper_global(self, refine: bool) -> None:
        """Legacy Magic Build semantics: the Global box drives every segment.

        Generation builds the full sequence from global instructions. Refinement
        adjusts all existing segment prompts/timing from those instructions.
        Only after the sequence finishes does the combined prompt rebuild.
        """
        if self.ai_busy or not self.segments:
            return
        credentials = self.ai_credentials()
        if not credentials:
            return
        provider, model, key = credentials
        timeout = self.settings.value("api_timeout", 400, int)
        notes = self.build_director_request()
        operation = refine_sequence_prompts if refine else (
            build_generic_segments if self.workspace_engine == "generic" else build_prompts)
        args = (
            copy.deepcopy(self.segments), provider, model, key,
            notes, self.sfx.isChecked(), self.spoken_dialog.isChecked(),
            self.hdr.isChecked(), self.reduce_music.isChecked(), timeout,
        )
        # The existing Magic Build worker accepts the same arguments except
        # the refinement operation's additional current global production
        # prompt, inserted after Director's Intent.
        if refine:
            operation = refine_sequence_prompts
            args = args[:5] + (self.global_prompt.toPlainText(),) + args[5:]
        elif self.workspace_engine == "generic":
            args = args + (self.active_reference_images(),)
        self.global_build_cascade_requested = bool(self.unified_workspace)
        self.start_ai_worker(
            operation, args,
            "Refining ALL sequence segments from Global guidance…" if refine else
            "Magic Build: generating ALL sequence segments from Global guidance…",
            self.magic_finished,
        )

    def generate_combined_prompt(self) -> None:
        if self.linked_group():
            return
        if not self.ai_busy and self.unified_workspace and not self.prompt_only_workspace:
            self._generate_minimax_prompt(self.minimax_prompt_mode)

    def refine_combined_prompt(self) -> None:
        if self.linked_group():
            return
        if not self.ai_busy and self.unified_workspace:
            self.refine_minimax_prompt()

    def run_primary_ai_action(self) -> None:
        """Compatibility action: route to the upper editor's Generate/Refine."""
        if self.primary_ai_command == "refine":
            self.refine_upper_prompt()
        else:
            self.generate_upper_prompt()

    def generate_project_prompt(self) -> None:
        if not self.ai_busy:
            self.magic_build()

    def refine_project_prompt(self) -> None:
        if not self.ai_busy:
            self.refine_selected_prompt()

    def export_workflow(self) -> None:
        if not self.unified_workspace:
            self.export_ltx()
        else:
            self.copy_minimax_prompt()

    def ensure_minimax_panel(self) -> MiniMaxPromptPanel:
        return self.minimax_panel

    def sync_minimax_panel(self, cache_state: str | None = None) -> None:
        if not self.minimax_panel:
            return
        if self.minimax_refinement_instructions.strip():
            # Migrate older drafts' hidden refinement notes into visible, editable instructions.
            note = self.minimax_refinement_instructions.strip().replace('\n', ' ')
            directive = f'/refine-global {note}'
            if directive not in self.minimax_prompt_text:
                self.minimax_prompt_text = directive + '\n\n' + self.minimax_prompt_text
            self.minimax_refinement_instructions = ''
        self.apply_project_type_ui()
        mode_name = "annotated" if self.prompt_only_workspace else ("reference" if self.minimax_prompt_mode == "references" else "frame")
        state = cache_state or (f"Saved {mode_name} prompt" if self.minimax_prompt_text else "Not generated")
        self.minimax_panel.set_project(self.current_project_name, self.minimax_prompt_text,
                                       self.minimax_refinement_instructions, state)

    def show_minimax_panel(self, cache_state: str | None = None) -> MiniMaxPromptPanel:
        if not self.unified_workspace:
            self.set_project_type("minimax_" + self.minimax_prompt_mode)
        self.sync_minimax_panel(cache_state)
        if hasattr(self, 'prompt_surface'):
            self.prompt_surface.select('unified')
            self.prompt_surface.docks['unified'].show()
            self.prompt_surface.docks['unified'].raise_()
            if self.prompt_only_workspace:
                self.unified_prompt.setFocus()
            elif self.prompt_surface.structured.rows:
                next(iter(self.prompt_surface.structured.rows.values()))[0].setFocus()
        else:
            self.minimax_panel.focus_prompt_editor()
        return self.minimax_panel

    def retime_unified_prompt(self) -> None:
        """Follow timeline edits locally without regenerating the production draft."""
        if hasattr(getattr(self, 'prompt_surface', None), 'structured') and not self.prompt_only_workspace:
            self.prompt_surface.structured.schedule()
            return
        if self._loading or self.ai_busy or not self.unified_workspace or self.prompt_only_workspace:
            return
        self.reject_segment_prompt_review()
        # A diff projection is display text. Never patch it as an authored draft.
        for review in (getattr(self, 'inline_typing', None), getattr(self, 'paragraph_review', None)):
            if review is not None and review.editor is self.unified_prompt:
                return
        if retime_prompt(self.unified_prompt, [item.duration for item in self.active_group_segments()],
                         [item.role for item in self.active_group_segments()]):
            self.minimax_editor_changed()
        self.highlight_selected_prompt_timecode()

    def highlight_selected_prompt_timecode(self, *, scroll: bool = False) -> None:
        """Emphasize the selected beat; navigate the caret only on an explicit click."""
        if hasattr(getattr(self, 'prompt_surface', None), 'structured') and not self.prompt_only_workspace:
            if scroll:
                self.prompt_surface.structured.request_reveal()
            else:
                self.prompt_surface.structured.schedule()
            return
        if not hasattr(self, 'unified_prompt'):
            return
        if not self.unified_workspace or self.prompt_only_workspace:
            self.unified_prompt.setExtraSelections([])
            return
        if getattr(self, 'segment_prompt_review', None) and self.segment_prompt_review.active:
            return
        for review in (getattr(self, 'inline_typing', None), getattr(self, 'paragraph_review', None)):
            if review is not None and review.editor is self.unified_prompt:
                return
        row = self.timeline.currentRow()
        selections = []
        sections = document_sections(self.unified_prompt)
        if self.video_extensions and 0<=row<len(self.segments):row=self.active_group_segments().index(self.segments[row])
        selected = next((section for section in sections if section.index == row), None)
        if self.workspace_engine.startswith('minimax_'):
            for section in sections:
                selection = QTextEdit.ExtraSelection()
                selection.cursor = QTextCursor(self.unified_prompt.document())
                selection.cursor.setPosition(section.start)
                selection.cursor.setPosition(section.end, QTextCursor.MoveMode.KeepAnchor)
                color = QColor('#6f9faf')
                color.setAlpha(35 if section is selected else 18)
                selection.format.setBackground(color)
                selection.format.setProperty(int(QTextCharFormat.Property.UserProperty) + 32, True)
                selections.append(selection)
        code_selections = []
        cue = selected.codes if selected is not None else ()
        for start, code in cue:
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(self.unified_prompt.document())
            selection.cursor.setPosition(start)
            selection.cursor.setPosition(start + len(code), QTextCursor.MoveMode.KeepAnchor)
            selection.format.setBackground(QColor('#80612a'))
            selection.format.setForeground(QColor('#fff0bf'))
            selections.append(selection)
            code_selections.append(selection)
        self.unified_prompt.setExtraSelections(selections)
        if scroll and selected is not None:
            segment = self.current_segment()
            if code_selections:
                cursor = code_selections[-1 if segment and segment.role == 'end' else 0].cursor
                cursor.setPosition(cursor.selectionEnd())
            else:
                cursor = QTextCursor(self.unified_prompt.document())
                cursor.setPosition(selected.body_start)
            self.unified_prompt.setTextCursor(cursor)
            self.unified_prompt.ensureCursorVisible()

    def reject_segment_prompt_review(self) -> None:
        review = getattr(self, 'segment_prompt_review', None)
        if review is not None:
            review.reject()

    def preview_segment_in_unified(self, editor) -> None:
        if hasattr(getattr(self, 'prompt_surface', None), 'structured') and not self.prompt_only_workspace:
            segment = self.current_segment()
            if self.unified_workspace and segment is not None:
                self.prompt_surface.structured.sync_segment_edit(segment, editor)
            return
        if (self._loading or self.ai_busy or not self.unified_workspace or self.prompt_only_workspace
                or self.prompt_scope.currentData() != 'segment'
                or not self.workspace_engine.startswith('minimax_') or not editor.hasFocus()):
            return
        self.finish_prompt_reviews()
        self.segment_prompt_review.preview(editor, editor.toPlainText())

    def minimax_editor_changed(self) -> None:
        review = getattr(self, 'segment_prompt_review', None)
        if review is not None and review.active:
            # An external result replaces the temporary projection. Restore the
            # real document first so the result never becomes diff markup.
            value = self.unified_prompt.toPlainText()
            review.reject()
            self.unified_prompt.setPlainText(value)
            return
        if self._loading or not self.minimax_panel or not self.unified_workspace:
            return
        value = self.unified_prompt.toPlainText()
        if value == self.minimax_prompt_text:
            return
        self.minimax_prompt_text = value
        self.minimax_prompt_updated_at = datetime.now(timezone.utc).isoformat()
        self.minimax_panel.update_actions()
        self.unified_count.setText(f"{len(value)} characters")
        self.update_sync_timeline_enabled()
        self.update_refine_prompt_enabled()
        self.mark_dirty()

    def project_media_directory(self):
        if self.current_project_id:
            return storage_paths.assets(project_library_path(), self.current_project_id)
        if not getattr(self, '_draft_media_id', None):
            self._draft_media_id = uuid4().hex
        return project_library_path() / 'media' / 'drafts' / self._draft_media_id

    def project_reference_directory(self):
        return self.project_media_directory() / 'References'

    def active_reference_images(self) -> list:
        options = self.workspace_definition.get("references", {})
        if not self.supports_untimed_references:
            return [None] * 4
        count = options.get("untimed_slots", 0)
        kinds = options.get("kinds", [])
        return [value if index < count and value and value.get("role", "identity") in kinds else None
                for index, value in enumerate(reference_slots(self.minimax_reference_images))]

    def export_reference_image(self, slot: int) -> None:
        references = reference_slots(self.minimax_reference_images)
        if not 0 <= slot < len(references) or not references[slot]:
            return
        reference = references[slot]
        if reference.get('kind') in {'video','audio'}:
            source = Path(reference['path'])
            target = self.next_export_path(reference['name'])
            self.start_disk_job(shutil.copy2,(str(source),str(target)),lambda _result:self.record_export(target),
                                lambda message:self.export_failed(target,message),serialized=True)
            return
        image = str(reference.get("image", ""))
        if not image:
            return
        mime = image.split(";", 1)[0].removeprefix("data:").lower()
        suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp",
                  "image/bmp": ".bmp", "image/tiff": ".tiff"}.get(mime, ".png")
        stem = Path(str(reference.get("name") or f"Reference {slot + 1}")).stem
        target = self.next_export_path(stem + suffix)
        self.start_disk_job(write_data_url, (image, target), lambda _result: self.record_export(target),
                            lambda message: self.export_failed(target, message), serialized=True)

    def set_minimax_reference_image(self, slot: int, value: dict | None) -> None:
        if self.linked_group():
            return
        if self._loading:
            return
        refs = reference_slots(self.minimax_reference_images)
        structured = self.prompt_surface.structured
        old = refs[slot] or {}
        refs[slot] = dict(value) if value else None
        refs = reference_slots(refs)
        new = refs[slot] or {}
        if old == new:
            return
        from .prompt_references import reference_roster
        state = structured.state()
        previous = structured.subjects()
        if 'draft_reference_rows' not in state:
            state['draft_reference_rows'] = copy.deepcopy(
                state.get('reference_inventory', reference_roster(previous)))
        related = {item['id'] for item in previous if item.get('reference_slot') == slot}
        related.update((f'reference:{slot}', f'reference:{slot}:audio'))
        for key in related:
            state.get('suggested_definitions', {}).pop(key, None)
        structured.cancel_definition_generation()
        self.minimax_reference_images = refs
        state['references_need_reassessment'] = True
        state.pop('reference_definition_error', None)
        pending = state.setdefault('pending_reference_definitions', [])
        pending[:] = [key for key in pending if key not in related]
        if new and any(old.get(key) != new.get(key) for key in ('kind', 'path', 'image', 'audio_path', 'audio_only', 'role', 'notes')):
            structured.mark_definitions_changed([item['id'] for item in structured.subjects() if item.get('reference_slot') == slot])
        self.minimax_prompt_cache_key = ""
        self.mark_dirty()
        structured.schedule()
        if self.minimax_panel:
            self.minimax_panel.refresh_references(update_images=True)
            if not self.minimax_panel.busy:
                self.minimax_panel.set_cache_state("References changed · reassess prompt usage")





    def replace_timeline_media(self, paths: list[str], index: int, *, convert_text=False) -> None:
        paths = [path for path in paths if Path(path).is_file()]
        if not paths or not 0 <= index < len(self.segments):
            return
        if self.linked_group(self.segments[index].render_group):
            return
        target_id = self.segments[index].id
        workspace = (self.workspace_revision, self.current_project_id)
        def ready(result):
            if workspace != (self.workspace_revision, self.current_project_id):
                return
            prepared, errors = result
            location = next((i for i, item in enumerate(self.segments) if item.id == target_id), -1)
            if prepared and location >= 0:
                old = self.segments[location]
                path, kind, preview, frames, trim, name = prepared[0]
                replacement=copy.deepcopy(old)
                replacement.name=name;replacement.media_path=path;replacement.preview_path=preview
                if convert_text:
                    if kind != "image" or old.kind != "text":
                        return
                    replacement.role = "end" if location % 2 else "start"
                replacement.kind=kind;replacement.media_duration_frames=frames;replacement.trim_start=trim
                replacement.prompt_detached=False;clear_archived_source(replacement)
                self.segments[location]=replacement
                self.mark_dirty()
                self.refresh_timeline(location)
                if len(prepared) > 1:
                    self.add_media_paths(paths[1:], location + 1)
            if errors:
                QMessageBox.warning(self, "Media error", "\n".join(errors))
        self.start_disk_job(_prepare_media_batch, (paths, self.project_media_directory()), ready,
                            lambda message: QMessageBox.warning(self, "Media error", message))

    def stage_current_workspace(self) -> None:
        """Keep an unsaved project in memory when switching tabs or starting anew."""
        if self.has_project_content and self.project_dirty and not self.current_project_id:
            old_key=self.video_preview_key()
            self.current_project_id = uuid4().hex
            new_key=self.video_preview_key()
            self._video_key_aliases[old_key]=new_key
            if old_key in self._video_preview_cache:self._video_preview_cache[new_key]=self._video_preview_cache.pop(old_key)
            if old_key in self._video_generation_counts:self._video_generation_counts[new_key]=self._video_generation_counts.pop(old_key)
            if old_key in self._video_block_frames:self._video_block_frames[new_key]=self._video_block_frames.pop(old_key)
            for job in self.render_queue.jobs:
                if job.workspace_key==old_key:job.workspace_key=new_key;job.project_id=self.current_project_id
            self.current_project_name = (Path(self.segments[0].name).stem if self.segments else "MiniMax Prompt") or "Untitled"
            self.update_window_title()

    def current_minimax_cache_key(self, provider: str | None = None, model: str | None = None) -> str:
        if self.prompt_only_workspace:
            return f"{self.workspace_revision}:{self.current_project_id}:{self.project_type}:" + json.dumps(
                self.workspace_definition.get("generation_prompts", {}), sort_keys=True)
        provider = provider or str(self.settings.value("provider", "gemini"))
        model = model or str(self.settings.value("gemini_model", GEMINI_MODELS[0]))
        return f"{self.workspace_revision}:{self.project_type}:" + minimax_h3_cache_key(
            self.active_group_segments(),
            provider,
            model,
            self.build_director_request(),
            self.global_prompt.toPlainText(),
            self.sfx.isChecked(),
            self.spoken_dialog.isChecked(),
            self.reduce_music.isChecked(),
            self.active_reference_images(),
        )

    def copy_minimax_prompt(self) -> None:
        self.minimax_editor_changed()
        if not self.minimax_prompt_text.strip():
            return
        QApplication.clipboard().setText(self.minimax_prompt_text)
        message = "Prompt copied to clipboard" if self.prompt_only_workspace else "MiniMax H3 prompt copied to clipboard"
        self.minimax_panel.show_message(message, "success")

    def generate_minimax_prompt_frames(self) -> None:
        """Manually generate the continuous frame-timeline prompt."""
        if self.workspace_engine == "generic":
            self._generate_minimax_prompt(self.minimax_prompt_mode)
            return
        if self.workspace_engine != "minimax_frames":
            self.set_project_type("minimax_frames")
        self._generate_minimax_prompt("frames")

    def generate_minimax_prompt_references(self) -> None:
        """Manually generate a reference prompt for the detected workflow."""
        if self.workspace_engine == "generic":
            self._generate_minimax_prompt(self.minimax_prompt_mode)
            return
        if self.workspace_engine != "minimax_references":
            self.set_project_type("minimax_references")
        self._generate_minimax_prompt("references")


    def _clear_ai_timeline_preview(self):
        if hasattr(self, "ai_timeline_status"):
            self.ai_timeline_status.hide()
        if hasattr(self, "ai_edit_feed"):
            self.ai_edit_feed.hide()
        if hasattr(self, "timeline"):
            for row in range(self.timeline.count()):
                card = self.timeline.itemWidget(self.timeline.item(row))
                if isinstance(card, SegmentCard):
                    card.stop_rewrite_preview()
                    card.setStyleSheet("")

    def preview_ai_timeline_operations(self, operations):
        """Animate proposed changes visually, without mutating the timeline."""
        from collections import Counter
        quantities = Counter(op["kind"] for op in operations)
        names = {"add": "add", "delete": "remove", "move": "move",
                 "timing": "retime", "role": "set frame role",
                 "rewrite": "rewrite", "artwork": "render artwork"}
        summary = "  ·  ".join(
            f"✦ {total} {names[kind]}" for kind, total in quantities.items()
        )
        self.ai_edit_feed.setText("AI TIMELINE PLAN  " + (summary or "Reading segment JSON…"))
        self.ai_edit_feed.show()
        # A segment may move/retime AND be rewritten. Keep all operations
        # rather than overwriting rewrite with the last operation kind.
        by_id = {}
        for op in operations:
            if op.get("id"):
                by_id.setdefault(op["id"], []).append(op)
        for row in range(self.timeline.count()):
            item = self.timeline.item(row)
            card = self.timeline.itemWidget(item)
            if isinstance(card, SegmentCard):
                edits = by_id.get(item.data(Qt.ItemDataRole.UserRole), [])
                rewrite = next((op for op in edits if op["kind"] == "rewrite"), None)
                if rewrite is not None:
                    old = card.segment
                    if old.prompt != rewrite.get("prompt", old.prompt):
                        card.begin_rewrite_preview(old.prompt, rewrite["prompt"])
                    elif old.image_prompt != rewrite.get("imagePrompt", old.image_prompt):
                        card.begin_rewrite_preview(old.image_prompt, rewrite["imagePrompt"])
                else:
                    card.stop_rewrite_preview()
                kinds = {op["kind"] for op in edits}
                # Rewrites use animated green/red text, NOT another tile border.
                color = ("#76d5b6" if "move" in kinds or "add" in kinds else
                         "#f1ac66" if "timing" in kinds else
                         "#a9b6c0" if "role" in kinds else "")
                card.setStyleSheet(
                    f"QFrame#segmentCard{{border:1px solid {color};border-radius:6px}}"
                    if color else ""
                )
        self.ai_timeline_status.setText(f"✦ {len(operations)} edits")
        self.ai_timeline_status.setToolTip(
            f"{len(operations)} proposed timeline edit(s); "
            "changes apply after validated completion"
        )
        self.ai_timeline_status.show()

    def _animate_ai_timeline(self, before, inserted):
        """Slide new tiles to the model-assigned duration and settle moved tiles."""
        if getattr(self, "_ai_tile_animation", None):
            self._ai_tile_animation.stop()
        original = {item.id: item for item in before}
        target_widths = [self.timeline.item(i).sizeHint().width()
                         for i in range(self.timeline.count())]
        # A new beat grows from the nearest retained timeline tile. This
        # permits a completely fresh JSON timeline without special insert
        # logic; all tiles use the same existing smooth width interpolation.
        def start_width(index, segment):
            if segment.id in original:
                return max(40, round(original[segment.id].duration * self.pixels_per_second))
            candidates = [
                (abs(other_index - index), other_index, original[other.id])
                for other_index, other in enumerate(self.segments)
                if other.id in original
            ]
            if candidates:
                closest = min(candidates, key=lambda item: (item[0], item[1]))[2]
                return min(target_widths[index], max(30, round(closest.duration * self.pixels_per_second * 0.35)))
            return 30
        starting = [start_width(i, item) for i, item in enumerate(self.segments)]
        heights = [self.timeline.item(i).sizeHint().height()
                   for i in range(self.timeline.count())]
        for index, width in enumerate(starting):
            self.timeline.item(index).setSizeHint(QSize(width, heights[index]))
        self.timeline.doItemsLayout()
        animation = Motion(self, 1150, easing=QEasingCurve.Type.OutCubic)

        def update(value):
            for index, (left, right) in enumerate(zip(starting, target_widths)):
                item = self.timeline.item(index)
                if item:
                    item.setSizeHint(QSize(round(left + (right-left) * value), heights[index]))
            self.timeline.doItemsLayout()
            self.timeline.viewport().update()

        animation.value_changed.connect(update)
        animation.finished.connect(self.update_timeline_layout)
        self._ai_tile_animation = animation
        animation.start()

    def _available_artwork_tools(self, selected=None):
        """Discover configured callable image backends, not subscription OAuth."""
        keys = {
            provider: str(
                self.session_keys.get(provider) or
                self.settings.value(f"{provider}_key", "") or ""
            )
            for provider in ("gemini", "openai")
        }
        keys["local"] = {**(self.network_render.client_profile('image') if hasattr(self,'network_render') and self.network_render.target else load_profile(self.settings)),
                         "image_width": self.output_width.value(), "image_height": self.output_height.value()}
        return available_artwork_tools(
            keys,
            preferred=str(self.settings.value("provider", "gemini")),
            selected=selected or str(self.settings.value("artwork/default_model", "auto") or "auto"),
        )

    def _approve_artwork_cost(self, tool, *, manual=False):
        """Ask once per billed provider; remember both approval and rejection."""
        if tool.provider == "local": return True
        setting = f"artwork/cost_decision/{tool.provider}"
        decision = str(self.settings.value(setting, ""))
        if decision == "allow":
            return True
        if decision == "deny" and not manual:
            return False
        # Preserve previously granted approval from earlier builds.
        if self.settings.value(f"artwork/cost_approved/{tool.provider}", False, bool):
            return True
        notice = QMessageBox(self)
        notice.setIcon(QMessageBox.Icon.Warning)
        notice.setWindowTitle("One-time paid artwork approval")
        notice.setText(f"Allow {tool.label} ({tool.model}) to generate timeline artwork?")
        notice.setInformativeText(
            "Artwork requested by your model's segment JSON is rendered using "
            "a separately billed Gemini or OpenAI API key, NOT your ChatGPT plan. "
            "Up to four images can be requested per refinement; charges depend "
            "on the selected model and image size. Your choice is remembered "
            "for this provider. If you decline, the artwork remains pending. "
            "To change your mind, right-click a pending artwork tile and "
            "choose Render requested artwork."
        )
        notice.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        notice.setDefaultButton(QMessageBox.StandardButton.No)
        approved = notice.exec() == QMessageBox.StandardButton.Yes
        self.settings.setValue(setting, "allow" if approved else "deny")
        self.queue_settings_sync()
        return approved

    def combined_refinement_finished(self, result):
        """Apply the validated JSON as one prompt/timeline transaction."""
        before = getattr(self, "ai_segment_snapshot", self.segments)
        # The latest valid refinement supersedes any earlier pending review,
        # while preserving the user-visible draft as its new starting point.
        self.timeline_review_pending = set()
        records = result["segments"]
        changes = preview_operations(before, records)
        updated = build_segment_objects(before, records)
        if not self.timeline_count_allowed(len(updated)):
            self.set_ai_controls_enabled(True)
            return
        # A model requests an image by returning artworkPrompt in segment JSON.
        # Choose the available image tool automatically; don't add a second
        # generate-image button or require a manual checkbox.
        tools = self._available_artwork_tools()
        tool = tools[0] if tools else None
        # A schema-compliant edit request can target an existing frame, not
        # just a new: placeholder. Never silently discard its artworkPrompt.
        # If the model omits the field, honor an explicit /refine instruction
        # physically written on that same existing image segment.
        before_by_id = {segment.id: segment for segment in before}
        requested = []
        inserted = set()
        for data, item in zip(records, updated):
            previous = before_by_id.get(data["id"])
            is_new = previous is None
            if is_new:
                inserted.add(item.id)
            direction = str(data.get("artworkPrompt") or "").strip()
            if not direction and previous and previous.kind == "image":
                direction = explicit_existing_image_edit(previous.prompt)
                if direction:
                    data["artworkPrompt"] = direction
            if direction and (is_new or (previous.kind == "image" and previous.media_path)):
                item.artwork_prompt = direction
                requested.append((item, data))
        should_render = bool(
            tool and requested and self._approve_artwork_cost(tool)
        )
        to_render = []
        for item, data in requested:
            # Limit automatic separately billed images to four per pass.
            auto_render = should_render and len(to_render) < 4
            item.artwork_status = "generating" if auto_render else "awaiting"
            if auto_render:
                to_render.append((item.id, dict(data)))
        if fit_sequence([item.duration for item in updated],
                        self.maximum_sequence_duration) != [item.duration for item in updated]:
            self._clear_ai_timeline_preview()
            self.set_ai_controls_enabled(True)
            self.minimax_panel.show_message(
                "Combined plan exceeds the workspace duration limit. "
                "The existing timeline is unchanged.", "warning"
            )
            return
        # Complete the regular unified prompt workflow while the old timeline
        # is still present, then atomically install the validated segment snapshot.
        self.minimax_h3_finished(result["prompt"])
        current = self.current_segment()
        selected_id = current.id if current else None
        self.segments = self.replace_group_segments(before,updated)
        selected = next(
            (i for i, item in enumerate(self.segments) if item.id == selected_id), 0
        )
        self._clear_ai_timeline_preview()
        self.refresh_timeline(selected)
        self._animate_ai_timeline(before, inserted)
        self._start_segment_review(before, updated, changes)
        self.mark_dirty()
        self.ai_timeline_status.hide()
        if to_render:
            self.ai_edit_feed.setText(
                f"✦ Rendering {len(to_render)} requested image(s)…"
            )
            self.ai_edit_feed.show()
        else:
            # A successful change is not a permanent panel above the timeline.
            self.ai_edit_feed.hide()
        self.statusBar().showMessage(
            f"✦ Applied {len(changes)} timeline edit(s)", 5500
        )
        for segment_id, data in to_render:
            self._start_segment_artwork(segment_id, data, tool)
        waiting = sum(1 for seg in self.segments if seg.artwork_status == "awaiting")
        if waiting and should_render:
            self.ai_edit_feed.setText(
                f"✦ {len(to_render)} artwork requests running · {waiting} awaiting manual render "
                "(automatic batch limited to four images)"
            )
        if waiting and not should_render:
            self.ai_edit_feed.setText(
                f"✦ {waiting} requested image(s) waiting · select an image model "
                "and API key in Settings, then right-click the frame to render."
            )
            self.ai_edit_feed.show()
        if not waiting and not to_render:
            self.ai_edit_feed.hide()

    def _show_segment_review_controls(self):
        """Reattach review buttons when timeline cards are rebuilt or retimed."""
        pending = getattr(self, "timeline_review_pending", set())
        originals = getattr(self, "timeline_review_originals", {})
        for row in range(self.timeline.count()):
            card = self.timeline.itemWidget(self.timeline.item(row))
            if not isinstance(card, SegmentCard):
                continue
            card.resize_handle.setEnabled(self.timeline_boundary_available(row))
            if card.segment.id in pending:
                card.set_review_pending(originals.get(card.segment.id))
                grouped = card.segment.id in getattr(self, "timeline_split_review_ids", set())
                timing = card.segment.id in getattr(self, "timeline_timing_review_ids", set())
                for button, description in (
                    (card.review_accept, "Approve all timing changes" if timing else "Approve entire split" if grouped else "Approve this segment change"),
                    (card.review_reject, "Restore previous timing" if timing else "Restore original segment" if grouped else "Deny this segment change"),
                ):
                    button.setToolTip(description)
                    button.setAccessibleName(description)
            elif card.review_pending:
                card.clear_review_pending()
        visible = bool(pending)
        self.timeline_approve_all.setVisible(visible)
        self.timeline_deny_all.setVisible(visible)
        self.fit_sequence_options()
        self.update_sync_timeline_enabled()
        if visible:
            self.timeline_approve_all.setToolTip(
                f"Approve all {len(pending)} pending timeline changes")
            self.timeline_deny_all.setToolTip(
                f"Deny all {len(pending)} pending timeline changes")

    def resolve_segment_review(self, segment_id: str, approved: bool) -> None:
        """One-click timeline review: retain proposal or restore source data."""
        if self.ai_busy:
            return
        pending = getattr(self, "timeline_review_pending", set())
        if segment_id not in pending:
            return
        if segment_id in (getattr(self, "timeline_split_review_ids", set())
                          | getattr(self, "timeline_timing_review_ids", set())):
            self.resolve_all_segment_reviews(approved)
            return
        pending.discard(segment_id)
        if approved:self.prompt_surface.structured.approve_section(segment_id)
        if not approved:
            self._artwork_cancelled_segments = getattr(
                self, "_artwork_cancelled_segments", set())
            self._artwork_cancelled_segments.add(segment_id)
            old = self.timeline_review_originals.get(segment_id)
            location = next((i for i, s in enumerate(self.segments)
                             if s.id == segment_id), -1)
            if location >= 0:
                if old is None:
                    self.segments.pop(location)  # deny a newly inserted segment
                else:
                    self.segments[location] = copy.deepcopy(old)
                    original_position = self.timeline_review_positions.get(
                        segment_id, location)
                    restored = self.segments.pop(location)
                    self.segments.insert(
                        min(max(0, original_position), len(self.segments)), restored)
            self.mark_dirty()
            self.refresh_timeline(max(0, min(location, len(self.segments)-1)))
        else:
            self._show_segment_review_controls()
            if self.current_segment() and self.current_segment().id == segment_id:
                self._finish_segment_text_review()
        if not pending:
            self.timeline_review_originals = {}
            self.timeline_review_positions = {}
            self.statusBar().showMessage("✓ Timeline review complete", 5000)
        else:
            self.statusBar().showMessage(
                f"{len(pending)} timeline change(s) awaiting review", 5000)

    def resolve_all_segment_reviews(self, approved: bool) -> None:
        if self.ai_busy:
            return
        if not getattr(self, "timeline_review_pending", set()):
            # The timeline checkmark can also finish the current segment's
            # paragraph review when no structural timeline edits are pending.
            if self.paragraph_review.editor in (self.segment_prompt, self.intent_segment_prompt):
                self.paragraph_review.resolve_all(approved)
            self._finish_segment_text_review()
            self.timeline_approve_all.blockSignals(True)
            self.timeline_deny_all.blockSignals(True)
            self.timeline_approve_all.setChecked(False)
            self.timeline_deny_all.setChecked(False)
            self.timeline_approve_all.blockSignals(False)
            self.timeline_deny_all.blockSignals(False)
            self._show_segment_review_controls()
            return
        timing_ids = getattr(self, "timeline_timing_review_ids", set())
        if timing_ids and getattr(self, "duration_animation", None):
            self.duration_animation.stop()
            self.update_timeline_layout()
        if not approved:
            self._artwork_cancelled_segments = getattr(
                self, "_artwork_cancelled_segments", set())
            self._artwork_cancelled_segments.update(self.timeline_review_pending)
            split_ids = getattr(self, "timeline_split_review_ids", set())
            if timing_ids:
                for item in self.segments:
                    old = self.timeline_review_originals.get(item.id)
                    if item.id in timing_ids and old is not None:
                        for field in TIMING_FIELDS:
                            setattr(item, field, getattr(old, field))
            elif split_ids:
                position = next((i for i, item in enumerate(self.segments) if item.id in split_ids), 0)
                original = next(item for item in self.timeline_review_original_sequence if item.id in split_ids)
                self.segments = [item for item in self.segments if item.id not in split_ids]
                self.segments.insert(min(position, len(self.segments)), copy.deepcopy(original))
            else:
                self.segments = [copy.deepcopy(seg) for seg in
                                 self.timeline_review_original_sequence]
        if approved:
            for ident in self.timeline_review_pending:self.prompt_surface.structured.approve_section(ident)
        self.timeline_review_pending.clear()
        self.timeline_split_review_ids = set()
        self.timeline_timing_review_ids = set()
        self.timeline_review_originals = {}
        self.timeline_review_positions = {}
        self.timeline_review_original_sequence = []
        self.timeline_approve_all.blockSignals(True)
        self.timeline_deny_all.blockSignals(True)
        self.timeline_approve_all.setChecked(False)
        self.timeline_deny_all.setChecked(False)
        self.timeline_approve_all.blockSignals(False)
        self.timeline_deny_all.blockSignals(False)
        self._finish_segment_text_review()
        if not approved:
            if timing_ids:
                self.update_timeline_layout()
                self.sync_selected_duration_control()
                self._show_segment_review_controls()
            else:
                self.refresh_timeline()
            self.mark_dirty()
        else:
            self._show_segment_review_controls()
        self.statusBar().showMessage(
            "✓ Approved all timeline changes" if approved else
            "× Restored timeline before the AI changes", 6000)
        if timing_ids:
            self.update_conditioning_guide()
            self.statusBar().showMessage(
                "Timing approved; prompt text preserved." if approved else
                "Previous timing restored; prompt text preserved.", 7000)

    def _finish_segment_text_review(self) -> None:
        """Timeline approval must also leave its segment's editor out of diff mode."""
        editors = (self.segment_prompt, self.intent_segment_prompt)
        if self.inline_typing.editor in editors:
            self.inline_typing.finish()
        if self.paragraph_review.editor in editors:
            self.paragraph_review.finish(plain=True)
        if self.prompt_scope.currentData() == "segment":
            segment = self.current_segment()
            text = segment.prompt if segment else ""
            self.refresh_director_scope_editor()
            # Always rebuild from authoritative text, even when the words
            # already match: a restored document can still carry diff formats.
            for editor in editors:
                reset_plain_review_text(editor, text)

    def _start_segment_review(self, before: list[Segment], updated: list[Segment],
                              changes: list[dict]) -> None:
        self.timeline_split_review_ids = set()
        self.timeline_timing_review_ids = set()
        originals = {seg.id: copy.deepcopy(seg) for seg in before}
        original_positions = {seg.id: i for i, seg in enumerate(before)}
        after_positions = {seg.id: i for i, seg in enumerate(updated)}
        changed_ids = {op["id"] for op in changes if op.get("id")}
        # Move, resize, rewrite, role change, artwork, and new cards are
        # individually reviewable. Deleted segments can still be restored by
        # Deny all (they no longer have a visible card).
        pending = {seg.id for seg in updated if seg.id in changed_ids
                   or seg.id not in originals
                   or after_positions[seg.id] != original_positions.get(seg.id)}
        if any(op["kind"] == "delete" for op in changes):
            pending.add("__deleted_segments__")
        self.timeline_review_original_sequence = [
            copy.deepcopy(seg) for seg in before]
        self.timeline_review_originals = originals
        self.timeline_review_positions = original_positions
        self.timeline_review_pending = pending
        self._show_segment_review_controls()
        if pending:
            self.statusBar().showMessage(
                f"✦ Review {len(pending)} timeline edit(s): ✓ approve or × deny", 10000)

    def _manual_artwork_prompt(self, index: int) -> str:
        """Art-direct a single tile, including adjoining prose in the image prompt.

        The image API already receives real nearby image/video thumbnails from
        _artwork_reference_inputs. Text-only neighbors must instead travel as
        text in the direction, never as invalid image-reference records.
        """
        segment = self.segments[index]
        direction = (segment.prompt or "").strip()
        image_direction = (segment.image_prompt or "").strip()
        nearby = []
        for step, label in ((-1, "PREVIOUS"), (1, "NEXT")):
            neighbor_index = index + step
            if 0 <= neighbor_index < len(self.segments):
                neighbor = self.segments[neighbor_index]
                neighbor_prompt = (neighbor.prompt or "").strip()
                neighbor_visual = (neighbor.image_prompt or "").strip()
                nearby.append(
                    f"{label} SEGMENT {neighbor_index + 1} "
                    f"({neighbor.kind}, {neighbor.role}): "
                    f"{neighbor_prompt[:2000] or '[no written direction]'}"
                    + (f"\nVisual description: {neighbor_visual[:900]}" if neighbor_visual else "")
                )
        if segment.kind == "image":
            instruction = (
                "IMAGE-TO-IMAGE ALIGNMENT: Edit only the supplied SOURCE IMAGE "
                "to better match the TARGET SEGMENT PROMPT. Keep the same "
                "subject identity, scene, camera viewpoint, composition, "
                "lighting, and existing visual details except where the "
                "current segment explicitly requests a change. Do not "
                "replace the subject or change to a different shot. "
                "Nearby segments are secondary continuity references."
            )
        else:
            instruction = (
                "GENERATE THE ARTWORK for this text timeline segment. "
                "Depict the exact action or visual state requested by its "
                "own prompt, using actual neighboring timeline images and "
                "nearby written direction to preserve subject identity, "
                "wardrobe, setting, lighting and chronological progression. "
                "Do not merge previous and next frames into the new artwork."
            )
        return (
            instruction
            + "\n\nTARGET SEGMENT PROMPT:\n" + (direction or "[No segment direction]")
            + ("\n\nTARGET VISUAL DESCRIPTION:\n" + image_direction if image_direction else "")
            + ("\n\nADJACENT TIMELINE CONTEXT (continuity only):\n"
               + "\n\n".join(nearby) if nearby else "")
        )

    def generate_artwork_for_segment(self, segment_id: str) -> None:
        """One right-click action for new text artwork or existing image edits."""
        if self.ai_busy:
            return
        index = next((i for i, item in enumerate(self.segments)
                      if item.id == segment_id), -1)
        if index < 0:
            return
        segment = self.segments[index]
        if segment.kind not in {"text", "image"} or segment.artwork_status == "generating":
            return
        if not (segment.prompt or "").strip() and not (segment.image_prompt or "").strip():
            self.minimax_panel.show_message(
                "Add a prompt to this segment before generating its artwork.",
                "warning")
            return
        # Resolve archived full-resolution originals before authorizing a
        # paid image-to-image edit; a missing source must not become text-to-image.
        if segment.kind == "image":
            try:
                source = Path(materialize_source(segment))
                if not source.is_file():
                    raise FileNotFoundError(source.name)
            except (OSError, ValueError) as error:
                self.minimax_panel.show_message(
                    f"The source image for this segment is unavailable: {error}",
                    "warning")
                return
        tools = self._available_artwork_tools()
        if not tools:
            QMessageBox.information(
                self, "Artwork tool unavailable",
                "Configure a Gemini or OpenAI image API key in Settings to "
                "generate artwork. ChatGPT OAuth cannot render image files.")
            return
        tool = tools[0]
        if not self._approve_artwork_cost(tool, manual=True):
            return
        segment.artwork_prompt = self._manual_artwork_prompt(index)
        if segment.kind == "text":
            segment.artwork_target_role = "start"
        # An earlier review rejection must not cancel this new explicit action.
        getattr(self, "_artwork_cancelled_segments", set()).discard(segment_id)
        self.mark_dirty()
        self._start_segment_artwork(
            segment_id,
            {"id": segment_id, "name": segment.name,
             "artworkPrompt": segment.artwork_prompt,
             "imagePrompt": segment.image_prompt,
             "prompt": segment.prompt},
            tool,
        )

    def _artwork_reference_inputs(self, segment_id: str) -> list[dict]:
        """Provide actual project references and nearby frames to the image API.

        Project reference roles/names stay attached to their pixels. Never feed
        audio, model-authored paths or arbitrary video files as image inputs.
        """
        target = next((i for i, s in enumerate(self.segments) if s.id == segment_id), None)
        if target is None:
            return []
        item = self.segments[target]
        group = item.render_group
        # A batch can include a different group than the one currently displayed.
        context = self.render_group_options.get(str(group), {}).get('context') if (
            self.video_extensions and group != self._active_render_group) else None
        if context:
            definition = self.render_group_definition(group)
            options = definition.get('references', {})
            slots = reference_slots((context.get('minimaxH3') or {}).get('referenceImages'))
            enabled = definition.get('engine') in {'minimax_references', 'generic'} and options.get('enabled')
            slots = [ref if enabled and ref and i < options.get('untimed_slots', 0)
                     and ref.get('role', 'identity') in options.get('kinds', []) else None
                     for i, ref in enumerate(slots)]
        else:
            slots = self.active_reference_images()
        references = []
        seen_paths = set()
        source = str(Path(item.media_path).resolve()) if item.kind == 'image' and item.media_path else None
        for slot, reference in enumerate(slots, 1):
            if not reference or reference.get("kind", "image") != "image":
                continue
            data = str(reference.get("image") or "")
            if data.startswith("data:image/"):
                references.append({
                    "label": f"Reference {slot}: {reference['name']} — "
                             f"{reference.get('role', 'identity')} role; "
                             f"{reference.get('notes') or 'preserve matching visual details'}",
                    "image": data,
                })

        # Two nearest timeline visual checkpoints establish composition and
        # stage-to-stage continuity. The target itself is sent separately
        # as sourceImage and must not be duplicated as a reference.
        candidates = sorted(
            ((abs(i - target), i, s) for i, s in enumerate(self.segments)
             if i != target and s.kind in {"image", "video"}),
            key=lambda value: (value[0], value[1]),
        )
        for _, index, segment in candidates:
            if len(seen_paths) >= 2:
                break
            try:
                path = (
                    str(materialize_source(segment)) if segment.kind == "image"
                    else str(segment.preview_path or "")
                )
            except (OSError, ValueError, FileNotFoundError):
                continue
            if (not path or not Path(path).is_file()
                    or (segment.kind == "video" and Path(path).suffix.lower()
                        not in {".png", ".jpg", ".jpeg", ".webp"})):
                continue
            resolved = str(Path(path).resolve())
            if resolved == source or resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            references.append({
                "label": f"Timeline {index + 1}: {segment.name} — "
                         f"{segment.role} continuity "
                         f"({'video thumbnail' if segment.kind == 'video' else 'frame'})",
                "path": resolved,
            })
        return references[:7]

    def _start_segment_artwork(self, segment_id, record, tool):
        import threading
        if not self.current_project_id:
            self.initialize_empty_library_project(None)
            if not self.current_project_id:return
            self.save_library_project(automatic=True)
        item=next((item for item in self.segments if item.id==segment_id),None)
        if not item or tool is None or not item.artwork_prompt:return
        workspace=(self.workspace_revision,self.current_project_id,self.project_type)
        key=(workspace[1] or workspace[0],workspace[2],segment_id)
        jobs=getattr(self,'_segment_render_jobs',{})
        if key in jobs and jobs[key].state in {'Waiting','Rendering','Cancelling'}:return
        self._segment_render_jobs=jobs
        cancel=threading.Event()
        request=copy.deepcopy(dict(record));request['id']=segment_id
        request.pop('sourceImage', None)
        if item.kind=='image':request['sourceImage']=materialize_source(item)
        request['referenceImages']=copy.deepcopy(self._artwork_reference_inputs(segment_id))
        signature=(item.media_path,item.artwork_prompt,item.prompt)
        tool=copy.deepcopy(tool)
        # Preserve the artwork variant explicitly selected on the client.
        if tool.provider=='local':
            self._local_artwork_cancel[segment_id]=cancel
        self._artwork_jobs=getattr(self,'_artwork_jobs',0)+1
        item.artwork_status='generating'
        def current():return self.render_workspace_is_current(workspace)
        def target():
            segment=next((s for s in self.render_target_segments(workspace) if s.id==segment_id),None)
            return segment if segment and (segment.media_path,segment.artwork_prompt,segment.prompt)==signature else None
        def dirty(segment):
            if current() or (workspace[1] and workspace[1]==self.current_project_id):
                index=next((i for i,s in enumerate(self.segments) if s.id==segment_id),0)
                self.refresh_timeline(index);self.mark_dirty()
            elif workspace[1] in self.project_sessions:
                self.project_sessions[workspace[1]]['dirty']=True
                self.project_list.viewport().update()
        def cleanup():
            if self._local_artwork_cancel.get(segment_id) is cancel:self._local_artwork_cancel.pop(segment_id,None)
            jobs.pop(key,None)
            self._artwork_jobs=max(0,getattr(self,'_artwork_jobs',1)-1)
            if not self._artwork_jobs and not self.ai_busy:
                self.minimax_panel.ai_marquee.finish();self.ai_edit_feed.hide()
        def release_changed_target():
            if any(other_key[0]==key[0] and other_key[2]==segment_id and other_job.state in {'Waiting','Rendering','Cancelling'} for other_key,other_job in jobs.items()):return
            segments=self.render_target_segments(workspace)
            if workspace[1] and workspace[1]==self.current_project_id:segments=self.segments
            candidate=next((s for s in segments if s.id==segment_id),None)
            if candidate and candidate.artwork_status=='generating':
                candidate.artwork_status='awaiting';dirty(candidate)
        def ready(images):
            cleanup();segment=target()
            if segment is None:
                release_changed_target()
                job=self.render_queue.callback_job
                if job:job.message='Output retained; the target changed after submission.'
                return
            if segment_id in getattr(self,'_artwork_cancelled_segments',set()) and current():return
            path=images.get(segment_id)
            if path and Path(path).is_file():
                original_kind=segment.kind
                original = (segment.original_image() or segment.crop_original_path or segment.media_path
                            if original_kind == 'image' else '')
                segment.kind='image'
                if original_kind=='text':segment.role=segment.artwork_target_role if segment.artwork_target_role in {'start','end'} else 'start'
                segment.media_path=segment.preview_path=path;clear_archived_source(segment)
                segment.image_original_path = original
                segment.artwork_status='complete'
                self.statusBar().showMessage('Queued image ready: '+segment.name,5500)
            else:segment.artwork_status='failed'
            dirty(segment)
        def failed(message):
            ready({})
            if not current():return
            self.minimax_panel.show_message('Image generation failed for '+segment_id+' using '+tool.model+': '+str(message)[:950],'error')
        def cancelled():
            cleanup();release_changed_target()
        def started():
            if not current():return
            self.minimax_panel.ai_marquee.begin('✦ Rendering image…')
        job=self.start_render_job(render_artwork,([request],tool),ready,failed,
            title=(self.current_project_name or 'Untitled project')+' · '+item.name,render_group=item.render_group,
            source='local' if tool.provider=='local' else 'cloud',model=tool.model,kind='Image',
            details=f"{self.output_width.value()} × {self.output_height.value()}",cancel=cancel,
            progress=lambda event:self.local_image_progress(event,workspace),
            started=started,cancelled=cancelled,
            portable=dict(type="artwork",record=request,provider=tool.provider,model=tool.model,config=tool.config or {},source_path=item.media_path,prompt_signature=item.prompt))
        jobs[key]=job
        row=next((i for i,s in enumerate(self.segments) if s.id==segment_id),-1)
        if 0<=row<self.timeline.count():
            card=self.timeline.itemWidget(self.timeline.item(row))
            if isinstance(card,SegmentCard):card.artwork_timer.start();card._advance_artwork_shimmer()

    def retry_selected_artwork(self):
        if self.ai_busy:
            return
        segment = self.current_segment()
        if not segment or not segment.artwork_prompt:
            return
        tools = self._available_artwork_tools()
        if not tools:
            selected = str(self.settings.value("artwork/default_model", "auto") or "auto")
            if selected != "auto":
                provider, _, model = selected.partition(":")
                message = (
                    f"The selected image model ({model}) requires a configured "
                    f"{provider.title()} API key. Configure it in Settings, or "
                    "choose Automatic as the default image generation model. "
                    "ChatGPT OAuth cannot generate image files."
                )
            else:
                message = (
                    "Connect a Gemini API key or a conventional OpenAI API key "
                    "in Settings to render this image. ChatGPT OAuth does not "
                    "include image generation."
                )
            QMessageBox.information(self, "Artwork tool unavailable", message)
            return
        tool = tools[0]
        if not self._approve_artwork_cost(tool, manual=True):
            return
        self._start_segment_artwork(
            segment.id,
            {"id": segment.id, "name": segment.name,
             "artworkPrompt": segment.artwork_prompt},
            tool,
        )

    def production_direction_sources(self):
        return dict(intent=self.intent.toPlainText(), production=self.global_prompt.toPlainText())

    def _generate_minimax_prompt(self, mode: str) -> None:
        if self.prompt_only_workspace:
            self.refine_minimax_prompt()
            return
        if self.ai_busy:
            return
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        self.prompt_surface.structured.refresh()
        self.minimax_editor_changed()
        if not self.segments:
            window = self.show_minimax_panel("Not generated")
            window.show_message("Add at least one timeline item before generating a MiniMax H3 prompt.", "warning")
            return
        reference_mode = mode == "references"
        mode_label = "reference" if reference_mode else "frame"
        window = self.show_minimax_panel(f"Generating {mode_label} prompt manually…")
        credentials = self.ai_credentials()
        if not credentials:
            window.set_busy(False, "Generation cancelled")
            window.show_message("Generation cancelled because no API credentials are configured.", "warning")
            return
        provider, model, key = credentials
        signature = self.current_minimax_cache_key(provider, model)
        self.minimax_operation_signature = signature
        self.minimax_operation_provider_model = (provider, model)
        self.minimax_operation_kind = f"generate_{mode}"
        self.minimax_direction_sources = self.production_direction_sources()
        self.combined_generation_source = self.combined_generation_source_key()
        self.minimax_operation_references = copy.deepcopy(self.active_reference_images())
        self.minimax_operation_editor_snapshot = (
            self.minimax_prompt_text,
            self.minimax_refinement_instructions,
        )
        timeout = self.settings.value("api_timeout", 400, int)
        window.set_busy(True, f"Generating from all {len(self.active_group_segments())} current segments…")
        operation = build_generic_prompt if self.workspace_engine == "generic" else (build_minimax_h3_reference_prompt if reference_mode else build_minimax_h3_prompt)
        self.start_ai_worker(
            operation,
            (
                copy.deepcopy(self.active_group_segments()), provider, model, key, self.build_director_request(include_requested_length=False),
                self.global_prompt.toPlainText(), self.sfx.isChecked(), self.spoken_dialog.isChecked(),
                self.reduce_music.isChecked(), timeout,
            ) + (copy.deepcopy(self.active_reference_images()),),
            f"Generating combined prompt from all {len(self.active_group_segments())} current segments…",
            self.minimax_h3_finished,
            show_main_overlay=False,
        )

    def combined_generation_source_key(self):
        return tuple((s.id, s.kind, s.role, s.duration, s.prompt, s.image_prompt,
                      (getattr(s, "_media_digest", "") or s.media_path or s.preview_path)
                      if s.kind != "text" else "", s.trim_start) for s in self.active_group_segments())

    def minimax_h3_finished(self, prompt: str) -> None:
        # The unified editor and timeline are locked while AI is running.
        # Project/workspace identity is checked once by ai_result_received().
        # Legacy editor-change fingerprint checks caused completed output loss.
        # Compare actual refine inputs and references rather than recomputing a
        # model/media cache fingerprint (materialization can change its paths).
        operation = str(getattr(self, "minimax_operation_kind", "generate_frames"))
        controls = self.__dict__.pop('minimax_refinement_controls', None)
        if operation.startswith('refine_') and (
                (getattr(self, 'minimax_operation_editor_snapshot', None) is not None and
                 self.minimax_operation_editor_snapshot !=
                 (self.minimax_prompt_text, self.minimax_refinement_instructions)) or
                (controls is not None and controls != self.refinement_controls_snapshot())):
            self.pending_minimax_result = prompt
            self.set_ai_controls_enabled(True)
            self.magic_overlay.hide_overlay()
            self.show_refinement_feedback('Prompt or sound controls changed. Retry with the latest edits.', retry=True)
            self.minimax_panel.show_message(
                'The prompt or sound controls changed while Refine was running. Your current '
                'draft was kept; refine again to use the latest edits.', 'warning')
            return
        references = self.__dict__.pop("minimax_operation_references", None)
        if references is not None and references != self.active_reference_images():
            self.pending_minimax_result = prompt
            self.combined_generation_source = None
            self.set_ai_controls_enabled(True)
            self.magic_overlay.hide_overlay()
            if operation.startswith("refine_"):
                self.show_refinement_feedback("References changed. Retry with the latest references.", retry=True)
            self.minimax_panel.show_message(
                "The references changed while the request was running. The existing "
                "draft was kept; try again to use the latest references.", "warning")
            return
        source = getattr(self, "combined_generation_source", None)
        self.combined_generation_source = None
        if (operation.startswith("generate_") and source is not None
                and source != self.combined_generation_source_key()):
            self.pending_minimax_result = prompt
            self.set_ai_controls_enabled(True)
            self.minimax_panel.show_message(
                "The timeline changed while Generate was running. The existing draft "
                "was kept; generate again to use the latest segments.", "warning")
            return
        if operation.startswith("refine_"):
            prompt = consume_global_refinements(prompt, preserve_spacing=not self.prompt_only_workspace)
        unchanged = (self.prompt_only_workspace and operation.startswith("refine_") and
                     prompt_content(prompt, preserve_spacing=True) ==
                     prompt_content(self.minimax_prompt_text, preserve_spacing=True))
        if unchanged:
            prompt = self.minimax_prompt_text
        self.minimax_prompt_text = prompt
        direction_sources = self.__dict__.pop('minimax_direction_sources', None)
        if direction_sources is not None and not self.prompt_only_workspace:
            self.prompt_surface.structured.state()['applied_direction_sources'] = direction_sources
        self.pending_minimax_result = ""
        self.minimax_prompt_updated_at = datetime.now(timezone.utc).isoformat()
        self.set_ai_controls_enabled(True)
        self.magic_overlay.hide_overlay()
        if operation.startswith("refine_"):
            self.minimax_refinement_instructions = ""
        if operation.endswith("references"):
            self.minimax_prompt_mode = "references"
        elif operation.endswith("frames"):
            self.minimax_prompt_mode = "frames"
        mode_label = "annotated" if self.prompt_only_workspace else ("reference" if self.minimax_prompt_mode == "references" else "frame")
        state = f"Cached • {mode_label} {'refined' if operation.startswith('refine_') else 'generated'}"
        if unchanged:
            state = "Refinement completed • no text changes"
        window = self.show_minimax_panel(state)
        baseline = self.__dict__.pop('minimax_refinement_baseline', None)
        if operation.startswith("refine_") and not self.prompt_only_workspace and baseline is not None:
            structured = self.prompt_surface.structured
            structured.refresh(refinement_baseline=baseline)
            self.refresh_segment_prompt_box(self.timeline.currentRow())
            self.refresh_text_segment_previews()
            structured.review_refinement(baseline)
        self.mark_dirty()
        if operation.startswith("refine_") and self.show_refinement_feedback(
                "Refinement complete · no wording changes" if unchanged else "Refinement complete"):
            window.clear_message()
            return
        if unchanged:
            window.show_message("The model returned the production text unchanged. Your annotations were sent, but no wording changes were made. The current draft is still editable.", "warning")
            return
        window.show_message(
            f"{self.workspace_definition.get('name', 'Production')} prompt refined. Save it from the toolbar or when closing."
            if operation.startswith("refine_") else
            f"{self.workspace_definition.get('name', 'Production')} prompt generated. Save it from the toolbar or when closing.",
            "success",
        )

    def copy_pending_minimax_result(self) -> None:
        prompt = str(getattr(self, "pending_minimax_result", ""))
        if prompt:
            QApplication.clipboard().setText(prompt)
            self.statusBar().showMessage("Generated prompt copied to clipboard", 4500)

    def apply_pending_minimax_result(self) -> None:
        prompt = str(getattr(self, "pending_minimax_result", ""))
        if not prompt or self.ai_busy:
            return
        response = QMessageBox.question(
            self, "Use generated result",
            "The generated prompt was held for review. Replace the current unified prompt with it? "
            "Choose No to retain your edits, or Copy generated to keep both.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if response != QMessageBox.StandardButton.Yes:
            return
        # Deliberate user approval permits using an otherwise stale generation.
        provider_model = getattr(self, "minimax_operation_provider_model", None)
        self.minimax_operation_signature = self.current_minimax_cache_key(*provider_model) if provider_model else self.current_minimax_cache_key()
        self.minimax_operation_editor_snapshot = (
            self.minimax_prompt_text, self.minimax_refinement_instructions,
        )
        self.minimax_h3_finished(prompt)

    def refine_minimax_prompt(self, intent: str = "") -> None:
        if self.ai_busy:
            return
        self.finish_prompt_reviews()
        self.inline_typing.finish()
        self.prompt_surface.structured.refresh()
        self.minimax_editor_changed()
        if not self.minimax_prompt_text.strip():
            if self.minimax_panel:
                self.minimax_panel.show_message("Write or generate a MiniMax H3 prompt before refining it.", "warning")
            return
        credentials = self.ai_credentials()
        if not credentials:
            if self.minimax_panel:
                self.minimax_panel.show_message("Refinement cancelled because no API credentials are configured.", "warning")
            return
        provider, model, key = credentials
        signature = self.current_minimax_cache_key(provider, model)
        self.minimax_operation_signature = signature
        self.minimax_operation_provider_model = (provider, model)
        reference_mode = self.minimax_prompt_mode == "references"
        self.minimax_operation_kind = "refine_references" if reference_mode else "refine_frames"
        self.minimax_operation_references = (None if self.prompt_only_workspace else
                                             copy.deepcopy(self.active_reference_images()))
        self.minimax_operation_editor_snapshot = (
            self.minimax_prompt_text,
            self.minimax_refinement_instructions,
        )
        self.minimax_refinement_controls = self.refinement_controls_snapshot()
        self.minimax_direction_sources = self.production_direction_sources()
        from .prompt_templates import changed_direction_request
        direction_request = changed_direction_request(self.minimax_direction_sources,
            self.prompt_surface.structured.state().get('applied_direction_sources')) if not self.prompt_only_workspace else ''
        refinement_instructions = '\n\n'.join(
            text for text in (self.minimax_refinement_instructions, direction_request, intent) if text)
        self.minimax_refinement_baseline = self.prompt_surface.structured.review_snapshot()

        timeout = self.settings.value("api_timeout", 400, int)
        if self.minimax_panel:
            self.minimax_panel.set_busy(True, "Refining edited prompt…")
        if self.prompt_only_workspace:
            self.minimax_operation_kind = "refine_prompt"
            self.start_ai_worker(refine_minimax_text_prompt,
                (provider, model, key, self.minimax_prompt_text, timeout) + ((intent,) if intent else ()),
                "Refining the annotated MiniMax prompt…", self.minimax_h3_finished,
                show_main_overlay=False, refinement_intent=intent)
            return
        operation = refine_generic_prompt if self.workspace_engine == "generic" else (refine_minimax_h3_reference_prompt if reference_mode else refine_minimax_h3_prompt)
        self.start_ai_worker(
            operation,
            (
                copy.deepcopy(self.active_group_segments()), provider, model, key, self.build_director_request(include_requested_length=False),
                self.global_prompt.toPlainText(), self.sfx.isChecked(), self.spoken_dialog.isChecked(),
                self.reduce_music.isChecked(), self.minimax_prompt_text,
                refinement_instructions, timeout,
            ) + (copy.deepcopy(self.active_reference_images()),),
            "Refining the edited MiniMax prompt with timeline continuity context…",
            self.minimax_h3_finished,
            show_main_overlay=False, refinement_intent=intent,
        )

    def refinement_controls_snapshot(self) -> tuple:
        return (self.sfx.isChecked(), self.spoken_dialog.isChecked(), self.reduce_music.isChecked(),
                self.speaker_language.currentText(), self.speaker_accent.currentText())

    def retry_minimax_operation(self) -> None:
        """Repeat the failed MiniMax operation using current inline controls."""
        if self.minimax_panel:
            self.minimax_panel.clear_message()
        self.minimax_prompt_cache_key = ""
        operation = str(getattr(self, "minimax_operation_kind", "generate_frames"))
        if operation.startswith("refine_"):
            self.refine_minimax_prompt()
        elif operation.endswith("references"):
            self.generate_minimax_prompt_references()
        else:
            self.generate_minimax_prompt_frames()

    def show_toast(self, message: str, duration: int = 3200) -> None:
        toast = getattr(self, "_toast_label", None)
        if toast is None:
            toast = QLabel(self)
            toast.setObjectName("toastMessage")
            toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
            toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            toast.setStyleSheet(
                "#toastMessage{background:#17242c;color:#e8f7ff;border:1px solid #68b9ee;"
                "border-radius:7px;padding:9px 16px;font-weight:bold;}"
            )
            self._toast_label = toast
        self._toast_generation = getattr(self, "_toast_generation", 0) + 1
        generation = self._toast_generation
        toast.setText(message)
        toast.adjustSize()
        toast.resize(max(280, toast.width()), toast.height())
        toast.move(max(12, (self.width() - toast.width()) // 2), max(12, self.height() - self.statusBar().height() - toast.height() - 18))
        toast.show()
        toast.raise_()

        def hide_current_toast() -> None:
            if getattr(self, "_toast_generation", 0) == generation:
                toast.hide()

        QTimer.singleShot(duration, hide_current_toast)

    def animate_timeline_durations(self, target_durations: list[float]) -> None:
        target_durations = fit_sequence(target_durations, self.maximum_sequence_duration)
        if [segment.duration for segment in self.segments] == target_durations:
            return
        self.autofit_tail_extension = 0
        if getattr(self, 'duration_animation', None):
            self.duration_animation.stop()
        self.preserve_timeline_scale_for_growth(sum(target_durations))
        if not self.segments or self.timeline.count() != len(self.segments):
            for segment, target in zip(self.segments, target_durations):
                segment.duration = target
            self.refresh_timeline(self.timeline.currentRow())
            self.mark_dirty()
            return
        start_widths = [self.timeline.item(row).sizeHint().width() for row in range(self.timeline.count())]
        target_widths = self.timeline_item_widths(target_durations)
        for segment, target in zip(self.segments, target_durations):
            segment.duration = target
        self.mark_dirty()
        for row, target in enumerate(target_durations):
            card = self.timeline.itemWidget(self.timeline.item(row))
            if isinstance(card, SegmentCard):
                card.resize_handle.duration = target
        self.sync_selected_duration_control()
        self.update_segment_start_times()
        self.update_summary()
        animation = Motion(self, 950, easing=QEasingCurve.Type.OutCubic)
        workspace = (self.workspace_revision, self.current_project_id, self.project_type)
        segment_ids = tuple(segment.id for segment in self.segments)

        def timeline_is_current():
            return (workspace == (self.workspace_revision, self.current_project_id, self.project_type)
                    and self.timeline.count() == len(segment_ids)
                    and segment_ids == tuple(segment.id for segment in self.segments))

        def resize_tiles(progress: float) -> None:
            if not timeline_is_current():
                animation.stop()
                return
            for row, (start, target) in enumerate(zip(start_widths, target_widths)):
                item = self.timeline.item(row)
                item.setSizeHint(QSize(round(start + (target - start) * progress), max(100, self.timeline.height() - 2)))
                card = self.timeline.itemWidget(item)
                if card and hasattr(card, "duration_label"):
                    card.update_trim_labels()
            self.timeline.doItemsLayout()
            self.timeline.viewport().update()

        animation.value_changed.connect(resize_tiles)
        def finish_resize_animation() -> None:
            if timeline_is_current():
                self.update_timeline_layout()
                self.sync_selected_duration_control()

        animation.finished.connect(finish_resize_animation)
        self.duration_animation = animation
        animation.start()

    def magic_failed(self, message: str) -> None:
        self.global_build_cascade_requested = False
        self.set_ai_controls_enabled(True)
        self.magic_overlay.hide_overlay()
        title = getattr(self, "ai_activity_title", "AI operation")
        overloaded = message.startswith("Google Gemini is temporarily overloaded")
        if title.startswith("MiniMax") or (self.workspace_engine == "generic" and self.unified_workspace):
            window = self.show_minimax_panel("AI request failed")
            window.set_busy(False, "Gemini overloaded • try again" if overloaded else "AI request failed")
            window.show_message(message, "warning" if overloaded else "error", retry=True)
            return
        if overloaded:
            QMessageBox.warning(self, f"{title}: Gemini overloaded", message)
            self.statusBar().showMessage("Google Gemini is overloaded; try again shortly or choose another model", 8000)
        else:
            QMessageBox.critical(self, f"{title} failed", message)
            self.statusBar().showMessage(f"{title} failed")

    def export_ltx(self) -> None:
        if not self.segments:
            return
        comfy_root = self.resolve_comfy_root()
        if comfy_root is None:
            return
        path = str(self.next_export_path(f"{self.current_project_name}.json"))
        self.normalize_output_dimensions()
        self.statusBar().showMessage(f"Exporting LTX timeline JSON in background: {path}…")
        self.start_disk_job(_export_ltx_snapshot,
                            (copy.deepcopy(self.segments), self.global_prompt.toPlainText(),
                             self.output_width.value(), self.output_height.value(), comfy_root / "input" / "whatdreamscost", path,
                             copy.deepcopy(self.audio_panel.clips) if self.audio_panel.enabled.isChecked() else []),
                            lambda _result: self.record_export(path),
                            lambda message: self.export_failed(path, message), serialized=True)

    def export_comfy_workflow(self) -> None:
        self.minimax_editor_changed()
        if not self.minimax_prompt_text.strip():
            self.minimax_panel.show_message("Write or generate a MiniMax prompt before exporting its ComfyUI workflow.", "warning")
            return
        comfy_root = self.resolve_comfy_root()
        if comfy_root is None:
            return
        path = str(self.next_export_path(f"{self.current_project_name}-ComfyUI.json"))
        self.statusBar().showMessage("Exporting MiniMax ComfyUI workflow and copying input media…")
        self.start_disk_job(export_minimax_workflow,
            (path, copy.deepcopy(self.segments) if not self.prompt_only_workspace else [], self.minimax_prompt_text,
             copy.deepcopy(self.active_reference_images()), comfy_root, self.output_width.value(), self.output_height.value(),
             safe_export_name(self.current_project_name)),
            lambda _result:self.record_export(path), lambda message:self.export_failed(path,message), serialized=True)

    def resolve_comfy_root(self) -> Path | None:
        configured = str(self.settings.value("comfy_root_dir", "") or "").strip()
        configured_path = Path(configured).expanduser() if configured else None
        if configured_path and configured_path.is_dir():
            return configured_path.resolve()
        selected = choose_directory(self, "Choose ComfyUI root directory", configured or str(Path.home()))
        if not selected:
            return None
        root = Path(selected).expanduser().resolve()
        self.settings.setValue("comfy_root_dir", str(root))
        self.settings.sync()
        return root

    def import_ltx(self, checked: bool = False, path: str | None = None) -> None:
        path = path or choose_document_open(self, "Import LTX timeline JSON", self.settings.value("last_document_dir", str(Path.home())), "LTX timeline JSON (*.json)")
        if not path:
            return
        self.settings.setValue("last_document_dir", str(Path(path).parent))
        self.stage_current_workspace()
        self.cache_current_workspace()
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            fps = float(payload.get("settings", {}).get("frame_rate", FPS))
            loaded = []
            configured_root = str(self.settings.value("comfy_root_dir", "") or "").strip()
            comfy_input = Path(configured_root).expanduser() / "input" if configured_root else None
            raw_segments = list(payload["timeline"]["segments"])
            raw_segments = [raw for _, raw in sorted(enumerate(raw_segments), key=lambda item: (float(item[1].get("start", 0)), item[0]))]
            for index, raw in enumerate(raw_segments):
                if raw.get("type") not in ("image", "video", "text"):
                    continue
                if raw.get("type") == "text":
                    loaded.append(text_segment_from_ltx(raw, index, fps))
                    continue
                cache = APP_CACHE / f"import-{index}-{Path(path).stem}.jpg"
                preview = raw.get("imageB64")
                media_reference = str(raw.get("imageFile") or raw.get("fileName") or "")
                media_candidate = Path(media_reference).expanduser()
                if media_reference and not media_candidate.is_absolute() and comfy_input:
                    media_candidate = comfy_input / Path(media_reference)
                if preview and preview.startswith("data:image/"):
                    write_data_url(preview, cache)
                elif media_candidate.is_file() and raw.get("type") == "image":
                    cache = media_candidate
                else:
                    continue
                media_path = str(media_candidate) if media_candidate.is_file() else str(cache)
                if raw.get("type") == "video" and str(raw.get("videoB64", "")).startswith(("data:video/webm", "data:video/mp4")):
                    video_path = APP_CACHE / f"import-{index}-{Path(raw.get('fileName', 'clip.webm')).name}"
                    write_data_url(raw["videoB64"], video_path)
                    media_path = str(video_path)
                loaded.append(Segment(raw.get("fileName", f"Segment {index + 1}"), str(media_path), str(cache), raw.get("type", "image"), "end" if raw.get("isEndFrame") else "start", raw.get("prompt", ""), max(MIN_DURATION, round(float(raw.get("length", FPS)) / fps, 2)), raw.get("videoDurationFrames"), raw.get("trimStart"), raw.get("id", "")))
            if not loaded:
                raise ValueError("No supported embedded image, video, or text segments were found.")
            self.segments = loaded
            self.audio_panel.import_ltx(payload.get('timeline', {}).get('audioSegments', []), fps, comfy_input)
            self.minimax_reference_images = [None] * 4
            self.minimax_prompt_text = ""
            self.prompt_template_states = {}
            self.minimax_refinement_instructions = ""
            self.minimax_prompt_cache_key = ""
            self.minimax_prompt_updated_at = ""
            self.minimax_prompt_mode = "frames"
            self.minimax_drafts = {}
            self.project_type = "ltx" if "ltx" in self.workspace_definitions else next(iter(self.workspace_definitions), "")
            self.workspace_revision += 1
            self.prompt_scope.setCurrentIndex(0)
            self.apply_project_type_ui()
            settings = payload.get("settings", {})
            self.output_width.setValue(int(settings.get("custom_width", 1280)))
            self.output_height.setValue(int(settings.get("custom_height", 704)))
            self.normalize_output_dimensions()
            self.global_prompt.setPlainText(payload.get("global_prompt") or payload.get("timeline", {}).get("global_prompt", ""))
            self.intent.clear()
            self.requested_length.setValue(0)
            self.speaker_language.setCurrentText("(Image/context provided)")
            self.speaker_accent.setCurrentText("(Image/context provided)")
            self.current_project_id = None
            self.current_project_name = Path(path).stem
            self.update_window_title()
            self.refresh_timeline()
            self.project_dirty = False
            self.mark_dirty()
            self.project_history.reset()
            self.statusBar().showMessage(f"Imported: {self.current_project_name} · save to Library from toolbar or when closing")
        except Exception as error:
            QMessageBox.critical(self, "Import failed", str(error))

    def project_payload(self, include_media: bool = True) -> dict:
        self.store_render_group()
        frames = []
        for segment in self.segments:
            value = segment.to_project_dict()
            if include_media:
                value["previewData"] = data_url(segment.preview_path) if segment.kind != "text" and segment.preview_path and Path(segment.preview_path).exists() else None
                from .missing_media import segment_source
                source = segment_source(segment) if segment.kind != "text" else None
                value["sourceData"] = data_url(str(source)) if source and source.exists() else None
            frames.append(value)
        audio_clips = self.audio_panel.records()
        if include_media:
            for clip in audio_clips:
                from .missing_media import audio_source
                clip['sourceData'] = data_url(str(audio_source(clip.get('media_path'), clip.get('source_duration'))))
        return {
            "app": "ltx-director-director",
            "projectVersion": 11,
            "promptTemplateVersion": 1,
            "videoRenderCache": copy.deepcopy(self.video_render_cache),
            "combinedSources": copy.deepcopy(self.combined_sources),
            "videoExtensions": self.video_extensions,
            "renderGroupOptions": copy.deepcopy(self.render_group_options),
            "activeRenderGroup": self._active_render_group,
            "projectNarrative": self.narrative_panel.settings(),
            "renderDestination": self.network_render.destination_name,
            "groupedSequence": self.grouped_sequence.record() if hasattr(self,'grouped_sequence') else {},
            "conditioningAudio": {'modes': self.audio_panel.track_modes.copy(), 'enabled': self.audio_panel.enabled.isChecked(), 'clips': audio_clips},
            "projectType": self.project_type,
            "workspaceDefinition": copy.deepcopy(self.workspace_definition),
            "shotSequence": dict(self.shot_sequence_settings),
            "downloadDirectory": self.download_directory,
            "promptTemplateStates": copy.deepcopy(self.prompt_template_states),
            "globalPrompt": self.global_prompt.toPlainText(),
            "directorIntent": self.intent.toPlainText(),
            "directionOptions": {
                "requestedLength": self.requested_length.value(),
                "speakerLanguage": self.speaker_language.currentText(),
                "speakerAccent": self.speaker_accent.currentText(),
            },
            "magicBuild": {
                "sfx": self.sfx.isChecked(),
                "spokenDialog": self.spoken_dialog.isChecked(),
                "hdr": self.hdr.isChecked(),
                "reduceMusic": self.reduce_music.isChecked(),
            },
            "minimaxH3": {
                "prompt": self.minimax_prompt_text,
                "refinementInstructions": self.minimax_refinement_instructions,
                "sourceHash": self.minimax_prompt_cache_key,
                "updatedAt": self.minimax_prompt_updated_at,
                "mode": self.minimax_prompt_mode,
                "referenceImages": reference_slots(self.minimax_reference_images),
                "drafts": {key: dict(value) for key, value in self.minimax_drafts.items()},
            },
            "output": self.project_output(),
            "timelineView": {"scale": self.pixels_per_second, "autoFit": self.timeline_fit_mode, "height": self.timeline_height},
            "frames": frames,
        }

    def load_project_payload(self, payload: dict, loaded=None, audio_clips=None) -> None:
        previous_type = self.project_type
        self.save_mode_dock_sizes()
        self.finish_prompt_reviews()
        self.prompt_surface.clear_refinement_feedback()
        from .prompt_migration import migrate_project
        payload = resolve_project_workflows(payload, self.workspace_definitions)
        payload = migrate_project(payload, self.workspace_definitions)
        self.prompt_template_states = copy.deepcopy(payload.get("promptTemplateStates", {}))
        for state in self.prompt_template_states.values():state['_reference_inventory_restored'] = True
        self.reject_segment_prompt_review()
        from .render_cache import render_cache_from
        self.video_render_cache=copy.deepcopy(render_cache_from(payload.get('library',{}).get('videoRenderCache'),payload.get('videoRenderCache')))
        self.combined_sources = copy.deepcopy(payload.get("combinedSources",[]))
        self.restore_video_extensions(payload)
        render_attachments = {}
        for group,entry in payload.get('library',{}).get('groupAttachments',{}).items():
            clip = entry.get('clip')
            path = (clip or {}).get('path')
            if clip == {} or (path and Path(path).is_file()):
                options = self.render_group_options.setdefault(str(group), {})
                if entry.get('revision', 0) >= options.get('attachmentRevision', 0):
                    options.update(clip=copy.deepcopy(clip) if path else {}, attachmentRevision=entry.get('revision', 0))
                    if path:
                        render_attachments[(str(group), options.get('sequenceId'))] = clip
        self.shot_sequence_settings = shot_settings(payload.get("shotSequence"))
        if payload.get("app") not in {"ltx-director-director", "ltx-prompt-director-python"}:
            raise ValueError("This is not an Prompt Director project file.")
        definition = payload.get("workspaceDefinition")
        if isinstance(definition, dict) and definition.get("id") not in self.workspace_definitions and not is_obsolete_stock_definition(definition):
            self.workspace_store.save(definition)
            self.reload_workspace_definitions()
        self._loading = True
        self.download_directory = str(payload.get("library", {}).get("downloadDirectory", payload.get("downloadDirectory", "")))
        if loaded is None or audio_clips is None:
            cache_key = uuid4().hex[:10]
            loaded = project_segments(payload, cache_key)
            audio_clips = project_audio_clips(payload.get("conditioningAudio", {}), cache_key)
        prompt_only = self.workspace_definitions.get(payload.get("projectType"), {}).get("prompt_mode") == "prompt_only"
        sequence = self.workspace_definitions.get(payload.get("projectType"), {}).get("engine") == "shot_sequence"
        if not loaded and not prompt_only and not sequence and not payload.get('conditioningAudio', {}).get('clips') and not payload.get('library',{}).get('id'):
            raise ValueError("Project contains no supported main-track segments.")
        if sequence:
            for shot in loaded:
                clip = render_attachments.get((str(shot.render_group), shot.id))
                if clip and (shot.media_path != clip['path'] or
                             clip.get('mediaDigest') and clip['mediaDigest'] != getattr(shot, '_media_digest', '')):
                    clear_archived_source(shot)
                    shot._media_digest = clip.get('mediaDigest', '')
                    shot.kind, shot.media_path, shot.preview_path = 'video', clip['path'], clip.get('preview_path', '')
                    shot.media_duration_frames = clip.get('media_duration_frames') or shot.media_duration_frames
        self.segments = loaded
        audio = payload.get('conditioningAudio', {})
        self.audio_panel.set_project(audio_clips, audio.get('enabled', True), audio.get('modes'))
        self.global_prompt.setPlainText(payload.get("globalPrompt", ""))
        self.intent.setPlainText(payload.get("directorIntent", ""))
        render_prompt_notes(self.intent)
        direction_options = payload.get("directionOptions", {})
        self.requested_length.setValue(requested_length_value(direction_options.get("requestedLength")))
        self.speaker_language.setCurrentText(str(direction_options.get("speakerLanguage", "(Image/context provided)")))
        self.speaker_accent.setCurrentText(str(direction_options.get("speakerAccent", direction_options.get("speakerNationality", "(Image/context provided)"))))
        self.sfx.setChecked(bool(payload.get("magicBuild", {}).get("sfx")))
        magic = payload.get("magicBuild", {})
        self.spoken_dialog.setChecked(bool(magic.get("spokenDialog", magic.get("vocals", False))))
        self.hdr.setChecked(bool(payload.get("magicBuild", {}).get("hdr")))
        self.reduce_music.setChecked(bool(payload.get("magicBuild", {}).get("reduceMusic")))
        minimax = payload.get("minimaxH3", {})
        if isinstance(minimax, str):
            minimax = {"prompt": minimax}
        if not isinstance(minimax, dict):
            minimax = {}
        self.minimax_prompt_text = str(minimax.get("prompt", ""))
        self.minimax_refinement_instructions = str(minimax.get("refinementInstructions", ""))
        self.minimax_prompt_cache_key = str(minimax.get("sourceHash", ""))
        self.minimax_prompt_updated_at = str(minimax.get("updatedAt", ""))
        self.minimax_prompt_mode = "references" if minimax.get("mode") == "references" else "frames"
        self.minimax_reference_images = reference_slots(minimax.get("referenceImages"))
        self.workspace_revision += 1
        self.restore_project_type(payload.get("projectType"), minimax.get("drafts"))
        output = payload.get("output", {})
        self.output_width.setValue(int(output.get("width", 1280)))
        self.output_height.setValue(int(output.get("height", 704)))
        self.normalize_output_dimensions()
        view = payload.get("timelineView", {})
        self.timeline_height = max(122, min(430, int(view.get("height", self.timeline_height))))
        self.timeline_height_handle.current_height = self.timeline_height
        self.set_timeline_height(self.timeline_height)
        auto_fit = bool(view.get("autoFit", False))
        self.timeline_scale.setValue(0 if auto_fit else max(1, min(160, int(view.get("scale", self.pixels_per_second)))))
        self.timeline_fit_mode = auto_fit
        self._loading = False
        self.sync_minimax_panel()
        self.refresh_timeline()
        if auto_fit:
            self.apply_timeline_fit()
        if self.project_type != previous_type:
            QTimer.singleShot(0, self.restore_mode_dock_sizes)
        self.project_dirty = False

    def export_directory(self, project_directory: str | None = None) -> Path:
        fallback = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or str(Path.home())
        directory = self.download_directory if project_directory is None else project_directory
        return Path(directory or str(self.settings.value("segment_export_dir", fallback) or fallback)).expanduser()

    def next_export_path(self, filename: str, *, directory: Path | None = None) -> Path:
        directory = self.export_directory() if directory is None else Path(directory).expanduser()
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / safe_media_filename(filename, "Export")
        base, suffix = target.stem, target.suffix
        counter = 1
        while target.exists() or str(target) in self._reserved_exports:
            target = directory / f"{base} ({counter}){suffix}"
            counter += 1
        self._reserved_exports.add(str(target))
        self.statusBar().showMessage(f"Exporting {target.name}…")
        return target

    def export_thumbnail_image(self, image: str, name: str, download_directory: str) -> None:
        mime = image.split(';', 1)[0].removeprefix('data:').lower()
        suffix = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp',
                  'image/bmp': '.bmp', 'image/tiff': '.tiff'}.get(mime, '.png')
        target = self.next_export_path(name + suffix, directory=self.export_directory(download_directory))
        self.start_disk_job(write_data_url, (image, target), lambda _result: self.record_export(target),
                            lambda message: self.export_failed(target, message), serialized=True)

    def record_export(self, path) -> None:
        path = Path(path)
        self._reserved_exports.discard(str(path))
        self.download_tray.add(path)
        self.downloads_button.setText("•")
        self.downloads_button.setToolTip(f"Export ready: {path.name}\nClick for recent exports; drag files from the tray.")
        self.download_tray.list.setCurrentRow(0)
        if getattr(self, "_download_feedback_animation", None):
            self._download_feedback_animation.stop()
        animation = Motion(self, 900, loops=3)
        def pulse(value):
            alpha = round(70 + 130 * math.sin(value * math.pi))
            self.downloads_button.setStyleSheet(f"QPushButton {{background:transparent; border:0; color:rgba(119,211,167,{alpha}); padding:5px 9px;}}")
        animation.value_changed.connect(pulse)
        animation.finished.connect(lambda: self.downloads_button.setStyleSheet(""))
        self._download_feedback_animation = animation
        animation.start()
        if str(path) in self.task_activity.dismissed_exports:
            self.task_activity.dismissed_exports.discard(str(path))
        else:
            self.statusBar().showMessage(f"Exported: {path}")

    def export_failed(self, path, message: str) -> None:
        self.task_activity.dismissed_exports.discard(str(path))
        self._reserved_exports.discard(str(path))
        QMessageBox.critical(self, "Export failed", message)

    def open_download_folder(self) -> None:
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.export_directory())))

    def toggle_downloads(self) -> None:
        if self.download_tray.isVisible():
            self.download_tray.hide()
            return
        self.download_tray.refresh()
        self.download_tray.show()
        self.downloads_button.setText("")

    def export_project(self) -> None:
        if not self.has_project_content:
            return
        path = str(self.next_export_path(f"{self.current_project_name}.LTXD"))
        payload = self.project_payload(include_media=False)
        serial = self._edit_serial
        project_id = self.current_project_id
        self.statusBar().showMessage(f"Saving project in background: {path}…")

        def saved(_result):
            if self.current_project_id == project_id and self._edit_serial == serial:
                self.project_dirty = False
            self.record_export(path)

        def export_with_history(filename, snapshot, segments):
            from .revision_video import find_outputs
            from .revision_store import identity, read
            metadata = read(storage_paths.metadata(project_library_path(), project_id),{})
            snapshot.update(projectGuid=metadata.get('projectGuid') or identity(project_id or uuid4().hex),
                            revisionGuid=metadata.get('revisionGuid') or uuid4().hex,
                            outputVideos=find_outputs(snapshot,project_library_path(),None))
            save_project_archive(filename,snapshot,segments)
        self.start_disk_job(export_with_history, (path, payload, copy.deepcopy(self.segments)), saved,
                            lambda message: self.export_failed(path, message), serialized=True)

    def advance_project_open(self):
        self._open_serial += 1
        self.clear_opening_prompt()
        self.clear_project_crossfade()
        bar = self.statusBar()
        if bar.currentMessage().startswith("Opening project in background: "):
            bar.clearMessage()

    def clear_opening_prompt(self):
        if self._opening_project_pane is not None:
            pane = self._opening_project_pane
            self._opening_project_pane = None
            self.statusBar().removeWidget(pane)
            pane.hide()
            pane.deleteLater()

    def clear_project_crossfade(self):
        fades, self._project_fades = self._project_fades, []
        for fade in fades:
            fade.dismiss()

    def reveal_project(self, apply, *args):
        from .project_transition import ProjectCrossfade
        self.clear_project_crossfade()
        surfaces = [self.timeline_dock.widget(), *(dock.widget() for dock in self.prompt_surface.docks.values())]
        fades = ProjectCrossfade.capture(surfaces)
        self._project_fades = fades
        for fade in fades:
            fade.motion.finished.connect(lambda fade=fade: self.forget_project_fade(fade))
        try:
            apply(*args)
        finally:
            if fades is self._project_fades:
                QTimer.singleShot(0, self, lambda: self.start_project_crossfade(fades))

    def forget_project_fade(self, fade):
        if fade in self._project_fades:
            self._project_fades.remove(fade)

    def start_project_crossfade(self, fades):
        if fades is self._project_fades:
            for fade in fades:
                fade.reveal()

    def open_with_timeline(self, path, directory, ready, failed):
        from .project_archive import opening_rows, opening_timeline
        request = self._open_serial

        def error(message):
            if request == self._open_serial:
                self.clear_opening_prompt()
                self.statusBar().clearMessage()
                failed(message)

        def show(rows):
            if request != self._open_serial:
                return
            edits = {}
            if rows:
                # Keep the optional early editor available without resizing the timeline.
                bar = self.statusBar()
                button = QToolButton(bar)
                button.setFixedHeight(max(1, bar.height() - 5))
                button.setText("Edit loading prompts…")
                menu = QMenu(button)
                panel = QWidget(menu)
                layout = QVBoxLayout(panel)
                names = QComboBox(panel)
                names.addItems([name for name, _ in rows])
                editor = QPlainTextEdit(panel)
                editor.setMinimumWidth(320)
                editor.setAccessibleName("Prompt for the loading project")

                def select(index):
                    if index >= 0:
                        editor.blockSignals(True)
                        editor.setPlainText(edits.get(index, rows[index][1]))
                        editor.blockSignals(False)

                select(names.currentIndex())
                names.currentIndexChanged.connect(select)
                editor.textChanged.connect(lambda: edits.update({names.currentIndex(): editor.toPlainText()}))
                layout.addWidget(names)
                layout.addWidget(editor)
                action = QWidgetAction(menu)
                action.setDefaultWidget(panel)
                menu.addAction(action)
                button.setMenu(menu)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                bar.addPermanentWidget(button)
                self._opening_project_pane = button

            def finish(result):
                if request != self._open_serial:
                    return
                self.clear_opening_prompt()
                payload, loaded, audio_clips = result
                target = opening_rows(payload)
                for index, prompt in edits.items():
                    if 0 <= index < len(target):
                        target[index]['prompt'] = prompt
                        if target is payload.get('frames') and index < len(loaded):
                            loaded[index].prompt = prompt
                self.reveal_project(ready, payload, loaded, audio_clips)
                if edits:
                    self.mark_dirty()

            self.start_disk_job(prepare_project_open, (path, directory), finish, error,
                                activity=("Projects", "Prepare project media"))

        self.start_disk_job(opening_timeline, (path,), show, error,
                            activity=("Projects", "Read timeline"))

    def open_project(self, checked: bool = False, path: str | None = None, *, display_name: str | None = None, on_loaded=None) -> None:
        path = path or choose_document_open(self, "Open Project", self.settings.value("last_document_dir", str(Path.home())), "Prompt Director Project (*.LTXD *.ltxd)")
        if not path:
            return
        self.settings.setValue("last_document_dir", str(Path(path).parent))
        self.advance_project_open()
        request = self._open_serial
        self.statusBar().showMessage(f"Opening project in background: {Path(path).name}…")

        def opened(payload, loaded, audio_clips):
            if request != self._open_serial:
                return
            try:
                self.stage_current_workspace()
                self.cache_current_workspace()
                self.load_project_payload(payload, loaded, audio_clips)
                self.current_project_id = None
                self._draft_media_id = draft_id
                self.current_project_name = display_name or Path(path).stem
                self.update_window_title()
                self.project_dirty = False
                self.mark_dirty()
                self.project_history.reset()
                self.statusBar().showMessage(f"Opened: {self.current_project_name} · save to Library from toolbar or when closing")
                if on_loaded is not None:QTimer.singleShot(0,on_loaded)
            except Exception as error:
                self._loading = False
                QMessageBox.critical(self, "Open project failed", str(error))

        draft_id = uuid4().hex
        self.open_with_timeline(path, project_library_path() / 'media' / 'drafts' / draft_id, opened,
                            lambda message: QMessageBox.critical(self, "Open project failed", message))
