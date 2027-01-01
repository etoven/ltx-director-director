"""A local, non-modal search row for one prompt dock."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut, QTextDocument
from PySide6.QtWidgets import QWidget, QHBoxLayout, QLineEdit, QToolButton, QLabel


class PromptFind(QWidget):
    def __init__(self, panel, current_editor):
        super().__init__(panel)
        self.current_editor = current_editor
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.query = QLineEdit()
        self.query.setPlaceholderText('Find in prompt')
        self.query.setClearButtonEnabled(True)
        self.query.setMinimumWidth(50)
        row.addWidget(self.query, 1)
        self.status = QLabel()
        row.addWidget(self.status)
        for text, label, action in [('↑', 'Previous match (Shift+Enter)', self.previous),
                                    ('↓', 'Next match (Enter)', self.next),
                                    ('×', 'Close search (Esc)', self.dismiss)]:
            button = QToolButton()
            button.setText(text)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.clicked.connect(action)
            row.addWidget(button)
        self.query.textEdited.connect(lambda: self.search(restart=True))
        self.query.returnPressed.connect(self.next)
        from .hotkey_bindings import shortcut as configured_key
        for key, parent, action in [(configured_key('find'), panel, self.open_search),
                                    ('Shift+Return', self, self.previous),
                                    ('Shift+Enter', self, self.previous),
                                    ('Esc', self, self.dismiss)]:
            shortcut = QShortcut(QKeySequence(key), parent)
            if parent is panel:
                shortcut.setProperty('hotkey', 'find')
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(action)
        self.hide()

    def open_search(self):
        selected = self.current_editor().textCursor().selectedText()
        if selected and '\u2029' not in selected:
            self.query.setText(selected)
        self.status.clear()
        self.show()
        self.query.setFocus()
        self.query.selectAll()

    def dismiss(self):
        self.hide()
        self.current_editor().setFocus()

    def previous(self):
        self.search(backward=True)

    def next(self):
        self.search()

    def search(self, *, backward=False, restart=False):
        self.status.clear()
        text = self.query.text()
        if not text:
            return
        editor = self.current_editor()
        cursor = editor.textCursor()
        flags = QTextDocument.FindFlag
        options = flags.FindBackward if backward else flags(0)
        start = cursor.selectionStart() if backward or restart else cursor.selectionEnd()
        doc = editor.document()
        match = doc.find(text, start, options)
        if match.isNull():
            match = doc.find(text, doc.characterCount() - 1 if backward else 0, options)
        if match.isNull():
            self.status.setText('No match')
            return
        editor.setTextCursor(match)
        editor.ensureCursorVisible()
