"""Project-owned narrative direction and whole-timeline prompt generation."""
from .menu_strings import MENU_TEXT
import copy

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtWidgets import (QComboBox, QDockWidget, QDoubleSpinBox, QHBoxLayout, QInputDialog, QLabel,
                               QMenu, QSpinBox, QPushButton, QToolButton, QVBoxLayout, QWidget, QListWidget, QAbstractItemView)

from .blend_timing import FPS
from .markdown_editor import formatting_bar
from .narrative_editor import NarrativeEdit, OpeningPicture, ScoreDrop, read_picture
from .spellcheck import install_spellcheck
from .models import Segment
from .narrative import write_narrative
from .prompt_references import subjects
from .render_groups import production_prompt


class NarrativeRuntime(QWidget):
    valueChanged = Signal(float)

    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.minutes = QSpinBox()
        self.minutes.setRange(0, 1440)
        self.minutes.setSuffix(' min')
        self.minutes.setAccessibleName('Narrative runtime minutes')
        self.seconds = QDoubleSpinBox()
        self.seconds.setRange(0, 59.99)
        self.seconds.setSuffix(' s')
        self.seconds.setAccessibleName('Narrative runtime seconds')
        self.auto = QLabel('Auto')
        for control in (self.minutes, self.seconds, self.auto):
            row.addWidget(control)
        self.minutes.valueChanged.connect(self.changed)
        self.seconds.valueChanged.connect(self.changed)

    def changed(self):
        with QSignalBlocker(self.seconds):
            self.seconds.setMaximum(0 if self.minutes.value() == 1440 else 59.99)
        self.auto.setVisible(self.value() == 0)
        self.valueChanged.emit(self.value())

    def value(self):
        return self.minutes.value() * 60 + self.seconds.value()

    def setValue(self, seconds):
        minutes, remainder = divmod(max(0, min(8640000, round(seconds * 100))), 6000)
        self.minutes.setValue(minutes)
        self.seconds.setValue(remainder / 100)
        self.changed()


class NarrativePanel(QDockWidget):
    def __init__(self, owner):
        super().__init__('Project Narrative', owner)
        self.owner = owner
        self.setObjectName('projectNarrativeDock')
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.story = NarrativeEdit()
        install_spellcheck(self.story)
        layout.addLayout(formatting_bar(self.story))
        self.story.setAccessibleName('Project narrative')
        self.story.setPlaceholderText('Describe the story from beginning to end…')
        layout.addWidget(self.story, 1)
        row = QHBoxLayout()
        self.picture = OpeningPicture(owner)
        self.picture_remove = QPushButton('Remove')
        self.picture_remove.setAccessibleName('Remove opening picture')
        self.picture_remove.clicked.connect(self.clear_picture)
        self.picture_remove.setEnabled(False)
        row.addWidget(self.picture, 1)
        row.addWidget(self.picture_remove)
        layout.addLayout(row)
        self.reference_images = []
        self.reference_serial = 0
        self.reference_loading = False
        row = QHBoxLayout()
        row.addWidget(QLabel('Narrative reference images'))
        self.add_references = QPushButton('Add images…')
        self.add_references.clicked.connect(self.choose_references)
        self.remove_references = QPushButton('Remove selected')
        self.remove_references.clicked.connect(self.remove_selected_references)
        row.addWidget(self.add_references)
        row.addWidget(self.remove_references)
        layout.addLayout(row)
        self.reference_list = QListWidget()
        self.reference_list.setAccessibleName('Narrative reference images')
        self.reference_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.reference_list.setMaximumHeight(90)
        layout.addWidget(self.reference_list)
        row = QHBoxLayout()
        self.score = ScoreDrop(owner)
        self.score_remove = QPushButton('Remove')
        self.score_remove.setAccessibleName('Remove music score')
        self.score_remove.setEnabled(False)
        self.score_remove.clicked.connect(self.clear_score)
        self.score.loaded.connect(self.score_changed)
        self.score.error.connect(self.status_message)
        row.addWidget(self.score, 1)
        row.addWidget(self.score_remove)
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel('Generation mode'))
        self.mode = QComboBox()
        self.mode.setAccessibleName('Narrative generation mode')
        for label, value in [('Project default', 'auto'), ('Timeline', 'timeline'), ('Reference', 'reference')]:
            self.mode.addItem(label, value)
        self.mode.currentIndexChanged.connect(owner.mark_dirty)
        self.mode.setToolTip('Reference mode also generates a score on the Music lane.')
        row.addWidget(self.mode)
        row.addStretch()
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel('Total runtime'))
        self.runtime = NarrativeRuntime()
        self.runtime.setToolTip('Finished duration including overlaps, rounded to the nearest timeline frame.')
        row.addWidget(self.runtime)
        row.addStretch()
        layout.addLayout(row)
        row = QHBoxLayout()
        self.generate = QPushButton('Generate')
        self.generate.clicked.connect(lambda: self.start(False))
        self.refine = QToolButton()
        self.refine.setText('Refine')
        self.refine.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        menu = QMenu(self.refine)
        menu.addAction(MENU_TEXT['narrativepanel_refine_with_intent'], self.with_intent)
        self.refine.setMenu(menu)
        self.refine.clicked.connect(lambda: self.start(True))
        row.addWidget(self.generate)
        row.addWidget(self.refine)
        row.addStretch()
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.setWidget(panel)
        self.picture.loaded.connect(self.picture_changed)
        self.picture.error.connect(self.status.setText)
        self.story.textChanged.connect(owner.mark_dirty)
        self.runtime.valueChanged.connect(owner.mark_dirty)
        owner.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self)
        self.hide()

    def settings(self):
        story, outline = self.story.parts()
        return dict(story=story, outline=outline, picture=self.picture.value, images=copy.deepcopy(self.reference_images), score=self.score.value, mode=self.mode.currentData(), runtime=self.runtime.value())

    def choose_references(self):
        from pathlib import Path
        from .file_dialogs import choose_files
        paths = choose_files(self, 'Add narrative reference images', '', 'Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if not paths:
            return
        self.reference_serial += 1
        serial = self.reference_serial
        self.reference_loading = True
        self.status.setText('Loading narrative images…')
        def ready(values):
            if serial != self.reference_serial:
                return
            self.reference_loading = False
            self.reference_images.extend(values)
            self.refresh_reference_list()
            self.owner.mark_dirty()
            self.status.clear()
        def failed(message):
            if serial == self.reference_serial:
                self.reference_loading = False
                self.status.setText(str(message))
        self.owner.start_disk_job(lambda items: [read_picture(Path(p)) for p in items], (paths,), ready, failed)

    def refresh_reference_list(self):
        self.reference_list.clear()
        for image in self.reference_images:
            self.reference_list.addItem(image.get('name', 'Image'))

    def remove_selected_references(self):
        selected = {self.reference_list.row(item) for item in self.reference_list.selectedItems()}
        if selected:
            self.reference_images = [image for index, image in enumerate(self.reference_images) if index not in selected]
            self.refresh_reference_list()
            self.owner.mark_dirty()

    def status_message(self, message):
        self.status.setText(message)

    def score_changed(self):
        self.score_remove.setEnabled(bool(self.score.value))
        self.owner.mark_dirty()

    def clear_score(self):
        self.score.restore(None)
        self.score_changed()

    def mode_context(self, context):
        mode = self.mode.currentData()
        engine = context['workspaceDefinition'].get('engine')
        if mode == 'auto' or engine not in ('minimax_frames', 'minimax_references'):
            return context
        context = copy.deepcopy(context)
        target = 'minimax_references' if mode == 'reference' else 'minimax_frames'
        if engine != target:
            key = 'minimax_official_skill_reference' if mode == 'reference' else 'minimax_official_skill_base'
            definitions = self.owner.workspace_definitions
            key = next((candidate for candidate in (key, target, *definitions)
                        if definitions.get(candidate, {}).get('engine') == target), None)
            if key is None:
                raise ValueError('No workspace is configured for the selected generation mode.')
            context.update(projectType=key, workspaceDefinition=copy.deepcopy(definitions[key]))
        context.setdefault('minimaxH3', {})['mode'] = 'references' if mode == 'reference' else 'frames'
        return context

    def picture_changed(self):
        self.picture_remove.setEnabled(bool(self.picture.value))
        self.owner.mark_dirty()

    def clear_picture(self):
        self.picture.restore(None)
        self.picture_changed()

    def restore(self, record):
        self._music_run = None
        self.reference_serial += 1
        self.reference_loading = False
        self.reference_images = copy.deepcopy(record.get('images') or [])
        self.refresh_reference_list()
        with QSignalBlocker(self.story), QSignalBlocker(self.runtime), QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(max(0,self.mode.findData(record.get('mode','auto'))))
            self.score.restore(record.get('score'))
            self.score_remove.setEnabled(bool(self.score.value))
            self.story.load_markdown(record.get('story', ''))
            if record.get('outline'):
                self.story.update_outline(record['outline'])
            self.story.document().clearUndoRedoStacks()
            self.picture.restore(record.get('picture'))
            self.picture_remove.setEnabled(bool(self.picture.value))
            self.runtime.setValue(record.get('runtime', 0))
        self.status.clear()

    def with_intent(self):
        intent, accepted = QInputDialog.getMultiLineText(self, 'Refine with intent', 'What should change across the narrative?')
        if accepted and intent.strip():
            self.start(True, intent.strip())

    def authoring(self):
        o = self.owner
        if o.workspace_engine == 'shot_sequence':
            rows = o.grouped_sequence.record().get('authoring', [])
            segments = [Segment.from_dict(row) for row in rows]
            for segment, row in zip(segments, rows):
                if row.get('archiveOriginal'):
                    segment._archive_source = tuple(row['archiveOriginal'])
            return segments
        return o.segments

    def snapshot(self):
        o = self.owner
        sequence = o.workspace_engine == 'shot_sequence'
        rows = self.authoring()
        if sequence and not rows:
            raise ValueError('Open a grouped authoring timeline to develop its narrative.')
        groups = {}
        for segment in rows:
            groups.setdefault(segment.render_group, []).append(segment)
        records = []
        contexts = {}
        def describe(group, context, items, state):
            refs = context.get('minimaxH3', {}).get('referenceImages', [])
            roster = subjects(items, refs, state)
            for subject in roster:
                subject.pop('source_path', None)
                subject['prompt'] = state.get('subjects', {}).get(subject['id'], subject.get('prompt',''))
            return dict(id=str(group), projectType=context['projectType'], definition=context['workspaceDefinition'],
                        direction=context.get('directorIntent',''), **{'global':context.get('globalPrompt','')},
                        settings=dict(direction=context.get('directionOptions',{}), sound=context.get('magicBuild',{})),
                        subjects=roster, reference_slots=refs, subject_state={k:state[k] for k in
                            ('subjects','excluded_subjects','subject_order','custom_subjects') if k in state},
                        production=production_prompt(context),
                        segments=[dict({k:getattr(s,k) for k in ('id','kind','name','role','prompt','image_prompt',
                                                            'artwork_prompt','duration','subtitle')},
                                       has_media=bool(s.media_path or getattr(s,'_archive_source',None))) for s in items])
        for number,(group, items) in enumerate(groups.items()):
            options = o.render_group_options.get(str(group), {})
            context = options.get('context') or {}
            if not context:
                context = o.capture_render_group()
                if sequence:
                    kind = o.grouped_sequence.data.get('workspaceType')
                    context.update(projectType=kind, workspaceDefinition=o.workspace_definitions[kind])
            if not (o.linked_group(group) or options.get('attachedVideoOnly')):
                context = self.mode_context(context)
            contexts[str(group)] = context
            state = o.prompt_template_states.get(f"{context['projectType']}:{group}", {})
            record = describe(group, context, items, state)
            clip = options.get('clip', {})
            authored = sum(s.duration for s in items)
            duration = authored if options.get('timelineLengthEdited') else clip.get('duration') or options.get('requestedLength') or authored
            record.update(frames=max(1,round(duration*FPS)), overlap=round(o.extension_transition(group)['overlap']*FPS) if number else 0,
                          extra=0, locked=bool(o.linked_group(group) or options.get('attachedVideoOnly')), clip=bool(clip.get('path')))
            videos = []
            for item in items:
                if item.kind == 'video':
                    videos.append(dict(path=item.media_path, name=item.name, start=int(item.trim_start or 0),
                                       duration=item.duration, archive=getattr(item, '_archive_source', None)))
            if not videos and clip.get('path'):
                videos.append(dict(path=clip['path'], name=f'Group {number+1}', start=int(clip.get('trim_start') or 0),
                                   duration=float(clip.get('duration') or duration)))
            record['videos'] = videos
            records.append(record)
        template_context = next((contexts[g['id']] for g in reversed(records) if not g['locked']),
                                next(reversed(contexts.values())) if contexts else None)
        if not template_context:
            template_context = o.capture_render_group()
        template_context = self.mode_context(o.new_group_context(template_context))
        template = describe(-1, template_context, [], {})
        template.update(production='', direction=template_context.get('directorIntent',''))
        return dict(**self.settings(), groups=records, template=template), template_context

    def start(self, refine, intent=''):
        o = self.owner
        if o.ai_busy:
            return
        if self.reference_loading:
            self.status.setText('The narrative images are still loading.')
            return
        if self.score.loading:
            self.status.setText('The music score is still loading.')
            return
        if self.picture.loading:
            self.status.setText('The opening picture is still loading.')
            return
        if not self.story.parts()[0].strip():
            self.status.setText('Enter the project narrative first.')
            self.story.setFocus()
            return
        if o.prompt_only_workspace:
            self.status.setText('Choose a timeline workspace to generate groups and segments.')
            return
        o.finish_prompt_reviews()
        o.prompt_surface.structured.refresh()
        o.store_render_group()
        try:
            bundle, template_context = self.snapshot()
        except ValueError as error:
            self.status.setText(str(error))
            return
        credentials = o.ai_credentials()
        if not credentials:
            return
        if self.reference_images and credentials[0] == 'local':
            self.status.setText('The local writing model cannot use narrative reference images. Choose a vision-capable writing provider.')
            return
        identity = (o.current_project_id, bundle, tuple(credentials[:2]), refine, intent)
        if getattr(self, '_resume_identity', None) != identity:
            self._resume_identity, self._checkpoint = identity, {}
        self.status.clear()
        def finished(result):
            o.set_ai_controls_enabled(True)
            o.store_render_group()
            if self.reference_loading or self.score.loading or self.picture.loading or self.snapshot()[0] != bundle:
                self.status.setText('The narrative or timeline changed. Run again to use the current edits.')
                return
            self.apply(result, template_context)
            self._resume_identity, self._checkpoint = None, {}
        o.start_ai_worker(write_narrative, (bundle, *credentials, o.settings.value('api_timeout', 400, int), refine, intent, o.project_reference_directory(), self._checkpoint),
                          'Writing the project narrative across groups…', finished, review_text=False)

    def apply(self, result, template_context):
        updates = result['groups']
        opening = result['opening']
        o = self.owner
        sequence = o.workspace_engine == 'shot_sequence'
        rows = self.authoring()
        by_id = {s.id:s for s in rows}
        selected = o.current_segment()
        selected_id = selected.id if selected else None
        new_rows = {}
        for g in updates:
            group = g['id']
            fresh = group not in {str(s.render_group) for s in rows}
            options = o.render_group_options.setdefault(group, {})
            if fresh:
                options.update(blend='perceptual_crossfade', blendLength=g['new_overlap'], blendSide='source')
            context = options.setdefault('context', copy.deepcopy(template_context))
            context = options['context'] = self.mode_context(context)
            if fresh:
                context['minimaxH3'] = dict(context.get('minimaxH3', {}), drafts={}, sourceHash='', refinementInstructions='')
            state = o.prompt_template_states.setdefault(f"{context['projectType']}:{group}", {})
            changed_timing = fresh
            for beat in g['beats']:
                segment = by_id.get(beat['id'])
                if segment is None:
                    segment = Segment(beat['name'], '', '', 'text', 'text', id=beat['id'], render_group=int(group))
                    new_rows.setdefault(group, []).append(segment)
                    changed_timing = True
                changed_timing |= abs(segment.duration - beat['duration']) > 1e-6
                segment.duration = beat['duration']
                segment.prompt = g['segments'][segment.id]
                attachment = (opening if opening and opening['id'] == segment.id else
                              g.get('media_assignments', {}).get(segment.id))
                if (attachment and segment.kind == 'text' and not segment.media_path
                        and not getattr(segment, '_archive_source', None)):
                    segment.kind, segment.role = 'image', 'start'
                    segment.media_path, segment.preview_path = attachment['path'], attachment['preview']
            if changed_timing:
                options.update(requestedLength=g['frames']/FPS, timelineLengthEdited=True)
                context.setdefault('directionOptions', {})['requestedLength'] = g['frames']/FPS
            if 'variables' in g:
                state.update(fields=dict(g['variables']), **{'global':g['variables'].get('global_prompt','')},
                             prompts=g['unified_beats'], sources=g['segments'], last_render=g['production'])
                production = context.setdefault('minimaxH3', {})
                production.update(prompt=g['production'], sourceHash='')
                kind = context['projectType']
                key = production.get('mode','frames') if kind in {'minimax_frames','minimax_references','ltx'} else kind
                production.setdefault('drafts', {}).setdefault(key, {}).update(prompt=g['production'], sourceHash='')
            else:
                context['globalPrompt'] = g['production']
        ordered = {}
        for segment in rows:
            ordered.setdefault(str(segment.render_group), []).append(segment)
        for key, added in new_rows.items():
            ordered.setdefault(key, []).extend(added)
        ordered_segments = [s for group in ordered.values() for s in group]
        o.video_extensions = max(0,len(ordered)-1)
        if sequence:
            original = {r['id']:r for r in o.grouped_sequence.data['authoring']}
            o.grouped_sequence.data['authoring'] = [dict(original.get(s.id,{}), **s.to_dict()) for s in ordered_segments]
            shots = {str(s.render_group):s for s in o.segments}
            for g in updates:
                shot = shots.get(g['id'])
                if shot is None:
                    shot = Segment('Group '+str(len(shots)+1),'','','text','text',render_group=int(g['id']))
                    o.render_group_options[g['id']]['sequenceId'] = shot.id
                    if o.segments:
                        o.shot_sequence_settings.setdefault('shot_transitions',{})[o.segments[-1].id] = dict(blend='perceptual_crossfade',overlap=g['new_overlap'],side='source')
                    o.segments.append(shot)
                    shots[g['id']] = shot
                shot.duration = g['frames']/FPS
        else:
            o.segments = ordered_segments
            active = str(o._active_render_group)
            if any(g['id']==active for g in updates):
                context = o.render_group_options[active]['context']
                o.apply_render_group(context)
                if o.unified_workspace:
                    o.unified_prompt.setPlainText(context['minimaxH3']['prompt'])
        index = next((i for i,s in enumerate(o.segments) if s.id==selected_id),0)
        o.refresh_timeline(index)
        o.refresh_shared_editor()
        o.prompt_surface.structured.refresh()
        with QSignalBlocker(self.story):
            self.story.update_outline(result['outline'])
        o.mark_dirty()
        self.status.setText(f'Updated {len(updates)} groups · {sum(len(g["beats"]) for g in updates)} segment prompts')

        if self.mode.currentData() == 'reference':
            self.queue_music(result)

    def queue_music(self, result):
        from .audio_generation import generate_audio, load_audio_settings, NAMES
        from .audio_tracks import prepare_audio
        owner = self.owner
        project = owner.current_project_id
        run = self._music_run = object()
        audio = owner.audio_panel
        pending = {}
        def current():
            return self._music_run is run and owner.current_project_id == project
        def failed(message):
            if current():
                self.status.setText('Narrative updated. Music track: ' + str(message))
                self._music_run = None
        total = result['total_frames']
        chunk_size = 300 * FPS
        def prepared(frame, result):
            if not current():
                return
            clips, errors = result
            if not clips:
                failed(' '.join(errors))
                return
            clip = clips[0]
            clip.name = 'Narrative score'
            clip.id = 'narrative-score-' + str(frame)
            clip.move(frame, 2)
            clip.duration_frames = min(clip.duration_frames, total-frame, chunk_size)
            pending[frame] = clip
            if len(pending) == len(range(0, total, chunk_size)):
                audio.clips[:] = [c for c in audio.clips if not c.id.startswith('narrative-score-')]
                audio.clips.extend(pending[f] for f in sorted(pending))
                audio.edited()
                owner.mark_dirty()
                self.status.setText('Narrative updated. Score added to the Music lane.')
        config = load_audio_settings(owner.settings)['music']
        for frame in range(0, total, chunk_size):
            end = min(total, frame + chunk_size)
            cues = [text for start, stop, text in result['music'] if stop > frame and start < end]
            request = dict(audio_kind='music', audio_config=config, duration=max(.1,(end-frame)/FPS),
                           prompt='Instrumental score. ' + ' '.join(cues), lyrics='', seed=-1, steps=30)
            def ready(output, frame=frame):
                if current():
                    owner.start_disk_job(prepare_audio, ([output['path']],),
                                         lambda value: prepared(frame, value), failed)
            owner.start_render_job(generate_audio, (request, None), ready, failed, title='Narrative score',
                                   source='local', model=NAMES['music'], kind='Audio',
                                   cancelled=lambda: failed('Music generation cancelled.'))
