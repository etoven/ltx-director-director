"""Shortcut persistence and conflict checks. No Qt Widgets dependencies."""
from PySide6.QtCore import QSettings
from PySide6.QtGui import QKeySequence

from hashlib import sha256
from .timeline_strings import ALL
from .menu_strings import MENU_TEXT


def identity(kind, label):
    return kind + '_' + sha256(label.encode()).hexdigest()[:24]


MENU_DEFAULTS = {
    identity('menu', scope + ' › ' + MENU_TEXT[name]): sequence
    for scope, name, sequence in (
        ('Group', 'group_rename', 'F2'), ('Render queue', 'render_queue_rename_job', 'F2'),
        ('MediaCatalog', 'mediacatalog_rename', 'F2'),
        ('MediaCatalog', 'mediacatalog_remove_from_catalog', 'Delete'))
}


def default_key(key):
    return MENU_DEFAULTS.get(key, ALL.get(key, ('', ''))[1])


KEY_SCOPES = {
    **dict.fromkeys(('move', 'box', 'zoom', 'fit'), 'crop'),
    **dict.fromkeys(('larger', 'smaller', 'reset_zoom'), 'conditioning'),
    **dict.fromkeys(('alternate', 'leave'), 'fullscreen'),
    'actual': 'image', 'rename': 'Library', 'delete': 'Timeline',
}


def shortcut(key):
    return binding(QSettings(), key)


def matches(event, key):
    return QKeySequence(event.keyCombination()) == shortcut(key)


def binding(settings, key):
    return QKeySequence(settings.value('timeline_keys/' + key, default_key(key), str))


def validate_bindings(values, labels=None):
    assigned = {}
    for key, name in values.items():
        if not name:
            continue
        name = QKeySequence(name).toString()
        title = (labels or {}).get(key, '')
        scope = KEY_SCOPES.get(key, 'main')
        if title.startswith(('Menu · ', 'Button · ')):
            scope = title.split(' · ', 1)[1].split(' › ', 1)[0]
        scopes = {scope}
        if scope == 'Timeline':
            scopes = {'AudioCanvas', 'Segment', 'Group', 'ShotTimeline'}
        elif scope == 'main':
            scopes.update(('AudioCanvas', 'Segment', 'Group', 'ShotTimeline', 'Library', 'MediaCatalog', 'Render queue'))
        other = next((assigned[s, name] for s in scopes if (s, name) in assigned), None)
        if name == 'Esc':
            raise ValueError('Esc is reserved for cancel.')
        if other and {key, other} != {'save_all', 'group'}:
            raise ValueError(f'{name} is already used for {(labels or {}).get(other, ALL.get(other, (other,))[0])}.')
        for s in scopes:
            assigned[s, name] = key
    for key in ('play', 'back', 'forward'):
        if values.get(key) and values[key] in (values.get('leave'), values.get('alternate')):
            raise ValueError('Conflicting fullscreen playback shortcuts.')


def save_bindings(settings, values, labels=None):
    validate_bindings(values, labels)
    for key, value in values.items():
        settings.setValue('timeline_keys/' + key, value)
