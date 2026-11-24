"""Report worker progress over the existing background event channel."""

from pathlib import Path
import shutil
from time import monotonic

from .local_generation import LOCAL_PROGRESS


def report_progress(percent, message):
    receiver = LOCAL_PROGRESS.get()
    if receiver is not None:
        receiver({"kind": "progress", "percent": percent, "message": message})


class ByteProgress:
    """Throttle byte counters even when copying many tiny members."""

    def __init__(self, total, message, start=0, end=100):
        self.total = max(1, total)
        self.message = message
        self.start = start
        self.end = end
        self.done = 0
        self.reported_at = monotonic()
        report_progress(start, message)

    def advance(self, size):
        self.done += size
        now = monotonic()
        if now - self.reported_at >= 0.12:
            self.reported_at = now
            report_progress(self.start + (self.end - self.start) * min(1, self.done / self.total), self.message)


class ProgressReader:
    def __init__(self, stream, advance):
        self.stream = stream
        self.advance = advance

    def read(self, size=-1):
        block = self.stream.read(size)
        self.advance(len(block))
        return block


def copy_with_progress(source, destination):
    source = Path(source)
    destination = Path(destination)
    if destination.is_dir():
        destination /= source.name
    if destination.exists() and source.samefile(destination):
        raise shutil.SameFileError(f"{source} and {destination} are the same file")
    with source.open("rb") as incoming:
        progress = ByteProgress(source.stat().st_size, "Copying file", end=99)
        with destination.open("wb") as outgoing:
            shutil.copyfileobj(ProgressReader(incoming, progress.advance), outgoing, 1024 * 1024)
    shutil.copystat(source, destination)
    return str(destination)
