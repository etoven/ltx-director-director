"""Small, field-local writing actions for the continuous Unified editor."""
from .menu_strings import MENU_TEXT
import copy
import json

from PySide6.QtCore import QObject, QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QMenu, QPushButton, QToolButton

from .prompt_proposals import proposal_parts
from .studio_ui import icon


def write_unified_section(provider, model, key, timeout, context, refine, intent, segments, references):
    from . import response_schemas as schemas
    from .ai import _provider_raw_impl, _minimax_frames_inputs, _minimax_reference_inputs

    inputs = []
    if context['engine'] in ('minimax_frames', 'minimax_references'):
        prepare = _minimax_reference_inputs if context['engine'] == 'minimax_references' else _minimax_frames_inputs
        inputs = prepare(segments, provider, references, refinement=refine)

    operation = 'Refine the existing wording of' if refine else 'Write a fresh version of'
    rules = (f'{operation} only the target field in this Unified video prompt. '
             'Use the other fields and direction as read-only context. Return only the replacement '
             'prose for this field in the prompt property. Omit headings, time prefixes, explanations '
             'and surrounding sections. Keep the language, continuity, reference labels and timing. '
             'The summary describes the scene and must not repeat editing instructions. '
             'Do not copy examples into the output.\n' + json.dumps(context, ensure_ascii=False))
    if intent:
        rules += '\nRequested change for this field only:\n' + intent
    contract = schemas.named('unified_section', schemas.record(
        prompt=schemas.text('Replacement prose for the target field only.')))
    with schemas.using(contract):
        raw = _provider_raw_impl(inputs, provider, model, key, rules, timeout)
        schemas.validate(raw)
    value = json.loads(raw)['prompt'].strip()
    if not value:
        raise ValueError('The model returned an empty section.')
    return value


def title_for(spec):
    return ((spec.get('record') or {}).get('name') or spec['heading'].strip()
            or spec['name'].replace('_', ' ').title()).strip()


def request(panel, key, refine=False, with_intent=False):
    owner = panel.owner
    if owner.ai_busy or owner.linked_group() or panel.review.editor is not None:
        return
    panel.flush_sync()
    panel.refresh()
    if key not in panel.specs or panel.review.editor is not None:
        return
    spec = panel.specs[key]
    baseline = panel.review_snapshot()
    title = title_for(spec)
    intent = ''
    segments = copy.deepcopy(panel.segments())
    references = copy.deepcopy(owner.active_reference_images())
    direction = owner.intent.toPlainText(), owner.global_prompt.toPlainText()

    def current():
        return (baseline.context == panel.review_context() and panel.review.editor is None
                and baseline == panel.review_snapshot() and not owner.linked_group()
                and direction == (owner.intent.toPlainText(), owner.global_prompt.toPlainText())
                and segments == panel.segments() and references == owner.active_reference_images())

    if with_intent:
        intent = owner.prompt_surface.refine_with_intent(section=title, regenerate=not refine)
        if not intent:
            return
    credentials = owner.ai_credentials()
    if not credentials or owner.ai_busy or not current():
        return
    if not owner.current_project_id:
        owner.initialize_empty_library_project(None)
        if not owner.current_project_id:
            return
        owner.save_library_project(automatic=True)
        baseline = panel.review_snapshot()
    context = dict(engine=owner.workspace_engine, target=title, field=spec['name'],
                   section_number=list(panel.specs).index(key) + 1,
                   current=baseline[key], example=spec.get('example', ''),
                   direction=direction[0], global_prompt=direction[1],
                   unified=panel.editor.toPlainText(),
                   timeline=[dict(name=s.name, prompt=s.prompt, seconds=s.duration) for s in segments])
    args = (*credentials, owner.settings.value('api_timeout', 400, int), context, refine, intent, segments, references)

    def finished(value):
        owner.set_ai_controls_enabled(True)
        panel.refresh()
        if not current():
            owner.statusBar().showMessage('Section or project changed. The earlier result was discarded.', 6000)
            return
        if value == baseline[key]:
            owner.statusBar().showMessage('The section is unchanged.', 5000)
            return
        state = panel.state()
        state.setdefault('pending_changes', {})[key] = proposal_parts(baseline[key], value)
        state['pending_unified_section'] = key
        owner.mark_dirty(prompt_edit=True)
        panel.refresh()
        owner.statusBar().showMessage(f'Review the proposed change to {title}.', 6000)

    action = 'Refining' if refine else 'Regenerating' if baseline[key].strip() else 'Generating'
    owner.start_ai_worker(write_unified_section, args, f'{action} {title}…', finished,
                          show_main_overlay=False, review_text=False)


class SectionActions(QObject):
    """Align controls with the first text line without modifying the document."""
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.editor = panel.editor
        self.rows = {}
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.position_rows)
        self.editor.viewport().installEventFilter(self)
        self.editor.verticalScrollBar().valueChanged.connect(self.schedule)
        self.editor.verticalScrollBar().rangeChanged.connect(self.schedule)
        self.editor.textChanged.connect(self.schedule)
        panel.review.decisionMade.connect(self.schedule)
        self.set_scale(1)

    def set_scale(self, scale):
        self.scale = scale
        self.row_width = round(55 * scale)
        self.editor.action_width = self.row_width + 4
        self.schedule()

    def schedule(self, *_):
        if not self.timer.isActive():
            self.timer.start()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.schedule()
        return False

    def create_row(self, key):
        generate = QPushButton(self.editor.viewport())
        refine = QToolButton(self.editor.viewport())
        for button, name in ((generate, 'generate'), (refine, 'refine')):
            button.setObjectName('promptAction')
            button.setStyleSheet('padding:0;min-height:0;min-width:0')
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setIcon(icon(name, 'action'))
        generate.clicked.connect(lambda: request(self.panel, key))
        refine.clicked.connect(lambda: request(self.panel, key, True))
        refine.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        menu = QMenu(refine)
        menu.addAction(MENU_TEXT['structuredpromptpanel_refine_with_intent'], lambda: request(self.panel, key, True, True))
        menu.addAction(MENU_TEXT['structuredpromptpanel_regenerate_with_intent'], lambda: request(self.panel, key, False, True))
        refine.setMenu(menu)
        return generate, refine

    def position_rows(self):
        panel = self.panel
        for key in self.rows.keys() - panel.specs.keys():
            for button in self.rows.pop(key):
                button.hide()
                button.deleteLater()
        visible = set()
        if self.editor.viewport().isVisible() and not self.editor.review_active():
            cursor = QTextCursor(self.editor.document())
            width = round(20 * self.scale)
            anchors = []
            edge = 0
            locked = panel.owner.ai_busy or panel.owner.linked_group()
            for field in self.editor.ranges:
                key = field['key']
                if key not in panel.specs or field['start'] >= self.editor.document().characterCount():
                    continue
                # Use the section heading when it occupies a separate line.
                heading = panel.specs[key].get('heading', '').lstrip()
                pos = field['start']
                if heading.endswith('\n'):
                    from .continuous_prompt_editor import length
                    pos = max(0, pos - length(heading.rstrip('\n').split('\n')[-1] + '\n'))
                cursor.setPosition(pos)
                rect = self.editor.cursorRect(cursor)
                if rect.bottom() < 0:
                    continue
                if rect.top() >= self.editor.viewport().height():
                    break
                anchors.append((field, rect.center().y()))
            for i, (field, center) in enumerate(anchors):
                key = field['key']
                # Short consecutive lines get shorter buttons rather than a drifting column.
                gap = anchors[i + 1][1] - center if i + 1 < len(anchors) else width + 1
                size = min(width, max(12, gap - 1))
                y = max(edge, min(center - size // 2, self.editor.viewport().height() - size))
                if key not in self.rows:
                    self.rows[key] = self.create_row(key)
                visible.add(key)
                filled = field['end'] > field['start']
                title = title_for(panel.specs[key])
                for index, button in enumerate(self.rows[key]):
                    name = 'Refine' if index else 'Regenerate' if filled else 'Generate'
                    button.setToolTip(f'{name} only {title}' + (' · Open the arrow for intent' if index else ''))
                    button.setAccessibleName(f'{name} Unified section · {title}')
                    button.setEnabled(not locked)
                    button.setIconSize(QSize(1, 1) * min(size - 1, round(14 * self.scale)))
                    x = width + 2 if index else 0
                    button.raise_()
                    button.setGeometry(self.editor.viewport().width() - self.row_width - 3 + x, y, self.row_width - x if index else width, size)
                    button.show()
                edge = y + size + 1
        for key in self.rows.keys() - visible:
            for button in self.rows[key]:
                button.hide()
