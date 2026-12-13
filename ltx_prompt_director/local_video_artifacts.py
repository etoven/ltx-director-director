"""Capture the exact H3 noise tensors and visual encoder inputs for a render."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import shutil
from zipfile import ZipFile, ZIP_STORED


_FRAME_WINDOW = ContextVar('h3_conditioning_frame_window', default=None)


@contextmanager
def conditioning_frame_window(first, count, source=None):
    """Tell the capture hook which encoder frames came from the selected media."""
    token = _FRAME_WINDOW.set((first, count, source or {}))
    try:
        yield
    finally:
        _FRAME_WINDOW.reset(token)


class VideoArtifacts:
    def __init__(self, root, latent_ready=None):
        self.root = root
        self.latent_ready = latent_ready
        self.latent = root / 'starting-latent.safetensors'
        self.frames = root / 'conditioning-frames'
        self.batches = []
        self.unit = None
        self.inside_video = False

    def initialize(self, shared):
        from safetensors.torch import load_file, save_file

        keys = ('video_latents', 'audio_latents')
        if self.latent.is_file():
            saved = load_file(str(self.latent))
            for key in keys:
                expected = shared[key]
                if saved[key].shape != expected.shape or saved[key].dtype != expected.dtype:
                    raise ValueError(f'Saved starting latent does not match this render: {key}')
                expected.copy_(saved[key])
        else:
            temporary = self.latent.with_suffix('.tmp')
            save_file({key: shared[key].detach().cpu().contiguous() for key in keys}, str(temporary))
            temporary.replace(self.latent)
        if self.latent_ready:
            self.latent_ready(self.latent)

    def write_index(self):
        temporary = self.frames / '.index.tmp'
        temporary.write_text(json.dumps(self.batches, indent=2), encoding='utf-8')
        temporary.replace(self.frames / 'index.json')

    def save_frames(self, frames, window=None):
        first, count, source = window if window is not None else (0, len(frames), {})
        if source.get('blend_clip'):
            return  # The exact audiovisual input is already retained in inputs/.
        number = len(self.batches) + 1
        directory = self.frames / f'{number:03d}'
        directory.mkdir(parents=True)
        for index, frame in enumerate(frames[first:first + count]):
            frame.save(directory / f'{index:04d}.png', format='PNG', compress_level=1)
        self.batches.append(dict(directory=directory.name, encoder=self.unit, frames=count,
                                 **{k:source[k] for k in ('boundary', 'timeline_index') if k in source},
                                 encoder_frames=len(frames), padding_before=first,
                                 padding_after=len(frames) - first - count))
        self.write_index()

    @contextmanager
    def capture(self, pipe):
        shutil.rmtree(self.frames, ignore_errors=True)
        self.frames.mkdir()
        from PIL import Image

        preprocess_image = pipe.preprocess_image
        preprocess_video = pipe.preprocess_video
        run_unit = pipe.unit_runner
        original = {name: vars(pipe)[name] for name in ('preprocess_image', 'preprocess_video', 'unit_runner')
                    if name in vars(pipe)}

        def image(value, *args, **kwargs):
            if self.unit and not self.inside_video and isinstance(value, Image.Image):
                self.save_frames([value])
            return preprocess_image(value, *args, **kwargs)

        def video(values, *args, **kwargs):
            if self.unit and values and isinstance(values[0], Image.Image):
                self.save_frames(values, _FRAME_WINDOW.get())
            self.inside_video = True
            try:
                return preprocess_video(values, *args, **kwargs)
            finally:
                self.inside_video = False

        def unit_runner(unit, *args, **kwargs):
            name = type(unit).__name__
            conditioning = ('MiniMaxH3Unit_KeyframeEncoder', 'MiniMaxH3Unit_ReferenceEncoder',
                            'MiniMaxH3Unit_VideoRetakeEmbedder')
            self.unit = name.removeprefix('MiniMaxH3Unit_') if name in conditioning else None
            try:
                result = run_unit(unit, *args, **kwargs)
                if name == 'MiniMaxH3Unit_NoiseInitializer':
                    self.initialize(result[0])
                return result
            finally:
                self.unit = None

        pipe.preprocess_image = image
        pipe.preprocess_video = video
        pipe.unit_runner = unit_runner
        try:
            yield
        finally:
            for name in ('preprocess_image', 'preprocess_video', 'unit_runner'):
                if name in original:
                    setattr(pipe, name, original[name])
                else:
                    delattr(pipe, name)
            self.write_index()

    def frame_archive(self):
        self.write_index()
        path = self.root / f'conditioning-frames-{len(self.batches)}.zip'
        with ZipFile(path, 'w', compression=ZIP_STORED) as archive:
            for frame in sorted(self.frames.rglob('*')):
                if frame.is_file():
                    archive.write(frame, frame.relative_to(self.frames).as_posix())
        return str(path)
