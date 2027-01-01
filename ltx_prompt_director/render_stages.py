"""Stage captions and row order of the shared render-stages.png animation."""
from functools import lru_cache
from .local_vae_stages import STAGES as VAE_STAGES

ROWS = ('waiting', 'prepare', 'load', 'condition', 'sample', 'decode',
        'encode', 'transfer', 'save', 'done', 'stop', 'error')
FRAMES = 8
FRAME_MS = 145


def display_stage(job):
    if job.state == 'Waiting':
        if job.packing_inputs:
            return 'prepare', 'Packing inputs'
        if job.message.startswith('Waiting for GPU'):
            return 'waiting', 'Waiting for GPU'
        return 'waiting', 'Queued'
    if job.state == 'Complete':
        return 'done', 'Reused output' if job.reused else 'Finished'
    if job.state == 'Failed':
        return 'error', 'Failed'
    if job.state in ('Cancelled', 'Cancelling'):
        return 'stop', 'Stopping' if job.state == 'Cancelling' else 'Cancelled'
    if job.render_stage == ('sample', 'Sampling image') and job.sampling_steps:
        return 'sample', f'Sampling · {job.sampling_step}/{job.sampling_steps}'
    return job.render_stage


@lru_cache(maxsize=256)
def progress_stage(message, vae_stage=None):
    """Also recognize events sent by hosts installed before stage artwork shipped."""
    if vae_stage in VAE_STAGES:
        return VAE_STAGES[vae_stage]
    text = message.casefold()
    if text.startswith(('decoding video with native h3 vae', 'decoding audio latents')):
        return VAE_STAGES['audio_decode' if text.startswith('decoding audio') else 'video_decode']
    if text.startswith(('pending on', 'waiting for')):
        return 'waiting', 'Waiting for host' if text.startswith('pending') else 'Waiting for GPU'
    if text.startswith(('reconnecting', 'connecting', 'sending inputs', 'receiving output')):
        label = {'reconnecting': 'Reconnecting', 'connecting': 'Connecting',
                 'sending': 'Sending inputs', 'receiving': 'Receiving output'}
        return 'transfer', next(value for key, value in label.items() if text.startswith(key))
    if text.startswith(('starting native', 'freeing cached', 'refining the')):
        return 'prepare', 'Refining prompt' if text.startswith('refining') else 'Preparing engine'
    if text.startswith('reusing h3-image'):
        return 'condition', 'Reusing pipeline' if 'pipeline' in text else 'Reusing inputs'
    if text.startswith('opening minimax h3-image'):
        return 'load', 'Opening H3-Image'
    if text.startswith('encoding edit instruction'):
        return 'condition', 'Encoding inputs'
    if text.startswith(('editing with minimax h3-image', 'sampling h3-image')):
        return 'sample', 'Sampling image'
    if text.startswith('decoding h3-image'):
        return 'decode', 'Decoding image'
    if text.startswith(('loading', 'reusing loaded')):
        return 'load', 'Loading model' if text.startswith('loading') else 'Reusing model'
    if text.startswith(('encoding image prompt', 'image prompt encoder')) or (' encoder · layer' in text):
        return 'condition', 'Encoding prompt' if 'prompt' in text or 'text' in text else 'Encoding inputs'
    if text.startswith(('conditioning ', 'video conditioning', 'no stored blend')):
        return 'condition', 'Conditioning'
    if text.startswith('h3 stage:'):
        unit = text.partition(':')[2]
        if 'prompt' in unit or 'text' in unit:
            return 'condition', 'Encoding prompt'
        if any(word in unit for word in ('reference', 'condition', 'image', 'video', 'audio')):
            return 'condition', 'Conditioning'
        return 'prepare', 'Preparing latents'
    if text.startswith(('decoding', 'diagnostic check: decoding')):
        return 'decode', 'Decoding audio' if 'audio' in text else 'Decoding video'
    if text.startswith(('rendering video', 'rendering image', 'prompt encoded', 'sampling',
                        'composing music', 'generating image', 'generating text')):
        if 'dialogue' in text:
            return 'sample', 'Synthesizing speech'
        if 'sound effects' in text:
            return 'sample', 'Sampling effects'
        if 'music' in text:
            return 'sample', 'Composing music' if text.startswith('composing') else 'Sampling music'
        if text.startswith('generating'):
            return 'sample', 'Generating image' if 'image' in text else 'Writing text'
        return 'sample', 'Sampling'
    if text.startswith(('encoding finished', 'blending extension', 'blended join')):
        return 'encode', 'Encoding video' if text.startswith('encoding') else 'Blending clips'
    if text.startswith('saving output'):
        return 'save', 'Saving output'
    return None
