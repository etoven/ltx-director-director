"""Queue-backed image upscaling and source/version-aware tile exports."""
import copy
from pathlib import Path


def image_event(owner,project_id,event):
    job=owner.render_queue.callback_job
    if job and event.get('kind')=='preview':job.preview_event=dict(event)
    if str(owner.current_project_id or '')!=str(project_id):return
    owner.image_generation_dock.show()
    owner.image_generation_panel.receive_event(event)


def image_started(owner,project_id):
    if str(owner.current_project_id or '')!=str(project_id):return
    owner.image_generation_panel.begin();owner.image_generation_dock.show();owner.image_generation_dock.raise_()


def image_ready(owner,spec,result,project_id):
    source=result.get('editor_source_path')
    if source:
        spec['editor_source_path']=source
        job=owner.render_queue.callback_job
        if job:job.portable['editor_source_path']=source
    if spec.get('catalog_entry'):
        path=result.get('path','')
        if not Path(path).is_file():raise ValueError('The image operation did not return an image file.')
        owner.media_catalog.import_paths([path],spec['catalog_entry'].get('folder',''))
    else:
        apply_result(owner,spec,result,project_id)
    image_event(owner,project_id,dict(kind='result',media='image',path=result.get('path','')))


def image_failed(owner,project_id,message):
    from PySide6.QtWidgets import QMessageBox
    image_event(owner,project_id,dict(kind='error',message=str(message)))
    QMessageBox.warning(owner,'Image generation failed',str(message))


def image_callbacks(owner,project_id):
    return dict(started=lambda:image_started(owner,project_id),
                progress=lambda event:image_event(owner,project_id,event),
                cancelled=lambda:image_event(owner,project_id,dict(kind='error',message='Image generation cancelled.')))


def same_source(target,spec):
    source=spec['segment']
    if target.media_path==source['media_path']:return True
    archive=getattr(target,'_archive_source',None)
    saved=spec.get('archive_source')
    # Lazy extraction changes the path, while retaining the same archived image.
    if archive and saved and tuple(archive)==tuple(saved):return True
    digest=spec.get('source_digest')
    return bool(digest and digest==getattr(target,'_media_digest',None) and archive and saved and str(archive[0])==str(saved[0]))


def apply_result(owner, spec, result, project_id):
    from .project_archive import clear_archived_source
    active = str(owner.current_project_id or '') == str(project_id)
    state = owner.project_sessions.get(project_id, {}).get('state', {})
    targets = owner.segments if active else state.get('segments', [])
    target = next((s for s in targets if s.id == spec['segment']['id']), None)
    source = spec['segment']
    if (target is None or target.kind != source.get('kind','image') or target.kind not in {'image','text'} or not same_source(target,spec)
            or (owner.project_type if active else state.get('projectType')) != spec['workspace_type']):
        job = owner.render_queue.callback_job
        if job:job.message = 'Image result retained; the target changed.'
        return
    path = result.get('path', '')
    if not Path(path).is_file():
        raise ValueError('The image operation did not return an image file.')
    original = source.get('upscale_original_path') or result.get('original_path') or source['media_path']
    clear_archived_source(target)
    if spec['type'] == 'upscale':
        target.upscale_original_path = original
        target.upscale_factor = (source.get('upscale_factor') or 1) * spec['scale']
    elif source.get('upscale_original_path'):
        # Editing an upscaled attachment keeps its native size and both export versions.
        target.upscale_original_path = source['upscale_original_path']
        target.upscale_factor = source.get('upscale_factor',0)
    if target.kind=='text':target.role=target.artwork_target_role if target.artwork_target_role in {'start','end'} else 'start'
    target.kind='image'
    target.media_path = path
    target.preview_path = path
    target.artwork_status = 'complete'
    if active:
        owner.refresh_timeline(next(i for i,s in enumerate(owner.segments) if s.id == target.id))
        owner.mark_dirty(); owner.cache_current_workspace(); owner.save_library_project(automatic=True,quiet=True)
    elif state:
        owner.project_sessions[project_id]['dirty'] = True


def queue_upscale(owner, segment_id, scale, *, crop=None, source_size=None, editor_state=None, input_segment=None):
    from .image_upscale import run_upscale
    from .local_generation import load_profile
    from PySide6.QtWidgets import QMessageBox
    target = next((s for s in owner.segments if s.id == segment_id), None)
    if not target or target.kind != 'image' or owner.linked_group(target.render_group):return
    if not owner.current_project_id:
        owner.initialize_empty_library_project(None)
        if not owner.current_project_id:return
        owner.save_library_project(automatic=True)
    if any(job.portable.get('type') == 'upscale' and job.portable.get('segment',{}).get('id') == segment_id
           and job.project_id == str(owner.current_project_id) and job.state in {'Waiting','Rendering','Cancelling'}
           for job in owner.render_queue.jobs):
        owner.statusBar().showMessage('This image already has an upscale job in the queue.',6000);return
    spec = dict(type='upscale',segment=copy.deepcopy(target.to_dict()),scale=scale,source_digest=getattr(target,'_media_digest',''),workspace_type=owner.project_type,crop=crop,source_size=source_size,editor_state=copy.deepcopy(editor_state or {}))
    if input_segment is not None:spec['input_segment']=copy.deepcopy(input_segment)
    if getattr(target,'_archive_source',None):spec['archive_source'] = list(target._archive_source)
    project_id = owner.current_project_id
    profile = load_profile(owner.settings)
    return owner.start_render_job(run_upscale,(spec,profile),lambda result:image_ready(owner,spec,result,project_id),
        lambda message:image_failed(owner,project_id,message),
        title=f'{owner.current_project_name} · {target.name} · Upscale {scale}×',source='local',
        model='Real-ESRGAN',kind='Image',details=f'{scale}× image upscale',render_group=target.render_group,portable=spec,**image_callbacks(owner,project_id))


def export_version(owner, segment_id, original):
    from .project_archive import clear_archived_source
    segment = next((s for s in owner.segments if s.id == segment_id), None)
    if not segment or segment.kind != 'image':return
    exported = copy.deepcopy(segment)
    if original and segment.upscale_original_path:
        clear_archived_source(exported)
        exported.media_path = exported.preview_path = segment.upscale_original_path
    owner.export_segment(exported,next(i for i,s in enumerate(owner.segments,1) if s.id == segment_id))



def show_dialog(owner,dialog):
    from PySide6.QtCore import Qt
    dialogs=getattr(owner,'_image_operation_dialogs',None)
    if dialogs is None:dialogs=[];owner._image_operation_dialogs=dialogs
    dialogs.append(dialog);dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.finished.connect(lambda *_:dialogs.remove(dialog) if dialog in dialogs else None)
    dialog.show();dialog.raise_();dialog.activateWindow()


def start(owner,segment_id,scale):
    from .image_edit_dialog import ImageOperationDialog
    target=next((s for s in owner.segments if s.id==segment_id),None)
    if target and target.kind=='image':show_dialog(owner,ImageOperationDialog(owner,target,'upscale',scale))


def edit(owner,segment_id):
    from .image_edit_dialog import ImageOperationDialog
    target=next((s for s in owner.segments if s.id==segment_id),None)
    if target and target.kind=='image':show_dialog(owner,ImageOperationDialog(owner,target))


def edit_job(owner,job):
    """Edit a queue output without changing that job or its visual queue position."""
    from .image_edit_dialog import ImageOperationDialog
    from .models import Segment
    from PySide6.QtWidgets import QMessageBox
    spec=copy.deepcopy(job.portable or {})
    record=spec.get('record') or {}
    segment_id=spec.get('segment',{}).get('id') or record.get('id')
    def opened():
        if str(owner.current_project_id or '')!=str(job.project_id):return
        target=next((s for s in owner.segments if s.id==segment_id),None)
        if target is None or target.kind not in {'image','text'}:
            QMessageBox.information(owner,'Edit Image','The original segment is no longer in this project.');return
        if spec.get('type') in {'image_edit','upscale'}:
            # Crop and mask coordinates belong to the original input, not the result.
            raw=spec.get('input_segment') or spec.get('segment') or {}
            image=Segment.from_dict(raw);archive=raw.get('_archive_source') or spec.get('archive_source')
            if archive:image._archive_source=tuple(archive)
            frozen=spec.get('editor_source_path')
            if frozen and Path(frozen).is_file():
                from .project_archive import clear_archived_source
                clear_archived_source(image);image.media_path=image.preview_path=frozen
            if not Path(image.media_path).is_file() and not getattr(image,'_archive_source',None):
                QMessageBox.information(owner,'Edit Image','The original input image is unavailable; its saved crop and mask cannot be restored onto the rendered output.');return
            image.kind='image'
            dialog=ImageOperationDialog(owner,target,'upscale' if spec['type']=='upscale' else 'edit',spec.get('scale',4),input_segment=image,editor_spec=spec)
        else:
            source=job.output_path if job.output_path and Path(job.output_path).is_file() else record.get('sourceImage') or target.media_path
            if not source:
                QMessageBox.information(owner,'Edit Image','This job has no generated or source image available yet.');return
            image=copy.deepcopy(target)
            if source!=target.media_path:
                from .project_archive import clear_archived_source
                clear_archived_source(image)
            image.kind='image';image.media_path=image.preview_path=source
            settings=dict(instruction=record.get('artworkPrompt') or target.artwork_prompt or '',steps=spec.get('config',{}).get('steps') or job.sampling_steps)
            dialog=ImageOperationDialog(owner,target,input_segment=image,editor_spec=settings)
        show_dialog(owner,dialog)
    if str(owner.current_project_id or '')!=str(job.project_id):
        owner.open_library_project(project_id=str(job.project_id),on_open=opened)
    else:opened()


def queue_edit(owner, segment_id, instruction, *, crop=None, source_size=None, keep_aspect=True, mask_path='', output_size=None, steps=None, cfg=None, references=None, input_segment=None, painted_mask_path='', editor_state=None):
    from .image_upscale import run_image_edit
    from .local_generation import load_profile
    from PySide6.QtWidgets import QMessageBox
    target = next((s for s in owner.segments if s.id == segment_id), None)
    if not target or (target.kind!='image' and not (input_segment and target.kind=='text')) or owner.linked_group(target.render_group) or not instruction.strip():return
    if not owner.current_project_id:
        owner.initialize_empty_library_project(None)
        if not owner.current_project_id:return
        owner.save_library_project(automatic=True)
    spec = dict(type='image_edit',segment=copy.deepcopy(target.to_dict()),instruction=instruction.strip(),
                source_digest=getattr(target,'_media_digest',''),workspace_type=owner.project_type,
                crop=crop,source_size=source_size,keep_aspect=keep_aspect,mask_path=mask_path,output_size=output_size,steps=steps,cfg=cfg,references=copy.deepcopy(references or []),painted_mask_path=painted_mask_path,editor_state=copy.deepcopy(editor_state or {}))
    if input_segment is not None:spec['input_segment']=copy.deepcopy(input_segment)
    if getattr(target,'_archive_source',None):spec['archive_source'] = list(target._archive_source)
    project_id = owner.current_project_id
    return owner.start_render_job(run_image_edit,(spec,load_profile(owner.settings)),
        lambda result:image_ready(owner,spec,result,project_id),
        lambda message:image_failed(owner,project_id,message),
        title=f'{owner.current_project_name} · {target.name} · Edit Image',source='local',model='Flux 2 Klein',
        kind='Image',details='Edit selected image',render_group=target.render_group,portable=spec,**image_callbacks(owner,project_id))


def edit_catalog(owner, entry):
    from .image_edit_dialog import ImageOperationDialog
    from .models import Segment
    path = str(entry.get('path') or '')
    if not Path(path).is_file():
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(owner, 'Edit Image', 'The catalog image is unavailable.')
        return
    segment = Segment(entry.get('name') or Path(path).name, path, path)
    show_dialog(owner, ImageOperationDialog(owner, segment, catalog_entry=entry))


def queue_catalog_edit(owner, segment, entry, instruction, **options):
    from .image_upscale import run_image_edit
    from .local_generation import load_profile
    if not instruction or not Path(segment.media_path).is_file():
        return None
    spec = dict(type='image_edit', segment=segment.to_dict(), instruction=instruction,
                workspace_type=owner.project_type, catalog_entry=copy.deepcopy(entry), **options)
    project_id = owner.current_project_id
    return owner.start_render_job(run_image_edit, (spec, load_profile(owner.settings)),
        lambda result: image_ready(owner, spec, result, project_id),
        lambda message: image_failed(owner, project_id, message),
        title=entry.get('name', 'Catalog image')+' · Edit Image', source='local', model='Flux 2 Klein',
        kind='Image', details='Edit catalog image', portable=spec, **image_callbacks(owner, project_id))
