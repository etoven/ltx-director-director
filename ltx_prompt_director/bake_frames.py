"""Resolve pictures for unfinished groups on the final, overlapped timeline."""
from dataclasses import dataclass
from pathlib import Path
from collections import defaultdict
from zipfile import BadZipFile

import av
import numpy as np
from PIL import Image, ImageOps

from .project_archive import materialize_source
from .shot_sequence import FPS, _frames


@dataclass(frozen=True)
class PictureSource:
    start: int
    end: int
    kind: str
    path: str
    offset: int = 0
    width: int = 0
    height: int = 0
    video_crop: tuple | None = None


def picture_sources(clips, joins, groups, authoring, previews):
    """Frame positions are on the project clock, including transition overlaps."""
    rows = defaultdict(list)
    for segment in authoring:
        rows[str(segment.render_group)].append(segment)
    sources = []
    start = 0
    for index, (group, clip) in enumerate(zip(groups, clips)):
        length = clip['frames']
        if index:
            start -= joins[index - 1]
        end = start + length
        if not clip.get('bake_gap'):
            sources.append(PictureSource(start, end - 1, 'video', clip['path'], clip['trim_start'], video_crop=clip.get('video_crop')))
        else:
            crop = clip.get('video_crop')
            segments = rows.get(group, [])
            duration = sum(s.duration for s in segments)
            elapsed = 0.
            for segment in segments:
                first = min(end - 1, start + round(length * elapsed / duration))
                elapsed += segment.duration
                last = min(end - 1, max(first, start + round(length * elapsed / duration) - 1))
                if segment.kind not in ('video', 'image'):
                    continue
                try:
                    path = Path(materialize_source(segment))
                except (OSError, KeyError, BadZipFile):
                    path = Path()
                if segment.kind == 'video' and path.is_file():
                    sources.append(PictureSource(first, last, 'video', str(path), segment.trim_start or 0, video_crop=crop))
                    continue
                if not path.is_file():
                    path = Path(segment.preview_path or '')
                if path.is_file():
                    frame = last if segment.role == 'end' else first
                    sources.append(PictureSource(frame, frame, 'image', str(path), video_crop=crop))
            event = previews.get(group, {})
            if event.get('path') and Path(event['path']).is_file():
                if event.get('media') == 'image':
                    sources.append(PictureSource(start, start, 'image', event['path'], video_crop=crop))
                elif event.get('media') == 'latent_frames':
                    fps = int(event.get('fps') or FPS)
                    for i in range(int(event.get('latent_frames') or 0)):
                        time = (i // 5 * 17 + (0, 1, 5, 9, 13)[i % 5]) / max(1, fps)
                        frame = start + round(time * FPS)
                        if frame >= end:
                            break
                        sources.append(PictureSource(frame, frame, 'latent', event['path'],
                                                     i, int(event['width']), int(event['height']), video_crop=crop))
        clip['timeline_start'] = start
        start = end
    return sources


def still_pixels(source, width, height):
    if source.kind == 'latent':
        size = source.width * source.height * 3
        with open(source.path, 'rb') as stream:
            stream.seek(source.offset * size)
            image = Image.frombytes('RGB', (source.width, source.height), stream.read(size))
    else:
        with Image.open(source.path) as original:
            image = ImageOps.exif_transpose(original).convert('RGB')
    if source.video_crop:
        from .local_sequence_crop import box_for
        image = image.crop(box_for(source.video_crop,*image.size))
    return np.asarray(ImageOps.pad(image, (width, height), method=Image.Resampling.LANCZOS))


def gap_frames(clip, width, height, cancel):
    sources = list(clip['picture_sources'])
    previous = pixels = movie = None
    previous_index = -1
    try:
        for frame in range(clip['timeline_start'], clip['timeline_start'] + clip['frames']):
            if cancel is not None and cancel.is_set():
                raise RuntimeError('Shot sequence operation cancelled.')
            while sources:
                source = min(sources, key=lambda s: (max(s.start - frame, frame - s.end, 0),
                                                     s.kind == 'video', s.start))
                index = source.offset + max(0, min(frame, source.end) - source.start)
                try:
                    if source != previous or index != previous_index:
                        if source.kind == 'video':
                            if movie is None or source != previous or index != previous_index + 1:
                                if movie is not None:
                                    movie.close()
                                movie = _frames(dict(path=source.path, trim_start=index, video_crop=source.video_crop,
                                                     frames=source.end-source.start+1), width, height, cancel, seek=True)
                            pixels = next(movie)
                        else:
                            if movie is not None:
                                movie.close()
                                movie = None
                            pixels = still_pixels(source, width, height)
                        previous, previous_index = source, index
                    break
                except (OSError, ValueError, IndexError, StopIteration, av.FFmpegError):
                    sources.remove(source)
            else:
                if previous is not None or pixels is None:
                    pixels = np.zeros((height, width, 3), dtype=np.uint8)
                    previous = None
            yield pixels
    finally:
        if movie is not None:
            movie.close()
