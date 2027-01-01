"""Materialize the receiving side of a Ref2VA join as one playable input."""
from pathlib import Path
from tempfile import TemporaryDirectory

from .blend_timing import FPS
from .local_conditioning import ref2va_video_window


def prepare_blend_clips(conditioning, directory, cancel=None):
    import av
    from .local_worker import read_reference_audio, read_reference_video

    prepared = []
    for index, ref in enumerate(conditioning):
        if ref.get('kind') != 'video' or ref.get('boundary') not in ('incoming', 'outgoing') or ref.get('blend_clip'):
            prepared.append(ref)
            continue
        window = ref2va_video_window(ref)
        if window['blend_frames'] <= 0:
            continue
        if cancel is not None and cancel.is_set():
            raise InterruptedError('Video render cancelled.')
        with av.open(ref['path']) as source:
            stream = source.streams.video[0]
            width, height = stream.width, stream.height
            audio_path = ref.get('audio_path') or (ref['path'] if source.streams.audio else None)
        frames = read_reference_video(ref['path'], start=window['start'], duration=window['duration'],
                                      width=width, height=height, frame_locked=True, fill_tail=False,
                                      blend_frames=window['blend_frames'])
        if not frames:
            continue
        duration = len(frames) / FPS
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"blend-{index + 1:03}-{ref['boundary']}.mkv"
        with TemporaryDirectory(dir=directory) as work:
            path = Path(work) / target.name
            with av.open(str(path), 'w') as movie:
                movie.flags |= av.container.Flags.bitexact.value
                video = movie.add_stream('ffv1', rate=FPS)
                video.width, video.height, video.pix_fmt = width, height, 'bgr0'
                if audio_path:
                    wave, rate = read_reference_audio(audio_path, start=window['start'], duration=duration,
                                                      blend_frames=len(frames))
                    sound = movie.add_stream('pcm_f32le', rate=rate)
                    sound.layout = 'stereo'
                for i, image in enumerate(frames):
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError('Video render cancelled.')
                    frame = av.VideoFrame.from_image(image)
                    frame.pts = i
                    movie.mux(video.encode(frame))
                movie.mux(video.encode(None))
                if audio_path:
                    samples = av.AudioFrame.from_ndarray(wave, format='fltp', layout='stereo')
                    samples.sample_rate, samples.pts = rate, 0
                    movie.mux(sound.encode(samples))
                    movie.mux(sound.encode(None))
            path.replace(target)
        packed = dict(window, path=str(target), source_frame=round(window['start'] * FPS), start=0, duration=duration, blend_frames=len(frames),
                      blend_clip=True, embedded_audio=bool(audio_path))
        packed.pop('audio_path', None)
        prepared.append(packed)
    return prepared
