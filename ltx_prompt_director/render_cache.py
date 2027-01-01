"""Content-dependent reuse of completed native video blocks."""
from contextvars import ContextVar
FORCE_RENDER=ContextVar("force_render",default=False)

import copy
import hashlib
import json
from pathlib import Path


def render_cache_from(*values):
    """Read optional/legacy metadata caches without losing a valid fallback.

    Older library metadata wrote a missing cache as an empty string. Some
    project metadata also contains JSON text; neither is a render-cache map.
    """
    empty=None
    for value in values:
        if isinstance(value,str):
            try:value=json.loads(value)
            except (ValueError,TypeError):continue
        if not isinstance(value,dict):continue
        valid={str(group):entry for group,entry in value.items()
               if isinstance(entry,dict) and isinstance(entry.get('result',{}),dict)}
        if valid:
            if valid==value:return value
            return valid
        if not value and empty is None:empty=value
    return empty if empty is not None else {}


def file_identity(path):
    try:
        stat=Path(path).stat()
        return [stat.st_size,stat.st_mtime_ns]
    except OSError:return None


def block_signature(request,segments,previous_token='',*,media_root=None):
    profile=request.get('profile',{})
    selected={key:value for key,value in profile.items() if key.startswith('video_') and not key.startswith('video_preview') and key not in {'video_duration','video_max_frames','video_width','video_height'}}
    if profile.get('video_variant') == 'ref2va':
        selected['project_window_frames'] = round(request['duration'] * 24)
    # Older signatures included these two profile fields as the actual render size.
    for axis in ('width', 'height'):
        if axis in request and 'video_' + axis in profile:
            selected['video_' + axis] = request[axis]
    references=copy.deepcopy(request.get('references',[]))
    conditioning = copy.deepcopy(request.get('conditioning', []))
    media=[]
    def input_media(path):
        if media_root is not None and Path(path).is_relative_to(media_root):
            # Bundled originals live under content-hash directories. Their job
            # ID and copy timestamps do not describe the generation input.
            return Path(path).relative_to(media_root).as_posix()
        if request.get('job_dir') and Path(path).parent in {Path(request['job_dir']) / sub / 'keyframes' for sub in ('Inputs','inputs')}:
            with Path(path).open('rb') as frame:
                return 'keyframe/' + hashlib.sha256(frame.read()).hexdigest()
        media.append([path,file_identity(path)])
        return path
    for index,reference in enumerate(conditioning + references):
        for field in tuple(reference):
            if field.startswith('archive'):reference.pop(field,None)
        previous=index==0 and previous_token and reference.get('kind')=='video'
        if reference.get('boundary') in {'incoming', 'outgoing'} and reference.get('path'):
            # A job, filename or attachment revision can span different movies.
            # Bind cached video, starting latent and conditioning PNGs to the bytes.
            with Path(reference['path']).open('rb') as source:
                digest = hashlib.sha256()
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    digest.update(chunk)
            reference['boundary_media_sha256'] = digest.hexdigest()
        for key in ('path','audio_path'):
            if reference.get(key):
                if previous:reference[key]='<previous-block>'
                elif reference.get('blend_clip') and key == 'path':reference[key]='<blend-clip>'
                else:reference[key]=input_media(reference[key])
    records=[]
    for segment in segments:
        records.append({key:value for key,value in segment.to_dict().items()
                        if key not in {'id','preview_path','artwork_status','render_group','prompt_detached'}})
        # Origin labels are archive metadata, not model inputs. Keep the
        # original empty fields so existing block signatures remain compatible.
        records[-1]['source_project_id']='';records[-1]['source_prompt_type']=''
        if segment.media_path:records[-1]['media_path']=input_media(segment.media_path)
    for key in ('video_model',):
        if selected.get(key):media.append([selected[key],file_identity(selected[key])])
    value=dict(request={key:value for key,value in request.items() if key not in {'profile','references','conditioning','job_dir'}},
               profile=selected,references=references,conditioning=conditioning,segments=records,media=media,previous=previous_token)
    value['video_decode'] = 'native-h3-256-64-fp16-v1'
    value['conditioning_vae'] = 'video-fp16-audio-fp32-v1'
    if media_root is not None:
        value['conditioning_artifacts'] = 'real-frames'
    if profile.get('video_variant') == 'fl2va' or (profile.get('video_variant') == 'ref2va'
            and any(ref.get('kind', 'image') == 'image' for ref in conditioning)):
        value['keyframe_encoding'] = 'pixel-lanczos-before-vae-v1'
    if profile.get('video_variant') == 'ref2va' and any(
            ref.get('kind', 'image') == 'image' or ref.get('boundary') == 'incoming' for ref in conditioning):
        value['ref2va_image_position'] = 'timed-image-anchors-v3'
    if profile.get('video_variant') == 'ref2va' and any(
            ref.get('kind', 'image') in ('image', 'video') for ref in conditioning):
        value['conditioning_geometry'] = 'ref2va-center-fit-sampler-grid-v1'
    if profile.get('video_variant') == 'fl2va' and conditioning:
        value['conditioning_geometry'] = 'native-crop-to-output-aspect'
        if any(ref.get('boundary') == 'outgoing' and ref.get('kind') == 'video' for ref in conditioning):
            value['outgoing_grid'] = 'output-temporal-phase'
    if (profile.get('video_variant') == 'ref2va'
            and any(ref.get('kind') == 'video' and ref.get('boundary') in {'incoming', 'outgoing'}
                    for ref in conditioning)):
        value['av_blend_window'] = 'shared-h3-edge-window-v3'
        if any(ref.get('blend_clip') for ref in conditioning):
            value['conditioning_artifacts'] = 'packed-blend-clip'
    def canonical(item):
        if isinstance(item,float) and item.is_integer():return int(item)
        if isinstance(item,dict):return {key:canonical(value) for key,value in item.items()}
        if isinstance(item,(list,tuple)):return [canonical(value) for value in item]
        return item
    return hashlib.sha256(json.dumps(canonical(value),sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()


def cached_render(cache,group,request,segments,render,cancel,previous_token='',*,media_root=None):
    signature=block_signature(request,segments,previous_token,media_root=media_root)
    entry=cache.get(str(group),{})
    if not isinstance(entry,dict):entry={}
    result=entry.get('result',{})
    if not isinstance(result,dict):result={}
    path=result.get('path','')
    if (not FORCE_RENDER.get() and path and Path(path).is_file() and entry.get('signature')==signature and entry.get('identity')==file_identity(path)
            and file_identity(path) is not None):
        if media_root is None:
            return {**result,'reused':True,'_cache_record':entry}
        source = Path(path).parent
        if source.name == 'Outputs':
            source = source.parent
        if (source / 'starting-latent.safetensors').is_file() and any(
                (source / folder / 'index.json').is_file() for folder in ('Conditioning','conditioning-frames')):
            return {**result,'reused':True,'_cache_record':entry}
    if cancel.is_set():raise RuntimeError('Video render cancelled.')
    result=render()
    path=Path(result['path'])
    if not path.is_file():return result  # Test executors may return symbolic output paths.
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            if cancel.is_set():raise RuntimeError('Video render cancelled.')
            digest.update(chunk)
    stored={key:value for key,value in result.items() if key not in {'reused','_cache_record'}}
    stored['render_token']=digest.hexdigest()
    entry=dict(signature=signature,identity=file_identity(path),result=stored)
    return {**stored,'reused':False,'_cache_record':entry}
