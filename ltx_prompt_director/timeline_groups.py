"""Library project actions on authored timeline groups."""
from .director_controls import DirectorButtonBox
from . import project_paths as storage_paths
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


def remap_state(value, ids):
    if isinstance(value, dict):
        return {remap_state(k, ids): remap_state(v, ids) for k, v in value.items()}
    if isinstance(value, list):
        return [remap_state(item, ids) for item in value]
    if isinstance(value, str):
        prefix = 'subject:timeline:'
        if value.startswith(prefix) and value[len(prefix):] in ids:
            return prefix + ids[value[len(prefix):]]
        return ids.get(value, value)
    return value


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


def write_group_export(path, payload, segments, group, metadata_path):
    """Choose the group's committed movie on the disk worker, never a neighbour's preview."""
    from .project_archive import save_project_archive
    options = payload['renderGroupOptions']['0']
    if metadata_path and metadata_path.is_file():
        metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
        entry = metadata.get('groupAttachments', {}).get(str(group), {})
        revision = options.get('attachmentRevision', 0)
        if (entry.get('revision', -1) > revision or
                (entry.get('revision', -1) == revision and not (options.get('clip') or {}).get('path')
                 and (entry.get('clip') or {}).get('path'))):
            options.update(clip=entry['clip'], attachmentRevision=entry['revision'])
    clip = options.get('clip') or {}
    result = payload['videoRenderCache'].get('0', {}).get('result', {})
    if result.get('path'):
        same = (result['path'] == clip.get('path') or
                (clip.get('mediaDigest') and clip['mediaDigest'] == result.get('render_token')))
        if not same:
            payload['videoRenderCache'] = {}
        else:
            if not Path(clip['path']).is_file():
                clip['path'] = result['path']
            result['path'] = clip['path']
            for key in ('first_frame', 'last_frame'):
                if not Path(result.get(key) or '').is_file():
                    result.pop(key, None)
    payload['groupExport'] = True
    library = dict(name=Path(path).stem, segmentCount=len(segments),
                   duration=sum(s.duration for s in segments))
    save_project_archive(path, payload, segments, library_record=library)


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
        layout.setContentsMargins(24, 24, 24, 24)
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
        buttons = DirectorButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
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
    def move_segment(self, ident, boundary, destination, split=None):
        """Move the pressed card. The drop boundary refers to the pre-move list."""
        from .blend_timing import FPS
        from .models import split_segment

        o = self.owner
        items = o.segments
        if (o.ai_busy or o.workspace_engine == 'shot_sequence' or getattr(o, 'timeline_review_pending', None)
                or not 0 <= boundary <= len(items) or o.linked_group(destination)):
            return
        row = next((i for i, item in enumerate(items) if item.id == ident), None)
        if row is None or o.linked_group(items[row].render_group):
            return
        moving = items[row]
        source = moving.render_group
        if not any(s.render_group == destination for s in items[max(0, boundary-1):boundary+1]):
            return
        if split:
            if boundary >= len(items) or row == boundary:
                return
            target = items[boundary]
            if (target.id != split[0] or target.render_group != destination
                    or target.artwork_status == 'generating'):
                return
        elif source == destination and boundary in (row, row+1):
            return
        groups = o.render_groups()
        keep_group = source != destination and len(groups[source]) == 1
        if not o.timeline_count_allowed(len(items) + int(keep_group) + int(bool(split))):
            return
        o.finish_prompt_reviews()
        o.store_render_group()
        if split:
            try:
                halves = split_segment(target, split[1] / FPS, FPS)
            except ValueError:
                return
        starts = self.linked_starts()
        if keep_group:
            items[row] = Segment('Text segment', '', '', 'text', 'text', '',
                                 moving.duration, render_group=source)
        else:
            items.pop(row)
            if row < boundary:
                boundary -= 1
        moving.render_group = destination
        if split:
            items[boundary:boundary+1] = halves
            boundary += 1
        items.insert(boundary, moving)
        before = {s.id: s.duration for s in items if s.render_group == destination}
        self.finish_move(boundary, starts)
        if any(s.duration != before[s.id] for s in o.segments if s.id in before):
            o.statusBar().showMessage("Durations adjusted to fit the destination group’s time limit.", 6000)

    def linked_starts(self):
        o = self.owner
        return {key: group_window(o, key)[0] for key in o.render_groups() if o.linked_group(key)}

    def finish_move(self, row, starts):
        o = self.owner
        o.grouped_sequence.data.pop('authoring', None)
        o.timeline_preview.cancel()
        o.grouped_sequence.timeline_active = False
        o.refresh_timeline(row)
        if starts:
            offsets = {ident: group_window(o, key)[0] - start for key, start in starts.items()
                       for ident in o.render_group_options[str(key)]['projectLink'].get('audioIds', [])}
            records = o.audio_panel.records()
            if any(offsets.get(record['id']) for record in records):
                for record in records:
                    record['start_frame'] += offsets.get(record['id'], 0)
                o.audio_panel.set_project(records, o.audio_panel.enabled.isChecked())
        o.retime_unified_prompt()
        o.mark_dirty()

    def reorder(self,group,before=None):
        """Move one complete group, preserving its IDs, media and inner order."""
        o=self.owner;groups=o.render_groups();order=list(groups)
        if group not in groups or before == group or o.ai_busy or (before is not None and before not in groups):
            return
        order.remove(group)
        order.insert(order.index(before) if before is not None else len(order), group)
        if order == list(groups):
            return
        o.finish_prompt_reviews()
        o.store_render_group()
        starts = self.linked_starts()
        o.segments = [segment for key in order for segment in groups[key]]
        self.finish_move(next(i for i, s in enumerate(o.segments) if s.render_group == group), starts)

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
        source = payload['groupedSequence'] if o.workspace_engine == 'shot_sequence' else {}
        for field in ('blend', 'blendLength', 'blendSide', 'playbackAlignment', 'importedAudioIds', 'importedAuthoring'):
            opts.pop(field, None)
        states = {key.rsplit(':', 1)[0]+':0': value for key, value in payload['promptTemplateStates'].items()
                  if key.endswith(f':{group}')}
        cached = payload['videoRenderCache'].get(str(group))
        if (not (opts.get('clip') or {}).get('path') and not opts.get('attachmentRevision')
                and cached and cached.get('result', {}).get('path')):
            opts['clip'] = copy.deepcopy(cached['result'])
        rows = [raw for raw in source.get('authoring', []) if raw.get('render_group', 0) == group]
        if rows and payload.get('workspaceDefinition', {}).get('engine') != 'shot_sequence':
            segments = [Segment.from_dict(raw) for raw in rows]
            for segment, raw in zip(segments, rows):
                segment.render_group = 0
                segment.source_project_id = ''
                if raw.get('archiveOriginal'):
                    segment._archive_source = tuple(raw['archiveOriginal'])
            rows = []
        ids = {segment.id for segment in segments}
        combined = [item for item in payload['combinedSources'] if item.get('shotId') in ids]
        payload.update(frames=[s.to_project_dict() for s in segments], groupedSequence={}, combinedSources=combined,
                       activeRenderGroup=0, videoExtensions=0, renderGroupOptions={'0': opts},
                       videoRenderCache={'0': cached} if cached else {}, promptTemplateStates=states)
        audio = payload['conditioningAudio']
        audio['clips'] = group_audio(audio['clips'], start, end)
        if rows:
            if o.workspace_engine == 'shot_sequence':
                opts['sequenceId'] = segments[0].id
            for raw in rows:
                raw['render_group'] = 0
            payload['groupedSequence'] = dict(authoring=rows, workspaceType=source.get('workspaceType'))
        settings = payload.get('shotSequence', {})
        settings['shot_transitions'] = {key: value for key, value in settings.get('shot_transitions', {}).items()
                                        if key in ids}
        settings['strip_crops'] = {k: v for k, v in settings.get('strip_crops', {}).items()
                                   if k in ids or k == opts.get('sequenceId')}
        return payload, segments, opts, link, start, end, cached

    def export_group(self, group):
        from .file_dialogs import choose_document_save
        from .ui import project_library_path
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
        metadata = storage_paths.metadata(project_library_path(), o.current_project_id) if o.current_project_id else None
        o.start_disk_job(write_group_export, (path, payload, segments, group, metadata),
                         lambda _: o.record_export(path), lambda message: o.export_failed(path, message),
                         serialized=True)

    def insert_empty_after(self, group, shot_id=None):
        from .blend_timing import FPS
        from .empty_group import defaults

        o = self.owner
        sequence = o.workspace_engine == 'shot_sequence'
        rows = [i for i, item in enumerate(o.segments)
                if (item.id == shot_id if sequence and shot_id else item.render_group == group)]
        if o.ai_busy or (not rows and (o.segments or sequence)):
            return
        models, key, mode, seconds, count, frames = defaults(o.settings, o.workspace_definitions)
        if not key:
            o.statusBar().showMessage('Enable a MiniMax workspace to add an empty project group.', 6000)
            return
        row = rows[-1] + 1 if rows else 0
        o.finish_prompt_reviews()
        if sequence:
            o.grouped_sequence.ensure_authoring()
        else:
            o.store_render_group()
        # Group IDs also own attachments, renders and drafts. Only change display order.
        new = max([*o.render_groups(), *map(int, o.render_group_options)]) + 1 if rows else 0
        total = seconds * FPS
        length, extra = divmod(total, count)
        segments = [Segment('Text segment', '', '', 'text', 'text', '',
                            (length + (i < extra)) / FPS, render_group=new) for i in range(count)]
        if not rows:
            o.segments.extend(segments)
            o.refresh_timeline(0)
            o.mark_dirty()
            return
        workspace = copy.deepcopy(models[key])
        context = dict(projectType=key, workspaceDefinition=workspace, globalPrompt='', directorIntent='',
                       directionOptions=dict(requestedLength=seconds),
                       minimaxH3=dict(mode=workspace['engine'].removeprefix('minimax_'),
                                     prompt='', drafts={}, referenceImages=[]))
        overlap = 0 if mode == 'cut' else frames / FPS
        options = dict(context=context, requestedLength=seconds, requestedFrames=total,
                       blend=mode, blendLength=overlap, blendSide='source')
        o.render_group_options[str(new)] = options
        if sequence:
            # The sequence stores outgoing joins, while authored groups own incoming joins.
            previous = o.segments[row-1]
            shot = Segment(f'Group {row+1}', '', '', 'text', 'start', '', seconds,
                           render_group=new, shot_trimmed=True, media_duration_frames=total)
            options['sequenceId'] = shot.id
            joins = o.shot_sequence_settings.setdefault('shot_transitions', {})
            if row < len(o.segments) and previous.id in joins:
                joins[shot.id] = dict(joins[previous.id])
                joins[shot.id].pop('playback_frames', None)
            joins[previous.id] = dict(blend=mode, overlap=min(previous.duration, overlap), side='source')
            o.grouped_sequence.data['authoring'].extend(s.to_dict() for s in segments)
            o.segments.insert(row, shot)
        else:
            o.segments[row:row] = segments
            o.video_extensions = len(o.render_groups()) - 1
            o._active_render_group = new
            o.apply_render_group(context)
        o.refresh_timeline(row)
        if sequence:
            o.shot_sequence_panel.shots.setCurrentRow(row)
        o.mark_dirty()

    def insert_exports(self, projects, row):
        """Keep one independent attachment and prompt state per dropped group."""
        o = self.owner
        first = max(o.render_groups()) + 1 if o.segments else 0
        audio = o.audio_panel.records()
        offset = round(sum(o.grouped_sequence.display_durations()[:row]) * 24)
        inserted = []
        for group, (payload, segments, clips) in enumerate(projects, first):
            source, original = next(iter(payload['renderGroupOptions'].items()))
            options = copy.deepcopy(original)
            options.pop('projectLink', None)
            ids = {segment.id: uuid4().hex for segment in segments}
            for segment in segments:
                segment.id = ids[segment.id]
                segment.render_group = group
                segment.source_project_id = ''
            if o.workspace_engine == 'shot_sequence':
                rows = o.grouped_sequence.data.setdefault('authoring', [])
                for segment in segments:
                    segment.render_group = group
                    raw = segment.to_project_dict()
                    if getattr(segment, '_archive_source', None):
                        raw['archiveOriginal'] = segment._archive_source
                    rows.append(raw)
                clip = options.get('clip') or {}
                segments = [Segment(f'Group {group+1}', clip.get('path', ''), clip.get('preview_path', ''),
                                    'video' if clip.get('path') else 'text', render_group=group,
                                    duration=clip.get('duration') or sum(s.duration for s in segments),
                                    trim_start=clip.get('trim_start', 0), shot_trimmed=True,
                                    id=uuid4().hex,
                                    media_duration_frames=clip.get('media_duration_frames'))]
                segments[0]._media_digest = clip.get('mediaDigest', '')
            context = options.setdefault('context', o.capture_render_group())
            for field in CONTEXT:
                if field in payload:
                    context[field] = copy.deepcopy(payload[field])
            old = options.get('sequenceId')
            options['sequenceId'] = segments[0].id if o.workspace_engine == 'shot_sequence' else ids.get(old, uuid4().hex)
            o.combined_sources.extend(remap_state(payload.get('combinedSources', []), ids))
            crop = payload.get('shotSequence', {}).get('strip_crops', {}).get(old)
            if crop:
                o.shot_sequence_settings.setdefault('strip_crops', {})[options['sequenceId']] = crop
            o.render_group_options[str(group)] = options
            for name, state in payload.get('promptTemplateStates', {}).items():
                if name.endswith(f':{source}'):
                    o.prompt_template_states[name.rsplit(':', 1)[0]+f':{group}'] = remap_state(state, ids)
            cached = payload.get('videoRenderCache', {}).get(source)
            if cached and payload.get('groupExport'):
                o.video_render_cache[str(group)] = cached
            audio.extend(dict(c, id=uuid4().hex, start_frame=offset+c['start_frame']) for c in clips)
            offset += round(sum(s.duration for s in segments)*24)
            inserted.extend(segments)
        o.segments[row:row] = inserted
        o.video_extensions = max(0, len(o.render_groups()) - 1)
        o.audio_panel.set_project(audio, o.audio_panel.enabled.isChecked())
        o.mark_dirty()
        o.refresh_timeline(row)
        o.statusBar().showMessage(f'Imported {len(projects)} project group(s)', 6000)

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
            from .project_archive import opening_rows
            authoring = opening_rows(payload)
            if authoring is not payload['frames']:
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
                    projectPath=str(storage_paths.archive(root, ident)), segmentCount=len(segments), duration=(end-start)/24)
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
        audio_ids = set(options.get('projectLink', {}).get('audioIds', ()))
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
        local_path = storage_paths.archive(project_library_path(), link['id'])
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

    def install(self, link, group, payload, segments, audio, ancestors, *, detached=False, recovery=False):
        o = self.owner
        o.store_render_group()
        existing = group is not None
        if not existing:
            group = max(o.render_groups())+1 if o.segments else 0
        key = str(group)
        options = o.render_group_options.setdefault(key, {})
        if recovery:
            # Retain the destination slot and its boundaries. Never import links,
            # revision counters or audio ownership from a different project.
            options = {name:options[name] for name in (
                'projectLink','sequenceId','blend','blendLength','blendSide','context',
                'attachmentRevision','dependencyRevision','recoveredAudioIds'
            ) if name in options}
            o.render_group_options[key] = options
        if detached:
            source_options = payload.get('renderGroupOptions', {})
            if len(source_options) == 1:
                incoming = copy.deepcopy(next(iter(source_options.values())))
                for name in ('projectLink', 'sequenceId', 'blend', 'blendLength', 'blendSide',
                             'playbackAlignment', 'importedAudioIds', 'context'):
                    incoming.pop(name, None)
                if recovery:
                    for name in ('attachmentRevision','dependencyRevision','recoveredAudioIds'):
                        incoming.pop(name,None)
                options.update(incoming)
        row = next((i for i,s in enumerate(o.segments) if s.render_group == group), len(o.segments))
        start = round(24*sum(s.duration for s in o.segments[:row]))
        selected = o.current_segment()
        def mapped(ident):
            return uuid5(NAMESPACE_URL, link['instance']+'/'+ident).hex
        if not segments:
            segments = [Segment('Empty linked project', '', '', 'text', duration=1/24, id='empty')]
        ids = {segment.id: mapped(segment.id) for segment in segments}
        for segment in segments:
            segment.id = ids[segment.id]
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
        old_ids = set(options.get('projectLink', {}).get('audioIds', ()))
        if recovery:
            old_ids.update(options.pop('recoveredAudioIds', ()))
        tracks = [c for c in o.audio_panel.records() if c['id'] not in old_ids]
        if recovery:
            # Independent timeline strips can span multiple groups. Leave them in place.
            retained = {c['id'] for c in tracks}
            audio = [c for c in audio if c['id'] not in retained]
        added = [dict(c, id=mapped(c['id']), start_frame=start+c['start_frame']) for c in audio]
        if recovery and added:
            options['recoveredAudioIds'] = [c['id'] for c in added]
        if added or old_ids:
            if recovery:
                o.audio_panel.set_project(tracks+added, o.audio_panel.enabled.isChecked(), o.audio_panel.track_modes.copy())
            else:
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
        options.update(context=context, requestedLength=length, timelineLengthEdited=True)
        # Copied rows and audio are ordinary timeline content. Only a live
        # link owns a projection or follows the source project's audio.
        for name in ('importedAuthoring', 'importedAudioIds', 'dismissedH3Frames'):
            options.pop(name, None)
        if not detached:
            options['projectLink'] = dict(link, ancestors=sorted(ancestors), audioIds=[c['id'] for c in added])
        else:
            options.pop('projectLink', None)
            for name in ('playbackAlignment', 'authoringOriginal', 'attachedVideoOnly'):
                options.pop(name, None)
            source_groups = payload.get('renderGroupOptions', {})
            options['requestedFrames'] = round(length * 24)
            if len(source_groups) == 1:
                source_key = next(iter(source_groups))
                for name, value in payload.get('promptTemplateStates', {}).items():
                    if name.endswith(f':{source_key}'):
                        o.prompt_template_states[name.rsplit(':', 1)[0]+f':{group}'] = remap_state(value, ids)
        options['attachmentRevision'] = options.get('attachmentRevision', 0) + 1
        o.video_render_cache.pop(key, None)
        o._video_preview_cache.pop(o.video_preview_key(), None)
        o._video_block_frames.get(o.video_preview_key(), {}).pop(key, None)
        clip = payload.get('library', {}).get('previewVideoPath')
        source_options = payload.get('renderGroupOptions', {})
        options['clip'] = {'path':clip, 'duration':length} if clip else {}
        if len(source_options) == 1:
            source_group = next(iter(source_options.values()))
            if (source_group.get('clip') or {}).get('path'):
                options['clip'] = copy.deepcopy(source_group['clip'])
        if sequence:
            shot = next((s for s in o.segments if s.render_group == group), None)
            if shot:
                clip = options['clip']
                shot.duration = clip.get('duration') or length
                shot.trim_start = int(clip.get('trim_start') or 0)
                shot._media_digest = clip.get('mediaDigest', '')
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
