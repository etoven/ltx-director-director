"""Search and edit shortcuts with one key recorder, even for large catalogs."""
from .director_controls import ActionButton
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QLabel, QVBoxLayout, QGroupBox, QKeySequenceEdit,
    QPushButton, QLineEdit, QTreeWidget, QTreeWidgetItem, QHBoxLayout, QHeaderView)

from .command_keys import status_key
from .hotkey_bindings import binding, default_key, save_bindings, validate_bindings
from .timeline_strings import ALL, RENDER


class TimelineKeySettings(QGroupBox):
    def __init__(self, settings, commands=None, tags=None):
        super().__init__('Hotkeys')
        self.settings = settings
        self.commands = commands
        self.tags = tags
        self.labels = {}
        self.values_by_key = {}
        self.rows = {}
        layout = QVBoxLayout(self)
        note = QLabel('Select a command and press a shortcut in the field below. Clear it to unbind. '
                      'Open a contextual menu or dialog once to discover its additional commands. '
                      'Split group takes priority over Save All on the video timeline.')
        note.setWordWrap(True)
        layout.addWidget(note)
        self.search = QLineEdit(placeholderText='Search commands, buttons, status labels or shortcuts…')
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(['Command', 'Shortcut'])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setMinimumHeight(240)
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.list)
        controls = QHBoxLayout()
        self.edit = QKeySequenceEdit()
        self.edit.setMaximumSequenceLength(1)
        self.edit.setClearButtonEnabled(True)
        self.edit.setAccessibleName('Shortcut for selected command')
        controls.addWidget(self.edit, 1)
        reset = ActionButton('Restore default hotkeys')
        controls.addWidget(reset)
        layout.addLayout(controls)
        reset.clicked.connect(self.reset)
        self.edit.keySequenceChanged.connect(self.changed)
        self.list.currentItemChanged.connect(self.select)
        self.search.textChanged.connect(self.filter)
        self.refresh()

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)

    def refresh(self):
        labels = {key: ("Render · " if key in RENDER else "") + title for key, (title, _) in ALL.items()}
        if self.tags:
            for name in ['', *(field.text().strip() for _, field, _ in self.tags.rows if field.text().strip())]:
                labels[status_key(name)] = 'Status · ' + (name or 'No status')
        if self.commands:
            labels.update(sorted(self.commands.discover().items(), key=lambda pair: pair[1].casefold()))
        if labels == self.labels:
            return
        self.labels = labels
        self.list.clear()
        self.rows.clear()
        for key, title in labels.items():
            if key not in self.values_by_key:
                self.values_by_key[key] = binding(self.settings, key).toString()
            item = QTreeWidgetItem([title, self.values_by_key[key]])
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            item.setToolTip(0, title)
            self.rows[key] = item
        self.list.addTopLevelItems(list(self.rows.values()))
        self.filter()

    def filter(self):
        query = self.search.text().casefold()
        first = None
        for key, item in self.rows.items():
            item.setHidden(query not in (self.labels[key] + ' ' + item.text(1)).casefold())
            if not item.isHidden() and first is None:
                first = item
        self.list.setCurrentItem(first)
        self.edit.setEnabled(first is not None)

    def select(self, item):
        self.edit.blockSignals(True)
        self.edit.setKeySequence(QKeySequence(item.text(1) if item else ''))
        self.edit.blockSignals(False)

    def changed(self, seq):
        item = self.list.currentItem()
        if item:
            key = item.data(0, Qt.ItemDataRole.UserRole)
            self.values_by_key[key] = seq.toString()
            item.setText(1, seq.toString())

    def reset(self):
        for key, item in self.rows.items():
            self.values_by_key[key] = default_key(key)
            item.setText(1, self.values_by_key[key])
        self.filter()
        self.select(self.list.currentItem())

    def values(self):
        return {key: self.values_by_key[key] for key in self.labels}

    def validate(self):
        self.refresh()
        validate_bindings(self.values(), self.labels)

    def save(self, settings):
        values = self.values()
        for key, label in self.labels.items():
            if key.startswith(('button_', 'menu_')):
                if values[key] or default_key(key):
                    settings.setValue('command_names/' + key, label)
                else:
                    settings.remove('command_names/' + key)
                    settings.remove('timeline_keys/' + key)
                    values.pop(key)
        save_bindings(settings, values, self.labels)
