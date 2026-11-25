"""Markdown editing controls shared by the plain and structured prompt documents."""
from collections import deque
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QTextEdit, QToolButton


class MarkdownEdit(QTextEdit):
    history_limit = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self._track_document()

    def setDocument(self, document):
        super().setDocument(document)
        self._track_document()

    def _track_document(self):
        doc = self.document()
        if not hasattr(doc, '_markdown_steps'):
            doc._markdown_steps = deque([doc.availableUndoSteps()], maxlen=self.history_limit + 1)
            doc.undoCommandAdded.connect(lambda: self._record_edit(doc))
            doc.undoAvailable.connect(lambda available: self._reset_empty_history(doc, available))
        self._edit_steps = doc._markdown_steps

    @staticmethod
    def _reset_empty_history(doc, available):
        if not available and not doc.isRedoAvailable():
            doc._markdown_steps.clear()
            doc._markdown_steps.append(0)

    @staticmethod
    def _record_edit(doc):
        depth = doc.availableUndoSteps()
        steps = doc._markdown_steps
        while steps and steps[-1] >= depth:
            steps.pop()
        if not steps:
            steps.append(0)
        steps.append(depth)

    def undo(self):
        if not self.isReadOnly() and self._edit_steps and self.document().availableUndoSteps() > self._edit_steps[0]:
            super().undo()

    def redo(self):
        if not self.isReadOnly():
            super().redo()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Undo):
            self.undo()
        elif (event.matches(QKeySequence.StandardKey.Redo)
              or event.key() == Qt.Key.Key_Y and event.modifiers() == Qt.KeyboardModifier.ControlModifier):
            self.redo()
        else:
            super().keyPressEvent(event)
            return
        event.accept()


class MasterPromptEdit(MarkdownEdit):
    """Edit the literal Markdown used for workspace instructions."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)

    def load_markdown(self, source):
        self.setPlainText(source)

    def markdown(self):
        return self.toPlainText()

    def apply_markdown(self, marker):
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        cursor.beginEditBlock()
        if marker in ('**', '*'):
            text = cursor.selectedText().replace('\u2029', '\n')
            wrapped = len(text) >= 2 * len(marker) and text.startswith(marker) and text.endswith(marker)
            cursor.insertText(text[len(marker):-len(marker)] if wrapped else marker + text + marker)
            if not text:
                cursor.movePosition(QTextCursor.MoveOperation.Left, n=len(marker))
            self.setTextCursor(cursor)
        else:
            block = self.document().findBlock(cursor.selectionStart())
            end = max(cursor.selectionStart(), cursor.selectionEnd() - 1)
            pattern = r'^#{1,6} ' if marker.startswith('#') else r'^(?:[0-9]+\. |[-+*] )'
            edits = []
            while block.isValid() and block.position() <= end:
                match = re.match(pattern, block.text())
                prefix = match.group() if match else ''
                edits.append((block, prefix))
                block = block.next()
            numbered = marker == '1. '
            remove = all(prefix[:1].isdigit() if numbered else prefix == marker for _, prefix in edits)
            for number, (block, prefix) in enumerate(edits, 1):
                line = QTextCursor(block)
                line.setPosition(block.position() + len(prefix), QTextCursor.MoveMode.KeepAnchor)
                replacement = f'{number}. ' if numbered else marker
                line.insertText('' if remove else replacement)
        cursor.endEditBlock()
        self.setFocus()


def formatting_bar(editor):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(2)
    for label, name, command in (
        ('B', 'Bold', '**'), ('I', 'Italic', '*'), ('H1', 'Heading 1', '# '), ('H2', 'Heading 2', '## '),
        ('•', 'Bullet list', '- '), ('1.', 'Numbered list', '1. '),
    ):
        button = QToolButton()
        button.setText(label)
        button.setAccessibleName(name)
        button.setToolTip(name)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(lambda checked=False, action=command: editor.apply_markdown(action))
        row.addWidget(button)
    row.addStretch()
    return row
