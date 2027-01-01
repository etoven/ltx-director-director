"""Sampling previews derived from existing H3 and Flux model predictions."""
from pathlib import Path

from .local_vae_stages import preview_decode


class FluxImagePreview:
    """Project Klein clean latents to RGB; VAE previews require explicit opt-in."""
    def __init__(self, pipe, drafts, width, height, total, every, decode_vae=False):
        self.pipe, self.drafts = pipe, drafts
        self.width, self.height, self.total = width, height, total
        self.every = max(1, every)
        self.decode_vae = decode_vae is True
        self.clean = None
        self.done = None
        scheduler = pipe.scheduler
        original_step = scheduler.step

        def step(model_output, timestep, sample, *args, **kwargs):
            self.clean = None
            result = original_step(model_output, timestep, sample, *args, **kwargs)
            # Euler advances its index in step(). Use the sigma and inputs for
            # the step just completed, including Klein's combined CFG velocity.
            done = scheduler.step_index
            if 0 < done < self.total and (done % self.every == 0 or (done == 1 and not self.decode_vae)):
                sigma = scheduler.sigmas[done - 1].to(device=sample.device)
                self.clean = sample.detach().float() - sigma * model_output.detach().float()
                self.done = done
            return result

        scheduler.step = step

    def finish_step(self, done):
        clean, self.clean = self.clean, None
        if clean is None or done != self.done: return
        if not self.decode_vae:
            image = flux_latent_image(clean, self.pipe.vae_scale_factor, self.width, self.height)
            self.drafts.submit(image, 'latent-preview', preview_mode='latent', vae_decoded=False,
                               latent_source='predicted_clean', step=done, sampling_steps=self.total)
            return
        from diffusers.utils.torch_utils import get_module_execution_device
        pipe = self.pipe
        ph = self.height // (pipe.vae_scale_factor * 2)
        pw = self.width // (pipe.vae_scale_factor * 2)
        latents = clean.transpose(1, 2).reshape(clean.shape[0], -1, ph, pw)
        mean = pipe.vae.bn.running_mean.view(1, -1, 1, 1).to(latents)
        std = (pipe.vae.bn.running_var.view(1, -1, 1, 1) + pipe.vae.config.batch_norm_eps).sqrt().to(latents)
        latents = pipe._unpatchify_latents(latents * std + mean)
        latents = latents.to(device=get_module_execution_device(pipe.vae), dtype=pipe.vae.dtype)
        with preview_decode():
            decoded = pipe.vae.decode(latents, return_dict=False)[0]
        image = pipe.image_processor.postprocess(decoded, output_type='pil')[0]
        self.drafts.submit(image, 'preview', latent_source='predicted_clean', preview_mode='denoised',
                           vae_decoded=True, step=done, sampling_steps=self.total)


# Flux2's fixed RGB projection and patch layout, as published by ComfyUI:
# https://github.com/comfyanonymous/ComfyUI/blob/master/comfy/latent_formats.py
# Numerical projection coefficients; no decoder network or learned preview pass.
FLUX2_RGB=(
    (.0058,.0113,.0073),(.0495,.0443,.0836),(-.0099,.0096,.0644),(.2144,.3009,.3652),
    (.0166,-.0039,-.0054),(.0157,.0103,-.0160),(-.0398,.0902,-.0235),(-.0052,.0095,.0109),
    (-.3527,-.2712,-.1666),(-.0301,-.0356,-.0180),(-.0107,.0078,.0013),(.0746,.0090,-.0941),
    (.0156,.0169,.0070),(-.0034,-.0040,-.0114),(.0032,.0181,.0080),(-.0939,-.0008,.0186),
    (.0018,.0043,.0104),(.0284,.0056,-.0127),(-.0024,-.0022,-.0030),(.1207,-.0026,.0065),
    (.0128,.0101,.0142),(.0137,-.0072,-.0007),(.0095,.0092,-.0059),(.0000,-.0077,-.0049),
    (-.0465,-.0204,-.0312),(.0095,.0012,-.0066),(.0290,-.0034,.0025),(.0220,.0169,-.0048),
    (-.0332,-.0457,-.0468),(-.0085,.0389,.0609),(-.0076,.0003,-.0043),(-.0111,-.0460,-.0614))


def flux_latent_image(clean,vae_scale,width,height):
    import torch
    from PIL import Image
    ph=height//(vae_scale*2);pw=width//(vae_scale*2)
    packed=clean.detach()[0].to(device='cpu',dtype=torch.float32).transpose(0,1).reshape(128,ph,pw)
    channels=packed.reshape(32,2,2,ph,pw).permute(0,3,1,4,2).reshape(32,ph*2,pw*2)
    rgb=torch.einsum('chw,cr->hwr',channels,torch.tensor(FLUX2_RGB))
    rgb=torch.nan_to_num(rgb+torch.tensor((-.0329,-.0718,-.0851)))
    pixels=((rgb.clamp(-1,1)+1)*127.5).to(torch.uint8).contiguous().numpy()
    return Image.fromarray(pixels)


# Fixed H3 latent-to-RGB projection coefficients. This is an approximate color
# view of predicted clean latents, not a VAE reconstruction.
H3_RGB = (
    (-.018555,.024344,-.017536),(.150164,.137244,.129221),(.027367,-.050369,-.208606),
    (-.000793,-.164622,-.323161),(-.048556,.013970,-.074286),(.011740,.014172,-.006906),
    (.061517,.061212,.110025),(.035321,.086879,.110059),(-.017426,.002997,.035356),
    (.531539,.548819,.624404),(-.024968,-.040234,-.034302),(-.032549,-.029096,-.017221),
    (.022609,.020286,.050661),(-.084001,-.038131,-.020805),(-.018830,.010412,.061120),
    (.020777,.011196,-.030994),(-.008390,-.012201,-.025687),(-.013281,-.002924,.006331),
    (.000260,.001833,-.011038),(.105471,.100482,.132106),(.016529,.015213,.009999),
    (-.014015,-.017438,-.019134),(-.033787,-.009984,-.019725),(.004224,.017284,.027196))


def latent_rgb(latents):
    """Project H3 samples to approximate RGB without decoding or modifying them."""
    import torch
    samples = latents.detach()[0].to(device='cpu', dtype=torch.float32)
    if samples.shape[0] != len(H3_RGB):
        raise ValueError('Expected 24 H3 latent channels.')
    rgb = torch.einsum('cthw,cr->thwr', samples, torch.tensor(H3_RGB))
    rgb = torch.nan_to_num(rgb + torch.tensor((.057426, -.022078, -.071449)))
    return ((rgb.clamp(-1, 1) + 1) * 127.5).to(torch.uint8).contiguous().numpy()


def write_latent_frames(latents, path):
    """Publish RGB temporal samples directly, without a codec or VAE."""
    rgb = latent_rgb(latents)
    target = Path(path)
    partial = target.with_suffix('.partial')
    try:
        rgb.tofile(partial)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return dict(latent_frames=rgb.shape[0], width=rgb.shape[2], height=rgb.shape[1],
                frames=max(1, ((rgb.shape[0] - 2) // 5) * 17 + 5), fps=24)


def denoised_preview_due(profile, done, total):
    return (profile.get('video_preview_mode', 'noisy') == 'denoised'
            and 0 < done < total
            and done % max(1, int(profile.get('video_preview_every', 5))) == 0)


class H3VideoPreview:
    def __init__(self, pipe, profile, root, width, height, total, dtype, emit):
        self.pipe, self.profile, self.root = pipe, profile, Path(root)
        self.width, self.height, self.total = width, height, total
        self.dtype, self.emit, self.clean = dtype, emit, None
        self.fast = None
        self.tiny = None
        self.use_tiny = profile.get('video_preview_tiny') is True
        self.tiny_requested = self.use_tiny
        self.preview_control = self.root / ('tiny-preview-' + profile.get('video_preview_run', ''))
        self.root = self.root / 'Previews'
        self.root.mkdir(exist_ok=True)

    def sync_preview(self):
        try:
            requested = self.preview_control.read_bytes() == b'1'
        except OSError:
            return
        if requested != self.tiny_requested:
            self.use_tiny = self.tiny_requested = requested
            if not requested:
                self.tiny = None

    def tiny_video(self, estimate, done):
        import torch
        from .local_tiny_preview import load, frames
        from diffsynth.utils.data import save_video
        path = self.root / f'tiny-{done}.mp4'
        with torch.inference_mode():
            if self.tiny is None:
                self.tiny = load(self.profile, estimate.device)
            save_video(frames(self.tiny, estimate), str(path), fps=24, quality=5)
        self.emit('preview', path=str(path), media='video', draft=True, preview_mode='tiny',
                  step=done, sampling_steps=self.total)

    def noisy(self, latents, done):
        if self.profile.get('video_preview_mode', 'noisy') != 'noisy': return
        path = self.root / f'latent-{done}.rgb'
        dimensions = write_latent_frames(latents, path)
        self.emit('preview', path=str(path), media='latent_frames', draft=True, **dimensions,
                  preview_mode='noisy', latent_source='predicted_clean' if done else 'initial_noise',
                  step=done, sampling_steps=self.total)

    def capture_clean(self, scheduler, latents, index, noise_pred, input_latents=None, inpaint_mask=None):
        self.clean = None
        self.fast = None
        self.sync_preview()
        done = index + 1
        fast = self.profile.get('video_preview_mode', 'noisy') == 'noisy'
        if not self.use_tiny and not fast and not denoised_preview_due(self.profile, done, self.total): return
        # Flow velocity already exists from this sampling pass. Estimate x0 for
        # the full clip; never run an extra denoiser forward pass.
        selection = (slice(None), slice(None), slice(None))
        current = latents[selection].detach().float()
        velocity = noise_pred[selection].detach().float()
        estimate = current - velocity * scheduler.sigmas[index].to(current)
        if inpaint_mask is not None:
            mask = inpaint_mask[selection].to(estimate)
            estimate = estimate * mask + input_latents[selection].to(estimate) * (1 - mask)
        if self.use_tiny:
            self.clean = estimate
        elif fast:self.fast = estimate.to('cpu')
        else:self.clean = estimate

    def finish_step(self, latents, done):
        if self.use_tiny and self.clean is not None:
            try:
                self.tiny_video(self.clean, done)
                self.clean = None
                if done >= self.total:
                    self.tiny = None
                return
            except Exception as error:
                self.tiny = None
                self.use_tiny = False
                self.emit('log', message=f'TinyVAE unavailable ({error}). Resuming configured previews.')
                if self.profile.get('video_preview_mode', 'noisy') == 'noisy':
                    self.fast, self.clean = self.clean.to('cpu'), None
                elif not denoised_preview_due(self.profile, done, self.total):
                    self.clean = None
        if self.fast is not None:
            self.noisy(self.fast, done)
            self.fast = None
        if self.clean is None: return
        from diffsynth.utils.data import save_video
        self.emit('log', message=f'Denoised preview · VAE decode · step {done}/{self.total}')
        try:
            self.pipe.load_models_to_device(['video_vae'])
            with preview_decode():
                decoded = self.pipe.video_vae.decode_video(self.clean, dtype=self.dtype)
            frames = self.pipe.vae_output_to_video(decoded, min_value=0, max_value=1)
            path = self.root / f'preview-{done}.mp4'
            save_video(frames, str(path), fps=24, quality=5)
            self.emit('preview', path=str(path), media='video', draft=True,
                      preview_mode='denoised', step=done, sampling_steps=self.total)
        finally:
            self.clean = None
            decoded = frames = None
            self.pipe.load_models_to_device(self.pipe.in_iteration_models)
