"""Placement of reusable image weights. Called only inside the inference worker."""
from .local_protocol import progress

GIB = 1024 ** 3


def module_bytes(module):
    return sum(t.numel() * t.element_size() for group in (module.parameters(), module.buffers())
               for t in group)


def headroom(request):
    # Leave working space for the encoder embedding, FP8 expansion, attention,
    # VAE upcasting and the display. Larger edits also carry source tokens.
    pixels = int(request.get('width', 1024)) * int(request.get('height', 1024))
    inputs = int(bool(request.get('source'))) + len(request.get('references') or ())
    return int(2 * GIB + pixels * (768 + 384 * inputs))


def spill_count(sizes, excess):
    """Stream a contiguous tail, retaining all blocks if the budget permits."""
    for count, size in enumerate(reversed(sizes)):
        if excess <= 0:
            return count
        excess -= size
    return len(sizes)


def place_flux(pipe, profile, request):
    import torch
    from accelerate import cpu_offload
    from accelerate.utils import set_module_tensor_to_device

    device = profile.get('device', 'cuda')
    if device != 'cuda' or not profile.get('offload', True):
        pipe.to(device)
        return
    transformer = pipe.transformer
    groups = (transformer.transformer_blocks, transformer.single_transformer_blocks)
    blocks = [block for group in groups for block in group]
    free = torch.cuda.mem_get_info()[0]
    budget = free - headroom(request) - module_bytes(pipe.vae)
    spill = spill_count([module_bytes(block) for block in blocks],
                        module_bytes(transformer) - budget)
    if request.get('low_memory_retry') or spill == len(blocks):
        progress('Flux · low memory · sequential CPU offload')
        pipe.enable_sequential_cpu_offload()
        return

    # Keep Qwen independent of the denoiser. Accelerate discards each GPU
    # layer after its forward, including the last negative-prompt pass.
    cuda = torch.device(device)
    cpu_offload(pipe.text_encoder, execution_device=cuda)
    pipe.vae.to(cuda)
    if not spill:
        transformer.to(cuda)
    else:
        # Never stage the entire transformer on CUDA to split it. Move only
        # the small shared components and the blocks that actually fit.
        for name, _ in list(transformer.named_parameters(recurse=False)) + list(transformer.named_buffers(recurse=False)):
            set_module_tensor_to_device(transformer, name, cuda)
        for child in transformer.children():
            if child not in groups:
                child.to(cuda)
        for block in blocks[:-spill]:
            block.to(cuda)
        for block in blocks[-spill:]:
            cpu_offload(block, execution_device=cuda)
    progress(f'Flux · {len(blocks)-spill}/{len(blocks)} transformer blocks on GPU · '
             f'independent text encoder offload · {headroom(request)/GIB:.1f} GiB reserved for processing')


def place_pony(pipe, profile, request):
    """Return whether pipeline changes must reinstall Accelerate hooks."""
    import torch
    device = profile.get('device', 'cuda')
    if device == 'cuda' and profile.get('offload', True):
        size = sum(module_bytes(model) for model in pipe.components.values()
                   if isinstance(model, torch.nn.Module))
        if request.get('low_memory_retry') or size + headroom(request) > torch.cuda.mem_get_info()[0]:
            progress('Pony · limited VRAM · model CPU offload')
            pipe.enable_model_cpu_offload()
            return True
        progress(f'Pony · retaining {size/GIB:.2f} GiB of compatible model weights on GPU')
    pipe.to(device)
    return False
