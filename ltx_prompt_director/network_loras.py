"""Exchange image editor tiles and resolve adapter IDs only on the render host."""
import base64
import hashlib
from pathlib import Path

from .local_lora import normalize_loras


def family(profile):
    if profile.get('image_variant') == 'h3_image':
        return 'h3_image'
    return 'pony' if profile.get('image_variant') == 'pony' else 'image'


def catalog(profile):
    kind = family(profile)
    for row in normalize_loras(profile.get(kind + '_loras', [])):
        path = Path(row['path'])
        if path.suffix.lower() == '.safetensors':
            ident = hashlib.sha256((kind + ':' + str(path)).encode()).hexdigest()
            yield ident, row


def select_variant(profile, variant):
    from .local_generation import flux_edit_variant
    if variant not in ('pony', 'h3_image', flux_edit_variant(profile)):
        raise ValueError('The host Flux model changed. Refresh the host and reopen the editor.')
    return dict(profile, image_variant=variant)


def send_tiles(connection, profile, requested=None):
    from PySide6.QtCore import QBuffer, QIODevice
    from .network_render import json_message
    from .lora_catalog import adapter_metadata, compatible
    if requested is not None:
        profile = select_variant(profile, requested)
    variant = profile.get('image_variant', '4b')
    json_message(connection, dict(variant=variant))
    for ident, row in catalog(profile):
        if not Path(row['path']).is_file():
            continue
        info = adapter_metadata(row['path'])
        if info['base_model'] and not compatible(info['base_model'], family(profile), variant):
            continue
        image = info.pop('thumbnail')
        info.pop('path')
        if image is not None:
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            if image.save(buf, 'JPEG', 86):
                info['jpeg'] = base64.b64encode(bytes(buf.data())).decode('ascii')
        json_message(connection, dict(info=info, id=ident, enabled=row['enabled'],
                                      weight=row['weight'], trigger=row['trigger']))
    json_message(connection, dict(done=True))


def fetch_tiles(target, variant):
    from PySide6.QtGui import QImage
    from websockets.sync.client import connect
    from .network_render import json_message, receive_json
    rows, metadata = {}, {}
    if target.get("manual_endpoint") or not target.get("token"):
        from .network_render import resolve_saved_target
        target = resolve_saved_target(target)
    with connect(target['url'], open_timeout=6, close_timeout=1, proxy=None) as connection:
        json_message(connection, dict(type='image_loras', token=target['token'], variant=variant))
        if receive_json(connection, 12).get('variant') != variant:
            raise ValueError('Refresh the render host and reopen the editor. Check that both apps are updated.')
        while True:
            item = receive_json(connection, 15)
            if item.get('done'):
                return rows, metadata
            info = item['info']
            key = '/@director-host/' + item['id'] + '/' + Path(info['name']).name + '.safetensors'
            rows[key] = dict(path=key, enabled=item['enabled'], weight=item['weight'],
                             trigger=item['trigger'] or info['triggers'])
            if 'jpeg' in info:
                info['thumbnail'] = QImage.fromData(base64.b64decode(info.pop('jpeg')), 'JPEG')
            metadata[key] = info


def edit_controls(request, controls):
    if request.get('kind') != 'image' or request.get('operation') not in ('image_edit', 'image_generation'):
        return
    profile = request['profile']
    rows = normalize_loras(profile.get(family(profile) + '_loras', []))
    controls['edit_adapters'] = [
        dict(id=Path(r['path']).parent.name, name=Path(r['path']).name,
             weight=r['weight'], trigger=r['trigger'])
        for r in rows if r['enabled'] and r['weight'] > 0]
    controls['edit_variant'] = profile.get('image_variant', '4b')
    for key in ('pony_strength', 'pony_inpaint_strength'):
        if key in profile:
            controls[key] = profile[key]


def apply_edit(profile, controls):
    if 'edit_adapters' not in controls:
        return
    profile.update(select_variant(profile, controls['edit_variant']))
    available = dict(catalog(profile))
    rows = []
    for choice in controls['edit_adapters']:
        row = available.get(choice['id'])
        if not row:
            # Older local edits may only have a filename. Never accept a client path.
            matches = [r for r in available.values() if Path(r['path']).name == choice['name']]
            if len(matches) != 1:
                raise ValueError('Selected LoRA unavailable or ambiguous on host. Reopen the image editor.')
            row = matches[0]
        rows.append(dict(row, enabled=True, weight=choice['weight'], trigger=choice['trigger']))
    profile[family(profile) + '_loras'] = normalize_loras(rows)
    for key in ('pony_strength', 'pony_inpaint_strength'):
        if key in controls:
            profile[key] = max(0., min(1., float(controls[key])))
