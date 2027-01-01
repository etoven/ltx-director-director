"""Focus-scoped NLA commands. The menu and keyboard share the same bindings."""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeySequence, QShortcut

from .hotkey_bindings import binding
from .timeline_commands import execute
from .timeline_strings import COMMANDS


def hint(action, owner, key):
    if hasattr(owner, 'settings'):
        action.setProperty('directorKey', key)
        action.setShortcut(binding(owner.settings, key))
        action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        action.setShortcutVisibleInContextMenu(True)
    return action


class TimelineKeys(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.shots = owner.shot_sequence_panel.shots
        self.audio = owner.audio_panel.canvas
        from .command_keys import CommandKeys
        self.commands = CommandKeys(owner)
        self.reload()
        for widget in (owner.timeline, owner.extension_brackets, self.shots, self.audio):
            widget.installEventFilter(self)

    def reload(self):
        o = self.owner
        self.commands.reload()
        self.keys = {}
        for key in COMMANDS:
            name = binding(o.settings, key).toString()
            if name:
                self.keys[name] = key
        library = o.library_surface
        undo, redo = o.project_history.edit_actions
        actions = dict(new=o.new_project_action, open=o.open_project_action, save=o.save_project_action,
                       save_all=o.save_all_action, undo=undo, redo=redo, rename=library.rename_action,
                       take=library.shot_take_action)
        for key, action in actions.items():
            action.setProperty("directorKey", key)
            seq = binding(o.settings, key)
            action.setShortcut(seq)
            action.setToolTip(action.text() + (f' ({seq.toString()})' if seq else ''))
        library.rename.setToolTip(library.rename_action.toolTip())
        library.new.setToolTip(o.new_project_action.toolTip() + ' · ' + o.open_project_action.toolTip())
        for obj in o.findChildren(QShortcut):
            if obj.property('hotkey'):
                obj.setKey(binding(o.settings, obj.property('hotkey')))

    def eventFilter(self, widget, event):
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        if not widget.hasFocus():
            return False
        key = self.keys.get(QKeySequence(event.keyCombination()).toString())
        if not key or key in ('back', 'forward', 'play'):
            return False
        if widget is self.audio and widget.drag:
            return False
        if key in ('group', 'insert') and not (self.owner.workspace_engine == 'shot_sequence'
                or self.owner.workspace_engine.startswith('minimax') or self.owner.video_extensions):
            return False
        if key != 'delete' and (widget is self.audio) != (key in ('muted', 'solo', 'remove_audio')):
            return False
        event.accept()
        if event.type() == QEvent.Type.ShortcutOverride or event.isAutoRepeat():
            return True
        return execute(self.owner, key, audio=widget is self.audio, shots_focused=widget is self.shots)
