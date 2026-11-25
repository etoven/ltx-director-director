"""Markdown editing controls shared by the plain and structured prompt documents."""
from collections import deque

from PySide6.QtCore import Qt
from PySide6.QtGui import (QFont, QKeySequence, QTextCharFormat, QTextCursor, QTextDocument,
                           QTextFormat, QTextListFormat)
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
    """Edit rendered instructions while retaining the original Markdown until edited."""

    def load_markdown(self, source):
        features = QTextDocument.MarkdownFeature
        self.document().setMarkdown(source, features.MarkdownDialectGitHub | features.MarkdownNoHTML)
        self._source = source
        self.document().setModified(False)

    def markdown(self):
        if not self.document().isModified():
            return getattr(self, '_source', '')
        return self.document().toMarkdown().rstrip('\n')

    def apply_markdown(self, command):
        if self.isReadOnly():
            return
        cursor = self.textCursor()
        if command in ('**', '*'):
            style = QTextCharFormat()
            if command == '**':
                bold = self.fontWeight() >= QFont.Weight.Bold
                style.setFontWeight(QFont.Weight.Normal if bold else QFont.Weight.Bold)
            else:
                style.setFontItalic(not self.fontItalic())
            self.mergeCurrentCharFormat(style)
        else:
            first = self.document().findBlock(cursor.selectionStart())
            last = self.document().findBlock(max(cursor.selectionStart(), cursor.selectionEnd() - 1))
            block = first
            cursor.beginEditBlock()
            if command == '## ':
                level = 0 if first.blockFormat().headingLevel() else 2
                while block.isValid():
                    line = QTextCursor(block)
                    fmt = line.blockFormat()
                    fmt.setHeadingLevel(level)
                    line.setBlockFormat(fmt)
                    line.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                    style = QTextCharFormat()
                    style.setProperty(QTextFormat.Property.FontSizeAdjustment, 2 if level else 0)
                    style.setFontWeight(QFont.Weight.Bold if level else QFont.Weight.Normal)
                    line.mergeCharFormat(style)
                    line.mergeBlockCharFormat(style)
                    if block == last:
                        break
                    block = block.next()
            elif first.textList() and first.textList().format().style() == QTextListFormat.Style.ListDisc:
                while block.isValid():
                    if block.textList():
                        block.textList().remove(block)
                    if block == last:
                        break
                    block = block.next()
            else:
                selection = QTextCursor(first)
                selection.setPosition(last.position(), QTextCursor.MoveMode.KeepAnchor)
                selection.createList(QTextListFormat.Style.ListDisc)
            cursor.endEditBlock()
        self.setFocus()


def formatting_bar(editor):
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
            if action in ('undo', 'redo'):
                getattr(editor, action)()
            else:
                editor.apply_markdown(action)
        button.clicked.connect(activate)
        row.addWidget(button)
    row.addStretch()
    return row
