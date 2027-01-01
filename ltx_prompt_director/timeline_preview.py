"""Coalesced timeline scrubbing: rendered audio/video, then conditioning media."""
from __future__ import annotations
import copy
from pathlib import Path
from functools import lru_cache
import av
from PySide6.QtCore import QObject,QTimer,Qt
from PySide6.QtGui import QImageReader
from .audio_scrub import AudioScrubber
from .missing_media import segment_source


def segment_at(segments,seconds):
    if not segments:return None,0.,0.
    total=sum(segment.duration for segment in segments)
    seconds=max(0.,min(float(seconds),max(0.,total-1/24)))
    start=0.
    for segment in segments:
        if seconds<start+segment.duration:return segment,seconds-start,start
        start+=segment.duration
    return segments[-1],max(0.,segments[-1].duration-1/24),start-segments[-1].duration


def movie_duration(path):
    try:
        stat=Path(path).stat()
        return _movie_duration(str(path),stat.st_size,stat.st_mtime_ns)
    except OSError:return 0.


@lru_cache(maxsize=64)
def _movie_duration(path,size,modified):
    try:
        with av.open(str(path)) as media:
            stream=media.streams.video[0]
            return float(stream.duration*stream.time_base) if stream.duration is not None else float(media.duration/av.time_base)
    except (OSError,ValueError,av.FFmpegError,IndexError,TypeError):return 0.


def resolve_preview(segments,seconds,final_path='',block_cache=None,provenance=None):
    """Runs off the UI thread, including archive extraction and image decoding."""
    segment,local,start=segment_at(segments,seconds)
    if segment is None:return {'kind':'empty'}
    seconds=start+local
    valid_blocks=None
    if provenance is not None:
        from .render_groups import input_stamp
        groups={}
        for item in segments:groups.setdefault(item.render_group,[]).append(item)
        stamps={str(group):input_stamp(items,provenance['contexts'].get(str(group),{})) for group,items in groups.items()}
        if provenance.get('finalStamps')!=stamps or provenance.get('finalBlends')!=provenance.get('blends'):final_path=''
        valid_blocks=set();prefix=True
        for group in groups:
            prefix=prefix and (block_cache or {}).get(str(group),{}).get('inputStamp')==stamps[str(group)]
            if prefix:valid_blocks.add(str(group))
    if final_path and Path(final_path).is_file() and seconds<movie_duration(final_path):
        return dict(kind='rendered',path=final_path,position=round(seconds*1000),name='Rendered sequence')
    cache=(block_cache or {}).get(str(segment.render_group),{})
    result=cache.get('result',{})
    path=result.get('path','')
    group_start=sum(item.duration for item in segments[:segments.index(segment)] if item.render_group!=segment.render_group)
    if path and (valid_blocks is None or str(segment.render_group) in valid_blocks) and Path(path).is_file() and seconds-group_start<movie_duration(path):
        return dict(kind='rendered',path=path,position=round((seconds-group_start)*1000),name='Rendered block')
    if segment.kind=='text':return dict(kind='text',text=segment.prompt or segment.name,name=segment.name)
    if segment.kind=='image':
        from .project_archive import materialize_source
        from zipfile import BadZipFile
        try:
            path = materialize_source(segment)
        except (OSError, KeyError, BadZipFile):
            path = None
        if not path or not Path(path).is_file():
            path = segment.preview_path or str(segment_source(segment))
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull() and segment.preview_path and segment.preview_path != path:
            path = segment.preview_path
            image = QImageReader(path).read()
        if image.isNull():raise ValueError('Conditioning image is unavailable: '+segment.name)
        stat=Path(path).stat()
        return dict(kind='image',image=image,name=segment.name,identity=(str(path),stat.st_size,stat.st_mtime_ns))
    path=str(segment_source(segment))
    return dict(kind='video',path=path,position=round(((segment.trim_start or 0)/24+local)*1000),name=segment.name)


class TimelinePreviewController(QObject):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.panel=owner.project_preview_panel
        self.scrubber=AudioScrubber(self.panel.player,self)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(40)
        self.timer.timeout.connect(self._resolve)
        self.serial=0;self.epoch=0;self.worker=False;self.latest=0.
        self.resolved_segment = None
        self.pending_seek=None;self.dragging=False;self.queued=False
        self.static_key=None;self.from_audio=False;self.audio_seek_audible=True;self.follow_playback=False;self.audio_muted_before=None;self.syncing_audio=False
        owner.audio_panel.transport.playing_changed.connect(self.audio_play_state)
        owner.audio_panel.transport.position_changed.connect(self.audio_position)
        self.panel.player.mediaStatusChanged.connect(self._media_ready, Qt.ConnectionType.QueuedConnection)
        owner.ruler.scrub_started.connect(self.begin)
        owner.ruler.scrub_requested.connect(self.seek)
        owner.ruler.scrub_finished.connect(self.end)
        slider = self.panel.seek
        slider.seek_requested.disconnect(self.panel.seek_to)
        slider.seek_requested.connect(self.seek_player)
        slider.scrub_started.connect(self.begin_player)
        slider.scrub_finished.connect(self.end_player)

    def scope(self):
        return self.owner.workspace_revision,self.owner.current_project_id,self.owner.project_type,self.owner._edit_serial

    def begin(self):
        if self.owner.workspace_engine=='shot_sequence':return
        self.dragging=True
        if self.owner.grouped_sequence.enabled:
            self.scrubber.cancel()
            self.owner.shot_sequence_panel.begin_sequence_scrub()
            return
        if not self.panel._rendering and not self.owner.audio_panel.transport.playing:
            self.scrubber.begin()

    def end(self):
        self.dragging=False;self.scrubber.end()
        if self.owner.grouped_sequence.enabled:
            self.owner.shot_sequence_panel._audio_scrub.end()

    def cancel(self):
        self.serial+=1;self.epoch+=1;self.timer.stop();self.pending_seek=None;self.dragging=False;self.queued=False;self.scrubber.cancel()
        self.static_key=None;self.follow_playback=False;self.media_offset=None
        self.resolved_segment = None
        self.restore_preview_audio()
        if self.owner.ruler._scrubbing:self.owner.ruler._scrubbing=False;self.owner.ruler.releaseMouse()

    def restore_preview_audio(self):
        if self.audio_muted_before is None:
            return
        cast = getattr(self.owner, 'cast_preview', None)
        if cast is not None and cast.restore_mute is not None:
            # Casting owns the active mute until the receiver disconnects.
            cast.restore_mute = self.audio_muted_before
        else:
            self.panel.audio.setMuted(self.audio_muted_before)
        self.audio_muted_before = None

    def begin_player(self):
        sequence = self.owner.shot_sequence_panel
        if sequence.owns_preview:
            sequence.begin_sequence_scrub()
        elif not self.panel._rendering and self.panel.duration > 0 and self.panel.player.source().isLocalFile():
            self.scrubber.begin()

    def end_player(self):
        self.owner.shot_sequence_panel._audio_scrub.end()
        self.scrubber.end()

    def seek_player(self,position):
        cast = getattr(self.owner, 'cast_preview', None)
        offset = (getattr(self, 'media_offset', None) or 0) if getattr(self.owner, '_editing_preview', False) else 0
        if cast and position >= offset and cast.command('seek', (position - offset) / 1000):
            return
        if self.owner.shot_sequence_panel.owns_preview:
            self.owner.shot_sequence_panel.scrub_sequence(position)
            return
        if getattr(self.owner, '_editing_preview', False):
            self.seek(position / 1000)
            return
        if self.panel.latent_player.active:
            self.panel.seek_to(position)
            return
        if self.panel._rendering or self.panel.duration<=0 or not self.panel.player.source().isLocalFile():return
        self.panel._initial_media_pending=False
        self.scrubber.seek(position)

    def audio_play_state(self,playing):
        if getattr(self.owner, '_editing_preview', False) and not self.panel._memory_preview:
            from PySide6.QtMultimedia import QMediaPlayer
            state = QMediaPlayer.PlaybackState.PlayingState if playing else QMediaPlayer.PlaybackState.PausedState
            self.panel.playback_changed(state)
        grouped=getattr(self.owner,'grouped_sequence',None)
        if grouped and grouped.enabled and self.owner.workspace_engine!='shot_sequence':
            if playing and not grouped.timeline_active:
                grouped.activate_timeline(self.owner.audio_panel.transport.position/1000, True)
            elif not playing and grouped.timeline_active:
                self.panel.player.pause()
            return
        if self.owner.workspace_engine=='shot_sequence':return
        if playing:
            if self.audio_muted_before is None:self.audio_muted_before=self.panel.audio.isMuted()
            self.seek(self.owner.audio_panel.transport.position/1000,from_audio=True)
        else:
            self.resolved_segment = None
            if self.follow_playback:self.panel.player.pause()
            self.follow_playback=False
            self.restore_preview_audio()

    def audio_position(self,position):
        grouped=getattr(self.owner,'grouped_sequence',None)
        if grouped and grouped.timeline_active:return
        if self.owner.audio_panel.transport.playing and not self.syncing_audio:self.seek(position/1000,from_audio=True,clock_tick=True)

    def seek_audio(self,position,audible):
        self.audio_seek_audible=audible
        self.seek(position/1000,from_audio=True)

    def seek(self,seconds,from_audio=False, *, clock_tick=False):
        if self.owner.workspace_engine == 'shot_sequence':return
        grouped = getattr(self.owner, 'grouped_sequence', None)
        if grouped and grouped.enabled:
            self.owner.activate_editing_preview()
            self.from_audio = from_audio
            audible = self.audio_seek_audible if from_audio else not clock_tick
            grouped.activate_timeline(seconds, self.owner.audio_panel.transport.playing, audible=audible)
            return
        self.owner.activate_editing_preview()
        cast = getattr(self.owner, 'cast_preview', None)
        if cast and not clock_tick and getattr(self, 'media_offset', None) is not None:
            target = seconds - self.media_offset / 1000
            if 0 <= target <= self.panel.player.duration() / 1000 and cast.command('seek', target):
                return
        self.from_audio=from_audio
        self.latest=max(0.,min(float(seconds),self.owner.total_duration()))
        if not from_audio:
            self.audio_seek_audible=True
            self.syncing_audio=True
            try:self.owner.audio_panel.transport.seek(round(self.latest*1000),audible=True)
            finally:self.syncing_audio=False
        self.owner.ruler.set_playhead(self.latest)
        if clock_tick:
            segment = segment_at(self.owner.segments, self.latest)[0]
            key = (self.scope(), segment.id) if segment else None
            if key is not None and key == self.resolved_segment:
                # The local decoder is already running. Only correct appreciable drift.
                if self.follow_playback and self.media_offset is not None and self.pending_seek is None:
                    position = round(self.latest * 1000) - self.media_offset
                    if abs(self.panel.player.position() - position) > 300 and 0 <= position < self.panel.player.duration():
                        self.panel.player.setPosition(position)
                return
        else:
            self.resolved_segment = None
        self.serial += 1
        self.queued = True
        if not self.worker and not self.timer.isActive():self.timer.start()

    def _resolve(self):
        if self.worker or not self.owner.segments:return
        self.worker=True;self.queued=False;serial=self.serial;epoch=self.epoch;scope=self.scope();seconds=self.latest
        value=self.owner._video_preview_cache.get(self.owner.video_preview_key(),{})
        meta=self.owner.current_library_metadata() or {}
        final=value.get('path','') if value.get('kind')=='final' else meta.get('previewVideoPath','')
        self.owner.store_render_group()
        provenance=dict(contexts={key:{**copy.deepcopy(options.get('context',{})), 'output':self.owner.project_output()} for key,options in self.owner.render_group_options.items()},
            finalStamps=value.get('groupStamps',meta.get('previewGroupStamps')),
            finalBlends=value.get('blendSettings',meta.get('previewBlendSettings')),
            blends=[self.owner.extension_transition(group) for group in list(self.owner.render_groups())[1:]])
        if not provenance['finalStamps'] and not self.owner.project_dirty:provenance=None
        args=(copy.deepcopy(self.owner.segments),seconds,final,copy.deepcopy(self.owner.video_render_cache),provenance)
        def finish(result=None,error=None):
            self.worker=False
            current=scope==self.scope() and epoch==self.epoch and not self.panel._rendering
            before=segment_at(args[0],seconds)[0];now=segment_at(self.owner.segments,self.latest)[0]
            same=before is not None and now is not None and before.id==now.id
            if current and (serial==self.serial or same and abs(seconds-self.latest)<.2):
                if result:
                    self.show(result, seconds)
                    if self.owner.audio_panel.transport.playing and now is not None:
                        self.resolved_segment = (scope, now.id)
                        self.queued = False
                elif error:self.owner.statusBar().showMessage(str(error),5000)
            if self.queued and not self.panel._rendering:self.timer.start()
        self.owner.start_disk_job(resolve_preview,args,lambda value:finish(value),lambda error:finish(error=error),allow_close_on_error=True)

    def show(self,result, resolved_seconds=None):
        kind=result['kind']
        if kind=='empty':return
        self.owner.project_preview_dock.show()
        self.owner.project_preview_dock.raise_()
        self.panel.duration_changed(round(self.owner.total_duration() * 1000))
        self.panel.position_changed(round(self.latest * 1000))
        self.panel.play.setEnabled(True)
        if kind=='text':
            self.media_offset = None
            key=('text',result['name'],result['text'])
            if self.static_key==key and not self.panel.condition_text.isHidden():return
            self.static_key=key
            self.pending_seek=None;self.scrubber.cancel()
            self.panel.show_conditioning_text(result['name'],result['text'])
            self.refresh_transport();return
        if kind=='image':
            self.media_offset = None
            key=('image',result['name'],result.get('identity',result['image'].cacheKey()))
            if self.static_key==key and not self.panel.latent_image.isHidden():return
            self.static_key=key
            self.pending_seek=None;self.scrubber.cancel()
            self.panel.show_static_image('Conditioning image · '+result['name'],result['image'])
            self.refresh_transport();return
        self.static_key=None
        rendered=kind=='rendered'
        self.follow_playback=self.owner.audio_panel.transport.playing
        conditioning_audio=self.owner.audio_panel.transport.enabled and any(not clip.muted for clip in self.owner.audio_panel.clips)
        audible=rendered and (not self.from_audio or (self.audio_seek_audible or self.follow_playback) and not conditioning_audio)
        if self.follow_playback:
            if self.audio_muted_before is None:self.audio_muted_before=self.panel.audio.isMuted()
            self.panel.audio.setMuted(not rendered or conditioning_audio or bool(self.audio_muted_before))
        name=result['name'] if rendered else 'Conditioning video · '+result['name']
        position=result['position'];path=result['path']
        self.media_offset = round((self.latest if resolved_seconds is None else resolved_seconds) * 1000) - position
        current=self.panel.pending_preview_path==path and self.panel.player.source().toLocalFile()==path
        self.pending_seek=(path,position,audible)
        if not current:self.panel.set_project(name,path)
        else:self.panel.title.setText(name)
        from PySide6.QtMultimedia import QMediaPlayer
        if current and self.panel.player.mediaStatus() in {QMediaPlayer.MediaStatus.LoadedMedia,QMediaPlayer.MediaStatus.BufferedMedia,QMediaPlayer.MediaStatus.BufferingMedia}:self._apply_seek()

    def refresh_transport(self):
        self.panel.duration_changed(round(self.owner.total_duration() * 1000))
        self.panel.position_changed(round(self.latest * 1000))
        self.panel.play.setEnabled(True)
        self.panel.stop.setEnabled(True)

    def _media_ready(self,status):
        from PySide6.QtMultimedia import QMediaPlayer
        ready={QMediaPlayer.MediaStatus.LoadedMedia,QMediaPlayer.MediaStatus.BufferedMedia,QMediaPlayer.MediaStatus.BufferingMedia}
        if status in ready and self.panel.player.mediaStatus() in ready:self._apply_seek()

    def _apply_seek(self):
        if self.pending_seek is None:return
        path,position,audible=self.pending_seek
        if self.panel.player.source().toLocalFile()!=path:return
        self.pending_seek=None;self.panel._initial_media_pending=False
        self.refresh_transport()
        if self.follow_playback and self.owner.audio_panel.transport.playing:
            self.scrubber.cancel()
            if abs(self.panel.player.position()-position)>110:self.panel.player.setPosition(position)
            from PySide6.QtMultimedia import QMediaPlayer
            if self.panel.player.playbackState()!=QMediaPlayer.PlaybackState.PlayingState:self.panel.player.play()
        elif audible:
            self.scrubber.seek(position)
            if not self.dragging:self.scrubber.end()
        else:
            self.scrubber.cancel();self.panel.player.setPosition(position);self.panel.player.pause()
