"""Shared frameless editor with a draggable caption and fixed action row."""
import os
from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, QSettings, QSize, QStandardPaths, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QRegion
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QScrollArea, QSizeGrip, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .director_controls import ActionButton, DialogContent
from .instruction_design import STYLE, divider, label


def dialog_shadow(palette):
    """Use a light shadow scaled by the desktop decoration preferences."""
    color = palette.shadow().color()
    radius, strength = 8, 1.0
    if 'KDE' in os.environ.get('XDG_CURRENT_DESKTOP', '').upper():
        config = QStandardPaths.writableLocation(QStandardPaths.GenericConfigLocation)
        settings = QSettings(str(Path(config) / 'breezerc'), QSettings.IniFormat)
        settings.beginGroup('Common')
        sizes = ('ShadowNone', 'ShadowSmall', 'ShadowMedium', 'ShadowLarge', 'ShadowVeryLarge')
        size = settings.value('ShadowSize', 'ShadowLarge', str)
        level = sizes.index(size) if size in sizes else int(size) if size in ('0', '1', '2', '3', '4') else 3
        radius = (0, 5, 7, 9, 12)[level]
        try:
            strength = max(0, min(255, int(settings.value('ShadowStrength', 255)))) / 255
            rgb = settings.value('ShadowColor', '0,0,0')
            if isinstance(rgb, str):
                rgb = rgb.split(',')
            color = QColor(*(int(c) for c in rgb[:3]))
        except (TypeError, ValueError, OverflowError):
            color = QColor(Qt.black)
    elif os.name == 'nt':
        import ctypes
        enabled = ctypes.c_int()
        if ctypes.windll.user32.SystemParametersInfoW(0x1024, 0, ctypes.byref(enabled), 0) and not enabled.value:
            radius = 0
    return (radius if strength else 0), color, strength


class DialogGrip(QSizeGrip):
    """Let Qt handle native resize gestures, with a transparent painted affordance."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(20, 20)
        self.setAccessibleName('Resize dialog')
        self.setStyleSheet('QSizeGrip {background:transparent;border:0;image:none}')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#a6daff' if self.underMouse() else '#9aa6b4'), 1.5,
                            Qt.SolidLine, Qt.RoundCap))
        for length in (4, 8, 12):
            painter.drawLine(16 - length, 16, 16, 16 - length)
        painter.end()


class DialogHeader(QWidget):
    """In-window title, close button and native drag surface for Director dialogs."""

    def __init__(self, dialog, title_text, subtitle, artwork):
        super().__init__(dialog)
        self.offset = None
        header = QHBoxLayout(self)
        header.setContentsMargins(0, 0, 0, 0)
        icon = QLabel()
        icon.setFixedSize(48, 48)
        icon.setAlignment(Qt.AlignCenter)
        icon.setPixmap(artwork.pixmap(29, 29))
        icon.setStyleSheet('background:#293a4e;border:1px solid #405570;border-radius:10px')
        header.addWidget(icon)
        header.addSpacing(8)
        titles = QVBoxLayout()
        title = label(title_text)
        title.setTextFormat(Qt.PlainText)
        title.setStyleSheet('font-size:20px;font-weight:700;color:#fff')
        titles.addWidget(title)
        detail = label(subtitle, 'muted')
        detail.setTextFormat(Qt.PlainText)
        detail.setToolTip(subtitle)
        detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        titles.addWidget(detail)
        header.addLayout(titles, 1)
        from .window_chrome import desktop_window_icons
        self.icons = desktop_window_icons(dialog.style())
        controls = QHBoxLayout()
        controls.setSpacing(2)
        header.addLayout(controls)

        def control(action, slot):
            button = QToolButton()
            button.setFixedSize(32, 30)
            button.setIconSize(QSize(16, 16))
            button.setIcon(self.icons[action])
            button.setAccessibleName(action.title())
            button.setToolTip(action.title())
            hover = '#ad3641' if action == 'close' else '#414851'
            button.setStyleSheet('QToolButton {border:0;background:transparent;padding:0;border-radius:5px}'
                                 'QToolButton:hover {background:' + hover + '}')
            button.clicked.connect(slot)
            controls.addWidget(button)
            return button

        flags = dialog.windowFlags()
        self.minimize = control('minimize', dialog.showMinimized) if flags & Qt.WindowMinimizeButtonHint else None
        self.maximize = control('maximize', self.toggle_maximized) if flags & Qt.WindowMaximizeButtonHint else None
        self.close_button = control('close', dialog.reject)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

    def toggle_maximized(self):
        dialog = self.window()
        if dialog.isMaximized():
            dialog.showNormal()
        else:
            dialog.showMaximized()

    def sync_state(self):
        if self.maximize:
            action = 'restore' if self.window().isMaximized() else 'maximize'
            self.maximize.setIcon(self.icons[action])
            self.maximize.setAccessibleName(action.title())
            self.maximize.setToolTip(action.title())

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.maximize:
            self.offset = None
            self.toggle_maximized()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        handle = self.window().windowHandle()
        self.offset = None
        if (not handle or not handle.startSystemMove()) and not self.window().isMaximized():
            self.offset = event.globalPosition().toPoint() - self.window().pos()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.offset is not None and event.buttons() & Qt.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self.offset)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self.offset = None
        super().mouseReleaseEvent(event)


class DialogTopRail(QFrame):
    """Context at the left, followed by the editor's actions and optional flyout toggle."""

    def __init__(self, title, detail):
        super().__init__()
        self.setObjectName('editorTop')
        self.setStyleSheet('QFrame#editorTop {background:#20252c;border:1px solid #39414b}')
        row = QHBoxLayout(self)
        row.setContentsMargins(9, 5, 9, 5)
        row.setSpacing(4)
        self.title = QLabel(title)
        self.title.setTextFormat(Qt.PlainText)
        self.title.setStyleSheet('font-weight:600')
        self.detail = label(detail, 'muted')
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.title)
        row.addSpacing(6)
        row.addWidget(self.detail, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(4)
        row.addLayout(self.actions)

    def add_action(self, text, handler, *, icon=None, hint=''):
        button = ActionButton(text, compact=True)
        button.setAutoDefault(False)
        if icon:
            button.setIcon(icon)
            button.setIconSize(QSize(16, 16))
        if hint:
            button.setToolTip(hint)
        button.clicked.connect(handler)
        self.actions.addWidget(button)
        return button


class DialogFlyout(QScrollArea):
    """Collapsible right column. Hiding it preserves the controls and scroll position."""

    def __init__(self, title, width, artwork, toggle_text):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFixedWidth(width)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("""
            QScrollArea {border:0;background:#1d232c}
            QWidget#flyoutBody {background:#1d232c}
            QFrame#flyoutHeader {background:#1a2029;border:0;border-bottom:1px solid #404958}
            QLabel#flyoutTitle {font-size:15px;font-weight:700}
        """)
        panel = QWidget()
        panel.setObjectName('flyoutBody')
        self.body = QVBoxLayout(panel)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        self.setWidget(panel)
        header = QFrame()
        header.setObjectName('flyoutHeader')
        row = QHBoxLayout(header)
        row.setContentsMargins(9, 5, 9, 5)
        row.setSpacing(5)
        if artwork is not None:
            icon = QLabel()
            icon.setPixmap(artwork)
            row.addWidget(icon)
        caption = label(title, 'flyoutTitle')
        caption.setTextFormat(Qt.PlainText)
        row.addWidget(caption, 1)
        self.toggle = ActionButton(toggle_text, compact=True)
        self.toggle.setAutoDefault(False)
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.setToolTip(f'Show or hide {title}')
        self.toggle.toggled.connect(self.setVisible)
        self.close_button = ActionButton('×', compact=True)
        self.close_button.setFixedSize(28, 28)
        self.close_button.setCursor(Qt.PointingHandCursor)
        self.close_button.setStyleSheet('''
            QPushButton {background:transparent;border:0;padding:0;color:#c3ccd7;font-size:18px}
            QPushButton:hover {color:white}
            QPushButton:focus {color:#83c6ff}
            QPushButton:pressed {color:#659ff1}
        ''')
        shadow = QGraphicsDropShadowEffect(self.close_button)
        shadow.setOffset(0, 1)
        shadow.setBlurRadius(1)
        shadow.setColor(QColor(0, 0, 0, 190))
        self.close_button.setGraphicsEffect(shadow)
        self.close_button.setAccessibleName(f'Hide {title}')
        self.close_button.setToolTip(f'Hide {title}')
        self.close_button.clicked.connect(lambda: self.toggle.setChecked(False))
        row.addWidget(self.close_button, 0, Qt.AlignCenter)
        self.body.addWidget(header)


class DialogToolRail(QFrame):
    """Exclusive editing tools above, independent actions below."""

    def __init__(self, handler):
        super().__init__()
        self.handler = handler
        self.buttons = {}
        self.group = QButtonGroup(self)
        self.setObjectName('toolRail')
        self.setFixedWidth(42)
        self.setStyleSheet("""
            QFrame#toolRail {background:#20262e;border:1px solid #424e5c;border-radius:10px}
            QToolButton {border:1px solid transparent;padding:2px;border-radius:5px;background:transparent}
            QToolButton:hover {background:#303c4b}
            QToolButton:checked {background:#293c5d;border-color:#508fed}
        """)
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(3, 4, 3, 4)
        self.column.setSpacing(3)
        self.column.addStretch()

    def _button(self, name, icon, hint, shortcut):
        button = QToolButton()
        button.setText(name)
        button.setAccessibleName(name)
        button.setIcon(icon)
        button.setIconSize(QSize(23, 23))
        button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        button.setFixedHeight(32)
        tip = f'{name} · {hint}' if hint else name
        if shortcut:
            button.setShortcut(shortcut)
            tip += f' ({button.shortcut().toString()})'
        button.setToolTip(tip)
        return button

    def add_tool(self, key, name, icon, *, hint='', shortcut='', selected=False):
        button = self._button(name, icon, hint, shortcut)
        button.setCheckable(True)
        self.group.addButton(button)
        button.setChecked(selected)
        button.clicked.connect(lambda checked: self.handler(key))
        self.column.insertWidget(len(self.buttons), button)
        self.buttons[key] = button
        return button

    def add_action(self, name, icon, handler, *, hint='', shortcut=''):
        button = self._button(name, icon, hint, shortcut)
        button.clicked.connect(handler)
        self.column.addWidget(button)
        return button


class DirectorDialog(QDialog):
    def __init__(self, owner, title, subtitle, *, artwork=None, name='directorDialog',
                 minimize=True, maximize=True, separate_status=False, content_padding=24):
        flags = Qt.Dialog | Qt.FramelessWindowHint
        if minimize:
            flags |= Qt.WindowMinimizeButtonHint
        if maximize:
            flags |= Qt.WindowMaximizeButtonHint
        super().__init__(owner, flags)
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlag(Qt.NoDropShadowWindowHint)
        self.shadow_radius, self.shadow_color, self.shadow_strength = dialog_shadow(self.palette())
        self.setProperty('directorChrome', True)
        self.setStyleSheet(STYLE + """
            QDialog[directorChrome="true"] {background:transparent;border:0}
            QScrollBar:vertical {background:#20262d;width:14px;margin:0;border:0}
            QScrollBar:horizontal {background:#20262d;height:14px;margin:0;border:0}
            QScrollBar::handle {background:#4c5867;border-radius:6px;margin:1px}
            QScrollBar::handle:vertical {min-height:28px}
            QScrollBar::handle:horizontal {min-width:28px}
            QScrollBar::handle:hover {background:#69788b}
            QScrollBar::add-line, QScrollBar::sub-line,
            QScrollBar::up-arrow, QScrollBar::down-arrow,
            QScrollBar::left-arrow, QScrollBar::right-arrow {
                height:0;width:0;margin:0;padding:0;border:0;background:transparent;image:none
            }
            QScrollBar::add-page, QScrollBar::sub-page {background:transparent}
        """)
        shell = QVBoxLayout(self)
        self.grip = DialogGrip(self)
        self._sync_frame()
        shell.setSpacing(0)
        artwork = artwork or QIcon(str(Path(__file__).parent/'assets/ai-prompt.svg'))
        self.header = DialogHeader(self, title, subtitle, artwork)
        shell.addWidget(self.header)
        shell.addSpacing(13)
        shell.addWidget(divider())
        shell.addSpacing(15)
        self.content = DialogContent(content_padding)
        self.tool_rail = None
        self.top_rail = None
        self.right_flyout = None
        self.body = self.content.body
        shell.addWidget(self.content, 1)
        shell.addSpacing(14)
        shell.addWidget(divider())
        shell.addSpacing(14)
        self.footer_left = QHBoxLayout()
        self.footer_right = QHBoxLayout()
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addLayout(self.footer_left)
        self.footer_status = label('', 'muted')
        self.footer_status.setTextFormat(Qt.PlainText)
        self.footer_status.setWordWrap(True)
        self.footer_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        if separate_status:
            shell.addWidget(self.footer_status)
            shell.addSpacing(8)
            footer.addStretch()
        else:
            footer.addWidget(self.footer_status, 1)
        footer.addLayout(self.footer_right)
        shell.addLayout(footer)

    def _sync_frame(self):
        self.inset = 0 if self.isMaximized() else self.shadow_radius + (2 if self.shadow_radius else 0)
        x, y = 22 + self.inset, 18 + self.inset
        self.layout().setContentsMargins(x, y, x, y)
        self.grip.setVisible(not self.isMaximized())
        self._place_grip()
        self.update()

    def _place_grip(self):
        self.grip.move(self.width() - self.inset - self.grip.width() - 1,
                       self.height() - self.inset - self.grip.height() - 1)
        self.grip.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_grip()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(event.rect(), Qt.transparent)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        if self.isMaximized():
            painter.fillRect(self.rect(), QColor('#292929'))
        else:
            edge = self.inset + 0.5
            face = QRectF(self.rect()).adjusted(edge, edge, -edge, -edge)
            interior = face.adjusted(11, 11, -11, -11).toRect()
            if self.shadow_radius and not interior.contains(event.rect()):
                # Avoid blending multiple shadow layers underneath the opaque editor.
                painter.save()
                painter.setClipRegion(QRegion(event.rect()).subtracted(QRegion(interior)))
                painter.setPen(Qt.NoPen)
                shadow = face.translated(0, 2)
                color = QColor(self.shadow_color)
                for r in range(self.shadow_radius, 0, -1):
                    color.setAlphaF(self.shadow_strength * .72 * (self.shadow_radius + 1 - r)
                                    / (self.shadow_radius * (self.shadow_radius + 1)))
                    painter.setBrush(color)
                    painter.drawRoundedRect(shadow.adjusted(-r, -r, r, r), 10+r, 10+r)
                painter.restore()
            painter.setBrush(QColor('#292929'))
            painter.setPen(QColor('#474747'))
            painter.drawRoundedRect(face, 10, 10)
        painter.end()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and hasattr(self, 'header'):
            self.header.sync_state()
            self._sync_frame()

    def add_top_rail(self, title='', detail=''):
        if self.top_rail is None:
            self.top_rail = DialogTopRail(title, detail)
            self.body.insertWidget(0, self.top_rail)
            if self.right_flyout is not None:
                self.top_rail.layout().addWidget(self.right_flyout.toggle)
        return self.top_rail

    def add_right_flyout(self, row, title, *, width=350, artwork=None, toggle_text='Controls'):
        if self.right_flyout is None:
            panel = self.right_flyout = DialogFlyout(title, width, artwork, toggle_text)
            row.addWidget(panel)
            if self.top_rail is not None:
                self.top_rail.layout().addWidget(panel.toggle)
            else:
                # Keep the reopen button accessible even without a command row.
                self.header.layout().insertWidget(self.header.layout().count() - 1, panel.toggle)
        return self.right_flyout

    def add_tool_rail(self, row, handler):
        """Opt into a tool rail in the content row, leaving headers and footers full width."""
        if self.tool_rail is None:
            self.tool_rail = DialogToolRail(handler)
            row.insertWidget(0, self.tool_rail)
        return self.tool_rail

    def footer_button(self, text, handler, *, role='normal', left=False, icon=None, default=False):
        button = ActionButton(text, self, role=role, icon=icon, default=default)
        button.setProperty('footerRole', role)
        button.clicked.connect(handler)
        (self.footer_left if left else self.footer_right).addWidget(button)
        return button
