"""Record stalled Qt heartbeats without a native asynchronous stack dump."""
import os
from pathlib import Path
import sys
from threading import Condition, Thread, get_ident
from time import monotonic, strftime

from PySide6.QtCore import QStandardPaths, QTimer


_LIMIT = 1024 * 1024


def _snapshot(ui_thread, delay):
    # The native faulthandler watchdog crashed walking changing worker stacks.
    # Sample through Python with the GIL held. A GIL-bound stall may delay this
    # diagnostic. Never read source lines, local variables or prompt contents.
    frame = sys._current_frames().get(ui_thread)
    lines = [f'{strftime("%Y-%m-%d %H:%M:%S")} UI heartbeat overdue ({delay:.2f}s)\n']
    for _ in range(64):
        if frame is None:
            break
        code = frame.f_code
        lines.append(f'  File "{code.co_filename}", line {frame.f_lineno} in {code.co_name}\n')
        frame = frame.f_back
    return ''.join(lines).encode('utf-8', 'replace')


def monitor(app, *, interval_ms=4000, timeout=8):
    root = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    ui_thread = get_ident()
    changed = Condition()
    last = monotonic()
    stopped = False

    def watch():
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = root / 'ui-stalls.log'
            if path.exists() and path.stat().st_size >= _LIMIT:
                path.replace(root / 'ui-stalls.previous.log')
            flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0)
            with os.fdopen(os.open(path, flags, 0o600), 'ab', buffering=0) as output:
                while output.tell() < _LIMIT:
                    with changed:
                        beat = last
                        remaining = max(0, beat + timeout - monotonic())
                        if changed.wait_for(lambda: stopped or last != beat, remaining):
                            if stopped:
                                return
                            continue
                    output.write(_snapshot(ui_thread, monotonic() - beat))
                    # One report per interruption, even for a long modal dialog.
                    with changed:
                        changed.wait_for(lambda: stopped or last != beat)
                        if stopped:
                            return
        except (OSError, RuntimeError):
            return

    timer = QTimer(app)
    timer.setInterval(interval_ms)

    def heartbeat():
        nonlocal last
        with changed:
            last = monotonic()
            changed.notify()

    def stop():
        nonlocal stopped
        timer.stop()
        with changed:
            stopped = True
            changed.notify()

    timer.timeout.connect(heartbeat)
    app.aboutToQuit.connect(stop)
    timer.start()
    Thread(target=watch, name='Director UI heartbeat', daemon=True).start()
