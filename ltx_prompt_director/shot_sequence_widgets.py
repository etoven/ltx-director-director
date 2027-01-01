"""Completed-shot ordering and rendering controls, using Director's existing player."""
from __future__ import annotations
from .director_controls import DirectorComboBox, DirectorButtonBox
from .file_dialogs import choose_files
import copy
import hashlib
import shutil
import threading
import time
from pathlib import Path
from importlib.resources import files
from uuid import uuid4

from PySide6.QtCore import Qt, Signal, QObject, QTimer, QSize, QEvent, QProcess, QThreadPool
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,
                              QDoubleSpinBox,QSpinBox,QListWidget,QListWidgetItem,QAbstractItemView,
                              QDialog,QDialogButtonBox,QFormLayout,QMenu,QToolButton,QMessageBox,QProgressBar,QSizePolicy)
from .models import Segment
from .media import prepare_media, safe_media_filename, TIMELINE_VIDEO_SUFFIXES
from .project_archive import materialize_source
from .bake_export import FORMATS, RATES, HARDWARE, ffmpeg_path
from .shot_sequence import FPS, bake_frame_range, MODES, settings, probe, render_sequence, shot_layout, independent_transitions, inherit_transitions
from .shot_timeline import ShotTimeline, bake_marker_menu
from .shot_preview_cache import PreviewCache, PreviewPriority, make_plan
from .local_latent_player import nearest_latent_index, read_latent_preview_image
from .audio_scrub import AudioScrubber
from .responsive_layout import ControlRow
from .studio_ui import icon as timeline_icon
from .missing_media import segment_source
from .task_progress import report_progress


def render_shots(shots,options,output=None,preview=False,cancel=None,progress=None,audio_strips=()):
    # Resolve portable originals off the GUI thread, including archived source movies.
    paths=[]
    for shot in shots:
        if cancel is not None and cancel.is_set():raise RuntimeError('Shot sequence operation cancelled.')
        if not preview and shot.kind == 'text' and not shot.media_path:
            paths.append(None)
        else:
            paths.append(str(segment_source(shot)))
    options={**options,'_bake_groups':[str(s.render_group) for s in shots],
             '_frame_limits':[max(1,round(s.duration*24)) for s in shots],
             '_trim_starts':[max(0,int(s.trim_start or 0)) for s in shots],
             '_shot_ids':[s.id for s in shots]}
    def update(percent, stage):
        report_progress(percent, stage)
        if progress:
            progress(percent, stage)
    return render_sequence(paths,options,output,preview,cancel,update,audio_strips)


def render_preview(shots,options,cancel,progress=None):
    try:return render_shots(shots,options,None,True,cancel,progress)
    except RuntimeError:
        if cancel.is_set():return None
        raise


def import_shots(paths, directory, *, in_place=False):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    result=[]
    for path in paths:
        source=Path(path)
        if not source.is_file() or source.suffix.lower() not in TIMELINE_VIDEO_SUFFIXES:
            raise ValueError(f'Choose a completed movie: {source.name}')
        dest=directory/(uuid4().hex+'-'+safe_media_filename(source.name,'shot'))
        try:
            if in_place:dest=source
            else:shutil.copy2(source,dest)
            info=probe(dest)
            kind,preview,_,_=prepare_media(str(dest))
            shot=Segment(source.name,str(dest),preview,kind,'start','',info['frames']/24,
                         media_duration_frames=info['frames'],trim_start=0)
            digest=hashlib.sha256()
            with dest.open('rb') as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
            shot._media_digest=digest.hexdigest()
            result.append(shot)
        except Exception:
            if in_place:raise
            dest.unlink(missing_ok=True)
            # Remove earlier copies when a batch import fails before it can be committed.
            for shot in result:Path(shot.media_path).unlink(missing_ok=True)
            raise
    return result


def shot_icon(name):
    return QIcon(str(files('ltx_prompt_director').joinpath(f'assets/shot-{name}.svg')))


class RenderProgress(QObject):
    updated=Signal(int,str)
    region=Signal(int)
    thumbnail=Signal(str,object,object)
    partial=Signal(object,int)
    focused=Signal(int,int,int,object)


class ShotSequencePanel(QWidget):
    def __init__(self,owner,player_class,parent=None):
        super().__init__(parent)
        self.owner=owner;self._revision=0;self._cancel=None;self._populating=False
        self._signature=None;self._baking=False;self.cache_percent=0
        self.cache=PreviewCache();self._plan=None;self._worker_running=False
        self._plan_running = False
        self._plan_pending = None
        self._plan_inputs = None
        self._active=False;self._pending=False;self._pending_position=0
        self._desired_playing=False;self._installing=False;self._available_frames=0;self._waiting_position=False
        self._seek_deadline = 0.
        self._at_end = self._seeking_transport = False
        self._requested_part = None
        self._audition_until = 0.
        self._staged_preview = None
        self._priority = None
        self._focused_frames = None
        self._drag_epoch=0;self._drag_pending=None;self._drag_cancel=None
        self._drag_running=False;self._dragging=False;self._playhead_first=False
        self._drag_pool=QThreadPool(self);self._drag_pool.setMaxThreadCount(1)
        self._drag_timer=QTimer(self);self._drag_timer.setSingleShot(True)
        self._drag_timer.setInterval(16);self._drag_timer.timeout.connect(self._start_drag_frame)
        self._pending_overlay = None
        self._latent_lookup_at = 0
        self._latent_sample = None
        self._latent_request = None
        self._latent_target = None
        self._latent_ready = None
        self._latent_loading = False
        self._decoder_seek_timer = QTimer(self)
        self._decoder_seek_timer.setSingleShot(True)
        self._decoder_seek_timer.setInterval(25)
        self._decoder_seek_timer.timeout.connect(self.seek_decoder)
        self._build_timer=QTimer(self);self._build_timer.setSingleShot(True);self._build_timer.setInterval(180)
        self._build_timer.timeout.connect(self._start_cached_preview)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(7, 2, 7, 2)
        layout.setSpacing(4)
        row_title = QLabel('Shot properties')
        row=ControlRow()
        self.blend=QComboBox();self.blend.addItems(MODES)
        self.side=QComboBox();self.side.addItem('Source side','source');self.side.addItem('Destination side','destination')
        self.side.setToolTip('Source: fade source tail toward destination head. Destination: reverse overlap weighting. For cut, trim the selected side.')
        self.overlap=QDoubleSpinBox();self.overlap.setRange(0,60);self.overlap.setDecimals(4);self.overlap.setSuffix(' s');self.overlap.setValue(22/24)
        self.crf=QSpinBox();self.crf.setRange(0,63);self.crf.setValue(15);self.crf.setToolTip('WebM CRF: lower values retain more detail.')
        row2=ControlRow()
        self.export_settings = QWidget(self)
        self.export_settings.setLayout(row2)
        self.export_settings.hide()
        for text,widget in [('Blend',self.blend),('Overlap',self.overlap),('Side',self.side),('CRF',self.crf)]:
            target=row2 if text == "CRF" else row
            target.addWidget(QLabel(text));target.addWidget(widget)
        row2.addStretch()
        left=QWidget();column=QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.shots=ShotTimeline();self.shots.source_owner=owner
        from .sequence_crop import track_button
        self.shots.crop_tool = track_button(owner, self.shots)
        self.shots.canvas.bake_drag.moved.connect(self.move_bake_marker)
        self.shots.bake_marker_requested.connect(self.show_bake_marker_menu)
        self.shots.movies_dropped.connect(self.add_paths)
        self.shots.movies_replaced.connect(self.replace_paths)
        self.shots.status_requested.connect(self.set_shot_status)
        self.shots.side_requested.connect(self.set_shot_side)
        self.shots.blend_requested.connect(self.set_shot_blend)
        self.shots.export_requested.connect(self.export_segment)
        self.shots.trim_started.connect(self.pause_for_edit)
        self.shots.trim_requested.connect(self.trim_shot)
        self.shots.overlap_requested.connect(self.move_strip)
        self.shots.overlap_preview_requested.connect(self.preview_strip_move)
        from .shot_detection import scan
        self.shot_scans = set()
        self.shots.detect_requested.connect(lambda ident: scan(self, ident))
        self.shots.split_requested.connect(self.split_shot)
        self.shots.remove_requested.connect(self.remove)
        self.shots.order_changed.connect(self.order_changed)
        self.shots.items.currentRowChanged.connect(self.sync_transition_controls)
        self.shots.items.itemSelectionChanged.connect(self.sync_transition_controls)
        for signal in (self.blend.currentIndexChanged,self.overlap.valueChanged,self.side.currentIndexChanged):
            signal.connect(self.transition_changed)
        column.addWidget(self.shots, 1)
        self.lane_footer = QVBoxLayout()
        self.lane_footer.setContentsMargins(0, 0, 0, 0)
        self.lane_footer.setSpacing(0)
        column.addLayout(self.lane_footer)
        buttons=QHBoxLayout()
        buttons.setSpacing(4)
        buttons.setContentsMargins(0, 0, 0, 0)
        overflow = QToolButton()
        overflow.setIcon(timeline_icon('more'))
        overflow.setFixedSize(28, 28)
        overflow.setToolTip('Shot actions')
        overflow.setAccessibleName('Shot actions')
        overflow.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(overflow)
        self.actions_menu = menu
        overflow.setMenu(menu)
        self.timeline_buttons=[]
        self.zoom_menu_actions = []
        actions=[('Add shots…','add',self.choose,'Import completed movie files'),
                 ('Collection previews…','collection',self.add_collection_movies,'Add saved rendered previews from other projects in this collection'),
                 ('Source project…','collection',owner.open_combined_source,'Open this shot’s original prompts, workflow and reference images'),
                 ('Restore full clips','restore',self.restore_full_clips,'Restore each movie to its full source duration'),
                 ('Remove','remove',self.remove,'Remove selected shots from the sequence'),
                 ('Move earlier','earlier',lambda:self.move(-1),'Move selected shot earlier'),
                 ('Move later','later',lambda:self.move(1),'Move selected shot later'),
                 ('','zoom-out',lambda:self.shots.zoom(.8),'Zoom out'),
                 ('','zoom-in',lambda:self.shots.zoom(1.25),'Zoom in'),
                 ('Fit','fit',self.shots.fit,'Fit the entire sequence in the timeline')]
        for title,icon,action,hint in actions:
            button=QPushButton(title);button.clicked.connect(action)
            button.setIcon(QIcon(str(files('ltx_prompt_director').joinpath('assets/toolbar-delete.svg'))) if icon=='remove' else shot_icon(icon))
            button.setIconSize(QSize(17,17));button.setFixedHeight(28)
            button.setToolTip(hint);button.setAccessibleName(hint)
            self.timeline_buttons.append(button)
            if icon in {'zoom-out', 'zoom-in', 'fit'}:
                button.setText('')
                button.setFixedWidth(28)
                buttons.addWidget(button)
                if icon != 'fit':
                    self.zoom_menu_actions.append((button, menu.addAction(button.icon(), hint, action)))
            else:
                button.setParent(left)
                button.hide()
                if icon not in {'add'} and title != 'Collection previews…':
                    menu.addAction(button.icon(), title, button.click)
        buttons.addWidget(overflow)
        self.navigation_buttons = [buttons.itemAt(index).widget() for index in range(buttons.count())]
        self.navigation = QWidget(self)
        self.navigation.setLayout(buttons)
        self.navigation.setFixedHeight(28)
        self.navigation.hide()
        self.inspector = QWidget()
        inspector_layout = QVBoxLayout(self.inspector)
        inspector_layout.addWidget(row_title)
        inspector_layout.addLayout(row)
        self.preview = owner.project_preview_panel
        layout.addWidget(left, 1)
        self._audio_scrub=AudioScrubber(self.preview.player,self)
        self.shots.seek_requested.connect(self.scrub_sequence)
        self.shots.frame_seek_requested.connect(self.step_sequence)
        self.shots.scrub_started.connect(self.begin_sequence_scrub)
        self.shots.scrub_finished.connect(self._audio_scrub.end)
        owner.audio_panel.transport.playing_changed.connect(self.transport_state_changed)
        self.preview.player.mediaStatusChanged.connect(self.handle_preview_media_status, Qt.ConnectionType.QueuedConnection)
        owner.audio_panel.transport.position_changed.connect(self.follow_transport)
        self.summary=QLabel('No shots yet')
        inspector_layout.addWidget(self.summary)
        self.bake_progress=QProgressBar()
        self.bake_progress.setRange(0,100);self.bake_progress.setValue(0);self.bake_progress.hide();layout.addWidget(self.bake_progress)
        self.crf.valueChanged.connect(self.options_changed)
        # Player surfaces and transport buttons share timeline stepping. Editing
        # fields keep their own arrow-key behavior.
        for widget in [self.preview.video, self.preview.fullscreen_window.video, *self.timeline_buttons]:
            widget.installEventFilter(self)
        self.refresh()

    @property
    def sequence_shots(self):
        grouped=getattr(self.owner,'grouped_sequence',None)
        return grouped.shots if grouped and grouped.enabled and self.owner.workspace_engine!='shot_sequence' else self.owner.segments

    @sequence_shots.setter
    def sequence_shots(self,value):
        if self.owner.workspace_engine=='shot_sequence':self.owner.segments=value
        else:self.owner.grouped_sequence.shots=value

    @property
    def owns_preview(self):
        grouped = getattr(self.owner, 'grouped_sequence', None)
        return (not getattr(self.owner, '_queue_preview', False) and not getattr(self.owner,'_clip_preview',False)
                and not self.preview._rendering
                and (self.owner.workspace_engine == 'shot_sequence'
                     or bool(grouped and grouped.timeline_active)))

    @property
    def playback_panel(self):
        return self.preview

    def set_coverage(self,ranges):
        self.shots.set_coverage(ranges)
        if hasattr(self.owner,'timeline_cache_coverage'):
            shots=self.sequence_shots
            missing=[];cursor=0
            from .shot_sequence import shot_layout
            joins,_=shot_layout(shots,self.options())
            for index,shot in enumerate(shots):
                cursor-=joins[index-1]/24 if index else 0
                if not shot.media_path:missing.append((cursor,cursor+shot.duration))
                cursor+=shot.duration
            self.owner.timeline_cache_coverage.set_coverage([(a,b,ready and not any(x<b and y>a for x,y in missing)) for a,b,ready in ranges])

    def eventFilter(self,watched,event):
        if (event.type()==QEvent.Type.KeyPress and self.owns_preview
                and event.modifiers()==Qt.KeyboardModifier.NoModifier
                and event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right)):
            self.shots.step_frame(-1 if event.key()==Qt.Key.Key_Left else 1)
            event.accept();return True
        return super().eventFilter(watched,event)

    def options(self):
        from .source_audio import sequence_solo
        return settings({**getattr(self.owner,'shot_sequence_settings',{}),
                         'crf':self.crf.value(), **self.owner.project_output(),
                         'source_audio_solo':sequence_solo(self.owner,self.sequence_shots)})

    def invalidate(self):
        self._drag_epoch+=1;self._drag_pending=None;self._dragging=False;self._playhead_first=False
        self._drag_timer.stop()
        if self._drag_cancel:self._drag_cancel.set()
        self._priority = None
        self._focused_frames = None
        self._requested_part = None
        self._at_end = False
        self._waiting_position = True
        self._pending_overlay = None
        self._latent_lookup_at = 0
        self._latent_sample = None
        self._latent_request = self._latent_target = self._latent_ready = None
        self._audio_scrub.cancel()
        self._audition_until = 0.
        self._revision+=1
        self._build_timer.stop()
        if self._cancel:self._cancel.set()
        self._cancel=None
        self._available_frames = 0
        self._staged_preview = None
        self._decoder_seek_timer.stop()
        if not self.owns_preview:
            return
        self._installing = True
        self.preview.clear_project()
        self._installing = False
        self.playback_panel.choose.setEnabled(True)
        self.playback_panel.export.setEnabled(bool(self.sequence_shots) and not self._baking)
        self.cache_percent=0;self.playback_panel.play.setToolTip('Play the assembled sequence; the timeline line shows cache coverage')
        if self._active:
            self._pending_position=self.owner.audio_panel.transport.position
        self.shots.set_playhead(self._pending_position)
        self.playback_panel.play.setEnabled(bool(self.sequence_shots))
        self.playback_panel.title.setText('Shot Sequence · RAM preview')
        self.playback_panel.empty.setText('Caching the sequence in the background…' if self.sequence_shots else 'Drop completed shots to begin')

    def deactivate(self):
        self._active=False;self._pending=False;self._desired_playing=False;self._pending_position=0
        self.invalidate();self._signature=None;self._plan=None;self._plan_pending=None;self._plan_inputs=None;self.set_coverage([])

    def refresh(self):
        from .source_audio import sequence_solo
        opts=independent_transitions([shot.id for shot in self.sequence_shots],getattr(self.owner,'shot_sequence_settings',None))
        opts.update(self.owner.project_output())
        opts["source_audio_solo"]=sequence_solo(self.owner,self.sequence_shots)
        self.owner.shot_sequence_settings=opts
        for tool in (self.shots.crop_tool, getattr(self.owner,'track_crop_button',None)):
            if tool:
                tool.setChecked(bool(opts.get('track_crop')))
        tags=self.owner.project_status_tags()
        signature=(self.owner.workspace_revision,tuple((s.id,s.media_path,s.duration,s.name,s.preview_path,s.trim_start,s.media_duration_frames,getattr(s, "_media_digest", ""),getattr(s, "_archive_source", None)) for s in self.sequence_shots),copy.deepcopy(opts),tuple((t["name"],t["color"]) for t in tags))
        if signature==self._signature:
            self.shots.sync_source_audio()
            return
        self._active=self.owner.workspace_engine=='shot_sequence' or bool(getattr(self.owner,'grouped_sequence',None) and self.owner.grouped_sequence.enabled)
        self._signature=signature;self._populating=True
        selected={item.data(Qt.ItemDataRole.UserRole) for item in self.shots.selectedItems()}
        current_row=self.shots.currentRow()
        current=self.shots.item(current_row)
        current_id=current.data(Qt.ItemDataRole.UserRole) if current else None
        self.blend.setCurrentText(opts['blend']);self.side.setCurrentIndex(self.side.findData(opts['side']))
        self.overlap.setValue(opts['overlap']);self.crf.setValue(opts['crf'])
        self.shots.clear()
        from .render_groups import REFERENCE_REVIEW_NOTE, reference_review_applies
        for index,shot in enumerate(self.sequence_shots):
            item=QListWidgetItem(f'{index+1:02d} · {shot.name}\n{shot.duration:.2f}s')
            item.setData(Qt.ItemDataRole.UserRole,shot.id)
            start=int(shot.trim_start or 0)/24
            item.setToolTip(f'{shot.media_path}\nSource in {start:.3f}s · out {start+shot.duration:.3f}s')
            if reference_review_applies(self.owner, shot.render_group):
                item.setText(item.text() + " · ⚑ Reference review")
                item.setToolTip(item.toolTip() + "\n" + REFERENCE_REVIEW_NOTE)
            from PySide6.QtGui import QIcon

            self.shots.addItem(item)
        self.shots.set_shots(self.sequence_shots,opts)
        for clip, shot in zip(self.shots.clips, self.sequence_shots):
            clip['reference_review'] = reference_review_applies(self.owner, shot.render_group)
            clip['linked'] = bool(self.owner.linked_group(shot.render_group))
        self.refresh_status_colors(tags)
        for index,shot in enumerate(self.sequence_shots):
            if shot.id==current_id:self.shots.setCurrentRow(index)
        for index,shot in enumerate(self.sequence_shots):self.shots.item(index).setSelected(shot.id in selected)
        if self.sequence_shots and not any(shot.id==current_id for shot in self.sequence_shots):
            self.shots.setCurrentRow(min(max(0,current_row),len(self.sequence_shots)-1))
        self._populating=False
        self.sync_transition_controls()
        joins,total=shot_layout(self.sequence_shots,opts)
        self.summary.setText(f'{len(self.sequence_shots)} shots · {total/24:.2f}s · per-shot transitions · audio included')
        preview_fields = ('width', 'height', 'blend', 'overlap', 'side', 'shot_transitions',
                          'source_audio', 'source_audio_solo', 'track_crop', 'strip_crops')
        plan_inputs = (*signature[:2], {key: opts.get(key) for key in preview_fields})
        if plan_inputs == self._plan_inputs:
            return
        self.invalidate()
        self._plan = None
        self._plan_inputs = copy.deepcopy(plan_inputs)
        self.set_coverage([])
        self._plan_pending = (self._plan_inputs, copy.deepcopy(self.sequence_shots), copy.deepcopy(opts))
        self._start_preview_plan()

    def _start_preview_plan(self):
        if self._plan_running or self._plan_pending is None:
            return
        signature, shots, options = self._plan_pending
        self._plan_pending = None
        self._plan_running = True
        missing_strips = {shot.id for shot in shots if not self.shots.has_strip(shot.id)}

        def load():
            plan = make_plan(shots, options)
            keys = {plan.shot_sources[ident] for ident in missing_strips}
            available = self.cache.thumbnails(plan)
            for key in keys - available.keys():
                strip = self.cache.workfiles.read_strip(key)
                if strip:
                    available[key] = strip
            return plan, available, self.cache.coverage(plan)

        def finish(value=None, error=None):
            self._plan_running = False
            if signature is self._plan_inputs:
                if value is not None:
                    plan, strips, coverage = value
                    self._plan = plan
                    for key, (images, peaks) in strips.items():
                        self.install_thumbnails(plan, key, images, peaks)
                    self.set_coverage(coverage)
                    if self.owns_preview and plan.count and not self._playhead_first:
                        audio = self.owner.audio_panel.transport
                        if audio.playing:
                            self.follow_transport(audio.position)
                        else:
                            self.seek_cached_position(self._pending_position)
                    self._pending = bool(plan.parts)
                    if self._active and self._pending:
                        self._build_timer.start()
                elif error:
                    self.playback_panel.empty.setText(str(error))
                    self.playback_panel.play.setToolTip(str(error))
                    self._signature = self._plan_inputs = None
            self._start_preview_plan()

        self.owner.start_disk_job(load, (), finish, lambda error: finish(error=error),
                                  activity=False, pool=self._drag_pool, allow_close_on_error=True)

    def options_changed(self,*_):
        if self._populating:return
        self.owner.shot_sequence_settings=self.options()
        self.refresh();self.owner.mark_dirty()

    def sync_transition_controls(self,*_):
        if self._populating:return
        row=self.shots.currentRow()
        selected=0<=row<len(self.sequence_shots) and self.shots.item(row).isSelected()
        self._populating=True
        opts=self.options()
        join={key:opts[key] for key in ('blend','overlap','side')}
        if selected:
            shot=self.sequence_shots[row]
            hint=f'{row+1:02d} · {shot.name}'+(f' → {self.sequence_shots[row+1].name}' if row<len(self.sequence_shots)-1 else ' · used when the next shot is added')
            join.update(opts.get('shot_transitions',{}).get(shot.id,{}))
        else:hint='Settings for the first shot' if not self.sequence_shots else 'Select a shot to edit its transition'
        from .blend_timing import playback_overlap
        self.blend.setCurrentText(join['blend']);self.overlap.setValue(playback_overlap(join))
        self.side.setCurrentIndex(self.side.findData(join['side']))
        for control in (self.blend,self.overlap,self.side):
            control.setEnabled(selected or not self.sequence_shots);control.setToolTip(hint)
        self._populating=False

    def transition_changed(self,*_):
        if self._populating:return
        row=self.shots.currentRow()
        opts=self.options();join=dict(blend=self.blend.currentText(),overlap=self.overlap.value(),side=self.side.currentData())
        from .blend_timing import blend_seconds
        maximum=min((shot.duration for shot in self.sequence_shots[row:row+2]),default=60) if row>=0 else 60
        join['overlap']=blend_seconds(join['overlap'],maximum,cut=join['blend']=='cut')
        if not self.sequence_shots:opts.update(join)
        elif 0<=row<len(self.sequence_shots) and self.shots.item(row).isSelected():
            opts['shot_transitions']={**opts.get('shot_transitions',{}),self.sequence_shots[row].id:join}
        else:return
        self.owner.shot_sequence_settings=settings(opts)
        self.refresh();self.owner.mark_dirty()

    def choose(self):
        paths = choose_files(self,'Add completed shots','', 'Movies (*.mp4 *.webm *.mov *.mkv *.avi *.m4v)')
        if paths:self.add_paths(paths)

    def add_collection_movies(self):
        records=[record for record in self.owner.ordered_collection_projects()
                 if record.get('projectType')!='shot_sequence' and record.get('previewVideoPath')
                 and Path(record['previewVideoPath']).is_file()]
        if not records:
            QMessageBox.information(self,'Add collection previews','Save a rendered preview movie in another project in this collection first, or use Add shots to import movie files.')
            return
        project=(self.owner.current_project_id,self.owner.workspace_revision)
        self.owner.cache_current_workspace()
        snapshots={str(r['id']):copy.deepcopy(self.owner.project_sessions[str(r['id'])]['state']) for r in records
                   if self.owner.project_sessions.get(str(r['id']),{}).get('dirty')}
        from .collection_combine import import_collection_projects
        def ready(result):
            if project!=(self.owner.current_project_id,self.owner.workspace_revision):return
            shots,sources=result
            self.sequence_shots.extend(shots)
            self.owner.combined_sources.extend(sources)
            self.owner.shot_sequence_settings=inherit_transitions([shot.id for shot in shots],self.owner.shot_sequence_settings)
            self.owner.refresh_timeline();self.refresh();self.owner.mark_dirty()
        self.owner.start_disk_job(import_collection_projects,(copy.deepcopy(records),self.owner.project_media_directory()/'collection-imports',snapshots),ready,
                                  lambda error:QMessageBox.warning(self,'Add collection previews',str(error)))

    def add_paths(self,paths,index=None):
        if not paths:return
        project=(self.owner.current_project_id,self.owner.workspace_revision)
        index=len(self.sequence_shots) if index is None or index<0 else min(index,len(self.sequence_shots))
        anchor=self.sequence_shots[index].id if index<len(self.sequence_shots) else None
        def imported(shots):
            if project!=(self.owner.current_project_id,self.owner.workspace_revision):
                for shot in shots:Path(shot.media_path).unlink(missing_ok=True)
                return
            position=next((i for i,shot in enumerate(self.sequence_shots) if shot.id==anchor),min(index,len(self.sequence_shots))) if anchor else len(self.sequence_shots)
            neighbor=self.sequence_shots[position-1] if position>0 else self.sequence_shots[0] if self.sequence_shots else None
            self.owner.shot_sequence_settings=inherit_transitions([shot.id for shot in shots],self.owner.shot_sequence_settings,neighbor.id if neighbor else None)
            self.sequence_shots[position:position]=shots
            self.owner.refresh_timeline();self.refresh();self.owner.mark_dirty()
            if shots:self.shots.setCurrentRow(position)
        self.owner.start_disk_job(import_shots,(list(paths),self.owner.project_media_directory()/'Video'),imported,
                                 lambda message:QMessageBox.warning(self,'Shot import failed',message))

    def replace_paths(self,paths,target_id):
        if not paths:return
        target = next((shot for shot in self.sequence_shots if shot.id == target_id), None)
        if target is None or self.owner.linked_group(target.render_group):
            return
        grouped = getattr(self.owner, 'grouped_sequence', None)
        if grouped and (grouped.data.get('authoring') or self.owner.workspace_engine.startswith('minimax')):
            def attached():
                location = next((i for i, shot in enumerate(self.sequence_shots) if shot.id == target_id), -1)
                if location >= 0:
                    self.shots.setCurrentRow(location)
                    if len(paths) > 1:
                        self.add_paths(paths[1:], location+1)
            self.owner.attach_group_video(paths[0], target.render_group, after_attach=attached)
            return
        project=(self.owner.current_project_id,self.owner.workspace_revision)
        def imported(shots):
            location=next((i for i,s in enumerate(self.sequence_shots) if s.id==target_id),-1)
            if project!=(self.owner.current_project_id,self.owner.workspace_revision) or location<0:
                for shot in shots:Path(shot.media_path).unlink(missing_ok=True)
                return
            if not shots:return
            # Keep the slot identity and sequence order, adopting the full length
            # of the replacement. Additional dropped movies follow this slot.
            previous = self.sequence_shots[location]
            replacement = copy.copy(previous)
            from .project_archive import clear_archived_source
            clear_archived_source(replacement)
            for field in ('media_path', 'preview_path', 'kind', 'duration', 'media_duration_frames', 'trim_start', 'shot_trimmed'):
                setattr(replacement, field, getattr(shots[0], field))
            replacement._media_digest = getattr(shots[0], '_media_digest', '')
            replacement._edge_frames = getattr(shots[0], '_edge_frames', {})
            shots[0] = replacement
            self.owner.shot_sequence_settings=inherit_transitions([shot.id for shot in shots[1:]],self.owner.shot_sequence_settings,target_id)
            self.sequence_shots[location:location+1]=shots
            self.owner.refresh_timeline();self.shots.setCurrentRow(location);self.owner.mark_dirty()
        self.owner.start_disk_job(import_shots,(list(paths),self.owner.project_media_directory()/'Video'),imported,
                                 lambda message:QMessageBox.warning(self,'Shot replacement failed',message))

    def refresh_status_colors(self, tags):
        statuses = dict(self.owner.shot_sequence_settings.get('shot_statuses', {}))
        if hasattr(self.owner, 'timeline_group_status'):
            for shot in self.sequence_shots:
                if shot.id not in statuses:
                    status = self.owner.timeline_group_status(self.owner.current_project_id, shot.render_group)
                    if status:
                        statuses[shot.id] = status
        self.shots.set_statuses(statuses, tags)

    def set_shot_status(self,ids,status):
        available={tag['name'] for tag in self.owner.project_status_tags()}
        if status and status not in available:return
        current=getattr(self.owner,'shot_sequence_settings',{})
        statuses=dict(current.get('shot_statuses',{}))
        existing={shot.id for shot in self.sequence_shots if not self.owner.linked_group(shot.render_group)}
        for ident in ids:
            if ident not in existing:continue
            if status:statuses[ident]=status
            else:statuses.pop(ident,None)
        if statuses==current.get('shot_statuses',{}):return
        self.owner.shot_sequence_settings={**current,'shot_statuses':statuses}
        self.refresh();self.owner.mark_dirty()

    def set_shot_blend(self,ids,blend):
        if blend not in MODES:return
        current=settings(getattr(self.owner,'shot_sequence_settings',None))
        overrides=dict(current.get('shot_transitions',{}))
        existing={shot.id for shot in self.sequence_shots if not self.owner.linked_group(shot.render_group)}
        for ident in ids:
            if ident not in existing:continue
            join=dict(overrides.get(ident,{}))
            join['blend']=blend
            overrides[ident]=join
        self.owner.shot_sequence_settings=settings({**current,'shot_transitions':overrides})
        self.refresh();self.owner.mark_dirty()

    def set_shot_side(self,ids,side):
        if side not in ('source','destination'):return
        current=settings(getattr(self.owner,'shot_sequence_settings',None))
        overrides=dict(current.get('shot_transitions',{}))
        existing={shot.id for shot in self.sequence_shots if not self.owner.linked_group(shot.render_group)}
        for ident in ids:
            if ident not in existing:continue
            join=dict(overrides.get(ident,{}))
            join['side']=side
            overrides[ident]=join
        self.owner.shot_sequence_settings=settings({**current,'shot_transitions':overrides})
        self.refresh();self.owner.mark_dirty()

    def order_changed(self,*_):
        if self._populating:return
        mapping={s.id:s for s in self.sequence_shots}
        ids=[self.shots.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.shots.count())]
        self.sequence_shots=[mapping[key] for key in ids]
        self.owner.refresh_timeline();self.refresh();self.owner.mark_dirty()

    def remove(self):
        ids={item.data(Qt.ItemDataRole.UserRole) for item in self.shots.selectedItems()}
        if not ids:return
        self.sequence_shots=[s for s in self.sequence_shots if s.id not in ids]
        opts=dict(self.owner.shot_sequence_settings)
        for field in ('shot_statuses','shot_transitions'):
            if field in opts:opts[field]={key:value for key,value in opts[field].items() if key not in ids}
        self.owner.shot_sequence_settings=opts
        self.owner.refresh_timeline();self.refresh();self.owner.mark_dirty()

    def move(self,direction):
        row=self.shots.currentRow();target=row+direction
        if not 0<=target<self.shots.count():return
        self._populating=True
        item=self.shots.takeItem(row);self.shots.insertItem(target,item);self.shots.setCurrentRow(target)
        self._populating=False;self.order_changed()
        self.shots.setCurrentRow(target)

    def export_segment(self,ident):
        for index,shot in enumerate(self.sequence_shots):
            if shot.id==ident:
                from .local_sequence_crop import crop_for
                opts = self.options()
                if not crop_for(opts, ident):
                    self.owner.export_segment(shot,index+1)
                    return
                for key in ('bake_start_frame','bake_end_frame'):
                    opts.pop(key,None)
                kind = opts.get('bake_format','webm')
                if not FORMATS[kind].video:
                    kind = opts['bake_format'] = 'webm'
                path = self.owner.next_export_path(
                    f'{self.owner.current_project_name} - Segment {index+1:02d}.{FORMATS[kind].suffix}')
                self.owner.start_disk_job(render_shots, ([copy.deepcopy(shot)], opts, str(path)),
                    lambda _: self.owner.record_export(path), lambda error: self.owner.export_failed(path,error),
                    serialized=True, activity=('Export cropped video',shot.name))
                return

    def pause_for_edit(self):
        self._desired_playing=False
        self._audition_until = 0.
        self._audio_scrub.cancel()
        self.preview._initial_media_autoplay = False
        if self.owner.audio_panel.transport.playing:
            self.owner.audio_panel.transport.pause()
        self.playback_panel.player.pause()

    def trim_shot(self,ident,start,end):
        shot=next((shot for shot in self.sequence_shots if shot.id==ident),None)
        if shot is None or self.owner.linked_group(shot.render_group):return
        total=shot.media_duration_frames or (int(shot.trim_start or 0)+round(shot.duration*24))
        start=max(0,min(int(start),total-1));end=max(start+1,min(int(end),total))
        if start==int(shot.trim_start or 0) and end-start==round(shot.duration*24):return
        shot.trim_start=start;shot.duration=(end-start)/24;shot.shot_trimmed=True
        self.owner.refresh_timeline();self.owner.mark_dirty()

    def move_strip(self,ident,overlap):
        self._dragging=False
        shots=self.sequence_shots
        index=next((i for i,shot in enumerate(shots) if shot.id==ident),0)
        if not index:return
        opts=self.options();previous=shots[index-1]
        join=dict(opts.get('shot_transitions',{}).get(previous.id,{}))
        join.pop('playback_frames',None)
        join['overlap']=overlap
        if join.get('blend',opts['blend'])=='cut' and overlap:join['blend']='perceptual_crossfade'
        opts.setdefault('shot_transitions',{})[previous.id]=join
        self.owner.shot_sequence_settings=settings(opts)
        if self.owner.workspace_engine!='shot_sequence':
            group=shots[index].render_group
            options=self.owner.render_group_options.setdefault(str(group),{})
            options.pop('playbackAlignment',None)
            alignments=copy.deepcopy(self.owner.settings.value('playback_alignments',{}))
            alignments.get(str(self.owner.current_project_id),{}).pop(str(group),None)
            self.owner.settings.setValue('playback_alignments',alignments)
            self.owner.set_extension_transition(group,overlap,join.get('blend',opts['blend']))
            self.owner.grouped_sequence.refresh()
        else:
            self.owner.refresh_timeline();self.owner.mark_dirty()
        self._queue_drag_frame(self.sequence_shots,self.options(),dragging=False)

    def preview_strip_move(self,shots,options):
        self._queue_drag_frame(shots,options,dragging=True)

    def _queue_drag_frame(self,shots,options,*,dragging):
        if not self._dragging:
            self._revision+=1
            self._focused_frames=None
        self._dragging=dragging;self._playhead_first=True
        self._build_timer.stop()
        if self._cancel:self._cancel.set()
        self.owner.activate_editing_preview()
        if self.owner.workspace_engine!='shot_sequence':self.owner.grouped_sequence.timeline_active=True
        self._desired_playing=False;self._waiting_position=True
        frame=max(0,round(self.shots.playhead*24))
        self._pending_position=round(frame/24*1000)
        self._drag_epoch+=1
        self._drag_pending=(self._drag_epoch,self._revision,frame,
                            [copy.copy(shot) for shot in shots],copy.deepcopy(options))
        if not self._drag_running and not self._drag_timer.isActive():self._drag_timer.start()

    def _start_drag_frame(self):
        if self._drag_running or self._drag_pending is None:return
        epoch,revision,frame,shots,options=self._drag_pending;self._drag_pending=None
        self._drag_running=True
        cancel=self._drag_cancel=threading.Event()
        def render():
            plan=make_plan(shots,options)
            return self.cache.preview_frame(plan,frame,cancel)
        def finish(value=None):
            self._drag_running=False;self._drag_cancel=None
            if epoch==self._drag_epoch and revision==self._revision and not cancel.is_set() and value is not None and self.owns_preview:
                width,height,pixels=value
                image=QImage(pixels,width,height,width*3,QImage.Format.Format_RGB888).copy()
                self.draw_pending_preview(image,('strip-move',epoch,frame),pending=False)
            if self._drag_pending is not None:self._drag_timer.start(0)
            elif not self._dragging:
                self._playhead_first=False
                if self._active and self._pending:self._build_timer.start(0)
        def failed(message):
            if epoch==self._drag_epoch and revision==self._revision and not cancel.is_set():
                self.playback_panel.play.setToolTip('Playhead preview: '+str(message))
            finish()
        self.owner.start_disk_job(render,(),finish,failed,cancel=cancel,
                                  pool=self._drag_pool,activity=False)

    def split_shot(self,ident,frame):
        index=next((i for i,shot in enumerate(self.sequence_shots) if shot.id==ident),-1)
        if index<0:return
        shot=self.sequence_shots[index]
        if self.owner.linked_group(shot.render_group):return
        count=round(shot.duration*24);frame=int(frame)
        if not 0<frame<count:return
        self.pause_for_edit()
        right=copy.deepcopy(shot);right.id=str(uuid4())
        right.trim_start=int(shot.trim_start or 0)+frame;right.duration=(count-frame)/24;right.shot_trimmed=True
        shot.duration=frame/24;shot.shot_trimmed=True
        opts=independent_transitions([s.id for s in self.sequence_shots],self.owner.shot_sequence_settings)
        from .local_sequence_crop import inherit_crop
        inherit_crop(opts, shot.id, right.id)
        joins=dict(opts['shot_transitions']);joins[right.id]=dict(joins[shot.id])
        joins[shot.id]=dict(blend='cut',overlap=0.0,side='source')
        statuses=dict(opts.get('shot_statuses',{}))
        if shot.id in statuses:statuses[right.id]=statuses[shot.id]
        self.owner.shot_sequence_settings={**opts,'shot_transitions':joins,'shot_statuses':statuses}
        self.sequence_shots.insert(index+1,right)
        self.owner.refresh_timeline();self.shots.setCurrentRow(index+1);self.owner.mark_dirty()

    def leave_player(self):
        # The project cache stays available while the player displays a queue tile.
        self._desired_playing = False
        self._decoder_seek_timer.stop()
        self._audio_scrub.cancel()
        self._installing = False
        self._available_frames = 0
        self._pending_overlay = None

    def begin_sequence_scrub(self):
        if not self._desired_playing:
            self._audio_scrub.begin()
            self._audio_scrub.resume = False

    def seek_decoder(self):
        if self.owns_preview and self.preview._memory_preview and not self._waiting_position and not self._installing:
            self.preview.seek_to(self._pending_position)

    def scrub_sequence(self,milliseconds):
        self.seek_sequence(milliseconds,audible=True)

    def step_sequence(self,milliseconds):
        self.pause_for_edit()
        self.seek_sequence(milliseconds)

    def request_cached_preview(self):
        if not self._plan or not self._plan.parts:
            return
        if self._worker_running and self._cancel is not None and not self._cancel.is_set():
            return
        self._pending = True
        if not self._build_timer.isActive():
            self._build_timer.start(0)

    def seek_sequence(self,milliseconds,audible=False):
        self.owner.activate_editing_preview()
        if self.owner.workspace_engine!='shot_sequence':
            self.owner.grouped_sequence.activate_timeline(milliseconds/1000,self.owner.audio_panel.transport.playing, audible=audible)
            return
        if self.owner.workspace_engine == 'shot_sequence':
            cast = getattr(self.owner, 'cast_preview', None)
            if self.owns_preview and cast and cast.command('seek', milliseconds / 1000):
                return
            if not self.owner.project_preview_dock.isVisible():
                self.owner.project_preview_dock.show()
                self.owner.project_preview_dock.raise_()
            if not self.preview._memory_preview:
                self.preview.play.setEnabled(bool(self.sequence_shots))
                self.preview.export.setEnabled(bool(self.sequence_shots) and not self._baking)
                self.preview.title.setText('Shot Sequence · RAM preview')
                self.request_cached_preview()
        self.seek_cached_position(milliseconds, audible)

    def seek_cached_position(self, milliseconds, audible=False):
        """Keep a requested seek authoritative until the decoder reaches it."""
        duration = self._plan.count if self._plan else round(self.shots.total * 24)
        if duration:
            milliseconds = min(milliseconds, round((duration-1)/24*1000))
        self._at_end = False
        self._pending_position = max(0, milliseconds)
        self._seek_deadline = time.monotonic() + .35
        self._audition_until = time.monotonic() + .35 if audible and not self._desired_playing else 0.
        self._latent_lookup_at = 0
        self._waiting_position = self._pending_position >= self._available_frames / 24 * 1000
        self.shots.set_playhead(self._pending_position)
        audio = self.owner.audio_panel.transport
        audio.duration = max(audio.duration, round(duration * 1000 / 24))
        self._seeking_transport = True
        try:
            audio.seek(self._pending_position, audible=audible)
        finally:
            self._seeking_transport = False
        if self._waiting_position and self._staged_preview:
            data, frames = self._staged_preview
            if self._pending_position < frames / 24 * 1000:
                self.install_preview(data, frames, immediate=True)
                return
        self.prioritize_playhead(force=True)
        if self._waiting_position:
            self.show_uncached_frame()
        else:
            self.update_pending_preview()
        if not self.preview._memory_preview:
            return
        if self._waiting_position:
            self._audio_scrub.cancel()
            self._installing = True
            self.preview._initial_media_autoplay = False
            self.preview.player.pause()
            self._installing = self.preview._initial_media_pending
            return
        if self._pending_overlay is None and not self.preview.empty.isHidden():
            if self.preview.current_frame is not None:
                self.preview.hold_render_frame()
                self.preview.empty.hide()
            else:
                self.preview._static_latent_active = False
                self.preview._awaiting_render_frame = True
        if self._installing and self.preview._initial_media_pending:
            self.preview._initial_media_position = self._pending_position
        elif self._desired_playing:
            if not self._decoder_seek_timer.isActive():
                self._decoder_seek_timer.start()
        elif audible:
            self._audio_scrub.seek(self._pending_position)
            self._audio_scrub.resume = False
        else:
            self.preview.seek_to(self._pending_position)

    def nearest_pending_latent(self, position):
        candidates = []
        project = str(self.owner.current_project_id or '')
        spans = {str(shot.render_group): (clip['start'], clip['end'])
                 for shot, clip in zip(self.sequence_shots, self.shots.clips)}
        grouped = self.owner.grouped_sequence
        if self.owner.workspace_engine == 'shot_sequence':
            rows = [Segment.from_dict(record) for record in grouped.data.get('authoring', [])]
            lengths = {}
            for segment, record in zip(rows, grouped.data.get('authoring', [])):
                if record.get('archiveOriginal'):
                    segment._archive_source = tuple(record['archiveOriginal'])
                lengths[segment.render_group] = lengths.get(segment.render_group, 0) + segment.duration
            cursors = {group: span[0] for group, span in spans.items()}
        else:
            rows = self.owner.segments
            durations = grouped.display_durations()
        cursor = 0.
        for row, segment in enumerate(rows):
            if self.owner.workspace_engine == 'shot_sequence':
                group = str(segment.render_group)
                if group not in spans:
                    continue
                cursor = cursors[group]
                start, end = spans[group]
                following = cursor + (end - start) * segment.duration / lengths[segment.render_group]
                cursors[group] = following
            else:
                following = cursor + durations[row]
            if cursor <= position < following and segment.kind == 'image':
                archive = getattr(segment, '_archive_source', None)
                if archive or segment.media_path or segment.preview_path:
                    anchor = following if segment.role == 'end' else cursor
                    canvas = self.owner.conditioning_encoder_size()
                    crop = self.owner.render_group_definition(segment.render_group).get('engine') != 'minimax_references'
                    key = (segment.id, segment.media_path, segment.preview_path, archive, canvas, crop)
                    event = dict(media='anchor', path=key, segment=copy.copy(segment), row=row, canvas=canvas, crop=crop)
                    candidates.append(((not cursor <= position < following, abs(position-anchor)), event, 0))
            cursor = following
        if candidates:
            _, event, index = min(reversed(candidates), key=lambda value: value[0])
            return event, index
        for job in self.owner.render_queue.jobs:
            event = job.preview_event or {}
            group = str(job.render_group)
            if (str(job.project_id or '') != project or group not in spans or not event.get('path')
                    or event.get('media') not in {'image', 'latent_frames'}):
                continue
            start, end = spans[group]
            if not start <= position < end:
                continue
            local_time = position - start
            index = 0
            if event['media'] == 'latent_frames':
                count = int(event.get('latent_frames') or 0)
                if not count:
                    continue
                index = nearest_latent_index(count, local_time * int(event.get('fps') or 24))
            candidates.append((max(start - position, position - end, 0), event, index))
        if not candidates:
            return None
        _, event, index = min(reversed(candidates), key=lambda value: value[0])
        return event, index

    def update_pending_preview(self):
        if self._playhead_first:return
        if not self.owns_preview or not self._plan or not self._plan.parts:
            return
        frame = min(self._plan.count - 1, max(0, round(self._pending_position * 24 / 1000)))
        placeholder = self._plan.pending_frame(frame)
        if not (self._waiting_position or placeholder):
            self._latent_target = None
            if self._pending_overlay is not None:
                self._pending_overlay = None
                self.preview._static_latent_active = False
                self.preview._awaiting_render_frame = True
                self.preview.latent_image.hide()
                self.preview.empty.hide()
                self.preview.video.show()
                if self.preview.fullscreen_window.isVisible():
                    self.preview.fullscreen_window.show_video()
            return
        if not placeholder and self._focused_frames:
            start, width, height, frames = self._focused_frames
            index = frame - start
            if 0 <= index < len(frames):
                if self._pending_overlay != ('ready', frame):
                    image = QImage(frames[index], width, height, width * 3,
                                   QImage.Format.Format_RGB888).copy()
                    self.draw_pending_preview(image, ('ready', frame), pending=False)
                return

        position = self._pending_position / 1000
        now = time.monotonic()
        if not self._desired_playing or now >= self._latent_lookup_at:
            self._latent_sample = self.nearest_pending_latent(position)
            self._latent_lookup_at = now + .12
        sample = self._latent_sample
        if sample:
            event, index = sample
            request_key = self._latent_target = (event['path'], index)
            if self._latent_ready and self._latent_ready[0] != request_key:
                self._latent_ready = None
            if request_key != self._latent_request and not self._latent_loading:
                self._latent_request = request_key
                self._latent_loading = True
                revision = self._revision
                def ready(image):
                    self._latent_loading = False
                    if revision == self._revision and self._latent_target == request_key:
                        if not image.isNull():
                            self._latent_ready = request_key, image
                            self.update_pending_preview()
                    elif self.owns_preview:
                        QTimer.singleShot(0, self.update_pending_preview)
                self.owner.start_disk_job(read_latent_preview_image, (event, index), ready,
                                          lambda _message: ready(QImage()), activity=False)
        else:
            self._latent_ready = None
            self._latent_request = self._latent_target = None
        if self._latent_ready:
            key, image = self._latent_ready
        elif sample and event['media'] == 'anchor' and self.owner.workspace_engine != 'shot_sequence':
            card = self.owner.timeline.itemWidget(self.owner.timeline.item(event['row']))
            pixmap = getattr(card, 'canvas_pixmap', None)
            key = ('timeline', event['path'])
            image = pixmap.toImage() if pixmap and not pixmap.isNull() else None
        else:
            previews = [(max(clip['start'] - position, position - clip['end'], 0), index, clip['preview'])
                        for index, clip in enumerate(self.shots.clips) if clip['start'] <= position < clip['end'] and not clip['preview'].isNull()]
            closest = min(previews, default=None)
            key, image = (('thumbnail', closest[1]), closest[2].toImage()) if closest else (
                'empty', None)
        from .local_sequence_crop import box_for, crop_for
        current = next((c['id'] for c in self.shots.clips if c['start'] <= position < c['end']), None)
        crop = crop_for(self.owner.shot_sequence_settings, current)
        token = ('pending', key, crop)
        if self._pending_overlay != token and crop and image and not image.isNull():
            x,y,r,b = box_for(crop,image.width(),image.height())
            image = image.copy(x,y,r-x,b-y)
        if self._pending_overlay != token:
            self.draw_pending_preview(image, token, pending=not (sample and event['media'] == 'anchor'))

    def draw_pending_preview(self, image, token, pending=True):
        self._pending_overlay = token
        panel = self.preview
        panel._awaiting_render_frame = False
        panel._static_latent_active = True
        panel.video.hide()
        panel.condition_text.hide()
        panel.current_frame = image if not pending or self._latent_ready else None
        if image is not None and not image.isNull():
            if pending:
                image = image.copy()
                painter = QPainter(image)
                font = painter.font()
                font.setPixelSize(16)
                painter.setFont(font)
                painter.fillRect(10, image.height() - 39, 95, 28, QColor(12, 20, 28, 225))
                painter.setPen(QColor('#ffffff'))
                painter.drawText(18, image.height() - 20, 'Pending…')
                painter.end()
            panel._latent_pixmap = QPixmap.fromImage(image)
            panel.latent_image.show()
            panel.latent_image.raise_()
            panel.fit_latent_image()
            panel.empty.hide()
        else:
            panel.latent_image.hide()
            panel.empty.setText('Pending…')
            panel.empty.show()
        if panel.fullscreen_window.isVisible():
            panel.fullscreen_window.show_still(image=image, text='Pending…' if pending else '')

    def show_uncached_frame(self):
        self.update_pending_preview()

    def start_transport(self):
        audio = self.owner.audio_panel.transport
        duration = self._plan.count / 24 if self._plan is not None else self.shots.total
        if not audio.playing and duration > 0:
            audio.duration = max(audio.duration, round(duration * 1000))
            audio.seek(self._pending_position)
            audio.play()

    def transport_state_changed(self, playing):
        if not self.owns_preview:
            return
        self._desired_playing = playing
        self.preview._initial_media_autoplay = False
        if not playing:
            self._audition_until = 0.
            self._audio_scrub.cancel()
            self._requested_part = None
            if self._priority:
                self._priority.request()
            self.preview.player.pause()
        self.preview.set_playing_controls(playing)

    def prioritize_playhead(self, *, force=False):
        if not self._priority or not self._plan or not self._plan.parts:
            return
        frame = min(self._plan.count - 1, self._pending_position * 24 // 1000)
        index = self._plan.part_index(frame)
        if not force and index == self._requested_part:
            return
        self._requested_part = index
        upcoming = index + 1
        ahead = None
        if upcoming < len(self._plan.parts):
            next_frame = self._plan.parts[upcoming].start
            if next_frame >= self._available_frames:
                ahead = next_frame
        self._priority.request(frame if frame >= self._available_frames else None, ahead)

    def follow_transport(self, milliseconds):
        # A decoder can report zero or stop at any prefix boundary. Only the
        # elapsed transport clock and explicit seeks can move this playhead.
        audio = self.owner.audio_panel.transport
        if (not self.owns_preview or not self._desired_playing or not audio.playing
                or self._seeking_transport):
            return
        count = self._plan.count if self._plan is not None else round(self.shots.total * 24)
        if not count:
            return
        if milliseconds >= round(count * 1000 / 24):
            audio.pause()
            self.seek_cached_position(round((count - 1) * 1000 / 24))
            self._at_end = True
            return
        self._pending_position = milliseconds
        if self.owner.workspace_engine != 'shot_sequence':
            self.shots.set_playhead(milliseconds, follow=True)
        if self._plan is None:
            return
        self.prioritize_playhead()
        if self._installing:
            self.preview._initial_media_position = milliseconds
            return
        if milliseconds >= self._available_frames * 1000 / 24:
            self._waiting_position = True
            if self._staged_preview and milliseconds < self._staged_preview[1] * 1000 / 24:
                self.install_preview(*self._staged_preview, immediate=True)
                return
        elif self.preview._memory_preview and not self._decoder_seek_timer.isActive():
            player = self.preview.player
            stopped = player.playbackState() != QMediaPlayer.PlaybackState.PlayingState
            if (stopped or abs(player.position() - milliseconds) > 250) and time.monotonic() >= self._seek_deadline:
                self._seek_deadline = time.monotonic() + .35
                self.preview.seek_to(milliseconds)
                if stopped:
                    player.play()
        self.update_pending_preview()

    def handle_preview_media_status(self, status):
        if status == self.preview.player.mediaStatus():
            self.sequence_media_status(status)

    def sequence_media_status(self,status):
        if not self.owns_preview:return
        if status in {QMediaPlayer.MediaStatus.LoadedMedia,QMediaPlayer.MediaStatus.BufferedMedia}:
            self.playback_panel.play.setEnabled(True)
            if self._installing:
                self._installing = False
                self.shots.set_playhead(self._pending_position)
                if self._pending_position >= self._available_frames / 24 * 1000:
                    self._waiting_position = True
                    self.preview.player.pause()
                    self.show_uncached_frame()
                else:
                    self._seek_deadline = time.monotonic() + .35
                    if not self._desired_playing and time.monotonic() < self._audition_until:
                        self._audio_scrub.seek(self._pending_position)
                        self._audio_scrub.resume = False
                    else:
                        self.preview.seek_to(self._pending_position)
                        if self._desired_playing and self.owner.audio_panel.transport.playing:
                            self.preview.player.play()
                        else:
                            self.preview.player.pause()

    def install_thumbnails(self,plan,key,images,peaks):
        identity=plan.sources.get(key)
        if identity is None:return
        for shot in self.sequence_shots:
            if plan.shot_sources.get(shot.id) == key and not self.shots.has_strip(shot.id):
                total=max(1,round(identity.duration*24))
                start=int(shot.trim_start or 0);end=start+max(1,round(shot.duration*24))
                # Source workfiles are shared by all trims and split pieces.
                first=min(len(images)-1,start//24) if images else 0
                last=max(first+1,(end+23)//24)
                self.shots.set_thumbnails(shot.id,images[first:last])
                first_peak=min(len(peaks),round(start/total*len(peaks)))
                last_peak=max(first_peak+1,round(end/total*len(peaks)))
                self.shots.set_waveform(shot.id,peaks[first_peak:last_peak],peaks)

    def install_preview(self, data, frames, *, immediate=False):
        if not data or not self.owns_preview:
            return
        if self.preview._memory_preview and frames <= self._available_frames:
            return
        available_until = frames / 24 * 1000
        if self._pending_position >= available_until:
            if self._plan and frames == self._plan.count and not self._desired_playing:
                self._pending_position = round((frames - 1) / 24 * 1000)
            else:
                # Keep the newest prefix for backward scrubs without moving the head.
                if not self._staged_preview or frames > self._staged_preview[1]:
                    self._staged_preview = (data, frames)
                return
        if (not immediate and self.preview._memory_preview and self._desired_playing
                and self._pending_position < self._available_frames * 1000 / 24):
            self._staged_preview = (data, frames)
            return
        self._staged_preview = None
        self._pending_overlay = None
        self._decoder_seek_timer.stop()
        self._audio_scrub.cancel()
        self._available_frames = frames
        self._waiting_position = False
        self._installing=True
        self.owner.timeline_preview.restore_preview_audio()
        self.playback_panel.set_memory_video('Shot Sequence · continuous preview',data,
                                      min(self._pending_position,max(0,round(frames/24*1000)-1)),
                                      autoplay=False)
        self.playback_panel.export.setEnabled(not self._baking)
        self.playback_panel.set_export_bake(self.owner.workspace_engine == "shot_sequence")
        self.update_pending_preview()

    def restore_full_clips(self):
        if not self.sequence_shots:return
        project=(self.owner.current_project_id,self.owner.workspace_revision)
        shots=copy.deepcopy(self.sequence_shots)
        def scan():return [(shot.id,probe(materialize_source(shot))['frames']) for shot in shots]
        def ready(lengths):
            if project!=(self.owner.current_project_id,self.owner.workspace_revision):return
            by_id=dict(lengths)
            for shot in self.sequence_shots:
                if shot.id in by_id:
                    shot.media_duration_frames=by_id[shot.id];shot.duration=by_id[shot.id]/24;shot.trim_start=0;shot.shot_trimmed=False
            self.owner.refresh_timeline();self.owner.mark_dirty()
        self.owner.start_disk_job(scan,(),ready,lambda message:QMessageBox.warning(self,'Restore full clips',message))

    def progress_channel(self,bar,label,active):
        # Emitting a QObject signal marshals worker progress onto the GUI thread.
        channel=RenderProgress(self)
        bar.setValue(0);bar.setFormat(label+' · starting · %p%');bar.show()
        def update(value,stage):
            if active():bar.setValue(value);bar.setFormat(label+' · '+stage+' · %p%')
        channel.updated.connect(update,Qt.ConnectionType.QueuedConnection)
        return channel

    def move_bake_marker(self, key, frame):
        saved = self.owner.shot_sequence_settings
        markers = {k: saved[k] for k in ('bake_start_frame', 'bake_end_frame') if k in saved}
        self.apply_bake_markers({**markers, key: frame})

    def apply_bake_markers(self, markers):
        for options in (self.owner.shot_sequence_settings, getattr(self.shots, '_options', {})):
            options.pop('bake_start_frame', None)
            options.pop('bake_end_frame', None)
            options.update(markers)
        self.shots.canvas.update()
        self.owner.ruler.update()
        self.owner.mark_dirty()

    def show_bake_marker_menu(self, position, seconds, total):
        if total <= 0:
            return
        menu = bake_marker_menu(self, self.owner.shot_sequence_settings, round(seconds * 24), total, self.apply_bake_markers)
        menu.exec(position)
        menu.deleteLater()

    def snapshot(self):
        shots = (self.owner.grouped_sequence.project_shots() if self.owner.workspace_engine.startswith('minimax')
                 else self.sequence_shots)
        if not shots:
            fmt = FORMATS[self.owner.shot_sequence_settings.get('bake_format', 'webm')]
            audio_end = self.owner.audio_panel.audio_extent
            if fmt.video or not audio_end or not self.owner.audio_panel.enabled.isChecked():
                raise ValueError('Add a timeline group, shot, or audio strip before exporting.')
            shots = [Segment('Audio timeline', '', '', kind='text', duration=audio_end)]
        if any(shot.kind != 'video' and not (shot.kind == 'text' and not shot.media_path) for shot in shots):
            raise ValueError('The sequence contains an unsupported media type.')
        opts = self.options()
        if any(s.kind == 'text' and not s.media_path for s in shots):
            if self.owner.workspace_engine == 'shot_sequence':
                rows = []
                for record in self.owner.grouped_sequence.data.get('authoring', []):
                    segment = Segment.from_dict(record)
                    if record.get('archiveOriginal'):
                        segment._archive_source = tuple(record['archiveOriginal'])
                    rows.append(segment)
            else:
                rows = copy.deepcopy(self.owner.segments)
            opts['_bake_authoring'] = rows
            opts['_bake_previews'] = {str(job.render_group): dict(job.preview_event)
                                      for job in self.owner.render_queue.jobs
                                      if job.kind == 'Video' and job.state == 'Rendering' and job.preview_event
                                      and job.project_id == str(self.owner.current_project_id)}
        return copy.deepcopy(shots), opts

    def build_preview(self):
        if self._plan is None and (self._plan_running or self._plan_pending):
            if self._at_end:
                self.seek_cached_position(0)
            self._desired_playing = True
            self.start_transport()
            return
        if not self._plan or not self._plan.parts:return
        if self._at_end:
            self.seek_cached_position(0)
        self._desired_playing=True
        self.start_transport()
        if self._staged_preview and self._pending_position < self._staged_preview[1] / 24 * 1000:
            self.install_preview(*self._staged_preview, immediate=True)
            return
        if self.preview._memory_preview and not self._waiting_position and not self._installing:
            self.preview.player.play()
            if self._worker_running or self._available_frames == self._plan.count:
                return
        else:
            self._waiting_position = True
            self.show_uncached_frame()
        if self._worker_running:
            return
        self._pending=True
        self._build_timer.stop();self._start_cached_preview()

    def toggle_sequence_playback(self):
        self._audio_scrub.cancel()
        if self._desired_playing or self.owner.audio_panel.transport.playing:
            self.pause_for_edit()
        else:
            self.build_preview()
        self.playback_panel.set_playing_controls(self._desired_playing)

    def _start_cached_preview(self):
        if self._playhead_first:return
        if not self._active or not self._pending or not self._plan or not self._plan.parts:return
        if self.preview._memory_preview and self._available_frames == self._plan.count:
            self._pending = False
            return
        if self._worker_running:return # latest revision starts after the cancelled job returns
        plan=self._plan;revision=self._revision
        self._pending=False
        if self._staged_preview and self._staged_preview[1] == self._plan.count:
            return
        cached = self.cache.memory_get(('assembled', plan.signature))
        if cached is not None:
            self.cache_percent = 100
            self.install_preview(cached, plan.count)
            return
        self._worker_running=True
        cancel=threading.Event();self._cancel=cancel
        priority = self._priority = PreviewPriority()
        if self._waiting_position or self._desired_playing:
            self.prioritize_playhead(force=True)
        self.playback_panel.play.setEnabled(True)
        progress=RenderProgress(self)
        def cache_progress(value,stage):
            if revision!=self._revision:return
            self.cache_percent=value
            self.playback_panel.play.setToolTip(f'Background preview: {stage} · {value}%')
        progress.updated.connect(cache_progress,Qt.ConnectionType.QueuedConnection)
        coverage=self.cache.coverage(plan)
        self.set_coverage(coverage)
        coverage_timer = QTimer(progress)
        coverage_timer.setSingleShot(True)
        coverage_timer.setInterval(100)
        coverage_timer.timeout.connect(lambda: self.set_coverage(coverage) if revision == self._revision else None)
        def region(index):
            if revision!=self._revision:return
            start,end,_=coverage[index];coverage[index]=(start,end,True)
            if not coverage_timer.isActive():coverage_timer.start()
        progress.region.connect(region,Qt.ConnectionType.QueuedConnection)
        progress.thumbnail.connect(lambda key,images,peaks:self.install_thumbnails(plan,key,images,peaks) if revision==self._revision else None,Qt.ConnectionType.QueuedConnection)
        progress.partial.connect(lambda data,frames:self.install_preview(data,frames) if revision==self._revision else None,Qt.ConnectionType.QueuedConnection)
        def install_focused(start, width, height, frames):
            if revision == self._revision:
                self._focused_frames = start, width, height, frames
                self.update_pending_preview()
        progress.focused.connect(install_focused, Qt.ConnectionType.QueuedConnection)
        def finish():
            coverage_timer.stop()
            progress.deleteLater();self._worker_running=False
            if revision==self._revision:
                self._cancel = self._priority = None
                self.playback_panel.play.setEnabled(True)
            elif self._active and self._pending:self._build_timer.start()
        def ready(data):
            finish()
            if revision!=self._revision or data is None:return
            self.set_coverage(self.cache.coverage(plan))
            self.cache_percent=100;self.playback_panel.play.setToolTip('Play the assembled sequence')
            self.install_preview(data,plan.count)
        def failed(message):
            finish()
            if revision!=self._revision:return
            self.playback_panel.empty.setText(message);self.playback_panel.play.setToolTip(message)
        def update(percent, stage):
            report_progress(percent, stage)
            progress.updated.emit(percent, stage)
        self.owner.start_disk_job(self.cache.build,(plan,cancel,update,progress.region.emit,progress.thumbnail.emit,progress.partial.emit,priority,progress.focused.emit),ready,failed,
                                  cancel=cancel, activity=("Preview", "Build Shot Sequence preview"))

    def show_export_options(self):
        if self._baking:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Export combined video')
        form = QFormLayout(dialog)
        form.setContentsMargins(24, 24, 24, 24)
        saved = self.owner.shot_sequence_settings
        width, height = self.owner.conditioning_encoder_size()
        size = saved.get('bake_size', (width, height))

        def choice(label, items, current):
            combo = DirectorComboBox(dialog)
            combo.setAccessibleName(label)
            for caption, value in items:
                combo.addItem(caption, value)
            combo.setCurrentIndex(max(0, combo.findData(current)))
            form.addRow(label, combo)
            return combo

        format_box = choice('Format', [(value.label, key) for key, value in FORMATS.items()],
                            saved.get('bake_format', 'webm'))
        encoder = choice('Video encoder', [('Software', 'software')], 'software')
        encoder.setToolTip('Hardware encoders listed by local FFmpeg require a compatible GPU and driver on this machine.')
        sizes = [('Project canvas', (width, height)), ('HD · 1280 × 720', (1280, 720)),
                 ('Full HD · 1920 × 1080', (1920, 1080)), ('UHD · 3840 × 2160', (3840, 2160)), ('Custom', ())]
        resolution = choice('Resolution', [(name, i) for i, (name, _) in enumerate(sizes)],
                            next((i for i, (_, dims) in enumerate(sizes) if dims == tuple(size)), len(sizes) - 1))
        dimensions = []
        for label, value in zip(('Width', 'Height'), size):
            field = QSpinBox(dialog)
            field.setRange(32, 8192)
            field.setSingleStep(2)
            field.setSuffix(' px')
            field.setValue(value)
            field.setAccessibleName('Bake ' + label.lower())
            form.addRow(label, field)
            dimensions.append(field)
        def select_resolution(index):
            for box, value in zip(dimensions, sizes[index][1]):
                box.setValue(value)
        def custom_dimensions():
            current = tuple(box.value() for box in dimensions)
            index = next((i for i, (_, dims) in enumerate(sizes) if dims == current), len(sizes) - 1)
            resolution.setCurrentIndex(index)
        resolution.activated.connect(select_resolution)
        for box in dimensions:
            box.editingFinished.connect(custom_dimensions)
        rate = choice('Frame rate', [(k + ' fps', v) for k, v in RATES.items()], saved.get('bake_fps', '24'))
        quality = QSpinBox(dialog)
        quality.setAccessibleName('Constant quality')
        quality.setRange(0, 63)
        quality.setValue(self.crf.value())
        quality.setToolTip('Lower values give higher quality and larger files.')
        form.addRow('Quality (lower is better)', quality)
        profile = choice('ProRes profile', [('422 LT', 1), ('422', 2), ('422 HQ', 3)], saved.get('bake_prores_profile', 2))
        bitrate = choice('Audio bitrate', [(f'{n} kb/s', n) for n in (96, 128, 192, 256, 320, 384, 512)],
                         saved.get('bake_audio_kbps', 128))
        layout = choice('Audio channels', [('Mono', 'mono'), ('Stereo', 'stereo'), ('5.1 surround', '5.1'),
                                          ('7.1 surround', '7.1'), ('7.1.4 height · PCM', '7.1.4')], saved.get('bake_layout', 'stereo'))
        sample_rate = choice('Sample rate', [('48 kHz', 48000), ('96 kHz', 96000)], saved.get('bake_sample_rate', 48000))
        depth = choice('Bit depth', [('16-bit', 16), ('24-bit', 24)], saved.get('bake_depth', 24))
        compression = choice('FLAC compression', [(str(i), i) for i in range(13)], saved.get('bake_flac_level', 5))
        compression.setToolTip('Higher levels spend more time compressing the same lossless audio.')
        codecs = set()
        def update_encoders():
            prefix = 'h264' if format_box.currentData() == 'mp4' else 'hevc'
            previous = encoder.currentData()
            encoder.clear()
            encoder.addItem('Software', 'software')
            for backend, name in HARDWARE.items():
                if prefix + '_' + backend in codecs:
                    encoder.addItem(name, backend)
            index = encoder.findData(previous)
            encoder.setCurrentIndex(max(0, index))
        def show_format():
            fmt = FORMATS[format_box.currentData()]
            height_index=layout.findData('7.1.4')
            layout.model().item(height_index).setEnabled(fmt.audio=='pcm_s24le')
            if layout.currentData()=='7.1.4' and fmt.audio!='pcm_s24le':
                layout.setCurrentIndex(layout.findData('7.1'))
            prores = fmt.video == 'prores_ks'
            lossy_audio = fmt.audio in ('aac', 'libopus', 'libmp3lame')
            for control in (resolution, *dimensions, rate):
                form.setRowVisible(control, bool(fmt.video))
            form.setRowVisible(encoder, fmt.video in ('libx264', 'libx265'))
            form.setRowVisible(profile, prores)
            form.setRowVisible(quality, fmt.video in ('libvpx-vp9', 'libx264', 'libx265'))
            quality.setMaximum(63 if fmt.video == 'libvpx-vp9' else 51)
            form.setRowVisible(bitrate, lossy_audio)
            form.setRowVisible(depth, not lossy_audio)
            form.setRowVisible(compression, fmt.audio == 'flac')
            for i in (2, 3):
                layout.model().item(i).setEnabled(fmt.audio != 'libmp3lame')
            if fmt.audio == 'libmp3lame' and layout.currentIndex() >= 2:
                layout.setCurrentIndex(1)
            sample_rate.model().item(1).setEnabled(not lossy_audio)
            if lossy_audio:
                sample_rate.setCurrentIndex(0)
            max_bitrate = (320 if fmt.audio == 'libmp3lame' else
                           256 if fmt.audio == 'libopus' and layout.currentData() == 'mono' else 512)
            for i in range(bitrate.count()):
                bitrate.model().item(i).setEnabled(bitrate.itemData(i) <= max_bitrate)
            if bitrate.currentData() > max_bitrate:
                bitrate.setCurrentIndex(bitrate.findData(max_bitrate))
            update_encoders()
        format_box.currentIndexChanged.connect(show_format)
        layout.currentIndexChanged.connect(show_format)
        show_format()
        probe = QProcess(dialog)
        def encoder_list_ready():
            for line in bytes(probe.readAllStandardOutput()).decode(errors='replace').splitlines():
                fields = line.split()
                if len(fields) > 1 and fields[0].startswith('V'):
                    codecs.add(fields[1])
            update_encoders()
            index = encoder.findData(saved.get('bake_encoder', 'software'))
            if index >= 0:
                encoder.setCurrentIndex(index)
        probe.finished.connect(encoder_list_ready)
        probe.start(ffmpeg_path(), ['-hide_banner', '-encoders'])
        shots = (self.owner.grouped_sequence.project_shots() if self.owner.workspace_engine.startswith('minimax')
                 else self.sequence_shots)
        count = shot_layout(shots, self.options())[1]
        if count:
            first, last = bake_frame_range(saved, count)
            form.addRow('Timeline frames', QLabel(f'{first + 1} – {last + 1}  ·  {(last-first+1)/FPS:.2f} s'))
        buttons = DirectorButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Export')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if probe.state() != QProcess.ProcessState.NotRunning:
            # Keep the probe alive until Qt reaps it without blocking the dialog.
            probe.finished.disconnect(encoder_list_ready)
            probe.setParent(self)
            probe.finished.connect(probe.deleteLater)
            probe.kill()
        if not accepted:
            return
        saved = self.owner.shot_sequence_settings
        chosen = [field.value() // 2 * 2 for field in dimensions]
        if chosen == [width, height]:
            saved.pop('bake_size', None)
        else:
            saved['bake_size'] = chosen
        saved.update(bake_format=format_box.currentData(), bake_fps=rate.currentData(),
                     bake_audio_kbps=bitrate.currentData(), bake_prores_profile=profile.currentData(),
                     bake_layout=layout.currentData(), bake_depth=depth.currentData(), bake_flac_level=compression.currentData(),
                     bake_sample_rate=sample_rate.currentData(), bake_encoder=encoder.currentData())
        if FORMATS[format_box.currentData()].video in ('libvpx-vp9', 'libx264', 'libx265'):
            self.crf.setValue(quality.value())
        self.owner.mark_dirty()
        self.bake()

    def bake(self):
        if self._baking:return
        try:paths,opts=self.snapshot()
        except ValueError as error:QMessageBox.information(self,'Shot Sequence',str(error));return
        if 'bake_size' in opts:
            opts['width'], opts['height'] = opts['bake_size']
        audio_panel = self.owner.audio_panel
        kind = opts.get('bake_format', 'webm')
        from .audio_tracks import FINAL_ONLY
        from .source_audio import sequence_solo
        # Resolve Solo across both buses before excluding conditioning tracks.
        # An explicit solo auditions the original, even for a percentage lane.
        solo = sequence_solo(self.owner, paths)
        opts['source_audio_solo'] = solo
        audio_strips = []
        if audio_panel.enabled.isChecked():
            audio_strips = [copy.deepcopy(c) for c in audio_panel.clips
                            if not c.muted and (c.solo if solo else c.regeneration == FINAL_ONLY)]
        path = self.owner.next_export_path(f"{self.owner.current_project_name or 'Shot Sequence'}.{FORMATS[kind].suffix}")
        self.owner.statusBar().showMessage(f'Exporting {FORMATS[kind].suffix.upper()} with the timeline audio mix…')
        self._baking=True;self.playback_panel.combined_export.setEnabled(False)
        progress=self.progress_channel(self.bake_progress,'Final bake',lambda:self._baking)
        def finish():
            self._baking=False;progress.deleteLater()
            self.playback_panel.combined_export.setEnabled(True)
        def ready(_):
            self.bake_progress.setValue(100);self.bake_progress.setFormat('Final bake · saved · %p%')
            finish();self.bake_progress.hide();self.owner.record_export(path)
        def failed(message):
            self.bake_progress.setFormat('Final bake · failed · %p%')
            finish();self.bake_progress.hide();self.owner.export_failed(path,message)
        args = (paths,opts,str(path),False,None,progress.updated.emit,audio_strips)
        if FORMATS[kind].video:
            from .revision_jobs import final_bake
            from .ui import project_library_path
            if not self.owner.current_project_id:
                self.owner.save_library_project(automatic=True)
            meta = dict(id=self.owner.current_project_id, name=self.owner.current_project_name)
            snapshot = self.owner.project_payload(include_media=False)
            self.owner.start_disk_job(final_bake,(render_shots,args,project_library_path(),meta,snapshot,
                                      copy.deepcopy(self.owner.segments)),ready,failed,serialized=True)
        else:
            self.owner.start_disk_job(render_shots,args,ready,failed,serialized=True)
