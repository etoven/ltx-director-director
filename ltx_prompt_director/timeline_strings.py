"""Shared display strings and factory key bindings for timeline and settings UI."""

APPLICATION = {
    'providers': ('Providers', 'Configure writing providers, image models and connection limits.'),
    'display': ('Display and files', 'Choose playback, display scale and working folders.'),
    'tags': ('Status Tags', 'Manage status and other project tags.'),
    'groups': ('Group Defaults', 'Defaults for Add empty project group after.'),
    'keys': ('Hotkeys', 'Search commands and assign shortcuts for the current selection.'),
}

MENUS = {
    'export': 'Export',
    'group_export': 'Project group (.ltxd)…',
    'replace': 'Replace group…',
    'blend': 'Blend',
    'status': 'Status',
    'links': 'Links',
    'render': 'Render',
    'project': 'Project',
}

SPLIT_HINT = 'Place the playhead inside an editable group outside its blends.'

COMMANDS = {
    'split': ('Split strip at playhead', 'S'),
    'crop': ('Crop strip', 'C'),
    'insert': ('Add empty project group after', 'Shift+G'),
    'group': ('Split group at playhead', 'Ctrl+Shift+S'),
    'muted': ('Mute audio strip', 'M'),
    'solo': ('Solo audio strip', 'Shift+S'),
    'back': ('Step back one frame', 'Left'), 'forward': ('Step forward one frame', 'Right'),
    'play': ('Play / pause', 'Space'), 'delete': ('Delete strip', 'Delete'),
    'remove_audio': ('Remove audio (alternate)', 'Backspace'),
}
PROJECT = {
    'new': ('New project', 'Ctrl+N'), 'open': ('Open project', 'Ctrl+O'),
    'save': ('Save to library', 'Ctrl+S'), 'save_all': ('Save all', 'Ctrl+Shift+S'),
    'undo': ('Undo', 'Ctrl+Z'), 'redo': ('Redo', 'Ctrl+Y'),
    'rename': ('Rename', 'F2'), 'take': ('Combine as Shot Take', 'Ctrl+G'),
    'find': ('Find in prompt', 'Ctrl+F'),
}
TOOLS = {
    'move': ('Crop editor · Move', 'V'), 'box': ('Crop editor · Crop', 'C'),
    'zoom': ('Crop editor · Zoom', 'Z'), 'fit': ('Crop editor · Fit', 'F'),
    'larger': ('Conditioning · Zoom in', '+'), 'smaller': ('Conditioning · Zoom out', '-'),
    'reset_zoom': ('Conditioning · Reset zoom', '0'), 'actual': ('Image · Actual size', '1'),
    'alternate': ('Fullscreen · Play / pause', 'K'), 'leave': ('Fullscreen · Exit', 'F'),
}
RENDER = {
    'queue_group': ('Queue Group', 'Ctrl+Return'),
    'render_next': ('Render Next', 'Ctrl+Shift+Return'),
    'render_now': ('Render Now', 'Ctrl+Alt+Return'),
    'render_again': ('Render Again', 'Ctrl+Shift+R'),
}
ALL = {**COMMANDS, **PROJECT, **TOOLS, **RENDER}
