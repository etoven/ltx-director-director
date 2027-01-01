"""Shared charcoal controls for Director dialogs and dock panels."""
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QButtonGroup, QDialogButtonBox, QComboBox, QFrame, QHBoxLayout,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

ASSETS = Path(__file__).parent / 'assets'


class DialogContent(QFrame):
    """Inset editor surface with space for tools, canvas and settings."""

    def __init__(self, padding=24):
        super().__init__()
        self.setObjectName('editorContent')
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(12 if padding else 8)
        if padding:
            self.setStyleSheet("""
                QFrame#editorContent {background:#1a1b1e;border-radius:10px}
                QLabel {background:transparent;color:#e1e4eb;font-size:13px}
            """)


class ActionButton(QPushButton):
    def __init__(self, text, parent=None, *, role='normal', icon=None, default=False, compact=False):
        super().__init__(text, parent)
        self.setAutoDefault(False)
        self.setDefault(default)
        if icon:
            self.setIcon(icon)
        self.apply_style(self, role, compact)

    @staticmethod
    def apply_style(button, role='normal', compact=False):
        button.setProperty('actionRole', role)
        button.setStyleSheet("""
            QPushButton {background:#2b2d31;color:#f1f3f7;border:1px solid #565960;
                border-radius:7px;padding:0 11px;font-size:13px}
            QPushButton:checked {background:#243a56;border-color:#659ff1;color:#bed9fc}
            QPushButton:hover {background:#383c45;border-color:#8d99ad}
            QPushButton[actionRole="primary"] {background:#345d93;color:white;border-color:#659ff1;font-weight:600}
            QPushButton[actionRole="primary"]:hover {background:#406fa9}
            QPushButton[actionRole="danger"] {background:#40272e;color:#ff8598;border-color:#cf536e}
            QPushButton[actionRole="danger"]:hover {background:#5a2f3c}
            QPushButton:focus {border:2px solid #5b8bf8;padding:0 10px}
            QPushButton:pressed {background:#202635}
            QPushButton:disabled {background:#292d35;color:#919bac;border-color:#424954}
        """)
        if len(button.text()) == 1 and button.icon().isNull():
            button.setStyleSheet(button.styleSheet() + "QPushButton, QPushButton:focus {padding:0 2px}")
        button.ensurePolished()
        button.setFixedHeight(max(30 if compact else 34, button.fontMetrics().height() + 12))


class DirectorButtonBox(QDialogButtonBox):
    """Keep Qt's standard button mapping, translations and platform order."""

    def __init__(self, buttons, parent=None):
        super().__init__(buttons, parent)
        for button in self.buttons():
            primary = self.buttonRole(button) == self.ButtonRole.AcceptRole
            ActionButton.apply_style(button, 'primary' if primary else 'normal')


class DirectorComboBox(QComboBox):
    """Native combo behavior with a separate arrow area and stable focus border."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.apply_style(self)

    @staticmethod
    def apply_style(combo):
        """Also support specialized pickers with their own popup behavior."""
        combo.setStyleSheet("""
            QComboBox {background:#1f2124;color:#bed9fc;border:1px solid #53565f;border-radius:7px;
                padding:5px 7px 5px 9px;min-height:20px;font-size:13px}
            QComboBox QLineEdit {background:transparent;color:#bed9fc;border:0;padding:0}
            QComboBox:hover {border-color:#8192aa}
            QComboBox:focus {border:2px solid #38e8f5;padding:4px 6px 4px 8px}
            QComboBox:disabled {color:#848997}
            QComboBox::drop-down {width:26px;background:#2b2d31;border-left:1px solid #53565f;
                border-top-right-radius:6px;border-bottom-right-radius:6px}
            QComboBox::down-arrow {image:url("ARROW");width:11px;height:11px}
            QComboBox QAbstractItemView {background:#24262b;color:#eff3fa;selection-background-color:#345d93}
        """.replace('ARROW', (ASSETS / 'spin-down.svg').as_posix()))


class SegmentedViewSwitch(QWidget):
    """Exclusive icon buttons for choosing a view mode."""

    def __init__(self, choices):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for index, (key, title, icon) in enumerate(choices):
            button = QToolButton()
            button.setObjectName(key)
            button.setAccessibleName(title)
            button.setToolTip(title)
            button.setIcon(icon)
            button.setIconSize(QSize(17, 17))
            button.setCheckable(True)
            button.setFocusPolicy(Qt.StrongFocus)
            button.setFixedSize(38, 32)
            button.setProperty('edge', 'first' if index == 0 else 'last' if index == len(choices)-1 else 'middle')
            self.group.addButton(button)
            row.addWidget(button)
            self.buttons[key] = button
        self.setStyleSheet("""
            QToolButton {background:#2b2d31;border:1px solid #555862;border-radius:0;padding:0}
            QToolButton[edge="first"] {border-top-left-radius:7px;border-bottom-left-radius:7px}
            QToolButton[edge="last"] {border-top-right-radius:7px;border-bottom-right-radius:7px}
            QToolButton:hover {background:#373d49}
            QToolButton:checked {background:#243a56;border-color:#659ff1}
            QToolButton:focus {border:2px solid #5b8bf8}
        """)
