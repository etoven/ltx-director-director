"""Resolve MiniMax tooltip references against the current production inventory."""

import re
from html import escape

from PySide6.QtCore import QBuffer, QIODevice, QPoint, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QLabel
from .minimax_reference import reference_inventory

TOKEN = re.compile(r'\b(subject|picture|image|video|audio)\s*(\d+)\b', re.IGNORECASE)
LINK = re.compile(
    r'<(?:subject|picture|image|video|audio)\s+\d+>|\b(?:subject|picture|image|video|audio)\s*\d+\b|\(s\d+\)',
    re.IGNORECASE,
)
TIP_ICON = '&#128279;'
SPEAKER = re.compile(r'<?Subject\s+(\d+)>?\s*\(S(\d+)\)', re.IGNORECASE)
AUDIO_VOICE = re.compile(r'^\s*<Audio\s+\d+>[^\n]*\((S\d+)\)[^\n]*', re.IGNORECASE | re.MULTILINE)
DEFINITION = re.compile(r'^\s*[<\[]?Subject\s+(\d+)\b', re.IGNORECASE | re.MULTILINE)


SUBJECT_AGE = re.compile(
    r'\b(?:age\s*:\s*|aged?\s+)(\d{1,3}(?:\s*[–-]\s*\d{1,3})?)\b'
    r'|\b(\d{1,3}(?:\s*[–-]\s*\d{1,3})?)(?:[- ]years?[- ]old)\b',
    re.IGNORECASE,
)
SUBJECT_GENDER = re.compile(r'\b(?:female|male|non[- ]?binary)\b', re.IGNORECASE)


def subject_attributes(definition):
    ages = {re.sub(r'\s*[–-]\s*', '–', match[1] or match[2])
            for match in SUBJECT_AGE.finditer(definition)}
    genders = {match[0].lower().replace('-', '').replace(' ', '')
               for match in SUBJECT_GENDER.finditer(definition)}
    attributes = []
    if len(ages) == 1:
        attributes.append('Age: ' + next(iter(ages)))
    if len(genders) == 1:
        attributes.append({'female': 'Female', 'male': 'Male', 'nonbinary': 'Nonbinary'}[next(iter(genders))])
    return attributes


class ReferenceTip(QLabel):
    """Keep the non-activating reference card visible under the pointer."""

    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.ToolTip)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setMaximumWidth(420)
        self.setMargin(10)
        self.setStyleSheet('background-color: palette(toolTipBase); color: palette(toolTipText);')
        self.monitor = QTimer(self, interval=80)
        self.monitor.timeout.connect(self.check_pointer)

    def show_for(self, editor, anchor, html):
        self.setText(html)
        self.place(editor, anchor)

    def place(self, editor, anchor):
        self.editor = editor
        self.anchor = anchor
        if self.layout() is None:
            self.adjustSize()
        else:
            self.resize(self.width(), self.layout().totalSizeHint().height())
        bounds = editor.screen().availableGeometry()
        left = max(bounds.left(), min(anchor.left(), bounds.right() - self.width() + 1))
        below = anchor.bottom() + 1
        top = below if below + self.height() <= bounds.bottom() + 1 else anchor.top() - self.height()
        self.move(QPoint(left, max(bounds.top(), top)))
        self.show()
        self.monitor.start()

    def check_pointer(self):
        point = QCursor.pos()
        if (not self.editor.isVisible()
                or not (self.anchor.contains(point) or self.geometry().contains(point))):
            self.dismiss()

    def dismiss(self):
        self.hide()
        self.monitor.stop()


def identity(token):
    match = TOKEN.fullmatch(str(token or '').strip(' <>[]'))
    if match:
        kind = match[1].lower()
        return ('picture' if kind == 'image' else kind, int(match[2]))
    return None


def reference_colors(token):
    key = identity(token)
    if not key or key[0] == 'audio':
        return '#ffd383', '#49321b'
    if key[0] == 'video':
        return '#91e4da', '#173d40'
    if key[0] == 'subject' and key[1] % 2 == 0:
        return '#d7c2ff', '#372952'
    return '#a6daff', '#193950'


def link_at(text, offset):
    for match in LINK.finditer(text):
        if match.start() <= offset < match.end():
            key = identity(match[0])
            if key:
                return key
            return ('vocal', int(match[0][2:-1]))
    return None


def linked_definition(key, specs, state, segments=(), references=None, *, context=""):
    if key is None:
        return None
    if key[0] == 'vocal':
        subjects = {int(pair[1]) for pair in SPEAKER.finditer(context) if int(pair[2]) == key[1]}
        if len(subjects) > 1:
            return None
        assignments = [entry[0].strip() for entry in AUDIO_VOICE.finditer(context)
                       if int(entry[1][1:]) == key[1]]
        title = f'(S{key[1]})'
        audio = {int(match[1]) for assignment in assignments
                 if (match := re.match(r'<Audio\s+(\d+)>', assignment, re.IGNORECASE))}
        source = linked_definition(('audio', next(iter(audio))), specs, state, segments, references) if len(audio) == 1 else None
        vocal = {**(source[0] if source else {}), 'name': title, 'tag': title}
        if subjects:
            subject = ('subject', subjects.pop())
            linked = linked_definition(subject, specs, state, segments, references)
            if linked:
                record, definition = linked
                body = '\n'.join((*dict.fromkeys(assignments), definition))
                return {**record, **vocal, 'subject_name': link_label(subject)}, body
        if assignments:
            return vocal, '\n'.join(dict.fromkeys(assignments))
        return None
    for spec in specs.values():
        record = spec.get('record') or {}
        if key[0] == 'subject' and spec.get('scope') == 'subjects' and any(
                identity(record.get(name, '')) == key for name in ('name', 'label')):
            return {**record, 'name': link_label(key), 'edit_key': spec['key']}, spec['text']
    if key[0] != 'subject':
        authored = re.search(r'^\s*' + re.escape(link_label(key)) + r'[^\n]*',
                             context, re.IGNORECASE | re.MULTILINE)
        for item in reference_inventory(segments, references):
            paired = key[0] == 'audio' and identity(item.get('audio_label')) == key
            if identity(item.get('label')) != key and not paired:
                continue
            slot = item.get('reference_slot')
            value = references[slot] if slot is not None else {}
            path = (value.get('audio_path') or value.get('path')) if key[0] == 'audio' else value.get('path')
            return dict(name=link_label(key), reference_slot=item.get('reference_slot'),
                        timeline_id=item.get('timeline_index') is not None,
                        timeline_index=item.get('timeline_index'),
                        source_name=item['name'], label=item['label'], media_kind=key[0],
                        path=path, notes=value.get('notes', ''),
                        description=value.get('audio_description' if key[0] == 'audio' else 'description', '')), (
                            authored[0].strip() if authored else '')
        if authored:
            return dict(name=link_label(key), definition_only=True), authored[0].strip()
        return None
    block = state.get('fields', {}).get('reference_definitions', '')
    if not any(int(entry[1]) == key[1] for entry in DEFINITION.finditer(block)):
        block = context
    entries = list(DEFINITION.finditer(block))
    for index, entry in enumerate(entries):
        if int(entry[1]) == key[1]:
            end = entries[index + 1].start() if index + 1 < len(entries) else len(block)
            next_asset = re.search(r'^\s*<(?:Picture|Video|Audio)\s+\d+>', block[entry.end():end], re.I | re.M)
            if next_asset:
                end = entry.end() + next_asset.start()
            return {'name': link_label(key), 'edit_key': 'field:reference_definitions'}, block[entry.start():end].strip()
    return None


def link_label(key):
    return f'<{key[0].title()} {key[1]}>'


def linked_image_slots(definition, segments, references):
    wanted = {identity(match[0]) for match in TOKEN.finditer(definition)}
    return [item['reference_slot'] for item in reference_inventory(segments, references)
            if item.get('reference_slot') is not None and item['kind'] == 'image'
            and identity(item.get('label')) in wanted]


def subject_tip(record, definition, segments, references, thumbnails, *, icon=True):
    slot = record.get('reference_slot')
    text = definition.strip() or record.get('source_name') or record.get('label') or ''
    pieces = [(TIP_ICON + ' ' if icon else '') + escape(text).replace('\n', '<br/>')]
    wanted = {identity(match[0]) for match in TOKEN.finditer(definition)}
    if slot is not None and record.get('media_kind') == 'image':
        wanted.add(identity(record.get('label', '')))
    for item in reference_inventory(segments, references):
        index = item.get('reference_slot')
        if (index is None or item['kind'] != 'image' or not item.get('label')
                or identity(item['label']) not in wanted or index not in thumbnails):
            continue
        image = thumbnails[index]
        if image.isNull():
            continue
        buffer = QBuffer()
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, 'PNG'):
            continue
        pieces.append(f'<img src="data:image/png;base64,{bytes(buffer.data().toBase64()).decode("ascii")}"/>')
    return '<p>' + '<br/>'.join(pieces) + '</p>'
