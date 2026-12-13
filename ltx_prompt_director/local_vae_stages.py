"""Report real codec calls without retaining a render's hooks on warm models."""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from functools import wraps

from .local_protocol import emit

PREVIEW = ContextVar('vae_preview', default=False)

STAGES = {
    'image_load': ('load', 'Load image VAE'),
    'video_load': ('load', 'Load video VAE'),
    'audio_load': ('load', 'Load audio VAE'),
    'av_load': ('load', 'Load A/V VAEs'),
    'image_encode': ('encode', 'VAE encode image'),
    'video_encode': ('encode', 'VAE encode video'),
    'audio_encode': ('encode', 'VAE encode audio'),
    'image_preview': ('decode', 'VAE image preview'),
    'video_preview': ('decode', 'VAE video preview'),
    'image_decode': ('decode', 'VAE decode image'),
    'video_decode': ('decode', 'VAE decode video'),
    'audio_decode': ('decode', 'VAE decode audio'),
}


def report(stage, percent=None):
    fields = {'vae_stage': stage, 'message': STAGES[stage][1]}
    if percent is not None:
        fields.update(percent=percent, eta_seconds=None)
    emit('progress', **fields)


@contextmanager
def preview_decode():
    token = PREVIEW.set(True)
    try:
        yield
    finally:
        PREVIEW.reset(token)


@contextmanager
def observe(target, name, before):
    original = getattr(target, name)
    owned = name in vars(target)

    @wraps(original)
    def traced(*args, **kwargs):
        before(*args, **kwargs)
        return original(*args, **kwargs)

    setattr(target, name, traced)
    try:
        yield
    finally:
        if owned:
            setattr(target, name, original)
        else:
            delattr(target, name)


@contextmanager
def h3_inputs(pipe):
    def loading(model_names, *args, **kwargs):
        audio = 'audio_vae' in model_names
        video = 'video_vae' in model_names
        if audio or video:
            report('av_load' if audio and video else 'audio_load' if audio else 'video_load')

    def visual(video, dtype=None, process_image=False, *args, **kwargs):
        report('image_encode' if process_image else 'video_encode')

    with ExitStack() as stack:
        stack.enter_context(observe(pipe, 'load_models_to_device', loading))
        stack.enter_context(observe(pipe.video_vae, 'encode_video', visual))
        stack.enter_context(observe(pipe.audio_vae, 'encode_audio', lambda *a, **kw: report('audio_encode')))
        yield


@contextmanager
def codec_stages(codec, medium):
    with ExitStack() as stack:
        stack.enter_context(observe(codec, 'encode', lambda *a, **kw: report(medium + '_encode')))
        def decoding(*args, **kwargs):
            report(medium + ('_preview' if PREVIEW.get() else '_decode'))
        stack.enter_context(observe(codec, 'decode', decoding))
        yield


@contextmanager
def precision(codec,names,dtype):
    """Keep a VAE's compute/input precision independent of the DiT dtype."""
    saved={name:(name in vars(codec),getattr(codec,name)) for name in names}
    def wrap(method):
        @wraps(method)
        def run(*args,**kwargs):
            if args and hasattr(args[0],'to'):
                args=(args[0].to(dtype=dtype),*args[1:])
            if len(args)>1:
                args=(args[0],dtype,*args[2:]);kwargs.pop('dtype',None)
            else:kwargs['dtype']=dtype
            return method(*args,**kwargs)
        return run
    for name,(_,method) in saved.items():setattr(codec,name,wrap(method))
    try:
        yield
    finally:
        for name,(owned,method) in saved.items():
            if owned:setattr(codec,name,method)
            else:delattr(codec,name)
