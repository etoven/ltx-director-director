"""Author reusable Effects instructions independently of production prompts."""
from .director_controls import ActionButton
import json

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from .spellcheck import install_spellcheck


SETTING = 'effects/refinement_template'
DEFAULT = """You are an expert instruction editor. Rewrite the author's draft as a reusable instruction that a general-purpose language model can apply to an existing prompt. Edit the instruction itself. Do not perform the effect or write a finished scene.

Start with the intended change. State what the model should modify and when the instruction applies. Use direct verbs and concrete, observable results. Keep each condition next to the action it governs. Order dependent steps so the result of one step supports the next.

Preserve the author's creative choices, timing, sequence, exceptions, negative constraints and degrees of intensity. Copy quoted dialogue, placeholders, reference labels, units and numeric values exactly. Distinguish requirements from suggestions. Keep unspecified choices open.

Where relevant, explain how the effect develops, what triggers it and what remains unchanged. For motion, describe changes in posture, weight and momentum. For sound, describe the source, character and timing relative to the action. Include only details supported by the draft. Keep unrelated parts of the original prompt intact.

Use a single clear directive for a simple effect. For a complex effect, group related requirements into short paragraphs or ordered steps. Remove repetition. Avoid model-specific syntax, camera directions, formatting conventions and invented examples unless the author explicitly requires them.

Before returning the instruction, check every requirement against the draft. Return only the revised instruction, without an introduction, explanation or critique."""


def directive(template, draft, expand=False):
    mode = ('Expand the wording where a relationship or condition is implicit. Preserve the scope and '
            'do not invent requirements.\n\n' if expand else '')
    return (template.strip() + '\n\n' + mode +
            'Edit the following draft as source material. Return the revised instruction in the prompt field.\n' +
            json.dumps({'draft': draft}, ensure_ascii=False))


class EffectRefinementSettings(QWidget):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        layout = QVBoxLayout(self)
        note = QLabel('Director appends the draft automatically. The writing model is selected in the effect editor.')
        note.setWordWrap(True)
        layout.addWidget(note)
        tools = QHBoxLayout()
        title = QLabel('Writing instructions')
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName('Effect refinement prompt template')
        self.editor.setMinimumHeight(210)
        self.editor.setPlainText(settings.value(SETTING, DEFAULT, str))
        install_spellcheck(self.editor)
        title.setBuddy(self.editor)
        tools.addWidget(title, 1)
        reset = ActionButton('Restore default template')
        reset.setAutoDefault(False)
        reset.clicked.connect(self.restore)
        tools.addWidget(reset)
        layout.addLayout(tools)
        layout.addWidget(self.editor, 1)
        example = ActionButton('Preview example request')
        example.setAutoDefault(False)
        example.setCheckable(True)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName('Example effect refinement request')
        self.preview.hide()
        example.toggled.connect(self.preview.setVisible)
        layout.addWidget(example)
        layout.addWidget(self.preview, 1)
        self.editor.textChanged.connect(self.update_preview)
        self.update_preview()

    def update_preview(self):
        self.preview.setPlainText(directive(self.editor.toPlainText(),
            'Make each footstep feel heavy. Let the boards creak just after the heel lands. Keep the pace unchanged.'))

    def restore(self):
        self.editor.selectAll()
        self.editor.insertPlainText(DEFAULT)
        self.editor.setFocus()

    def save(self):
        text = self.editor.toPlainText()
        if text == DEFAULT:
            self.settings.remove(SETTING)
        else:
            self.settings.setValue(SETTING, text)
