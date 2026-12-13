"""Final FFmpeg delivery formats. The preview compositor keeps its own RAM encoder."""
from fractions import Fraction
from itertools import islice
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import NamedTuple

import numpy as np


class ExportFormat(NamedTuple):
    label: str
    suffix: str
    container: str
    video: str
    audio: str


FORMATS = {
    'webm': ExportFormat('WebM · VP9 / Opus', 'webm', 'webm', 'libvpx-vp9', 'libopus'),
    'mp4': ExportFormat('MP4 · H.264 / AAC', 'mp4', 'mp4', 'libx264', 'aac'),
    'hevc': ExportFormat('MP4 · HEVC / AAC', 'mp4', 'mp4', 'libx265', 'aac'),
    'rgb': ExportFormat('MP4 · Lossless H.264 RGB / ALAC', 'mp4', 'mp4', 'libx264rgb', 'alac'),
    'mov': ExportFormat('QuickTime MOV · ProRes 422 / PCM', 'mov', 'mov', 'prores_ks', 'pcm_s24le'),
    'ffv1': ExportFormat('Matroska · Lossless FFV1 / FLAC', 'mkv', 'matroska', 'ffv1', 'flac'),
    'flac': ExportFormat('Audio · FLAC lossless', 'flac', 'flac', '', 'flac'),
    'wav': ExportFormat('Audio · WAV PCM', 'wav', 'wav', '', 'pcm_s24le'),
    'm4a': ExportFormat('Audio · M4A / AAC', 'm4a', 'ipod', '', 'aac'),
    'mp3': ExportFormat('Audio · MP3', 'mp3', 'mp3', '', 'libmp3lame'),
}
RATES = {'23.976': '24000/1001', '24': '24', '25': '25', '29.97': '30000/1001',
         '30': '30', '50': '50', '59.94': '60000/1001', '60': '60'}
CHANNELS = {'mono': 1, 'stereo': 2, '5.1': 6, '7.1': 8, '7.1.4': 12}
HARDWARE = {'nvenc': 'NVIDIA NVENC', 'qsv': 'Intel Quick Sync', 'vaapi': 'VA-API',
            'amf': 'AMD AMF', 'videotoolbox': 'Apple VideoToolbox'}


def ffmpeg_path():
    import imageio_ffmpeg
    return shutil.which('ffmpeg') or imageio_ffmpeg.get_ffmpeg_exe()


def _video_options(fmt, opts):
    backend = opts.get('bake_encoder', 'software')
    quality = str(opts['crf'])
    if fmt.video in ('libx264', 'libx265') and backend in HARDWARE:
        codec = ('h264' if fmt.video == 'libx264' else 'hevc') + '_' + backend
        if backend == 'vaapi':
            return ['-vf', 'format=nv12,hwupload', '-c:v', codec, '-qp', quality]
        if backend == 'qsv':
            return ['-pix_fmt', 'nv12', '-c:v', codec, '-global_quality', quality]
        if backend == 'nvenc':
            return ['-pix_fmt', 'yuv420p', '-c:v', codec, '-rc', 'vbr', '-cq', quality, '-b:v', '0']
        if backend == 'amf':
            return ['-pix_fmt', 'nv12', '-c:v', codec, '-rc', 'cqp', '-qp_i', quality, '-qp_p', quality]
        return ['-pix_fmt', 'nv12', '-c:v', codec, '-q:v', str(max(1, round(100 * (51 - int(quality)) / 51)))]
    if fmt.video == 'ffv1':
        return ['-c:v', fmt.video, '-level', '3', '-pix_fmt', 'bgr0']
    if fmt.video == 'libx264rgb':
        return ['-c:v', fmt.video, '-crf', '0', '-pix_fmt', 'rgb24']
    if fmt.video == 'prores_ks':
        return ['-c:v', fmt.video, '-profile:v', str(opts.get('bake_prores_profile', 2)), '-pix_fmt', 'yuv422p10le']
    args = ['-c:v', fmt.video, '-crf', quality, '-pix_fmt', 'yuv420p']
    return args + (['-b:v', '0', '-deadline', 'good', '-cpu-used', '4'] if fmt.video == 'libvpx-vp9' else ['-preset', 'medium'])


def _audio_options(fmt, opts):
    depth = int(opts.get('bake_depth', 24))
    if fmt.audio == 'pcm_s24le':
        return ['-c:a', 'pcm_s16le' if depth == 16 else 'pcm_s24le']
    if fmt.audio in ('flac', 'alac'):
        args = ['-c:a', fmt.audio, '-sample_fmt', ('s16' if depth == 16 else 's32') + ('p' if fmt.audio == 'alac' else '')]
        if fmt.audio == 'flac':
            args += ['-compression_level', str(opts.get('bake_flac_level', 5))]
        return args
    args = ['-c:a', fmt.audio, '-b:a', str(int(opts.get('bake_audio_kbps', 128)) * 1000)]
    if fmt.audio == 'libopus' and opts.get('bake_layout') in ('5.1', '7.1'):
        args += ['-mapping_family', '1']
    return args


def write_export(output, images, audio, count, opts, cancel, report):
    fmt = FORMATS[opts.get('bake_format', 'webm')]
    if opts.get('bake_layout')=='7.1.4' and fmt.audio!='pcm_s24le':
        raise ValueError('7.1.4 requires WAV or QuickTime PCM audio.')
    rate = Fraction(opts.get('bake_fps', '24'))
    layout = opts.get('bake_layout', 'stereo')
    sample_rate = int(opts.get('bake_sample_rate', 48000))
    def check_cancel():
        if cancel is not None and cancel.is_set():
            raise RuntimeError('Export cancelled.')

    with tempfile.TemporaryDirectory(prefix='director-audio-') as scratch, tempfile.TemporaryFile() as errors:
        raw = Path(scratch) / 'mix.f32'
        with raw.open('wb') as mix:
            for i in range(0, audio.shape[1], 65536):
                check_cancel()
                mix.write(audio[:, i:i+65536].T.astype('<f4', copy=False).tobytes())
        args = [ffmpeg_path(), '-hide_banner', '-nostdin', '-loglevel', 'error', '-y']
        if fmt.video:
            if fmt.video in ('libx264', 'libx265') and opts.get('bake_encoder') == 'vaapi':
                devices = sorted(Path('/dev/dri').glob('renderD*'))
                if not devices:
                    raise RuntimeError('VA-API requires an accessible render device. Choose another encoder.')
                args += ['-vaapi_device', str(devices[0])]
            args += ['-f', 'rawvideo', '-pixel_format', 'rgb24', '-video_size', f"{opts['width']}x{opts['height']}",
                     '-framerate', str(rate), '-i', 'pipe:0']
        args += ['-f', 'f32le', '-ar', str(sample_rate), '-ac', str(CHANNELS[layout]), '-channel_layout', layout,
                 '-i', str(raw)]
        if fmt.video:
            args += ['-map', '0:v:0', '-map', '1:a:0', *_video_options(fmt, opts)]
        args += _audio_options(fmt, opts)
        if fmt.container in ('mp4', 'ipod'):
            args += ['-movflags', '+faststart']
        args += ['-f', fmt.container, str(output)]
        process = subprocess.Popen(args, stdin=subprocess.PIPE if fmt.video else subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=errors)
        try:
            if fmt.video:
                total = max(1, round(count * rate / 24))
                source_index = -1
                last_percent = -1
                for index in range(total):
                    check_cancel()
                    wanted = min(count - 1, int(index * 24 / rate))
                    if wanted != source_index:
                        image = next(islice(images, wanted-source_index-1, None))
                        source_index = wanted
                    process.stdin.write(np.ascontiguousarray(image).data)
                    percent = 20 + int(78 * (index + 1) / total)
                    if last_percent != percent:
                        report(percent, 'Encoding video and audio')
                        last_percent = percent
                process.stdin.close()
            report(99, 'Finishing ' + fmt.suffix.upper())
            while process.poll() is None:
                check_cancel()
                try:
                    process.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    pass
        except BrokenPipeError:
            process.wait()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            if process.stdin and not process.stdin.closed:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
        if process.returncode:
            errors.seek(max(0, errors.tell()-2000))
            message = errors.read().decode(errors='replace').strip()
            raise RuntimeError(message or f'FFmpeg exited with code {process.returncode}.')
