"""Markdown editing controls shared by the plain and structured prompt documents."""
from collections import deque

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

    def apply_markdown(self, marker):
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        inline = marker in ('**', '*')
        if not inline:
            start = self.document().findBlock(cursor.selectionStart()).position()
            end = cursor.selectionEnd()
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        if hasattr(self, 'can_replace') and not self.can_replace(cursor):
            return
        if hasattr(self, '_protect_timecode'):
            self.setTextCursor(cursor)
            if self._protect_timecode():
                return
        text = cursor.selectedText().replace('\u2029', '\n')
        if inline:
            remove = len(text) >= 2 * len(marker) and text.startswith(marker) and text.endswith(marker)
            replacement = text[len(marker):-len(marker)] if remove else marker + text + marker
        else:
            lines = text.split('\n')
            remove = all(line.startswith(marker) for line in lines)
            replacement = '\n'.join(line[len(marker):] if remove else marker + line for line in lines)
        cursor.beginEditBlock()
        cursor.insertText(replacement)
        cursor.endEditBlock()
        if inline and not text:
            cursor.movePosition(QTextCursor.MoveOperation.Left, n=len(marker))
        self.setTextCursor(cursor)
        self.setFocus()


def formatting_bar(current_editor):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(2)
    for label, name, command in (
        ('B', 'Bold', '**'), ('I', 'Italic', '*'), ('H', 'Heading', '## '),
        ('•', 'Bullet list', '- '), ('↶', 'Undo (Ctrl+Z)', 'undo'), ('↷', 'Redo (Ctrl+Y)', 'redo'),
    ):
        button = QToolButton()
        button.setText(label)
        button.setAccessibleName(name)
        button.setToolTip(name)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        def activate(checked=False, action=command):
            editor = current_editor()
            if action in ('undo', 'redo'):
                getattr(editor, action)()
            else:
                editor.apply_markdown(action)
        button.clicked.connect(activate)
        row.addWidget(button)
    row.addStretch()
    return row
