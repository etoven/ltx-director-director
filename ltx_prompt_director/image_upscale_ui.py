"""Queue-backed image upscaling and source/version-aware tile exports."""
import copy
from pathlib import Path


def image_event(owner,project_id,event):
    job=owner.render_queue.callback_job
    if job and event.get('kind')=='preview':job.preview_event=dict(event)
    if str(owner.current_project_id or '')!=str(project_id):return
    owner.render_queue_dock.show()
    owner.refresh_selected_render_preview()


def image_started(owner,project_id):
    if str(owner.current_project_id or '')!=str(project_id):return
    owner.render_queue_dock.show();owner.render_queue_dock.raise_()


def image_ready(owner,spec,result,project_id):
    source=result.get('editor_source_path')
    if isinstance(source,(str,Path)) and source:
        source=str(source)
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


def saved_edit(spec):
    fields = ('instruction', 'crop', 'source_size', 'keep_aspect', 'mask_path',
              'painted_mask_path', 'output_size', 'steps', 'cfg', 'references',
              'editor_state', 'image_selection', 'editor_source_path')
    state = {key: copy.deepcopy(spec[key]) for key in fields if key in spec}
    if not state.get('editor_source_path'):
        state['editor_source_path'] = (spec.get('input_segment') or spec.get('segment') or {}).get('media_path', '')
    return state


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
    previous_edit = target.image_edit_state
    original_image = target.original_image() or target.crop_original_path
    if not original_image and target.kind == 'image':
        original_image = ((previous_edit or {}).get('editor_source_path')
                          or result.get('editor_source_path') or original)
    clear_archived_source(target)
    target.image_original_path = str(original_image or '')
    if spec['type'] == 'image_edit':
        target.image_edit_state = previous_edit or saved_edit(spec)
        target.image_edit_state.pop('draft_only', None)
    elif previous_edit:
        target.image_edit_state = previous_edit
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
    spec['segment'].pop('image_edit_state',None)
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


def matching_edit_output(record, archive_source, digest, outputs):
    """Match an archived timeline attachment to a legacy queue result by content."""
    import hashlib
    from .models import Segment
    from .project_archive import materialize_source

    def file_digest(path):
        with open(path, 'rb') as stream:
            hasher=hashlib.sha256()
            while chunk:=stream.read(1024*1024):
                hasher.update(chunk)
            return hasher.hexdigest()

    if not digest:
        image=Segment.from_dict(record)
        if archive_source:
            image._archive_source=tuple(archive_source)
        digest=file_digest(materialize_source(image))
    for job_id,path in outputs:
        try:
            if file_digest(path)==digest:
                return job_id
        except OSError:
            continue
    return None


def edit(owner,segment_id,family=None):
    from .image_edit_dialog import ImageOperationDialog
    from .project_archive import clear_archived_source
    target=next((s for s in owner.segments if s.id==segment_id),None)
    if not target or target.kind!='image':
        return
    spec=target.image_edit_state
    if spec and spec.get('editor_source_path'):
        image=copy.deepcopy(target)
        clear_archived_source(image)
        image.media_path=image.preview_path=spec['editor_source_path']
        show_dialog(owner,ImageOperationDialog(owner,target,input_segment=image,family=family,editor_spec=spec))
        return
    # Recover older projects from matching saved queue entries.
    project_id=str(owner.current_project_id)
    candidates=[job for job in reversed(owner.render_queue.jobs)
                if job.project_id==project_id and job.portable.get('type')=='image_edit'
                and job.portable.get('segment',{}).get('id')==segment_id]
    for job in candidates:
        if (job.output_path and job.output_path==target.media_path) or same_source(target,job.portable):
            edit_job(owner,job,family=family)
            return
    outputs=[(job.id,job.output_path) for job in candidates if job.output_path]
    if not outputs:
        show_dialog(owner,ImageOperationDialog(owner,target,family=family))
        return
    identity=dict(segment=target.to_dict(),archive_source=getattr(target,'_archive_source',None),
                  source_digest=getattr(target,'_media_digest',''))
    def resolved(job_id):
        if str(owner.current_project_id)!=project_id:
            return
        current=next((item for item in owner.segments if item.id==segment_id),None)
        if current is None or not same_source(current,identity):
            return
        job=next((item for item in candidates if item.id==job_id),None)
        if job:
            edit_job(owner,job,family=family)
        else:
            show_dialog(owner,ImageOperationDialog(owner,target,family=family))
    owner.start_disk_job(matching_edit_output,
                         (identity['segment'],identity['archive_source'],identity['source_digest'],outputs),
                         resolved,lambda _:resolved(None))


def edit_job(owner,job,family=None):
    """Edit a queue output without changing that job or its visual queue position."""
    from .image_edit_dialog import ImageOperationDialog
    from .models import Segment
    from PySide6.QtWidgets import QMessageBox
    from .project_archive import clear_archived_source
    raw_spec=dict(job.portable or {})
    frozen=raw_spec.get('editor_source_path')
    output=Path(job.output_path) if job.output_path else None
    # Prefer the full-size original stored beside the render, including older
    # jobs whose saved source pointer was incorrect.
    retained=next((p for p in output.parent.glob('source-input.*') if p.is_file()),None) if output else None
    if output and not retained:
        retained=next((p for p in (output.parent.parent/'Inputs').glob('source-input.*') if p.is_file()),None)
    if retained:
        raw_spec['editor_source_path']=str(retained)
    elif not isinstance(frozen,(str,Path)) or not frozen or not Path(frozen).is_file() or (output and Path(frozen)==output):
        raw_spec.pop('editor_source_path',None)
    spec=copy.deepcopy(raw_spec)
    # Earlier builds kept the submitted pixels beside the retained input.
    if retained:
        for index, ref in enumerate(spec.get('references') or []):
            suffix = Path(ref['path']).suffix.lower()
            saved = retained.with_name(f'edit-reference-{index}{suffix}')
            if saved.is_file():
                ref['path'] = str(saved)
    record=spec.get('record') or {}
    segment_id=spec.get('segment',{}).get('id') or record.get('id')
    if spec.get('catalog_entry') and spec.get('type')=='image_edit':
        raw=spec.get('input_segment') or spec.get('segment') or {}
        image=Segment.from_dict(raw)
        frozen=spec.get('editor_source_path')
        if frozen and Path(frozen).is_file():
            clear_archived_source(image)
            image.media_path=image.preview_path=str(frozen)
        if not image.media_path or not Path(image.media_path).is_file():
            QMessageBox.information(owner,'Edit Image','The original catalog image is unavailable; the saved crop and mask cannot be restored.')
            return
        image.kind='image'
        show_dialog(owner,ImageOperationDialog(owner,image,family=family,editor_spec=spec,catalog_entry=spec['catalog_entry']))
        return
    def opened():
        if str(owner.current_project_id or '')!=str(job.project_id):return
        target=next((s for s in owner.segments if s.id==segment_id),None)
        if target is None or target.kind not in {'image','text'}:
            QMessageBox.information(owner,'Edit Image','The original segment is no longer in this project.');return
        if spec.get('type') in {'image_edit','upscale'}:
            # Crop and mask coordinates belong to the original input, not the result.
            raw=spec.get('input_segment') or spec.get('segment') or {}
            image=Segment.from_dict(raw);archive=raw.get('_archive_source') or spec.get('archive_source')
            if archive:
                image._archive_source=tuple(archive)
                image._media_digest=raw.get('_media_digest') or (spec.get('source_digest','') if not spec.get('input_segment') else '')
            frozen=spec.get('editor_source_path')
            if frozen and Path(frozen).is_file():
                from .project_archive import clear_archived_source
                clear_archived_source(image);image.media_path=image.preview_path=frozen
            if not Path(image.media_path).is_file() and not getattr(image,'_archive_source',None):
                QMessageBox.information(owner,'Edit Image','The original input image is unavailable; its saved crop and mask cannot be restored onto the rendered output.');return
            image.kind='image'
            dialog=ImageOperationDialog(owner,target,'upscale' if spec['type']=='upscale' else 'edit',spec.get('scale',4),input_segment=image,family=family,editor_spec=spec)
        else:
            original_source=record.get('sourceImage') or spec.get('source_path')
            if original_source and not Path(original_source).is_file():
                QMessageBox.information(owner,'Edit Image','The original input image is unavailable; this edit cannot be reopened with its original source.')
                return
            source=original_source or (job.output_path if job.output_path and Path(job.output_path).is_file() else target.media_path)
            if not source:
                QMessageBox.information(owner,'Edit Image','This job has no generated or source image available yet.');return
            image=copy.deepcopy(target)
            if source!=target.media_path:
                from .project_archive import clear_archived_source
                clear_archived_source(image)
            image.kind='image';image.media_path=image.preview_path=source
            from .local_generation import image_edit_selection
            settings=dict(instruction=record.get('artworkPrompt') or target.artwork_prompt or '',steps=spec.get('config',{}).get('steps') or job.sampling_steps,
                          image_selection=image_edit_selection(spec.get('config') or {}))
            dialog=ImageOperationDialog(owner,target,input_segment=image,family=family,editor_spec=settings)
        show_dialog(owner,dialog)
    if str(owner.current_project_id or '')!=str(job.project_id):
        if not job.project_id:
            QMessageBox.information(owner,'Edit Image','This job has no saved project to reopen.')
            return
        owner.open_library_project(project_id=str(job.project_id),on_open=opened)
    else:opened()


def edit_model_label(profile):
    return {'pony': 'Pony Realism', 'h3_image': 'MiniMax H3-Image'}.get(profile.get('image_variant'), 'Flux 2 Klein')


def queue_edit(owner, segment_id, instruction, *, crop=None, source_size=None, keep_aspect=True, mask_path='', output_size=None, steps=None, cfg=None, references=None, input_segment=None, painted_mask_path='', editor_state=None,image_selection=None):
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
    spec['segment'].pop('image_edit_state',None)
    if input_segment is not None:spec['input_segment']=copy.deepcopy(input_segment)
    if getattr(target,'_archive_source',None):spec['archive_source'] = list(target._archive_source)
    project_id = owner.current_project_id
    profile={**load_profile(owner.settings),**(image_selection or {})}
    from .local_generation import image_edit_selection
    spec['image_selection']=image_edit_selection(profile)
    job=owner.start_render_job(run_image_edit,(spec,profile),
        lambda result:image_ready(owner,spec,result,project_id),
        lambda message:image_failed(owner,project_id,message),
        title=f'{owner.current_project_name} · {target.name} · Edit Image',source='local',model=edit_model_label(profile),
        kind='Image',details='Edit selected image',render_group=target.render_group,portable=spec,**image_callbacks(owner,project_id))
    if job is not None:
        # A new draft may replace the editor input before the render finishes.
        target.image_original_path = target.original_image()
        target.image_edit_state = dict(saved_edit(spec), draft_only=True)
        owner.mark_dirty()
        owner.cache_current_workspace()
    return job


def edit_catalog(owner, entry, family=None):
    from .image_edit_dialog import ImageOperationDialog
    from .models import Segment
    path = str(entry.get('path') or '')
    if not Path(path).is_file():
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(owner, 'Edit Image', 'The catalog image is unavailable.')
        return
    segment = Segment(entry.get('name') or Path(path).name, path, path)
    show_dialog(owner, ImageOperationDialog(owner, segment, catalog_entry=entry, family=family))


def queue_catalog_edit(owner, segment, entry, instruction, **options):
    from .image_upscale import run_image_edit
    from .local_generation import load_profile
    if not instruction or not Path(segment.media_path).is_file():
        return None
    spec = dict(type='image_edit', segment=segment.to_dict(), instruction=instruction,
                workspace_type=owner.project_type, catalog_entry=copy.deepcopy(entry), **options)
    project_id = owner.current_project_id
    profile={**load_profile(owner.settings),**(spec.get('image_selection') or {})}
    from .local_generation import image_edit_selection
    spec['image_selection']=image_edit_selection(profile)
    return owner.start_render_job(run_image_edit, (spec, profile),
        lambda result: image_ready(owner, spec, result, project_id),
        lambda message: image_failed(owner, project_id, message),
        title=entry.get('name', 'Catalog image')+' · Edit Image', source='local', model=edit_model_label(profile),
        kind='Image', details='Edit catalog image', portable=spec, **image_callbacks(owner, project_id))


def _read_original(path, directory):
    from PIL import Image
    from .media import store_project_media, thumbnail_for_image

    with Image.open(path) as image:
        image.load()
    source = str(store_project_media(path, directory))
    return source, thumbnail_for_image(source)


def restore_original(owner, segment):
    """Replace only the clicked attachment after validating the saved image off-thread."""
    project = owner.current_project_id
    current = segment.media_path
    original = segment.original_image()
    if not original or owner.linked_group(segment.render_group):
        return
    owner.statusBar().showMessage('Restoring original image…')

    def ready(result):
        from .project_archive import clear_archived_source
        index = next((i for i, item in enumerate(owner.segments) if item is segment), None)
        if (owner.current_project_id != project or index is None or segment.media_path != current
                or segment.original_image() != original or owner.linked_group(segment.render_group)
                or segment.artwork_status == 'generating' or owner.ai_busy):
            owner.statusBar().showMessage('The segment changed. Original image was not restored.', 6000)
            return
        owner.project_history.record()
        clear_archived_source(segment)
        segment.media_path, segment.preview_path = result
        segment.artwork_status = ''
        owner.refresh_timeline(index)
        owner.mark_dirty()
        owner.cache_current_workspace()
        if project:
            owner.save_library_project(automatic=True, quiet=True)
        owner.statusBar().showMessage('Original image restored. Undo with Ctrl+Z.', 6000)

    def failed(message):
        owner.statusBar().showMessage('Could not restore the original image. ' + str(message), 12000)

    owner.start_disk_job(_read_original, (original, owner.project_media_directory()), ready, failed)
