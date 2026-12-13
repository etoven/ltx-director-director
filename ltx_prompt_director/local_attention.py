"""Select the video worker's attention backend without changing codec precision."""
from importlib import import_module

BACKENDS = {
    'flash_attention_4': 'FLASH_ATTN_4_AVAILABLE',
    'flash_attention_3': 'FLASH_ATTN_3_AVAILABLE',
    'flash_attention_2': 'FLASH_ATTN_2_AVAILABLE',
    'sage_attention': 'SAGE_ATTN_AVAILABLE',
    'xformers': 'XFORMERS_AVAILABLE',
    'torch': None,
}


def select_backend(profile, available):
    mode=profile.get('video_attention_mode','auto')
    sage=bool(profile.get('video_sage_attention',True))
    if mode=='auto':
        order=('customized_fa_kernel',*BACKENDS)
        return next((name for name in order if (name!='sage_attention' or sage)
                     and (name=='torch' or available.get(name,False))), 'torch')
    if mode not in BACKENDS:
        raise ValueError('Unknown video attention mode: '+str(mode))
    if mode=='sage_attention' and not sage:
        raise ValueError('Enable SageAttention or choose another attention mode.')
    if mode!='torch' and not available.get(mode,False):
        raise ValueError('Selected attention backend is unavailable in this render host engine: '+mode+
                         '. Choose Automatic or PyTorch, or install the backend on the host.')
    return mode


def configure(profile):
    attention=import_module('diffsynth.core.attention.attention')
    available={name:bool(getattr(attention,flag,False)) for name,flag in BACKENDS.items() if flag}
    available['customized_fa_kernel']=bool(getattr(attention,'CUSTOMIZED_FA_KERNEL_AVAILABLE',False))
    if (profile.get('video_sage_attention',True)
            and profile.get('video_attention_mode','auto') in ('auto','sage_attention')
            and not available['sage_attention']):
        raise RuntimeError('SageAttention is enabled but unavailable in this render engine. '
                           'Use Prepare local engine to install/repair its dependency, or disable SageAttention.')
    selected=select_backend(profile,available)
    attention.ATTENTION_IMPLEMENTATION=selected
    from .local_protocol import progress
    progress('Video attention: '+selected.replace('_',' ')+' · SageAttention '+
             ('allowed' if profile.get('video_sage_attention',True) else 'disabled'))
    return selected
