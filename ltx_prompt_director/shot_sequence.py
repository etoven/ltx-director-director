"""CPU shot compositor: streamed video, source audio and seekable RAM WebM previews."""
from __future__ import annotations
from .blend_timing import DEFAULT_SECONDS, blend_seconds, blend_frames, playback_overlap
from collections import deque
from fractions import Fraction
from itertools import islice
from pathlib import Path
import tempfile
from .bake_export import CHANNELS, FORMATS, write_export
import io
import json
import hashlib
import os
import uuid

from .local_sequence_crop import box_for, crop_for
import av
import numpy as np

MODES = ('cut', 'linear_blend', 'filmic_crossfade', 'perceptual_crossfade')
FPS = 24
RATE = 48000
DEFAULTS = dict(blend='perceptual_crossfade', overlap=DEFAULT_SECONDS, side='source', crf=15,
                width=1280, height=704)


def settings(value=None):
    result = {**DEFAULTS, **(value if isinstance(value, dict) else {})}
    if 'shot_statuses' in result:
        raw=result['shot_statuses']
        result['shot_statuses']={str(key):str(value) for key,value in raw.items() if isinstance(value,str)} if isinstance(raw,dict) else {}
    if result['blend'] not in MODES or result['side'] not in ('source', 'destination'):
        raise ValueError('Unknown shot blend mode or overlap side.')
    result['overlap'] = float(result['overlap'])
    if not np.isfinite(result['overlap']) or not 0 <= result['overlap'] <= 60:
        raise ValueError('Overlap must be between 0 and 60 seconds.')
    result['overlap'] = blend_seconds(result['overlap'], cut=result['blend']=='cut')
    raw=result.get('shot_transitions',{})
    if isinstance(raw,dict):
        overrides={}
        for ident,value in raw.items():
            if not isinstance(value,dict):continue
            entry={key:value[key] for key in ('blend','overlap','side','playback_frames') if key in value}
            if not entry:continue
            effective=_transition(entry,result)
            overrides[str(ident)]={key:effective[key] for key in entry}
        if overrides or 'shot_transitions' in result:result['shot_transitions']=overrides
    elif 'shot_transitions' in result:result['shot_transitions']={}
    result['crf'] = int(result['crf'])
    if not 0 <= result['crf'] <= 63:
        raise ValueError('WebM CRF must be between 0 and 63.')
    for key in ('width', 'height'):
        result[key] = max(32, min(8192, int(result[key]) // 2 * 2))
    return result


def _transition(value,defaults):
    result={key:value.get(key,defaults[key]) for key in ('blend','overlap','side')}
    if result['blend'] not in MODES or result['side'] not in ('source','destination'):
        raise ValueError('Unknown shot blend mode or overlap side.')
    result['overlap']=float(result['overlap'])
    if not np.isfinite(result['overlap']) or not 0<=result['overlap']<=60:
        raise ValueError('Overlap must be between 0 and 60 seconds.')
    result['overlap']=blend_seconds(result['overlap'],cut=result['blend']=='cut')
    if 'playback_frames' in value:
        result['playback_frames'] = max(0, int(value['playback_frames']))
        result['overlap'] = playback_overlap(result)
    return result


def transitions(shot_ids,options):
    """The outgoing join belongs to its source shot, including after reordering."""
    opts=settings(options);overrides=opts.get('shot_transitions',{})
    return [_transition(overrides.get(str(ident),{}),opts) for ident in list(shot_ids)[:-1]]


def independent_transitions(shot_ids,options):
    """Freeze legacy defaults into each shot, including the last shot's next join."""
    opts=settings(options);existing=opts.get('shot_transitions',{})
    return {**opts,'shot_transitions':{str(ident):_transition(existing.get(str(ident),{}),opts) for ident in shot_ids}}


def inherit_transitions(shot_ids,options,neighbor=None):
    """New shots copy their closest neighbor once; subsequent edits are independent."""
    opts=settings(options);existing=dict(opts.get('shot_transitions',{}))
    inherited=_transition(existing.get(str(neighbor),{}),opts)
    for ident in shot_ids:existing[str(ident)]=dict(inherited)
    return {**opts,'shot_transitions':existing}


def shot_layout(shots,options):
    joins=transitions([shot.id for shot in shots],options)
    return overlaps([{'frames':max(1,round(shot.duration*FPS))} for shot in shots],
                    joins)


def bake_frame_range(options, count):
    """Inclusive project-frame markers; an unset end follows the project length."""
    last = max(0, count - 1)
    start = max(0, min(last, int(options.get('bake_start_frame', 0))))
    return start, max(start, min(last, int(options.get('bake_end_frame', last))))


def probe(path, cancel=None):
    """Measure the actual video interval, independent of container/audio timestamps."""
    with av.open(str(path)) as container:
        if not container.streams.video:
            raise ValueError(f'{Path(path).name} has no video stream.')
        video = container.streams.video[0]
        first = last = None
        step = 1 / float(video.average_rate or FPS)
        count = 0
        # WebM often omits stream.duration. Container duration can include a nonzero
        # start timestamp or a longer audio stream, so it is not a clip length.
        for frame in container.decode(video):
            if cancel is not None and cancel.is_set():
                raise RuntimeError('Shot sequence operation cancelled.')
            count += 1
            if frame.time is not None:
                if first is None:first = frame.time
                if last is not None and frame.time > last:step = frame.time-last
                last = frame.time
                if frame.duration:step = float(frame.duration * frame.time_base)
        if not count:raise ValueError(f'{Path(path).name} has no decodable video frames.')
        seconds = last-first+step if first is not None else count / float(video.average_rate or FPS)
        return dict(path=str(path), frames=max(1, round(seconds * FPS)),
                    width=video.width, height=video.height, audio=bool(container.streams.audio),
                    start_time=first if first is not None else float((video.start_time or 0)*video.time_base))


def overlaps(clips, seconds):
    counts = [clip['frames'] for clip in clips]
    result = []
    total = counts[0] if counts else 0
    intervals=[seconds]*(len(counts)-1) if isinstance(seconds,(int,float)) else list(seconds)
    if len(intervals)!=max(0,len(counts)-1):raise ValueError('Each shot join needs an overlap duration.')
    for previous, count, join in zip(counts, counts[1:], intervals):
        duration = playback_overlap(join) if isinstance(join, dict) else join
        amount = min(previous, count, blend_frames(duration))
        result.append(amount)
        total += count - amount
    return result, total


def _lab(rgb):
    rgb = np.where(rgb > .04045, ((rgb + .055) / 1.055) ** 2.4, rgb / 12.92)
    xyz = rgb @ np.array([[.4124564,.2126729,.0193339], [.3575761,.7151522,.119192], [.1804375,.072175,.9503041]], dtype=np.float32)
    xyz /= np.array([.95047,1,1.08883], dtype=np.float32)
    f = np.where(xyz > (6/29)**3, np.cbrt(xyz), xyz / (3*(6/29)**2) + 4/29)
    return np.stack((116*f[...,1]-16, 500*(f[...,0]-f[...,1]), 200*(f[...,1]-f[...,2])), axis=-1)


def _rgb(lab):
    fy = (lab[...,0]+16)/116
    f = np.stack((fy+lab[...,1]/500, fy, fy-lab[...,2]/200), axis=-1)
    xyz = np.where(f > 6/29, f**3, 3*(6/29)**2*(f-4/29))
    xyz *= np.array([.95047,1,1.08883],dtype=np.float32)
    rgb = xyz @ np.array([[3.2404542,-.969266,.0556434],[-1.5371385,1.8760108,-.2040259],[-.4985314,.041556,1.0572252]],dtype=np.float32)
    rgb = np.maximum(rgb,0)
    return np.clip(np.where(rgb > .0031308, 1.055*rgb**(1/2.4)-.055,12.92*rgb),0,1)


def blend_frame(source, destination, alpha, mode, side):
    if side == 'destination':
        source, destination = destination, source
    a = source.astype(np.float32)/255
    b = destination.astype(np.float32)/255
    if mode == 'linear_blend':
        out = (1-alpha)*a + alpha*b
    elif mode == 'filmic_crossfade':
        out = ((1-alpha)*a**2.2 + alpha*b**2.2)**(1/2.2)
    elif mode == 'perceptual_crossfade':
        out = _rgb((1-alpha)*_lab(a) + alpha*_lab(b))
    else:
        raise ValueError('Cut transitions do not blend frames.')
    return np.rint(np.clip(out,0,1)*255).astype(np.uint8)


def _frames(clip, width, height, cancel, *, seek=False, fill_sample=False):
    if clip.get('bake_gap'):
        from .bake_frames import gap_frames
        yield from gap_frames(clip, width, height, cancel)
        return
    if clip.get('placeholder'):
        from PIL import Image, ImageDraw
        image=Image.new('RGB',(width,height),(25,29,36));draw=ImageDraw.Draw(image)
        draw.text((12,height//2),clip.get('name','Waiting for video'),fill=(185,200,214))
        pixels=np.asarray(image)
        for _ in range(clip['frames']):
            if cancel is not None and cancel.is_set():raise RuntimeError('Preview cancelled.')
            yield pixels
        return
    with av.open(clip['path']) as container:
        stream = container.streams.video[0]
        decoded = iter(container.decode(stream))
        current = next(decoded, None)
        if current is None:
            raise ValueError(f"No frames could be decoded from {clip['path']}.")
        origin = current.time or 0
        trim_start = clip.get('trim_start', 0)
        if seek and trim_start and stream.time_base:
            container.seek(int((origin + trim_start / FPS) / stream.time_base),
                           stream=stream, backward=True)
            decoded = iter(container.decode(stream))
            current = next(decoded, current)
        following = next(decoded, None)
        # Container timestamps may round a 24 fps boundary to milliseconds.
        # Half a timestamp tick prevents treating that same frame as future
        # footage, which otherwise repeats/skips frames in matching and bake.
        clock_tolerance = float(stream.time_base or 0) / 2 + 1e-7
        for index in range(clip['frames']):
            if cancel is not None and cancel.is_set():
                raise RuntimeError('Shot sequence operation cancelled.')
            while following is not None and (following.time or 0)-origin <= (index + trim_start) / FPS + clock_tolerance:
                if cancel is not None and cancel.is_set():raise RuntimeError('Shot sequence operation cancelled.')
                current, following = following, next(decoded,None)
            if clip.get('video_crop'):
                from PIL import Image
                box = box_for(clip['video_crop'], current.width, current.height)
                image = current.to_image().crop(box)
                scale = min(width/image.width, height/image.height)
                w, h = max(1, round(image.width*scale)), max(1, round(image.height*scale))
                if fill_sample or (width-w <= 1 and height-h <= 1):
                    yield np.asarray(image.resize((width, height), Image.Resampling.LANCZOS))
                else:
                    canvas = np.zeros((height, width, 3), dtype=np.uint8)
                    x, y = (width-w)//2, (height-h)//2
                    canvas[y:y+h,x:x+w] = np.asarray(image.resize((w,h), Image.Resampling.LANCZOS))
                    yield canvas
                continue
            if fill_sample:
                # Analysis needs all pixels, without letterboxing portrait clips.
                yield current.reformat(width=width, height=height, format='rgb24').to_ndarray()
                continue
            # Fit the common canvas without stretching the source aspect ratio.
            scale = min(width/current.width, height/current.height)
            w,h = max(2,round(current.width*scale)),max(2,round(current.height*scale))
            image = current.reformat(width=w,height=h,format='rgb24').to_ndarray()
            canvas = np.zeros((height,width,3),dtype=np.uint8)
            x,y = (width-w)//2,(height-h)//2
            canvas[y:y+h,x:x+w] = image
            yield canvas


def _join(source, destination, amount, mode, side):
    if amount == 0:
        yield from source
        yield from destination
        return
    tail = deque()
    for frame in source:
        tail.append(frame)
        if len(tail) > amount:
            yield tail.popleft()
    head = list(islice(destination, amount))
    if mode == 'cut':
        yield from tail if side == 'destination' else head
    else:
        for index, (left, right) in enumerate(zip(tail, head)):
            yield blend_frame(left, right, (index + 1) / (amount + 1), mode, 'source')
    yield from destination


def _mix_audio_file(destination, path, trim_frames, cancel, *, origin=None, all_streams=True, checkpoint=None,
                    layout='stereo', rate=RATE, gain=1.):
    """Add decoded audio to a timeline slice, aligned to the same media clock across streams."""
    with av.open(str(path)) as container:
        streams = list(container.streams.audio)
        if not streams:
            raise ValueError(f'{Path(path).name} has no audio stream.')
        if not all_streams:
            streams = streams[:1]
        if origin is None:
            origin = (container.start_time or 0) / av.time_base
        first_sample = round(origin * rate) + trim_frames * (rate // FPS)
        length = destination.shape[1]
        resamplers = {stream.index: av.AudioResampler(format='flt', layout=layout, rate=rate)
                      for stream in streams}
        cursors = {stream.index: round(float(stream.start_time * stream.time_base) * rate) - first_sample
                   if stream.start_time is not None else -trim_frames * (rate // FPS) for stream in streams}

        def add(index, frame):
            start = round(frame.pts * frame.time_base * rate) - first_sample if frame.pts is not None else cursors[index]
            stop = start + frame.samples
            cursors[index] = stop
            left, right = max(0, start), min(length, stop)
            if right > left:
                # Packed floats use one plane even for 7.1; read only valid samples, excluding alignment padding.
                packed = np.frombuffer(frame.planes[0], dtype=np.float32, count=frame.samples * destination.shape[0])
                samples = packed.reshape(-1, destination.shape[0]).T[:, left-start:right-start]
                destination[:, left:right] += samples if gain == 1. else samples * gain

        finished = set()
        for packet in container.demux(streams):
            if cancel is not None and cancel.is_set():
                raise RuntimeError('Shot sequence operation cancelled.')
            if checkpoint:
                checkpoint()
            index = packet.stream.index
            if index in finished:
                continue
            for frame in packet.decode():
                for converted in resamplers[index].resample(frame):
                    add(index, converted)
            if cursors[index] >= length:
                finished.add(index)
                if len(finished) == len(streams):
                    break
        for index, resampler in resamplers.items():
            if index not in finished:
                for converted in resampler.resample(None):
                    add(index, converted)


def _audio(clip, cancel, checkpoint=None, *, all_streams=False, layout='stereo', rate=RATE):
    result = np.zeros((CHANNELS[layout], round(clip['frames']*rate/FPS)), dtype=np.float32)
    mix=clip.get('audio_mix',{})
    if mix.get('muted') or (mix.get('_solo_active') and not mix.get('solo')):return result
    gain=10**(max(-60,min(12,float(mix.get('gain_db',0))))/20)*(.1 if mix.get('dimmed') else 1)
    if clip['audio']:
        if mix.get('routing','source')=='source':
            _mix_audio_file(result, clip['path'], clip.get('trim_start', 0), cancel,
                origin=clip.get('start_time', 0), all_streams=all_streams, checkpoint=checkpoint, layout=layout, rate=rate,gain=gain)
        else:
            from types import SimpleNamespace
            from .audio_tracks import speaker_gains
            mono=np.zeros((1,result.shape[1]),dtype=np.float32)
            _mix_audio_file(mono,clip['path'],clip.get('trim_start',0),cancel,origin=clip.get('start_time',0),
                all_streams=all_streams,checkpoint=checkpoint,layout='mono',rate=rate,gain=gain)
            params=SimpleNamespace(**{key:mix.get(key,default) for key,default in
                (('routing','source'),('pan',0),('depth',0),('height',0),('spread',0))})
            result[:]=np.asarray(speaker_gains(params,layout),dtype=np.float32)[:,None]*mono
    return result


def _mix_timeline_audio(audio, strips, cancel, layout='stereo', rate=RATE):
    solo = any(strip.solo for strip in strips)
    for strip in strips:
        if strip.muted or (solo and not strip.solo):
            continue
        start = strip.start_frame * (rate // FPS)
        end = min(audio.shape[1], strip.end_frame * (rate // FPS))
        if start < end:
            gain = 10 ** (max(-60., min(12., strip.gain_db)) / 20) * (.1 if strip.dimmed else 1)
            if strip.routing == 'source':
                _mix_audio_file(audio[:, start:end], strip.media_path, strip.trim_start, cancel,
                                layout=layout, rate=rate, gain=gain)
            else:
                from .audio_tracks import speaker_gains
                mono = np.zeros((1, end-start), dtype=np.float32)
                _mix_audio_file(mono, strip.media_path, strip.trim_start, cancel, layout='mono', rate=rate, gain=gain)
                for channel, level in enumerate(speaker_gains(strip, layout)):
                    if level:
                        audio[channel, start:end] += mono[0] * level
    # One gain adjustment for the whole mix preserves relative levels across cuts.
    peak = max(float(audio.max()), -float(audio.min()))
    if peak > 1:
        audio /= peak


def join_audio(source, destination, amount, mode, side, rate=RATE):
    if amount == 0:return np.concatenate((source,destination),axis=1)
    if mode == 'cut':
        return np.concatenate((source,destination[:,amount:]),axis=1) if side=='destination' else np.concatenate((source[:,:-amount],destination),axis=1)
    alpha = np.linspace(0, 1, amount + 2, dtype=np.float32)[1:-1][None, :]
    mixed = (1 - alpha) * source[:, -amount:] + alpha * destination[:, :amount]
    return np.concatenate((source[:, :-amount], mixed, destination[:, amount:]), axis=1)


def render_sequence(paths, options, output=None, preview=False, cancel=None, progress=None, audio_strips=()):
    """Encode directly to BytesIO for preview, or atomically to a baked WebM."""
    opts=settings(options)
    if not paths:raise ValueError('Add at least one completed shot.')
    report = progress or (lambda percent, stage: None)
    report(0, 'Reading source movies')
    clips=[]
    for index,path in enumerate(paths):
        if path is None and not preview:
            clips.append(dict(frames=opts['_frame_limits'][index], audio=False, bake_gap=True))
        else:
            clips.append(probe(path,cancel))
        report(round(10*(index+1)/len(paths)), 'Reading source movies')
    for index,clip in enumerate(clips):
        starts=opts.get('_trim_starts',[])
        start=max(0,min(clip['frames']-1,int(starts[index]))) if index<len(starts) else 0
        limits=opts.get('_frame_limits',[])
        limit=int(limits[index]) if index<len(limits) else clip['frames']
        ids=opts.get('_shot_ids',range(len(clips)))
        clip['video_crop'] = crop_for(opts, ids[index])
        clip['audio_mix']={**opts.get('source_audio',{}).get(ids[index],{}),'_solo_active':opts.get('source_audio_solo',False)}
        clip['source_frames'] = clip['frames']
        clip['trim_start']=start
        clip['frames']=max(1,min(clip['frames']-start,limit))
    join_options=transitions(opts.get('_shot_ids',range(len(clips))),opts)
    if len(join_options)!=len(clips)-1:raise ValueError('Shot identities must match the source movies.')
    joins,count=overlaps(clips,join_options)
    fmt = FORMATS['webm' if preview else opts.get('bake_format', 'webm')]
    if fmt.video and any(clip.get('bake_gap') for clip in clips):
        from .bake_frames import picture_sources
        sources = picture_sources(clips, joins, opts['_bake_groups'], opts.get('_bake_authoring', []),
                                  opts.get('_bake_previews', {}))
        for clip in clips:
            if clip.get('bake_gap'):
                clip['picture_sources'] = sources
    width,height=opts['width'],opts['height']
    images=_frames(clips[0],width,height,cancel)
    report(10, 'Preparing source audio')
    rate = RATE if preview else int(opts.get('bake_sample_rate', RATE))
    layout = 'stereo' if preview else opts.get('bake_layout', 'stereo')
    audio_options = dict(all_streams=not preview, layout=layout, rate=rate)
    from .source_audio import shifted_strips
    shifted = dict(shifted_strips(clips, joins, [clip['audio_mix'] for clip in clips]))

    def linked_audio(index):
        clip = clips[index]
        if index in shifted:
            return np.zeros((CHANNELS[layout], round(clip['frames']*rate/FPS)), dtype=np.float32)
        return _audio(clip, cancel, **audio_options)

    audio=linked_audio(0)
    report(10+round(10/len(clips)), 'Preparing source audio')
    for clip_index,(clip,amount,join) in enumerate(zip(clips[1:],joins,join_options),2):
        images=_join(images,_frames(clip,width,height,cancel),amount,join['blend'],join['side'])
        audio=join_audio(audio,linked_audio(clip_index - 1),round(amount*rate/FPS),join['blend'],join['side'],rate)
        report(10+round(10*clip_index/len(clips)), 'Preparing source audio')
    # Moved strips use their own placement, independent of picture joins.
    for index, (frame, first, frames) in shifted.items():
        start = round(frame * rate / FPS)
        if start < audio.shape[1]:
            samples = _audio(dict(clips[index], trim_start=first, frames=frames), cancel, **audio_options)
            length = min(samples.shape[1], audio.shape[1] - start)
            audio[:, start:start + length] += samples[:, :length]
    if not preview:
        report(20, 'Mixing timeline audio')
        _mix_timeline_audio(audio, audio_strips, cancel, layout, rate)
        start, end = bake_frame_range(opts, count)
        images = islice(images, start, end + 1)
        audio = audio[:, start * (rate // FPS):(end + 1) * (rate // FPS)]
        count = end - start + 1
    memory=io.BytesIO() if output is None else None
    temporary=None
    if output is not None:
        target=Path(output);target.parent.mkdir(parents=True,exist_ok=True)
        temporary=target.with_name('.'+target.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        if not preview:
            if temporary is None:
                with tempfile.TemporaryDirectory() as directory:
                    encoded = Path(directory) / 'export'
                    write_export(encoded, images, audio, count, opts, cancel, report)
                    result = encoded.read_bytes()
            else:
                write_export(temporary, images, audio, count, opts, cancel, report)
                os.replace(temporary, output)
                result = str(output)
            report(100, 'Complete')
            return result
        with av.open(memory if memory is not None else str(temporary),'w',format='webm') as container:
            video=container.add_stream('libvpx-vp9',rate=FPS)
            video.width=width;video.height=height;video.pix_fmt='yuv420p'
            video.bit_rate=0
            video.options={'crf':str(30 if preview else opts['crf']),'deadline':'realtime' if preview else 'good','cpu-used':'8' if preview else '4'}
            sound=container.add_stream('libopus',rate=RATE)
            sound.layout='stereo';sound.bit_rate=128000
            cursor=0
            def encode_audio(end):
                nonlocal cursor
                while cursor<end:
                    size=min(960,end-cursor)
                    frame=av.AudioFrame.from_ndarray(np.ascontiguousarray(audio[:,cursor:cursor+size]),format='fltp',layout='stereo')
                    frame.sample_rate=RATE;frame.pts=cursor;frame.time_base=Fraction(1,RATE)
                    for packet in sound.encode(frame):container.mux(packet)
                    cursor+=size
            last_progress=20
            report(last_progress, 'Encoding video and audio')
            for index,image in enumerate(images):
                if cancel is not None and cancel.is_set():raise RuntimeError('Shot sequence operation cancelled.')
                frame=av.VideoFrame.from_ndarray(image,format='rgb24')
                frame.pts=index;frame.time_base=Fraction(1,FPS)
                for packet in video.encode(frame):container.mux(packet)
                encode_audio(min(audio.shape[1],round((index+1)*RATE/FPS)))
                percent=20+int(78*(index+1)/count)
                if percent != last_progress:
                    report(percent, 'Encoding video and audio');last_progress=percent
            report(99, 'Finishing WebM')
            encode_audio(audio.shape[1])
            for stream in (video,sound):
                for packet in stream.encode(None):container.mux(packet)
        if temporary is not None:os.replace(temporary,output)
        report(100, 'Complete')
        return memory.getvalue() if memory is not None else str(output)
    finally:
        if temporary is not None:temporary.unlink(missing_ok=True)


def ensure_collection_sequences(root, records):
    """Create one persistent Shot Sequence project per collection, idempotently."""
    existing={r.get('collection') for r in records if r.get('projectType')=='shot_sequence'}
    collections={r.get('collection') for r in records if r.get('collection')}
    added=[]
    for name in sorted(collections-existing):
        ident='shots-'+hashlib.sha256(name.encode()).hexdigest()[:20]
        from .project_paths import metadata, archive
        from .revision_store import save
        path=archive(root,ident)
        meta_path=metadata(root,ident)
        if meta_path.exists():continue
        payload={'app':'ltx-director-director','projectVersion':9,'projectType':'shot_sequence','frames':[], 'shotSequence':dict(DEFAULTS)}
        meta={'id':ident,'name':'Shot Sequence','description':'Completed shots · continuous preview and WebM baking',
              'collection':name,'projectType':'shot_sequence','projectPath':str(path),'tags':[],'status':'','archived':False,'notes':[]}
        save(Path(root),meta,payload,[])
        added.append(meta)
    return added
