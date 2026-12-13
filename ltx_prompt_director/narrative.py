"""Plan a continuous story on the project's own group, beat and workspace boundaries."""
from __future__ import annotations

import copy
import json
import re
from uuid import uuid4

from . import ai, response_schemas as schemas
from .blend_timing import DEFAULT_SECONDS, FPS, blend_seconds
from .narrative_score import score_window
from .models import Segment
from .prompt_references import subjects
from .output_templates import layout_for, render, template_contract
from .prompt_templates import WORKSPACE_ENGINE, WORKSPACE_PROMPTS, render_workspace_prompt
from .timing_limits import sequence_limit, shot_limit


def allocate(frames, weights):
    """Divide an exact frame budget, leaving at least one frame for each beat."""
    if frames < len(weights):
        raise ValueError('The runtime is too short for the number of beats.')
    spare = frames - len(weights)
    total = sum(weights)
    used = 0
    cumulative = 0
    result = []
    for weight in weights:
        cumulative += weight
        end = round(spare * cumulative / total)
        result.append(1 + end - used)
        used = end
    return result


def plan_runtime(groups, target, template, pacing):
    """Budget the finished timeline in frames, including overlap at each new join."""
    wanted = round(target * FPS)
    current = sum(g['frames'] - g['overlap'] for g in groups)
    if not wanted and groups:
        return
    remaining = wanted - current if wanted else max(1, round(sum(row['seconds'] for row in pacing) * FPS))
    if remaining < 0:
        # Shorten editable text beats from the end, respecting both adjacent joins.
        for i in reversed(range(len(groups))):
            group = groups[i]
            if group['locked'] or group['clip']:
                continue
            floor = max(group['overlap'], groups[i+1]['overlap'] if i+1 < len(groups) else 0)
            authored = sum(s['duration'] for s in group['segments'])
            if abs(authored * FPS - group['frames']) > 1:
                continue
            for beat in reversed(group['segments']):
                if beat['kind'] != 'text':
                    continue
                take = min(-remaining, max(0, round(beat['duration'] * FPS)-1), group['frames']-floor)
                beat['duration'] -= take / FPS
                group['frames'] -= take
                remaining += take
                if remaining == 0:
                    return
        raise ValueError('The requested runtime is shorter than the retained media, joins and existing beats allow.')
    if not remaining:
        return
    # The model budgets story time at natural scene boundaries. Add incoming
    # handles on top of those contributions so the finished runtime stays exact.
    counts = allocate(remaining, [row['seconds'] for row in pacing])
    number = max((int(g['id']) for g in groups), default=-1) + 1
    cap = sequence_limit(template['definition'])
    capacity = round(cap * FPS) if cap else None
    for row, frames in zip(pacing, counts):
        while frames:
            overlap = 0
            if groups:
                available = min(groups[-1]['frames'], capacity-1) if capacity else groups[-1]['frames']
                overlap = round(FPS * blend_seconds(DEFAULT_SECONDS, available / FPS))
            # If the proposed action exceeds the model limit, divide it evenly
            # instead of leaving a one-frame tail at the next group boundary.
            usable = capacity - overlap if capacity else frames
            if usable < 1:
                raise ValueError('The workspace duration limit must allow at least one frame.')
            pieces = (frames + usable - 1) // usable
            contribution = (frames + pieces - 1) // pieces
            size = contribution + overlap
            groups.append(dict(copy.deepcopy(template), id=str(number), frames=size, extra=size,
                               overlap=overlap, segments=[], production='', locked=False, clip=False,
                               planned_action=row['action']))
            frames -= contribution
            number += 1


def plan_pacing(groups, bundle, provider, model, key, timeout, intent):
    existing = sum(g['frames'] - g['overlap'] for g in groups)
    remaining = round(bundle['runtime'] * FPS) - existing
    if groups and remaining <= 0:
        return []
    maximum = sequence_limit(bundle['template']['definition'])
    rules = ('Budget new sequence groups for this narrative. Give each a distinct action and the seconds it '
             'needs on screen. Use short durations for quick reveals and longer ones for movement, dialogue or '
             'suspense. Each duration contributes new screen time excluding incoming transition handles. '
             'Respect the project budget, existing beats, music pacing and any explicit durations. '
             'Choose the number of groups from the action. The model duration limit is a ceiling. '
             'Keep each group within the ceiling including its incoming overlap. For automatic runtime, '
             'choose a natural total for the story. Return only the groups to add.\n' + json.dumps(dict(
                 narrative=bundle['story'], intent=intent, remaining_seconds=remaining/FPS if bundle['runtime'] else None,
                 maximum_group_seconds=maximum, usual_overlap_seconds=DEFAULT_SECONDS,
                 existing_groups=[dict(seconds=g['frames']/FPS, segments=g['segments']) for g in groups],
                 score=score_window(bundle.get('score'), existing/FPS, bundle['runtime'] or float('inf'))),ensure_ascii=False))
    contract = schemas.named('narrative_pacing', schemas.record(groups=schemas.array(schemas.record(
        action=schemas.text('Action in this group.'), seconds=schemas.duration('Preferred net screen time in seconds.')))))
    rows = request(provider, model, key, timeout, rules, contract)['groups']
    if remaining > 0 and len(rows) > remaining:
        raise ValueError('The proposed sequence count exceeds the available timeline frames.')
    return rows


def request(provider, model, key, timeout, rules, contract, images=()):
    for attempt in range(2):
        try:
            raw = ai._structured_raw(list(images), provider, model, key, rules, timeout, schema=contract)
            with schemas.using(contract):
                try:
                    schemas.validate(raw)
                except ValueError as error:
                    raise ai.AIResponseFormatError(str(error)) from error
            return json.loads(raw)
        except ai.AIResponseFormatError as error:
            if attempt:
                raise
            rules += ('\nCorrect the following validation error and return the complete requested JSON. '
                      'Write substantive text for required story and prompt fields, including unchanged beats. '
                      + str(error))


def request_outline(provider, model, key, timeout, rules, outlines, images):
    contract = schemas.named('narrative_outline', schemas.record(**outlines))
    if provider not in ('gemini', 'chatgpt'):
        return request(provider, model, key, timeout, rules, contract, images)
    # Reuse one row shape at every runtime. Group IDs and per-group array
    # bounds are project data, not branches in Gemini's decoding grammar.
    limits = {gid: group['properties'].get('add', {}).get('maxItems', 0)
              for gid, group in outlines.items()}
    beat = schemas.record(name=schemas.text('Short beat name'), weight=schemas.duration('Relative beat duration'))
    row = schemas.record(id=schemas.text('Group ID from the plan'), story=schemas.text('Describe the group action, opening state and ending state even if unchanged.', empty=True),
                         add=dict(type='array', items=beat))
    compact = schemas.named('narrative_outline', schemas.record(groups=dict(type='array', items=row)))
    rules += ('\nReturn each group ID exactly once with a nonempty story, including unchanged and locked groups. For each positive limit, add between one and that many '
              'beats. For zero, return an empty add list. Limits by ID: ' + json.dumps(limits))
    result = request(provider, model, key, timeout, rules, compact, images)
    outline = {}
    for item in result['groups']:
        gid = item['id']
        if gid not in limits:
            raise ai.AIResponseFormatError(f'Unexpected narrative group {gid}')
        if gid in outline:
            raise ai.AIResponseFormatError(f'Duplicate narrative group {gid}')
        outline[gid] = dict(story=item['story'])
        if item['add'] or limits.get(gid):
            outline[gid]['add'] = item['add']
    missing = [gid for gid, row in outline.items() if not row['story'].strip()]
    if missing:
        repair_row = schemas.record(id=schemas.text('Requested group ID'), story=schemas.text('Concrete story and ending state'))
        repair = schemas.named('narrative_stories', schemas.record(groups=dict(type='array', items=repair_row)))
        repaired = request(provider, model, key, timeout,
            rules + '\nSupply only the missing stories. Required IDs: ' + json.dumps(missing)
            + '\nSurrounding plan: ' + json.dumps(outline, ensure_ascii=False), repair, images)['groups']
        if sorted(row['id'] for row in repaired) != sorted(missing):
            raise ai.AIResponseFormatError('Story repair returned different group IDs.')
        for row in repaired:
            outline[row['id']]['story'] = row['story']
    with schemas.using(contract):
        try:
            schemas.validate(json.dumps(outline))
        except ValueError as error:
            raise ai.AIResponseFormatError(str(error)) from error
    return outline


def group_brief(group):
    return {k:group[k] for k in ('id','projectType','direction','global','settings','subjects','segments',
                                  'production','frames','extra','overlap','locked','project_start_frame','project_end_frame')} | {'planned_action':group.get('planned_action', '')}


def narrative_video_stills(groups):
    """Give the planner at most three observations across the ordered video clips."""
    from .group_prompt_context import _image
    sources = [(group['id'], clip) for group in groups for clip in group.get('videos', [])]
    stills = []
    if not sources:
        return stills
    # Cover distant clips as well as the opening. For a single clip sample its
    # beginning, middle and end within the authored trim range.
    seen = set()
    for i, fraction in enumerate((0.1, 0.5, 0.9)):
        group, clip = sources[round(i * (len(sources) - 1) / 2)]
        frame = clip['start'] + round(fraction * max(0, round(clip['duration'] * FPS) - 1))
        identity = (clip['path'], tuple(clip.get('archive') or ()), frame)
        if identity in seen:
            continue
        seen.add(identity)
        candidate = dict(kind='video', path=clip['path'], time=frame/FPS, origin='narrative video sample')
        if clip.get('archive'):
            segment = Segment(clip['name'], clip['path'], '', 'video')
            segment._archive_source = clip['archive']
            candidate['segment'] = segment
        try:
            picture, _ = _image(candidate)
        except (OSError, ValueError, RuntimeError, KeyError, IndexError):
            continue
        stills.append(dict(kind='image', role='reference', image=picture,
                           name=f"Group ID {group}, {clip['name']}, source time {frame/FPS:.2f}s"))
    return stills


def write_narrative(bundle, provider, model, key, timeout, refine, intent, media_directory, checkpoint=None):
    import base64
    from io import BytesIO
    from .media import store_project_media_stream, thumbnail_for_image
    from .minimax_reference import reference_image_for_provider

    checkpoint = {} if checkpoint is None else checkpoint
    completed = checkpoint.setdefault('completed', {})
    picture = bundle.get('picture')
    images = []
    if picture and provider != 'local':
        images.append(dict(kind='image', role='start', name=picture['name'],
                           image=reference_image_for_provider(picture['image']),
                           prompt='Opening picture for story continuity and the first segment.'))
    supplied_images = bundle.get('images', [])
    references = [dict(kind='image', role='narrative reference', name=f"Image {i+1}: {ref['name']}",
                       image=reference_image_for_provider(ref['image']),
                       prompt=f'Image {i+1}: narrative visual guidance and possible timeline image.')
                  for i, ref in enumerate(supplied_images)] if provider != 'local' else []
    video_stills = narrative_video_stills(bundle['groups']) if provider == 'gemini' else []
    groups = copy.deepcopy(bundle['groups'])
    if 'pacing' not in checkpoint:
        checkpoint['pacing'] = plan_pacing(groups, bundle, provider, model, key, timeout, intent)
    plan_runtime(groups, bundle['runtime'], bundle['template'], checkpoint['pacing'])
    if not any(not group['locked'] for group in groups):
        raise ValueError('This narrative has no editable groups.')
    end_frame = 0
    for group in groups:
        group['project_start_frame'] = end_frame - group['overlap']
        end_frame = group['project_start_frame'] + group['frames']
        group['project_end_frame'] = end_frame
    score = bundle.get('score')
    score_media = []
    if score and provider == 'gemini' and score.get('audio'):
        score_media.append(dict(kind='audio', role='music score', name=score['name'], audio=score['audio']))
    outlines = {}
    for group in groups:
        fields = dict(story=schemas.text('Story beat, entrance, exit and continuity with adjacent groups.'))
        if group['extra']:
            count = shot_limit(group['definition'])
            maximum = min(group['extra'], count - len(group['segments']) if count else group['extra'])
            fields['add'] = dict(type='array', minItems=1, maxItems=maximum, items=schemas.record(
                name=schemas.text('Short descriptive beat name.'), weight=schemas.duration('Relative duration weight.')))
        outlines[group['id']] = schemas.record(**fields)
    instruction = ('Refine existing drafts to implement this intent. Retain unrelated authored details.' if refine
                   else 'Develop the supplied narrative from beginning to end across the ordered groups.')
    instruction += (
        ' Plan the ending state of each beat and carry it into the next, including across group boundaries. '
        'In each segment prompt and its corresponding production prose, describe in plain text who is present '
        'and where the action resumes. Carry forward distinctive appearance and clothing, pose or movement, '
        'held objects, and relevant setting details such as position, landmarks and lighting. Select the '
        'details needed for that shot. In Keyframes mode or when no visual reference is supplied, make the '
        'opening description self-contained so the next render can recover character and setting from text alone. '
        'Follow the supplied narrative when it calls for a change of scene, time, clothing or cast. '
        'In timeline and Keyframes prompts, explicitly describe established details outside the incoming crop. '
        'Track the current form of each changed body part, face, clothing, props and background even when '
        'temporarily out of view. When the camera returns, describe their last established appearance. '
        'For example, a torso close-up does not reverse an earlier head transformation. Never introduce a '
        'transformation unless the narrative establishes one. Include relevant continuity in the actual engine prose. '
        'Respect each supplied split as a timed beat boundary; a continuous action or camera move can cross one. '
        'Frame ranges use an exclusive end at 24 fps; incoming blends overlap the previous group. '
        'For the first beat establish the scene from the narrative and available references.')
    if score:
        instruction += (' Pace the story and the motions within each split to the score. Cue times are absolute '
                        'project seconds. Use changes in level and detected accents as guides while preserving action '
                        'and authored boundaries. Beyond the score duration follow the narrative pacing.')
    instruction += ' Narrative generation mode: ' + bundle.get('mode', 'auto') + '.'
    if picture:
        instruction += (' Ground the first beat in the opening picture. Carry its written continuity into later groups.'
                        if images else ' An opening picture is attached. You have its filename only. Do not invent visual observations.')
    outline_format = ('Write the outline as readable Markdown: a short descriptive title in bold, a blank line, '
                      'then concise bullet points for the beats in order. Use italics for a transition if helpful. '
                      'Do not wrap the Markdown in code fences or include JSON, internal IDs or prompt instructions.')
    story = json.dumps(dict(narrative=bundle['story'], previous_outline=bundle.get('outline',''), music_score=score_window(score, 0, end_frame/FPS),
                            opening_picture=picture['name'] if picture else None, refinement=intent, framesPerSecond=FPS,
                            groups=[group_brief(g) for g in groups]), ensure_ascii=False)
    # Each workspace supplies its own instructions during writing. The selected editor's
    # engine must not impose its format on the project-wide outline or another group.
    engine_token = WORKSPACE_ENGINE.set(None)
    prompts_token = WORKSPACE_PROMPTS.set({})
    try:
        outline = checkpoint.get('plan') or request_outline(provider, model, key, timeout, instruction +
            ' Plan one continuous story. Respect all source clips, fixed beats and timings. '
            'Use the labeled video observations when present to ground the relevant group plans in visible details. '
            'Allocate new named beats only where extra frames are available. Account for both neighboring groups. '+outline_format+'\n'+story,
            outlines, images + references + video_stills + score_media)
        checkpoint['plan'] = outline
        updates = []
        previous = ''
        previous_segment = ''
        continuity = ''
        outline_sections = []
        opening = None
        used_images = set()
        for index, g in enumerate(groups):
            heading = f"## Group {index+1} · {g['frames']/FPS:.2f} s"
            if g['locked']:
                outline_sections.append(heading+'\n\n'+outline[g['id']]['story'])
                previous_segment = g['segments'][-1]['prompt'] if g['segments'] else ''
                continuity += '\n' + outline[g['id']]['story']
                previous = g['production'] or ' '.join(s['prompt'] for s in g['segments'])
                continue
            if g['id'] in completed:
                update, section, previous_segment, saved_opening = completed[g['id']]
                updates.append(update)
                outline_sections.append(section)
                previous = update['production']
                continuity = update['ending_state']
                opening = saved_opening or opening
                used_images.update(value for value in update.get('narrative_image_choices', {}).values() if value != 'none')
                continue
            beats = g['segments']
            plan = outline[g['id']]
            if g['extra']:
                additions = plan['add']
                durations = allocate(g['extra'], [a['weight'] for a in additions])
                for a, frames in zip(additions, durations):
                    beats.append(dict(id=str(uuid4()), name=a['name'], kind='text', role='text', duration=frames/FPS,
                                      prompt='', image_prompt='', artwork_prompt=''))
            elapsed_seconds = 0.0
            for beat in beats:
                beat['start_frame'] = round(elapsed_seconds * FPS)
                elapsed_seconds += beat['duration']
                beat['end_frame'] = round(elapsed_seconds * FPS)
            if index == 0 and picture and beats[0]['kind'] == 'text' and not beats[0].get('has_media'):
                beat = beats[0]
                beat.update(kind='image', role='start')
                original = BytesIO(base64.b64decode(picture['image'].split(',',1)[1]))
                path = store_project_media_stream(original, media_directory, picture['name'])
                opening = dict(id=beat['id'], path=str(path), preview=thumbnail_for_image(str(path)))
                roster = subjects([Segment.from_dict(row | {'media_path':'','preview_path':''}) for row in beats],
                                  g['reference_slots'], g['subject_state'])
                for subject in roster:
                    subject.pop('source_path', None)
                    subject['prompt'] = g['subject_state'].get('subjects',{}).get(subject['id'],subject.get('prompt',''))
                g['subjects'] = roster
            definition = g['definition']
            layout = layout_for(definition)
            structured = definition.get('prompt_mode') == 'unified'
            fields = dict(segments=schemas.record(**{s['id']:schemas.text('Independent action prompt for this beat.')
                                                     for s in beats}))
            eligible = [beat for beat in beats if beat['kind'] == 'text' and not beat.get('has_media')]
            choices = ['none'] + [f'image_{i+1}' for i in range(len(supplied_images))]
            if references and eligible:
                fields['narrative_image_choices'] = schemas.record(**{
                    beat['id']: dict(type='string', enum=choices,
                        description='Choose a supplied image for this empty beat, or none if none fits.')
                    for beat in eligible})
            if bundle.get('mode') == 'reference':
                fields['music_caption'] = schemas.text('Concise instrumental score direction for this span: instrumentation, rhythm, tempo, mood and timed musical changes to support the action and supplied score.')
            fields['ending_state'] = schemas.text('Cumulative visual state at the end, including offscreen character features and setting. Carry unchanged facts forward and update changed facts.')
            fields['outline_markdown'] = schemas.text('Markdown outline of the final segment prompts in this group. '+outline_format)
            if structured:
                context = dict(layout=layout, engine=definition['engine'], segments=beats, subjects=g['subjects'])
                fields['variables'] = template_contract(context)['properties']['variables']
                fields['unified_beats'] = schemas.record(**{s['id']:schemas.text('Production prose for this beat in the Unified document.') for s in beats})
            else:
                fields['production'] = schemas.text('Complete shared production prompt in this workspace format.')
            kind = 'refine' if refine else 'generate'
            token = WORKSPACE_PROMPTS.set(definition.get('generation_prompts', {}))
            try:
                guide = render_workspace_prompt(definition['engine'], kind,
                    dict(director_intent=g['direction'], global_direction=g['global'], authoritative_intent=bundle['story'],
                         count=len(beats), ordered_plan=json.dumps(beats, ensure_ascii=False), total_duration=str(g['frames']/FPS),
                         current_prompt=g['production'], refinement_instructions=intent))
                revised = request(provider, model, key, timeout, guide+'\nCURRENT PROJECT-WIDE TASK: Use the workspace creative guidance, but this task and its JSON contract take precedence over editor-specific scope and formatting instructions.\n'+instruction+
                    '\nWrite ONLY the target group. Follow its workspace format and local references. Use the complete story plan, '
                    'the previous completed group and upcoming beats to maintain continuity. Segment prompts and Unified '
                    'sections are independently editable. Update outline_markdown to reflect the actual final segments and their order. '
                    'For each eligible empty beat, choose a supplied narrative image when it fits the story. '
                    'Place all supplied images across suitable beats when possible, without replacing existing media; '
                    'avoid reusing an image unnecessarily and select none when no image belongs in that beat. '
                    'The opening picture is separate. Image identifiers refer to the numbered visual inputs. '
                    'For templated output, fill each field with its value only. The template supplies its own '
                    'shot numbers, timing prefixes, headings and labels. Write beat prose without timestamp prefixes in both segments and unified_beats. Each group resets its local shot clock to zero. Never copy times from an earlier group. '
                    +outline_format+'\n'+json.dumps(dict(
                        narrative=bundle['story'], intent=intent, ordered_plan=outline, previous_group=previous, previous_segment_ending_prompt=previous_segment, incoming_continuity=continuity,
                        target=group_brief(g), narrative_images=[dict(id=f'image_{i+1}', name=ref['name']) for i,ref in enumerate(supplied_images)], already_placed_images=sorted(used_images), music_score=score_window(score, g['project_start_frame']/FPS, g['project_end_frame']/FPS), layout=layout), ensure_ascii=False),
                    schemas.named('narrative_group', schemas.record(**fields)), (images if index==0 else []) + references)
            finally:
                WORKSPACE_PROMPTS.reset(token)
            # The timeline and output layout own shot starts. Writers can echo
            # stale headers from adjacent groups even when only prose is requested.
            for section in ('segments', 'unified_beats'):
                for beat_id, prose in revised.get(section, {}).items():
                    revised[section][beat_id] = re.sub(
                        r'^\s*(?:(?:\[(?:Shot|Segment)\s+\d+\]\s*)|'
                        r'(?:(?:At\s+)?\d{1,3}:\d{2}(?::\d{2})?(?:[.,]\d+)?\s*[,;:–—-]?\s*))+',
                        '', prose, flags=re.I)
            assignments = {}
            selected = revised.get('narrative_image_choices', {})
            for beat in eligible:
                choice = selected.get(beat['id'], 'none')
                if choice == 'none':
                    continue
                ref = supplied_images[int(choice.removeprefix('image_')) - 1]
                original = BytesIO(base64.b64decode(ref['image'].split(',', 1)[1]))
                path = store_project_media_stream(original, media_directory, ref['name'])
                assignments[beat['id']] = dict(path=str(path), preview=thumbnail_for_image(str(path)))
                beat.update(kind='image', role='start')
                used_images.add(choice)
            revised['media_assignments'] = assignments
            if structured:
                variables = revised['variables']
                revised['production'] = render(layout, variables.get('global_prompt',''),
                    [dict(s,prompt=revised['unified_beats'][s['id']]) for s in beats],g['subjects'],variables)
            outline_sections.append(heading+'\n\n'+revised.pop('outline_markdown').strip())
            updates.append(dict(id=g['id'], beats=beats, frames=g['frames'], new_overlap=g['overlap']/FPS, **revised))
            continuity = revised['ending_state']
            previous = revised['production']
            previous_segment = revised['segments'][beats[-1]['id']]
            completed[g['id']] = (updates[-1], outline_sections[-1], previous_segment, opening)
        captions = {u['id']:u.get('music_caption','') for u in updates}
        music = [(g['project_start_frame'], g['project_end_frame'],
                  f"{g['project_start_frame']/FPS:.2f}–{g['project_end_frame']/FPS:.2f}s " +
                  (captions.get(g['id']) or outline[g['id']]['story'])) for g in groups]
        return dict(total_frames=end_frame, music=music, groups=updates, outline='# Narrative outline\n\n'+'\n\n'.join(outline_sections), opening=opening)
    finally:
        WORKSPACE_PROMPTS.reset(prompts_token)
        WORKSPACE_ENGINE.reset(engine_token)
