"""Independent production contexts loaded into the existing shared editors."""
import copy
import hashlib
import json
from pathlib import Path

REFERENCE_REVIEW_NOTE = ('After the initial render, check this sequence for lost visual context. '
                         'If subjects or details drift, generate references in Full mode.')


def reference_review_applies(owner, group):
    context = owner.render_group_options.get(str(group), {}).get('context', {})
    return context.get('workspaceDefinition', {}).get('engine', owner.workspace_engine).startswith('minimax')


CONTEXT_KEYS=('projectType','workspaceDefinition','globalPrompt','directorIntent','directionOptions','magicBuild','minimaxH3','output')

def normalize_context(context):
    from .minimax_reference import reference_slots
    context=copy.deepcopy(context)
    production=context.get('minimaxH3',{})
    production['referenceImages']=reference_slots(production.get('referenceImages',[]))
    for reference in production['referenceImages']:
        if reference:
            reference.pop('archiveMedia',None);reference.pop('archiveAudio',None)
    context['minimaxH3']=production
    return context

def context_from_payload(payload):
    return normalize_context({key:copy.deepcopy(payload[key]) for key in CONTEXT_KEYS if key in payload})

def group_context(payload,group):
    context = normalize_context(payload.get('renderGroupOptions',{}).get(str(group),{}).get('context') or context_from_payload(payload))
    if 'output' in payload:
        context['output'] = copy.deepcopy(payload['output'])
    return context

def input_stamp(segments,context):
    """Lightweight authored-input provenance; excludes selection and UI state."""
    from .render_cache import file_identity
    context=normalize_context(context)
    records=[]
    for segment in segments:
        record={key:value for key,value in segment.to_dict().items() if key not in {'id','preview_path','render_group','artwork_status','source_project_id','source_prompt_type'}}
        if segment.media_path:record['mediaIdentity']=getattr(segment,'_media_digest','') or file_identity(segment.media_path)
        records.append(record)
    # Draft cache metadata and blend/selection changes are not generation inputs.
    production=context.get('minimaxH3',{})
    references=copy.deepcopy(production.get('referenceImages',[]))
    for reference in references:
        if reference:
            for field in ('path','audio_path'):
                if reference.get(field):reference[field+'Identity']=file_identity(reference[field])
    value=dict(segments=records,projectType=context.get('projectType'),workspaceDefinition=context.get('workspaceDefinition'),
               globalPrompt=context.get('globalPrompt'),prompt=production.get('prompt'),mode=production.get('mode'),
               references=references,output=context.get('output'),
               duration=context.get('directionOptions',{}).get('requestedLength'))
    return hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest()


def production_prompt(context):
    mode=context.get('workspaceDefinition',{}).get('prompt_mode')
    unified=mode in {'unified','prompt_only'} or mode is None and str(context.get('projectType','')).startswith('minimax')
    return context.get('minimaxH3',{}).get('prompt','') if unified else context.get('globalPrompt','')


def queued_timeline_inputs(timeline, group, request, predecessors):
    """Resolve current media and joins for one job's original timeline group."""
    from types import SimpleNamespace
    from .blend_conditioning import accepts_incoming_tail, outgoing_spec, stored_group_clip, incoming_clip_duration
    from .blend_timing import FPS, group_transition
    from .models import Segment

    segments = timeline['segments']
    if timeline.get('shotSequenceMode'):
        authoring = (timeline.get('groupedSequence') or {}).get('authoring', [])
        if authoring:
            segments = []
            for record in authoring:
                segment = Segment.from_dict(record)
                if record.get('archiveOriginal'):
                    segment._archive_source = tuple(record['archiveOriginal'])
                segments.append(segment)
    groups = {}
    for segment in segments:
        groups.setdefault(segment.render_group, []).append(segment)
    if group not in groups:
        raise ValueError('The queued render group is no longer on the project timeline.')
    order = list(groups)
    options = timeline.get('renderGroupOptions') or {}

    def length(key):
        settings = options.get(str(key), {})
        authored = sum(segment.duration for segment in groups[key])
        # The timeline already includes both edges of a blend. A stored
        # requestedLength can survive deletion of an entire segment.
        engine = settings.get('context', {}).get('workspaceDefinition', {}).get('engine')
        reference = variant == 'ref2va' if key == group or not engine else engine == 'minimax_references'
        if authored and (reference or settings.get('timelineLengthEdited')):
            return round(authored * FPS) / FPS
        return round(float(settings.get('requestedLength') or authored or request['duration']) * FPS) / FPS

    def transition(key):
        previous = order[order.index(key) - 1]
        return group_transition(options.get(str(key), {}), options.get(str(previous), {}),
                                previous, min(length(previous), length(key)))

    items = groups[group]
    variant = request['profile']['video_variant']
    owner = SimpleNamespace(shot_sequence_settings=timeline.get('shotSequence', {}), render_groups=lambda: groups, render_group_options=options,
                            render_group_duration=length, extension_transition=transition)
    outgoing = outgoing_spec(owner, group, items, variant)
    incoming = None
    position = order.index(group)
    if variant == 'ref2va':
        from .audio_tracks import group_audio_conditions
        # Audio strips live on the assembled clock, where joins count once.
        first = sum(round(length(key) * FPS) - round(transition(following)['overlap'] * FPS)
                    for key, following in zip(order[:position], order[1:]))
        request['_track_audio'] = group_audio_conditions(timeline.get('conditioningAudio', {}), first, round(length(group) * FPS))
    if position and accepts_incoming_tail(items):
        join = transition(group)
        if join['overlap']:
            previous = order[position - 1]
            clip = stored_group_clip(options, previous)
            revision = options.get(str(previous), {}).get('attachmentRevision', 0)
            # An explicit parent identifies the exact take the queue just rendered.
            # Its enqueue-time attachment revision can predate a timeline edit.
            parents = [path for key, path, _, dependency in predecessors
                       if str(key) == str(previous) and dependency]
            for path in parents:
                if not path or not Path(path).is_file():
                    raise FileNotFoundError('The queued predecessor movie is unavailable.')
            path = parents[0] if parents else ''
            if not path and not clip:
                path = next((path for key, path, saved_revision, _ in predecessors
                             if str(key) == str(previous) and saved_revision == revision
                             and path and Path(path).is_file()), '')
            if path:
                incoming = dict(path=path, duration=length(previous) if variant == 'ref2va' else None, trim_start=0,
                                overlap=join['overlap'], side=join['side'])
            elif clip:
                incoming = dict(path=clip['path'], duration=incoming_clip_duration(clip, length(previous), variant),
                                trim_start=clip.get('trim_start') or 0, overlap=join['overlap'], side=join['side'])
    if incoming:
        from .blend_conditioning import group_crop
        if crop := group_crop(owner, previous):
            incoming['video_crop'] = crop
    return items, length(group), incoming, outgoing, options.get(str(group), {}).get('attachmentRevision', 0)
