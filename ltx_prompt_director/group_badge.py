"""One high-resolution timeline badge shared by the render queue and Cast."""
from io import BytesIO
import json
from pathlib import Path
from zipfile import BadZipFile
from .revision_assets import ProjectZip as ZipFile
from .revision_jobs import archive_for, input_dir

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .video_job_bundle import job_directory


def _stamp(path):
    try:
        stat = path.stat()
        return stat.st_mtime_ns, stat.st_size
    except OSError:
        return None


def _captured(directory):
    root = directory / 'Conditioning'
    if not (root / 'index.json').exists():root = directory/'conditioning-frames'
    index_file = root / 'index.json'
    batches = json.loads(index_file.read_text()) if index_file.is_file() else []
    frames = {}
    for batch in batches:
        index = batch.get('timeline_index')
        if batch.get('boundary') == 'incoming':
            index = 'incoming'
        if index is not None and batch['frames']:
            frames[index] = root / batch['directory'] / f"{batch['frames']-1:04d}.png"
    # Existing jobs have unlabelled batches. A single timed video input
    # and a single multi-frame batch identify one another unambiguously.
    manifest = directory / 'render.json'
    record = json.loads(manifest.read_text()) if manifest.is_file() else {}
    for ref in record.get('conditioning', []):
        if ref.get('blend_clip') and ref.get('boundary') == 'incoming':
            frames['incoming'] = directory / ref['path']
    if not frames and record:
        videos = [v for v in record.get('conditioning', []) + record.get('references', [])
                  if v.get('kind') == 'video']
        clips = [b for b in batches if b.get('frames', 0) > 1]
        if len(videos) == len(clips) == 1:
            v, b = videos[0], clips[0]
            key = 'incoming' if v.get('boundary') == 'incoming' else v.get('timeline_index')
            if key is not None:
                frames[key] = root / b['directory'] / f"{b['frames']-1:04d}.png"
    return frames


def _paste_frame(image, source, box):
    if not source:
        return
    x, y, right, bottom = box
    if right <= x:
        return
    try:
        if isinstance(source, Path) and source.suffix == '.mkv':
            import av
            with av.open(str(source)) as movie:
                last = None
                for frame in movie.decode(video=0):
                    last = frame
                if last is not None:
                    image.paste(ImageOps.fit(last.to_image(), (right-x, bottom-y),
                                             method=Image.Resampling.LANCZOS), (x, y))
            return
        with Image.open(source) as frame:
            crop = ImageOps.fit(ImageOps.exif_transpose(frame).convert('RGB'),
                                (right-x, bottom-y), method=Image.Resampling.LANCZOS)
            image.paste(crop, (x, y))
    except (OSError, ValueError):
        pass


def _queued_video(directory, row):
    """Read the end of the queued trim until exact encoder frames are available."""
    import av
    member = row.get('media_path')
    if not member:
        return None
    frame_number = max(0, int(row.get('trim_start') or 0) + round(row['duration'] * 24) - 1)
    with ZipFile(archive_for(input_dir(directory))) as archive, archive.open(member) as source, av.open(source) as media:
        stream = media.streams.video[0]
        origin = stream.start_time or 0
        timestamp = origin + int(frame_number / (24 * stream.time_base))
        media.seek(timestamp, stream=stream, backward=True)
        selected = None
        for frame in media.decode(stream):
            if selected is not None and frame.pts is not None and frame.pts > timestamp:
                break
            selected = frame
        return selected.to_image() if selected is not None else None


def _draw(directory, number, records):
    width, height = 300, 180
    image = Image.new('RGBA', (width, height))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(Path(__file__).parent/'assets/onboarding/RobotoCondensed.ttf'), 51)
    label = str(number)
    gap = round(draw.textlength(label, font=font)/2) + 10
    ink = '#9bdacb'
    draw.line([(3,58),(3,28),(width//2-gap,28)], fill=ink, width=8)
    draw.line([(width//2+gap,28),(width-4,28),(width-4,58)], fill=ink, width=8)
    draw.text((width//2,27),label,font=font,fill='#e4fff6',anchor='mm',stroke_width=1)
    spans = [max(0,float(row.get('duration') or 0)) for row in records]
    total = sum(spans)
    if not total:
        return b''
    captured = _captured(directory)
    elapsed = 0
    root = input_dir(directory)
    for index,(row,duration) in enumerate(zip(records, spans)):
        x = round(width*elapsed/total)
        elapsed += duration
        right = round(width*elapsed/total) - (4 if index+1<len(records) else 0)
        if right <= x:
            continue
        y, bottom = 66, 174
        draw.rectangle((x,y,right-1,bottom),fill='#365160')
        still = row.get('keyframe_file')
        picture = captured.get(index) or (root/still if still else None)
        incoming = captured.get('incoming') if index == 0 else None
        if picture or incoming:
            if picture and incoming:
                mid = (x+right)//2
                _paste_frame(image,incoming,(x,y,mid,bottom))
                _paste_frame(image,picture,(mid,y,right,bottom))
            else:
                _paste_frame(image,picture or incoming,(x,y,right,bottom))
        elif row.get('kind') == 'image' and row.get('media_path'):
            try:
                with ZipFile(archive_for(root)) as archive, archive.open(row['media_path']) as stream:
                    _paste_frame(image,stream,(x,y,right,bottom))
            except (KeyError, OSError, BadZipFile):
                _paste_frame(image,root/row['media_path'],(x,y,right,bottom))
        elif row.get('kind') == 'video':
            try:
                queued = _queued_video(directory,row)
                if queued is not None:
                    image.paste(ImageOps.fit(queued,(right-x,bottom-y),method=Image.Resampling.LANCZOS),(x,y))
            except (OSError, ValueError, KeyError, IndexError):
                pass
        elif row.get('kind') == 'text':
            inset = min(10,(right-x)//5)
            for dy,ratio in ((34,1),(62,.68)):
                draw.line((x+inset,y+dy,x+inset+int((right-x-2*inset)*ratio),y+dy),
                          fill='#d3e5eb',width=8)
        color = '#e9b575' if row.get('role') == 'end' else ink if picture or incoming else '#86a6b5'
        draw.rectangle((x,bottom,right-1,height-1), fill=color)
    output = BytesIO()
    image.save(output,format='PNG')
    return output.getvalue()


def updated_badges(entries):
    changes = []
    for ident,number,previous in entries:
        directory = job_directory(ident)
        records = input_dir(directory)/'segments.json'
        stamp = (number, _stamp(records), _stamp(directory/'Conditioning/index.json'),
                 _stamp(directory/'render.json'))
        if stamp == previous:
            continue
        try:
            data = _draw(directory,number,json.loads(records.read_text())) if stamp[1] else b''
        except (OSError, KeyError, ValueError, BadZipFile):
            continue
        changes.append((ident,stamp,data))
    return changes
