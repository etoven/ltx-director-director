"""Inline template fields for thumbnail prompts. Only the editor sees the artwork."""
import re

from PySide6.QtCore import QEvent, QMimeData, Qt, QUrl
from PySide6.QtGui import (QColor, QFontMetrics, QIcon, QImage, QPainter, QPixmap,
                           QTextCharFormat, QTextCursor, QTextDocument, QTextImageFormat)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QCompleter, QTextEdit

from .subject_tooltips import reference_colors

from .effect_thumbnail import FIELDS, NAME, CATEGORY, INSTRUCTION

LABELS = {value: label for label, value in FIELDS.items()}
MARKER = re.compile('|'.join(map(re.escape, LABELS)) + '|' +
                    '|'.join(f'<{label}>' for label in FIELDS), re.I)
PARTIAL = re.compile(r'(?:<|\$\{?)([a-zA-Z_ ]*)$')


def field_icon(token):
    paths = {
        NAME: '<path d="M2 2h6l6 6-6 6-6-6Z"/><circle cx="5.4" cy="5.4" r="1"/>',
        CATEGORY: ''.join(f'<rect x="{x}" y="{y}" width="4.5" height="4.5" rx="1"/>'
                          for x in (2, 9.5) for y in (2, 9.5)),
        INSTRUCTION: '<path d="M3 1.5h7L13 5v9.5H3Z M9.5 2v3.5H13 M5.5 8h5 M5.5 11h3"/>',
    }
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
           f'<g fill="none" stroke="#a6daff" stroke-width="1.5" stroke-linecap="round" '
           f'stroke-linejoin="round">{paths[token]}</g></svg>')
    image = QPixmap(48, 48)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(image)


class ThumbnailPromptEdit(QTextEdit):
    def __init__(self):
        super().__init__()
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setToolTip('Type < or ${ to insert a template field.')
        self.icons = {token: field_icon(token) for token in LABELS}
        from PySide6.QtGui import QStandardItem, QStandardItemModel
        choices = QStandardItemModel(self)
        for label, token in FIELDS.items():
            choices.appendRow(QStandardItem(self.icons[token], label))
        self.completer = QCompleter(choices, self)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setWidget(self)
        self.completer.activated[str].connect(self.complete_field)
        popup = self.completer.popup()
        popup.setStyleSheet('QListView {background:#202020;color:#e3e3e3;border:1px solid #555}'
                            'QListView::item {padding:5px 10px} QListView::item:selected {background:#193950;color:#a6daff}')
        popup.installEventFilter(self)

    def _marker(self, token):
        label = '<' + LABELS[token] + '>'
        url = QUrl('template:' + token[2:-1])
        font = self.font()
        font.setPointSizeF(max(8, self.fontInfo().pointSizeF() * .92))
        metrics = QFontMetrics(font)
        size = max(12, round(self.fontMetrics().height() * .80))
        width = metrics.horizontalAdvance(label) + size + 8
        height = metrics.height() + 2
        image = QImage(width * 2, height * 2, QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(2)
        foreground, background = reference_colors('<Picture 1>')
        image.fill(QColor(background))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(2, (height - size) // 2, size, size, self.icons[token].pixmap(48, 48))
        painter.setFont(font)
        painter.setPen(QColor(foreground))
        painter.drawText(size + 5, 1 + metrics.ascent(), label)
        painter.end()
        self.document().addResource(QTextDocument.ImageResource, url, image)
        fmt = QTextImageFormat()
        fmt.setName(url.toString())
        fmt.setWidth(width)
        fmt.setHeight(height)
        fmt.setVerticalAlignment(QTextCharFormat.AlignMiddle)
        fmt.setToolTip(token)
        fmt.setProperty(QTextImageFormat.ImageAltText, token)
        return fmt

    def _plain(self, start, end):
        cursor = QTextCursor(self.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.KeepAnchor)
        parts = cursor.selectedText().replace('\u2029', '\n').split('\ufffc')
        result = [parts[0]]
        for part in parts[1:]:
            cursor = self.document().find('\ufffc', start)
            start = cursor.selectionEnd()
            result.extend((cursor.charFormat().property(QTextImageFormat.ImageAltText) or '\ufffc', part))
        return ''.join(result)

    def toPlainText(self):
        return self._plain(0, self.document().characterCount() - 1)

    def createMimeDataFromSelection(self):
        mime = QMimeData()
        cursor = self.textCursor()
        mime.setText(self._plain(cursor.selectionStart(), cursor.selectionEnd()))
        return mime

    def insertFromMimeData(self, source):
        self.insertPlainText(source.text())

    def setPlainText(self, text):
        self.clear()
        self.insertPlainText(text)
        self.document().clearUndoRedoStacks()
        self.document().setModified(False)
        self.moveCursor(QTextCursor.Start)

    def insertPlainText(self, text):
        cursor = self.textCursor()
        cursor.beginEditBlock()
        cursor.removeSelectedText()
        last = 0
        for match in MARKER.finditer(text):
            cursor.insertText(text[last:match.start()], QTextCharFormat())
            token = match[0].lower()
            if token.startswith('<'):
                token = '${' + token[1:-1].replace(' ', '_') + '}'
            cursor.insertImage(self._marker(token))
            last = match.end()
        cursor.insertText(text[last:], QTextCharFormat())
        cursor.endEditBlock()
        self.setTextCursor(cursor)

    def _prefix(self):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
        return PARTIAL.search(cursor.selectedText())

    def complete_field(self, label):
        match = self._prefix()
        if match and label in FIELDS:
            cursor = self.textCursor()
            cursor.setPosition(cursor.position() - len(match[0]), QTextCursor.KeepAnchor)
            self.setTextCursor(cursor)
            self.insertPlainText(FIELDS[label])

    def eventFilter(self, obj, event):
        if obj is self.completer.popup() and event.type() == QEvent.KeyPress and event.key() == Qt.Key_Tab:
            self._accept()
            return True
        return super().eventFilter(obj, event)

    def _accept(self):
        popup = self.completer.popup()
        label = popup.currentIndex().data() or self.completer.currentCompletion()
        popup.hide()
        self.complete_field(label)

    def keyPressEvent(self, event):
        popup = self.completer.popup()
        if popup.isVisible() and event.key() in (Qt.Key_Tab, Qt.Key_Return, Qt.Key_Enter):
            self._accept()
            return
        if event.text() in ('>', '}'):
            popup.hide()
            prefix = self._prefix()
            if prefix:
                typed = prefix[0] + event.text()
                if MARKER.fullmatch(typed):
                    self.complete_field(prefix[1].replace('_', ' ').capitalize())
                    return
        super().keyPressEvent(event)
        prefix = self._prefix()
        if not prefix or not (event.text() or event.key() == Qt.Key_Backspace):
            popup.hide()
            return
        self.completer.setCompletionPrefix(prefix[1].replace('_', ' '))
        if not self.completer.completionCount():
            popup.hide()
            return
        rect = self.cursorRect()
        rect.setWidth(235)
        self.completer.complete(rect)
