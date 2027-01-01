"""Shared charcoal surfaces for prompt context, instruction cards and inspectors."""
STYLE = """
QWidget#effectsPanel,QWidget#activitySurface,QDialog#instructionDialog,QDialog#contextInspector {
 background:#202020;color:#e3e3e3;
}
QFrame#section {background:#292929;border:1px solid #474747;border-radius:10px}
QLabel,QCheckBox {background:transparent;color:#e3e3e3;border:0}
QLabel#heading {font-size:15px;font-weight:700;color:#e3e3e3}
QLabel#accent {color:#e3e3e3;font-size:13px;font-weight:700}
QLabel#muted {color:#bcbcbc}
QLineEdit,QPlainTextEdit,QTextEdit,QSpinBox,QComboBox {
 background:#202020;border:1px solid #555555;color:#e3e3e3;border-radius:6px;padding:6px;selection-background-color:#6ea8ff
}
QPushButton,QToolButton {background:#333333;border:1px solid #555555;color:#e3e3e3;border-radius:6px;padding:5px 8px}
QPushButton:hover,QToolButton:hover,QPushButton:checked,QToolButton:checked {background:#393939;border-color:#6ea8ff}
QPushButton:disabled {color:#7e92a9}
QPushButton#primary,QPushButton#effectApply {background:#345d93;color:white;border:1px solid #6ea8ff;font-weight:bold;padding:7px}
QPushButton#primary:hover,QPushButton#effectApply:hover {background:#345d93}
QPushButton#danger {background:#452533;color:#ff9297;border:1px solid #b45258}
QListWidget#effectTiles {background:#152132;border:1px solid #34465d;border-radius:9px;padding:4px}
QListWidget#effectTiles::item {background:#243145;border:1px solid #40516a;color:#e1eaf5;border-radius:9px;padding:5px}
QListWidget#effectTiles::item:hover,QListWidget#effectTiles::item:selected {background:#1f4053;border:1px solid #5bd8ed}
QScrollArea {background:transparent;border:0}
QCheckBox::indicator:checked {background:#345d93;border:2px solid #6ea8ff;border-radius:3px}
"""
from PySide6.QtWidgets import QLabel
from pathlib import Path

STYLE += '''
QDialog#instructionDialog {background:#292929;border:1px solid #474747;border-radius:10px}
QDialog#instructionDialog QFrame#section {background:#333333;border-color:#474747}
QDialog#instructionDialog QLabel#title {color:#e3e3e3;font-size:14px;font-weight:700}
QDialog#instructionDialog QLabel#heading {font-size:15px}
QDialog#instructionDialog QLabel#muted {color:#bcbcbc}
QDialog#instructionDialog QLineEdit,QDialog#instructionDialog QTextEdit,QDialog#instructionDialog QComboBox {background:#202020;font-size:14px;padding:6px}
QDialog#instructionDialog QComboBox QLineEdit {border:0;padding:0}
QDialog#instructionDialog QPushButton#primary {background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #345d93,stop:1 #345d93);border-color:#6ea8ff;border-radius:7px}
QDialog#instructionDialog QPushButton:disabled {color:#8da1b3;background:#24394a}
QCheckBox::indicator {width:15px;height:15px;border:1px solid #50657c;border-radius:3px}
QCheckBox::indicator:checked {image:url("CHECK_PATH");background:#345d93;border:1px solid #6ea8ff}
'''.replace('CHECK_PATH', (Path(__file__).parent/'assets/panel-check.svg').as_posix())


def label(text, style='heading'):
    widget = QLabel(text)
    widget.setObjectName(style)
    return widget


def divider(vertical=False):
    from PySide6.QtWidgets import QFrame
    line = QFrame()
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    line.setStyleSheet('border:0;background:#505050')
    return line
