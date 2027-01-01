"""Bounded background encoding of disposable image drafts only."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


class ImageDrafts:
    def __init__(self, root, width, height, emit):
        self.root = Path(root)
        scale = min(1, 768 / max(width, height))
        self.size = (max(1, round(width * scale)), max(1, round(height * scale)))
        self.emit = emit
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='image-draft')
        self.pending = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        # Do not allow an old job's event to follow its result or a worker reuse.
        self.pool.shutdown(wait=True, cancel_futures=exc[0] is not None)

    def submit(self, image, prefix, *, source=None, mask=None, **metadata):
        # Only detached CPU images cross the thread boundary. Replace queued
        # drafts if the encoder falls behind instead of stalling the sampler.
        if self.pending is not None:
            self.pending.cancel()
        self.pending = self.pool.submit(self._write, image, prefix, source, mask, metadata)

    def _write(self, image, prefix, source, mask, metadata):
        from PIL import Image
        path = self.root / f"{prefix}-{metadata['step']}.jpg"
        try:
            draft = image.convert('RGB').resize(self.size, Image.Resampling.BILINEAR)
            if mask is not None:
                draft = Image.composite(draft, source.resize(self.size, Image.Resampling.BILINEAR),
                                        mask.resize(self.size, Image.Resampling.BILINEAR))
            draft.save(path, format='JPEG', quality=86)
            self.emit('preview', path=str(path), media='image', draft=True, **metadata)
        except Exception as error:
            self.emit('log', message=f'Image preview skipped: {error}')
