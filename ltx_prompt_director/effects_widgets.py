"""Native dockable effect browser with a single shared preview decoder."""
from __future__ import annotations
from .menu_strings import MENU_TEXT
from .director_dialog import DirectorDialog
from .director_controls import ActionButton, DirectorComboBox, SegmentedViewSwitch
from .file_dialogs import choose_document_open, choose_document_save
from collections import Counter
import json
import threading
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, QSize, QMimeData, QUrl, Signal, QTimer, QStandardPaths
from PySide6.QtGui import QDrag, QIcon, QPixmap, QDesktopServices, QPainter, QColor, QPolygon
from PySide6.QtCore import QPoint
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLineEdit,
    QComboBox, QPushButton, QListWidget, QListWidgetItem, QLabel, QDialog,
    QFormLayout, QTextEdit, QCheckBox,
    QMessageBox, QSpinBox, QToolButton, QMenu)
from .effects_library import (MIME, ROOT, active_keys, catalog, media_path, load_effects,
                              save_effect, remove_effect, refinement, preview_sources, AUDIO_SUFFIXES)
from .effects_media import prepare_effect_media
from .quick_fixes import TARGETS
from .spellcheck import install_spellcheck
from .instruction_design import STYLE, label, divider
from .instruction_cards import WORKSPACE, MOVE, ActiveCard, BaselineCard, DropTile, LibraryDelegate
from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy


class BaselineDialog(DirectorDialog):
    def __init__(self, owner):
        super().__init__(owner, 'Edit Baseline Instructions', 'Personal instructions • All projects',
                         name='instructionDialog')
        self.owner = owner
        self.resize(820, min(740, self.screen().availableGeometry().height() - 60))
        layout = self.body
        self.editor = QTextEdit()
        self.editor.setAcceptRichText(False)
        self.editor.setPlaceholderText('Write your own guidance for generation and refinement…')
        self.editor.setPlainText(owner.settings.value('effects/user_baseline', '', str))
        layout.addWidget(self.editor, 1)
        hint = label('When enabled, this text accompanies your active instructions. Clear it to remove your guidance.', 'muted')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.footer_button('Cancel', self.reject)
        self.footer_button('Save Changes', self.save, role='primary', default=True)

    def save(self):
        self.owner.settings.setValue('effects/user_baseline', self.editor.toPlainText())
        self.owner.queue_settings_sync()
        self.accept()


class EffectDialog(DirectorDialog):
    def __init__(self, owner, entry=None):
        record = dict(entry or {'id': 'user:' + uuid4().hex, 'origin': 'Custom'})
        super().__init__(owner, 'Edit System Instruction' if entry else 'New System Instruction',
                         'Effect details — Prompt Director   •   ID: ' + record['id'], name='instructionDialog')
        self.owner = owner
        self.entry = record
        self.resize(1040, min(820, self.screen().availableGeometry().height() - 50))
        layout = self.body
        columns = QHBoxLayout()
        columns.setSpacing(20)
        layout.addLayout(columns, 1)
        left = QVBoxLayout()
        left.setSpacing(4)
        left.setContentsMargins(0, 0, 0, 0)
        form_panel = QWidget()
        form_panel.setLayout(left)
        form_scroll = QScrollArea()
        form_scroll.setWidgetResizable(True)
        form_scroll.setWidget(form_panel)
        form_scroll.setStyleSheet('QScrollArea, QScrollArea > QWidget > QWidget {background:transparent;border:0}')
        columns.addWidget(form_scroll, 3)
        self.name = QLineEdit(self.entry.get('name', ''))
        self.category = DirectorComboBox()
        self.category.setEditable(True)
        self.category.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.category.addItems(sorted({e['category'] for e in load_effects(owner.settings)}))
        self.category.setCurrentText(self.entry.get('category', 'General'))
        left.addWidget(label('NAME', 'title'))
        left.addWidget(self.name)
        left.addSpacing(2)
        left.addWidget(label('CATEGORY', 'title'))
        left.addWidget(self.category)
        routing = QFrame()
        routing.setObjectName('section')
        left.addSpacing(3)
        form = QFormLayout(routing)
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setVerticalSpacing(5)
        form.setContentsMargins(14, 12, 14, 12)
        form.addRow(label('ROUTING & MODEL SETTINGS', 'accent'))
        left.addWidget(routing)
        self.target = DirectorComboBox()
        for key, caption in TARGETS.items():
            self.target.addItem('All prompt surfaces' if key == 'both' else caption, key)
        self.target.addItem('Global instructions', 'global')
        self.target.setCurrentIndex(max(0, self.target.findData(self.entry.get('target', 'both'))))
        self.menu = QCheckBox('Show in menu')
        self.menu.setChecked(self.entry.get('show_in_menu', False))
        self.prompt = QTextEdit()
        self.prompt.setPlainText(self.entry.get('prompt', ''))
        self.prompt.setAcceptRichText(False)
        install_spellcheck(self.prompt)
        self.thumbnail = QLineEdit(self.entry.get('thumbnail', ''))
        self.preview = QLineEdit(self.entry.get('preview', self.entry.get('audio', '')))
        form.addRow(label('APPLY TO', 'muted'), self.target)
        from .model_picker import ProviderCombo
        self.refinement_model = ProviderCombo()
        DirectorComboBox.apply_style(self.refinement_model)
        self.refinement_model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.refinement_model.addItem('Use current model (any model)', None)
        picker = owner.provider_button
        for index in range(picker.count()):
            provider, model = picker.itemData(index)
            self.refinement_model.addItem(picker.itemText(index), dict(provider=provider, model=model))
        saved = self.entry.get('refinement_model')
        index = self.refinement_model.findData(saved)
        if saved and index < 0:
            self.refinement_model.addItem(saved.get('provider', '') + ' · ' + saved.get('model', ''), saved)
            index = self.refinement_model.count() - 1
        self.refinement_model.setCurrentIndex(max(0, index))
        form.addRow(label('PROMPT REFINEMENT MODEL', 'muted'), self.refinement_model)
        form.addRow(self.menu)
        left.addSpacing(3)
        left.addWidget(label('REFINEMENT INSTRUCTION / SYSTEM INSTRUCTION PROMPT', 'title'))
        description = QHBoxLayout()
        description.addWidget(label('Refinement instruction', 'muted'), 1)
        words = label('', 'muted')
        def count():
            words.setText(f'{len(self.prompt.toPlainText().split())} words / 2,000 max')
        self.prompt.textChanged.connect(count)
        count()
        description.addWidget(words)
        left.addLayout(description)
        self.prompt.setMinimumHeight(66)
        self.prompt.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        left.addWidget(self.prompt, 1)
        left.addSpacing(4)
        tools = QHBoxLayout()
        self.rewriters = []
        for text, expand in [('✦ Refine with AI', False), ('Expand detail', True)]:
            button = ActionButton(text, role='normal' if expand else 'primary')
            self.rewriters.append(button)
            button.setToolTip('Edit the writing instructions in Settings → Effect refinement.')
            button.clicked.connect(lambda checked=False, detail=expand: self.rewrite(detail))
            tools.addWidget(button)
        left.addLayout(tools)
        self.rewrite_status = label('Review the AI revision before saving. Ctrl+Z restores your draft.', 'muted')
        self.rewrite_status.setWordWrap(True)
        left.addWidget(self.rewrite_status)
        columns.addWidget(divider(True))
        media = QVBoxLayout()
        media.setSpacing(5)
        media_panel = QWidget()
        media_panel.setLayout(media)
        media.setContentsMargins(0, 0, 0, 0)
        media_scroll = QScrollArea()
        media_scroll.setWidgetResizable(True)
        media_scroll.setWidget(media_panel)
        media_scroll.setStyleSheet('QScrollArea, QScrollArea > QWidget > QWidget {background:transparent;border:0}')
        columns.addWidget(media_scroll, 2)
        media.addWidget(label('TILE THUMBNAIL & MEDIA'))
        self.thumbnail_preview = QLabel('Choose artwork or generate a thumbnail')
        self.thumbnail_preview.setFixedHeight(min(210, max(142, self.height() - 610)))
        self.thumbnail_preview.setAlignment(Qt.AlignCenter)
        self.thumbnail_preview.setStyleSheet('background:#0e1827;border:1px solid #3b526b;border-radius:8px')
        media.addWidget(self.thumbnail_preview)
        from .effect_thumbnail import model_label
        self.generate = ActionButton('✦ Generate thumbnail', role='primary')
        self.generate.setToolTip('Change the model and templates in Settings → Effect thumbnails.')
        self.generate.clicked.connect(lambda: self.generate_thumbnail())
        from .effect_thumbnail import FIELDS, TEMPLATE, DEFAULT, TEMPLATES
        self.override = QCheckBox('Custom image prompt')
        self.override.setToolTip('Use a custom prompt instead of either template for this instruction.')
        self.override.setChecked(self.entry.get('thumbnail_prompt_enabled', False))
        from .thumbnail_prompt_edit import ThumbnailPromptEdit
        self.image_prompt = ThumbnailPromptEdit()
        self.image_prompt.setAccessibleName('Custom thumbnail prompt')
        self.image_prompt.setAcceptRichText(False)
        self.image_prompt.setFixedHeight(86)
        self.image_prompt.setPlaceholderText('Describe the thumbnail or insert a field…')
        self.image_prompt.setPlainText(self.entry.get('thumbnail_prompt', owner.settings.value(TEMPLATE, DEFAULT, str)))
        prompt_row = QHBoxLayout()
        prompt_row.addWidget(self.override)
        prompt_row.addStretch()
        self.thumbnail_mode = SegmentedViewSwitch([
            (title, title + ' thumbnail', QIcon(str(Path(__file__).parent / 'assets' /
                                                    f'thumbnail-{title.lower()}.svg')))
            for title in TEMPLATES
        ])
        self.thumbnail_mode.buttons['Character'].setChecked(True)
        self.thumbnail_mode.setDisabled(self.override.isChecked())
        self.override.toggled.connect(self.thumbnail_mode.setDisabled)

        def seed_custom_prompt(enabled):
            if enabled and 'thumbnail_prompt' not in self.entry and not self.image_prompt.document().isModified():
                key, default = TEMPLATES[self.thumbnail_mode.group.checkedButton().objectName()]
                self.image_prompt.setPlainText(owner.settings.value(key, default, str))

        self.override.toggled.connect(seed_custom_prompt)
        prompt_row.addWidget(self.thumbnail_mode)
        self.insert_field = ActionButton('Insert', compact=True)
        fields = QMenu(self.insert_field)
        for caption, token in FIELDS.items():
            action = fields.addAction(self.image_prompt.icons[token], caption)
            action.setToolTip(token)
            action.triggered.connect(lambda _, value=token: self.insert_prompt_field(value))
        self.insert_field.setMenu(fields)
        prompt_row.addWidget(self.insert_field)
        media.addLayout(prompt_row)
        media.addWidget(self.image_prompt)
        for control in (self.image_prompt, self.insert_field):
            control.setVisible(self.override.isChecked())
            self.override.toggled.connect(control.setVisible)
        media.addWidget(self.generate)
        self.status = label(model_label(owner.settings), 'muted')
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setWordWrap(True)
        media.addWidget(self.status)
        form = QFormLayout()
        form.setVerticalSpacing(4)
        for caption, field, filt in [('Thumbnail', self.thumbnail, 'Images (*.png *.jpg *.webp *.gif)'),
                                   ('Preview / sound', self.preview, 'Media (*.mp4 *.webm *.mov *.mkv *.gif *.wav *.mp3 *.ogg *.flac *.m4a *.aac *.opus)')]:
            row = QHBoxLayout(); row.addWidget(field)
            choose = ActionButton('Browse…', compact=True)
            choose.clicked.connect(lambda _, f=field, fl=filt: self.choose(f, fl))
            row.addWidget(choose); form.addRow(label(caption, 'muted'), row)
        media.addLayout(form)
        media.addSpacing(3)
        from .local_widgets import GenerationLog
        self.log = GenerationLog(); self.log.output.setMaximumHeight(95)
        self.log.hide(); media.addWidget(self.log)
        self.artwork_revision = 0
        self.thumbnail.editingFinished.connect(self.preview_thumbnail)
        self.preview_thumbnail()
        media.addWidget(label('METADATA & BEHAVIOR'))
        self.draggable = QCheckBox('Draggable to active system instructions')
        self.quick_filter = QCheckBox('Include in quick filters')
        self.draggable.setChecked(self.entry.get('draggable', True))
        self.quick_filter.setChecked(self.entry.get('quick_filter', True))
        media.addWidget(self.draggable)
        media.addWidget(self.quick_filter)
        self.priority = DirectorComboBox()
        self.priority.addItems(['High', 'Normal', 'Low'])
        self.priority.setCurrentText(self.entry.get('priority', 'Normal'))
        priority = QHBoxLayout()
        priority.addWidget(label('Default priority', 'muted'))
        priority.addWidget(self.priority)
        priority.addStretch()
        media.addLayout(priority)
        media.addStretch()
        if entry:
            self.footer_button('Delete Instruction', self.delete_instruction, role='danger', left=True,
                               icon=QIcon(str(Path(__file__).parent/'assets/toolbar-delete.svg')))
        self.footer_button('Cancel', self.reject)
        self.footer_button('Save Changes', self.save, role='primary', default=True)
        import threading
        self.cancel_generation = threading.Event()
        self.job_serial = 0

    def preview_thumbnail(self):
        from PySide6.QtGui import QImageReader
        self.artwork_revision += 1
        revision = self.artwork_revision
        value = self.thumbnail.text()
        height = self.thumbnail_preview.height() - 4
        def load():
            reader = QImageReader(media_path(value))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(348, height, Qt.KeepAspectRatio))
            return reader.read()
        def ready(image):
            if revision != self.artwork_revision:
                return
            if image is None or image.isNull():
                self.thumbnail_preview.setText('Choose artwork or generate a thumbnail')
            else:
                self.thumbnail_preview.setPixmap(QPixmap.fromImage(image))
        if value:
            self.owner.start_disk_job(load, (), ready, lambda _: ready(None), activity=False)
        else:
            ready(None)

    def rewrite(self, expand=False):
        from .ai import _structured_raw, _parse_json, response_schemas
        draft = self.prompt.toPlainText()
        if not draft.strip():
            self.rewrite_status.setText('Enter an instruction to refine.')
            return
        previous = getattr(self.owner, '_effect_ai_choice', None)
        try:
            self.owner._effect_ai_choice = self.refinement_model.currentData()
            credentials = self.owner.ai_credentials(interactive=False)
        finally:
            self.owner._effect_ai_choice = previous
        if not credentials:
            self.rewrite_status.setText('Configure the selected writing model in Settings.')
            return
        from .effect_refinement import SETTING, DEFAULT, directive
        template = self.owner.settings.value(SETTING, DEFAULT, str)
        rules = directive(template or DEFAULT, draft, expand)
        timeout = self.owner.settings.value('api_timeout', 400, int)

        def work():
            raw = _structured_raw([], *credentials, rules, timeout, schema=response_schemas.EFFECT_INSTRUCTION)
            result = _parse_json(raw)['prompt'].strip()
            if not result:
                raise ValueError('The writing model returned an empty instruction.')
            return result

        self.rewrite_serial = getattr(self, 'rewrite_serial', 0) + 1
        serial = self.rewrite_serial
        def finish(result='', error=''):
            if self.cancel_generation.is_set() or self.rewrite_serial != serial or not self.isVisible():
                return
            for button in self.rewriters:
                button.setEnabled(True)
            if self.prompt.toPlainText() != draft:
                self.rewrite_status.setText('Kept your newer draft.')
            elif error:
                self.rewrite_status.setText('Refinement failed. Check the selected writing model.')
            else:
                self.prompt.selectAll()
                self.prompt.insertPlainText(result)
                self.rewrite_status.setText('Review the new wording before saving. Ctrl+Z restores the previous draft.')
        for button in self.rewriters:
            button.setEnabled(False)
        self.rewrite_status.setText('Refining instruction…')
        self.owner.start_disk_job(work, (), finish, lambda error: finish(error=error))

    def delete_instruction(self):
        if QMessageBox.question(self, 'Delete instruction', 'Remove this instruction from the library?') == QMessageBox.Yes:
            remove_effect(self.owner.settings, self.entry)
            self.accept()

    def choose(self, field, filt):
        path = choose_document_open(self, 'Choose media', '', filt)
        if path:
            field.setText(path)
            if field is self.thumbnail:
                self.preview_thumbnail()

    def insert_prompt_field(self, value):
        self.image_prompt.insertPlainText(value)
        self.image_prompt.setFocus()

    def generate_thumbnail(self, mode=None):
        if not self.name.text().strip() or not self.prompt.toPlainText().strip():
            self.status.setText('Enter a name and refinement instruction first.'); return
        from .effect_thumbnail import compose, TEMPLATES, MODEL, model_label
        settings = self.owner.settings
        try:
            custom = self.override.isChecked()
            mode = mode or self.thumbnail_mode.group.checkedButton().objectName()
            key, default = TEMPLATES[mode]
            template = self.image_prompt.toPlainText() if custom else settings.value(key, default, str)
            prompt = compose(template, self.name.text(), self.prompt.toPlainText(),
                             category=self.category.currentText(), custom=custom)
        except ValueError as error:
            self.status.setText(str(error))
            return
        tools = self.owner._available_artwork_tools(selected=settings.value(MODEL, '', str))
        if not tools:
            self.status.setText(f'{model_label(settings)} is unavailable. Check Settings → Effect thumbnails.')
            return
        tool = tools[0]
        if tool.provider == 'local':
            from dataclasses import replace
            tool = replace(tool, config=dict(tool.config or {}, image_width=1024, image_height=608))
        from .artwork_tools import render_artwork
        import threading
        self.cancel_generation = threading.Event()
        self.job_serial += 1
        serial = self.job_serial
        self.generate.setEnabled(False)
        self.status.setText(f'Generating thumbnail · {tool.label}…')
        self.log.clear(); self.log.setVisible(tool.provider == 'local')
        def ready(result):
            if serial != self.job_serial: return
            self.generate.setEnabled(True)
            path = result.get('effect-thumbnail', '')
            self.thumbnail.setText(path)
            if path:
                self.thumbnail_preview.setPixmap(QPixmap(path).scaled(380, 140, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.status.setText('Thumbnail ready.' if path else 'No image returned.')
        def failed(message):
            if serial == self.job_serial:
                self.generate.setEnabled(True); self.status.setText(str(message)[:700])
                self.log.receive_event({'kind': 'error', 'message': str(message)})
        def progress(event):
            if serial != self.job_serial: return
            self.log.receive_event(event)
            if event.get('kind') == 'preview' and event.get('media') == 'image':
                self.thumbnail_preview.setPixmap(QPixmap(event['path']).scaled(380, 140, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            elif event.get('kind') == 'progress':
                from .local_widgets import progress_text
                self.status.setText(progress_text(event))
        self._thumbnail_render_job=self.owner.start_render_job(render_artwork, ([{
            'id': 'effect-thumbnail', 'artworkPrompt': prompt}], tool), ready, failed, title='Effect thumbnail · '+self.name.text(),
            source='local' if tool.provider=='local' else 'cloud',model=tool.model,project_id='',
            progress=progress, cancel=self.cancel_generation,cancelled=lambda:failed('Thumbnail render cancelled.'))
        self._thumbnail_render_job.recipe['refresh'] = lambda: self.generate_thumbnail(mode)

    def done(self, result):
        self.artwork_revision += 1
        self.cancel_generation.set()
        self.job_serial += 1
        job=getattr(self,'_thumbnail_render_job',None)
        if job:self.owner.render_queue.cancel_job(job.id)
        super().done(result)

    def save(self):
        if not self.name.text().strip() or not self.prompt.toPlainText().strip():
            QMessageBox.information(self, 'Effect', 'Enter a name and refinement instruction.'); return
        if len(self.prompt.toPlainText().split()) > 2000:
            self.status.setText('Shorten the instruction to 2,000 words before saving.')
            return
        if self.override.isChecked() and not self.image_prompt.toPlainText().strip():
            self.status.setText('Enter an image prompt or turn off the custom prompt.')
            self.image_prompt.setFocus()
            return
        if self.override.isChecked() or 'thumbnail_prompt' in self.entry or self.image_prompt.document().isModified():
            self.entry.update(thumbnail_prompt=self.image_prompt.toPlainText(),
                              thumbnail_prompt_enabled=self.override.isChecked())
        self.entry.update(draggable=self.draggable.isChecked(), quick_filter=self.quick_filter.isChecked(),
                          priority=self.priority.currentText())
        preview = self.preview.text().strip()
        self.entry.update(name=self.name.text().strip(), category=self.category.currentText().strip() or 'General',
            refinement_model=self.refinement_model.currentData(),
            target=self.target.currentData(), show_in_menu=self.menu.isChecked(),
            prompt=self.prompt.toPlainText().strip(), thumbnail=self.thumbnail.text().strip(), preview=preview)
        if Path(preview).suffix.lower() in AUDIO_SUFFIXES:
            self.entry['audio'] = preview
        else:
            self.entry.pop('audio', None)
        save_effect(self.owner.settings, self.entry)
        self.accept()


class EffectList(QListWidget):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel

    def startDrag(self, actions):
        item = self.currentItem()
        entry = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not entry or not entry.get('prompt'):
            return
        data = QMimeData()
        data.setData(MIME, entry['id'].encode())
        drag = QDrag(self); drag.setMimeData(data); drag.setPixmap(item.icon().pixmap(128, 80))
        self.panel.stop_preview()
        drag.exec(Qt.DropAction.CopyAction)


class ActiveInstructions(QScrollArea):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setWidgetResizable(True)
        self.setAcceptDrops(True)
        self.setMinimumHeight(70)
        self.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.setContextMenuPolicy(Qt.PreventContextMenu)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.content = QWidget()
        self.content.setObjectName('activeStrip')
        self.setWidget(self.content)
        self.row = QHBoxLayout(self.content)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(11)
        self.entries = []
        self.base = BaselineCard(panel.baseline)
        self.edit_baseline = self.base.edit
        self.edit_baseline.clicked.connect(lambda: BaselineDialog(panel.owner).exec())
        self.row.addWidget(self.base)
        self.setMinimumWidth(0)
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def dragEnterEvent(self, event):
        # A library item excluded from this strip can still refine a segment.
        if event.mimeData().hasFormat(MOVE):
            event.acceptProposedAction()
        elif event.mimeData().hasFormat(MIME) and self._can_add(event.mimeData()):
            event.acceptProposedAction()

    def _can_add(self, data):
        key = bytes(data.data(MIME)).decode('utf8', 'replace')
        return any(e['id'] == key and e.get('draggable', True) for e in self.panel.entries)

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        if event.mimeData().hasFormat(MOVE):
            key = bytes(event.mimeData().data(MOVE)).decode()
            source = next((i for i,e in enumerate(self.entries) if e['id']==key),None)
            if source is None:
                return
            x = event.position().x() + self.horizontalScrollBar().value()
            dest = min(range(len(self.entries)), key=lambda i: abs(self.row.itemAt(i+1).widget().geometry().center().x()-x))
            if dest != source:
                self.change(source,dest-source)
            event.acceptProposedAction()
            return
        key = bytes(event.mimeData().data(MIME)).decode('utf8', 'replace')
        if not self._can_add(event.mimeData()):
            return
        self.add_key(key)
        event.acceptProposedAction()

    def restore(self):
        by_id = {e['id']: e for e in self.panel.entries}
        self.entries = [by_id[key] for key in active_keys(self.panel.owner.settings) if key in by_id]
        self.rebuild()

    def add_key(self, key):
        entry = next((e for e in self.panel.entries if e['id'] == key), None)
        if not entry or not entry.get('prompt') or entry in self.entries:
            return
        rank = {'High': 0, 'Normal': 1, 'Low': 2}
        priority = rank.get(entry.get('priority'), 1)
        index = next((i for i, e in enumerate(self.entries) if rank.get(e.get('priority'), 1) > priority), len(self.entries))
        self.entries.insert(index, entry)
        self.panel.record_use(entry)
        self.rebuild(index)

    def change(self, index, delta):
        entry = self.entries.pop(index)
        if delta:
            self.entries.insert(index + delta, entry)
        self.rebuild(max(0, index + delta))

    def rebuild(self, selected=None):
        while self.row.count() > 1:
            child = self.row.takeAt(1).widget()
            if child:
                child.hide()
                child.deleteLater()
        for i, entry in enumerate(self.entries):
            card = ActiveCard(self, i, entry, i == (0 if selected is None else selected))
            self.row.addWidget(card)
        self.drop = DropTile()
        self.row.addWidget(self.drop,1)
        self.fit_cards()
        self.panel.owner.settings.setValue('effects/active', json.dumps([e['id'] for e in self.entries]))
        if selected is not None:
            card = self.row.itemAt(selected+1).widget()
            QTimer.singleShot(0,card,lambda: self.ensureWidgetVisible(card,5,0))

    def fit_cards(self):
        cell, height = self.panel.card_dimensions()
        scale = self.panel.card_scale
        self.base.setFixedWidth(max(2*cell, round(285*scale)))
        for i in range(len(self.entries)):
            card = self.row.itemAt(i+1).widget()
            card.setFixedWidth(cell)
            card.position_remove()
            card.update()
        self.drop.setMinimumWidth(cell)
        self.content.setMinimumWidth(self.row.minimumSize().width())
        self.content.setFixedHeight(max(height, self.base.minimumSizeHint().height(),
                                       self.base.heightForWidth(self.base.width())))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'drop'):
            self.fit_cards()


def quick_category(entry):
    if entry.get('quick_filter', True):
        return (entry.get('category') or '').strip() or 'General'
    return None


class CategoryRow(QWidget):
    """Keep whole category buttons visible and offer the remaining names in a menu."""
    chosen = Signal(object)

    def __init__(self):
        super().__init__()
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(6)
        self.row.setSizeConstraint(QHBoxLayout.SetNoConstraint)
        self.buttons = {}
        self.more = QPushButton('More')
        self.more.setAccessibleName('More categories')
        self.more.setCheckable(True)
        self.menu = QMenu(self.more)
        self.more.setMenu(self.menu)
        self.row.addWidget(self.more)
        self.row.addStretch()
        self.selected = None

    def update_counts(self, entries, selected):
        counts = Counter(name for e in entries if (name := quick_category(e)))
        self.selected = selected if selected in counts else None
        options = {None: len(entries), **dict(sorted(counts.items(), key=lambda pair: pair[0].casefold()))}
        for key in self.buttons.keys() - options.keys():
            button = self.buttons.pop(key)
            self.row.removeWidget(button)
            button.hide()
            button.deleteLater()
        for index, (key, count) in enumerate(options.items()):
            if key not in self.buttons:
                button = QPushButton()
                button.setCheckable(True)
                button.clicked.connect(lambda _, name=key: self.chosen.emit(name))
                self.row.insertWidget(index, button)
                self.buttons[key] = button
            button = self.buttons[key]
            button.setText(f'{key or "All"} ({count})'.replace('&', '&&'))
            button.setChecked(key == self.selected)
        self.setVisible(bool(entries))
        self.fit()
        return self.selected

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        if not self.buttons:
            return
        gap = self.row.spacing()
        keys = sorted(self.buttons, key=lambda k: (k is not None, k != self.selected, (k or '').casefold()))
        widths = {k: self.buttons[k].sizeHint().width() + gap for k in keys}
        remaining = self.width() + gap
        if sum(widths.values()) > remaining:
            remaining -= self.more.sizeHint().width() + gap
        self.menu.clear()
        for key in keys:
            visible = widths[key] <= remaining
            button = self.buttons[key]
            button.setVisible(visible)
            if visible:
                remaining -= widths[key]
            else:
                action = self.menu.addAction(button.text())
                action.setCheckable(True)
                action.setChecked(button.isChecked())
                action.triggered.connect(lambda _, name=key: self.chosen.emit(name))
        self.more.setVisible(not self.menu.isEmpty())
        hidden_selection = self.selected is not None and self.buttons[self.selected].isHidden()
        self.more.setChecked(hidden_selection)
        self.more.setToolTip(self.selected if hidden_selection else 'More categories')


class EffectsPanel(QWidget):
    apply_requested = Signal(dict, str)

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.media_cache = {}; self.preview_choices = []; self.preview_index = 0
        self.audit_serial = 0; self.audit_cancel = threading.Event(); self.audit_started = False; self.disposed = False
        self.audit_timer = QTimer(self); self.audit_timer.setSingleShot(True); self.audit_timer.timeout.connect(self.audit_media)
        self.setObjectName('effectsPanel')
        self.uses = owner.settings.value('effects/uses', {}) or {}
        try:self.favorites=set(json.loads(owner.settings.value('effects/favorites','[]')))
        except (ValueError,TypeError):self.favorites=set()
        self.setContextMenuPolicy(Qt.PreventContextMenu)
        self.card_scale = 1.0
        self.card_width = 152
        outer = QVBoxLayout(self)
        outer.setSizeConstraint(QVBoxLayout.SetNoConstraint)
        outer.setContentsMargins(0,0,0,0)
        outer.setSpacing(0)
        mast = QFrame()
        mast.setObjectName('mast')
        heading = QHBoxLayout(mast)
        heading.setContentsMargins(16,8,16,8)
        self.heading = label('SYSTEM INSTRUCTIONS WORKSPACE','workspaceTitle')
        heading.addWidget(self.heading)
        self.project_label = label('', 'projectName')
        self.project_label.setTextFormat(Qt.PlainText)
        from PySide6.QtWidgets import QSizePolicy
        self.project_label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.project_label.setMinimumWidth(0)
        heading.addWidget(self.project_label,1)
        self.new = QPushButton('＋ New')
        self.new.clicked.connect(lambda: self.edit(None))
        heading.addWidget(self.new)
        self.tools = QToolButton()
        self.tools.setText('•••')
        self.tools.setToolTip('Selected instruction actions')
        self.tools.clicked.connect(self.preview_menu)
        heading.addWidget(self.tools)
        outer.addWidget(mast)
        self.body = layout = QVBoxLayout()
        outer.addLayout(layout,1)
        layout.setContentsMargins(16,15,16,0)
        layout.setSpacing(13)
        active = QFrame()
        active.setObjectName('section')
        top = QVBoxLayout(active)
        top.setContentsMargins(13,12,13,11)
        top.setSpacing(6)
        top.addWidget(label('ACTIVE SYSTEM INSTRUCTIONS'))
        hint = label('Tiles in this top panel are active and passed to the model with your request. Drag tiles from the library below.', 'muted')
        hint.setWordWrap(True)
        top.addWidget(hint)
        top.addSpacing(6)
        self.baseline = QCheckBox('Enabled')
        self.baseline.setChecked(owner.settings.value('effects/baseline', True, bool))
        self.baseline.toggled.connect(lambda on: owner.settings.setValue('effects/baseline', on))
        self.active = ActiveInstructions(self)
        top.addWidget(self.active)
        from PySide6.QtWidgets import QSplitter
        self.split = QSplitter(Qt.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(10)
        self.split.setStyleSheet('QSplitter::handle:vertical { background:#555; margin:4px 0 } QSplitter::handle:hover { background:#6ea8ff }')
        layout.addWidget(self.split,1)
        self.split.addWidget(active)
        section = QFrame()
        section.setObjectName('section')
        self.split.addWidget(section)
        self.split.setStretchFactor(0,0)
        self.split.setStretchFactor(1,1)
        self.split.splitterMoved.connect(lambda *_: owner.settings.setValue('effects/section_split', self.split.saveState()))
        layout = QVBoxLayout(section)
        layout.setContentsMargins(13,12,13,8)
        layout.setSpacing(10)
        row = QHBoxLayout()
        self.count_label = label('', 'muted')
        row.addWidget(label('INSTRUCTION LIBRARY'))
        row.addStretch()
        row.addWidget(self.count_label)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.search = QLineEdit(); self.search.setObjectName('search')
        assets = Path(__file__).parent/'assets'
        self.search.addAction(QIcon(str(assets/'settings-search.svg')),QLineEdit.LeadingPosition)
        self.search.setPlaceholderText('Search system instructions, camera presets, prompt formatting, expressive effects…')
        self.search.setClearButtonEnabled(True); row.addWidget(self.search)
        layout.addLayout(row)
        self.category = None
        filters = QHBoxLayout()
        self.sort = DirectorComboBox()
        self.sort.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.sort.setMinimumContentsLength(9)
        self.sort.addItems(['Sort: Library','Sort: Name','Sort: Favorites','Sort: Priority','Sort: Popular'])
        self.sort.setCurrentIndex(4)
        self.sort.currentIndexChanged.connect(self.filter)
        self.categories = CategoryRow()
        self.categories.chosen.connect(self.choose_category)
        layout.addWidget(self.categories)
        self.view_switch = SegmentedViewSwitch([
            (name, name.title() + ' view', QIcon(str(assets / f'toolbar-{name}.svg')))
            for name in ('grid', 'list')
        ])
        self.grid = self.view_switch.buttons['grid']
        self.list_view = self.view_switch.buttons['list']
        self.tile_size = QSpinBox()
        self.tile_size.setRange(100, 300)
        self.tile_size.setSpecialValueText('Auto')
        self.tile_size.setSingleStep(12)
        self.tile_size.setKeyboardTracking(False)
        self.tile_size.setAccessibleName('Tile size')
        self.tile_size.setToolTip('Tile size for active instructions and library')
        self.tile_size.setValue(owner.settings.value('effects/workspace_tile_size',0,int))
        filters.addWidget(label('Size','muted'))
        filters.addWidget(self.tile_size)
        filters.addWidget(self.view_switch)
        filters.addStretch()
        filters.addWidget(self.sort)
        layout.addLayout(filters)
        (self.list_view if owner.settings.value('effects/list_view',False,bool) else self.grid).setChecked(True)
        self.list_view.toggled.connect(self.resize_tiles)
        self.tiles = EffectList(self)
        self.tiles.setItemDelegate(LibraryDelegate(self.tiles))
        self.tiles.setMouseTracking(True)
        self.tiles.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.tiles.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tiles.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.tiles.setContextMenuPolicy(Qt.PreventContextMenu)
        self.tiles.setObjectName('effectTiles')
        self.tiles.setViewMode(QListWidget.ViewMode.IconMode)
        self.tiles.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.tiles.setMovement(QListWidget.Movement.Static)
        self.tiles.setWordWrap(True); self.tiles.setSpacing(0)
        layout.addWidget(self.tiles, 1)
        self.player = QMediaPlayer(self); self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.sink = QVideoSink(self); self.player.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self.frame)
        self.player.setLoops(QMediaPlayer.Loops.Infinite)
        self.active_item = None
        self.search.textChanged.connect(self.filter)
        self.tiles.currentItemChanged.connect(self.select)
        self.tiles.itemDoubleClicked.connect(lambda *_: self.edit_current())
        self.tiles.itemClicked.connect(self.tile_clicked)
        self.tile_size.valueChanged.connect(self.resize_tiles)
        self.tile_size.valueChanged.connect(self.fit_active_section)
        self.reflow=QTimer(self);self.reflow.setSingleShot(True);self.reflow.timeout.connect(self.resize_tiles)
        self.availability = QTimer(self); self.availability.setInterval(400)
        self.availability.timeout.connect(self.update_available); self.availability.start()
        self.apply_scale()
        self.reload(); self.resize_tiles(); self.update_available()
        state = owner.settings.value('effects/section_split')
        if state:
            self.split.restoreState(state)
        else:
            self.split.setSizes([self.active.content.height()+100, 500])

    def reload(self):
        self.entries = load_effects(self.owner.settings)
        self.active.restore()
        self.filter()
        if self.audit_started:self.schedule_media_audit(force=True)

    def choose_category(self, category):
        self.category = category
        self.filter()

    def filter(self, *_):
        self.stop_preview(); self.tiles.clear()
        query = self.search.text().strip().casefold()
        entries = self.entries
        if query:
            fields = ('id', 'name', 'category', 'anatomy', 'stage', 'species', 'prompt', 'match_instruction', 'description')
            entries = [e for e in entries if query in json.dumps(
                [e.get(key, '') for key in fields], ensure_ascii=False).casefold()]
        self.category = self.categories.update_counts(entries, self.category)
        if self.sort.currentIndex()==4:
            entries = sorted(entries,key=lambda e: -self.uses.get(e['id'],0))
        elif self.sort.currentIndex():
            key = (lambda e: e['name'].casefold(), lambda e: e['id'] not in self.favorites,
                   lambda e: {'High':0, 'Low':2}.get(e.get('priority'), 1))[self.sort.currentIndex()-1]
            entries = sorted(entries, key=key)
        for e in entries:
            if self.category is not None and quick_category(e) != self.category:
                continue
            label = ('▶ ' if e.get('audio') else '') + e['name']
            icon = self.entry_icon(e)
            item = QListWidgetItem(icon, label)
            item.setData(Qt.ItemDataRole.UserRole, e)
            item.setToolTip(e.get('thumbnail_note', '') + '\n' + e.get('prompt', e.get('description', '')))
            self.tiles.addItem(item)
        self.count_label.setText(f'({self.tiles.count()} Items Available)')
        if self.tiles.count(): self.tiles.setCurrentRow(0)
        else: self.select(None)
        self.resize_tiles()

    def minimumSizeHint(self):
        return QSize(334, self.layout().minimumSize().height())

    def apply_scale(self):
        import re
        # Qt maps logical pixels to the screen device ratio. Apply Director's scale once.
        scale = self.card_scale = self.owner.settings.value('ui_text_scale',100,int)/100
        css = re.sub(r'(?<![.0-9])([0-9]+)px',lambda m:f'{round(int(m[1])*scale)}px', WORKSPACE)
        self.setStyleSheet(STYLE + css)
        self.sort.setFixedWidth(max(144, round(144*scale)))
        self.categories.setFixedHeight(round(32*scale))
        self.categories.fit()
        self.tiles.setMinimumHeight(round(90*scale))
        self.active.row.setSpacing(round(9*scale))
        self.active.base.layout().setContentsMargins(*(round(10*scale) for _ in range(4)))
        self.reflow.start(0)

    def fit_active_section(self):
        top, bottom = self.split.sizes()
        needed = self.active.content.height() + self.active.horizontalScrollBar().sizeHint().height()
        target = top + needed - self.active.height()
        self.split.setSizes([max(1,target), max(1,top+bottom-target)])

    def card_dimensions(self):
        scale = self.card_scale
        width = self.card_width
        return width, round((width-20*scale)*.59+74*scale)

    def resize_tiles(self, *_):
        size = 0 if self.tile_size.value() == self.tile_size.minimum() else self.tile_size.value()
        listing=self.list_view.isChecked()
        self.tiles.setViewMode(QListWidget.ViewMode.ListMode if listing else QListWidget.ViewMode.IconMode)
        # Switching QListView modes resets drag support, including on the return to grid.
        self.tiles.setDragDropMode(QListWidget.DragOnly)
        self.tiles.setFlow(QListWidget.Flow.TopToBottom if listing else QListWidget.Flow.LeftToRight)
        self.tiles.setWrapping(not listing)
        scale = self.card_scale
        available = max(1, self.tiles.viewport().width()-2)
        desired = round((max(112,size) if size else 150)*scale)
        columns = max(1, round(available/desired))
        cell = min(available//columns, round(desired*1.12)) if not size else min(available, desired)
        cell = max(round(112*scale),cell)
        self.card_width = cell - round(7*scale)
        width,height = self.card_dimensions()
        height += round(7*scale)
        thumb = round(width*.54) if listing else width-round(20*scale)
        self.tiles.setIconSize(QSize(thumb,round(thumb*.59)))
        self.tiles.setGridSize(QSize() if listing else QSize(cell,height))
        for index in range(self.tiles.count()):
            self.tiles.item(index).setSizeHint(QSize(available,round(thumb*.59+20*scale)) if listing else QSize(cell,height))
        self.owner.settings.setValue('effects/list_view',listing)
        self.owner.settings.setValue('effects/workspace_tile_size', size)
        self.active.fit_cards()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not hasattr(self,'reflow'):return
        narrow = self.width()<600
        self.heading.setText('INSTRUCTIONS' if narrow else 'SYSTEM INSTRUCTIONS WORKSPACE')
        self.project_label.setVisible(not narrow)
        self.body.setContentsMargins(*( (6,7,6,0) if narrow else (16,15,16,0) ))
        self.new.setMinimumWidth(round(60*self.card_scale))
        self.search.setPlaceholderText('Search instructions and effects…' if narrow else
            'Search system instructions, camera presets, prompt formatting, expressive effects…')
        self.reflow.start(0)

    def tile_icon(self,entry):
        icon=QIcon(self.media_cache.get(entry['id'], {}).get('thumbnail') or media_path(entry.get('thumbnail')))
        if not icon.isNull():
            return icon
        # Legacy/custom presets have no catalog artwork. Give them a real tile
        # using existing vector icons; bundled effect images remain untouched.
        pix=QPixmap(192,120);pix.fill(QColor('#222a36'))
        painter=QPainter(pix)
        symbol='toolbar-preview.svg' if entry.get('category')=='Camera' else 'ai-prompt.svg'
        mark=QIcon(str(Path(__file__).parent/'assets'/symbol)).pixmap(54,54)
        painter.drawPixmap((pix.width()-mark.width())//2,24,mark)
        painter.setPen(QColor('#9db5c9'));painter.drawText(pix.rect().adjusted(8,82,-8,-8),Qt.AlignmentFlag.AlignCenter,entry.get('category','Custom'))
        painter.end()
        return QIcon(pix)

    def entry_icon(self, entry):
        icon = self.tile_icon(entry)
        if entry.get('audio') or entry.get('category') == 'Sound' and any(c['kind']=='audio' for c in preview_sources(entry)):
            pix = icon.pixmap(192,120); painter = QPainter(pix); center = pix.rect().center()
            painter.setPen(Qt.PenStyle.NoPen); painter.setBrush(QColor(12,20,28,210)); painter.drawEllipse(center,21,21)
            painter.setBrush(QColor('white')); painter.drawPolygon(QPolygon([center+QPoint(-5,-10), center+QPoint(-5,10), center+QPoint(11,0)]))
            painter.end(); return QIcon(pix)
        return icon

    def toggle_favorite(self):
        entry=self.current()
        if not entry:return
        if entry['id'] in self.favorites:self.favorites.remove(entry['id'])
        else:self.favorites.add(entry['id'])
        self.owner.settings.setValue('effects/favorites',json.dumps(sorted(self.favorites)))
        self.filter()

    def current(self):
        item = self.tiles.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def select(self, item, *_):
        self.stop_preview()
        e = self.current(); self.preview_choices = preview_sources(e) if e else []; self.preview_index = 0
        if not e:
            self.update_available()
            return
        preferred = 'audio' if e.get('audio') or e.get('category')=='Sound' else 'video'
        self.preview_index = next((i for i,c in enumerate(self.preview_choices) if c['kind']==preferred),0)
        self.preview_media(); self.update_available()

    def stop_preview(self):
        self.player.stop()
        if self.active_item is not None:
            self.active_item.setIcon(self.entry_icon(self.active_item.data(Qt.ItemDataRole.UserRole)))
        self.active_item = None

    def preview_media(self, index=None, *, play_audio=False):
        self.stop_preview()
        if index is not None:self.preview_index = index
        if not self.preview_choices or not self.current():return
        choice = self.preview_choices[self.preview_index]

        if not self.isVisible():return
        path = (media_path(choice['path']) if choice['kind']=='audio' else
                self.media_cache.get(self.current()['id'],{}).get('videos',{}).get(choice['path'],''))
        if not path or choice['kind']=='audio' and not play_audio:return
        self.owner.project_preview_panel.player.pause()
        if choice['kind']=='video':self.active_item = self.tiles.currentItem()
        self.audio.setMuted(choice['kind']=='video')
        self.player.setLoops(QMediaPlayer.Loops.Infinite if choice['kind']=='video' else QMediaPlayer.Loops.Once)
        self.player.setSource(QUrl.fromLocalFile(path)); self.player.play()

    def frame(self, frame):
        if self.active_item and frame.isValid():
            img = frame.toImage()
            if not img.isNull():self.active_item.setIcon(QIcon(QPixmap.fromImage(img).scaled(
                self.tiles.iconSize(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))

    def tile_clicked(self, item):
        if not self.preview_choices:return
        if self.preview_choices[self.preview_index]['kind']=='audio':
            if self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState:self.stop_preview()
            else:self.preview_media(play_audio=True)

    def preview_menu(self):
        item = self.tiles.currentItem()
        if not item:return
        self.tiles.setCurrentItem(item)
        menu = QMenu(self.tiles)
        menu.addAction(MENU_TEXT['effectlist_activate_instruction'], lambda: self.active.add_key(self.current()['id']))
        menu.addAction(MENU_TEXT['effectlist_edit_instruction'], self.edit_current)
        entry = self.current()
        menu.addAction(MENU_TEXT['effectlist_unfavorite'] if entry['id'] in self.favorites else MENU_TEXT['effectlist_favorite'], self.toggle_favorite)
        for scope, title in [('segment','Apply to selected segment'),('unified','Apply to Unified')]:
            if entry.get('target') in (scope,'both') and self.owner.quick_fix_available(scope):
                menu.addAction(title, lambda checked=False, target=scope: self.apply_current(target))
        menu.addAction(MENU_TEXT['effectlist_catalog'], self.open_catalog)
        exports = menu.addMenu(MENU_TEXT['effectlist_save_original_sample_preview'])
        for index,choice in enumerate(self.preview_choices):
            menu.addAction(('Play ' if choice['kind']=='audio' else 'Preview ')+choice['title'],
                           lambda _,i=index:self.preview_media(i,play_audio=True))
            exports.addAction(choice['title'],lambda _,p=choice['path']:self.save_sample(p))
        exports.setEnabled(bool(self.preview_choices))
        menu.exec(self.tools.mapToGlobal(QPoint(0,self.tools.height())))

    def save_sample(self, path=None):
        import shutil
        if not isinstance(path,str):
            path = self.preview_choices[self.preview_index]['path'] if self.preview_choices else ''
        path = media_path(path)
        if not path:return
        dest = choose_document_save(self, 'Save sample', Path(path).name)
        if dest:
            try:shutil.copyfile(path,dest)
            except OSError as error:QMessageBox.warning(self,'Save sample',str(error))

    def schedule_media_audit(self, delay=0, *, force=False):
        if self.disposed or self.audit_started and not force:return
        self.audit_started = True; self.audit_serial += 1; self.audit_cancel.set()
        self.audit_cancel = threading.Event(); self.audit_timer.start(delay)

    def audit_media(self):
        if self.disposed:return
        serial = self.audit_serial
        cache = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation))/'effects-previews'
        def ready(result):
            if self.disposed or serial != self.audit_serial:return
            playing_sound = not self.audio.isMuted() and self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState
            if not playing_sound:self.stop_preview()
            self.media_cache = result['entries']
            for index in range(self.tiles.count()):
                item = self.tiles.item(index); item.setIcon(self.entry_icon(item.data(Qt.ItemDataRole.UserRole)))
            self.count_label.setToolTip('\n'.join(result['issues']))
            if not playing_sound and self.owner.project_preview_panel.player.playbackState()!=QMediaPlayer.PlaybackState.PlayingState:
                self.preview_media()
        def failed(message):
            if not self.disposed and serial == self.audit_serial:
                self.count_label.setToolTip(str(message))
                self.audit_started = False
        self.owner.start_disk_job(prepare_effect_media,(list(self.entries),str(cache),self.audit_cancel),ready,failed)

    def dispose(self):
        self.disposed = True; self.audit_serial += 1; self.audit_cancel.set()
        self.audit_timer.stop(); self.availability.stop(); self.stop_preview()

    def update_available(self):
        project = getattr(self.owner, 'current_project_name', '') or 'Untitled'
        self.project_label.setText(self.fontMetrics().elidedText(' ·  Project: ' + project, Qt.ElideRight, max(0, self.width()-455)))

    def record_use(self, entry):
        key = entry['id']
        self.uses[key] = self.uses.get(key,0) + 1
        self.owner.settings.setValue('effects/uses',self.uses)

    def apply_current(self, scope):
        if self.current() and self.owner.quick_fix_available(scope):
            self.record_use(self.current())
            self.apply_requested.emit(self.current(), scope)

    def edit(self, entry):
        self.stop_preview()
        if EffectDialog(self.owner, entry).exec(): self.reload()

    def edit_current(self):
        if self.current(): self.edit(self.current())

    def remove_current(self):
        if self.current(): remove_effect(self.owner.settings, self.current()); self.reload()

    def open_catalog(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT / 'index.html')))

    def hideEvent(self, event):
        self.stop_preview(); super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event); self.schedule_media_audit(); self.preview_media()
