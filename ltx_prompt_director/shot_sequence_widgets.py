"""Completed-shot ordering and rendering controls, using Director's existing player."""
from __future__ import annotations
from .file_dialogs import choose_files
import copy
import hashlib
import shutil
import threading
import time
from pathlib import Path
from importlib.resources import files
from uuid import uuid4

from PySide6.QtCore import Qt, Signal, QObject, QTimer, QSize, QEvent
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,
                              QDoubleSpinBox,QSpinBox,QListWidget,QListWidgetItem,QAbstractItemView,
                              QDialog,QDialogButtonBox,QFormLayout,QMenu,QToolButton,QMessageBox,QProgressBar,QSizePolicy)
from .models import Segment
from .media import prepare_media, safe_media_filename, TIMELINE_VIDEO_SUFFIXES
from .project_archive import materialize_source
from .shot_sequence import MODES, settings, probe, render_sequence, shot_layout, independent_transitions, inherit_transitions
from .shot_timeline import ShotTimeline
from .shot_preview_cache import PreviewCache, PreviewPriority, make_plan, source_identity
from .local_latent_player import nearest_latent_index, read_latent_preview_image
from .audio_scrub import AudioScrubber
from .responsive_layout import ControlRow
from .studio_ui import icon as timeline_icon
from .missing_media import segment_source
from .task_progress import report_progress


def render_shots(shots,options,output=None,preview=False,cancel=None,progress=None):
    # Resolve portable originals off the GUI thread, including archived source movies.
    paths=[]
    for shot in shots:
        if cancel is not None and cancel.is_set():raise RuntimeError('Shot sequence operation cancelled.')
        paths.append(str(segment_source(shot)))
    options={**options,'_frame_limits':[max(1,round(s.duration*24)) for s in shots],
             '_trim_starts':[max(0,int(s.trim_start or 0)) for s in shots],
             '_shot_ids':[s.id for s in shots]}
    def update(percent, stage):
        report_progress(percent, stage)
        if progress:
            progress(percent, stage)
    return render_sequence(paths,options,output,preview,cancel,update)


def render_preview(shots,options,cancel,progress=None):
    try:return render_shots(shots,options,None,True,cancel,progress)
    except RuntimeError:
        if cancel.is_set():return None
        raise


def import_shots(paths, directory):
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
    result=[]
    for path in paths:
        source=Path(path)
        if not source.is_file() or source.suffix.lower() not in TIMELINE_VIDEO_SUFFIXES:
            raise ValueError(f'Choose a completed movie: {source.name}')
        dest=directory/(uuid4().hex+'-'+safe_media_filename(source.name,'shot'))
        try:
            shutil.copy2(source,dest)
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
        self._active=False;self._pending=False;self._pending_position=0
        self._desired_playing=False;self._installing=False;self._available_frames=0;self._waiting_position=False
        self._seek_target = None
        self._staged_preview = None
        self._priority = None
        self._focused_frames = None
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
        self.width=QSpinBox();self.height=QSpinBox()
        for field,value in [(self.width,1280),(self.height,704)]:field.setRange(32,8192);field.setSingleStep(2);field.setValue(value)
        row2=ControlRow()
        self.export_settings = QWidget(self)
        self.export_settings.setLayout(row2)
        self.export_settings.hide()
        for text,widget in [('Blend',self.blend),('Overlap',self.overlap),('Side',self.side),('Width',self.width),('Height',self.height),('CRF',self.crf)]:
            target=row2 if text in {"Width","Height","CRF"} else row
            target.addWidget(QLabel(text));target.addWidget(widget)
        row2.addStretch()
        left=QWidget();column=QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.shots=ShotTimeline()
        self.shots.movies_dropped.connect(self.add_paths)
        self.shots.movies_replaced.connect(self.replace_paths)
        self.shots.status_requested.connect(self.set_shot_status)
        self.shots.side_requested.connect(self.set_shot_side)
        self.shots.blend_requested.connect(self.set_shot_blend)
        self.shots.export_requested.connect(self.export_segment)
        self.shots.trim_started.connect(self.pause_for_edit)
        self.shots.trim_requested.connect(self.trim_shot)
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
        self.preview.player.positionChanged.connect(self.sequence_position_changed)
        self.preview.player.playbackStateChanged.connect(self.sequence_playback_changed)
        self.preview.player.mediaStatusChanged.connect(self.handle_preview_media_status, Qt.ConnectionType.QueuedConnection)
        owner.audio_panel.transport.position_changed.connect(self.follow_uncached_position)
        self.summary=QLabel('No shots yet')
        inspector_layout.addWidget(self.summary)
        self.bake_progress=QProgressBar()
        self.bake_progress.setRange(0,100);self.bake_progress.setValue(0);self.bake_progress.hide();layout.addWidget(self.bake_progress)
        for control,signal in [(self.crf,self.crf.valueChanged),
                               (self.width,self.width.valueChanged),(self.height,self.height.valueChanged)]:signal.connect(self.options_changed)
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
        return (not getattr(self.owner, '_queue_preview', False)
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
        return settings({**getattr(self.owner,'shot_sequence_settings',{}),
                         'crf':self.crf.value(),'width':self.width.value(),'height':self.height.value()})

    def invalidate(self):
        self._priority = None
        self._focused_frames = None
        self._pending_overlay = None
        self._latent_lookup_at = 0
        self._latent_sample = None
        self._latent_request = self._latent_target = self._latent_ready = None
        self._audio_scrub.cancel()
        self._revision+=1
        self._build_timer.stop()
        if self._cancel:self._cancel.set()
        self._cancel=None
        self._available_frames = 0
        self._seek_target = None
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
        self.invalidate();self._signature=None;self._plan=None;self.set_coverage([])

    def refresh(self):
        opts=independent_transitions([shot.id for shot in self.sequence_shots],getattr(self.owner,'shot_sequence_settings',None))
        self.owner.shot_sequence_settings=opts
        tags=self.owner.project_status_tags()
        signature=(self.owner.workspace_revision,tuple((s.id,s.media_path,s.duration,s.name,s.preview_path,source_identity(s)) for s in self.sequence_shots),tuple(opts.items()),tuple((t["name"],t["color"]) for t in tags))
        if signature==self._signature:return
        self._active=self.owner.workspace_engine=='shot_sequence' or bool(getattr(self.owner,'grouped_sequence',None) and self.owner.grouped_sequence.enabled)
        self._signature=signature;self._populating=True
        selected={item.data(Qt.ItemDataRole.UserRole) for item in self.shots.selectedItems()}
        current_row=self.shots.currentRow()
        current=self.shots.item(current_row)
        current_id=current.data(Qt.ItemDataRole.UserRole) if current else None
        self.blend.setCurrentText(opts['blend']);self.side.setCurrentIndex(self.side.findData(opts['side']))
        self.overlap.setValue(opts['overlap']);self.crf.setValue(opts['crf']);self.width.setValue(opts['width']);self.height.setValue(opts['height'])
        self.shots.clear()
        for index,shot in enumerate(self.sequence_shots):
            item=QListWidgetItem(f'{index+1:02d} · {shot.name}\n{shot.duration:.2f}s')
            item.setData(Qt.ItemDataRole.UserRole,shot.id)
            start=int(shot.trim_start or 0)/24
            item.setToolTip(f'{shot.media_path}\nSource in {start:.3f}s · out {start+shot.duration:.3f}s')
            from PySide6.QtGui import QIcon
            item.setIcon(QIcon(shot.preview_path))
            self.shots.addItem(item)
        self.shots.set_shots(self.sequence_shots,opts)
        for clip, shot in zip(self.shots.clips, self.sequence_shots):
            clip['linked'] = bool(self.owner.linked_group(shot.render_group))
        self.shots.set_statuses(opts.get('shot_statuses',{}),tags)
        for index,shot in enumerate(self.sequence_shots):
            if shot.id==current_id:self.shots.setCurrentRow(index)
        for index,shot in enumerate(self.sequence_shots):self.shots.item(index).setSelected(shot.id in selected)
        if self.sequence_shots and not any(shot.id==current_id for shot in self.sequence_shots):
            self.shots.setCurrentRow(min(max(0,current_row),len(self.sequence_shots)-1))
        self._populating=False
        self.sync_transition_controls()
        joins,total=shot_layout(self.sequence_shots,opts)
        self.summary.setText(f'{len(self.sequence_shots)} shots · {total/24:.2f}s · per-shot transitions · audio included')
        plan=make_plan(copy.deepcopy(self.sequence_shots),opts)
        changed=self._plan is None or plan.signature!=self._plan.signature
        self._plan=plan
        # A split can leave the assembled frames identical while introducing a
        # new strip ID. Populate its thumbnails/waveform without rebuilding.
        for key,(images,peaks) in self.cache.thumbnails(plan).items():self.install_thumbnails(plan,key,images,peaks)
        if changed:
            self._pending_position=min(self._pending_position,round(plan.count/24*1000))
            self.invalidate()
            self.set_coverage(self.cache.coverage(plan))
            self._pending=bool(plan.parts)
            if self._active and self._pending:self._build_timer.start()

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
        self.blend.setCurrentText(join['blend']);self.overlap.setValue(join['overlap'])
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
        self.owner.start_disk_job(import_shots,(list(paths),self.owner.project_media_directory()/'videos'),imported,
                                 lambda message:QMessageBox.warning(self,'Shot import failed',message))

    def replace_paths(self,paths,target_id):
        if not paths:return
        project=(self.owner.current_project_id,self.owner.workspace_revision)
        def imported(shots):
            location=next((i for i,s in enumerate(self.sequence_shots) if s.id==target_id),-1)
            if project!=(self.owner.current_project_id,self.owner.workspace_revision) or location<0:
                for shot in shots:Path(shot.media_path).unlink(missing_ok=True)
                return
            if not shots:return
            # Keep the slot identity and sequence order, adopting the full length
            # of the replacement. Additional dropped movies follow this slot.
            shots[0].id=target_id
            self.owner.shot_sequence_settings=inherit_transitions([shot.id for shot in shots[1:]],self.owner.shot_sequence_settings,target_id)
            self.sequence_shots[location:location+1]=shots
            self.owner.refresh_timeline();self.shots.setCurrentRow(location);self.owner.mark_dirty()
        self.owner.start_disk_job(import_shots,(list(paths),self.owner.project_media_directory()/'videos'),imported,
                                 lambda message:QMessageBox.warning(self,'Shot replacement failed',message))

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
                self.owner.export_segment(shot,index+1)
                return

    def pause_for_edit(self):
        self._desired_playing=False
        self._audio_scrub.cancel()
        self.playback_panel.player.pause()

    def trim_shot(self,ident,start,end):
        shot=next((shot for shot in self.sequence_shots if shot.id==ident),None)
        if shot is None or self.owner.linked_group(shot.render_group):return
        total=shot.media_duration_frames or (int(shot.trim_start or 0)+round(shot.duration*24))
        start=max(0,min(int(start),total-1));end=max(start+1,min(int(end),total))
        if start==int(shot.trim_start or 0) and end-start==round(shot.duration*24):return
        shot.trim_start=start;shot.duration=(end-start)/24;shot.shot_trimmed=True
        self.owner.refresh_timeline();self.owner.mark_dirty()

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
        joins=dict(opts['shot_transitions']);joins[right.id]=dict(joins[shot.id])
        joins[shot.id]=dict(blend='cut',overlap=0.0,side='source')
        statuses=dict(opts.get('shot_statuses',{}))
        if shot.id in statuses:statuses[right.id]=statuses[shot.id]
        self.owner.shot_sequence_settings={**opts,'shot_transitions':joins,'shot_statuses':statuses}
        self.sequence_shots.insert(index+1,right)
        self.owner.refresh_timeline();self.shots.setCurrentRow(index+1);self.owner.mark_dirty()

    def begin_sequence_scrub(self):
        if not self._desired_playing:
            self._audio_scrub.begin()

    def seek_decoder(self):
        if self.owns_preview and self.preview._memory_preview and not self._waiting_position and not self._installing:
            self.preview.seek_to(self._pending_position)

    def scrub_sequence(self,milliseconds):
        self.seek_sequence(milliseconds,audible=True)

    def step_sequence(self,milliseconds):
        self.pause_for_edit()
        self.seek_sequence(milliseconds)

    def seek_sequence(self,milliseconds,audible=False):
        if self.owner.workspace_engine == 'shot_sequence':
            cast = getattr(self.owner, 'cast_preview', None)
            if self.owns_preview and cast and cast.command('seek', milliseconds / 1000):
                return
            self.owner.activate_editing_preview()
            self.owner.project_preview_dock.show()
            self.owner.project_preview_dock.raise_()
            if not self.preview._memory_preview:
                self.preview.play.setEnabled(bool(self.sequence_shots))
                self.preview.export.setEnabled(bool(self.sequence_shots) and not self._baking)
                self.preview.title.setText('Shot Sequence · RAM preview')
                self._pending = True
                self._build_timer.start(0)
        self.seek_cached_position(milliseconds, audible)

    def seek_cached_position(self, milliseconds, audible=False):
        """Keep a requested seek authoritative until the decoder reaches it."""
        duration = self._plan.count if self._plan else round(self.shots.total * 24)
        if duration:
            milliseconds = min(milliseconds, round((duration-1)/24*1000))
        self._pending_position = max(0, milliseconds)
        self._seek_target = self._pending_position
        self._latent_lookup_at = 0
        self._waiting_position = self._pending_position >= self._available_frames / 24 * 1000
        self.shots.set_playhead(self._pending_position)
        self.owner.audio_panel.transport.seek(self._pending_position, audible=audible)
        if self._waiting_position and self._staged_preview:
            data, frames = self._staged_preview
            if self._pending_position < frames / 24 * 1000:
                self.install_preview(data, frames, immediate=True)
                return
        if self._waiting_position:
            if self._priority:
                self._priority.request(round(self._pending_position * 24 / 1000))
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
            if segment.kind == 'image':
                archive = getattr(segment, '_archive_source', None)
                if archive or any(p and Path(p).is_file() for p in (segment.media_path, segment.preview_path)):
                    anchor = following if segment.role == 'end' else cursor
                    key = (segment.id, segment.media_path, segment.preview_path, archive)
                    event = dict(media='anchor', path=key, segment=copy.copy(segment), row=row)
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
            local_time = max(0, min(position, end) - start)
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
            pixmap = getattr(card, 'source_pixmap', None)
            key = ('timeline', event['path'])
            image = pixmap.toImage() if pixmap and not pixmap.isNull() else None
        else:
            previews = [(max(clip['start'] - position, position - clip['end'], 0), index, clip['preview'])
                        for index, clip in enumerate(self.shots.clips) if not clip['preview'].isNull()]
            closest = min(previews, default=None)
            key, image = (('thumbnail', closest[1]), closest[2].toImage()) if closest else (
                'empty', None)
        token = ('pending', key)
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
        audio = self.owner.audio_panel.transport
        if self._waiting_position and self._desired_playing and not audio.timer.isActive():
            audio.position = self._pending_position
            audio.play()

    def follow_uncached_position(self, milliseconds):
        audio = self.owner.audio_panel.transport
        if not self.owns_preview or not audio.timer.isActive() or not self._desired_playing:
            return
        if not (self._waiting_position or self._installing):
            return
        duration = round((self._plan.count if self._plan else 0) * 1000 / 24)
        if duration and milliseconds >= duration:
            self._desired_playing = False
            self.preview.set_playing_controls(False)
            audio.pause()
            milliseconds = duration
        self._pending_position = milliseconds
        self._seek_target = milliseconds
        self.shots.set_playhead(milliseconds, follow=True)
        self.update_pending_preview()

    def sequence_position_changed(self,milliseconds):
        if not self.owns_preview:return
        if self._audio_scrub.active:return
        if self.preview._memory_preview and not self._installing and not self._waiting_position:
            if self._seek_target is not None:
                if abs(milliseconds - self._seek_target) > 85:
                    return
                self._seek_target = None
            self._pending_position=milliseconds
            self.update_pending_preview()
            self.shots.set_playhead(milliseconds,follow=self.playback_panel.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState)
            audio=self.owner.audio_panel.transport
            audio.position=milliseconds
            audio.sync(self.playback_panel.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState)
            audio.position_changed.emit(milliseconds)

    def sequence_playback_changed(self,state):
        if not self.owns_preview:return
        if self._audio_scrub.active:return
        if (self._installing or self._waiting_position) and state != QMediaPlayer.PlaybackState.PlayingState:
            return
        if not self._installing and state!=QMediaPlayer.PlaybackState.StoppedState:
            self._desired_playing=state==QMediaPlayer.PlaybackState.PlayingState
        audio=self.owner.audio_panel.transport
        if state==QMediaPlayer.PlaybackState.PlayingState:
            # The movie is the clock once its cached preview is playing.
            audio.timer.stop();audio.audition.stop()
            if not audio.playing:
                audio.playing=True;audio.playing_changed.emit(True)
        else:
            audio.pause()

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
                    self.preview.seek_to(self._pending_position)
        elif status == QMediaPlayer.MediaStatus.EndOfMedia and self._available_frames < (self._plan.count if self._plan else 0):
            if self._audio_scrub.active or self._installing or self._waiting_position or not self._desired_playing:
                return
            # Resume from the end of the old prefix once a longer prefix is ready.
            self._pending_position = round(self._available_frames / 24 * 1000)
            self._seek_target = self._pending_position
            self._waiting_position = True
            if self._staged_preview and self._pending_position < self._staged_preview[1] / 24 * 1000:
                self.install_preview(*self._staged_preview, immediate=True)
            else:
                self.show_uncached_frame()

    def install_thumbnails(self,plan,key,images,peaks):
        identity=plan.sources.get(key)
        if identity is None:return
        for shot in self.sequence_shots:
            if source_identity(shot)==source_identity(identity):
                total=max(1,round(identity.duration*24))
                start=int(shot.trim_start or 0);end=start+max(1,round(shot.duration*24))
                # Source workfiles are shared by all trims and split pieces.
                first=min(len(images)-1,start//24) if images else 0
                last=max(first+1,(end+23)//24)
                self.shots.set_thumbnails(shot.id,images[first:last])
                first_peak=min(len(peaks),round(start/total*len(peaks)))
                last_peak=max(first_peak+1,round(end/total*len(peaks)))
                self.shots.set_waveform(shot.id,peaks[first_peak:last_peak])

    def install_preview(self, data, frames, *, immediate=False):
        if not data or not self.owns_preview:
            return
        available_until = frames / 24 * 1000
        if self._pending_position >= available_until:
            if self._plan and frames == self._plan.count and not self._desired_playing:
                self._pending_position = round((frames - 1) / 24 * 1000)
            else:
                # An incomplete prefix must never clamp a requested seek.
                return
        if (not immediate and self.preview._memory_preview and self._desired_playing
                and self._available_frames / 24 * 1000 - self._pending_position > 350):
            self._staged_preview = (data, frames)
            return
        self._staged_preview = None
        self._pending_overlay = None
        self._decoder_seek_timer.stop()
        self._audio_scrub.cancel()
        self._available_frames = frames
        self._waiting_position = False
        self._seek_target = self._pending_position
        self._installing=True
        self.owner.timeline_preview.restore_preview_audio()
        self.playback_panel.set_memory_video('Shot Sequence · continuous preview',data,
                                      min(self._pending_position,max(0,round(frames/24*1000)-1)),
                                      autoplay=self._desired_playing)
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

    def snapshot(self):
        if not self.sequence_shots:raise ValueError('Add at least one completed shot.')
        if any(s.kind!='video' for s in self.sequence_shots):raise ValueError('Shot sequences accept completed movies only.')
        return copy.deepcopy(self.sequence_shots),self.options()

    def build_preview(self):
        if not self._plan or not self._plan.parts:return
        self._desired_playing=True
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
        if self.preview._memory_preview and not self._waiting_position and not self._installing:
            self.playback_panel.toggle_playback()
        elif self._desired_playing or self.owner.audio_panel.transport.playing:
            self._desired_playing=False
            self.owner.audio_panel.transport.pause()
        else:self.build_preview()
        self.playback_panel.set_playing_controls(self._desired_playing)

    def _start_cached_preview(self):
        if not self._active or not self._pending or not self._plan or not self._plan.parts:return
        if self._worker_running:return # latest revision starts after the cancelled job returns
        plan=self._plan;revision=self._revision
        self._pending=False;self._worker_running=True
        cancel=threading.Event();self._cancel=cancel
        priority = self._priority = PreviewPriority()
        if self._waiting_position:
            priority.request(round(self._pending_position * 24 / 1000))
        self.playback_panel.play.setEnabled(True)
        progress=RenderProgress(self)
        def cache_progress(value,stage):
            if revision!=self._revision:return
            self.cache_percent=value
            self.playback_panel.play.setToolTip(f'Background preview: {stage} · {value}%')
        progress.updated.connect(cache_progress,Qt.ConnectionType.QueuedConnection)
        coverage=self.cache.coverage(plan)
        self.set_coverage(coverage)
        def region(index):
            if revision!=self._revision:return
            start,end,_=coverage[index];coverage[index]=(start,end,True)
            self.set_coverage(coverage)
        progress.region.connect(region,Qt.ConnectionType.QueuedConnection)
        progress.thumbnail.connect(lambda key,images,peaks:self.install_thumbnails(plan,key,images,peaks) if revision==self._revision else None,Qt.ConnectionType.QueuedConnection)
        progress.partial.connect(lambda data,frames:self.install_preview(data,frames) if revision==self._revision else None,Qt.ConnectionType.QueuedConnection)
        def install_focused(start, width, height, frames):
            if revision == self._revision:
                self._focused_frames = start, width, height, frames
                self.update_pending_preview()
        progress.focused.connect(install_focused, Qt.ConnectionType.QueuedConnection)
        def finish():
            progress.deleteLater();self._worker_running=False
            if revision==self._revision:
                self._cancel = self._priority = None
                self.playback_panel.play.setEnabled(True)
            elif self._active and self._pending:self._build_timer.start()
        def ready(data):
            finish()
            if revision!=self._revision or data is None:return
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
        dialog = QDialog(self)
        dialog.setWindowTitle('Bake WebM')
        form = QFormLayout(dialog)
        fields = []
        for label, original in (('Width', self.width), ('Height', self.height), ('CRF', self.crf)):
            field = QSpinBox(dialog)
            field.setRange(original.minimum(), original.maximum())
            field.setSingleStep(original.singleStep())
            field.setValue(original.value())
            form.addRow(label, field)
            fields.append((field, original))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Bake WebM')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for field, original in fields:
                original.blockSignals(True)
                original.setValue(field.value())
                original.blockSignals(False)
            self.options_changed()
            self.bake()

    def bake(self):
        if self._baking:return
        try:paths,opts=self.snapshot()
        except ValueError as error:QMessageBox.information(self,'Shot Sequence',str(error));return
        path=self.owner.next_export_path((self.owner.current_project_name or 'Shot Sequence')+'.webm')
        self.owner.statusBar().showMessage('Baking shot sequence with source audio…')
        self._baking=True;self.playback_panel.export.setEnabled(False)
        progress=self.progress_channel(self.bake_progress,'Final bake',lambda:self._baking)
        def finish():
            self._baking=False;progress.deleteLater()
            enabled=bool(self.sequence_shots)
            self.playback_panel.export.setEnabled(enabled)
        def ready(_):
            self.bake_progress.setValue(100);self.bake_progress.setFormat('Final bake · saved · %p%')
            finish();self.bake_progress.hide();self.owner.record_export(path)
        def failed(message):
            self.bake_progress.setFormat('Final bake · failed · %p%')
            finish();self.bake_progress.hide();self.owner.export_failed(path,message)
        self.owner.start_disk_job(render_shots,(paths,opts,str(path),False,None,progress.updated.emit),ready,failed,serialized=True)
