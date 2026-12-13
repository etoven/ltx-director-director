"""Library project actions on authored timeline groups."""
import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QVBoxLayout)

from .models import Segment
from .project_saves import payload_from_state

CONTEXT = ('projectType', 'workspaceDefinition', 'directionOptions', 'minimaxH3',
           'globalPrompt', 'directorIntent', 'magicBuild')


def group_window(owner, group):
    elapsed = 0
    for key, segments in owner.render_groups().items():
        duration = sum(s.duration for s in segments)
        if key == group:
            return round(elapsed * 24), round((elapsed + duration) * 24)
        elapsed += duration
    raise ValueError('This timeline group is no longer available.')


def group_audio(records, start, end):
    clips = []
    for clip in records:
        offset = clip['start_frame']
        left, right = max(offset, start), min(offset + clip['duration_frames'], end)
        if left < right:
            clips.append(dict(clip, start_frame=left-start, trim_start=clip.get('trim_start', 0)+left-offset,
                              duration_frames=right-left))
    return clips


def write_group_project(meta, payload, segments, edge_paths, clip, linked_archive):
    """Resolve the cover on the save worker before the first library refresh."""
    from .media import data_url
    from .ui import _write_library_archive

    visual = [segment for segment in segments if segment.kind != 'text']
    candidates = [('custom', path) for path in edge_paths]
    for index, segment in reversed(list(enumerate(visual))):
        candidates.append((f'segment:{index}', segment.preview_path))
        if segment.kind == 'image':
            candidates.append(('custom', segment.media_path))
    candidates.append(('custom', clip.get('preview_path')))
    for source, path in candidates:
        if path:
            try:
                meta['thumbnailData'] = data_url(path, max_edge=360, quality=84)
                meta['thumbnailSource'] = source
                break
            except (OSError, ValueError):
                continue

    if not meta.get('thumbnailData') and clip.get('path'):
        from .group_prompt_context import _image
        end = (clip.get('trim_start') or 0) / 24 + max(0, meta['duration'] - 1 / 24)
        try:
            cover, _ = _image(dict(kind='video', path=clip['path'], time=end, origin='group end'))
            meta.update(thumbnailSource='custom', thumbnailData=cover)
        except (OSError, ValueError, RuntimeError, IndexError):
            pass
    if not meta.get('thumbnailData') and linked_archive:
        try:
            source_meta = json.loads(Path(linked_archive).with_suffix('.meta.json').read_text(encoding='utf-8'))
            if source_meta.get('thumbnailData'):
                meta.update(thumbnailSource='custom', thumbnailData=source_meta['thumbnailData'])
        except (OSError, ValueError):
            pass
    payload['library'] = meta.copy()
    path = Path(meta['projectPath'])
    return _write_library_archive(str(path), payload, segments, path.with_suffix('.meta.json'), meta)


class ProjectPicker(QDialog):
    def __init__(self, owner, records, replacing):
        super().__init__(owner)
        self.setWindowTitle('Replace group with linked project' if replacing else 'Add linked project group')
        self.resize(480, 420)
        layout = QVBoxLayout(self)
        search = QLineEdit()
        search.setPlaceholderText('Search projects or collections')
        layout.addWidget(search)
        self.projects = QListWidget()
        layout.addWidget(self.projects)
        for record in sorted(records, key=lambda r: (r.get('collection', ''), r['name'].casefold())):
            collection = record.get('collection') or 'Project library'
            item = QListWidgetItem(f"{record['name']}\n{collection}", self.projects)
            item.setData(Qt.ItemDataRole.UserRole, record['id'])
            item.setToolTip(record['projectPath'])
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        accept = buttons.button(QDialogButtonBox.StandardButton.Ok)
        accept.setText('Replace group' if replacing else 'Add group')
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.projects.itemDoubleClicked.connect(lambda _: self.accept())
        def filter_rows(query):
            first = -1
            for row in range(self.projects.count()):
                item = self.projects.item(row)
                visible = query.casefold() in item.text().casefold()
                item.setHidden(not visible)
                if visible and first < 0:
                    first = row
            self.projects.setCurrentRow(first)
            accept.setEnabled(first >= 0)
        search.textChanged.connect(filter_rows)
        filter_rows('')
        search.setFocus()


class TimelineGroups(QObject):
    def reorder(self,group,before=None):
        """Move one complete group, preserving its IDs, media and inner order."""
        o=self.owner;groups=o.render_groups();order=list(groups)
        if group not in groups or before==group or o.ai_busy:return
        o.store_render_group()
        order.remove(group)
        order.insert(order.index(before) if before in order else len(order),group)
        if order==list(groups):return
        starts={key:group_window(o,key)[0] for key in groups}
        o.segments=[segment for key in order for segment in groups[key]]
        offsets={key:group_window(o,key)[0]-starts[key] for key in groups}
        records=o.audio_panel.records()
        linked={ident:key for key in groups for ident in
                (o.render_group_options.get(str(key),{}).get('projectLink',{}).get('audioIds',[]) +
                 o.render_group_options.get(str(key),{}).get('importedAudioIds',[]))}
        if any(record['id'] in linked for record in records):
            for record in records:
                if record['id'] in linked:record['start_frame']+=offsets[linked[record['id']]]
            o.audio_panel.set_project(records,o.audio_panel.enabled.isChecked())
        o.grouped_sequence.data.pop('authoring',None)
        o.timeline_preview.cancel();o.grouped_sequence.timeline_active=False
        o.retime_unified_prompt()
        o.refresh_timeline(next(i for i,s in enumerate(o.segments) if s.render_group==group))
        o.mark_dirty()

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        from .live_project import LiveProjects
        from .ui import project_library_path
        self.live = LiveProjects(owner, project_library_path())
        self.live_versions = {}
        self.projections = {}
        self.busy = set()
        self.seen = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_links)
        self.timer.start(1000)

    def protect_segments(self):
        """Keep bulk edits and history restores from changing source-owned rows."""
        o = self.owner
        if o.workspace_engine == 'shot_sequence':
            return
        for key, options in o.render_group_options.items():
            link = options.get('projectLink')
            if not link:
                continue
            group = int(key)
            rows = [s for s in o.segments if s.render_group == group]
            cache_key = link['instance']
            if cache_key not in self.projections:
                self.projections[cache_key] = copy.deepcopy(rows)
            elif rows != self.projections[cache_key]:
                start = next((i for i,s in enumerate(o.segments) if s.render_group == group), len(o.segments))
                o.segments = [s for s in o.segments if s.render_group != group]
                o.segments[start:start] = copy.deepcopy(self.projections[cache_key])

    def group_snapshot(self, group):
        o = self.owner
        payload = o.project_payload(include_media=False)
        segments = copy.deepcopy(o.render_groups()[group])
        opts = copy.deepcopy(o.render_group_options.get(str(group), {}))
        link = opts.pop('projectLink', {})
        start, end = group_window(o, group)
        for segment in segments:
            segment.render_group = 0
            segment.source_project_id = ''
        payload.update({key: value for key, value in opts.get('context', {}).items() if key != 'output'})
        opts.pop('sequenceId', None)
        for field in ('blend', 'blendLength', 'blendSide', 'playbackAlignment', 'importedAudioIds'):
            opts.pop(field, None)
        states = {key.rsplit(':', 1)[0]+':0': value for key, value in payload['promptTemplateStates'].items()
                  if key.endswith(f':{group}')}
        cached = payload['videoRenderCache'].get(str(group))
        if not opts.get('clip') and cached and cached.get('result', {}).get('path'):
            opts['clip'] = copy.deepcopy(cached['result'])
        payload.update(frames=[s.to_dict() for s in segments], groupedSequence={}, combinedSources=[],
                       activeRenderGroup=0, videoExtensions=0, renderGroupOptions={'0': opts},
                       videoRenderCache={'0': cached} if cached else {}, promptTemplateStates=states)
        audio = payload['conditioningAudio']
        audio['clips'] = group_audio(audio['clips'], start, end)
        # project_payload has captured the current sequence projection already.
        source = o.grouped_sequence.record()
        rows = [copy.deepcopy(raw) for raw in source.get('authoring', [])
                if raw.get('render_group', 0) == group]
        if rows:
            if o.workspace_engine == 'shot_sequence':
                opts['sequenceId'] = segments[0].id
            for raw in rows:
                raw['render_group'] = 0
            payload['groupedSequence'] = dict(authoring=rows, workspaceType=source.get('workspaceType'))
        ids = {segment.id for segment in segments}
        settings = payload.get('shotSequence', {})
        settings['shot_transitions'] = {key: value for key, value in settings.get('shot_transitions', {}).items()
                                        if key in ids}
        payload['projectNarrative'] = {}
        return payload, segments, opts, link, start, end, cached

    def export_group(self, group):
        from .file_dialogs import choose_document_save
        from .project_archive import save_project_archive
        from .media import safe_media_filename
        o = self.owner
        ordinal = list(o.render_groups()).index(group) + 1
        path = choose_document_save(o, 'Export group as project',
            str(o.export_directory() / safe_media_filename(
                f'{o.current_project_name or "Untitled project"} - Group {ordinal}.ltxd', 'Group.ltxd')),
            'Prompt Director Project (*.ltxd *.LTXD)')
        if not path:
            return
        if Path(path).suffix.lower() != '.ltxd':
            path += '.ltxd'
        payload, segments, *_ = self.group_snapshot(group)
        o.start_disk_job(save_project_archive, (path, payload, segments),
                         lambda _: o.record_export(path), lambda message: o.export_failed(path, message),
                         serialized=True)

    def replace_group(self, group):
        from .file_dialogs import choose_document_open
        from .project_archive import read_project, project_segments, project_audio_clips
        o = self.owner
        path = choose_document_open(o, 'Replace group with project',
            o.settings.value('last_document_dir', str(Path.home())),
            'Prompt Director Project (*.ltxd *.LTXD)')
        if not path:
            return
        o.settings.setValue('last_document_dir', str(Path(path).parent))
        host = (o.current_project_id, o._open_serial, o._edit_serial)
        original = tuple(segment.id for segment in o.render_groups().get(group, ()))
        directory = o.project_media_directory()
        instance = uuid4().hex
        def read():
            payload = read_project(path, directory)
            segments = project_segments(payload, instance)
            authoring = payload.get('groupedSequence', {}).get('authoring', [])
            if authoring:
                segments = [Segment.from_dict(raw) for raw in authoring]
                for segment, raw in zip(segments, authoring):
                    if raw.get('archiveOriginal'):
                        segment._archive_source = tuple(raw['archiveOriginal'])
            return payload, segments, project_audio_clips(payload.get('conditioningAudio', {}), instance)
        def ready(result):
            if host != (o.current_project_id, o._open_serial, o._edit_serial):
                o.statusBar().showMessage('Group replacement skipped because the project changed. Choose Replace again.', 6000)
                return
            if not original or original != tuple(segment.id for segment in o.render_groups().get(group, ())):
                return
            payload, segments, audio = result
            if not segments:
                self.error('The selected project has no timeline clips.')
                return
            link = dict(id=uuid4().hex, instance=instance)
            self.install(link, group, payload, segments, audio, set(), detached=True)
        o.start_disk_job(read, (), ready, self.error)

    def extract(self, group):
        from .ui import project_library_path
        o = self.owner
        payload, segments, opts, link, start, end, cached = self.group_snapshot(group)
        root = project_library_path()
        ident = uuid4().hex
        ordinal = list(o.render_groups()).index(group)+1
        name = f'{o.current_project_name} · Group {ordinal}'
        meta = dict(id=ident, name=name, collection=o.current_collection or '', projectType=payload['projectType'],
                    savedAt=datetime.now(timezone.utc).isoformat(),
                    projectPath=str(root / f'{ident}.LTXD'), segmentCount=len(segments), duration=(end-start)/24)
        clip = opts.get('clip') or (cached or {}).get('result', {})
        if clip.get('path'):
            meta['previewVideoPath'] = clip['path']
        block = o._video_block_frames.get(o.video_preview_key(), {}).get(str(group), {})
        edges = (clip.get('last_frame'), block.get('last_frame'), (cached or {}).get('result', {}).get('last_frame'))
        def ready(_paths):
            o.refresh_project_library(ident, reveal=True)
            o.open_library_project(project_id=ident, reveal=True)
        o.start_disk_job(write_group_project, (meta, payload, segments, edges, clip, link.get('path')),
                         ready, self.error, serialized=True)

    def delete(self, group):
        o = self.owner
        groups = o.render_groups()
        if not groups.get(group):
            return
        o.store_render_group()
        row = o.segments.index(groups[group][0])
        options = o.render_group_options.pop(str(group), {})
        o.video_render_cache.pop(str(group), None)
        o._video_preview_cache.pop(o.video_preview_key(), None)
        o._video_block_frames.get(o.video_preview_key(), {}).pop(str(group), None)
        for key in list(o.prompt_template_states):
            if key.endswith(f':{group}'):
                del o.prompt_template_states[key]
        o.segments = [s for s in o.segments if s.render_group != group]
        audio_ids = set(options.get('projectLink', {}).get('audioIds', ())) | set(options.get('importedAudioIds', ()))
        if audio_ids:
            o.audio_panel.set_project([c for c in o.audio_panel.records() if c['id'] not in audio_ids],
                                      o.audio_panel.enabled.isChecked())
        if o._active_render_group == group:
            next_group = o.segments[min(row,len(o.segments)-1)].render_group if o.segments else 0
            o._active_render_group = next_group
            context = o.render_group_options.get(str(next_group), {}).get('context')
            if context:
                o.apply_render_group(context)
        o.grouped_sequence.data.pop('authoring', None)
        o.grouped_sequence.timeline_active = False
        o.timeline_preview.cancel()
        o.shot_sequence_panel.deactivate()
        o.refresh_timeline(row)
        o.mark_dirty()

    def error(self, message):
        QMessageBox.warning(self.owner, 'Timeline group', str(message))

    def choose_link(self, group=None):
        o = self.owner
        records = [r for r in o.library_records() if r['id'] != o.current_project_id]
        picker = ProjectPicker(o, records, group is not None)
        if picker.exec() and picker.projects.currentItem():
            ident = picker.projects.currentItem().data(Qt.ItemDataRole.UserRole)
            record = next(r for r in records if r['id'] == ident)
            self.read_link(dict(id=record['id'], path=record['projectPath'], instance=uuid4().hex), group,
                           replacing=group is not None)

    def refresh_links(self):
        o = self.owner
        if o._loading:
            return
        for key, opts in list(o.render_group_options.items()):
            if opts.get('projectLink'):
                self.read_link(opts['projectLink'], int(key))

    def read_link(self, link, group, replacing=False):
        from .ui import read_project
        from .project_archive import project_segments, project_audio_clips
        o = self.owner
        host = (o.current_project_id, o._open_serial)
        token = (host, link['instance'])
        if token in self.busy:
            return
        original = tuple(s.id for s in o.render_groups().get(group, ())) if replacing else None
        session = o.project_sessions.get(link['id'], {})
        state = session.get('state') if session.get('dirty') else None
        from .ui import project_library_path
        local_path = project_library_path() / f"{link['id']}.LTXD"
        source_path = local_path if local_path.is_file() else Path(link['path'])
        try:
            stat = source_path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size, id(state))
        except OSError:
            if group is None or replacing:
                self.error('Source project is unavailable.')
            return
        unchanged = (not replacing and group is not None and
                     (self.seen.get(token) == stamp or state is None and link.get('savedStamp') == list(stamp[:2])))
        peers = any(path != self.live.path for path in self.live.root.iterdir())
        previous = self.live_versions.get(token)
        if unchanged and not peers and previous is None:
            return
        self.busy.add(token)
        directory = o.project_media_directory()
        def read():
            remote = self.live.fetch(link['id'], previous) if peers else {}
            if remote:
                return remote.get('version'), self.live.unpack(remote['payload']) if 'payload' in remote else None
            if unchanged and previous is None:
                return None, None
            if state is not None:
                payload = payload_from_state(state)
                return None, (payload, copy.deepcopy(state['segments']), payload['conditioningAudio']['clips'])
            payload = read_project(source_path, directory)
            cache = uuid4().hex
            return None, (payload, project_segments(payload, cache), project_audio_clips(payload.get('conditioningAudio',{}), cache))
        def failed(message):
            self.busy.discard(token)
            if group is None or replacing:
                self.error(message)
            else:
                self.seen[token] = stamp
                o.statusBar().showMessage(str(message), 6000)
        def ready(result):
            self.busy.discard(token)
            if host != (o.current_project_id, o._open_serial):
                return
            if replacing and (not original or original != tuple(s.id for s in o.render_groups().get(group, ()))):
                return
            if group is not None and not replacing and o.render_group_options.get(str(group), {}).get('projectLink') != link:
                return
            version, content = result
            if content is None:
                return
            payload, segments, audio = content
            ancestors = {link['id']}
            for opts in payload.get('renderGroupOptions', {}).values():
                nested = opts.get('projectLink')
                if nested:
                    ancestors.update([nested['id'], *nested.get('ancestors', [])])
            if o.current_project_id in ancestors:
                failed('This reference would link a project to itself.')
                return
            if not segments and (group is None or replacing):
                failed('The selected project has no timeline clips.')
                return
            updated = dict(link, savedStamp=list(stamp[:2]) if state is None and not version else None)
            self.install(updated, group, payload, segments, audio, ancestors)
            self.seen[token] = stamp
            self.live_versions[token] = version
        o.start_disk_job(read, (), ready, failed, allow_close_on_error=True, activity=False)

    def install(self, link, group, payload, segments, audio, ancestors, *, detached=False):
        o = self.owner
        o.store_render_group()
        existing = group is not None
        if not existing:
            group = max(o.render_groups())+1 if o.segments else 0
        key = str(group)
        options = o.render_group_options.setdefault(key, {})
        if detached:
            source_options = payload.get('renderGroupOptions', {})
            if len(source_options) == 1:
                incoming = copy.deepcopy(next(iter(source_options.values())))
                for name in ('projectLink', 'sequenceId', 'blend', 'blendLength', 'blendSide',
                             'playbackAlignment', 'importedAudioIds', 'context'):
                    incoming.pop(name, None)
                options.update(incoming)
        row = next((i for i,s in enumerate(o.segments) if s.render_group == group), len(o.segments))
        start = round(24*sum(s.duration for s in o.segments[:row]))
        selected = o.current_segment()
        def mapped(ident):
            return uuid5(NAMESPACE_URL, link['instance']+'/'+ident).hex
        if not segments:
            segments = [Segment('Empty linked project', '', '', 'text', duration=1/24, id='empty')]
        for segment in segments:
            segment.id = mapped(segment.id)
            segment.render_group = group
            segment.source_project_id = '' if detached else link['id']
        sequence = o.workspace_engine == 'shot_sequence'
        if sequence:
            rows = o.grouped_sequence.data.get('authoring', [])
            first = next((i for i,r in enumerate(rows) if r.get('render_group', 0) == group), len(rows))
            rows = [r for r in rows if r.get('render_group', 0) != group]
            rows[first:first] = [dict(s.to_dict(), archiveOriginal=getattr(s, '_archive_source', None)) for s in segments]
            o.grouped_sequence.data['authoring'] = rows
        else:
            o.segments = [s for s in o.segments if s.render_group != group]
            o.segments[row:row] = segments
        if not detached:
            self.projections[link['instance']] = copy.deepcopy(segments)
        old_ids = set(options.get('projectLink', {}).get('audioIds', ())) | set(options.get('importedAudioIds', ()))
        tracks = [c for c in o.audio_panel.records() if c['id'] not in old_ids]
        added = [dict(c, id=mapped(c['id']), start_frame=start+c['start_frame']) for c in audio]
        if added or old_ids:
            o.audio_panel.set_project(tracks+added, o.audio_panel.enabled.isChecked())
        for name in list(o.prompt_template_states):
            if name.endswith(f':{group}'):
                del o.prompt_template_states[name]
        context = copy.deepcopy(options.get('context')) or o.capture_render_group()
        for field in CONTEXT:
            if field in payload and field not in ('workspaceDefinition','projectType'):
                context[field] = copy.deepcopy(payload[field])
        length = sum(s.duration for s in segments)
        context['directionOptions']['requestedLength'] = length
        options.update(projectLink=dict(link, ancestors=sorted(ancestors), audioIds=[c['id'] for c in added]),
                       context=context, requestedLength=length, importedAuthoring=True, timelineLengthEdited=True)
        if detached:
            options.pop('projectLink', None)
            options['importedAudioIds'] = [c['id'] for c in added]
            for name in ('playbackAlignment', 'authoringOriginal', 'attachedVideoOnly'):
                options.pop(name, None)
            source_groups = payload.get('renderGroupOptions', {})
            options['requestedFrames'] = round(length * 24)
            if len(source_groups) == 1:
                source_key = next(iter(source_groups))
                for name, value in payload.get('promptTemplateStates', {}).items():
                    if name.endswith(f':{source_key}'):
                        o.prompt_template_states[name.rsplit(':', 1)[0]+f':{group}'] = copy.deepcopy(value)
        options['attachmentRevision'] = options.get('attachmentRevision', 0) + 1
        o.video_render_cache.pop(key, None)
        o._video_preview_cache.pop(o.video_preview_key(), None)
        o._video_block_frames.get(o.video_preview_key(), {}).pop(key, None)
        clip = payload.get('library', {}).get('previewVideoPath')
        source_options = payload.get('renderGroupOptions', {})
        options['clip'] = {'path':clip, 'duration':length} if clip else {}
        if not clip and len(source_options) == 1:
            source_group = next(iter(source_options.values()))
            options['clip'] = copy.deepcopy(source_group.get('clip') or {})
        if sequence:
            shot = next((s for s in o.segments if s.render_group == group), None)
            if shot:
                clip = options['clip']
                shot.duration = length
                shot.media_path = clip.get('path', '')
                shot.preview_path = clip.get('preview_path', '')
                shot.kind = 'video' if shot.media_path else 'text'
                shot.media_duration_frames = clip.get('media_duration_frames') or round(length*24)
                shot.shot_trimmed = True
        elif group == o._active_render_group:
            o.apply_render_group(context)
        selection = next((i for i,s in enumerate(o.segments) if selected and s.id == selected.id),row) if existing else row
        o.refresh_timeline(selection)
        o.mark_dirty()
