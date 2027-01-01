"""Unified definitions share the media inventory used by provider requests."""
import copy
import json
import re
from .minimax_reference import reference_inventory


def label_key(value):
    return re.sub(r'[^a-z0-9]', '', value.lower()).replace('picture', 'image')


def subjects(segments, references, state):
    custom = copy.deepcopy(state.get('custom_subjects', []))
    legacy = {label_key(item['name']): item for item in custom if item['id'].startswith('subject:legacy:')}
    bound = set(); records = []
    for item in reference_inventory(segments, references):
        if not item.get('label'):continue
        slot = item.get('reference_slot')
        source = references[slot] if slot is not None else segments[item['timeline_index']]
        key = f'reference:{slot}' if slot is not None else 'subject:timeline:' + source.id
        labels = [item['label']] + ([item['audio_label']] if item.get('audio_label') else [])
        for label in labels:
            saved = legacy.get(label_key(label))
            record = dict(saved) if saved else dict(id=key if label == item['label'] else key+':audio',
                name=label, role=item['role'], prompt=source.get('description' if label == item['label'] else 'audio_description') or source.get('notes', '')
                if isinstance(source, dict) else source.image_prompt)
            if saved:bound.add(saved['id'])
            record.update(reference_slot=slot, timeline_id=source.id if slot is None else None,
                          media_kind='audio' if label.startswith('Audio') else item['kind'], label=label,
                          notes=source.get('notes', '') if isinstance(source, dict) else source.prompt,
                          source_name=source.get('name', '') if isinstance(source, dict) else source.name,
                          source_path=source.get('path', '') if isinstance(source, dict) else source.media_path)
            if record['id'] not in state.get('excluded_subjects', []):records.append(record)
    records.extend(item for item in custom if item['id'] not in bound and item['id'] not in state.get('excluded_subjects', []))
    order = {key: index for index, key in enumerate(state.get('subject_order', []))}
    return sorted(records, key=lambda item: order.get(item['id'], len(order)))


DEFAULT_DEFINITIONS = (
    'Write a concise definition for each requested reference using its role and notes. '
    'Separate picture, video and audio evidence. Do not invent details or claim to hear unavailable audio.')
DEFAULT_REASSESSMENT = (
    'Update only wording affected by changed references. Resolve renumbered labels by source identity. '
    'Keep Global, Unified and timeline drafts independent. Preserve action, timing, dialogue and unrelated wording. '
    'Use <Subject N>, <Picture N>, <Audio N> and <Video N> for reference tags and (S1) for voices.')


def generate_definitions(segments, references, selected, provider, model, key, timeout, instructions=''):
    from . import ai, response_schemas as schemas
    # Media preparation and provider requests run entirely in the AI worker.
    selected_labels = {item['label'] for item in selected if item.get('label')}
    inputs = []
    for record in reference_inventory(segments, references):
        if record.get('label') in selected_labels:
            if 'reference_slot' in record:
                source = references[record['reference_slot']]
                if source.get('kind') == 'audio' and not source.get('audio_path'):
                    source = dict(source, audio_path=source.get('path'))
                inputs.append(ai._mixed_reference_input(record, source, provider))
            else:
                media = ai._minimax_h3_inputs([segments[record['timeline_index']]], provider)[0]
                if record['kind'] == 'video':media['video_number'] = int(record['label'].removeprefix('Video'))
                inputs.append({**media, **record, 'reference_mode_input': True})
        if record.get('audio_label') in selected_labels and not (
                provider == 'gemini' and record.get('label') in selected_labels and record['kind'] == 'video'):
            audio = dict(record, kind='audio', label=record['audio_label'])
            inputs.append(ai._mixed_reference_input(audio, references[record['reference_slot']], provider))
    schema = schemas.named('reference_definitions', schemas.record(definitions=schemas.array(
        schemas.record(id=schemas.text('Exact requested definition ID'), prompt=schemas.text('Reference definition only')), len(selected))))
    # Provider headers otherwise repeat the entire timeline prompt for each asset.
    media_fields = {'image', 'video', 'audio', 'video_frames', 'video_number', 'reference_mode_input',
                    'role', 'name', 'kind', 'label', 'audio_label', 'video_analysis_mode', 'audio_analysis_mode'}
    inputs = [{k: v for k, v in item.items() if k in media_fields} for item in inputs]
    requested = [{k: item[k] for k in ('id', 'label', 'role', 'notes') if item.get(k)} for item in selected]
    rules = ((instructions.strip() or DEFAULT_DEFINITIONS) +
             '\nReturn one definition per ID. Do not write a scene or a production prompt.\n' +
             json.dumps(requested, ensure_ascii=False, separators=(',', ':')))
    raw = ai._structured_raw(inputs, provider, model, key, rules, timeout, schema=schema)
    with schemas.using(schema):schemas.validate(raw)
    result = json.loads(raw)['definitions']
    if len({row['id'] for row in result}) != len(selected) or {row['id'] for row in result} != {row['id'] for row in selected}:
        raise ai.AIResponseFormatError('Reference definitions did not preserve the requested IDs.')
    return {row['id']: row['prompt'] for row in result}


def reference_roster(records):
    return [{key: item[key] for key in ('id', 'label', 'name', 'media_kind', 'role', 'notes', 'prompt', 'source_name', 'source_path') if key in item}
            for item in records]



def _reference_context(roster, changes):
    # One original and one current record per identity. Never send local paths or edit history.
    original = {}
    for change in changes:
        for item in change.get('before', []):
            original.setdefault(item['id'], item)
    current = {item['id']: item for item in roster}

    def summary(item):
        return {k: item[k] for k in ('label', 'role', 'source_name', 'prompt') if item.get(k)}

    records = []
    for ident in dict.fromkeys([*current, *original]):
        row = {'id': ident}
        if ident in current:
            row['now'] = summary(current[ident])
        if ident in original:
            previous = summary(original[ident])
            if previous != row.get('now'):
                row['was'] = previous
        records.append(row)
    return records


def reassess_references(document, roster, changes, provider, model, key, timeout,
                        instructions='', cancel=None):
    """Send each distinct passage once and request only changed fields."""
    from . import ai, response_schemas as schemas
    schema = schemas.named('reference_reassessment', schemas.record(
        edits=dict(type='array', items=schemas.record(
            id=schemas.text('Exact editable field ID'),
            text=schemas.text('Complete replacement text', empty=True)))))
    context = _reference_context(roster, changes)
    passages = {}
    for name, text in document.items():
        passages.setdefault(text, []).append(name)
    # Keep input and output headroom. Never cut a field or commit a partial response.
    batches = []
    batch = []
    size = 0
    for text, ids in passages.items():
        row = json.dumps(dict(ids=ids, text=text), ensure_ascii=False, separators=(',', ':'))
        if batch and size + len(row) > 12000:
            batches.append(batch)
            batch, size = [], 0
        batch.append((ids, row))
        size += len(row)
    if batch:
        batches.append(batch)
    updates = {}
    for batch in batches:
        if cancel is not None and cancel.is_set():
            return {}
        allowed = {ident for ids, _ in batch for ident in ids}
        inventory = copy.deepcopy(context)
        for row in inventory:
            if row['id'] in allowed:
                for version in ('now', 'was'):
                    item = row.get(version, {})
                    if item.get('prompt') and item['prompt'] == document[row['id']]:
                        item.pop('prompt')
                        item['definition_field'] = row['id']
        rules = ((instructions.strip() or DEFAULT_REASSESSMENT) +
                 '\nReferences (was = prior source, now = current source): ' +
                 json.dumps(inventory, ensure_ascii=False, separators=(',', ':')) +
                 '\nEach passage lists independent field IDs with identical starting text. '
                 'Return one edit per changed ID. Omit unchanged IDs. Return an empty edits array if unchanged.\n' +
                 '\n'.join(row for _, row in batch))
        raw = ai._structured_raw([], provider, model, key, rules, timeout, schema=schema)
        for edit in json.loads(raw)['edits']:
            if edit['id'] not in allowed or edit['id'] in updates:
                raise ai.AIResponseFormatError('Unknown or duplicate reference edit. The draft was kept.')
            updates[edit['id']] = edit['text']
    return updates


def review_changed_references(segments, references, subjects, pending, document, changes,
                              instructions, provider, model, key, timeout, cancel):
    """One explicit review, with media only for changed assets and text-only reconciliation."""
    selected = [item for item in subjects if item['id'] in pending]
    definitions = {}
    for start in range(0, len(selected), 4):
        if cancel.is_set():
            return {}
        definitions.update(generate_definitions(segments, references, selected[start:start+4],
                           provider, model, key, timeout, instructions.get('reference_definitions', '')))
    roster = reference_roster([dict(item, prompt=definitions.get(item['id'], item['prompt']))
                               for item in subjects])
    return reassess_references(document, roster, changes, provider, model, key, timeout,
                               instructions.get('reference_reassessment', ''), cancel)
