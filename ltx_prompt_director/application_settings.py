"""Application preferences and project tag editors for the Qt Widgets shell."""
from __future__ import annotations

from .director_controls import ActionButton, DirectorComboBox, DirectorButtonBox
import json
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .ai import GEMINI_MODELS
from .artwork_tools import IMAGE_MODEL_CHOICES
from .chatgpt_widgets import ChatGPTSettingsPanel
from .file_dialogs import choose_directory
from .local_generation import save_profile
from .local_widgets import LocalModelsPanel
from .project_data import load_other_tags
from .workspace_editor import WorkspaceEditor


class TagEditor(QWidget):
    def __init__(self, tags: list[dict[str, str]], parent=None, allow_empty: bool = False):
        super().__init__(parent)
        self.allow_empty = allow_empty
        self.rows: list[tuple[QWidget, QLineEdit, QPushButton]] = []
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(4)
        for tag in tags:
            self.add_tag(tag["name"], tag["color"])
        self.add_button = ActionButton("+ Add tag")
        self.add_button.clicked.connect(lambda: self.add_tag("New tag", "#56616a"))
        self.layout.addWidget(self.add_button)

    @staticmethod
    def style_color_button(button: QPushButton, color: str) -> None:
        button.setProperty("tagColor", color)
        button.setStyleSheet(f"background: {color}; border: 1px solid {QColor(color).lighter(150).name()}; border-radius: 4px;")

    def add_tag(self, name: str, color: str) -> None:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        name_input = QLineEdit(name)
        color_button = QPushButton()
        color_button.setFixedWidth(42)
        color_button.setToolTip("Choose tag color")
        self.style_color_button(color_button, color)
        color_button.clicked.connect(lambda: self.choose_color(color_button))
        remove = ActionButton("×")
        remove.setFixedWidth(28)
        remove.setToolTip("Remove tag")
        remove.clicked.connect(lambda: self.remove_tag(row))
        layout.addWidget(name_input, 1)
        layout.addWidget(color_button)
        layout.addWidget(remove)
        self.rows.append((row, name_input, color_button))
        index = self.layout.count() - 1 if hasattr(self, "add_button") else self.layout.count()
        self.layout.insertWidget(max(0, index), row)

    def choose_color(self, button: QPushButton) -> None:
        selected = QColorDialog.getColor(QColor(str(button.property("tagColor"))), self, "Choose tag color")
        if selected.isValid():
            self.style_color_button(button, selected.name())

    def remove_tag(self, row: QWidget) -> None:
        self.rows = [value for value in self.rows if value[0] is not row]
        row.deleteLater()

    def tags(self) -> list[dict[str, str]]:
        result = []
        names = set()
        for _row, name_input, color_button in self.rows:
            name = name_input.text().strip()
            if not name:
                raise ValueError("Every project tag needs a name.")
            if name.casefold() in names:
                raise ValueError(f"Duplicate project tag: {name}")
            names.add(name.casefold())
            result.append({"name": name, "color": str(color_button.property("tagColor"))})
        if not result and not self.allow_empty:
            raise ValueError("Add at least one project tag.")
        return result


class SettingsDialog(QDialog):
    def __init__(self, settings: QSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Application Settings")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        tabs = QTabWidget(); self.tabs = tabs
        self.app_sections = QTabWidget()
        self.app_pages = {}
        self.app_sections.tabBar().hide()
        from .timeline_strings import APPLICATION

        def app_form(section):
            page = QWidget()
            layout = QFormLayout(page)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(page)
            self.app_pages[section] = area
            self.app_sections.addTab(area, APPLICATION[section][0])
            return layout
        form = app_form('providers')
        tabs.addTab(self.app_sections, "Application")
        self.local_models = LocalModelsPanel(parent)
        local_scroll = QScrollArea(); local_scroll.setWidgetResizable(True); local_scroll.setWidget(self.local_models)
        tabs.addTab(local_scroll, "Local models")
        def scroll_page(widget, title):
            scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(widget); tabs.addTab(scroll, title)
        scroll_page(ChatGPTSettingsPanel(parent.chatgpt_auth, settings, tabs), "ChatGPT plan")
        self.workspace_editor = WorkspaceEditor(parent.workspace_store, parent, tabs)
        scroll_page(self.workspace_editor, "Workspaces")
        from .storage_widgets import StorageSettingsPanel
        self.storage_panel=StorageSettingsPanel(parent,tabs)
        scroll_page(self.storage_panel,"Storage and backups")
        from .audio_widgets import AudioModelsPanel
        self.audio_models = AudioModelsPanel(parent)
        scroll_page(self.audio_models, 'Audio models')
        from .network_settings import NetworkSettingsPanel
        self.network_settings = NetworkSettingsPanel(settings)
        scroll_page(self.network_settings, 'Render hosts')
        self.resize(1280, 956); self.setMinimumSize(1040, 680)
        self.provider = DirectorComboBox()
        self.provider.addItems(["gemini", "openai", "chatgpt", "local"])
        self.provider.setCurrentText(settings.value("provider", "gemini"))
        self.model = DirectorComboBox()
        self.model.addItems(GEMINI_MODELS)
        saved = settings.value("gemini_model", GEMINI_MODELS[0])
        if saved and saved not in GEMINI_MODELS:
            self.model.addItem(saved)
        self.model.setCurrentText(saved)
        # Session-only keys remain available when reopening Settings even if
        # the user declined persistent on-disk credential storage.
        self.gemini = QLineEdit(str(parent.session_keys.get("gemini") or
                                     settings.value("gemini_key", "") or ""))
        self.openai = QLineEdit(str(parent.session_keys.get("openai") or
                                     settings.value("openai_key", "") or ""))
        self.gemini.setEchoMode(QLineEdit.EchoMode.Password)
        self.openai.setEchoMode(QLineEdit.EchoMode.Password)
        self.openai_model = DirectorComboBox()
        self.openai_model.setEditable(True)
        self.openai_model.addItems(["gpt-6", "gpt-6-mini", "gpt-5.4-mini"])
        self.openai_model.setCurrentText(str(settings.value("openai_model", "gpt-5.4-mini")))
        self.openai_model.setToolTip("OpenAI API-key model; enter any model available to your API account")
        self.image_gen_model = DirectorComboBox()
        for label, model_id in IMAGE_MODEL_CHOICES:
            self.image_gen_model.addItem(label, model_id)
        saved_image_model = str(settings.value("artwork/default_model", "auto") or "auto")
        selected_index = self.image_gen_model.findData(saved_image_model)
        self.image_gen_model.setCurrentIndex(max(0, selected_index))
        self.image_gen_model.setToolTip(
            "Default model for timeline artwork requested by segment JSON. "
            "Automatic retains the previous provider preference. Specific "
            "cloud models require that provider's API key. Local Flux and Pony use the files "
            "configured in Local models. ChatGPT plan OAuth "
            "cannot generate image files. Image API usage is billed separately."
        )
        self.local_models.image_family.setToolTip('Local model used when opening the image editor. Selecting a local artwork model also selects it for image editing.')
        def sync_local_image_model():
            selected=self.image_gen_model.currentData()
            if selected in ('local:flux2','local:pony','local:h3_image'):
                self.local_models.image_family.setCurrentIndex(max(0,self.local_models.image_family.findData(selected.split(':')[1])))
        from .effect_thumbnail import EffectThumbnailSettings
        self.effect_thumbnails = EffectThumbnailSettings(settings, self.image_gen_model)
        scroll_page(self.effect_thumbnails, 'Effect thumbnails')
        from .effect_refinement import EffectRefinementSettings
        self.effect_refinement = EffectRefinementSettings(settings)
        scroll_page(self.effect_refinement, 'Effect refinement')
        self.image_gen_model.currentIndexChanged.connect(sync_local_image_model)
        sync_local_image_model()
        from .video_runtime import hardware_playback_enabled
        self.video_hardware_acceleration = QCheckBox("Use video hardware acceleration (restart required)")
        self.video_hardware_acceleration.setChecked(hardware_playback_enabled(settings))
        self.video_hardware_acceleration.setToolTip(
            "Accelerate video decoding and texture conversion using the GPU. "
            "Off by default for playback stability. Save and restart Director to apply. "
            "Does not change GPU use for model generation. Explicit Qt environment overrides take priority."
        )
        self.remember = QCheckBox("Store API keys persistently on this computer")
        self.remember.setChecked(settings.value("remember_keys", False, bool))
        self.timeout = QSpinBox()
        self.timeout.setRange(30, 900)
        self.timeout.setSingleStep(10)
        self.timeout.setSuffix(" seconds")
        self.timeout.setValue(settings.value("api_timeout", 400, int))
        self.retries = QSpinBox()
        self.retries.setRange(0, 10)
        self.retries.setValue(settings.value("api_retries", 2, int))
        self.retries.setToolTip("Additional attempts after the initial API request")
        self.retry_cooldown = QSpinBox()
        self.retry_cooldown.setRange(0, 300)
        self.retry_cooldown.setSingleStep(5)
        self.retry_cooldown.setSuffix(" seconds")
        self.retry_cooldown.setValue(settings.value("api_retry_cooldown", 10, int))
        self.retry_cooldown.setToolTip("Time to wait before each retry; set to 0 to retry immediately")
        text_scale = settings.value("ui_text_scale", 100, int)
        self.ui_text_scale = QSlider(Qt.Orientation.Horizontal)
        self.ui_text_scale.setRange(75, 200)
        self.ui_text_scale.setSingleStep(5)
        self.ui_text_scale.setPageStep(25)
        self.ui_text_scale.setTickInterval(25)
        self.ui_text_scale.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.ui_text_scale.setValue(text_scale)
        self.ui_text_scale.setToolTip("Scale text throughout the main application window")
        self.ui_text_scale_value = QLabel(f"{text_scale}%")
        self.ui_text_scale_value.setMinimumWidth(44)
        self.ui_text_scale_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.ui_text_scale.valueChanged.connect(lambda value: self.ui_text_scale_value.setText(f"{value}%"))
        text_scale_row = QWidget()
        text_scale_layout = QHBoxLayout(text_scale_row)
        text_scale_layout.setContentsMargins(0, 0, 0, 0)
        text_scale_layout.addWidget(self.ui_text_scale, 1)
        text_scale_layout.addWidget(self.ui_text_scale_value)
        downloads = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or str(Path.home())
        self.segment_save_dir = QLineEdit(str(settings.value("segment_export_dir", settings.value("segment_save_dir", downloads))))
        self.segment_save_browse = ActionButton("Browse…", compact=True)
        self.segment_save_browse.clicked.connect(self.choose_segment_save_directory)
        save_directory_row = QWidget()
        save_directory_layout = QHBoxLayout(save_directory_row)
        save_directory_layout.setContentsMargins(0, 0, 0, 0)
        save_directory_layout.addWidget(self.segment_save_dir, 1)
        save_directory_layout.addWidget(self.segment_save_browse)
        self.comfy_root_dir = QLineEdit(str(settings.value("comfy_root_dir", "")))
        self.comfy_root_dir.setPlaceholderText("Choose the ComfyUI root directory")
        self.comfy_root_browse = ActionButton("Browse…", compact=True)
        self.comfy_root_browse.clicked.connect(self.choose_comfy_root_directory)
        comfy_directory_row = QWidget()
        comfy_directory_layout = QHBoxLayout(comfy_directory_row)
        comfy_directory_layout.setContentsMargins(0, 0, 0, 0)
        comfy_directory_layout.addWidget(self.comfy_root_dir, 1)
        comfy_directory_layout.addWidget(self.comfy_root_browse)
        self.project_status_tags = TagEditor(parent.project_status_tags())
        self.project_status_tags.setToolTip("A project can have one status. Its status controls the project card color.")
        self.project_other_tags = TagEditor(load_other_tags(settings.value("project_other_tags", "")), allow_empty=True)
        self.project_other_tags.setToolTip("A project can have any number of these labels. They appear as thumbnail pills.")
        form.addRow("Provider", self.provider)
        form.addRow("Gemini model", self.model)
        form.addRow("Gemini API key", self.gemini)
        form.addRow("OpenAI API key", self.openai)
        form.addRow("OpenAI model", self.openai_model)
        form.addRow("Default image generation model", self.image_gen_model)
        form.addRow("Local image editing model", self.local_models.image_family)
        form.addRow("API timeout", self.timeout)
        form.addRow("Connection retries", self.retries)
        form.addRow("Retry cooldown", self.retry_cooldown)
        form.addRow("", self.remember)
        form = app_form('display')
        form.addRow("Video playback", self.video_hardware_acceleration)
        form.addRow("UI text scale (DPI)", text_scale_row)
        form.addRow("Default download folder", save_directory_row)
        form.addRow("ComfyUI working directory", comfy_directory_row)
        form = app_form('tags')
        form.addRow("Status tags (choose one)", self.project_status_tags)
        form.addRow("Other tags (choose many)", self.project_other_tags)
        from .empty_group import EmptyGroupSettings
        self.empty_groups = EmptyGroupSettings(settings, parent.workspace_definitions)
        app_form('groups').addRow(self.empty_groups)
        from .hotkey_settings import TimelineKeySettings
        self.hotkeys = TimelineKeySettings(settings, parent.timeline_keys.commands, self.project_status_tags)
        app_form('keys').addRow(self.hotkeys)
        from .settings_design import SettingsSurface
        scale = max(.75, min(2, text_scale / 100))
        self.surface = SettingsSurface(self, tabs, self.local_models, scale)
        outer.addWidget(self.surface)
        buttons = DirectorButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons = buttons
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.surface.attach_buttons(buttons)
        geometry = settings.value("dialogs/settings_geometry")
        if geometry:
            self.restoreGeometry(geometry)

    def accept(self) -> None:
        try:
            self.hotkeys.validate()
        except ValueError as error:
            self.surface.select(0, self.app_sections.indexOf(self.app_pages['keys']))
            QMessageBox.warning(self, 'Shortcut conflict', str(error))
            return
        try:
            network_hosts = self.network_settings.value()
        except ValueError as error:
            QMessageBox.warning(self, 'Invalid render host', str(error))
            self.surface.select(6)
            return
        try:
            project_status_tags = self.project_status_tags.tags()
            project_other_tags = self.project_other_tags.tags()
            names = [tag["name"].casefold() for tag in project_status_tags + project_other_tags]
            if len(names) != len(set(names)) or "archive" in names:
                raise ValueError("Status and other tag names must be unique, and Archive is reserved.")
        except ValueError as error:
            self.surface.select(0, self.app_sections.indexOf(self.app_pages['tags']))
            QMessageBox.warning(self, "Invalid project tags", str(error))
            return
        from .effect_thumbnail import INSTRUCTION
        for page in self.effect_thumbnails.pages:
            if INSTRUCTION not in page.editor.toPlainText():
                self.surface.select(7)
                self.effect_thumbnails.tabs.setCurrentWidget(page)
                page.editor.setFocus()
                QMessageBox.warning(self, 'Effect thumbnails', f'Include {INSTRUCTION} in the thumbnail template.')
                return
        if not self.effect_refinement.editor.toPlainText().strip():
            self.surface.select(8)
            self.effect_refinement.editor.setFocus()
            QMessageBox.warning(self, 'Effect refinement', 'Enter writing instructions or restore the default template.')
            return
        if not self.workspace_editor.save():
            self.surface.select_workspace_section(0)
            return
        self.effect_thumbnails.save()
        self.effect_refinement.save()
        self.surface.templates.save()
        save_profile(self.settings, self.local_models.value())
        self.audio_models.save()
        self.network_settings.save(network_hosts)
        network = getattr(self.parent(), 'network_render', None)
        if network:network.reload_manual_hosts()
        self.settings.setValue("provider", self.provider.currentText())
        self.settings.setValue("gemini_model", self.model.currentText())
        self.settings.setValue("openai_model", self.openai_model.currentText())
        self.settings.setValue("artwork/default_model", self.image_gen_model.currentData())
        self.settings.setValue("remember_keys", self.remember.isChecked())
        self.hotkeys.save(self.settings)
        self.empty_groups.save(self.settings)
        self.settings.setValue("api_timeout", self.timeout.value())
        self.settings.setValue("api_retries", self.retries.value())
        self.settings.setValue("api_retry_cooldown", self.retry_cooldown.value())
        from .video_runtime import HARDWARE_PLAYBACK_KEY
        self.settings.setValue(HARDWARE_PLAYBACK_KEY, self.video_hardware_acceleration.isChecked())
        self.settings.setValue("ui_text_scale", self.ui_text_scale.value())
        self.settings.setValue("segment_export_dir", self.segment_save_dir.text().strip())
        self.settings.setValue("comfy_root_dir", self.comfy_root_dir.text().strip())
        self.settings.setValue("project_status_tags", json.dumps(project_status_tags))
        self.settings.setValue("project_other_tags", json.dumps(project_other_tags))
        self.settings.setValue("project_tags", json.dumps(project_status_tags))
        self.settings.setValue("dialogs/settings_geometry", self.saveGeometry())
        if self.remember.isChecked():
            self.settings.setValue("gemini_key", self.gemini.text().strip())
            self.settings.setValue("openai_key", self.openai.text().strip())
        else:
            self.settings.remove("gemini_key")
            self.settings.remove("openai_key")
        self.parent().session_keys = {"gemini": self.gemini.text().strip(), "openai": self.openai.text().strip()}
        super().accept()

    def done(self, result):
        self.surface.dispose()
        self.local_models.dispose()
        super().done(result)

    def choose_segment_save_directory(self) -> None:
        selected = choose_directory(self, "Choose default download folder", self.segment_save_dir.text().strip() or str(Path.home()))
        if selected:
            self.segment_save_dir.setText(selected)

    def choose_comfy_root_directory(self) -> None:
        selected = choose_directory(self, "Choose ComfyUI root directory", self.comfy_root_dir.text().strip() or str(Path.home()))
        if selected:
            self.comfy_root_dir.setText(selected)

    def reject(self) -> None:
        self.settings.setValue("dialogs/settings_geometry", self.saveGeometry())
        super().reject()
