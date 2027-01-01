"""A section-restricted production editor with local timeline synchronization."""
from __future__ import annotations
from .menu_strings import MENU_TEXT
import copy
import math
import re
import threading
from uuid import uuid4

from PySide6.QtCore import QTimer, QSignalBlocker, QThreadPool
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QMenu, QSizePolicy, QMessageBox)

from .diff_review import ParagraphDiffReview, ParagraphChange, paragraph_changes
from .continuous_prompt_editor import ContinuousPromptEditor, SectionText, passage, length
from .prompt_examples import section_example
from .prompt_proposals import pending_review, unpack_parts
from .diff_review import reviewed_text
from dataclasses import asdict
from .prompt_tags import install_prompt_tags
from .spellcheck import install_spellcheck
from .models import Segment
from .output_templates import layout_for, render, split_legacy, parse_rendered, stamp, document_parts


def seconds(text):
    pieces = text.strip().split(':')
    if not 1 <= len(pieces) <= 3 or not all(re.fullmatch(r'\d+(?:\.\d+)?', p) for p in pieces):
        raise ValueError('Use seconds, MM:SS.xx or HH:MM:SS.xx.')
    value = 0.0
    for piece in pieces:
        value = value * 60 + float(piece)
    if not math.isfinite(value):
        raise ValueError('Time must be finite.')
    return value


class PromptSnapshot(dict):
    def __init__(self, values, context):
        super().__init__(values)
        self.context = context


class StructuredPromptPanel(QWidget):
    def __init__(self, owner):
        super().__init__(); self.owner = owner; self.updating = False; self.rows = {}; self.signature = None
        self.selected_id = None
        self.reviews = {}
        self.reveal_pending = False
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(0)
        self.timer.timeout.connect(self.refresh)
        self.pending_editor = None
        self.preview_segments = {}
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(100)
        self.preview_timer.timeout.connect(self.preview_edit)
        self.reveal_timer = QTimer(self); self.reveal_timer.setSingleShot(True); self.reveal_timer.setInterval(40)
        self.reveal_timer.timeout.connect(self.reveal_selected)
        self.definition_job = None
        self.reference_pool = QThreadPool(self)
        self.reference_pool.setMaxThreadCount(1)
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout(); outer.addLayout(controls)
        self.add = QPushButton('+'); self.add.setFixedWidth(32); self.add.setToolTip('Add a timeline section, subject, image, video or audio reference')
        menu = QMenu(self.add); menu.addAction(MENU_TEXT['structuredpromptpanel_timeline_section'], self.add_segment); menu.addAction(MENU_TEXT['structuredpromptpanel_subject_definition'], self.add_subject)
        for kind in ('image', 'video', 'audio'):
            menu.addAction(kind.title() + ' reference…', lambda checked=False, kind=kind: self.add_reference(kind))
        self.add.setMenu(menu); controls.addWidget(self.add)
        self.section_label = QLabel('Unified prompt'); controls.addWidget(self.section_label, 1)
        self.section_label.setMinimumWidth(0)
        self.section_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.time_fields = []
        for end, label in ((False, 'Start'), (True, 'End')):
            field = QLineEdit(); field.setMaximumWidth(106); field.setAccessibleName(label + ' time')
            field.setToolTip(label + ' time · edit the selected timeline section')
            field.textEdited.connect(lambda _, is_end=end: self.edit_time(self.active_key, is_end))
            controls.addWidget(field); self.time_fields.append(field)
        self.remove = QPushButton('×'); self.remove.setFixedWidth(26)
        self.remove.setAccessibleName('Remove selected section')
        self.remove.clicked.connect(lambda: self.remove_part(self.active_key))
        controls.addWidget(self.remove)
        self.active_key = None
        self.editor = ContinuousPromptEditor(self)
        self.editor.writable = lambda: not owner.ai_busy
        self.review = ParagraphDiffReview(self.editor)
        self.editor.review_applying = lambda: self.review._applying
        self.editor.review_active = lambda: self.review.editor is not None
        self.review.stagedDecision.connect(self.save_pending_decisions)
        self.pending_splices = []
        self.editor.document().contentsChange.connect(self.track_splice)
        self.editor.textChanged.connect(self.document_edited)
        self.editor.cursorPositionChanged.connect(self.cursor_section_changed)
        self.editor.sectionClicked.connect(self.reveal_clicked_section)
        install_spellcheck(self.editor); install_prompt_tags(self.editor)
        from .unified_sections import SectionActions
        self.section_actions = SectionActions(self)
        outer.addWidget(self.editor, 1)
        self.scroll = self.editor
        self.status = QLabel(); self.status.setWordWrap(True); outer.addWidget(self.status)
        self.specs = {}; self.document_spans = []
        for editor in (self.editor, owner.segment_prompt, owner.intent_segment_prompt):
            editor.enable_reference_links(lambda: owner.workspace_engine.startswith('minimax_'))
            editor.installEventFilter(self)
            editor.viewport().setMouseTracking(True)
            editor.viewport().installEventFilter(self)
        self.hover_timer = QTimer(self, singleShot=True, interval=280)
        self.hover_timer.timeout.connect(self.show_hovered_reference)
        from .subject_tooltips import ReferenceTip
        from .image_reference_tip import ReferenceHoverCard
        self.reference_tip = ReferenceTip(self)
        self.reference_card = ReferenceHoverCard(self, owner)
        self.reference_links_active = None
        owner.unified_prompt.textChanged.connect(self.schedule)
        owner.global_prompt.textChanged.connect(self.schedule)
        owner.intent.textChanged.connect(self.schedule)
        owner.timeline.currentRowChanged.connect(self.schedule)
        self.source = owner.unified_prompt

    def edit_context(self):
        owner = self.owner
        segment = owner.current_segment()
        return (owner.workspace_revision, owner.current_project_id, owner.project_type,
                owner._active_render_group, segment.id if segment else None)

    def defer_sync(self, editor):
        if editor.hasFocus() and not self.review._applying:
            self.timer.stop()
            self.pending_editor = editor
            self.pending_context = self.edit_context()
            if not self.preview_timer.isActive():
                self.preview_timer.start()

    def track_splice(self, position, removed, added):
        # Qt reports offsets in UTF-16 before textChanged updates field bounds.
        if (self.updating or self.editor.signalsBlocked() or not self.editor.hasFocus()
                or self.review.editor is not None or not (removed or added)):
            return
        field = self.editor.section_at(position)
        segment = self.owner.current_segment()
        if not field or not segment or field['key'] != segment.id:
            return
        if position + added >= self.editor.document().characterCount():
            return
        cursor = QTextCursor(self.editor.document())
        cursor.setPosition(position)
        cursor.setPosition(position + added, QTextCursor.MoveMode.KeepAnchor)
        self.pending_splices.append((position - field['start'], removed,
                                     cursor.selectedText().replace('\u2029', '\n')))

    def mirror_segment(self, target, text, splices):
        # Rich note tables have different document offsets. Keep their existing
        # full refresh path, also used after an external editor replacement.
        doc = target.document()
        with QSignalBlocker(target):
            if splices and not doc.rootFrame().childFrames():
                cursor = QTextCursor(doc)
                cursor.beginEditBlock()
                for start, removed, inserted in splices:
                    if start + removed >= doc.characterCount():
                        break
                    cursor.setPosition(start)
                    cursor.setPosition(start + removed, QTextCursor.MoveMode.KeepAnchor)
                    cursor.insertText(inserted)
                cursor.endEditBlock()
            if target.toPlainText() != text:
                target.setPlainText(text)

    def flush_card_previews(self):
        self.pending_splices.clear()
        changed, self.preview_segments = self.preview_segments, {}
        if changed and not self.owner._loading:
            for segment in self.owner.segments:
                if changed.get(segment.id) is segment:
                    self.owner.refresh_text_segment_preview(segment)

    def preview_edit(self):
        """Mirror only the visible field. Keep full reconciliation off the typing path."""
        owner = self.owner
        if (self.pending_editor is None or owner._loading or self.review.editor is not None
                or self.pending_context != self.edit_context()):
            return
        segment = owner.current_segment()
        splices, self.pending_splices = self.pending_splices, []
        selected_changed = segment and segment.id in self.preview_segments
        self.flush_card_previews()
        if not segment:
            return
        if self.pending_editor is self.editor:
            if not selected_changed:
                return
            target = owner.intent_segment_prompt
            if target.isVisible():
                self.mirror_segment(target, segment.prompt, splices)
        elif self.editor.isVisible() and segment.id in self.specs:
            self.editor.mirror_field(segment.id, segment.prompt)

    def flush_sync(self):
        # Refine may run before the first edit, or after focus-out already flushed it.
        if self.pending_editor is None:
            return
        self.preview_timer.stop()
        editor = self.pending_editor
        self.pending_editor = None
        if self.owner._loading or self.pending_context != self.edit_context():
            self.flush_card_previews()
            self.schedule()
            return
        owner = self.owner
        segment = owner.current_segment()
        self.flush_card_previews()
        if editor is self.editor and segment:
            owner.refresh_segment_prompt_box(owner.timeline.currentRow())
        elif segment and self.review.editor is None and segment.id in self.specs:
            self.editor.mirror_field(segment.id, segment.prompt)
        self.timer.stop()
        self.refresh()

    def schedule(self, *_):
        if self.pending_editor is not None:
            if self.pending_context == self.edit_context():
                return
            self.pending_editor = None
            self.flush_card_previews()
        if not self.updating and not self.owner._loading:
            self.timer.start()

    def state(self):
        owner = self.owner
        if not hasattr(owner, 'prompt_template_states'):
            owner.prompt_template_states = {}
        key = f'{owner.project_type}:{getattr(owner, "_active_render_group", 0)}'
        return owner.prompt_template_states.setdefault(key, {})

    def segments(self):
        owner = self.owner
        if hasattr(owner, 'render_groups'):
            return list(owner.render_groups().get(getattr(owner, '_active_render_group', 0), []))
        return list(owner.segments)

    def subjects(self):
        from .prompt_references import subjects
        return subjects(self.segments(), self.owner.active_reference_images(), self.state())

    def refresh(self, *, refinement_baseline=None):
        owner = self.owner
        if self.updating or owner._loading:
            return
        links_active = self.editor.highlight_reference_links()
        if links_active != self.reference_links_active:
            from .spellcheck import refresh_spellcheck
            self.reference_tip.dismiss()
            self.reference_card.dismiss()
            self.reference_links_active = links_active
            for editor in (self.editor, owner.segment_prompt, owner.intent_segment_prompt):
                refresh_spellcheck(editor)
        if not owner.unified_workspace or owner.prompt_only_workspace or owner.workspace_engine == 'shot_sequence':
            self.finish_reviews()
            self.reveal_timer.stop()
            return
        self.updating = True
        try:
            state = self.state(); segments = self.segments(); subjects = self.subjects(); layout = layout_for(owner.workspace_definition)
            state.setdefault('prompts', {}); state.setdefault('sources', {}); state.setdefault('subjects', {}); state.setdefault('fields', {})
            state.setdefault('subject_sources', {})
            source_text = owner.unified_prompt.toPlainText() if owner.unified_workspace else state.get('last_render', '')
            if state.pop('migration_source_pending', False):
                state['last_render'] = source_text
            initial = 'global' not in state
            if initial or (source_text and source_text != state.get('last_render', '')):
                parsed = parse_rendered(source_text, layout, segments, subjects) if source_text else None
                if source_text and parsed is None:
                    from .prompt_migration import structured_fallback
                    parsed = structured_fallback(source_text, owner.workspace_definition, segments, subjects)
                    if parsed is not None:
                        state['original_draft'] = source_text
            if initial:
                legacy = source_text
                if parsed is not None:
                    global_text = parsed.get('global', '')
                    prompts = {s.id: parsed.get(s.id, s.prompt) for s in segments}
                    state['fields'].update({key.removeprefix('field:'): value for key, value in parsed.items() if key.startswith('field:')})
                    state['subjects'].update({s['id']: parsed[s['id']] for s in subjects if s['id'] in parsed})
                else:
                    global_text, prompts = split_legacy(legacy, segments) if legacy else ('', {})
                state.update({'global': global_text, 'prompts': prompts})
                if legacy:
                    state['original_draft'] = legacy
                state['sources'] = {s.id: s.prompt for s in segments}
            elif source_text and source_text != state.get('last_render', ''):
                if parsed is not None:
                    state['global'] = parsed.get('global', state.get('global', ''))
                    state['fields'].update({key.removeprefix('field:'): value for key, value in parsed.items() if key.startswith('field:')})
                    state['subjects'].update({s['id']: parsed[s['id']] for s in subjects if s['id'] in parsed})
                    state['prompts'].update({s.id: parsed[s.id] for s in segments if s.id in parsed})
                else:
                    # Older free-form responses remain available as an editable part.
                    state['global'], prompts = split_legacy(source_text, segments)
                    state['prompts'].update(prompts)
                    state['original_draft'] = source_text
            if refinement_baseline is not None:
                for segment in segments:
                    previous = refinement_baseline.get(segment.id)
                    revised = state['prompts'].get(segment.id)
                    if previous is not None and revised is not None and revised != previous:
                        segment.prompt = revised
                        state['sources'][segment.id] = revised
            for segment in segments:
                if state['sources'].get(segment.id) != segment.prompt:
                    state['prompts'][segment.id] = segment.prompt
                state['sources'][segment.id] = segment.prompt
                state['prompts'].setdefault(segment.id, segment.prompt)
            global_source = dict(production=owner.global_prompt.toPlainText(), intent=owner.intent.toPlainText())
            # Global is instruction input. Summary/scene prose is independent
            # model output, and must not be overwritten with raw edit requests.
            state['global_source'] = global_source
            for subject in subjects:
                state['subject_sources'][subject['id']] = subject['prompt']
                state['subjects'].setdefault(subject['id'], subject['prompt'])
                subject['prompt'] = state['subjects'][subject['id']]
            from .prompt_references import reference_roster
            roster = reference_roster(subjects)
            previous_roster = state.get('reference_inventory')
            if state.pop('_reference_inventory_restored', False):previous_roster = None
            if previous_roster is not None and previous_roster != roster:
                changes = state.setdefault('reference_changes', [])
                old = {item['id']: item for item in previous_roster}; new = {item['id']: item for item in roster}
                changed = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
                before = [item for item in previous_roster if item['id'] in changed]
                after = [item for item in roster if item['id'] in changed]
                if (changes and before and after and changes[-1]['after'] == before
                        and {item['id'] for item in changes[-1]['before']} == {item['id'] for item in after}):
                    changes[-1]['after'] = after
                else:changes.append(dict(before=before, after=after))
                state['reference_changes'] = changes[-64:]
                state['references_need_reassessment'] = True
                if any(key.startswith(('reference:', 'subject:timeline:')) for key in changed):
                    state.setdefault('draft_reference_rows', copy.deepcopy(previous_roster))
                # Imported slots are flagged by their setter. Detect newly added
                # or replaced timeline media here, without reacting to prompt edits.
                timeline_ids = [item['id'] for item in roster if item.get('id', '').startswith('subject:timeline:')
                    and (item['id'] not in old or any(old[item['id']].get(key) != item.get(key)
                         for key in ('source_path', 'source_name', 'media_kind', 'role')))]
                if timeline_ids:self.mark_definitions_changed(timeline_ids)
            state['reference_inventory'] = copy.deepcopy(roster)
            # Keep the visible document on its authored inventory until Reassess succeeds.
            if 'draft_reference_rows' in state:
                custom = {item['id']: item for item in subjects if not item.get('label')}
                draft = []
                for item in state['draft_reference_rows']:
                    if item.get('label') or item['id'].startswith('subject:legacy:'):
                        custom.pop(item['id'], None)
                        draft.append(dict(item, prompt=state['subjects'].get(item['id'], item['prompt'])))
                    elif item['id'] in custom:
                        draft.append(custom.pop(item['id']))
                subjects = draft + list(custom.values())
            records = [{**s.to_dict(), 'prompt': state['prompts'][s.id]} for s in segments]
            text = render(layout, state['global'], records, subjects, state['fields'])
            state['last_render'] = text
            if owner.unified_prompt.toPlainText() != text:
                owner.unified_prompt.setPlainText(text)
            if owner.unified_workspace:
                owner.minimax_prompt_text = text
            spans = self.with_examples(document_parts(layout, state['global'], records, subjects, state['fields']))
            specs = []; prefix = ''
            for span in spans:
                if span['kind'] == 'literal':
                    prefix += span['text']
                else:
                    specs.append({**span, 'heading': prefix}); prefix = ''
            structure = (owner.current_project_id, owner.project_type, layout,
                         getattr(owner, '_active_render_group', 0), tuple(part['key'] for part in specs))
            if self.review.editor is not None:
                if structure != self.signature or self.review.source_document.toPlainText() != text:
                    self.finish_reviews()
            self.specs = {spec['key']: spec for spec in specs}
            self.document_spans = spans
            if self.review.editor is None:
                self.editor.set_parts(spans)
                if structure != self.signature:
                    self.editor.document().clearUndoRedoStacks()
            self.signature = structure
            self.rows = {key: self.rows.get(key, [SectionText(self, key), *self.time_fields]) for key in self.specs}
            self.reviews = {row[0]: self.review for row in self.rows.values()}
            self.add.setEnabled(not owner.ai_busy)
            if self.review.editor is None:
                self.editor.setReadOnly(owner.ai_busy)
            selected = owner.current_segment()
            selected_id = selected.id if selected else None
            if selected_id != self.selected_id or self.reveal_pending:
                if selected_id in self.rows:
                    self.active_key = selected_id
                    self.reveal_timer.start()
            self.reveal_pending = False
            self.selected_id = selected_id
            if self.active_key not in self.specs:
                self.active_key = next(iter(self.specs), None)
            self.update_section_controls()
            if self.review.editor is None:
                self.editor.select_section(self.active_key)
                self.restore_pending_review(state)
        finally:
            self.updating = False
        self.update_reference_flag()

    @property
    def definition_running(self):
        return self.definition_job is not None

    def definition_context(self):
        owner = self.owner
        return (owner.workspace_revision, owner.current_project_id, owner.project_type, getattr(owner, '_active_render_group', 0))

    def update_reference_flag(self):
        surface = getattr(self.owner, 'prompt_surface', None)
        if surface is not None:surface.update_reference_flag()

    def mark_definitions_changed(self, identities):
        state = self.state(); pending = state.setdefault('pending_reference_definitions', [])
        for key in identities:
            state.get('suggested_definitions', {}).pop(key, None)
        pending[:] = list(dict.fromkeys([*pending, *identities]))
        state['references_need_reassessment'] = True
        state.pop('reference_definition_error', None)
        self.update_reference_flag()

    def definition_finished(self, updates):
        owner = self.owner
        job, self.definition_job = self.definition_job, None
        if job is None:
            return
        cancelled = job['cancel'].is_set()
        owner.task_activity.finish(job['activity'], "Cancelled" if cancelled else "Complete")
        if owner.render_queue.closing:
            return
        self.update_reference_flag()
        if cancelled or owner._loading or owner.ai_busy or job['snapshot'] != self.reassessment_snapshot():
            self.status.setText('Draft or references changed. Choose Reassess to use the latest edits.')
            return
        self.apply_reference_edits(job['snapshot'][3], updates)

    def reassessment_snapshot(self):
        return copy.deepcopy((self.definition_context(), self.owner.active_reference_images(),
                              [s.to_dict() for s in self.segments()], self.reassessment_document(),
                              self.state().get('subjects', {})))

    def definition_failed(self, message):
        job, self.definition_job = self.definition_job, None
        if job is None:
            return
        cancelled = job['cancel'].is_set()
        self.owner.task_activity.finish(job.get('activity'), "Cancelled" if cancelled else "Failed")
        if not cancelled and job['snapshot'] == self.reassessment_snapshot():
            self.state()['reference_definition_error'] = str(message)
        self.update_reference_flag()

    def cancel_definition_generation(self):
        if self.definition_job is not None:
            self.definition_job['cancel'].set()

    def clear_document(self):
        owner = self.owner
        if owner.ai_busy or owner.linked_group():
            return
        context = self.edit_context()
        if QMessageBox.question(self, 'Clear Unified Prompt',
                'Clear the text in every Unified section for this group? '
                'Global and Segment drafts, timing and media will be kept.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        if context != self.edit_context() or owner.ai_busy or owner.linked_group():
            return
        if owner.prompt_only_workspace:
            owner.unified_prompt.selectAll()
            owner.unified_prompt.insertPlainText('')
            return
        self.flush_sync()
        self.finish_reviews()
        self.cancel_definition_generation()
        state = self.state()
        # Keep the source snapshots so refresh won't repopulate cleared fields.
        state['global'] = ''
        for name in ('prompts', 'fields', 'subjects'):
            state[name] = dict.fromkeys(state.get(name, {}), '')
        for key in ('pending_changes', 'pending_unified_section', 'pending_reference_definitions', 'reference_definition_error', 'suggested_definitions'):
            state.pop(key, None)
        state['last_render'] = owner.unified_prompt.toPlainText()
        owner.minimax_prompt_cache_key = ''
        self.refresh()
        owner.mark_dirty(prompt_edit=True)
        self.editor.setFocus()

    def request_reveal(self):
        self.reveal_pending = True
        self.schedule()
        self.reveal_selected()
        self.reveal_timer.start()

    def reveal_selected(self):
        segment = self.owner.current_segment()
        if segment is not None and segment.id in self.rows:
            self.active_key = segment.id
            self.editor.select_section(segment.id, reveal=True)
            self.update_section_controls()

    def reveal_clicked_section(self):
        if self.updating or self.owner._loading or self.review.editor is not None:
            return
        section = self.editor.section_for_cursor()
        if not section:
            return
        self.reveal_pending = False
        self.reveal_timer.stop()
        self.cursor_section_changed()
        key = section['key']
        self.editor.scroll_to_section(section, self.specs.get(key, {}).get('heading', ''))
        view = self.owner.timeline
        selected = self.owner.current_segment()
        if selected is not None and selected.id == key and view.currentItem() is not None:
            offset = view.visualItemRect(view.currentItem()).center().x() - view.viewport().rect().center().x()
            view.animate_to(view.horizontalScrollBar().value() + offset, 180)

    def cursor_section_changed(self):
        if self.updating or self.review.editor is not None:
            return
        section = self.editor.section_for_cursor()
        if section and self.active_key != section['key']:
            self.active_key = section['key']
            self.update_section_controls()
            self.editor.select_section(self.active_key)
        if not section or self.owner._loading or self.owner.ai_busy or self.reveal_pending:
            return
        key = section['key']
        if key not in self.state().get('prompts', {}):
            return
        view = self.owner.timeline
        if key == self.selected_id and view.currentItem() is not None:
            self.reveal_timer.stop()
            if not view.visualItemRect(view.currentItem()).intersects(view.viewport().rect()):
                view.scrollToItem(view.currentItem())
            return
        row = next((i for i, item in enumerate(self.owner.segments) if item.id == key), -1)
        if row < 0 or row >= view.count():
            return
        # A caret-driven selection must not seek back to the section's first word.
        self.reveal_timer.stop()
        self.selected_id = key
        view._cancel_smooth_scroll()
        view.setCurrentRow(row)
        view.scrollToItem(view.item(row))

    def update_section_controls(self):
        self.section_actions.schedule()
        spec = self.specs.get(self.active_key, {})
        title = ((spec.get('record') or {}).get('name') or spec.get('heading', '').strip()
                 or spec.get('name', 'Unified prompt').replace('_', ' ').title())
        self.section_label.setText(title)
        self.section_label.setToolTip(title)
        segment = next((s for s in self.segments() if s.id == self.active_key), None)
        timed = segment is not None and spec.get('timed', False)
        start = 0
        if segment:
            start = sum(s.duration for s in self.segments()[:self.segments().index(segment)])
        busy = self.owner.ai_busy or self.review.editor is not None
        for field, value in zip(self.time_fields, (stamp(start), stamp(start + (segment.duration if segment else 0)))):
            field.setVisible(timed)
            field.setReadOnly(busy)
            if not field.hasFocus(): field.setText(value)
        removable = bool(segment or str(self.active_key).startswith(('reference:', 'subject:')))
        self.remove.setVisible(removable); self.remove.setEnabled(not busy)

    def with_examples(self, spans):
        return [{**span, 'example': section_example(span, self.owner.workspace_engine)}
                if span['kind'] == 'field' else span for span in spans]

    def restore_pending_review(self, state):
        proposals = state.get('pending_changes', {})
        if not proposals or self.owner.ai_busy:
            return
        parts = []
        for span in self.document_spans:
            key = span.get('key')
            changes = unpack_parts(proposals.get(key, []))
            if changes and reviewed_text(changes, staged=True) == span['text']:
                for part in changes:
                    part.section_key = key
                parts.extend(changes)
            else:
                parts.append(ParagraphChange(span['text'], span['text'], 'equal'))
        pending_review(self.review, self.editor, parts)

    def save_pending_decisions(self, editor, parts):
        state = self.state()
        proposals = state.get('pending_changes', {})
        for key in tuple(proposals):
            field = [part for part in parts if part.section_key == key]
            if not field:
                continue
            value = reviewed_text(field, staged=True)
            if any(part.decision == 'pending' for part in field):
                proposals[key] = [asdict(part) for part in field]
            else:
                proposals.pop(key)
            if state.get('pending_unified_section') == key:
                # Keep separate segment drafts and their source snapshots intact.
                if key == 'global':
                    state['global'] = value
                elif key.startswith('field:'):
                    state['fields'][key[6:]] = value
                elif key.startswith(('reference:', 'subject:')):
                    state['subjects'][key] = value
                else:
                    state['prompts'][key] = value
                if key not in proposals:
                    state.pop('pending_unified_section', None)
            else:
                self.edit(key, value)
        if not proposals:
            direction = state.pop('pending_change_direction', None)
            if direction is not None and any(part.decision == 'approved' for part in parts):
                state['applied_direction_sources'] = direction
        state['last_render'] = self.editor._text
        with QSignalBlocker(self.owner.unified_prompt):
            self.owner.unified_prompt.setPlainText(self.editor._text)
        self.owner.minimax_prompt_text = self.editor._text
        self.owner.mark_dirty()
        self.schedule()

    def review_snapshot(self):
        return PromptSnapshot({key: self.editor.field_text(key) for key in self.specs}, self.review_context())

    def review_context(self):
        return (self.owner.workspace_revision, self.owner.current_project_id, self.owner.project_type,
                getattr(self.owner, '_active_render_group', 0), tuple(self.specs))

    def review_refinement(self, before):
        if isinstance(before, PromptSnapshot) and before.context != self.review_context():
            return
        self.finish_reviews()
        parts = []
        for span in self.document_spans:
            if span['kind'] == 'literal':
                parts.append(ParagraphChange(span['text'], span['text'], 'equal'))
            else:
                changes=paragraph_changes(before.get(span['key'], span['text']), span['text'])
                for part in changes:part.section_key=span['key']
                parts.extend(changes)
        old = ''.join(p.old for p in parts)
        self.review.begin(self.editor, old, self.editor.toPlainText(), changes=parts)
        self.update_section_controls()

    def approve_section(self,key):
        if self.review.editor is None:return
        for part in self.review.parts:
            if part.section_key==key and part.decision=='pending':part.decision='approved'
        self.review.apply_decisions()
        if self.review.pending_count:self.review._refresh()
        else:self.review.finish(plain=True)
        self.update_section_controls()

    def finish_reviews(self):
        self.review.finish()

    def document_edited(self):
        if self.updating or (self.review.staged and self.review._applying):
            return
        if self.review._applying:
            parsed = parse_rendered(self.editor.toPlainText(), layout_for(self.owner.workspace_definition), self.segments(), self.subjects())
            if parsed is None:
                return
            values = parsed
        elif self.review.editor is not None:
            return
        else:
            key = self.editor.changed_key
            if key is None:
                return
            values = {key: self.editor.field_text(key)}
        changed = False
        for key, value in values.items():
            if key not in self.specs:
                continue
            state = self.state()
            previous = (state.get('global', '') if key == 'global' else
                        state.get('fields', {}).get(key.removeprefix('field:'), '') if key.startswith('field:') else
                        state.get('subjects', {}).get(key, '') if key.startswith(('reference:', 'subject:')) else
                        state.get('prompts', {}).get(key, ''))
            if value != previous:
                self.defer_sync(self.editor)
                self.edit(key, value)
                changed = True
        if changed and self.review._applying:
            # Reindex the authoritative document before its diff projection returns.
            state = self.state()
            records = [{**s.to_dict(), 'prompt': state['prompts'].get(s.id, s.prompt)} for s in self.segments()]
            spans = document_parts(layout_for(self.owner.workspace_definition), state.get('global', ''), records, self.subjects(), state.get('fields', {}))
            spans = self.with_examples(spans)
            self.editor.set_parts(spans)
            self.document_spans = spans
        if changed:
            text = self.editor._text
            if self.pending_editor is self.editor:
                self.owner.minimax_prompt_text = text
                return
            self.state()['last_render'] = text
            with QSignalBlocker(self.owner.unified_prompt):
                self.owner.unified_prompt.setPlainText(text)
            self.owner.minimax_prompt_text = text

    def show_hovered_reference(self):
        from PySide6.QtGui import QCursor
        editor = self.hover_editor
        viewport = editor.viewport()
        point = viewport.mapFromGlobal(QCursor.pos())
        if editor.isVisible() and viewport.rect().contains(point):
            self.show_subject_tip(editor, point)

    def show_subject_tip(self, editor, point):
        from .subject_tooltips import LINK, SPEAKER, link_at, linked_definition, linked_image_slots, subject_tip
        if not self.owner.workspace_engine.startswith('minimax_'):
            return False
        for card in (self.reference_card, self.reference_tip):
            if card.isVisible() and card.editor is editor and card.anchor.contains(editor.viewport().mapToGlobal(point)):
                return True
        cursor = editor.cursorForPosition(point)
        rect = editor.cursorRect(cursor)
        if abs(rect.top() - point.y()) > editor.fontMetrics().height():
            return False
        block = cursor.block()
        offset = cursor.position() - block.position()
        context = self.owner.minimax_prompt_text + '\n' + block.text()
        offset_chars = len(passage(block.text(), 0, offset))
        key = link_at(block.text(), offset_chars)
        if key is None and offset_chars and rect.left() > point.x():
            key = link_at(block.text(), offset_chars - 1)
            if key:
                offset_chars -= 1
        if key is None and editor is not self.editor:
            return False
        references = self.owner.active_reference_images()
        segments = self.segments()
        subject = linked_definition(key, self.specs, self.state(), segments, references, context=context)
        if subject is None and key is None and editor is self.editor and self.review.editor is None:
            field = self.editor.section_at(cursor.position())
            spec = self.specs.get(field['key']) if field else None
            if spec and spec['scope'] == 'subjects':
                subject = (spec['record'] or {}, self.editor.field_text(spec['key']))
        if subject is None:
            return False
        thumbnails = {index: slot.preview.pixmap()
                      for index, slot in enumerate(self.owner.minimax_panel.reference_targets)
                      if index < len(references) and references[index]
                      and slot.value == references[index]}
        anchor = rect.adjusted(-4, 0, 4, 0)
        for match in LINK.finditer(block.text()):
            if match.start() <= offset_chars < match.end():
                for boundary in match.span():
                    cursor.setPosition(block.position() + length(block.text()[:boundary]))
                    edge = editor.cursorRect(cursor)
                    if edge.top() == rect.top():
                        anchor = anchor.united(edge)
                break
        anchor.translate(editor.viewport().mapToGlobal(anchor.topLeft()) - anchor.topLeft())
        record, definition = subject
        if key is None or record.get('definition_only'):
            self.reference_card.dismiss()
            self.reference_tip.show_for(editor, anchor, subject_tip(*subject, segments, references, thumbnails))
            return True
        self.reference_tip.dismiss()
        kind = key[0]
        if kind == 'picture':
            self.reference_card.show_picture(editor, anchor, record, segments, references)
        elif kind in {'video', 'audio', 'vocal'} and (record.get('path') or kind == 'video'):
            self.reference_card.show_media(editor, anchor, 'vocal' if kind == 'audio' else kind,
                                           record, definition, segments, thumbnails.get(record.get('reference_slot')))
        else:
            if kind == 'subject':
                speakers = {pair[2] for pair in SPEAKER.finditer(context) if int(pair[1]) == key[1]}
                if len(speakers) == 1:
                    record = {**record, 'display_name': f'Subject {key[1]} (S{next(iter(speakers))})'}
            edit_key = record.get('edit_key')
            def edit():
                self.owner.unified_prompt_dock.show()
                self.owner.unified_prompt_dock.raise_()
                self.editor.select_section(edit_key, reveal=True)
                field = next((span for span in self.editor.ranges if span['key'] == edit_key), None)
                if field:
                    cursor = self.editor.textCursor()
                    cursor.setPosition(self.editor.view_position(field['start']))
                    self.editor.setTextCursor(cursor)
                self.editor.setFocus()
            image = next((thumbnails[index] for index in linked_image_slots(definition, segments, references)
                          if index in thumbnails and not thumbnails[index].isNull()), None)
            self.reference_card.show_definition(editor, anchor, 'subject' if kind == 'subject' else 'vocal',
                                                record, definition, image, edit if edit_key else None)
        return True

    def eventFilter(self, watched, event):
        from PySide6.QtCore import QEvent
        from .effects_library import MIME as EFFECT_MIME
        if event.type() == QEvent.Type.FocusOut and watched is self.pending_editor:
            self.flush_sync()
        if event.type() == QEvent.Type.MouseMove and not event.buttons():
            for editor in (self.editor, self.owner.segment_prompt, self.owner.intent_segment_prompt):
                if watched is editor.viewport():
                    self.hover_editor = editor
                    self.hover_timer.start()
                    break
        if event.type() == QEvent.Type.ToolTip:
            for editor in (self.editor, self.owner.segment_prompt, self.owner.intent_segment_prompt):
                if watched is editor.viewport():
                    if self.show_subject_tip(editor, event.pos()):
                        return True
                    self.reference_tip.dismiss()
                    self.reference_card.dismiss()
                    break
        if watched is self.editor.viewport() and event.type() in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop) and event.mimeData().hasFormat(EFFECT_MIME):
            section = self.editor.section_at(self.editor.cursorForPosition(event.position().toPoint()).position())
            if section is None or self.owner.ai_busy:
                event.ignore(); return True
            self.active_key = section['key']; self.update_section_controls()
            target = 'segment' if any(s.id == self.active_key for s in self.segments()) else 'unified'
            self.owner._effect_drop_targets[self.editor.viewport()] = target
            self.owner._effect_part_segments = getattr(self.owner, '_effect_part_segments', {})
            if target == 'segment':self.owner._effect_part_segments[self.editor.viewport()] = self.active_key
            else:self.owner._effect_part_segments.pop(self.editor.viewport(), None)
            return self.owner.eventFilter(watched, event)
        return super().eventFilter(watched, event)

    def sync_segment_edit(self, segment, editor):
        self.defer_sync(editor)
        if self.pending_editor is editor:
            return
        state = self.state()
        if 'global' not in state:
            self.refresh()
        state.setdefault('prompts', {})[segment.id] = segment.prompt
        state.setdefault('sources', {})[segment.id] = segment.prompt
        if segment.id in self.rows:
            self.refresh()
        self.schedule()

    def edit(self, key, text=None):
        if self.updating or self.owner.ai_busy:
            return
        state = self.state()
        if text is None: text = self.editor.field_text(key)
        if not self.review.staged or self.review.editor is None:
            state.get('pending_changes', {}).pop(key, None)
            if state.get('pending_unified_section') == key:
                state.pop('pending_unified_section', None)
        if key == 'global':
            state['global'] = text
        elif key.startswith('field:'):
            state['fields'][key.removeprefix('field:')] = text
        elif key.startswith(('reference:', 'subject:')):
            state['subjects'][key] = text
            state.get('suggested_definitions', {}).pop(key, None)
            pending = state.get('pending_reference_definitions', [])
            if key in pending:pending.remove(key)
            if not pending:state.pop('reference_definition_error', None)
        else:
            state['prompts'][key] = text
            segment = next((s for s in self.owner.segments if s.id == key), None)
            if segment:
                segment.prompt = text; state['sources'][key] = text
                if self.pending_editor is not self.editor:
                    if self.owner.current_segment() is segment:
                        self.owner.refresh_segment_prompt_box(self.owner.timeline.currentRow())
                    self.owner.refresh_text_segment_preview(segment)
                else:
                    self.preview_segments[key] = segment
        self.owner.mark_dirty(prompt_edit=True)
        self.schedule()

    def edit_time(self, sid, end):
        if self.updating or self.owner.ai_busy:
            return
        owner = self.owner; index = next((i for i, s in enumerate(owner.segments) if s.id == sid), -1)
        if index < 0:
            return
        segment = owner.segments[index]; row = self.rows[sid]
        try:
            value = seconds(row[2 if end else 1].text())
            start = sum(s.duration for s in self.segments()[:self.segments().index(segment)])
            if end:
                duration = value - start
                if duration < .01 or duration > owner.available_segment_duration(segment) + .000001:
                    raise ValueError('The end must follow the start and fit the sequence limit.')
                segment.duration = duration
            else:
                group_segments = self.segments(); local_index = group_segments.index(segment)
                if not local_index:
                    if value != 0:
                        raise ValueError('The first timeline section starts at zero.')
                    return
                previous = group_segments[local_index - 1]
                delta = value - start
                if previous.duration + delta < .01 or segment.duration - delta < .01:
                    raise ValueError('Keep at least 0.01 seconds in both neighboring sections.')
                previous.duration += delta; segment.duration -= delta
            self.status.clear(); owner.refresh_timeline(index); owner.mark_dirty(); self.schedule()
        except ValueError as error:
            self.status.setText(str(error))

    def add_segment(self):
        owner = self.owner
        if owner.ai_busy:
            return
        from .timing_limits import shot_limit
        maximum_shots = shot_limit(owner.workspace_definition)
        if maximum_shots and len(self.segments()) >= maximum_shots:
            self.status.setText('This workspace has reached its section limit.'); return
        remaining = (owner.maximum_sequence_duration - sum(s.duration for s in self.segments())
                     if owner.maximum_sequence_duration is not None else 5)
        if remaining < .01:
            self.status.setText('Increase the workspace duration limit before adding a section.'); return
        owner.segments.append(Segment(name=f'Section {len(owner.segments) + 1}', media_path='', preview_path='',
                                      kind='text', role='text', duration=min(5, remaining), render_group=owner._active_render_group))
        owner.refresh_timeline(len(owner.segments) - 1); owner.mark_dirty(); self.schedule()

    def add_subject(self):
        if self.owner.ai_busy:return
        state = self.state(); records = state.setdefault('custom_subjects', [])
        records.append(dict(id='subject:' + uuid4().hex, name=f'Subject {len(records) + 1}', prompt='', role='identity'))
        self.owner.mark_dirty(); self.schedule()

    def add_reference(self, kind):
        if self.owner.ai_busy:return
        owner = self.owner
        limit = owner.workspace_definition.get('references', {}).get('untimed_slots', 0)
        slot = next((i for i, item in enumerate(owner.minimax_reference_images[:limit]) if not item), None)
        if slot is None:
            self.status.setText('No reference slots available in this workspace. Remove a reference or choose a reference workspace.')
            return
        from .file_dialogs import choose_document_open
        filters = dict(image='Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)',
                       video='Videos (*.mp4 *.webm *.mov *.mkv)', audio='Audio (*.wav *.mp3 *.flac *.ogg *.m4a *.aac *.opus)')
        path = choose_document_open(self, 'Add ' + kind + ' reference', '', filters[kind])
        if path:
            owner.show_reference_images()
            owner.minimax_panel.reference_targets[slot].load_path(path)

    def remove_part(self, key):
        if self.owner.ai_busy:return
        owner = self.owner; state = self.state()
        subject = next((item for item in self.subjects() if item['id'] == key), None)
        if subject:
            slot = subject.get('reference_slot')
            if slot is not None:
                # Clear the source reference as well as all its paired definitions.
                related = [item['id'] for item in self.subjects() if item.get('reference_slot') == slot]
                owner.set_minimax_reference_image(slot, None)
            else:
                related = [key]
                if subject.get('timeline_id'):
                    state.setdefault('excluded_subjects', []).append(key)
            state['custom_subjects'] = [item for item in state.get('custom_subjects', []) if item['id'] not in related]
            for field in ('subjects', 'subject_sources'):
                for identity in related:state.get(field, {}).pop(identity, None)
        else:
            owner.delete_by_id(key)
            for field in ('prompts', 'sources'):state.get(field, {}).pop(key, None)
        owner.mark_dirty(); self.refresh()

    def reassessment_document(self):
        state = self.state()
        document = {'global': state.get('global', '')}
        document.update({'field:' + key: value for key, value in state.get('fields', {}).items()})
        document.update({s.id: state.get('prompts', {}).get(s.id, s.prompt) for s in self.segments()})
        document.update({item['id']: state.get('subjects', {}).get(item['id'], item['prompt']) for item in self.subjects()})
        document['source:global'] = self.owner.global_prompt.toPlainText()
        document['source:intent'] = self.owner.intent.toPlainText()
        for segment in self.segments():
            for field in ('prompt', 'image_prompt', 'artwork_prompt'):
                document[f'timeline:{segment.id}:{field}'] = getattr(segment, field)
        for slot, reference in enumerate(self.owner.active_reference_images()):
            if reference:
                for field in ('notes', 'description', 'audio_description'):
                    if field in reference:document[f'media:{slot}:{field}'] = reference[field]
        return document

    def reassess_references(self):
        owner = self.owner
        if (owner.ai_busy or self.definition_running or owner._loading or owner.render_queue.closing
                or not owner.unified_workspace or owner.prompt_only_workspace):
            return
        self.refresh()
        credentials = owner.ai_credentials()
        if not credentials:
            return
        # This button is the only entry point for pending definitions. Restoring
        # a project or refreshing the editor only restores the flag.
        state = self.state()
        state.pop('reference_definition_error', None)
        current = {item['id']: item for item in self.subjects()}
        pending = state.setdefault('pending_reference_definitions', [])
        pending[:] = [key for key in pending if key in current]
        from .prompt_references import review_changed_references
        from .ui import BackgroundWorker
        snapshot = self.reassessment_snapshot()
        document = snapshot[3]
        subjects = [dict(item, prompt=document[item['id']]) for item in current.values()]
        prompts = owner.workspace_definition.get('generation_prompts', {})
        instructions = {name: prompts.get(name, '') for name in ('reference_definitions', 'reference_reassessment')}
        cancel = threading.Event()
        args = (copy.deepcopy(self.segments()), snapshot[1], subjects, tuple(pending), document,
                copy.deepcopy(state.get('reference_changes', [])), instructions, *credentials,
                owner.settings.value('api_timeout', 400, int), cancel)
        worker = BackgroundWorker(review_changed_references, args, cancel)
        activity = owner.task_activity.begin("Writing", "Reassess references")
        self.definition_job = dict(worker=worker, snapshot=snapshot, cancel=cancel, activity=activity)
        worker.signals.finished.connect(self.definition_finished)
        worker.signals.failed.connect(self.definition_failed)
        self.update_reference_flag()
        self.reference_pool.start(worker)

    def apply_reference_edits(self, document, updates):
        owner = self.owner
        state = self.state()
        updates = {key: text for key, text in updates.items() if text != document[key]}
        state['reference_reassessment_backup'] = {key: document[key] for key in updates}
        timeline_changed = references_changed = False
        for key, text in updates.items():
            if key == 'global':state['global'] = text
            elif key.startswith('field:'):state['fields'][key.removeprefix('field:')] = text
            elif key.startswith('timeline:'):
                sid, field = key.removeprefix('timeline:').rsplit(':', 1)
                segment = next(item for item in self.segments() if item.id == sid)
                setattr(segment, field, text); timeline_changed = True
                if field == 'prompt':state['sources'][sid] = text
            elif key.startswith('media:'):
                _, slot, field = key.split(':', 2)
                owner.minimax_reference_images[int(slot)][field] = text; references_changed = True
            elif key in ('source:global', 'source:intent'):
                editor = owner.global_prompt if key == 'source:global' else owner.intent
                blocked = editor.blockSignals(True)
                try:editor.setPlainText(text)
                finally:editor.blockSignals(blocked)
            elif key.startswith(('reference:', 'subject:')):state['subjects'][key] = text
            else:state['prompts'][key] = text
        # All surfaces were reassessed together; source synchronization must
        # not replace the independently returned Unified passages afterward.
        state['global_source'] = dict(production=owner.global_prompt.toPlainText(), intent=owner.intent.toPlainText())
        for subject in self.subjects():state['subject_sources'][subject['id']] = subject['prompt']
        if timeline_changed:
            owner.refresh_segment_prompt_box(owner.timeline.currentRow())
            owner.refresh_text_segment_previews()
        if references_changed:owner.minimax_panel.refresh_references()
        state.pop('pending_reference_definitions', None)
        state.pop('draft_reference_rows', None)
        state.pop('suggested_definitions', None)
        state.pop('reference_inventory', None)
        owner.mark_dirty(); self.refresh()
        state['reference_changes'] = []
        state['references_need_reassessment'] = False
        self.update_reference_flag()
        self.status.setText(f'References reassessed · {len(updates)} fields updated.' if updates else 'References are consistent; prompt unchanged.')
