"""Discover Qt commands without keeping menus or their selection callbacks alive."""
from PySide6.QtCore import QObject, QEvent, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QCursor, QKeyEvent, QKeySequence
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication,
    QComboBox, QKeySequenceEdit, QLineEdit, QMenu, QPlainTextEdit, QTextEdit, QToolButton)

from .timeline_strings import RENDER
from .menu_strings import MENU_PATHS
from .hotkey_bindings import identity, MENU_DEFAULTS, binding


RENDER_KEYS = {label: key for key, (label, _) in RENDER.items()}


def status_key(name):
    return identity('status', name.casefold())


def scope_of(widget):
    while widget:
        cls = type(widget)
        if cls.__module__.startswith('ltx_prompt_director'):
            return cls.__name__
        widget = widget.parentWidget()
    return 'Application'


def inside(widget, parent):
    return parent is not None and (widget is parent or parent.isAncestorOf(widget))


def button_label(button):
    label = button.accessibleName() or button.text() or button.toolTip() or button.objectName()
    if len(label) <= 2 and button.toolTip():
        label = button.toolTip()
    return ' '.join(label.split())[:120] or type(button).__name__


class CommandKeys(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.labels = {}
        self.keys = {}
        self.pending_menu = None
        self.accepting = False
        for scope, paths in MENU_PATHS.items():
            for path in paths:
                self.register('menu', scope, path)
        QApplication.instance().installEventFilter(self)

    def register(self, kind, scope, label):
        title = f"{scope} › {label}"
        key = identity(kind, title)
        self.labels[key] = ('Button · ' if kind == 'button' else 'Menu · ') + title
        return key

    def button_key(self, button):
        key = button.property('directorButtonKey')
        if not key:
            key = self.register('button', scope_of(button), button_label(button))
            button.setProperty('directorButtonKey', key)
        return key

    def discover(self):
        for button in self.owner.findChildren(QAbstractButton):
            self.button_key(button)
        return self.labels.copy()

    def reload(self):
        settings = self.owner.settings
        settings.beginGroup('command_names')
        try:
            for key in settings.childKeys():
                self.labels[key] = settings.value(key, '', str)
        finally:
            settings.endGroup()
        self.statuses = {status_key(n): n for n in ['', *(t['name'] for t in self.owner.project_status_tags())]}
        self.keys = {}
        keys = dict.fromkeys((*RENDER, *self.statuses, *MENU_DEFAULTS, *self.labels))
        self.hints = {}
        for key in keys:
            seq = binding(settings, key).toString()
            if seq:
                self.keys.setdefault(seq, []).append(key)
                self.hints[key] = seq

    def focus_scope(self, focus):
        o = self.owner
        for widget, scope in ((o.project_list, 'Library'), (o.render_queue_panel.list, 'Render queue'),
                              (o.timeline, 'Segment'), (o.extension_brackets, 'Group'),
                              (o.media_catalog.tiles, 'MediaCatalog'), (o.shot_sequence_panel.shots, 'ShotTimeline'),
                              (o.audio_panel.canvas, 'AudioCanvas')):
            if inside(focus, widget):
                return scope
        return scope_of(focus)

    def actions(self, menu, scope=None, path=()):
        scope = scope or menu.property('directorScope') or scope_of(menu)
        for action in menu.actions():
            if action.isSeparator() or not action.isVisible():
                continue
            label = action.text().split('\t')[0]
            if action.menu():
                yield from self.actions(action.menu(), scope, (*path, label))
                continue
            if path and path[-1] in ('Status', 'Group status'):
                key = status_key('' if label == 'No status' else label)
            elif scope in ('Render queue', 'Group') and label in RENDER_KEYS:
                key = RENDER_KEYS[label]
            elif action.property('directorKey'):
                key = action.property('directorKey')
            elif not action.shortcut().isEmpty() and not action.property('directorHint'):
                continue
            else:
                key = self.register('menu', scope, ' › '.join((*path, label)))
            yield key, menu, action

    def decorate(self, root):
        for key, menu, action in self.actions(root):
            if action.property('directorKey'):
                continue
            seq = self.hints.get(key, '')
            if seq or action.property('directorHint'):
                action.setProperty('directorHint', True)
                action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
                action.setShortcut(QKeySequence(seq))
                action.setShortcutVisibleInContextMenu(True)

    def invoke(self, root, key, popup=False):
        try:
            for candidate, menu, action in self.actions(root):
                if candidate != key or not action.isEnabled():
                    continue
                parent = menu
                while parent is not root and parent.menuAction().isEnabled():
                    parent = parent.parentWidget()
                    if not isinstance(parent, QMenu):
                        break
                if parent is not root:
                    continue
                if popup and menu.isVisible():
                    # Let exec() return the chosen action, including data-only menus.
                    menu.setActiveAction(action)
                    self.accepting = True
                    try:
                        QApplication.sendEvent(menu, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return,
                                                              Qt.KeyboardModifier.NoModifier))
                    finally:
                        self.accepting = False
                else:
                    if popup:
                        root.close()
                    action.trigger()
                return True
            return False
        finally:
            if not popup:
                root.deleteLater()

    def dispatch(self, key, focus):
        o = self.owner
        if key.startswith('button_'):
            window = QApplication.activeWindow()
            if not window:
                return False
            candidates = [b for b in window.findChildren(QAbstractButton)
                          if b.isVisible() and b.isEnabled() and self.button_key(b) == key]
            if len(candidates) > 1:
                candidates = [b for b in candidates if b.hasFocus() or b.underMouse()]
            if len(candidates) == 1:
                button = candidates[0]
                if isinstance(button, QToolButton) and button.popupMode() == QToolButton.ToolButtonPopupMode.InstantPopup and button.menu():
                    button.showMenu()
                else:
                    button.click()
                return True
            return False
        label = self.labels.get(key, '')
        if key.startswith('menu_') and inside(focus, o.media_catalog.tiles):
            from .catalog import ROLE
            entries = [item.data(ROLE) for item in o.media_catalog.tiles.selectedItems()]
            return bool(entries and self.invoke(o.media_catalog.tile_menu(entries), key))
        if (key.startswith('menu_') and inside(focus, o.shot_sequence_panel.shots)
                and label.startswith(f'Menu · {scope_of(focus)} ›')):
            shots = o.shot_sequence_panel.shots
            if shots.currentRow() >= 0:
                return self.invoke(shots.status_menu(shots.currentRow()), key)
            return False
        if key.startswith('menu_') and not label.startswith(
                ('Menu · Group ›', 'Menu · Library ›', 'Menu · Render queue ›', 'Menu · Segment ›')):
            return self.context_command(focus, key, label)
        if QApplication.activeWindow() is not o:
            return False
        queue = o.render_queue_panel
        if inside(focus, queue.list):
            item = queue.list.currentItem()
            menu = queue.job_menu(item) if item else None
        elif inside(focus, o.project_list):
            menu = o.library_item_menu(o.project_list.currentItem())
        elif key in self.statuses and inside(focus, o.shot_sequence_panel.shots):
            from .timeline_menus import shot_menu
            shots = o.shot_sequence_panel.shots
            menu = shot_menu(shots, o, shots.currentRow()) if shots.currentRow() >= 0 else None
        elif label.startswith('Menu · Segment ›'):
            from .timeline_menus import segment_menu
            item = o.timeline.currentItem()
            menu = segment_menu(o, o.timeline.visualItemRect(item).center()) if item else None
        elif key in RENDER or key in self.statuses or label.startswith('Menu · Group ›'):
            from .timeline_menus import group_menu
            group = o._active_render_group
            menu = group_menu(o.extension_brackets, group, focus=False) if group in o.render_groups() else None
        else:
            return False
        return bool(menu and self.invoke(menu, key))

    def context_command(self, focus, key, label):
        # Ask the focused control for a fresh menu. This also preserves menus
        # which return data via exec() instead of connecting triggered().
        ancestor = focus
        while ancestor and not label.startswith(f'Menu · {scope_of(ancestor)} ›'):
            ancestor = ancestor.parentWidget()
        if self.pending_menu or not ancestor:
            return False
        target = focus
        if isinstance(focus, QAbstractItemView):
            target = focus.viewport()
            rect = focus.visualRect(focus.currentIndex())
            if not rect.isValid():
                return False
            point = rect.center()
        else:
            point = target.mapFromGlobal(QCursor.pos())
            if not target.rect().contains(point):
                return False
        event = QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, point, target.mapToGlobal(point))
        self.pending_menu = key
        try:
            QApplication.sendEvent(target, event)
            return self.pending_menu is None or event.isAccepted()
        finally:
            self.pending_menu = None

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.Show:
            if isinstance(obj, QMenu):
                if not isinstance(obj.parentWidget(), QMenu):
                    self.decorate(obj)
                    if self.pending_menu:
                        key, self.pending_menu = self.pending_menu, None
                        QTimer.singleShot(0, obj, lambda: obj.isVisible() and self.invoke(obj, key, True))
            elif isinstance(obj, QAbstractButton):
                self.button_key(obj)
            return False
        if kind not in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride) or self.accepting or not self.keys:
            return False
        if not event.key() or event.key() == Qt.Key.Key_unknown:
            return False
        keys = self.keys.get(QKeySequence(event.keyCombination()).toString())
        if not keys:
            return False
        popup = QApplication.activePopupWidget()
        if isinstance(popup, QMenu):
            if kind == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if event.isAutoRepeat():
                return True
            while isinstance(popup.parentWidget(), QMenu):
                popup = popup.parentWidget()
            return any(self.invoke(popup, key, True) for key in keys)
        focus = QApplication.focusWidget()
        if popup or not focus or obj is not focus:
            return False
        widget = focus
        while widget:
            if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit, QComboBox,
                                   QKeySequenceEdit, QAbstractSpinBox)):
                return False
            widget = widget.parentWidget()
        if kind == QEvent.Type.ShortcutOverride:
            return False
        if event.isAutoRepeat():
            return False
        scope = self.focus_scope(focus)
        # A configured menu command belongs only to the selection in its panel.
        for key in keys:
            title = self.labels.get(key, '')
            if key.startswith('menu_') and not title.startswith(f'Menu · {scope} ›'):
                if title.startswith('Menu · MediaCatalog ›') and inside(focus, self.owner.media_catalog.folders):
                    return self.dispatch(key, focus)
                continue
            if key.startswith('button_') and len(keys) > 1 and not title.startswith(f'Button · {scope} ›'):
                continue
            if self.dispatch(key, focus):
                return True
        return False
