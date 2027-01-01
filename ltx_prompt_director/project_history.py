"""Bounded, in-memory undo history for edits to the open project."""
from collections import deque
from copy import deepcopy

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence


class ProjectHistory(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.past = deque(maxlen=10)
        self.future = []
        self.restoring = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.record)
        self.edit_actions = []
        for label, key, redo in [('Undo', 'Ctrl+Z', False), ('Redo', 'Ctrl+Y', True)]:
            action = QAction(label, window)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(lambda checked=False, forward=redo: self.step(forward))
            action.setShortcutVisibleInContextMenu(True)
            action.setToolTip(f'{label} ({action.shortcut().toString()})')
            window.addAction(action)
            self.edit_actions.append(action)
        for editor in (window.intent, window.intent_segment_prompt, window.segment_prompt,
                       window.global_prompt, window.unified_prompt, window.prompt_surface.structured.editor,
                       window.requested_length.lineEdit(), window.output_width.lineEdit(),
                       window.output_height.lineEdit()):
            editor.installEventFilter(self)
        self.reset()

    def eventFilter(self, watched, event):
        # Project editors would otherwise consume these shortcuts in their local text history.
        if (event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                and any(QKeySequence(event.keyCombination()) == action.shortcut() for action in self.edit_actions)):
            event.accept()
            if event.type() == QEvent.Type.KeyPress:
                self.step(QKeySequence(event.keyCombination()) == self.edit_actions[1].shortcut())
            return True
        return super().eventFilter(watched, event)

    def state(self):
        state = self.window.capture_workspace_state()
        # View preferences and completed render outputs have independent lifetimes.
        for key in ('timelineScale', 'timelineHeight', 'timelineAutoFit', 'videoRenderCache',
                    'downloadDirectory', 'workspaceDefinition'):
            state.pop(key)
        return deepcopy(state)

    def reset(self):
        self.timer.stop()
        self.past.clear()
        self.future.clear()
        self.current = self.state()

    def changed(self, *, typing=False):
        if not self.restoring:
            # One user action may emit several dirty signals as dependent controls update.
            self.timer.start(600 if typing else 0)

    def record(self):
        self.timer.stop()
        state = self.state()
        if state != self.current:
            self.past.append(self.current)
            self.current = state
            self.future.clear()

    def step(self, forward):
        if self.timer.isActive():
            self.record()
        source, destination = (self.future, self.past) if forward else (self.past, self.future)
        if not source:
            return
        target = source[-1]
        state = self.window.capture_workspace_state()
        state.update(deepcopy(target))
        selected = self.window.current_segment()
        self.restoring = True
        try:
            self.window.restore_workspace_state(state)
            if selected:
                row = next((i for i, item in enumerate(self.window.segments) if item.id == selected.id), -1)
                if row >= 0:
                    self.window.timeline.setCurrentRow(row)
            self.window.mark_dirty()
            destination.append(self.current)
            source.pop()
            self.current = self.state()
        finally:
            self.restoring = False
