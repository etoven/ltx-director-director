"""Portable music pacing guide for project narrative generation."""
import base64
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import imageio_ffmpeg
import numpy as np


def read_score(source):
    ffmpeg = [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-i', str(source),
              '-map', '0:a:0', '-ac', '1']
    cues = []
    samples = 0
    previous_level = 0
    with TemporaryDirectory() as temp:
        mp3 = Path(temp) / 'score.mp3'
        # Decode once into two bounded-memory outputs.
        with subprocess.Popen(ffmpeg + ['-ar', '24000', '-b:a', '48k', str(mp3),
                '-map', '0:a:0', '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            while data := process.stdout.read(64000):
                signal = np.frombuffer(data, dtype='<i2').astype(float) / 32768
                start = samples / 8000
                samples += len(signal)
                levels = np.sqrt(np.mean(np.pad(signal, (0, -len(signal) % 160)).reshape(-1, 160)**2, axis=1))
                rise = np.diff(levels, prepend=previous_level)
                previous_level = levels[-1]
                accents = []
                for idx in np.argsort(rise)[::-1]:
                    if rise[idx] < .015 or len(accents) == 4:
                        break
                    if all(abs(idx-other) >= 12 for other in accents):
                        accents.append(idx)
                cues.append(dict(start_s=start, end_s=round(samples/8000, 3),
                    level_db=round(20*np.log10(max(1e-5, np.sqrt(np.mean(signal**2))))),
                    accents_s=[round(start + i*.02, 2) for i in sorted(accents)]))
            if process.wait() or not samples:
                raise ValueError('Could not decode the music score.')
        audio = ('data:audio/mpeg;base64,' + base64.b64encode(mp3.read_bytes()).decode()
                 if mp3.stat().st_size <= 8_000_000 else '')
    return dict(name=Path(source).name, duration=samples/8000, cues=cues, audio=audio)


def score_window(score, start, end):
    if not score:
        return None
    return dict(name=score['name'], duration_s=score['duration'], cues=[
        dict(cue, accents_s=[a for a in cue['accents_s'] if start <= a < end])
        for cue in score['cues'] if cue['start_s'] < end and cue['end_s'] > start])
