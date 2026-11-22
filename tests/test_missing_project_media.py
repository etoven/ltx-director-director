"""Missing source files must not prevent saving, opening, or exporting."""
import copy
import json
from pathlib import Path
import zipfile

from PIL import Image

from ltx_prompt_director.audio_tracks import AudioClip
from ltx_prompt_director.comfy_export import export_minimax_workflow
from ltx_prompt_director.models import Segment
from ltx_prompt_director.project_archive import ensure_project_reference_images, read_project, save_project_archive
from ltx_prompt_director.reference_media import import_reference


def test_orphaned_media_uses_typed_placeholders(tmp_path):
    image = Segment('Absent image.png', str(tmp_path/'ghost.png'), '', duration=.5, prompt='Hold.')
    movie = Segment('Absent movie.mp4', str(tmp_path/'ghost.mp4'), '', kind='video', duration=.5, trim_start=6)
    audio = AudioClip('Missing.wav', str(tmp_path/'ghost.wav'), 1)
    ref = {'name': 'Missing reference.png', 'path': str(tmp_path/'ref.png'), 'role': 'scene'}
    payload = dict(frames=[s.to_dict() for s in (image, movie)],
                   conditioningAudio={'clips': [audio.to_dict()]},
                   minimaxH3={'referenceImages': [ref]})
    archive = tmp_path/'recovered.LTXD'
    save_project_archive(archive, copy.deepcopy(payload), [image, movie])
    loaded = read_project(archive)
    assert [frame['duration'] for frame in loaded['frames']] == [.5, .5]
    assert loaded['frames'][1]['trim_start'] == 6
    assert loaded['frames'][0]['prompt'] == 'Hold.'
    assert Path(loaded['conditioningAudio']['clips'][0]['media_path']).is_file()
    restored = loaded['minimaxH3']['referenceImages'][0]
    assert restored['image'].startswith('data:image/png;')
    assert Path(restored['path']).is_file()
    with zipfile.ZipFile(archive) as packed:
        broken = tmp_path/'missing-members.LTXD'
        absent = {frame['archiveSource'] for frame in loaded['frames']}
        with zipfile.ZipFile(broken, 'w') as output:
            for name in packed.namelist():
                if name not in absent:
                    output.writestr(name, packed.read(name))
    recovered = read_project(broken)
    assert all(Path(frame['_recoveredMediaPath']).is_file() for frame in recovered['frames'])
    export = tmp_path/'workflow.json'
    export_minimax_workflow(export, [copy.copy(image), copy.copy(movie)], 'Hold on the scene.',
                            [restored], tmp_path/'comfy')
    graph = json.loads(export.read_text())
    loaders = [node for node in graph['nodes'] if node['type'] == 'LoadImage']
    assert len(loaders) == 2
    assert all((tmp_path/'comfy'/'input'/node['widgets_values'][0]).is_file() for node in loaders)


def test_reference_import_and_embedded_legacy_copy(tmp_path):
    original = tmp_path/'reference.png'
    Image.new('RGB', (16, 16), 'blue').save(original)
    project = tmp_path/'project'/'references'
    imported = import_reference(original, 'scene', 'Keep this note', project)
    assert Path(imported['path']).is_relative_to(project)
    assert Path(imported['path']).read_bytes() == original.read_bytes()
    legacy = {key: value for key, value in imported.items() if key != 'path'}
    ensure_project_reference_images({'minimaxH3': {'referenceImages': [legacy]}}, project)
    assert Path(legacy['path']).read_bytes() == original.read_bytes()
    assert legacy['notes'] == 'Keep this note'
