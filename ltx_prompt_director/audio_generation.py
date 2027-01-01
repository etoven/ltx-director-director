"""Audio model configuration, private setup, refinement and worker requests."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .local_generation import data_root, run_request, LOCAL_PROGRESS, LOCAL_CANCEL, resolve_video_seed

NAMES = {'dialog': 'Dialogue · IndexTTS 2.5', 'foley': 'Foley · Stable Audio 3', 'music': 'Music · MiniMax Music 3 (H3)'}
REPOSITORIES = {'dialog': 'https://github.com/index-tts/index-tts.git',
                'foley': 'https://github.com/Stability-AI/stable-audio-3.git',
                'music': 'https://github.com/Comfy-Org/ComfyUI.git'}
KEY = 'audio_generation/models_v1'


def venv_python(root):
    return str(Path(root) / ('.venv/Scripts/python.exe' if os.name == 'nt' else '.venv/bin/python'))


MUSIC_FILES = {
    'model': 'diffusion_models/minimax_music3_dit_int8_convrot.safetensors',
    'encoder': 'text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors',
    'vae': 'vae/minimax_music3_dav.safetensors',
}


def audio_overrides(config):
    values = dict(config) if isinstance(config, dict) else {}
    for key, value in list(values.items()):
        if isinstance(value, str):
            values[key] = value.strip()
    source = values.get('source')
    python = values.get('python')
    # Older settings allowed the interpreter to be pasted into both fields.
    if source and source == python and Path(source).name.lower().startswith('python'):
        values.update(source='', python='')
    return values


def resolve_audio_config(kind, config=None):
    values = audio_overrides(config)
    root = data_root() / 'audio' / kind
    root = Path(values.get('source') or root).expanduser().absolute()
    fallback = dict(python=venv_python(root), device='cuda', model='', encoder='', vae='')
    if kind == 'dialog':
        fallback['model'] = str(root / 'checkpoints')
    elif kind == 'foley':
        fallback['model'] = 'small-sfx'
    elif kind == 'music':
        fallback.update({key: str(root / 'models' / name) for key, name in MUSIC_FILES.items()})
    values.update({key: values.get(key) or value for key, value in fallback.items()})
    values['source'] = str(root)
    return values


def defaults():
    return {kind: resolve_audio_config(kind) for kind in NAMES}


def load_audio_settings(settings):
    return decode_audio_settings(settings.value(KEY, '{}'))


def read_audio_overrides(raw):
    try:
        saved = json.loads(str(raw))
    except (ValueError, TypeError):
        saved = {}
    return {kind: audio_overrides(saved.get(kind) if isinstance(saved, dict) else None) for kind in NAMES}


def decode_audio_settings(raw):
    return {kind: resolve_audio_config(kind, overrides) for kind, overrides in read_audio_overrides(raw).items()}


def validate_audio(config, kind):
    if not config.get('source') or not Path(config['source']).expanduser().is_dir():
        raise ValueError(f'Choose the engine source folder for {NAMES[kind]} in Settings → Audio models.')
    if not config.get('python') or not Path(config['python']).expanduser().is_file():
        raise ValueError(f'Prepare the engine for {NAMES[kind]} in Settings → Audio models first.')
    fields = ('model', 'encoder', 'vae') if kind == 'music' else ('model',) if kind == 'dialog' else ()
    for key in fields:
        if not config.get(key) or not Path(config[key]).expanduser().exists():
            raise ValueError('Choose the ' + key + ' for ' + NAMES[kind] + ' in Audio models.')


def _audio_setup_environment():
    env = dict(os.environ)
    for name in ('PYTHONHOME', 'PYTHONPATH', '_PYTHON_SYSCONFIGDATA_NAME',
                 '_PYTHON_SYSCONFIGDATA_PATH', 'VIRTUAL_ENV', 'UV_PROJECT_ENVIRONMENT',
                 'UV_NO_MANAGED_PYTHON'):
        env.pop(name, None)
    return env


def _python_ready(python, env, version=None):
    if not python or not Path(python).is_file():
        return False
    check = 'import sys, sysconfig; sysconfig.get_config_vars()'
    if version is not None:
        check += f'; sys.exit(sys.version_info[:2] != {version!r})'
    try:
        return subprocess.run([str(python), '-I', '-c', check], env=env,
                              capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _managed_audio_python(uv, bootstrap, env, run, status):
    env['UV_PYTHON_INSTALL_DIR'] = str(bootstrap / 'python')
    find = [uv, 'python', 'find', '--managed-python', '3.11']

    def find_python():
        result = subprocess.run(find, env=env, capture_output=True, text=True, timeout=15)
        return result.stdout.strip() if result.returncode == 0 else ''

    python = find_python()
    if _python_ready(python, env, (3, 11)):
        return python
    status('Installing or repairing the profile’s private Python 3.11…')
    run('Install audio Python 3.11', [uv, 'python', 'install', '3.11', '--no-bin', '--reinstall'])
    python = find_python()
    if not _python_ready(python, env, (3, 11)):
        raise RuntimeError(f'Audio Python 3.11 could not load its standard library in {bootstrap / "python"}.')
    return python


def setup_audio(kind, config, download=False):
    """Explicit setup buttons only. Each incompatible engine has its own venv."""
    callback = LOCAL_PROGRESS.get(); cancel = LOCAL_CANCEL.get()
    env = _audio_setup_environment()

    def run(action, args):
        if cancel is not None and cancel.is_set():
            raise InterruptedError('Audio setup cancelled.')
        try:
            result = subprocess.run(args, capture_output=True, text=True, env=env)
        except OSError as exc:
            raise RuntimeError(f'{action} failed. {exc.strerror}: {exc.filename or args[0]}') from exc
        if result.returncode:
            detail = (result.stderr or result.stdout).strip()[-2000:]
            raise RuntimeError(f'{action} failed (exit {result.returncode}).\n{detail}')

    def status(message):
        if callback:
            callback({'kind': 'progress', 'message': message})
    config = resolve_audio_config(kind, config)
    root = Path(config['source'])
    if root.exists() and not root.is_dir():
        raise ValueError(f'Engine source folder must be a directory. Choose a folder or clear the field to use the profile default.\n{root}')
    root.parent.mkdir(parents=True, exist_ok=True)
    if not download:
        if not root.exists():
            status('Downloading the audio engine source…')
            run('Download audio engine source', ['git', 'clone', '--depth', '1', REPOSITORIES[kind], str(root)])
        elif not (root / 'pyproject.toml').exists() and not (root / 'requirements.txt').exists():
            raise ValueError('Choose a valid engine source folder, or a new folder for setup.')
        bootstrap = data_root() / 'audio' / 'setup-tools'
        python = bootstrap / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        if not python.is_file():
            run('Create audio setup environment', [sys.executable, '-m', 'venv', str(bootstrap)])
        uv = python.parent / ('uv.exe' if os.name == 'nt' else 'uv')
        if not uv.is_file():
            run('Install audio setup tools', [str(python), '-m', 'pip', 'install', 'uv'])
        uv = str(uv)
        audio_python = _managed_audio_python(uv, bootstrap, env, run, status)
        private_python = venv_python(root)
        status('Installing audio engine dependencies…')
        if kind == 'music':
            if not _python_ready(private_python, env, (3, 11)):
                run('Create the music environment', [uv, 'venv', '--allow-existing', '--python',
                                                     audio_python, str(root / '.venv')])
            run('Install music dependencies', [uv, 'pip', 'install', '--python', private_python,
                '-r', str(root / 'requirements.txt'), 'soundfile', 'filelock', 'huggingface_hub'])
        else:
            run('Prepare the audio engine', [uv, 'sync', '--directory', str(root), '--python', audio_python])
            run('Install audio dependencies', [uv, 'pip', 'install', '--python', private_python, 'filelock', 'soundfile'])
        if not _python_ready(private_python, env, (3, 11)):
            raise RuntimeError(f'The private audio interpreter could not load its standard library.\n{private_python}')
        config.update(source=str(root), python=venv_python(root))
        status('Audio engine ready. Download its model files next.')
        return config
    python = str(Path(config['python']).expanduser().absolute())
    if not _python_ready(python, env):
        raise ValueError(f'Use Prepare engine for {NAMES[kind]} before downloading its models.\nExpected Python at {python}')
    status('Downloading audio model files…')
    if kind == 'music':
        targets = {}
        for key, name in MUSIC_FILES.items():
            path = Path(config[key]).expanduser().absolute()
            if path.is_dir():
                raise ValueError(f'Choose a file for the music {key}, or clear the field to use the profile default.')
            targets[name] = str(path)
            config[key] = str(path)
        code = """
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from huggingface_hub import hf_hub_download

root = Path(sys.argv[1])
for name, path in json.loads(sys.argv[2]).items():
    target = Path(path)
    if target.is_file() and target.stat().st_size:
        continue
    if target == root / name:
        hf_hub_download(repo_id='Comfy-Org/MiniMax-Music-3', filename=name, local_dir=root)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='.director-download-', dir=target.parent) as staging:
            downloaded = hf_hub_download(repo_id='Comfy-Org/MiniMax-Music-3', filename=name, local_dir=staging)
            Path(downloaded).replace(target)
"""
        try:
            run('Download music model files', [python, '-c', code, str(root / 'models'), json.dumps(targets)])
        except RuntimeError as exc:
            if "No module named 'huggingface_hub'" in str(exc):
                raise ValueError('Run Prepare engine to install the music download tools, then retry Download models.') from exc
            raise
    else:
        repo = 'IndexTeam/IndexTTS-2.5' if kind == 'dialog' else 'stabilityai/stable-audio-3-small-sfx'
        target = Path(config['model']) if kind == 'dialog' else None
        code = ('from huggingface_hub import snapshot_download; snapshot_download(repo_id=' + repr(repo)
                + (', local_dir=' + repr(str(target)) if target else '') + ')')
        if kind == 'foley':
            env['HF_HOME'] = str(root / '.cache/huggingface')
        run('Download audio models', [python, '-c', code])
    return config


def refine_audio_prompt(kind, prompt, lyrics, credentials, timeout):
    from .ai import _structured_raw
    from . import response_schemas as schemas
    provider, model, key = credentials
    if kind == 'music':
        from .music_caption import rewrite
        return rewrite(prompt, lyrics, credentials, timeout)
    elif kind == 'dialog':
        rules = ('Prepare the following spoken script for IndexTTS 2.5. Preserve every spoken word, meaning and language. '
                 'Improve punctuation and pronunciation clarity only. Return only the spoken script, without directions or headings.\n' + prompt)
    else:
        rules = ('Rewrite this Foley request as a concrete Stable Audio 3 sound-effects description. Preserve every requested '
                 'sound, timing, texture, environment and exclusion. Do not add music or speech unless explicitly requested. '
                 'Return only the audio description.\n' + prompt)
    raw = _structured_raw([], provider, model, key, rules, timeout, schema=schemas.PROMPT)
    return json.loads(raw)['prompt']


def generate_audio(request, credentials=None):
    request = copy.deepcopy(request)
    from .network_render import REMOTE_TARGET
    config = request.pop('audio_config')
    if not REMOTE_TARGET.get():
        validate_audio(config, request['audio_kind'])
        request['audio_config'] = config
    if request.pop('refine', False):
        if not credentials:
            raise ValueError('Choose a writing model before enabling AI refinement.')
        callback = LOCAL_PROGRESS.get()
        if callback:
            callback({'kind': 'progress', 'message': 'Refining the audio prompt…'})
        request['prompt'] = refine_audio_prompt(request['audio_kind'], request['prompt'], request.get('lyrics', ''),
                                                 credentials, request.get('timeout', 400))
    request['kind'] = 'audio'
    request['seed'] = resolve_video_seed(request.get('seed', -1))
    if not REMOTE_TARGET.get():
        request['profile'] = dict(python=config['python'], device=config.get('device', 'cuda'))
    result = run_request(request)
    result['sampling'] = {key: request.get(key) for key in ('prompt', 'lyrics', 'duration', 'seed')}
    return result


def music_api_graph(request):
    config = request['audio_config']
    seed = resolve_video_seed(request.get('seed', -1))
    node = lambda kind, **inputs: dict(class_type=kind, inputs=inputs)
    return {
        '1': node('UNETLoader', unet_name=Path(config['model']).name, weight_dtype='default'),
        '2': node('CLIPLoader', clip_name=Path(config['encoder']).name, type='minimax', device='default'),
        '3': node('VAELoader', vae_name=Path(config['vae']).name),
        '4': node('MiniMaxMusic3TextEncode', clip=['2', 0], caption=request['prompt'], lyrics=request.get('lyrics', ''),
                  seed=seed, max_duration=request['duration'], cfg_scale=1.7, top_k=50),
        '5': node('ConditioningZeroOut', conditioning=['4', 0]),
        '6': node('EmptyMiniMaxMusic3LatentAudio', seconds=['4', 1], batch_size=1),
        '7': node('KSampler', model=['1', 0], seed=seed, steps=request.get('steps', 30), cfg=1.7,
                  sampler_name='euler', scheduler='simple', positive=['4', 0], negative=['5', 0], latent_image=['6', 0], denoise=1),
        '8': node('VAEDecodeAudioTiled', samples=['7', 0], vae=['3', 0], tile_size=1536, overlap=64),
        '9': node('SaveAudio', audio=['8', 0], filename_prefix='audio/director-music'),
    }


def music_workflow(request, project_name='Untitled'):
    """Fill Comfy's official editable Music 3 graph, including its subgraph."""
    from importlib.resources import files
    graph = json.loads(files('ltx_prompt_director').joinpath('assets/minimax-music-comfy-workflow.json').read_text(encoding='utf-8'))
    config = request['audio_config']; seed = resolve_video_seed(request.get('seed', -1))
    for node in graph['nodes']:
        if node['id'] == 37:
            node['widgets_values'] = [request['prompt'], request.get('lyrics', ''), request['duration'], seed,
                Path(config['model']).name, Path(config['encoder']).name, Path(config['vae']).name, True]
        elif node['id'] == 35:
            from .media import safe_media_filename
            node['widgets_values'] = ['audio/' + safe_media_filename(project_name + '-music', 'director-music'), 'flac']
    for group in graph.get('definitions', {}).get('subgraphs', []):
        for node in group.get('nodes', []):
            kind = node['type']
            if kind in ('UNETLoader', 'CLIPLoader', 'VAELoader'):
                node['widgets_values'][0] = Path(config[{'UNETLoader': 'model', 'CLIPLoader': 'encoder', 'VAELoader': 'vae'}[kind]]).name
            elif kind == 'MiniMaxMusic3TextEncode':
                node['widgets_values'] = [request['prompt'], request.get('lyrics', ''), seed, 'fixed', request['duration'], 1.7, 50]
            elif kind == 'SeedNode':
                node['widgets_values'] = [seed, 'fixed']
            elif kind == 'EmptyMiniMaxMusic3LatentAudio':
                node['widgets_values'] = [request['duration'], 1]
    return graph
