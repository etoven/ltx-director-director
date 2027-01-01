"""Pony SDXL adapters, including Kohya/LyCORIS factorized LoHa weights."""
from pathlib import Path

FACTORS = ('hada_w1_a', 'hada_w1_b', 'hada_w2_a', 'hada_w2_b')


def has_loha(path):
    from safetensors import safe_open
    with safe_open(path, framework='pt', device='cpu') as source:
        return any(key.endswith('.hada_w1_a') for key in source.keys())


def _unet_name(name):
    # SGM block indices have already been mapped by Diffusers. The remaining
    # names use the original SDXL residual-layer naming conventions.
    if name == 'input_blocks_0_0':
        return 'conv_in'
    if name == 'out_2':
        return 'conv_out'
    for old, new in (
        ('input_blocks_', 'down_blocks_'), ('output_blocks_', 'up_blocks_'),
        ('middle_block_', 'mid_block_'), ('in_layers_2', 'conv1'),
        ('out_layers_3', 'conv2'), ('emb_layers_1', 'time_emb_proj'),
        ('skip_connection', 'conv_shortcut'), ('time_embed_0', 'time_embedding_linear_1'),
        ('time_embed_2', 'time_embedding_linear_2'), ('label_emb_0_0', 'add_embedding_linear_1'),
        ('label_emb_0_2', 'add_embedding_linear_2'),
    ):
        name = name.replace(old, new)
    if '_downsamplers_' in name or '_upsamplers_' in name:
        name = name.replace('_op', '_conv')
    return name


def resolve_loha_targets(pipe, source):
    """Resolve and validate shapes before any adapter weights are applied."""
    import torch
    from diffusers.loaders.lora_conversion_utils import _maybe_map_sgm_blocks_to_diffusers
    components = {}
    for prefix, component in (
        ('lora_unet_', pipe.unet), ('lora_te1_', pipe.text_encoder),
        ('lora_te2_', pipe.text_encoder_2), ('lora_te_', pipe.text_encoder),
    ):
        components[prefix] = {name.replace('.', '_'): module for name, module in component.named_modules()
                              if isinstance(getattr(module, 'weight', None), torch.Tensor)}
    keys = set(source.keys())
    stems = sorted(key.removesuffix('.hada_w1_a') for key in keys if key.endswith('.hada_w1_a'))
    expected = {stem + '.' + field for stem in stems for field in (*FACTORS, 'alpha')}
    unsupported = keys - expected
    if unsupported:
        raise ValueError(f'Unsupported LoHa tensor format: {next(iter(sorted(unsupported)))}')
    markers = {stem+'.weight': stem for stem in stems}
    remapped = _maybe_map_sgm_blocks_to_diffusers(markers, pipe.unet.config)
    targets = []
    for key, stem in remapped.items():
        name = key.removesuffix('.weight')
        prefix = next((candidate for candidate in components if name.startswith(candidate)), None)
        if prefix is None:
            raise ValueError(f'Unsupported Pony LoHa component: {name}')
        layer_name = name.removeprefix(prefix)
        if prefix == 'lora_unet_':
            layer_name = _unet_name(layer_name)
        modules = components[prefix]
        layer = modules.get(layer_name)
        if layer is None and prefix != 'lora_unet_':
            # Transformers 5 flattens the first CLIP text encoder. The second
            # CLIP encoder still has a text_model wrapper for its projection.
            alternate = (layer_name.removeprefix('text_model_') if layer_name.startswith('text_model_')
                         else 'text_model_' + layer_name)
            layer = modules.get(alternate)
        if layer is None:
            raise ValueError(f'Pony LoHa layer does not match SDXL: {name}')
        if any(stem+'.'+factor not in keys for factor in FACTORS):
            raise ValueError(f'Incomplete Pony LoHa layer: {stem}')
        shapes = [source.get_slice(stem+'.'+factor).get_shape() for factor in FACTORS]
        a,b,c,d = shapes
        if (any(len(shape)!=2 for shape in shapes) or a[1]!=b[0] or c[1]!=d[0]
            or a[0]!=c[0] or b[1]!=d[1] or a[0]!=layer.weight.shape[0]
            or a[0]*b[1]!=layer.weight.numel()):
            raise ValueError(f'Pony LoHa tensor dimensions do not match SDXL: {stem}')
        targets.append((stem,layer,a[1]))
    if len(targets)!=len(stems) or not targets:
        raise ValueError('Not all Pony LoHa layers could be mapped to the SDXL checkpoint.')
    return targets


def load_loha(pipe, row, progress):
    """Apply one layer's Hadamard delta at a time to the in-memory SDXL base."""
    import torch
    from safetensors import safe_open
    path = row['path']
    with safe_open(path, framework='pt', device='cpu') as source:
        targets=resolve_loha_targets(pipe,source)
        keys=set(source.keys())
        with torch.no_grad():
            for index,(stem,layer,rank) in enumerate(targets,1):
                a,b,c,d = (source.get_tensor(stem+'.'+factor).float() for factor in FACTORS)
                alpha = float(source.get_tensor(stem+'.alpha')) if stem+'.alpha' in keys else rank
                if alpha == 0:
                    alpha = rank
                delta = (a @ b).mul_(c @ d).reshape(layer.weight.shape)
                layer.weight.add_(delta.to(layer.weight), alpha=alpha/rank*row['weight'])
                if index==1 or index%100==0 or index==len(targets):
                    progress(f'Pony LoHa {Path(path).name} · {index}/{len(targets)} layers')
