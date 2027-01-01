"""A single selected draft and read-only continuity for segment editing."""
from difflib import SequenceMatcher
from importlib.resources import files
import json
from string import Template

from .group_prompt_context import GROUP_PROMPT_CONTEXT
from .prompt_templates import WORKSPACE_PROMPTS, stock_prompt


# Planning allowances, not provider limits. Charge UTF-8 bytes for text.
WORKING_WINDOW = 32768
REPLY_RESERVE = 8192
IMAGE_ALLOWANCE = 2048
OVERHEAD = 1024


def workspace_edits(engine, index, duration):
    """Keep authored changes without importing factory document instructions."""
    settings = WORKSPACE_PROMPTS.get() or {}
    source = settings.get('refine', '')
    if settings.get('_skip_baseline'):
        return ''
    candidates = [stock_prompt(engine, 'refine')]
    if engine in ('minimax_frames', 'minimax_references'):
        suffix = 'base' if engine == 'minimax_frames' else 'reference'
        path = files('ltx_prompt_director').joinpath(f'workspace_templates/minimax_official_skill_{suffix}.json')
        candidates.append(json.loads(path.read_text(encoding='utf8'))['generation_prompts']['refine'])
    if not source or source in candidates:
        if engine == 'minimax_references':
            return 'Keep subject and media labels stable. Preserve speaker tags, original-language dialogue and synchronized sound cues.'
        if engine == 'minimax_frames':
            return 'Describe concrete movement between visual anchors. Preserve frame roles, subject identity and synchronized sound cues.'
        return 'Keep the scene, subject identity, camera direction and sound cues consistent with the surrounding action.'
    lines = source.splitlines()
    match = max((SequenceMatcher(None, base.splitlines(), lines, autojunk=False)
                 for base in candidates), key=lambda m: m.ratio())
    custom = '\n'.join(line for op, _, _, i, j in match.get_opcodes()
                       if op in ('insert', 'replace') for line in lines[i:j]).strip()
    # Refer to snapshot fields instead of substituting the whole draft again.
    return Template(custom).safe_substitute(
        selected_segment=index + 1, current_prompt='[draft below]', ordered_plan='[continuity below]',
        director_intent='[edit request]', refinement_instructions='[edit request]',
        global_direction='[edit request]', asset_map='[attached media]', total_duration=f'{duration:.2f}',
        duration_instruction='[timing above]')


def snapshot(segments, index, intent, requested_total, inputs, engine):
    selected = segments[index]
    timing = next(item['motion_context'] for item in inputs if item.get('selected'))
    records = GROUP_PROMPT_CONTEXT.get() or []
    group = next((r for r in records if r['group'] == selected.render_group), None)
    scope = f'Segment {index+1} of {len(segments)}'
    if group:
        scope += f" · Group {group['group_number']}"
    lines = ['CONTEXT SNAPSHOT', f'{scope} · {selected.kind} · {timing["interval_start"]:.3f}–{timing["interval_end"]:.3f}s · {selected.duration:.2f}s',
             'Refine this segment only. Keep the existing action, detail, dialogue, tags and Markdown unless the edit changes them.',
             'Timing — use a positive duration in seconds to two decimals. Leave all other durations unchanged.']
    if requested_total > 0:
        lines.append(f'Sequence length preference — {requested_total:.2f}s, flexible.')
    if group and selected.kind == 'text':
        if selected.id == group['first_text_id']:
            lines.append('Open with the exact incoming state if supplied.')
        if selected.id == group['last_text_id']:
            lines.append('Lead into the exact outgoing state if supplied.')
    active = (WORKSPACE_PROMPTS.get() or {}).get('_active', '').strip()
    if active:
        lines.extend(['', 'ACTIVE SYSTEM INSTRUCTIONS', active])
    if intent.strip():
        lines.extend(['', 'EDIT REQUEST', intent.strip()])
    custom = workspace_edits(engine, index, sum(s.duration for s in segments))
    if custom:
        lines.extend(['', 'WORKSPACE GUIDANCE FOR THIS EDIT', custom])
    lines.extend(['', 'DRAFT TO REFINE', selected.prompt,
                  '', 'Apply inline /refine directives and remove them from the result. Return only the selected action prose in the supplied schema. Omit shot labels, timestamps and document headings.'])
    # Optional context shares a conservative working budget. Keep the full
    # draft and user instructions even if they exceed the planning target.
    from .response_schemas import SEGMENT
    required = len(('\n'.join(lines) + json.dumps(SEGMENT)).encode())
    pictures = sum(bool(x.get('image')) for x in inputs) + (2 if group else 0)
    remaining = max(0, WORKING_WINDOW - REPLY_RESERVE - required - pictures * IMAGE_ALLOWANCE - OVERHEAD)
    neighbors = []
    for item in inputs:
        if 'timeline_index' not in item:
            continue
        item['_segment_edit'] = True
        n = item['timeline_index']
        if n != index and item.get('prompt', '').strip():
            neighbors.append((n, item['prompt'].strip()))
        anchor = item['motion_context']['current_visual']
        if anchor:
            when = (f"{anchor['role']} frame at {anchor['anchor_time']:.3f}s" if 'anchor_time' in anchor
                    else f"video still, interval {anchor['start_time']:.3f}–{anchor['end_time']:.3f}s")
            item['name'] = f'Segment {n+1} · {when}'
    if neighbors:
        lines.extend(['', 'READ-ONLY CONTINUITY'])
        allowance = min(2400, remaining // len(neighbors))
        for n, prompt in neighbors:
            if allowance < 128:
                lines.append('Neighbor text omitted for space.')
                break
            lines.append(f"Segment {n+1} · {'before' if n < index else 'after'} — " +
                         excerpt(prompt, allowance, tail=n < index))
    lines.append('Respect frame timing. Approach end frames and continue from start frames. Preserve intervening action without inventing cuts.')
    return '\n'.join(lines)


def excerpt(text, limit, *, tail=False):
    data = text.encode()
    if len(data) <= limit:
        return text
    if tail:
        return '…' + data[-limit:].decode(errors='ignore')
    return data[:limit].decode(errors='ignore') + '…'


def compact_media(inputs, records, rules, provider):
    """Keep media roles, distances and any intervening actions missing from the snapshot."""
    known = {x.get('segment_id') for x in inputs if x.get('_segment_edit')}
    media = []
    for item in inputs:
        if item.get('_segment_edit'):
            if item.get('image') and provider != 'local':
                media.append(dict(name=item['name'], role=item['role'], kind=item['kind'],
                                  image=item['image'], reference_mode_input=True, segment_caption=item['name']))
        elif item.get('group_start_anchor') or item.get('group_end_anchor'):
            relationship = next(iter(item['segment_relationships']), None)
            caption = item['name'] + ' · ' + item['context_label']
            if relationship:
                caption += ' · ' + relationship['relationship']
                intervening = relationship['intervening_segments']
                for beat in (intervening[-2:] if item.get('group_start_anchor') else intervening[:2]):
                    if beat['id'] not in known and beat['prompt'].strip():
                        caption += f"\nGroup {beat['group_number']}, beat {beat['segment_number']} — {excerpt(beat['prompt'], 360, tail=item.get('group_start_anchor'))}"
                        known.add(beat['id'])
            media.append({**item, 'segment_caption': caption})
        else:
            media.append(item)
    for record in records:
        if not any(x.get('group_start_anchor') for x in inputs):
            first = record['ordered_segments'][0]
            if first['id'] not in known and record['first_group_prompt']:
                rules += '\nOpening context — ' + excerpt(record['first_group_prompt'], 480)
    if provider == 'local':
        rules += '\nUse only written evidence. No media is visible.'
    return media, rules


def check_large_gemini_request(parts, model, key, timeout):
    """Use the provider's count for unusually large multimodal edits only."""
    import requests
    from . import gemini_transport
    from .ai_stream import send_stream
    estimate = sum(len(part['text'].encode()) if 'text' in part else IMAGE_ALLOWANCE for part in parts)
    if estimate <= WORKING_WINDOW - REPLY_RESERVE - OVERHEAD:
        return
    url = gemini_transport.model_url(model)
    headers = {'x-goog-api-key': key}
    try:
        info = requests.get(url, headers=headers, timeout=min(10, timeout))
        info.raise_for_status()
        window = int(info.json()['inputTokenLimit'])
        if estimate + REPLY_RESERVE + OVERHEAD < window:
            return
        count = gemini_transport.post(url + ':countTokens', headers=headers,
            json={'contents': [{'role': 'user', 'parts': parts}]}, timeout=timeout)
        count.raise_for_status()
        used = int(count.json()['totalTokens'])
    except (requests.RequestException, KeyError, TypeError, ValueError):
        send_stream('status', 'Token estimate only · model limit unavailable')
        return
    if used + REPLY_RESERVE + OVERHEAD > window:
        raise ValueError(f'Segment edit uses {used} of {window} input tokens. Shorten the draft or active instructions, or choose a larger writing model.')
