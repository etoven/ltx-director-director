"""Plasma job progress and persistent desktop notifications for Director jobs."""
from dataclasses import dataclass
from html import escape
from pathlib import Path
import sys

from PySide6.QtCore import QObject, QTimer, Signal

from .desktop import DESKTOP_NAME

JOBS = 'org.kde.JobViewServer'
VIEW = 'org.kde.JobViewV3'
NOTIFY = 'org.freedesktop.Notifications'
NOTIFY_PATH = '/org/freedesktop/Notifications'
ENTRY = Path(DESKTOP_NAME).stem


@dataclass
class Notice:
    content: tuple | None = None
    sent: tuple | None = None
    view: str = ''
    desktop_id: int = 0
    pending: bool = False
    progress_expired: bool = False


class DesktopNotifications(QObject):
    dismissed = Signal(str)
    activated = Signal()
    report_requested = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.entries = {}
        self.connection = None
        self.kde_jobs = True
        self.flush_timer = QTimer(self, interval=450, singleShot=True)
        self.flush_timer.timeout.connect(self.flush)
        if sys.platform.startswith('linux'):
            try:
                from gi.repository import Gio, GLib
            except (ImportError, ValueError):
                return
            self.gio, self.glib = Gio, GLib
            Gio.bus_get(Gio.BusType.SESSION, None, self.connected)

    def connected(self, source, result):
        try:
            self.connection = self.gio.bus_get_finish(result)
        except self.glib.Error:
            return
        for signal in ('NotificationClosed', 'ActionInvoked'):
            self.connection.signal_subscribe(NOTIFY, NOTIFY, signal, NOTIFY_PATH, None,
                                            self.gio.DBusSignalFlags.NONE, self.receive)
        self.flush()

    def receive(self, connection, sender, path, interface, signal, parameters):
        desktop_id, value = parameters.unpack()
        key = next((key for key, entry in self.entries.items() if entry.desktop_id == desktop_id), None)
        if key is None:
            return
        if signal == 'ActionInvoked':
            if value == 'default':
                self.activated.emit()
            elif value == 'organization-report' and self.entries[key].sent and self.entries[key].sent[5]:
                self.report_requested.emit()
            return
        entry = self.entries[key]
        entry.desktop_id = 0
        if value == 1 and entry.sent and entry.sent[-1]:
            # Do not reopen an expired progress popup on every worker tick.
            # Completion still gets its own notification in the desktop history.
            entry.progress_expired = True
        else:
            self.dismissed.emit(key)

    def publish(self, key, domain, title, state, percent, stage, running, *, report=False):
        entry = self.entries.setdefault(key, Notice())
        content = domain, title, state, round(percent) if percent is not None else None, stage, report, running
        if entry.content != content:
            entry.content = content
            if not self.flush_timer.isActive():
                self.flush_timer.start()

    def discard(self, key):
        entry = self.entries.get(key)
        if entry:
            entry.content = None
            self.send(key, entry)

    def flush(self):
        for key, entry in list(self.entries.items()):
            self.send(key, entry)

    def call(self, service, path, interface, method, signature, values, callback=None):
        def done(connection, result):
            try:
                reply = connection.call_finish(result).unpack()
            except self.glib.Error:
                reply = None
            if callback:
                callback(reply)
        self.connection.call(service, path, interface, method, self.glib.Variant(signature, values),
                             None, self.gio.DBusCallFlags.NONE, 3500, None, done)

    def send(self, key, entry):
        if entry.pending:
            return
        content = entry.content
        if entry.view and (content is None or not content[-1]):
            # A transient progress view closes silently. Its result has its own dismissible desktop ID.
            self.call(JOBS, entry.view, VIEW, 'terminate', '(usa{sv})', (0, '', {}))
            entry.view = ''
        if content is None:
            if entry.desktop_id:
                self.call(NOTIFY, NOTIFY_PATH, NOTIFY, 'CloseNotification', '(u)', (entry.desktop_id,))
            self.entries.pop(key, None)
            return
        if not self.connection or entry.sent == content:
            return
        domain, title, state, percent, stage, report, running = content
        variant = self.glib.Variant
        entry.sent = content
        if running and self.kde_jobs and not entry.desktop_id:
            props = {'title': variant('s', f'{domain} · {title}'),
                     'infoMessage': variant('s', stage or state)}
            props['suspended'] = variant('b', state in {'Waiting', 'Queued'})
            props['percent'] = variant('u', max(0, min(100, percent or 0)))
            if entry.view:
                self.call(JOBS, entry.view, VIEW, 'update', '(a{sv})', (props,))
                return
            hints = dict(props, transient=variant('b', True))
            hints['application-display-name'] = variant('s', 'Prompt Director')
            hints['application-icon-name'] = variant('s', ENTRY)
            entry.pending = True
            def allocated(reply):
                entry.pending = False
                if reply:
                    entry.view = reply[0]
                else:
                    self.kde_jobs = False
                entry.sent = None
                self.send(key, entry)
            self.call(JOBS, '/JobViewServer', 'org.kde.JobViewServerV2', 'requestView',
                      '(sia{sv})', (ENTRY, 0, hints), allocated)
            return

        if running and entry.progress_expired:
            return
        hints = {'desktop-entry': variant('s', ENTRY), 'suppress-sound': variant('b', True)}
        if running:
            hints['urgency'] = variant('y', 0)
            hints['resident'] = variant('b', True)
            if percent is not None:
                hints['value'] = variant('i', max(0, min(100, percent)))
        heading = f'{domain} · {state}'
        detail = f'{percent}% · {stage or state}' if running and percent is not None else stage
        body = escape(title) + ('\n' + escape(detail) if detail else '')
        actions = ['default', 'Show jobs']
        if report:
            actions.extend(['organization-report', 'Open organization report'])
        replaces_id = entry.desktop_id
        entry.pending = True
        def posted(reply):
            entry.pending = False
            if reply and (not replaces_id or entry.desktop_id == replaces_id):
                entry.desktop_id = reply[0]
            self.send(key, entry)
        self.call(NOTIFY, NOTIFY_PATH, NOTIFY, 'Notify', '(susssasa{sv}i)',
                  ('Prompt Director', replaces_id, ENTRY, heading, body, actions, hints, 0 if running else -1), posted)
