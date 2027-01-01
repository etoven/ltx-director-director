"""Project-owned clip attachments and reversible authoring/sequence projections."""
import copy
from pathlib import Path
from uuid import uuid4
from PySide6.QtCore import QObject, QPoint, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget
from .models import Segment
from .blend_timing import DEFAULT_SECONDS


class CacheCoverage(QWidget):
    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.ranges = []
        self.setFixedHeight(5)
        self.setToolTip('Green: cached video · Red: missing or rebuilding')

    def set_coverage(self, ranges):
        spans = []
        for start, end, ready in ranges:
            if spans and spans[-1][1] == start and spans[-1][2] == ready:
                spans[-1] = (spans[-1][0], end, ready)
            else:
                spans.append((start, end, ready))
        if spans != self.ranges:
            self.ranges = spans
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.owner.workspace_engine == 'shot_sequence':
            shots = self.owner.shot_sequence_panel.shots
            viewport = shots.viewport()
            origin = self.mapFromGlobal(viewport.mapToGlobal(QPoint())).x() + shots.LEFT
            def x_at(seconds):
                return origin + seconds * shots.scale - shots.horizontalScrollBar().value()
        else:
            ruler = self.owner.ruler
            viewport = self.owner.timeline.viewport()
            origin = self.mapFromGlobal(ruler.mapToGlobal(QPoint())).x()
            def x_at(seconds):
                return origin + ruler.x_at(seconds)
        left = self.mapFromGlobal(viewport.mapToGlobal(QPoint())).x()
        painter.setClipRect(left, 0, viewport.width(), self.height())
        for start, end, ready in self.ranges:
            x, right = round(x_at(start)), round(x_at(end))
            if right > x:
                painter.fillRect(x, 0, right-x, self.height(), QColor('#45c894' if ready else '#db6569'))


class GroupedSequence(QObject):
    def __init__(self, owner):
        super().__init__(owner);self.owner=owner;self.shots=[];self.data={};self.timeline_active=False;self.busy=False
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(180)
        self.timer.timeout.connect(self.refresh)
        panel=owner.project_preview_panel
        owner.shot_sequence_panel.shots.items.currentRowChanged.connect(self.select_sequence_group)
        panel.play.clicked.disconnect(panel.toggle_playback)
        panel.play.clicked.connect(self.play_group)
        panel.video.play_requested.disconnect(panel.toggle_playback)
        panel.video.play_requested.connect(self.play_group)
        panel.fullscreen_window.play.clicked.disconnect(panel.toggle_playback)
        panel.fullscreen_window.play.clicked.connect(self.play_group)
    @property
    def enabled(self):
        return self.owner.workspace_engine.startswith('minimax') or bool(self.data.get('authoring'))
    def select_sequence_group(self,row):
        if (self.owner.workspace_engine=='shot_sequence' and not self.owner.shot_sequence_panel._populating
                and 0<=row<len(self.owner.segments)):
            self.owner._active_render_group=self.owner.segments[row].render_group

    def record(self):
        if self.owner.workspace_engine=='shot_sequence' and self.data.get('authoring'):self.from_sequence()
        return copy.deepcopy(self.data)
    def load(self,record):
        self.timer.stop();self.timeline_active=False;self.data=copy.deepcopy(record or {});self.shots=[]
    def changed(self):
        if not self.busy and not self.owner._loading and self.enabled:self.timer.start()
    def refresh(self):
        o=self.owner
        if self.busy or o._loading or not self.enabled or not o.segments:return
        self.busy=True
        try:
            if o.workspace_engine=='shot_sequence':
                self.from_sequence();return
            self.shots=self.project_shots()
            panel=o.shot_sequence_panel
            panel.refresh()
            self.warning()
            o.update_timeline_layout()
        finally:self.busy=False
    def clip_length(self, group, segments, clip):
        owner = self.owner
        options = owner.render_group_options.get(str(group), {})
        authored = sum(segment.duration for segment in segments)
        length = authored if options.get('timelineLengthEdited') else float(
            clip.get('duration') or owner.render_group_duration(group))
        # Alignment only changes the overlap. Never expose model padding or
        # shorten today's Out point to an old alignment's source_end_frame.
        if authored and owner.render_group_definition(group).get('engine') == 'minimax_references':
            length = min(length, authored)
        return max(1, round(length * 24)) / 24

    def project_shots(self):
        o=self.owner;shots=[];ids=[]
        for group,segments in o.render_groups().items():
            options=o.render_group_options.setdefault(str(group),{})
            ident=options.setdefault('sequenceId',str(uuid4()));ids.append(ident)
            clip = copy.deepcopy(options.get('clip', o.video_render_cache.get(str(group), {}).get('result', {})) or {})
            uploaded=None
            if not clip.get('path') and ('clip' not in options or options.get('attachedVideoOnly')):
                # Older imported groups retain the movie on their authored
                # sequence, without a generated-render attachment record.
                if len(segments)==1 and segments[0].kind=='video' and segments[0].media_path:
                    uploaded=segments[0]
                    clip=dict(path=uploaded.media_path,preview_path=uploaded.preview_path,
                        duration=uploaded.duration,trim_start=int(uploaded.trim_start or 0),
                        media_duration_frames=uploaded.media_duration_frames)
            path=clip.get('path','')
            if clip and 'clip' not in options and uploaded is None:options['clip']=clip
            duration = self.clip_length(group, segments, clip)
            shot=Segment(options.get('groupName') or f'Group {list(o.render_groups()).index(group)+1}',path,clip.get('preview_path',''),
                'video' if path else 'text','start','',duration,
                media_duration_frames=clip.get('media_duration_frames') or max(1,round((clip.get('source_duration') or duration)*24)),
                trim_start=int(clip.get('trim_start',0)),id=ident,render_group=group,shot_trimmed=True)
            shot._media_digest = clip.get('mediaDigest', '')
            if uploaded is not None:
                if getattr(uploaded,'_archive_source',None):shot._archive_source=uploaded._archive_source
                shot._media_digest=getattr(uploaded,'_media_digest',shot._media_digest)
            shots.append(shot)
        transitions={}
        groups=list(o.render_groups())
        for index,shot in enumerate(shots[:-1]):
            transitions[shot.id]=o.extension_transition(groups[index+1])
        o.shot_sequence_settings={**o.shot_sequence_settings,'shot_transitions':transitions}
        return shots
    def switch(self, before, after):
        o=self.owner
        o.project_preview_panel.fullscreen_window.reject()
        o.project_preview_panel.player.pause()
        o.project_preview_panel.release_memory_video()
        o.shot_sequence_panel.deactivate()
        self.timeline_active=False
        if after=='shot_sequence' and before!='shot_sequence' and (before.startswith('minimax') or o.video_extensions):
            o.store_render_group()
            self.data['authoring']=[{**s.to_dict(),**({'archiveOriginal':list(s._archive_source)} if getattr(s,'_archive_source',None) else {})} for s in o.segments]
            self.data['workspaceType']=o.project_type
            o.segments=self.project_shots()
        elif before=='shot_sequence' and after!='shot_sequence':
            self.ensure_authoring()
            o.segments=[]
            for raw in self.data.get('authoring', []):
                segment=Segment.from_dict(raw)
                if raw.get('archiveOriginal'):segment._archive_source=tuple(raw['archiveOriginal'])
                o.segments.append(segment)
            o.video_extensions=max(0,len(o.render_groups())-1)
            if o._active_render_group not in o.render_groups():
                o._active_render_group = next(iter(o.render_groups()), 0)
    def ensure_authoring(self):
        o = self.owner
        if not self.data.get('authoring') and o.segments:
            rows=[]
            for index,shot in enumerate(o.segments):
                shot.render_group=index
                o.render_group_options[str(index)]={'sequenceId':shot.id,'requestedLength':shot.duration,'clip':dict(path=shot.media_path,preview_path=shot.preview_path,duration=shot.duration,trim_start=int(shot.trim_start or 0),media_duration_frames=shot.media_duration_frames)}
                row=shot.to_dict();row.update(kind='text',role='text',media_path='',preview_path='',render_group=index)
                rows.append(row)
            self.data['authoring']=rows
        self.from_sequence()

    def from_sequence(self):
        o=self.owner
        if not self.data.get('authoring'):return
        original=self.data['authoring'];by_group={}
        for raw in original:by_group.setdefault(raw.get('render_group',0),[]).append(raw)
        seen=set();rebuilt=[];next_group=max([int(k) for k in o.render_group_options]+[0])+1
        previous=None
        for shot in o.segments:
            group=shot.render_group
            options=o.render_group_options.get(str(group),{})
            if group in seen or options.get('sequenceId')!=shot.id:
                split=shot.media_path==options.get('clip',{}).get('path')
                template=copy.deepcopy(by_group.get(group,[])) if split else []
                options=copy.deepcopy(options);group=next_group;next_group+=1;shot.render_group=group
                if not split:
                    options.pop('authoringOriginal',None)
                    context=options.get('context',{})
                    context['globalPrompt']=''
                    context.get('minimaxH3',{})['prompt']=''
                for raw in template:raw['id']=str(uuid4());raw['render_group']=group
                by_group[group]=template
                o.render_group_options[str(group)]=options
            seen.add(group);options['sequenceId']=shot.id
            old_clip=options.get('clip',{})
            options['clip']={**old_clip,**dict(path=shot.media_path,mediaDigest=getattr(shot,'_media_digest',old_clip.get('mediaDigest','')),duration=shot.duration,trim_start=int(shot.trim_start or 0),media_duration_frames=shot.media_duration_frames,preview_path=shot.preview_path)}
            if old_clip and (shot.trim_start or round(shot.duration * 24) != round((old_clip.get('duration') or 0) * 24)):
                options['clip']['explicitTrim'] = True
            o.render_group_options[str(group)]=options
            if previous is not None:
                join=o.shot_sequence_settings.get('shot_transitions',{}).get(previous.id,{})
                options.update(blend=join.get('blend','perceptual_crossfade'),blendLength=join.get('overlap',DEFAULT_SECONDS),blendSide=join.get('side','source'))
                if 'playback_frames' not in join:
                    options.pop('playbackAlignment', None)
                if 'playback_frames' in join and join.get('blend')!='cut':
                    options['blendLength'] = join['playback_frames'] / 24
                    from .timeline_alignment import media_stamp
                    source=o.render_group_options[str(previous.render_group)]['clip']
                    options['playbackAlignment']=dict(frames=int(join['playback_frames']),
                        source_end_frame=int(previous.trim_start or 0)+round(previous.duration*24),
                        sourceGroup=previous.render_group,sourceStamp=media_stamp(previous.media_path),
                        destinationStamp=media_stamp(shot.media_path),sourceTrim=int(previous.trim_start or 0),
                        destinationOriginalTrim=options.get('playbackAlignment',{}).get('destinationOriginalTrim',int(shot.trim_start or 0)),
                        destinationTrim=int(shot.trim_start or 0),sourceDigest=source.get('mediaDigest'),
                        destinationDigest=options['clip'].get('mediaDigest'),blendLength=options['blendLength'],
                        blendSide=options['blendSide'])
            rows=by_group.get(group) or [Segment(shot.name,'','','text','text','',shot.duration,render_group=group).to_dict()]
            rows=copy.deepcopy(rows)
            total=sum(float(raw.get('duration',0)) for raw in rows)
            if total and abs(total-shot.duration)>1e-5:
                options.setdefault('authoringOriginal',copy.deepcopy(rows))
                for raw in rows:raw['duration']=float(raw['duration'])*shot.duration/total
                rows[-1]['duration']+=shot.duration-sum(raw['duration'] for raw in rows)
            options['requestedLength']=shot.duration
            options.pop('timelineLengthEdited', None)
            options.get('context',{}).setdefault('directionOptions',{})['requestedLength']=shot.duration
            rebuilt.extend(rows);previous=shot
        self.data['authoring']=rebuilt
        if o._active_render_group not in seen and seen:o._active_render_group=o.segments[0].render_group
        o.video_extensions=max(0,len(seen)-1)
    def display_durations(self, *, card_starts=None):
        """Keep playback starts independent of which card owns the shared pixels."""
        o=self.owner
        if o.workspace_engine=='shot_sequence' or not self.enabled:return [s.duration for s in o.segments]
        from .shot_sequence import FPS, overlaps
        groups = o.render_groups()
        keys = list(groups)
        lengths = []
        for group in keys:
            options = o.render_group_options.get(str(group), {})
            clip = options.get('clip', o.video_render_cache.get(str(group), {}).get('result', {})) or {}
            length = self.clip_length(group, groups[group], clip)
            lengths.append(max(1, round(length * FPS)))
        transitions = [o.extension_transition(key) for key in keys[1:]]
        joins, _ = overlaps([{'frames': n} for n in lengths], transitions)
        values = []
        # Only the card layout moves the divider to the selected side.
        # Playback, the ruler's clock and the group bars keep the full overlap.
        first = 0
        edge = 0
        for i, (key, segments) in enumerate(groups.items()):
            frames = lengths[i]
            overlap = joins[i] if i < len(joins) else 0
            following = first + frames - overlap
            boundary = following
            if card_starts is not None:
                card_starts[key] = first
                if overlap and transitions[i]['side'] == 'source':
                    boundary += overlap
            # A short middle group may lie entirely under its neighbours.
            boundary = max(edge, boundary)
            authored = sum(segment.duration for segment in segments)
            cursor = first
            for segment in segments:
                stop = cursor + frames * segment.duration / authored
                values.append(max(0., min(boundary, stop) - max(edge, cursor)) / FPS)
                cursor = stop
            edge, first = boundary, following
        return values

    def selected_clip(self):
        return self.owner.render_group_options.get(str(self.owner._active_render_group),{}).get('clip',{})
    def show_group(self):
        o=self.owner
        # Editor selection must not replace a running sampler's live preview.
        if o.project_preview_panel._rendering or o._preview_is_pinned():return
        clip=self.selected_clip()
        if self.timeline_active:o.audio_panel.transport.pause()
        self.timeline_active=False
        if clip.get('path'):
            o.timeline_preview.restore_preview_audio()
            from .blend_conditioning import group_crop
            if o.workspace_engine != 'shot_sequence' and group_crop(o,o._active_render_group):
                # A raw player URL would bypass the sequence effect.
                self.refresh()
                panel = o.shot_sequence_panel
                for shot, span in zip(self.shots, panel.shots.clips):
                    if shot.render_group == o._active_render_group:
                        self.activate_timeline(span['start'] + span['overlap'])
                        return
            o.project_preview_panel.set_project(o.render_group_options.get(str(o._active_render_group),{}).get('groupName') or f'Group {o._active_render_group+1}',clip['path'])
    def play_group(self):
        o=self.owner

        if o.project_preview_panel._rendering:
            o.activate_editing_preview()
            o.audio_panel.seek(o.audio_panel.transport.position)
        cast = getattr(o, 'cast_preview', None)
        if cast and cast.command('toggle'):
            return
        if o.shot_sequence_panel.owns_preview:
            o.shot_sequence_panel.toggle_sequence_playback()
        elif getattr(o, '_editing_preview', False):
            o.audio_panel.toggle_play()
        else:
            o.project_preview_panel.toggle_playback()
    def activate_timeline(self,seconds,playing=False, *, audible=False):
        o=self.owner
        if o.project_preview_panel._rendering:return
        panel=o.shot_sequence_panel
        self.timeline_active=True
        panel._active=True;panel._pending_position=round(seconds*1000);panel._desired_playing=playing
        if panel._plan is None or self.timer.isActive():
            self.timer.stop()
            self.refresh()
        if panel._plan is None:
            o.audio_panel.transport.seek(round(seconds*1000))
            return
        panel.seek_cached_position(round(seconds*1000), audible=audible)
        if panel._available_frames and o.project_preview_panel._memory_preview:
            if playing and not panel._waiting_position and not panel._installing:
                o.project_preview_panel.player.play()
        else:
            panel.request_cached_preview()
        o.project_preview_dock.show()
    def warning(self):
        o=self.owner
        if hasattr(o,'keyframes_audio_warning'):
            o.keyframes_audio_warning.setVisible(o.workspace_engine=='minimax_frames' and bool(o.video_extensions) and not self.data.get('audioWarningDismissed'))
