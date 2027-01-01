"""Optional H3 sampling decoder. No model imports in the GUI process."""
from pathlib import Path
import hashlib

DIGEST = 'af92965c2d7986a89a757e7cccd26f9eeeff0c3f0d5495eb168aeb2d6d9be9ba'
URL = 'https://raw.githubusercontent.com/madebyollin/taehv/main/taeh3.pth'


def default_path():
    from .local_generation import data_root
    return data_root() / 'models' / 'MiniMax-H3' / 'taeh3.pth'


def download():
    import tempfile
    import urllib.request
    path = default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() == DIGEST:
            return path
        raise ValueError('Existing taeh3.pth differs from the published model. Move it before downloading.')
    with urllib.request.urlopen(URL, timeout=60) as response:
        data = response.read(24_000_000)
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError('TinyVAE download failed checksum verification.')
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(data)
    Path(file.name).replace(path)
    return path


def load(profile, device):
    import torch
    from .local_taehv import TAEHV
    path = Path(profile.get('tiny_vae_path') or default_path())
    if not path.is_file():
        raise FileNotFoundError('Download TinyVAE under Local models → Video · H3.')
    # Layer initialization must not perturb the sampler's random sequence.
    with torch.random.fork_rng(devices=[]):
        model = TAEHV(str(path), arch_name='taeh3').eval()
    del model.encoder
    return model.to(device=device, dtype=torch.float16 if device.type == 'cuda' else torch.float32)


def frames(model, latent):
    """Stream the upstream decoder one frame at a time, trimming H3 chunk prefixes."""
    from .local_taehv import TWorkItem, apply_model_with_memblocks_sequential_single_step
    import torch
    x = latent.transpose(1, 2).to(next(model.parameters()))
    work = [TWorkItem(frame, 0) for frame in x.unbind(1)]
    memory = [None] * len(model.decoder)
    for i in range(x.shape[1] * model.t_upscale):
        frame = apply_model_with_memblocks_sequential_single_step(model.decoder, memory, work)
        if i % (5 * model.t_upscale) < model.frames_to_trim:
            continue
        rgb = model.postprocess_output_frames(frame)[0, 0]
        yield rgb.permute(1, 2, 0).mul(255).to(torch.uint8).contiguous().cpu().numpy()


def image_frame(model, estimate):
    """Decode one normalized H3 image estimate, limiting preview memory only."""
    import torch
    with torch.inference_mode():
        height, width = estimate.shape[-2:]
        scale = min(1, 48 / max(height, width))
        if scale < 1:
            size = (max(1, round(height * scale)), max(1, round(width * scale)))
            estimate = torch.nn.functional.interpolate(
                estimate[:, :, 0].float(), size=size, mode='area').unsqueeze(2)
        return next(frames(model, estimate))
