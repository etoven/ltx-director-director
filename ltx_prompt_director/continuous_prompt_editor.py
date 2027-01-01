"""One plain-text document with template-owned, immutable structure."""
from difflib import SequenceMatcher

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QTextCursor
from PySide6.QtWidgets import QTextEdit


def length(text):
    return len(text.encode('utf-16-le')) // 2


def passage(text, start, end):
    return text.encode('utf-16-le')[start * 2:end * 2].decode('utf-16-le')


from .markdown_editor import MarkdownEdit


class ContinuousPromptEditor(MarkdownEdit):
    sectionClicked = Signal()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if (event.button() == Qt.MouseButton.LeftButton and not self.textCursor().hasSelection()
                and not self.review_active() and self.viewport().rect().contains(event.position().toPoint())):
            self.sectionClicked.emit()

    def scroll_to_section(self, field, heading):
        # Moving a temporary cursor keeps the insertion point and undo stack intact.
        cursor = QTextCursor(self.document())
        cursor.setPosition(max(0, field['start'] - length(heading.lstrip())))
        top = self.cursorRect(cursor).top() - 4
        bottom = self.cursorRect().bottom() + 4 - self.viewport().height()
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + max(top, bottom))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setAccessibleName('Unified prompt text')
        self.highlight_timeline_timecodes = True
        self.ranges = []
        self.changed_key = None
        self._text = ''
        self._internal = False
        self.review_applying = lambda: False
        self.review_active = lambda: False
        self.writable = lambda: True
        self.textChanged.connect(self._validate_change)

    def section_at(self, position=None):
        position = self.textCursor().position() if position is None else position
        return next((r for r in self.ranges if r['start'] <= position <= r['end']), None)

    def section_for_cursor(self):
        position = self.textCursor().position()
        return (self.section_at(position)
                or next((r for r in self.ranges if position < r['start']), None)
                or (self.ranges[-1] if self.ranges else None))

    def can_replace(self, cursor):
        return (not self.isReadOnly() and self.writable() and any(
            r['start'] <= cursor.selectionStart() <= cursor.selectionEnd() <= r['end']
            for r in self.ranges))

    def replace_cursor(self, cursor, text):
        if self.can_replace(cursor):
            cursor.insertText(text)
            self.setTextCursor(cursor)

    def keyPressEvent(self, event):
        cursor = self.textCursor()
        editing = bool(event.text() and not event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        editing |= any(event.matches(k) for k in (QKeySequence.StandardKey.Cut, QKeySequence.StandardKey.Paste))
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            editing = True
            if not cursor.hasSelection():
                cursor.movePosition(QTextCursor.MoveOperation.PreviousCharacter if event.key() == Qt.Key.Key_Backspace
                                    else QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor)
        if editing and not self.can_replace(cursor):
            event.accept()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source):
        self.replace_cursor(self.textCursor(), source.text())

    def inputMethodEvent(self, event):
        cursor = self.textCursor()
        if event.replacementLength() or event.replacementStart():
            start = max(0, cursor.position() + event.replacementStart())
            cursor.setPosition(start)
            cursor.setPosition(start + event.replacementLength(), QTextCursor.MoveMode.KeepAnchor)
        if self.can_replace(cursor):
            super().inputMethodEvent(event)
        else:
            event.ignore()

    def dropEvent(self, event):
        target = self.cursorForPosition(event.position().toPoint())
        if not self.can_replace(target):
            event.ignore()
            return
        if event.source() in (self, self.viewport()):
            source = self.textCursor()
            origin = self.section_at(source.selectionStart())
            destination = self.section_at(target.position())
            if not self.can_replace(source) or origin is not destination:
                event.ignore()
                return
            super().dropEvent(event)
        else:
            self.replace_cursor(target, event.mimeData().text())
            event.acceptProposedAction()

    def _validate_change(self):
        if self._internal:
            return
        self.changed_key = None
        new = self.toPlainText()
        old = self._text
        if new == old:
            return
        if self.review_applying():
            self._text = new
            return
        # Match unchanged text OUTSIDE a field, rather than a minimal diff.
        # A newline inserted at a field's end can match the first character
        # of a protected separator; it still belongs to the editable field.
        # Most edits are in the cursor field. Validate its boundaries first.
        active = self.section_for_cursor()
        # Qt offsets count UTF-16 units. Encode each document once, even
        # when a paste or deletion moves the cursor into another section.
        before = old.encode('utf-16-le')
        after = new.encode('utf-16-le')

        def matches(candidate):
            start, end = candidate['start'] * 2, candidate['end'] * 2
            return (len(after) >= start + len(before) - end
                    and after.startswith(before[:start]) and after.endswith(before[end:]))

        field = active if active and matches(active) else next(
            (candidate for candidate in self.ranges if matches(candidate)), None)
        if field is None or not self.writable() or self.isReadOnly():
            # Covers native context-menu slots, accessibility and QTextCursor
            # mutations as well as keyboard/paste/input-method entry points.
            with QSignalBlocker(self):
                self._internal = True
                try:
                    self.document().undo()
                    if self.toPlainText() != old:
                        self.setPlainText(old)
                finally:
                    self._internal = False
            return
        self.changed_key = field['key']
        delta = (len(after) - len(before)) // 2
        passed = False
        for r in self.ranges:
            if r is field:
                r['end'] += delta
                passed = True
            elif passed:
                r['start'] += delta
                r['end'] += delta
        self._text = new

    def mirror_field(self, key, text):
        field = next((r for r in self.ranges if r['key'] == key), None)
        if field is None or self.field_text(key) == text:
            return
        cursor = QTextCursor(self.document())
        cursor.setPosition(field['start'])
        cursor.setPosition(field['end'], QTextCursor.MoveMode.KeepAnchor)
        scroll = self.verticalScrollBar()
        top = scroll.value()
        with QSignalBlocker(self):
            cursor.insertText(text)
            scroll.setValue(top)
        delta = length(text) - (field['end'] - field['start'])
        field['end'] += delta
        for following in self.ranges[self.ranges.index(field) + 1:]:
            following['start'] += delta
            following['end'] += delta
        self._text = self.toPlainText()
        self.viewport().update()

    def set_parts(self, parts):
        text = ''.join(part['text'] for part in parts)
        if self.toPlainText() != text:
            scroll = self.verticalScrollBar().value()
            saved = self.textCursor()
            # Restore selection relative to the field even when earlier
            # sections changed length. Template refreshes need no text diff.
            starts = {}
            pos = 0
            for part in parts:
                end = pos + length(part['text'])
                if part['kind'] == 'field':
                    starts[part['key']] = (pos, end)
                pos = end

            def relocate(offset):
                field = self.section_at(offset)
                if field and field['key'] in starts:
                    start, end = starts[field['key']]
                    return min(end, start + offset - field['start'])
                return min(pos, offset)

            anchor, position = relocate(saved.anchor()), relocate(saved.position())
            with QSignalBlocker(self):
                self.setPlainText(text)
                saved = self.textCursor()
                saved.setPosition(anchor)
                saved.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(saved)
            self.verticalScrollBar().setValue(scroll)
        self._text = text
        self.ranges = []
        position = 0
        for part in parts:
            end = position + length(part['text'])
            if part['kind'] == 'field':
                self.ranges.append({**part, 'start': position, 'end': end})
            position = end

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.review_active():
            return
        painter = QPainter(self.viewport())
        color = self.palette().placeholderText().color()
        painter.setPen(color)
        metrics = painter.fontMetrics()
        for field in self.ranges:
            # A shorter approved draft can paint before the next section refresh.
            if (field['start'] != field['end'] or not field.get('example')
                    or field['start'] >= self.document().characterCount()):
                continue
            cursor = QTextCursor(self.document())
            cursor.setPosition(field['start'])
            rect = self.cursorRect(cursor)
            if not event.rect().intersects(rect.adjusted(0, 0, self.viewport().width(), 0)):
                continue
            x = rect.left() + 3
            hint = metrics.elidedText(field['example'], Qt.TextElideMode.ElideRight,
                                      max(0, self.viewport().width() - x - 5 - getattr(self, "action_width", 0)))
            painter.drawText(x, rect.top() + metrics.ascent(), hint)

    def field_text(self, key):
        r = next(r for r in self.ranges if r['key'] == key)
        return passage(self._text, r['start'], r['end'])

    def view_position(self, position):
        """Map source offsets into the temporary red/green review document."""
        if not self.review_active():
            return position
        shown = self.document().toPlainText()
        if shown == self._text:
            return position
        index = len(passage(self._text, 0, position))
        for tag, a, b, c, d in SequenceMatcher(None, self._text, shown, autojunk=False).get_opcodes():
            if a <= index <= b:
                return length(shown[:c + min(index - a, d - c)])
        return length(shown)

    def select_section(self, key, reveal=False):
        r = next((r for r in self.ranges if r['key'] == key), None)
        if r is None:
            self.setExtraSelections([])
            return
        if not self.review_active():
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(self.document())
            limit = self.document().characterCount() - 1
            selection.cursor.setPosition(min(limit, r['start']))
            selection.cursor.setPosition(min(limit, r['end']), QTextCursor.MoveMode.KeepAnchor)
            selection.format.setBackground(QColor(91, 169, 224, 42))
            self.setExtraSelections([selection])
        if reveal:
            # cursorPositionChanged can precede textChanged. A stale source
            # during typing is not a diff projection.
            first = self.view_position(r['start'])
            cursor = QTextCursor(self.document())
            cursor.setPosition(first)
            self.setTextCursor(cursor)
            self.ensureCursorVisible()


class SectionText:
    """Section-addressed compatibility facade, never another text widget."""
    def __init__(self, panel, key):
        self.panel, self.key = panel, key

    def toPlainText(self):
        return self.panel.editor.field_text(self.key)

    @property
    def _spell_highlighter(self):
        return self.panel.editor._spell_highlighter

    def setPlainText(self, text):
        r = next(r for r in self.panel.editor.ranges if r['key'] == self.key)
        cursor = QTextCursor(self.panel.editor.document())
        cursor.setPosition(r['start'])
        cursor.setPosition(r['end'], QTextCursor.MoveMode.KeepAnchor)
        self.panel.editor.replace_cursor(cursor, text)

    def setFocus(self):
        self.panel.editor.select_section(self.key, reveal=True)
        self.panel.editor.setFocus()
