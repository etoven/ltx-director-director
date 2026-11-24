"""Playable stand-ins for project media that can no longer be recovered."""
from pathlib import Path
import json
import os
import subprocess
import tempfile


def placeholder(kind, frames=24, suffix=None):
    from .media import APP_CACHE

    frames = max(1, int(frames))
    root = APP_CACHE / 'missing-media'
    root.mkdir(parents=True, exist_ok=True)
    suffix = suffix or {'image': '.png', 'preview': '.jpg', 'video': '.mp4', 'audio': '.wav'}[kind]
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
            video_codec, audio_codec = ('libvpx-vp9', 'libopus') if suffix == '.webm' else ('libx264', 'aac')
            speed = ['-deadline', 'realtime'] if suffix == '.webm' else ['-preset', 'ultrafast']
            container = ['-f', 'mp4'] if suffix == '.m4v' else []
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-y', '-loglevel', 'error',
                            '-loop', '1', '-framerate', '24', '-i', str(placeholder('image')),
                            '-f', 'lavfi', '-i', 'anullsrc=r=24000:cl=mono',
                            '-t', str(frames / 24), '-pix_fmt', 'yuv420p', '-c:v', video_codec,
                            '-c:a', audio_codec, *speed, *container, str(temporary)], check=True, capture_output=True)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def segment_source(segment, fallback_suffix=None):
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
    return placeholder(segment.kind, frames, fallback_suffix)


def audio_source(path, duration):
    source = Path(path or '')
    return source if source.is_file() else placeholder('audio', round(float(duration or 1) * 24))


def orphan_file(path, directory, *, kind=None, frames=24, project_type=None):
    """Provide a usable stand-in with an honest file extension."""
    from .media import TIMELINE_VIDEO_SUFFIXES

    path = Path(path)
    suffix = path.suffix.lower()
    if kind is None:
        if suffix in TIMELINE_VIDEO_SUFFIXES:
            kind = 'video'
        elif suffix in {'.wav', '.mp3', '.ogg', '.opus', '.flac', '.aac', '.m4a'}:
            kind = 'audio'
        elif suffix in {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.tif', '.tiff', '.bmp'}:
            kind = 'image'
    if kind in {'video', 'audio', 'image', 'preview'}:
        return placeholder(kind, frames)
    if suffix == '.ltxd' or project_type is not None:
        from .models import Segment
        from .project_archive import save_project_archive

        target = directory / 'missing-project.LTXD'
        segment = Segment('Missing project', '', '', kind='text', prompt='The original project archive is missing.')
        save_project_archive(target, {'app': 'ltx-director-director', 'projectType': project_type or 'ltx',
                                     'frames': [segment.to_dict()]}, [segment])
        return target
    target = directory / ('missing-file.json' if suffix == '.json' else 'missing-file.txt')
    message = f'The original file is missing: {path.name}'
    target.write_text(json.dumps({'missing': True, 'message': message}) if suffix == '.json' else message + '\n',
                      encoding='utf-8')
    return target
