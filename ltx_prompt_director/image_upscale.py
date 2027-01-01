"""Real-ESRGAN image enhancement in the private inference worker, never the GUI."""
from pathlib import Path
import hashlib
import math
import os
import tempfile

MODEL_NAME = 'realesr-general-x4v3.pth'
MODEL_URL = 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/' + MODEL_NAME
MODEL_SHA256 = '8dc7edb9ac80ccdc30c3a5dca6616509367f05fbc184ad95b731f05bece96292'


def model_path():
    from urllib.request import urlopen
    from filelock import FileLock
    from .local_generation import data_root
    from .local_protocol import progress
    target = data_root() / 'models' / 'upscale' / MODEL_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(target)+'.lock'):
        if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == MODEL_SHA256:
            return target
        progress('Downloading Real-ESRGAN image upscaler…', 0)
        fd, name = tempfile.mkstemp(dir=target.parent, suffix='.download')
        temporary = Path(name)
        try:
            digest = hashlib.sha256()
            with os.fdopen(fd, 'wb') as output, urlopen(MODEL_URL, timeout=60) as response:
                while chunk := response.read(1024*1024):
                    output.write(chunk); digest.update(chunk)
            if digest.hexdigest() != MODEL_SHA256:
                raise ValueError('The Real-ESRGAN download failed its integrity check. Try the upscale again.')
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target


def compact_model():
    """Official SRVGGNetCompact configuration for general-x4v3; see bundled license."""
    import torch
    from torch import nn
    class Compact(nn.Module):
        def __init__(self):
            super().__init__()
            layers = [nn.Conv2d(3, 64, 3, 1, 1), nn.PReLU(64)]
            for _ in range(32):
                layers.extend([nn.Conv2d(64, 64, 3, 1, 1), nn.PReLU(64)])
            layers.append(nn.Conv2d(64, 48, 3, 1, 1))
            self.body = nn.ModuleList(layers)
            self.upsampler = nn.PixelShuffle(4)
        def forward(self, pixels):
            out = pixels
            for layer in self.body:
                out = layer(out)
            return self.upsampler(out) + torch.nn.functional.interpolate(pixels, scale_factor=4, mode='nearest')
    return Compact()


def upscale_pixels(image, model, scale, device, notify, tile=256):
    import numpy as np
    import torch
    from PIL import Image
    if scale not in (2, 4):
        raise ValueError('Choose 2× or 4× image upscaling.')
    if not 64 <= tile <= 512:
        raise ValueError('Upscaler tile size must be between 64 and 512 pixels.')
    width, height = image.size
    if width * height * scale * scale > 64_000_000:
        raise ValueError('The upscaled image would exceed 64 megapixels. Choose a smaller scale.')
    output = Image.new('RGB', (width*4, height*4))
    total = math.ceil(width/tile)*math.ceil(height/tile)
    count = 0
    # 34 convolutions have a 34-pixel receptive radius. The context halo keeps
    # neighboring tiles identical to full-image inference, without visible seams.
    halo = 36
    with torch.inference_mode():
        for y in range(0, height, tile):
            for x in range(0, width, tile):
                right, bottom = min(x+tile,width), min(y+tile,height)
                left, top = max(0,x-halo), max(0,y-halo)
                patch = image.crop((left,top,min(right+halo,width),min(bottom+halo,height))).convert('RGB')
                pixels = torch.from_numpy(np.array(patch,dtype=np.float32)/255).permute(2,0,1).unsqueeze(0).to(device)
                result = model(pixels)[0].clamp(0,1).mul(255).round().to(torch.uint8).permute(1,2,0).cpu().numpy()
                region = Image.fromarray(result).crop(((x-left)*4,(y-top)*4,(right-left)*4,(bottom-top)*4))
                output.paste(region, (x*4,y*4))
                del pixels, result
                count += 1
                notify('Upscaling image with Real-ESRGAN', 5+count/total*90)
    if scale == 2:
        output = output.resize((width*2,height*2), Image.Resampling.LANCZOS)
    if 'A' in image.getbands():
        output.putalpha(image.getchannel('A').resize(output.size,Image.Resampling.LANCZOS))
    return output



def load_model(path):
    import torch
    weights = torch.load(path, map_location='cpu', weights_only=True)
    model = compact_model()
    try:
        model.load_state_dict(weights.get('params_ema',weights.get('params',weights)), strict=True)
    except (RuntimeError,AttributeError) as error:
        raise ValueError('This loader requires Real-ESRGAN general-x4v3 (SRVGG compact, 32 layers, native 4×). Choose the matching checkpoint or Download model.') from error
    return model.eval().requires_grad_(False)

def upscale_request(request):
    import torch
    from PIL import Image, ImageOps
    from .local_protocol import emit, progress
    from .local_model_cache import clear
    scale = int(request.get('scale', 4))
    if scale not in (2,4):
        raise ValueError('Choose 2× or 4× image upscaling.')
    with Image.open(request['source']) as source:
        image = ImageOps.exif_transpose(source).convert('RGBA' if 'A' in source.getbands() or 'transparency' in source.info else 'RGB')
        icc = source.info.get('icc_profile')
    if image.width*image.height*scale*scale > 64_000_000:
        raise ValueError('The upscaled image would exceed 64 megapixels. Choose a smaller scale.')
    clear()
    chosen = request['profile'].get('upscale_model')
    model = load_model(Path(chosen).expanduser() if chosen else model_path())
    device = request['profile'].get('device','cuda')
    model.eval().requires_grad_(False).to(device=device,dtype=torch.float32)
    image = upscale_pixels(image,model,scale,device,progress,tile=int(request['profile'].get('upscale_tile',256)))
    output = Path(request['job_dir']) / f'upscaled-{scale}x.png'
    image.save(output,format='PNG',**({'icc_profile':icc} if icc else {}))
    emit('result',path=str(output),width=image.width,height=image.height)



def prepare_source(spec):
    from .models import Segment
    from .project_archive import materialize_source
    from PIL import Image,ImageOps
    from .project_paths import work_directory
    record=spec.get('input_segment') or spec['segment']
    segment=Segment.from_dict(record)
    archive=record.get('_archive_source') or (spec.get('archive_source') if not spec.get('input_segment') else None)
    if archive:segment._archive_source=tuple(archive)
    frozen=spec.get('editor_source_path')
    original=frozen if isinstance(frozen,(str,Path)) and frozen and Path(frozen).is_file() else materialize_source(segment)
    if not spec.get('crop') and not spec.get('mask_path'):
        if spec.get('type')!='image_edit':
            return original,original,None
        import shutil
        folder=work_directory('image')
        retained=folder/('source-input'+Path(original).suffix.lower())
        shutil.copy2(original,retained)
        return str(retained),str(retained),None
    with Image.open(original) as source:
        image=ImageOps.exif_transpose(source)
        if spec.get('source_size') and tuple(spec['source_size'])!=image.size:raise ValueError('The image size changed. Reopen the image dialog to update the crop.')
        left,top,right,bottom=spec.get('crop') or (0,0,image.width,image.height)
        if not (0<=left<right<=image.width and 0<=top<bottom<=image.height):raise ValueError('The crop is outside the source image.')
        image=image.crop((left,top,right,bottom))
        folder=work_directory('image')
        cropped=folder/'crop.png';image.save(cropped,format='PNG')
    import shutil
    retained=folder/('source-input'+Path(original).suffix.lower())
    shutil.copy2(original,retained)
    return str(cropped),str(retained),image.size


def run_upscale(spec, profile, *, completed=None):
    from .local_generation import run_request
    source,original,size=prepare_source(spec)
    request=dict(kind='image',operation='upscale',profile=profile,source=source,scale=spec['scale'])
    if spec.get('crop'):request['job_dir']=str(Path(source).parent)
    result=completed if completed is not None else run_request(request)
    result['original_path']=original
    result['editor_source_path']=original
    return result


def run_image_edit(spec, profile, *, completed=None):
    from .local_generation import run_request
    from PIL import Image
    source,original,size=prepare_source(spec)
    # Preserve the chosen export size separately from the internal model grid.
    if spec.get('output_size'):
        target_width,target_height=spec['output_size']
    elif spec.get('source_size'):
        target_width,target_height=spec['source_size']
    else:
        from PIL import ImageOps
        with Image.open(original) as image:target_width,target_height=ImageOps.exif_transpose(image).size
    h3 = profile.get('image_variant') == 'h3_image'
    grid = 32 if h3 else 16
    width = (target_width + grid - 1) // grid * grid
    height = (target_height + grid - 1) // grid * grid
    request=dict(kind='image',operation='image_edit',profile=profile,
        source=source,prompt=spec['instruction'],references=[],width=width,height=height,
        steps=int(spec.get('steps') or profile.get('steps',30)))
    if spec.get('cfg') is not None:request['guidance_scale']=float(spec['cfg'])
    if h3:
        request.update(steps=int(spec.get('steps') or profile.get('h3_image_steps', 6)), guidance_scale=1.0)
    references=[]
    for ref in spec.get('references') or []:
        weight=max(0,min(1,float(ref.get('weight',.7))))
        if weight<=0:continue
        original_reference=Path(ref['path'])
        if not original_reference.is_file():raise ValueError('The selected reference image is no longer available.')
        from .group_storage import copy_file
        saved=Path(source).parent.parent/'Inputs'/('edit-reference-'+str(len(references))+original_reference.suffix.lower())
        copy_file(original_reference,saved)
        references.append(dict(path=str(saved)))
        role=ref.get('type','Style Reference')
        if h3:
            request['prompt'] += f'\nUse <Picture {len(references)+1}> as a {role.lower()} for <Picture 1> with {weight:.0%} influence.'
            continue
        request['prompt']+=f'\nUse the additional reference image for {role.lower()} with {weight:.0%} influence; preserve the requested edits and source content otherwise.'
    request['references']=references
    mask_image=None
    if spec.get('mask_path'):
        with Image.open(spec['mask_path']) as painted:
            mask_image=painted.convert('L')
        if tuple(spec.get('source_size') or size or ())!=mask_image.size:raise ValueError('The inpaint mask does not match the source image dimensions.')
        if spec.get('crop'):mask_image=mask_image.crop(tuple(spec['crop']))
        if mask_image.getbbox() is None:raise ValueError('Paint an inpaint area before generating.')
        mask=Path(source).with_name('inpaint-mask.png');mask_image.save(mask,format='PNG');request['mask']=str(mask)
    request['job_dir']=str(Path(source).parent)
    result=completed if completed is not None else run_request(request)
    with Image.open(result['path']) as output:
        if output.size!=(target_width,target_height):
            output=output.resize((target_width,target_height),Image.Resampling.LANCZOS)
            target=Path(result['path']).with_name('image-edit-output.png');output.save(target,format='PNG')
            result['path']=str(target)
    if mask_image is not None:
        with Image.open(source) as source_image, Image.open(result['path']) as generated:
            original_pixels=source_image.convert('RGBA').resize((target_width,target_height),Image.Resampling.LANCZOS)
            generated=generated.convert('RGBA')
            coverage=mask_image.resize((target_width,target_height),Image.Resampling.LANCZOS)
            composited=Image.composite(generated,original_pixels,coverage)
            target=Path(result['path']).with_name('image-edit-masked.png');composited.save(target,format='PNG')
        result['path']=str(target)
    result.update(width=target_width,height=target_height,editor_source_path=original)
    return result
