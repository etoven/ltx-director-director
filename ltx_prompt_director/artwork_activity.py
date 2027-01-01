"""Bounded previews of the most recent artwork request, for the shared AI Activity panel."""
import base64
from io import BytesIO

from PIL import Image, ImageOps
from PySide6.QtGui import QImage


def report(notify, prompt, pictures, details):
    """Prepare small display copies in the render worker, never alter model inputs."""
    records = []
    for number, (label, source) in enumerate(pictures, 1):
        caption = f'Picture {number}'
        preview = QImage()
        try:
            if isinstance(source, str) and source.startswith('data:image/'):
                source = base64.b64decode(source.partition(',')[2])
            with Image.open(BytesIO(source) if isinstance(source, bytes) else source) as image:
                size = image.size
                image.thumbnail((960, 960), Image.Resampling.LANCZOS)
                image = ImageOps.exif_transpose(image).convert('RGB')
                preview = QImage(image.tobytes(), image.width, image.height, image.width * 3,
                                 QImage.Format.Format_RGB888).copy()
            detail = f'{caption} · {size[0]} × {size[1]}'
        except (OSError, ValueError, TypeError, AttributeError, Image.DecompressionBombError):
            detail = f'{caption} · Preview unavailable'
        records.append(('Image', detail, f'{caption} — {label}', None, preview))
    notify(dict(kind='artwork_inputs', prompt=prompt, pictures=records, details=details))
