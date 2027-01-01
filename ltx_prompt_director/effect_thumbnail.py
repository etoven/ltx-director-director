"""Shared, user-editable art direction for Effects Library tiles."""
import re

from PySide6.QtWidgets import (QTabWidget, QFormLayout, QHBoxLayout, QLabel,
                               QPlainTextEdit, QVBoxLayout, QWidget)

from .director_controls import ActionButton, DirectorComboBox
from .artwork_tools import IMAGE_MODEL_CHOICES

MODEL = 'artwork/effect_thumbnail_model'
TEMPLATE = 'artwork/effect_thumbnail_template'
NAME = '${effect_name}'
CATEGORY = '${category}'
INSTRUCTION = '${refinement_instruction}'
DEFAULT = 'Create an expressive effect library thumbnail: ${effect_name}. ${refinement_instruction}'
ABSTRACT_TEMPLATE = 'artwork/effect_thumbnail_abstract_template'
ABSTRACT_DEFAULT = ('Create an expressive effect library icon:\n${effect_name}. ${refinement_instruction}\n\n'
                    'Use iconography and symbols to represent the action.')
TEMPLATES = {'Character': (TEMPLATE, DEFAULT), 'Abstract': (ABSTRACT_TEMPLATE, ABSTRACT_DEFAULT)}
FIELDS = {'Effect name': NAME, 'Category': CATEGORY, 'Refinement instruction': INSTRUCTION}
_FIELDS = re.compile('|'.join(map(re.escape, FIELDS.values())))


def compose(template, name, instruction, *, category='General', custom=False):
    # Substitute once so user prose containing dollar signs or braces stays literal.
    values = {NAME: name.strip(), INSTRUCTION: instruction.strip(), CATEGORY: category.strip() or "General"}
    if not template.strip():
        raise ValueError('Enter an image prompt or turn off the custom prompt.')
    if not custom and INSTRUCTION not in template:
        raise ValueError(f'Include {INSTRUCTION} in the effect thumbnail template.')
    return _FIELDS.sub(lambda match: values[match.group()], template).strip()


def model_label(settings):
    override = settings.value(MODEL, '', str)
    selected = override or settings.value('artwork/default_model', 'auto', str)
    label = next((title for title, key in IMAGE_MODEL_CHOICES if key == selected), selected)
    return label if override else 'Global · ' + label


class EffectThumbnailSettings(QWidget):
    def __init__(self, settings, global_model):
        super().__init__()
        self.settings = settings
        layout = QVBoxLayout(self)
        self.model = DirectorComboBox()
        self.model.addItem('Use global image model', '')
        for label, key in IMAGE_MODEL_CHOICES:
            if key != 'auto':
                self.model.addItem(label, key)
        override = settings.value(MODEL, '', str)
        if self.model.findData(override) < 0:
            self.model.addItem('Unavailable · ' + override, override)
        self.model.setCurrentIndex(self.model.findData(override))
        def update_global():
            self.model.setItemText(0, 'Use global image model · ' + global_model.currentText())
        global_model.currentIndexChanged.connect(update_global)
        update_global()
        form = QFormLayout()
        form.addRow('Thumbnail generation model', self.model)
        self.model.setToolTip('Cloud models use the configured provider’s separately billed image API.')
        layout.addLayout(form)
        note = QLabel('Insert the refinement instruction '
                      'where the visual direction belongs. The effect name is optional.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.tabs = QTabWidget()
        self.tabs.tabBar().setStyleSheet("""
            QTabBar::tab {padding:6px 16px;background:#1a222b;color:#b8c3d5;border-bottom:2px solid transparent}
            QTabBar::tab:selected {background:#243a56;color:white;border-bottom-color:#659ff1}
        """)
        layout.addWidget(self.tabs, 1)
        self.pages = []
        for title, (key, default) in TEMPLATES.items():
            page = TemplatePage(settings, title, key, default)
            self.tabs.addTab(page, title)
            self.pages.append(page)

    def save(self):
        self.settings.setValue(MODEL, self.model.currentData())
        for page in self.pages:
            text = page.editor.toPlainText()
            if text == page.default:
                self.settings.remove(page.key)
            else:
                self.settings.setValue(page.key, text)


class TemplatePage(QWidget):
    def __init__(self, settings, title, key, default):
        super().__init__()
        self.key, self.default = key, default
        layout = QVBoxLayout(self)
        from .thumbnail_prompt_edit import ThumbnailPromptEdit
        self.editor = ThumbnailPromptEdit()
        self.editor.setAccessibleName(title + ' thumbnail prompt template')
        self.editor.setMinimumHeight(210)
        self.editor.setPlainText(settings.value(key, default, str))
        tools = QHBoxLayout()
        for title, token in FIELDS.items():
            button = ActionButton(title, compact=True, icon=self.editor.icons[token])
            button.setToolTip(token)
            button.clicked.connect(lambda checked=False, value=token: self.insert(value))
            tools.addWidget(button)
        tools.addStretch()
        reset = ActionButton('Restore default template')
        reset.clicked.connect(lambda: self.replace(default))
        tools.addWidget(reset)
        layout.addLayout(tools)
        layout.addWidget(self.editor, 1)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName('Example thumbnail prompt')
        self.preview.hide()
        example = ActionButton('Preview example prompt')
        example.setCheckable(True)
        example.toggled.connect(self.preview.setVisible)
        layout.addWidget(example)
        layout.addWidget(self.preview, 1)
        self.editor.textChanged.connect(self.update_preview)
        self.update_preview()

    def insert(self, text):
        self.editor.insertPlainText(text)
        self.editor.setFocus()

    def replace(self, text):
        self.editor.selectAll()
        self.insert(text)

    def update_preview(self):
        try:
            text = compose(self.editor.toPlainText(), 'Frost bloom',
                           'Spread delicate ice crystals across a dark glass bottle, catching the light along each branching edge.')
        except ValueError as error:
            text = str(error)
        self.preview.setPlainText(text)
