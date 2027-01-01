"""Local model profiles and a cancellable JSON-lines worker transport.

Heavy ML libraries are imported only in the separate inference interpreter.
"""
from __future__ import annotations
from contextvars import ContextVar
from pathlib import Path
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from uuid import uuid4

PROFILE_KEY = 'local_generation/profile_v1'
LOCAL_PROGRESS = ContextVar('local_generation_progress', default=None)
LOCAL_CANCEL = ContextVar('local_generation_cancel', default=None)
LOCAL_KEEP_LOADED = ContextVar('local_generation_keep_loaded', default=False)
DIFFSYNTH_REVISION = '681c456a3e8cf9e17cf2cb9a35297718ed4270ca'


def data_root():
    root = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share') / 'PromptDirector' / 'local-generation'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def engine_python():
    return str(data_root() / 'engine' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python'))


def default_profile():
    from .pony_image import CHECKPOINT, NEGATIVE
    pony_root = data_root() / 'models' / 'pony-realism'
    return dict(h3_image_model='', h3_image_vae='', h3_image_encoder='', h3_image_assets='', h3_image_reserve=2.5, h3_image_steps=6, h3_image_preview_tiny=False,
                pony_model=str(pony_root / CHECKPOINT), pony_assets=str(pony_root),
                pony_cfg=6.0, pony_strength=.65, pony_inpaint_strength=1.0, pony_negative=NEGATIVE, python=engine_python(), models_root=str(Path.home() / 'Programs/ComfyUI/models'),
                video_model='', video_encoder='', video_vae='', audio_vae='', video_assets='', video_variant='ref2va', video_seed=-1,
                video_width=960, video_height=544, video_duration=15, video_steps=20, video_sampler='res_multistep', video_attention_mode='auto', video_sage_attention=True, video_preview_tiny=False, video_preview_mode='noisy', video_preview_every=5,
                upscale_model=(str(data_root()/'models'/'upscale'/'realesr-general-x4v3.pth') if (data_root()/'models'/'upscale'/'realesr-general-x4v3.pth').is_file() else ''), upscale_tile=256, image_model='', image_encoder='', image_vae='', image_assets='', image_variant='4b',
                llm_model='', writer_repo='Qwen/Qwen3-4B-Instruct-2507', device='cuda', offload=True,
                steps=30, preview_every=5, image_preview_vae=False, vram_gb=0, video_loras=[], image_loras=[], pony_loras=[])



def flux_edit_variant(profile):
    for key in ('flux_variant', 'image_variant'):
        if profile.get(key) in ('4b', '9b'):
            return profile[key]
    return '9b' if '9b' in profile.get('image_model', '').lower() else '4b'


def image_edit_selection(profile):
    """Portable per-edit model family and adapter settings without credentials."""
    import copy
    if profile.get('image_variant') == 'h3_image':
        return {'image_variant': 'h3_image', 'h3_image_preview_tiny': profile.get('h3_image_preview_tiny') is True}
    fields=('image_variant','flux_variant','image_loras','pony_loras','pony_cfg',
            'pony_strength','pony_inpaint_strength','pony_negative','pony_preview_every',
            'pony_preview_vae','image_preview_vae','preview_every','steps')
    return {key:copy.deepcopy(profile[key]) for key in fields if key in profile}

def normalize_profile(profile):
    from .local_lora import normalize_loras
    value = dict(profile)
    value['video_max_frames']=video_limit_frames(value)
    value['video_duration']=value['video_max_frames']/24
    for kind in ('image', 'video', 'pony'):
        if kind + '_loras' in value: value[kind + '_loras'] = normalize_loras(value[kind + '_loras'])
    for key in ('python', 'models_root', 'tiny_vae_path', 'video_model', 'video_encoder', 'video_vae', 'audio_vae',
                'video_assets', 'h3_image_assets', 'h3_image_model', 'h3_image_encoder', 'h3_image_vae', 'image_model', 'image_encoder', 'image_vae', 'image_assets', 'pony_model', 'pony_assets', 'llm_model', 'upscale_model'):
        if value.get(key): value[key] = str(Path(value[key]).expanduser().absolute())
    return value


def load_profile(settings):
    return decode_profile(settings.value(PROFILE_KEY, '{}'))


def decode_profile(raw):
    try: value = json.loads(raw)
    except (TypeError, ValueError): value = {}
    return normalize_profile({**default_profile(), **(value if isinstance(value, dict) else {})})


def save_profile(settings, profile):
    settings.setValue(PROFILE_KEY, json.dumps(normalize_profile(profile), ensure_ascii=False))


def gpu_memory():
    try:
        result = subprocess.run(['nvidia-smi', '--query-gpu=memory.total,memory.free', '--format=csv,noheader,nounits'],
                                capture_output=True, text=True, timeout=8, check=True)
        total, free = (float(x.strip()) / 1024 for x in result.stdout.splitlines()[0].split(','))
        return {'total_gb': total, 'free_gb': free}
    except (OSError, ValueError, subprocess.SubprocessError, IndexError):
        return {'total_gb': 0, 'free_gb': 0}


def scan_models(root):
    """Read names only, excluding adapters and LoRAs; never load checkpoint tensors."""
    root = Path(root).expanduser()
    groups = {key: [] for key in ('video_model', 'video_encoder', 'video_vae', 'audio_vae', 'tiny_vae_path',
                                  'image_model', 'image_encoder', 'image_vae', 'h3_image_model', 'h3_image_vae', 'llm_model')}
    if root.is_dir():
        groups['tiny_vae_path'] = [str(p) for p in root.rglob('taeh3.*') if p.suffix in ('.pth', '.safetensors')]
        for directory in ('diffusion_models', 'text_encoders', 'vae'):
            folder = root / directory
            if not folder.is_dir(): continue
            for path in sorted(folder.rglob('*.safetensors')):
                name = path.name.lower()
                if directory == 'diffusion_models':
                    if 'minimax_h3_image_pruned_int8_convrot' in name: groups['h3_image_model'].append(str(path))
                    elif 'minimax' in name and 'pruned' in name and 'image' not in name: groups['video_model'].append(str(path))
                    if 'flux' in name and ('klein' in name or 'flux2' in name): groups['image_model'].append(str(path))
                elif directory == 'text_encoders':
                    if 'minimax' in name and 'image' not in name: groups['video_encoder'].append(str(path))
                    elif 'qwen_3_' in name or 'qwen3_' in name: groups['image_encoder'].append(str(path))
                    # Encoder-only checkpoints are deliberately not offered as chat models.
                elif 'minimax_h3_image_vae' in name: groups['h3_image_vae'].append(str(path))
                elif 'minimax' in name and 'video' in name: groups['video_vae'].append(str(path))
                elif 'minimax' in name and 'audio' in name: groups['audio_vae'].append(str(path))
                elif 'flux2' in name: groups['image_vae'].append(str(path))
        for config in root.rglob('config.json'):
            if any(part.lower() in ('loras', 'tts') for part in config.parts): continue
            if (config.parent / 'tokenizer_config.json').is_file() and any(config.parent.glob('*.safetensors')):
                try: info = json.loads(config.read_text(encoding='utf-8'))
                except (OSError, ValueError): continue
                if any(str(name).endswith('ForCausalLM') for name in info.get('architectures', [])):
                    groups['llm_model'].append(str(config.parent))
    groups['h3_image_model'].sort(key=lambda p: 'int8_convrot' not in Path(p).name.lower())
    return {'files': groups, 'gpu': gpu_memory()}


def recommended_variant(vram_gb):
    # Selection aid, not a fit guarantee: activation memory and host RAM also matter.
    return '9b' if vram_gb >= 20 else '4b'


def recommended_writer(vram_gb):
    if vram_gb >= 32: return 'Qwen/Qwen3-14B'
    if vram_gb >= 16: return 'Qwen/Qwen3-8B'
    if vram_gb >= 6: return 'Qwen/Qwen3-4B-Instruct-2507'
    return 'Qwen/Qwen3-1.7B'


def validate_profile(profile, kind):
    from .local_lora import active_loras
    if kind == 'image' and profile.get('image_variant') == 'h3_image':
        from .local_h3_image import validate
        validate(profile)
        return
    if kind == 'image' and profile.get('image_variant') == 'pony':
        active_loras(profile, 'pony', validate=True)
        if not Path(profile.get('pony_model') or '/nonexistent').is_file() or not (Path(profile.get('pony_assets') or '/nonexistent') / 'model_index.json').is_file():
            raise ValueError('Download Pony Realism in Settings → Local models → Images first.')
        return
    if kind in ('image', 'video'): active_loras(profile, kind, validate=True)
    fields = {'video': ('video_model', 'video_encoder', 'video_vae', 'audio_vae', 'video_assets'),
              'image': ('image_model', 'image_encoder', 'image_vae', 'image_assets'),
              'text': ('llm_model',)}[kind]
    missing = [key.replace('_', ' ') for key in fields if not profile.get(key) or not Path(profile[key]).expanduser().exists()]
    if missing: raise ValueError('Configure ' + ', '.join(missing) + ' in Local models first.')
    if kind == 'image':
        variant = profile.get('image_variant', '4b')
        name = Path(profile['image_model']).name.lower()
        if ('4b' in name and variant != '4b') or ('9b' in name and variant != '9b'):
            raise ValueError('The image model file and selected Klein model size do not match.')
        encoder = Path(profile['image_encoder']).name.lower()
        if ('qwen_3_4b' in encoder and variant == '9b') or ('qwen_3_8b' in encoder and variant == '4b'):
            raise ValueError('Klein 4B needs its Qwen 4B encoder; Klein 9B needs its Qwen 8B encoder.')
    if kind == 'video':
        if profile.get('device') == 'cpu':
            raise ValueError('Quantized native H3 video requires an NVIDIA GPU. CPU mode is available for images and writing.')
        if 'pruned' not in Path(profile['video_model']).name.lower():
            raise ValueError('Select a pruned H3 checkpoint. Optional LoRAs are configured separately in Settings.')
        for key, fallback in (('video_width', 960), ('video_height', 544)):
            value = int(profile.get(key, fallback))
            if not 256 <= value <= 2048 or value % 32:
                raise ValueError('Set the maximum video resolution to multiples of 32 between 256 and 2048 in Local models.')
        video_limit_frames(profile)



VIDEO_LIMIT_FIELDS = {'video_width', 'video_height', 'video_duration', 'video_max_frames'}


def queued_video_profile(current, saved):
    """Replay authored sampling settings within the current host's model limits."""
    return {**current, **{key: value for key, value in saved.items() if key not in VIDEO_LIMIT_FIELDS and key != 'tiny_vae_path'}}


def validate_video_limits(profile, width, height, duration, *, frame_count=None):
    max_width = int(profile.get('video_width', 960))
    max_height = int(profile.get('video_height', 544))
    maximum=video_limit_frames(profile)
    requested=align_h3_count(frame_count) if frame_count is not None else align_h3_frames(duration)
    if profile.get('video_variant') == 'ref2va':
        requested = ref2va_model_frames(round(duration * 24))
    if not (0 < width <= max_width and 0 < height <= max_height):
        raise ValueError(f'The project is {width} × {height}. The MiniMax model limit is {max_width} × {max_height}.')
    if requested > maximum:
        raise ValueError(f'The group is {duration:g} seconds. The MiniMax model limit is {maximum} frames ({maximum/24:g} seconds) per group.')
    if frame_count is None:align_h3_frames(duration)


def align_h3_frames(duration, fps=24):
    # A frame count is already a count: adding one expands an aligned clip
    # by a complete 17-frame block on every round trip.
    duration = float(duration)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError('H3 local generation requires a positive finite duration.')
    requested = round(duration * fps)
    # Duration already includes the blend. Choose the nearest 17n+5 grid
    # point, without adding conditioning frames or always extending the clip.
    return align_h3_count(requested)


def align_h3_count(frames):
    """Snap an integer frame count without a seconds round trip."""
    frames=int(frames)
    if frames<=0:raise ValueError('H3 requires a positive frame count.')
    return 17*max(0,(frames-5+8)//17)+5


def video_limit_frames(profile):
    frames=profile.get('video_max_frames')
    return align_h3_count(frames) if frames is not None else align_h3_frames(profile.get('video_duration',15))


def apply_ref2va_segment_duration(request, segments):
    """Resolve the authored duration before H3 alignment, including queued jobs."""
    if request.get('profile', {}).get('video_variant') != 'ref2va':
        return False
    frames = round(sum(segment.duration for segment in segments) * 24)
    if frames <= 0:
        return False
    previous = request.get('frame_count') or align_h3_frames(request['duration'])
    request.update(duration=frames / 24, frame_count=ref2va_model_frames(frames))
    return previous != request['frame_count']


def ref2va_model_frames(frames):
    """Use the smallest complete H3 grid covering every authored frame."""
    aligned = align_h3_count(frames)
    return aligned if aligned >= frames else aligned + 17


def video_request_frames(request):
    if request.get('profile', {}).get('video_variant') == 'ref2va' and request.get('duration'):
        return ref2va_model_frames(round(request['duration'] * 24))
    frames=request.get('frame_count')
    return align_h3_count(frames) if frames is not None else align_h3_frames(request.get('duration',5))


def resolve_video_seed(value):
    value = int(value)
    if value < 0:
        import secrets
        return secrets.randbelow(2**64)
    if value >= 2**64: raise ValueError('MiniMax seeds must be between 0 and 18446744073709551615.')
    return value


def run_request(request, on_event=None, cancel=None, timeout=None):
    from .local_session import MANAGER, WorkerError
    request={**request,'profile':dict(request.get('profile',{}))}
    if request.get('kind')=='video':request['frame_count']=video_request_frames(request)
    if request.get('kind')=='video':request['seed']=resolve_video_seed(request.get('seed',request['profile'].get('video_seed',-1)))
    from .network_render import REMOTE_TARGET,run_remote_request
    if cancel is None:cancel=LOCAL_CANCEL.get()
    if request.get('kind') == 'video' and request['profile'].get('video_variant') == 'ref2va' and any(
            ref.get('boundary') and ref.get('kind') == 'video' and not ref.get('blend_clip')
            for ref in request.get('conditioning', [])):
        from .local_blend_clip import prepare_blend_clips
        from .project_paths import work_directory
        job = Path(request['job_dir']) if request.get('job_dir') else work_directory('video')
        from .group_storage import input_dir
        request['conditioning'] = prepare_blend_clips(request['conditioning'], input_dir(job), cancel)
        request['job_dir'] = str(job)
    if request.get('kind') == 'video' and request['profile'].get('video_variant') == 'ref2va':
        from .local_conditioning import ref2va_submission_grid
        request['conditioning'] = ref2va_submission_grid(
            request.get('conditioning', []), request['duration'], request['frame_count'])
    if REMOTE_TARGET.get() and request.get('kind') in {'image','video','audio'}:
        return run_remote_request(request,REMOTE_TARGET.get(),on_event or LOCAL_PROGRESS.get(),cancel,timeout or 86400)
    timeout=timeout if timeout is not None else 86400 if request.get('kind')=='video' else 7200
    inference=request.get('kind') in ('image','video','text','audio')
    if not inference:return _run_request(request,on_event,cancel,timeout)
    with MANAGER.access(cancel,timeout):
        keep=LOCAL_KEEP_LOADED.get()
        if not keep:MANAGER.close()
        for attempt in range(2):
            try:return _run_request(request,on_event,cancel,timeout,MANAGER if keep else None)
            except WorkerError as error:
                if not(error.memory_pressure and attempt==0):raise
                MANAGER.close()
                request = {**request, 'profile': {**request['profile'], 'offload': True}}
                if request['kind'] == 'image':
                    request['low_memory_retry'] = True
                callback=on_event or LOCAL_PROGRESS.get()
                if callback:callback(dict(kind='progress',message='Freeing cached model memory and retrying this render…'))


def _run_request(request, on_event=None, cancel=None, timeout=None, manager=None):
    """Run the worker off the UI thread. Its stdout protocol contains no credentials."""
    if on_event is None: on_event = LOCAL_PROGRESS.get()
    if timeout is None: timeout = 86400 if request.get('kind') == 'video' else 7200
    profile = normalize_profile(request.get('profile', {}))
    python = profile.get('python') or engine_python()
    if not Path(python).is_file():
        raise RuntimeError('Prepare the local engine in Settings → Local models, or select an inference Python interpreter.')
    root = data_root()
    run_id = uuid4().hex
    if request.get('job_dir'):
        job = Path(request['job_dir'])
    else:
        from .project_paths import work_directory
        job = work_directory(request.get('kind','worker'))
    job.mkdir(parents=True, mode=0o700, exist_ok=True)
    request = {**request, 'profile': profile, 'job_dir': str(job)}
    path = job / 'request.json'
    env = dict(os.environ, PYTHONUNBUFFERED='1', TOKENIZERS_PARALLELISM='false',
               HF_HUB_DISABLE_TELEMETRY='1', DIFFSYNTH_SKIP_DOWNLOAD='True')
    env.setdefault('PYTORCH_ALLOC_CONF', env.get('PYTORCH_CUDA_ALLOC_CONF', 'expandable_segments:True'))
    interpreter_root = Path(python).parent.parent
    cache_root = interpreter_root if request.get('kind') != 'install' and (interpreter_root / 'pyvenv.cfg').is_file() else root / 'engine'
    cache = cache_root / '.cache'
    for name, directory in (('TRITON_CACHE_DIR', 'triton'), ('TORCHINDUCTOR_CACHE_DIR', 'inductor'),
                            ('CUDA_CACHE_PATH', 'cuda'), ('TORCH_HOME', 'torch')):
        folder = cache / directory; folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        env.setdefault(name, str(folder))
    temporary = cache / 'tmp'; temporary.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ('TMPDIR', 'TMP', 'TEMP'): env[name] = str(temporary)
    # Expose only Director's backend source, never the GUI interpreter's entire
    # site-packages directory or its distribution metadata. ML dependencies
    # must resolve from the selected private interpreter.
    runtime = job / 'runtime'
    session=None
    if manager is not None:
        from .local_model_cache import runtime_key, file_identity
        key=(runtime_key(request),file_identity(python),file_identity(str(Path(__file__).with_name('__init__.py'))),os.environ.get('CUDA_VISIBLE_DEVICES'))
        if manager.current and (manager.current.key!=key or manager.current.process.poll() is not None):manager.close()
        session=manager.current;manager.reused=session is not None
        if session is not None:
            runtime=session.runtime
        else:
            from tempfile import mkdtemp
            runtime=Path(mkdtemp(prefix='director-runtime-'))
    package = runtime / 'ltx_prompt_director'; package.mkdir(parents=True,exist_ok=True)
    source = Path(__file__).parent
    if session is None:
        for module in (source / '__init__.py', source / 'blend_timing.py', source / 'conditioning_tracks.py', source / 'project_paths.py', source / 'library_folders.py', source / 'group_storage.py', source / 'revision_store.py',
                       source / 'flux_image_edit.py', source / 'image_upscale.py', source / 'pony_image.py',
                       *source.glob('local_*.py')):
            shutil.copy2(module, package / module.name)
    env['PYTHONPATH'] = str(runtime)
    events = queue.Queue()
    started = time.monotonic()
    tail = []
    secrets = [request.get('hf_token', '')]
    secrets.extend(value for key, value in os.environ.items()
                   if any(name in key.upper() for name in ('API_KEY', 'ACCESS_TOKEN', 'HF_TOKEN')) and len(value) > 6)
    def clean(value):
        value = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', str(value))
        for secret in secrets:
            if secret: value = value.replace(secret, '[redacted]')
        return re.sub(r'(?i)(bearer\s+|(?:api[_-]?key|token)\s*[=:]\s*)[^\s,;]+', r'\1[redacted]', value)
    def deliver(event):
        event = dict(event)
        if isinstance(event.get('message'), str): event['message'] = clean(event['message'])
        # Diagnostic patterns such as "bearer …" and "token=…" can also be
        # ordinary authored prose. Preserve production text; redact exact known
        # credentials if one somehow appears in it.
        if isinstance(event.get('text'), str):
            for secret in secrets:
                if secret: event['text'] = event['text'].replace(secret, '[redacted]')
        if on_event is not None: on_event(event)
        return event
    process = None
    readers = []
    keep_session=False
    result_event=None;error_event=None
    if manager is not None:request['worker_job_id']=run_id
    try:
        path.write_text(json.dumps(request), encoding='utf-8')
        if os.name != 'nt': path.chmod(0o600)
        command=[python,'-m','ltx_prompt_director.local_worker',str(path)]
        if manager is not None:
            from .local_session import Session
            if session is None:
                session=Session(key,command,env,job,runtime);manager.current=session
            else:session.submit(path)
            process=session.process;events=session.events
        else:
            process = subprocess.Popen(command,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace', env=env,
                cwd=str(job),start_new_session=(os.name != 'nt'))
        def read(stream, protocol=False):
            try:
                for line in stream:
                    if protocol and line.startswith('DIRECTOR_EVENT '):
                        try: events.put(json.loads(line[len('DIRECTOR_EVENT '):])); continue
                        except (ValueError, TypeError): pass
                    line = clean(line.rstrip())
                    if line: events.put({'kind': 'log', 'message': line[-4000:]})
            finally: events.put(None)
        if manager is None:
            for stream, protocol in ((process.stdout, True), (process.stderr, False)):
                reader = threading.Thread(target=read, args=(stream, protocol), daemon=True)
                reader.start(); readers.append(reader)
        ended = 0
        while ended < 2:
            if cancel is not None and cancel.is_set(): raise InterruptedError('Local generation cancelled.')
            if time.monotonic() - started > timeout: raise TimeoutError('Local generation timed out.')
            try: event = events.get(timeout=.2)
            except queue.Empty: continue
            if event is None:
                ended += 1; continue
            if event.get('job_id') and event['job_id']!=run_id:continue
            event = deliver(event)
            if event.get('kind') == 'log':
                tail.append(event.get('message', '')); tail = tail[-12:]
            if manager is not None:
                if event.get('kind')=='error':error_event=event
                elif event.get('kind')=='result':result_event=event
                elif event.get('kind')=='ready':
                    keep_session=error_event is None or error_event.get('recoverable',False)
                    if error_event:
                        from .local_session import WorkerError
                        raise WorkerError(error_event.get('message','Local engine failed.'),memory_pressure=error_event.get('memory_pressure',False))
                    if result_event is not None:return result_event
            else:
                if event.get('kind') == 'error':
                    from .local_session import WorkerError
                    raise WorkerError(event.get('message','Local engine failed.'),memory_pressure=event.get('memory_pressure',False))
                if event.get('kind') == 'result':return event
        process.wait(timeout=15)
        details = '\n'.join(tail)[-2500:]
        raise RuntimeError(f'Local engine exited with code {process.returncode}.\n{details}')
    finally:
        if manager is not None:
            if not keep_session:manager.close()
        elif process is not None:
            if process.poll() is None:
                import signal
                if os.name != 'nt': os.killpg(process.pid, signal.SIGTERM)
                else: process.terminate()
                try: process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    if os.name != 'nt': os.killpg(process.pid, signal.SIGKILL)
                    else: subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True)
                    process.wait()
            for reader in readers: reader.join(timeout=2)
            # Terminal events mean all output files are closed. Release the private
            # process promptly instead of waiting for large-model Python teardown.
            while not events.empty():
                pending = events.get_nowait()
                if isinstance(pending, dict) and pending.get('kind') == 'log': deliver(pending)
            for stream in (process.stdout, process.stderr):
                if stream: stream.close()
        path.unlink(missing_ok=True)  # Prompt text and raw logs are not retained on disk.
        if manager is None or session is None:shutil.rmtree(runtime, ignore_errors=True)
        if job.name.startswith('director-worker-'):
            try:job.rmdir()
            except OSError:pass


def flux_image_size(width, height):
    """Nearest Klein packed-latent size (16 px); ties use the smaller canvas."""
    return tuple(max(16, ((int(value) + 7) // 16) * 16) for value in (width, height))


def generate_image(prompt, profile, source='', references=None):
    from .network_render import REMOTE_TARGET
    if not REMOTE_TARGET.get():validate_profile(profile, 'image')
    width, height = (int(profile.get(key, 1024)) for key in ('image_width', 'image_height'))
    if profile.get('image_variant') == 'h3_image':
        width, height = (max(256, min(4096, round(side / 32) * 32)) for side in (width, height))
        steps = profile.get('h3_image_steps', 6)
    else:
        width, height = flux_image_size(width, height)
        steps = profile.get('steps', 30)
    from .artwork_tools import _referenced_prompt, _report_artwork
    pictures = [('SOURCE IMAGE — edit this frame', source)] if source else []
    pictures.extend((ref.get('label') or 'Reference image', ref.get('path') or ref.get('image'))
                    for ref in references or [])
    h3 = profile.get('image_variant') == 'h3_image'
    if h3:
        prompt = _referenced_prompt(prompt, pictures, source, h3=True)
    details = f'{width} × {height} · {steps} steps'
    if h3:
        details += ' · CFG 1 · Seed 42'
    _report_artwork(prompt, pictures, details)
    event = run_request({'kind': 'image', 'operation': 'image_generation', 'profile': profile,
                         'prompt': prompt, 'source': source, 'references': references or [],
                         'width': width, 'height': height, 'steps': int(steps)},
                        on_event=LOCAL_PROGRESS.get(), cancel=LOCAL_CANCEL.get())
    return Path(event['path']).read_bytes()


def local_writing_prompt(rules, schema, contexts):
    return (rules + '\nReturn only valid JSON matching this schema:\n' + json.dumps(schema)
            + '\nAuthored timeline context (media is not supplied to this text-only model):\n' + json.dumps(contexts))


def generate_text(images, rules, profile, schema, timeout):
    target = profile.get('remote_writer')
    if not target:
        validate_profile(profile, 'text')
    from .ai_stream import send_stream
    def progress(event):
        if event.get('kind') == 'text': send_stream('output', event.get('text', ''))
        elif event.get('kind') == 'progress': send_stream('status', event.get('message', 'Local model…'))
    contexts = [{k: item[k] for k in ('name', 'prompt', 'duration', 'role', 'kind') if k in item} for item in images]
    from .activity_inputs import report_inputs
    report_inputs([{'text': local_writing_prompt(rules, schema, contexts)}], schema)
    request = dict(kind='text', prompt=rules, images=contexts, schema=schema)
    if target:
        from .network_render import REMOTE_JOB_RECORD, run_remote_request
        token = REMOTE_JOB_RECORD.set(None)
        try:
            result = run_remote_request(request, target, progress, LOCAL_CANCEL.get(), max(timeout, 120))
        finally:
            REMOTE_JOB_RECORD.reset(token)
    else:
        result = run_request(dict(request, profile=profile), on_event=progress, timeout=max(timeout, 120))
    return result['text']


def workspace_video_profile(profile, definition):
    """Workspace engine, not the last selected checkpoint, owns the H3 mode."""
    result = dict(profile)
    engine = definition.get('engine', '')
    mode = {'minimax_frames': 'fl2va', 'minimax_references': 'ref2va'}.get(engine)
    if mode is None:return result
    path = Path(result.get('video_model', ''))
    name = path.name.lower()
    if mode not in name:
        other = 'ref2va' if mode == 'fl2va' else 'fl2va'
        candidate = path.with_name(re.sub(other, mode, path.name, flags=re.I))
        if candidate == path or not candidate.is_file():
            raise ValueError(f'This workspace requires a pruned {mode.upper()} checkpoint. Configure the matching local video model.')
        path = candidate
    result.update(video_variant=mode, video_model=str(path))
    return result
