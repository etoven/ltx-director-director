"""Independent dockable prompt documents, retaining existing AI action routes."""
from .director_controls import DirectorButtonBox
from .menu_strings import MENU_TEXT
from PySide6.QtCore import Qt, QTimer, QEvent, QSize
from PySide6.QtWidgets import (QDockWidget, QWidget, QWidgetAction, QVBoxLayout, QHBoxLayout, QPushButton,
    QStackedWidget, QApplication, QToolButton, QMenu, QFrame, QLabel,
    QDialog, QDialogButtonBox, QPlainTextEdit, QStyle, QTextBrowser)
from .prompt_find import PromptFind
from .panel_design import PromptSurface
from .prompt_writing_guide import guide_html
from .structured_prompt_panel import StructuredPromptPanel
from .responsive_layout import ControlRow, control_size
from .studio_ui import icon


class DockPromptSurface(PromptSurface):
    def __init__(self, owner):
        super().__init__(owner)
        self.scope.hide()
        self.docks = {}; self.actions = {}; self.panel_workspace = None
        self.prompt_rows = {}
        self.find_rows = {}
        self.guide_buttons = {}
        self.guide_window = None
        self.panel_available = {}; self.panel_visibility = {'global': True, 'segment': True, 'unified': True}
        for editor in (owner.intent, owner.intent_segment_prompt, owner.segment_prompt,
                       owner.unified_prompt, owner.global_prompt):
            self.editors.removeWidget(editor); editor.setParent(owner); editor.hide()
        self.structured = StructuredPromptPanel(owner)
        self.refinement_toasts = {}
        self.segment_stack = QStackedWidget()
        self.segment_stack.addWidget(owner.segment_prompt); self.segment_stack.addWidget(owner.intent_segment_prompt)
        self.unified_stack = QStackedWidget()
        self.unified_stack.addWidget(self.structured); self.unified_stack.addWidget(owner.unified_prompt)
        for scope, title, widget in [('global', 'Global Prompt', owner.intent),
                                      ('segment', 'Segment Prompt', self.segment_stack),
                                      ('unified', 'Unified Prompt', self.unified_stack)]:
            dock = QDockWidget(title, owner); dock.setObjectName(scope + 'PromptDock')
            dock.setMinimumWidth(250); dock.setProperty('adobePanel', True)
            panel = QWidget(); layout = QVBoxLayout(panel); layout.setContentsMargins(7, 5, 7, 5)
            bar = QHBoxLayout(); bar.addStretch()
            guide = QToolButton(panel)
            guide.setIcon(guide.style().standardIcon(QStyle.StandardPixmap.SP_DialogHelpButton))
            guide.setToolTip(f'{scope.title()} Prompt Writing Guide')
            guide.setAccessibleName(guide.toolTip())
            guide.clicked.connect(lambda _, key=scope: self.show_writing_guide(key))
            self.guide_buttons[scope] = guide
            quick = QPushButton('Quick Fix'); quick_menu = QMenu(quick); quick.setMenu(quick_menu)
            quick_menu.aboutToShow.connect(lambda k=scope, m=quick_menu: self.populate_panel_quick(k, m))
            generate = QPushButton('Generate')
            generate.clicked.connect(lambda _, k=scope: self.run_panel(k, False))
            if scope in ('unified', 'segment'):
                refine = QToolButton()
                refine.setText('Refine')
                refine.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
                menu = QMenu(refine)
                menu.addAction(MENU_TEXT['dockpromptsurface_refine_with_intent'], lambda checked=False, k=scope: self.refine_with_intent(k))
                menu.addAction(MENU_TEXT['dockpromptsurface_refine_text_only'], lambda checked=False, k=scope:
                               self.refine_with_intent(k, text_only=True))
                refine.setMenu(menu)
            else:
                refine = QPushButton('Refine')
            for button in (quick, generate, refine):
                button.setObjectName('promptAction')
                if scope != 'segment':
                    bar.addWidget(button)
            refine.clicked.connect(lambda _, k=scope: self.run_panel(k, True))
            copy = QToolButton(); copy.setText('Copy')
            if scope != 'segment':
                bar.addWidget(copy)
            copy.clicked.connect(lambda _, k=scope: QApplication.clipboard().setText(self.panel_text(k)))
            from .boilerplate import insert_button
            models = [('video','Video · H3'), ('writing','Writing · local')]
            if scope == 'segment':
                models.extend([('flux','Images · Flux'), ('pony','Images · Pony')])
            def target(key=scope):
                if key == 'segment':
                    return self.segment_stack.currentWidget()
                if key == 'global':
                    return owner.intent
                return owner.unified_prompt if owner.prompt_only_workspace else self.structured.editor
            snippets = insert_button(owner.settings, target, models, compact=True)
            if scope != 'segment':
                bar.insertWidget(1, snippets)
            self.prompt_rows[scope] = (layout, bar)
            if scope == 'segment':
                layout.addWidget(owner.sequence_options_scroll)
                self.set_segment_toolbar(quick, generate, refine, copy, guide, snippets)
            else:
                if scope == 'unified':
                    self.clear_unified = QToolButton()
                    self.clear_unified.clicked.connect(self.structured.clear_document)
                    bar.addWidget(self.clear_unified)
                    self.unified_tools = (quick, generate, refine, copy, self.clear_unified)
                    for button, name, label in zip(self.unified_tools,
                            ('quick', 'generate', 'refine', 'copy', 'delete'),
                            ('Quick Fix', 'Generate', 'Refine', 'Copy', 'Clear all Unified sections')):
                        button.setToolTip(label)
                        button.setAccessibleName(label)
                        button.setIcon(icon(name, 'toolbar' if name == 'delete' else 'action'))
                        button.setText('')
                bar.addWidget(guide)
                layout.addLayout(bar)
            if scope == 'unified':
                self.reference_flag = QFrame(); self.reference_flag.setObjectName('minimaxMessagePanel')
                self.reference_flag.setProperty('level', 'warning')
                flag_layout = QHBoxLayout(self.reference_flag); flag_layout.setContentsMargins(8, 5, 8, 5)
                self.reference_flag_message = QLabel('References changed. Reassess the prompts to apply them.'); self.reference_flag_message.setWordWrap(True)
                self.reference_flag_message.setMinimumWidth(0)
                self.reference_flag_message.setObjectName('minimaxMessageBanner')
                flag_layout.addWidget(self.reference_flag_message, 1)
                self.reference_flag_button = QPushButton('Reassess')
                self.reference_flag_button.clicked.connect(self.structured.reassess_references)
                flag_layout.addWidget(self.reference_flag_button)
                layout.addWidget(self.reference_flag); self.reference_flag.hide()
            toast = QFrame(); toast.setObjectName('minimaxMessagePanel')
            toast_layout = QHBoxLayout(toast); toast_layout.setContentsMargins(8, 5, 8, 5)
            message = QLabel(); message.setObjectName('minimaxMessageBanner')
            message.setTextFormat(Qt.TextFormat.PlainText); message.setWordWrap(True); message.setMinimumWidth(0)
            retry = QPushButton('Retry')
            retry.clicked.connect(lambda _, button=retry: self.retry_refinement(button))
            toast_layout.addWidget(message, 1); toast_layout.addWidget(retry)
            timer = QTimer(toast); timer.setSingleShot(True); timer.timeout.connect(toast.hide)
            self.refinement_toasts[scope] = toast, message, retry, timer
            layout.addWidget(toast); toast.hide()
            if scope == 'unified':
                layout.addWidget(owner.minimax_panel.message_panel)
            marquee = {'global': owner.director_ai_marquee, 'segment': owner.segment_ai_marquee,
                       'unified': owner.minimax_panel.ai_marquee}[scope]
            layout.addWidget(marquee)
            self.find_rows[scope] = PromptFind(panel, target)
            layout.addWidget(self.find_rows[scope])
            if scope == 'segment':
                editor_row=QHBoxLayout();self.segment_add=QPushButton('+');self.segment_add.setFixedWidth(30)
                self.segment_add.setToolTip('Add a blank timeline entry');self.segment_add.clicked.connect(self.structured.add_segment)
                editor_row.addWidget(self.segment_add,0,Qt.AlignmentFlag.AlignTop);editor_row.addWidget(widget,1);layout.addLayout(editor_row,1)
            else:
                layout.addWidget(widget, 1)
            dock.setWidget(panel); self.docks[scope] = dock
            self.actions[scope] = (quick, generate, refine)
            owner.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
            dock.visibilityChanged.connect(owner.save_window_panel_state)
            dock.topLevelChanged.connect(owner.save_window_panel_state)
        owner.splitDockWidget(self.docks['global'], self.docks['segment'], Qt.Orientation.Horizontal)
        owner.splitDockWidget(self.docks['segment'], self.docks['unified'], Qt.Orientation.Horizontal)
        owner.global_prompt_dock = self.docks['global']; owner.segment_prompt_dock = self.docks['segment']
        owner.unified_prompt_dock = self.docks['unified']
        self.hide()
        for editor in (owner.intent, owner.segment_prompt, owner.intent_segment_prompt, owner.unified_prompt):
            editor.installEventFilter(self)

    def show_writing_guide(self, scope):
        if self.guide_window is None:
            self.guide_window = QDialog(self.owner)
            self.guide_window.resize(460, 430)
            layout = QVBoxLayout(self.guide_window)
            layout.setContentsMargins(24, 24, 24, 24)
            self.guide_text = QTextBrowser(self.guide_window)
            self.guide_text.setAccessibleName('Prompt Writing Guide')
            layout.addWidget(self.guide_text)
            buttons = DirectorButtonBox(QDialogButtonBox.StandardButton.Close)
            buttons.rejected.connect(self.guide_window.close)
            layout.addWidget(buttons)
        self.guide_window.setWindowTitle(f'{scope.title()} Prompt Writing Guide')
        self.guide_text.setHtml(guide_html(scope))
        self.guide_window.show()
        self.guide_window.raise_()
        self.guide_window.activateWindow()

    def set_segment_toolbar(self, quick, generate, refine, copy, guide, snippets):
        owner = self.owner
        self.segment_commands = (quick, generate, refine, copy, snippets)
        self.sequence_widgets = tuple(owner.sequence_controls.itemAt(index).widget()
                                      for index in range(owner.sequence_controls.count()))
        self.segment_widgets = (*self.sequence_widgets, *self.segment_commands, guide)
        for button in self.segment_commands:
            button.setAccessibleName(button.text())
            button.setToolTip(button.text())
            owner.sequence_controls.addWidget(button)
        owner.sequence_controls.addWidget(guide)
        self.segment_more = QToolButton()
        self.segment_more.setObjectName('segmentMoreControls')
        self.segment_more.setIcon(icon('more'))
        self.segment_more.setStyleSheet('QToolButton{padding:0;min-height:0} QToolButton::menu-indicator{image:none;width:0}')
        self.segment_more.setToolTip('More Segment Prompt controls')
        self.segment_more.setAccessibleName('More Segment Prompt controls')
        self.segment_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.segment_overflow = QMenu(self.segment_more)
        self.segment_more.setMenu(self.segment_overflow)
        owner.sequence_controls.addWidget(self.segment_more)
        self.segment_more.hide()
        for widget in (*self.segment_widgets, self.segment_more, *owner.segment_meta.findChildren(QWidget)):
            widget.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
        self.overflow_panel = QWidget()
        self.overflow_controls = ControlRow(self.overflow_panel)
        overflow_action = QWidgetAction(self.segment_overflow)
        overflow_action.setDefaultWidget(self.overflow_panel)
        self.segment_overflow.addAction(overflow_action)
        self.segment_overflow.aboutToShow.connect(self.fit_segment_overflow)
        self.segment_overflow.aboutToHide.connect(lambda: QTimer.singleShot(0, owner.fit_sequence_options))
        self.primary_segment_widgets = (refine, generate, owner.requested_length, owner.segment_meta,
                                        owner.sfx, owner.spoken_dialog, guide)

    def update_metrics(self, scale):
        self.ui_scale = scale
        metric = lambda size: max(1, round(size * scale))
        for layout, bar in self.prompt_rows.values():
            layout.setContentsMargins(metric(7), metric(5), metric(7), metric(5))
            layout.setSpacing(metric(4))
            bar.setSpacing(metric(4))
        for button in self.guide_buttons.values():
            button.setFixedSize(metric(26), metric(26))
            button.setIconSize(QSize(metric(16), metric(16)))
        self.structured.section_actions.set_scale(scale)
        for button in self.unified_tools:
            button.setStyleSheet('padding:0')
            button.setFixedSize(metric(40 if button.menu() else 28), metric(26))
            button.setIconSize(QSize(metric(17), metric(17)))
        self.segment_add.setFixedSize(metric(28), metric(28))
        self.segment_more.setFixedSize(metric(26), metric(26))
        self.segment_more.setIconSize(QSize(metric(16), metric(16)))
        width = max(button.fontMetrics().horizontalAdvance(button.text()) for button in self.segment_commands)
        content_height = metric(26) - 2
        for button in self.segment_commands:
            button.setStyleSheet('QToolButton, QPushButton {'
                                 f'padding:0 {metric(6)}px;border-width:1px;'
                                 f'min-height:{content_height}px;max-height:{content_height}px' + '}')
            button.setFixedSize(width + metric(24), metric(26))
        self.overflow_controls.setSpacing(metric(4))
        self.overflow_controls.setContentsMargins(metric(8), metric(8), metric(8), metric(8))
        QTimer.singleShot(0, self.owner.fit_sequence_options)

    def fit_segment_overflow(self):
        available = self.segment_more.screen().availableGeometry().width() - 16
        width = min(available, round(405 * getattr(self, 'ui_scale', 1)))
        self.overflow_panel.setFixedSize(width, self.overflow_controls.heightForWidth(width))

    def fit_segment_controls(self, width):
        if self.segment_overflow.isVisible() or getattr(self, '_fitting_segment', False):
            return
        self._fitting_segment = True
        try:
            row = self.owner.sequence_controls
            spacing = row.spacing()
            visible = [widget for widget in self.segment_widgets if not widget.isHidden()]
            full_width = sum(control_size(widget).width() + spacing for widget in visible) - spacing
            keep = set(visible)
            if full_width > width:
                keep.clear()
                remaining = width - control_size(self.segment_more).width()
                for widget in dict.fromkeys((*self.primary_segment_widgets, *visible)):
                    if widget.isHidden():
                        continue
                    cost = control_size(widget).width() + spacing
                    if cost <= remaining:
                        keep.add(widget)
                        remaining -= cost
            top = [widget for widget in self.segment_widgets if widget in keep or widget.isHidden()]
            extra = [widget for widget in visible if widget not in keep]
            self.place_segment_controls(row, [*top, self.segment_more])
            self.place_segment_controls(self.overflow_controls, extra)
            self.segment_more.setVisible(bool(extra))
        finally:
            self._fitting_segment = False

    @staticmethod
    def place_segment_controls(layout, widgets):
        current = [layout.itemAt(index).widget() for index in range(layout.count())]
        if current == widgets:
            return
        for widget in current:
            layout.removeWidget(widget)
        for widget in widgets:
            shown = not widget.isHidden()
            layout.addWidget(widget)
            widget.setVisible(shown)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.FocusIn and hasattr(self, 'docks'):
            scope = ('global' if watched is self.owner.intent else
                     'unified' if watched is self.owner.unified_prompt else 'segment')
            self.select(scope)
        return super().eventFilter(watched, event)

    def panel_text(self, scope):
        return (self.owner.intent.toPlainText() if scope == 'global' else
                (self.owner.unified_prompt if self.owner.unified_workspace else self.owner.global_prompt).toPlainText()
                if scope == 'unified' else
                self.segment_stack.currentWidget().toPlainText() if self.owner.current_segment() else '')

    def refine_text_only(self, scope, intent=""):
        from .ai import refine_editor_text
        owner = self.owner
        if owner.ai_busy or owner.linked_group():
            return
        owner.finish_prompt_reviews()
        owner.inline_typing.finish()
        self.select(scope)
        if scope == 'segment':
            segment = owner.current_segment()
            if not segment:
                return
            editor = owner.intent_segment_prompt if owner.unified_workspace else owner.segment_prompt
        else:
            if owner.unified_workspace and not owner.prompt_only_workspace:
                self.structured.flush_sync()
                self.structured.refresh()
            editor = owner.unified_prompt if owner.unified_workspace else owner.global_prompt
        before = editor.toPlainText()
        if not before.strip():
            owner.statusBar().showMessage('Write a prompt before refining text.', 5000)
            return
        if scope == 'segment':
            segment.prompt = before
        elif owner.unified_workspace:
            owner.minimax_editor_changed()
        credentials = owner.ai_credentials()
        if not credentials:
            return

        def finished(result):
            # Structured and segment changes go through the existing proposal review.
            if editor.toPlainText() == before:
                editor.setPlainText(result)
            else:
                owner.statusBar().showMessage('Draft changed. Discarded the earlier refinement.', 6000)
            owner.set_ai_controls_enabled(True)
            self.refresh_editor()

        args = (*credentials, before, owner.settings.value('api_timeout', 400, int), scope, intent)
        owner.start_ai_worker(refine_editor_text, args, 'Refining current text only…', finished,
                              show_main_overlay=False, refinement_scope=scope, refinement_intent=intent,
                              preserve_segment_timing=True)

    def refine_with_intent(self, scope='unified', *, text_only=False, section=None, regenerate=False):
        dialog = QDialog(self.docks[scope])
        verb = 'Regenerate' if regenerate else 'Refine'
        dialog.setWindowTitle('Refine text only' if text_only else verb + ' with intent')
        dialog.resize(480, 260)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 24, 24, 24)
        question = QLabel(f'What would you like to change in {section} only?' if section else
                          f'What would you like to change in the {scope} prompt?')
        question.setTextFormat(Qt.TextFormat.PlainText)
        question.setWordWrap(True)
        layout.addWidget(question)
        if text_only:
            layout.addWidget(QLabel('Only the current draft and instructions will be sent. No media.'))
        editor = QPlainTextEdit()
        editor.setAccessibleName('Refinement instructions')
        editor.setPlaceholderText('Describe the changes you want the model to make…')
        layout.addWidget(editor)
        buttons = DirectorButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        submit = buttons.button(QDialogButtonBox.StandardButton.Ok)
        submit.setText(verb)
        if not text_only:
            submit.setEnabled(False)
            editor.textChanged.connect(lambda: submit.setEnabled(bool(editor.toPlainText().strip())))
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        editor.setFocus()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            intent = editor.toPlainText().strip()
            if section is not None:
                dialog.deleteLater()
                return intent
            if text_only:
                self.refine_text_only(scope, intent)
            else:
                self.run_panel(scope, True, intent)
        dialog.deleteLater()

    def clear_refinement_feedback(self):
        for toast, _, retry, timer in self.refinement_toasts.values():
            timer.stop()
            retry.setProperty('refinementRetry', None)
            toast.hide()
        self.owner.minimax_panel.clear_message()

    def show_refinement_result(self, scope, text, retry_action=None):
        toast, message, retry, timer = self.refinement_toasts[scope]
        timer.stop()
        message.setText(text)
        toast.setProperty('level', 'error' if retry_action else 'success')
        toast.style().unpolish(toast); toast.style().polish(toast)
        retry.setVisible(retry_action is not None)
        retry.setProperty('refinementRetry', retry_action)
        toast.show()
        if retry_action is None:
            timer.start(5000)

    def retry_refinement(self, button):
        action = button.property('refinementRetry')
        if action and not self.owner.ai_busy:
            action()

    def run_panel(self, scope, refine, intent=''):
        self.select(scope)
        if scope == 'segment' and refine and intent:
            self.owner.refine_selected_prompt(intent)
            return
        if scope == 'unified' and refine and self.owner.unified_workspace:
            if intent:
                self.owner.refine_minimax_prompt(intent)
            else:
                self.owner.refine_minimax_prompt()
            return
        if scope == 'unified' and not self.owner.unified_workspace:
            self.run_shared_production(refine)
        else:
            self.run(refine)

    def populate_panel_quick(self, scope, menu):
        self.select(scope)
        if scope == 'global':
            self.quick_menu = menu; self.populate_quick_fixes()
        else:
            self.owner.populate_quick_fix_menu(menu, scope)

    def select(self, scope):
        if scope == 'unified' and not self.owner.unified_workspace:
            return
        index = self.scope.findData(scope)
        if index < 0:
            return
        self.scope.blockSignals(True); self.scope.setCurrentIndex(index); self.scope.blockSignals(False)
        if scope in ('global', 'segment'):
            self.owner.prompt_scope.setCurrentIndex(self.owner.prompt_scope.findData(scope))
        self.refresh_editor()

    def scope_changed(self, *_):
        if hasattr(self, 'docks'):
            self.select(self.scope.currentData())

    def refresh_editor(self):
        if not hasattr(self, 'docks'):
            return
        owner = self.owner
        owner.intent.show()
        self.segment_add.setVisible(not owner.unified_workspace and not owner.prompt_only_workspace)
        self.segment_stack.setCurrentWidget(owner.intent_segment_prompt if owner.unified_workspace else owner.segment_prompt)
        self.unified_stack.setCurrentWidget(owner.unified_prompt if owner.prompt_only_workspace else self.structured)
        self.refresh_actions(); self.structured.schedule()

    def refresh_counter(self):
        self.refresh_actions()

    def refresh_actions(self, *, segment_text=None, global_text=None):
        if not hasattr(self, 'actions'):
            return
        owner = self.owner; enabled = not owner.ai_busy
        if hasattr(self, 'clear_unified'):
            self.clear_unified.setEnabled(enabled and not owner.linked_group())
        for scope, (quick, generate, refine) in self.actions.items():
            generate.setVisible(not owner.prompt_only_workspace)
            generate.setEnabled(enabled and bool(owner.segments))
            text = segment_text if scope == 'segment' else global_text if scope == 'global' else None
            available = enabled and (bool(owner.segments) or owner.prompt_only_workspace)
            refine.setEnabled(available and bool((self.panel_text(scope) if text is None else text).strip()))
            quick.setEnabled(refine.isEnabled())
            self.refinement_toasts[scope][2].setEnabled(enabled)
        if hasattr(self, 'structured'):
            self.structured.schedule()
        self.update_reference_flag()

    def update_reference_flag(self):
        if not hasattr(self, 'reference_flag'):return
        state = self.structured.state()
        pending = state.get('pending_reference_definitions', [])
        needed = state.get('references_need_reassessment', bool(state.get('reference_changes')))
        running = self.structured.definition_running
        error = state.get('reference_definition_error', '')
        self.reference_flag.setVisible(self.owner.unified_workspace and not self.owner.prompt_only_workspace and bool(needed or pending or running or error))
        text = ('Reassessing references…' if running else
                'Definitions need attention. Reassess to retry and update the prompts.' if error else
                'References changed. Reassess the prompts to apply them.')
        self.reference_flag_message.setText(text); self.reference_flag_message.setToolTip(error or text)
        self.reference_flag_button.setEnabled(not self.owner.ai_busy and not running)

    def sync_workspace(self):
        owner = self.owner
        availability = {scope: (owner.workspace_engine != 'shot_sequence'
                        and (not owner.prompt_only_workspace or scope == 'unified')
                        and (scope != 'unified' or owner.unified_workspace)) for scope in self.docks}
        for panel in (owner.director_panel, owner.segment_panel, owner.unified_panel, owner.prompt_splitter):
            panel.hide()
        owner.prompt_scope.hide(); owner.intent_prompt_splitter.hide(); self.hide()
        if self.panel_workspace != owner.project_type or availability != self.panel_available:
            for scope, dock in self.docks.items():
                if self.panel_available.get(scope):
                    self.panel_visibility[scope] = not dock.isHidden()
                allowed = availability[scope]
                dock.setVisible(allowed and self.panel_visibility.get(scope, True))
                dock.toggleViewAction().setVisible(allowed)
                dock.toggleViewAction().setEnabled(allowed)
                self.panel_available[scope] = allowed
            self.panel_workspace = owner.project_type
            self.clear_refinement_feedback()
        # Native saved layouts can contain panels from a different workspace.
        # Reapply availability after restoration without reopening closed docks.
        for scope, dock in self.docks.items():
            if not availability[scope]:
                dock.hide()
            dock.toggleViewAction().setVisible(availability[scope])
            dock.toggleViewAction().setEnabled(availability[scope])
        for index in range(self.scope.count()):
            key = self.scope.itemData(index)
            allowed = self.panel_available.get(key, False)
            self.scope.model().item(index).setEnabled(allowed)
            self.scope.view().setRowHidden(index, not allowed)
        if not self.panel_available.get(self.scope.currentData()):
            self.select('unified' if owner.prompt_only_workspace else 'segment')
        self.refresh_editor()

    def set_collapsed(self, collapsed):
        if hasattr(self, 'docks'):
            self.docks['unified'].setVisible(not collapsed and self.owner.unified_workspace and self.owner.workspace_engine != 'shot_sequence')

    def schedule_sync(self):
        self.structured.schedule()

    def global_quick_fix(self, preset):
        previous = getattr(self.owner, '_effect_ai_choice', None)
        self.owner._effect_ai_choice = preset.get('refinement_model')
        try:
            super().global_quick_fix(preset)
        finally:
            self.owner._effect_ai_choice = previous
