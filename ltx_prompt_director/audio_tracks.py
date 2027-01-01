"""Independent, frame-aligned conditioning audio and bounded waveform decoding."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from pathlib import Path
import shutil
from uuid import uuid4

from .media import APP_CACHE, safe_media_filename

FPS = 24
FINAL_ONLY = -2  # Outside the denoising range and distinct from Qt's unselected ID.
AUDIO_TINTS = {FINAL_ONLY: '#efadca', 0: '#42e2be', 25: '#58cbff', 50: '#aba5ff', 75: '#f4b96b', 100: '#a0afc1'}
AUDIO_SUFFIXES = {'.wav', '.mp3', '.flac', '.ogg', '.opus', '.m4a', '.aac', '.aif', '.aiff', '.webm', '.mp4',
                  '.aifc', '.alac', '.amr', '.ape', '.au', '.ac3', '.eac3', '.dts', '.caf',
                  '.m4b', '.mka', '.mp2', '.mpa', '.oga', '.spx', '.snd', '.wma', '.wv',
                  '.weba', '.wavpack', '.w64', '.bwf', '.tta', '.dsf', '.dff', '.ra'}


def audio_path(path):
    from PySide6.QtCore import QMimeDatabase
    if Path(path).suffix.lower() in AUDIO_SUFFIXES:
        return True
    return QMimeDatabase().mimeTypeForFile(str(path), QMimeDatabase.MatchMode.MatchExtension).name().startswith('audio/')


@dataclass
class AudioClip:
    name: str
    media_path: str
    source_duration: float
    start_frame: int = 0
    trim_start: int = 0
    duration_frames: int = 0
    lane: int = 0
    id: str = ''
    peaks: list[float] = field(default_factory=list)
    muted: bool = False
    solo: bool = False
    gain_db: float = 0.
    routing: str = 'source'
    pan: float = 0.
    depth: float = 0.
    height: float = 0.
    spread: float = 0.
    dimmed: bool = False
    regeneration: int = 100

    def __post_init__(self):
        if not math.isfinite(self.source_duration) or self.source_duration < 1 / FPS:
            raise ValueError('Audio must contain at least one frame of decodable sound.')
        if self.regeneration not in AUDIO_TINTS:
            self.regeneration = 100
        self.id = self.id or uuid4().hex
        self.start_frame = max(0, int(self.start_frame))
        self.lane = max(0, int(self.lane))
        self.trim_start = max(0, min(self.source_frames - 1, int(self.trim_start)))
        self.duration_frames = max(1, min(int(self.duration_frames) or self.source_frames,
                                          self.source_frames - self.trim_start))

    @property
    def source_frames(self):
        return max(1, math.floor(self.source_duration * FPS + 1e-6))

    @property
    def end_frame(self):
        return self.start_frame + self.duration_frames

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        fields = {key: value[key] for key in cls.__dataclass_fields__ if key in value}
        # Older projects mixed their strips into the bake without conditioning.
        fields.setdefault('regeneration', FINAL_ONLY)
        return cls(**fields)

    def move(self, frame, lane=None):
        self.start_frame = max(0, int(frame))
        if lane is not None:
            self.lane = max(0, int(lane))

    def trim_left(self, frame):
        delta = max(-self.trim_start, min(self.duration_frames - 1,
                    max(0, int(frame)) - self.start_frame))
        self.start_frame += delta
        self.trim_start += delta
        self.duration_frames -= delta

    def trim_right(self, frame):
        self.duration_frames = max(1, min(int(frame) - self.start_frame,
                                          self.source_frames - self.trim_start))


SPEAKERS = {'FL': 'Front left', 'FR': 'Front right', 'FC': 'Center', 'LFE': 'LFE',
            'BL': 'Back left', 'BR': 'Back right', 'SL': 'Side left', 'SR': 'Side right'}
LAYOUTS = {'mono': ('FC',), 'stereo': ('FL', 'FR'),
           '5.1': ('FL', 'FR', 'FC', 'LFE', 'BL', 'BR'), '7.1': tuple(SPEAKERS),
           '7.1.4': tuple(SPEAKERS)+('TFL','TFR','TBL','TBR')}


def speaker_gains(clip, layout):
    """Constant-power placement for a positioned strip, in FFmpeg channel order."""
    speakers = LAYOUTS[layout]
    if layout == 'mono':
        return [1.]
    if clip.routing in SPEAKERS:
        target = clip.routing
        if target not in speakers and target in ('SL', 'SR') and 'BL' in speakers:
            target = 'B' + target[1]
        if target not in speakers and target[-1] in 'LR':
            target = 'F' + target[-1]
        if target in speakers:
            return [float(name == target) for name in speakers]
        # Center and LFE fold into the front pair on a stereo export.
        factor = .5 if clip.routing == 'LFE' else math.sqrt(.5)
        return [factor if name in ('FL', 'FR') else 0. for name in speakers]
    angle = (max(-1., min(1., clip.pan)) + 1) * math.pi / 4
    sides = (math.cos(angle), math.sin(angle))
    pairs = [('FL', 'FR')]
    if layout in ('7.1','7.1.4'):
        pairs.append(('SL', 'SR'))
    if layout != 'stereo':
        pairs.append(('BL', 'BR'))
    distance = max(0., min(1., clip.depth)) * (len(pairs) - 1)
    levels = [0.] * len(speakers)
    for i, pair in enumerate(pairs):
        weight = math.cos(min(1., abs(i-distance)) * math.pi / 2)
        for name, side in zip(pair, sides):
            levels[speakers.index(name)] = weight * side
    if layout=='7.1.4':
        height=max(0.,min(1.,clip.height))
        for i in range(8):levels[i]*=math.cos(height*math.pi/2)
        front=math.cos(max(0.,min(1.,clip.depth))*math.pi/2)
        back=math.sin(max(0.,min(1.,clip.depth))*math.pi/2)
        for speaker,weight in zip(('TFL','TFR','TBL','TBR'),
                (front*sides[0],front*sides[1],back*sides[0],back*sides[1])):
            levels[speakers.index(speaker)]=weight*math.sin(height*math.pi/2)
    spread=max(0.,min(1.,clip.spread))
    if spread:
        diffuse=1/math.sqrt(len(speakers)-int('LFE' in speakers))
        levels=[0 if name=='LFE' else (1-spread)*level+spread*diffuse
                for name,level in zip(speakers,levels)]
        power=math.sqrt(sum(level*level for level in levels))
        if power:levels=[level/power for level in levels]
    return levels


def prepare_audio(paths):
    """Copy originals and decode peaks in a worker, retaining bounded sample memory."""
    import av
    import numpy as np
    prepared, errors = [], []
    directory = APP_CACHE / 'conditioning-audio'
    directory.mkdir(parents=True, exist_ok=True)
    for path in paths:
        destination = None
        try:
            source = Path(path)
            if not audio_path(source):
                raise ValueError('Unsupported audio format')
            destination = directory / (uuid4().hex + '-' + safe_media_filename(source.name, 'Audio'))
            shutil.copy2(source, destination)
            # A first bounded pass counts exact decoded samples; metadata can
            # include encoder padding or be absent for variable-rate formats.
            def blocks():
                with av.open(str(destination)) as container:
                    if not container.streams.audio:
                        raise ValueError('No decodable audio stream')
                    resampler = av.AudioResampler(format='fltp', layout='mono', rate=8000)
                    for frame in container.decode(audio=0):
                        for converted in resampler.resample(frame):
                            yield converted.to_ndarray().reshape(-1)
                    for converted in resampler.resample(None):
                        yield converted.to_ndarray().reshape(-1)
            samples = sum(len(block) for block in blocks())
            duration = samples / 8000
            count = 1024
            peaks = np.zeros(count, dtype=np.float32)
            offset = 0
            for block in blocks():
                indices = np.minimum(count - 1, (np.arange(len(block)) + offset) * count // max(1, samples))
                np.maximum.at(peaks, indices, np.abs(block))
                offset += len(block)
            prepared.append(AudioClip(source.name, str(destination), duration,
                                      peaks=np.clip(peaks, 0, 1).round(5).tolist()))
        except Exception as error:
            if destination:
                destination.unlink(missing_ok=True)
            errors.append(f'{Path(path).name}: {error}')
    return prepared, errors


def audio_export_records(clips, media_directory, used_names):
    """Copy original audio to LTX input, preserving gaps, overlap and source in/out."""
    from .media import unique_media_filename, comfy_input_references
    from .missing_media import audio_source
    records = []
    for clip in clips:
        if clip.muted or clip.regeneration == FINAL_ONLY:
            continue
        source = audio_source(clip.media_path, clip.source_duration)
        name = unique_media_filename(safe_media_filename(clip.name, 'Audio', suffix=source.suffix), used_names)
        destination = Path(media_directory) / name
        shutil.copy2(source, destination)
        reference, _ = comfy_input_references(name)
        records.append({'id': clip.id, 'type': 'audio', 'start': clip.start_frame,
                        'length': clip.duration_frames, 'trimStart': clip.trim_start,
                        'audioDurationFrames': clip.source_frames, 'audioFile': reference,
                        'fileName': name, 'fileSize': destination.stat().st_size,
                        'waveformPeaks': clip.peaks, 'lane': clip.lane})
    return records


def group_audio_conditions(audio, first, frames):
    """Intersect half-open strip and group windows in authored 24 fps frames."""
    if not audio.get('enabled', True):
        return []
    clips = audio.get('clips', [])
    rows = {key: i for i, key in enumerate(sorted({c.get('lane', 0) for c in clips}))}
    solo = any(c.get('solo') and c.get('regeneration') in (0, 25, 50, 75) for c in clips)
    result = []
    for clip in clips:
        percent = clip.get('regeneration', 100)
        if percent not in (0, 25, 50, 75) or clip.get('muted') or (solo and not clip.get('solo')):
            continue
        origin = clip.get('start_frame', 0)
        start = max(first, origin)
        end = min(first + frames, origin + clip['duration_frames'])
        if end <= start:
            continue
        result.append(dict(kind='audio', path=clip['media_path'], name=clip['name'],
                           timeline_time=(start-first)/FPS, duration=(end-start)/FPS,
                           start=(clip.get('trim_start', 0)+start-origin)/FPS,
                           regeneration=percent, gain_db=clip.get('gain_db', 0),
                           lane=clip.get('display_lane', rows[clip.get('lane', 0)]), track_id='audio-' + clip['id']))
    return result
