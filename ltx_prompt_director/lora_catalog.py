"""Read local LoRA sidecars and thumbnails without loading model tensors."""
from pathlib import Path
import re


def adapter_metadata(path, load_thumbnail=True):
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QImageReader
    path = Path(path).expanduser()
    info = dict(path=str(path.absolute()), name=path.stem, base_model='', triggers='', thumbnail=None)
    markdown = path.with_suffix('.md')
    try:
        with markdown.open(encoding='utf-8-sig',errors='replace') as stream:
            text = stream.read(256*1024)
    except OSError:
        text = ''
    if text:
        frontmatter = re.match(r'^---\s*\n(.*?)\n---\s*(?:\n|$)',text,re.S)
        if frontmatter:
            match = re.search(r'^baseModel:\s*([^\n]+)',frontmatter[1],re.M|re.I)
            if match:
                info['base_model'] = match[1].strip().strip('"\'')
        match = re.search(r'^#{1,6}\s+Trigger\s+Words\s*\n(.*?)(?=^#{1,6}\s|\Z)',text,re.M|re.I|re.S)
        if match:
            lines = [line.strip().removeprefix('- ').strip() for line in match[1].splitlines() if line.strip()]
            info['triggers'] = ', '.join(lines)
    if not load_thumbnail:
        return info
    for suffix in ('.webp','.png','.jpeg','.jpg','.avif'):
        candidate = path.with_suffix(suffix)
        if candidate.is_file():
            reader=QImageReader(str(candidate))
            size=reader.size()
            if size.isValid():
                size.scale(QSize(220,160),Qt.AspectRatioMode.KeepAspectRatio)
                reader.setScaledSize(size)
            image=reader.read()
            if not image.isNull():
                info['thumbnail']=image
                break
    return info


def compatible(base,kind,variant='4b'):
    name = re.sub(r'[^a-z0-9]','',base.casefold())
    if kind=='pony':
        return name in ('pony','ponyxl','ponydiffusion','ponydiffusionxl')
    if kind=='image':
        return 'flux2klein' in name and variant in name
    return 'minimaxh3' in name or name=='h3'


def scan_loras(root,kind,variant):
    rows=[]
    skipped=unknown=0
    for path in Path(root).expanduser().rglob('*.safetensors'):
        if not path.is_file():continue
        info=adapter_metadata(path,load_thumbnail=False)
        if not info['base_model']:
            unknown+=1
        elif compatible(info['base_model'],kind,variant):
            rows.append(adapter_metadata(path))
        else:
            skipped+=1
    return sorted(rows,key=lambda item:item['name'].casefold()),skipped,unknown


def read_adapters(paths):
    return [adapter_metadata(path) for path in paths]
