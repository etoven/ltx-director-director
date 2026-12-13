"""Native-size Flux Klein inpaint inputs; no hidden one-megapixel PIL resize."""

def inpaint_arguments(pipe, source, mask_path, generator, width, height):
    import torch
    from PIL import Image
    from diffusers.utils.torch_utils import get_module_execution_device
    # The PIL branch of Klein Inpaint applies an implicit 1 MP cap. Pass its
    # documented, normalized 128-channel latent input at the actual output grid.
    pixels=source.convert('RGB').resize((width,height),Image.Resampling.LANCZOS)
    tensor=pipe.image_processor.preprocess(pixels,height=height,width=width)
    tensor=tensor.to(device=get_module_execution_device(pipe.vae),dtype=pipe.vae.dtype)
    with torch.no_grad():latents=pipe._encode_vae_image(tensor,generator=generator)
    with Image.open(mask_path) as image:mask=image.convert('L').resize((width,height),Image.Resampling.LANCZOS)
    pipe.mask_processor.register_to_config(do_binarize=False)
    return dict(image=latents,mask_image=mask,strength=1.0)


from contextlib import contextmanager


@contextmanager
def inpaint_noise_region(pipe, mask_path, width, height):
    """Noise uses the edit mask; its inverse preserves clean source latents.

    Keep the blue/white edit mask unchanged. Apply its complement only to
    source preservation, including the initial noise and every scheduler step.
    """
    import torch
    from PIL import Image
    with Image.open(mask_path) as image:
        mask=pipe.mask_processor.preprocess(image.convert('L'),height=height,width=width)
    original_scale=pipe.scheduler.scale_noise
    def coverage(sample):
        if sample.ndim==4:
            return torch.nn.functional.interpolate(mask.to(device=sample.device,dtype=sample.dtype),size=sample.shape[-2:],mode='bilinear',align_corners=False).clamp(0,1)
        return pipe.prepare_mask_latents(mask,sample.shape[0],1,height,width,sample.dtype,sample.device).clamp(0,1)
    def scale_noise(sample,timestep,noise=None):
        edit=coverage(sample);keep=1-edit
        scaled=original_scale(sample,timestep,noise=noise)
        return keep*sample+edit*scaled
    pipe.scheduler.scale_noise=scale_noise
    try:yield
    finally:
        pipe.scheduler.scale_noise=original_scale
