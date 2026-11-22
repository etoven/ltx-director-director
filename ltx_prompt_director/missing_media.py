"""Playable stand-ins for project media that can no longer be recovered."""
from pathlib import Path
import os
import subprocess
import tempfile


def placeholder(kind, frames=24):
    from .media import APP_CACHE

    frames = max(1, int(frames))
    root = APP_CACHE / 'missing-media'
    root.mkdir(parents=True, exist_ok=True)
    suffix = {'image': '.png', 'preview': '.jpg', 'video': '.mp4', 'audio': '.wav'}[kind]
    name = f'missing-{kind}-{frames}' if kind in {'video', 'audio'} else f'missing-{kind}'
    target = root / (name + suffix)
    if target.is_file():
        return target

    with tempfile.NamedTemporaryFile(dir=root, suffix=suffix, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        if kind in {'image', 'preview'}:
            from PIL import Image, ImageDraw
            image = Image.new('RGB', (320, 180), '#222936')
            draw = ImageDraw.Draw(image)
            draw.rectangle((8, 8, 311, 171), outline='#758397', width=2)
            draw.text((160, 90), 'Missing media', fill='#e5ecf6', anchor='mm')
            image.save(temporary)
        elif kind == 'audio':
            import wave
            with wave.open(str(temporary), 'wb') as audio:
                audio.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
                remaining = frames * 1000
                while remaining:
                    count = min(24000, remaining)
                    audio.writeframesraw(bytes(count * 2))
                    remaining -= count
        else:
            import imageio_ffmpeg
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-y', '-loglevel', 'error',
                            '-loop', '1', '-framerate', '24', '-i', str(placeholder('image')),
                            '-f', 'lavfi', '-i', 'anullsrc=r=24000:cl=mono',
                            '-t', str(frames / 24), '-pix_fmt', 'yuv420p', '-c:v', 'libx264',
                            '-c:a', 'aac', '-preset', 'ultrafast', str(temporary)], check=True, capture_output=True)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def segment_source(segment):
    """Prefer the original, including media that is still in a project archive."""
    from .project_archive import materialize_source
    import zipfile
    try:
        source = Path(materialize_source(segment))
        if source.is_file():
            return source
    except (FileNotFoundError, KeyError, zipfile.BadZipFile):
        pass
    frames = int(segment.trim_start or 0) + round(segment.duration * 24)
    return placeholder(segment.kind, frames)


def audio_source(path, duration):
    source = Path(path or '')
    return source if source.is_file() else placeholder('audio', round(float(duration or 1) * 24))
