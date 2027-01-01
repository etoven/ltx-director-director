"""Markdown editing controls shared by the plain and structured prompt documents."""
from collections import deque
from pathlib import Path
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPixmap, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QTextEdit, QToolButton


class MarkdownEdit(QTextEdit):
    history_limit = 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self._track_document()

    def enable_reference_links(self, enabled):
        self.highlight_reference_links = enabled
        self.reference_arrow = QPixmap(str(Path(__file__).parent / 'assets/reference-tip-arrow.png'))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not hasattr(self, 'reference_arrow') or not self.highlight_reference_links():
            return
        from .subject_tooltips import LINK, identity, reference_colors
        from .prompt_timecodes import utf16_length

        cursor = self.cursorForPosition(event.rect().topLeft())
        block = cursor.block()
        last = self.cursorForPosition(event.rect().bottomRight()).blockNumber()
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        font = self.font()
        font.setPointSizeF(max(8, self.fontInfo().pointSizeF() * .92))
        painter.setFont(font)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = max(8, round(self.fontMetrics().height() * .68))
        while block.isValid() and block.blockNumber() <= last:
            text = block.text()
            for match in LINK.finditer(text):
                cursor.setPosition(block.position() + utf16_length(text[:match.start()]))
                rect = self.cursorRect(cursor)
                left = rect.left() + 1
                painter.setPen(QColor(reference_colors(match[0])[0]))
                painter.drawText(rect.left() + round(self.fontMetrics().height() * .78),
                                 rect.bottom() - painter.fontMetrics().descent() + 1, match[0][0])
                key = identity(match[0])
                center = rect.center().y()
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(reference_colors(match[0])[0]))
                if key and key[0] == 'subject':
                    unit = max(2, size // 3)
                    painter.drawEllipse(left + unit, center - unit, unit, unit)
                    painter.drawRoundedRect(left + 1, center + 1, 2 * unit, unit, 2, 2)
                elif not key or key[0] == 'audio':
                    from PySide6.QtGui import QPolygon
                    from PySide6.QtCore import QPoint
                    painter.drawPolygon(QPolygon([QPoint(left, center-2), QPoint(left+2, center-2),
                        QPoint(left+5, center-4), QPoint(left+5, center+4),
                        QPoint(left+2, center+2), QPoint(left, center+2)]))
                    painter.setPen(painter.brush().color())
                    painter.drawArc(left+3, center-4, 6, 8, -960, 1920)
                else:
                    painter.drawPixmap(left, center - size // 2, size, size, self.reference_arrow)
            block = block.next()
        painter.end()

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

    def _close_subject_tag(self):
        if (self.isReadOnly() or not hasattr(self, 'highlight_reference_links')
                or not self.highlight_reference_links()):
            return False
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
        match = re.search(r'\((Subject[ \t]+[^\s()<>][^()<>]*)\Z', cursor.selectedText(), re.I)
        if not match:
            return False
        # Qt positions count UTF-16 units, including when the label contains emoji.
        start = cursor.anchor() - len(match[0].encode('utf-16-le')) // 2
        cursor.setPosition(start, QTextCursor.MoveMode.KeepAnchor)
        if hasattr(self, 'can_replace') and not self.can_replace(cursor):
            return False
        cursor.insertText('<' + match[1] + '>')
        self.setTextCursor(cursor)
        return True

    def keyPressEvent(self, event):
        if event.text() == ')' and self._close_subject_tag():
            event.accept()
            return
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
