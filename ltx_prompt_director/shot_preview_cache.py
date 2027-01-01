"""Preview workfiles and bounded RAM reuse of sources and content-addressed joins.

Only dirty video regions are encoded. Continuous player buffers are assembled by
remuxing cached VP9 packets, with one continuous Opus stream from cached source PCM.
Reusable blocks live in the platform cache; the assembled player buffer lives in RAM.
"""
from __future__ import annotations
from bisect import bisect_right
from collections import OrderedDict
import copy
from dataclasses import dataclass,field
from fractions import Fraction
import hashlib
import io
from pathlib import Path
import threading
import time
import zlib

import av
import numpy as np
from PIL import Image

from .project_archive import materialize_source
from .shot_sequence import FPS, RATE, settings, overlaps, transitions, _frames, _audio, blend_frame
from .shot_workfiles import Workfiles, DEFAULT_ROOT

BLOCK = FPS
SAMPLES = RATE // FPS


def _hash(value):return hashlib.sha256(repr(value).encode()).hexdigest()


def _check(cancel):
    if cancel is not None and cancel.is_set():raise RuntimeError('Shot sequence operation cancelled.')


def source_identity(shot):
    if not shot.media_path:return ('placeholder',shot.id,shot.name)
    digest=getattr(shot,'_media_digest','')
    archive=getattr(shot,'_archive_source',None)
    if digest:return ('verified-render-digest-v2',digest)
    if archive:return ('archive',*archive)
    path=Path(shot.media_path)
    try:
        stat=path.stat()
        return (str(path.resolve()),stat.st_size,stat.st_mtime_ns)
    except FileNotFoundError:return ('placeholder', shot.id, shot.name)
    except OSError:return (str(path),None)


@dataclass(frozen=True)
class Part:
    start: int
    frames: tuple
    key: str


@dataclass
class Plan:
    sources: dict
    parts: list
    count: int
    width: int
    height: int
    signature: tuple
    starts: tuple
    missing: frozenset
    audio_frames: tuple=()
    audio_settings: dict=field(default_factory=dict)
    shot_sources: dict=field(default_factory=dict)

    def part_index(self, frame):
        return max(0, bisect_right(self.starts, frame) - 1)

    def pending_frame(self, frame):
        if not self.parts:
            return False
        part = self.parts[self.part_index(frame)]
        entry = part.frames[min(len(part.frames) - 1, max(0, frame - part.start))]

        def missing(entry):
            if entry[0] == 'source':
                return entry[1] in self.missing
            return missing(entry[5]) or missing(entry[6])
        return missing(entry)


class PreviewPriority:
    """A fresh scrub or playback request replaces queued work near the old position."""
    def __init__(self):
        self._lock = threading.Lock()
        self._targets = ()

    def request(self, frame=None, ahead=None):
        with self._lock:
            exact = ((frame, True),) if frame is not None else ()
            nearby = ((ahead, False),) if ahead is not None else ()
            self._targets = exact + nearby

    def take(self):
        with self._lock:
            if self._targets:
                target, *remaining = self._targets
                self._targets = tuple(remaining)
                return target
            return None


def _shape(frame):
    if frame[0]=='source':return frame[:2]
    return frame[:3]+(frame[4],_shape(frame[5]),_shape(frame[6]))


def make_plan(shots,options):
    from .local_sequence_crop import crop_for
    opts=settings(options)
    width, height = opts['width'], opts['height']
    # Limit the working preview to a 1280×720 landscape canvas or its
    # portrait equivalent. The bake and project dimensions are independent.
    max_width, max_height = (1280, 720) if width >= height else (720, 1280)
    scale = min(1.0, max_width / width, max_height / height)
    width, height = (max(2, round(size * scale / 2) * 2) for size in (width, height))
    sources={};clips=[];missing=set()
    for shot in shots:
        count=max(1,round(shot.duration*FPS))
        start=max(0,int(shot.trim_start or 0))
        full_count=max(start+count,int(shot.media_duration_frames or 0))
        identity=source_identity(shot)
        key=_hash((identity,full_count,width,height))
        source=copy.copy(shot);source.duration=full_count/FPS;source.trim_start=0
        source._video_crop = crop_for(opts, shot.id)
        if source._video_crop:
            key = _hash(('crop-v1', key, source._video_crop))
        sources[key]=source
        if identity[0]=='placeholder':missing.add(key)
        clips.append({'frames':count,'key':key,'trim_start':start,'source_frames':full_count,'shot_id':shot.id})
    join_options=transitions([shot.id for shot in shots],opts)
    joins,count=overlaps(clips,join_options)
    from .source_audio import shifted_strips
    mixes = [opts.get('source_audio', {}).get(clip['shot_id'], {}) for clip in clips]
    shifted = dict(shifted_strips(clips, joins, mixes))
    def recipes(audio=False):
        frames=[]
        for index,clip in enumerate(clips):
            destination=[('source',clip['key'],clip['trim_start']+i)+((clip['shot_id'],) if audio else ()) for i in range(clip['frames'])]
            if audio and index in shifted:
                destination = [('silence',)] * clip['frames']
            amount=joins[index-1] if index else 0
            join=join_options[index-1] if index else None
            if not amount:frames+=destination
            elif join['blend']=='cut':
                if join['side']=='destination':
                    frames.extend(destination[amount:])
                else:
                    frames[-amount:] = destination
            else:
                tail = frames[-amount:]
                mixed = [('blend', join['blend'], 'source', i + 1, amount + 1,
                          tail[i], destination[i]) for i in range(amount)]
                frames[-amount:] = mixed
                frames.extend(destination[amount:])
        return frames
    frames=recipes()
    audio_frames = recipes(True)
    for index, (start, first, length) in shifted.items():
        clip = clips[index]
        for offset in range(min(length, count - start)):
            frame = ('source', clip['key'], first + offset, clip['shot_id'])
            audio_frames[start + offset] = ('mix', audio_frames[start + offset], frame)
    audio_frames = tuple(audio_frames)
    parts=[];start=0
    while start<len(frames):
        first=frames[start];shape=_shape(first)
        anchor=first[2] if first[0]=='source' else first[3]-1
        end=min(len(frames),start+BLOCK-anchor%BLOCK)
        for i in range(start+1,end):
            if _shape(frames[i])!=shape:end=i;break
        block=tuple(frames[start:end]);key=_hash((width,height,block))
        parts.append(Part(start,block,key));start=end
    audio_settings=copy.deepcopy(opts.get('source_audio',{}))
    if opts.get('source_audio_solo'):audio_settings['__solo__']=True
    signature=tuple((part.key,len(part.frames)) for part in parts)
    if audio_settings:
        # Audio settings belong to shot IDs. The same video may appear twice
        # with different gain, mute or solo assignments.
        signature += (('source-audio', _hash((audio_settings, tuple(
            (clip['shot_id'], clip['frames']) for clip in clips)))),)
    return Plan(sources, parts, count, width, height, signature,
                tuple(part.start for part in parts),
                frozenset(missing),audio_frames,audio_settings,
                {clip['shot_id']:clip['key'] for clip in clips})


def _encode(images,width,height,cancel):
    memory=io.BytesIO()
    with av.open(memory,'w',format='webm') as container:
        video=container.add_stream('libvpx-vp9',rate=FPS)
        video.width=width;video.height=height;video.pix_fmt='yuv420p';video.bit_rate=0
        video.codec_context.thread_count = 2
        video.options={'crf':'30','deadline':'realtime','cpu-used':'8'}
        for index,image in enumerate(images):
            _check(cancel)
            frame=av.VideoFrame.from_ndarray(image,format='rgb24')
            frame.pts=index;frame.time_base=Fraction(1,FPS)
            for packet in video.encode(frame):container.mux(packet)
        for packet in video.encode(None):container.mux(packet)
    return memory.getvalue()


def audio_peaks(pcm,bins=384):
    """Peak envelopes retain quiet sounds and short transients without normalization."""
    count=min(bins,pcm.shape[1])
    if not count:return []
    mono=np.max(np.abs(pcm),axis=0)
    return [min(1.0,float(np.max(part))) for part in np.array_split(mono,count)]


class PreviewCache:
    def __init__(self,max_bytes=128*1024*1024,root=DEFAULT_ROOT,max_disk_bytes=2*1024**3):
        self.max_bytes=max_bytes;self._entries=OrderedDict();self._bytes=0
        self._lock=threading.RLock()
        self.workfiles=Workfiles(root,max_disk_bytes)
        self.stats=dict(source_builds=0,region_builds=0,region_hits=0,assemblies=0)

    @property
    def byte_size(self):
        with self._lock:return self._bytes

    @staticmethod
    def size(value):
        if isinstance(value,bytes):return len(value)
        return sum(map(len,value['blocks']))+len(value['audio'])+sum(map(len,value['thumbs']))

    def memory_get(self,key):
        with self._lock:
            entry=self._entries.get(key)
            if entry is not None:self._entries.move_to_end(key);return entry[0]

    def contains(self,key):
        with self._lock:
            return key in self._entries or self.workfiles.contains_known(key)

    def get(self,key):
        # Disk access is exclusively used by compositor workers. The GUI queries
        # metadata through contains()/memory_get(), never large preview files.
        value=self.memory_get(key)
        if value is not None:return value
        value=self.workfiles.read(key)
        if value is not None:self._remember(key,value,self.size(value))
        return value

    def _remember(self,key,value,size):
        with self._lock:
            previous=self._entries.pop(key,None)
            if previous:self._bytes-=previous[1]
            if size>self.max_bytes:return
            self._entries[key]=(value,size);self._bytes+=size
            while self._bytes>self.max_bytes:
                _,(_,removed)=self._entries.popitem(last=False);self._bytes-=removed

    def put(self,key,value,size):
        self.workfiles.write(key,value)
        self._remember(key,value,size)

    def coverage(self,plan):
        return [(p.start/FPS,(p.start+len(p.frames))/FPS,self.contains(('region',p.key))) for p in plan.parts]

    def thumbnails(self,plan):
        return {key:(source['thumbs'],source.get('peaks',[])) for key in plan.sources if (source:=self.memory_get(('source',key))) is not None}

    def _source(self,key,plan,cancel,notify=None,checkpoint=None):
        cached=self.get(('source',key))
        if cached is not None:
            if 'peaks' not in cached or not cached['peaks']:
                cached['peaks']=audio_peaks(np.frombuffer(zlib.decompress(cached['audio']),dtype=np.float32).reshape(2,-1))
                self.put(('source',key),cached,self.size(cached))
            if notify:notify(key,cached['thumbs'],cached['peaks'])
            return cached
        _check(cancel)
        shot=plan.sources[key]
        if source_identity(shot)[0] == 'placeholder':
            info=dict(path='',frames=max(1,round(shot.duration*FPS)),audio=False,start_time=0,placeholder=True,name='Waiting for video · '+shot.name)
        else:
            path=materialize_source(shot)
            with av.open(path) as container:
                first=next(container.decode(video=0),None)
                if first is None:raise ValueError(f'{shot.name} has no decodable video frames.')
                info=dict(path=path,frames=max(1,round(shot.duration*FPS)),audio=bool(container.streams.audio),start_time=first.time or 0)
        info['video_crop'] = shot._video_crop
        blocks=[];batch=[];thumbs=[]
        for image in _frames(info,plan.width,plan.height,cancel):
            batch.append(image)
            if len(batch)==BLOCK:
                identity=('source-block',key,len(blocks))
                encoded=self.get(identity)
                if encoded is None:
                    encoded=_encode(batch,plan.width,plan.height,cancel)
                    self.put(identity,encoded,len(encoded))
                blocks.append(encoded)
                memory=io.BytesIO()
                thumb=Image.fromarray(batch[len(batch)//2]);thumb.thumbnail((120,72));thumb.save(memory,format='JPEG',quality=75)
                thumbs.append(memory.getvalue());batch=[]
                if checkpoint:
                    checkpoint()
        if batch:
            identity=('source-block',key,len(blocks))
            encoded=self.get(identity)
            if encoded is None:
                encoded=_encode(batch,plan.width,plan.height,cancel)
                self.put(identity,encoded,len(encoded))
            blocks.append(encoded)
            memory=io.BytesIO();thumb=Image.fromarray(batch[len(batch)//2]);thumb.thumbnail((120,72));thumb.save(memory,format='JPEG',quality=75);thumbs.append(memory.getvalue())
        pcm=_audio(info,cancel,checkpoint);peaks=audio_peaks(pcm)
        audio=zlib.compress(pcm.tobytes(),1)
        result=dict(blocks=blocks,audio=audio,thumbs=thumbs,peaks=peaks,frames=info['frames'])
        with self._lock:
            for index in range(len(blocks)):
                old=self._entries.pop(('source-block',key,index),None)
                if old:self._bytes-=old[1]
        self.workfiles.write_strip(key, thumbs, peaks)
        self.put(('source',key),result,sum(map(len,blocks))+len(audio)+sum(map(len,thumbs)))
        for index in range(len(blocks)):self.workfiles.remove(('source-block',key,index))
        self.stats['source_builds']+=1
        if notify:notify(key,thumbs,peaks)
        return result

    def preview_frame(self,plan,frame,cancel=None):
        """Decode only the contributing source frames, before any cache rebuild."""
        _check(cancel)
        if not plan.parts:return None
        frame=max(0,min(plan.count-1,int(frame)))
        if plan.pending_frame(frame):return None
        part=plan.parts[plan.part_index(frame)]
        paths={}
        def image(entry):
            _check(cancel)
            if entry[0]=='source':
                _,key,offset=entry
                identity=('playhead-frame',key,offset)
                pixels=self.memory_get(identity)
                if pixels is None:
                    if key not in paths:paths[key]=materialize_source(plan.sources[key])
                    pixels=next(_frames(dict(path=paths[key],trim_start=offset,frames=1,video_crop=plan.sources[key]._video_crop),
                        plan.width,plan.height,cancel,seek=True))
                    self._remember(identity,pixels,pixels.nbytes)
                return pixels
            _,mode,side,numerator,denominator,left,right=entry
            return blend_frame(image(left),image(right),numerator/denominator,mode,side)
        pixels=image(part.frames[frame-part.start])
        return plan.width,plan.height,pixels.tobytes()

    def build(self,plan,cancel=None,progress=None,region_ready=None,thumbnails=None,partial=None,
              priority=None, focused=None):
        report=progress or (lambda *_:None)
        local_sources = OrderedDict()
        videos = []
        priority_regions = {}
        last_publish = time.monotonic()
        focused_index = None
        published_frames = 0

        def native_block(part):
            first = part.frames[0]
            if first[0] != 'source' or first[2] % BLOCK:
                return None
            _, key, offset = first
            length = round(plan.sources[key].duration * FPS)
            if len(part.frames) != min(BLOCK, length - offset):
                return None
            if all(entry == ('source', key, offset + i) for i, entry in enumerate(part.frames)):
                return key, offset // BLOCK

        def service_priority():
            nonlocal focused_index
            if priority is None or (target := priority.take()) is None:
                return
            frame, present = target
            _check(cancel)
            index = plan.part_index(frame)
            part = plan.parts[index]
            if (present and index == focused_index) or plan.pending_frame(frame):
                return
            data = videos[index] if index < len(videos) else priority_regions.get(index)
            if data is None:
                data = self.get(('region', part.key))
            if data is None:
                blocks = {}
                paths = {}

                def direct(entry):
                    if entry[0] == 'source':
                        _, key, offset = entry
                        block = offset // BLOCK
                        if (key, block) not in blocks:
                            shot = plan.sources[key]
                            if key not in paths:
                                paths[key] = materialize_source(shot)
                            start = block * BLOCK
                            count = min(BLOCK, max(1, round(shot.duration * FPS) - start))
                            info = dict(path=paths[key], frames=count, trim_start=start, video_crop=shot._video_crop)
                            blocks[key, block] = list(_frames(info, plan.width, plan.height, cancel, seek=True))
                        return blocks[key, block][offset % BLOCK]
                    _, mode, side, numerator, denominator, left, right = entry
                    return blend_frame(direct(left), direct(right), numerator / denominator, mode, side)

                # Mixed parts can include an unavailable neighboring shot.
                # Leave those for the normal placeholder path.
                if any(plan.pending_frame(part.start + i) for i in range(len(part.frames))):
                    return
                native = native_block(part)
                if native:
                    key, block = native
                    cached = local_sources.get(key) or self.memory_get(('source', key))
                    data = cached['blocks'][block] if cached else self.get(('source-block', key, block))
                if data is None:
                    data = _encode((direct(entry) for entry in part.frames), plan.width, plan.height, cancel)
                    self.stats['region_builds'] += 1
                    if native:
                        self.put(('source-block', *native), data, len(data))
                self.put(('region', part.key), data, len(data))
            if index >= len(videos):
                priority_regions[index] = data
                if len(priority_regions) > 8:
                    del priority_regions[next(iter(priority_regions))]
            if region_ready:
                region_ready(index)
            if focused and present:
                with av.open(io.BytesIO(data)) as media:
                    frames = tuple(f.to_ndarray(format='rgb24').tobytes() for f in media.decode(video=0))
                focused_index = index
                focused(part.start, plan.width, plan.height, frames)

        def source(key):
            if key not in local_sources:
                # Keep only the sources needed by the current region; the LRU is
                # bounded independently of the current assembled player buffer.
                local_sources[key]=self._source(key,plan,cancel,thumbnails,service_priority)
                while len(local_sources)>4:local_sources.popitem(last=False)
            local_sources.move_to_end(key)
            return local_sources[key]
        def get_image(frame,decoded):
            if frame[0]=='source':
                _,key,index=frame;block=index//BLOCK
                identity=(key,block)
                if identity not in decoded:
                    with av.open(io.BytesIO(source(key)['blocks'][block])) as container:
                        decoded[identity]=[f.to_ndarray(format='rgb24') for f in container.decode(video=0)]
                return decoded[identity][index%BLOCK]
            _,mode,side,numerator,denominator,a,b=frame
            return blend_frame(get_image(a,decoded),get_image(b,decoded),numerator/denominator,mode,side)
        try:
            _check(cancel)
            if not plan.parts:raise ValueError('Add at least one completed shot.')
            assembled_key = ('assembled', plan.signature)
            cached = self.memory_get(assembled_key)
            if cached is not None:
                report(100, 'Ready')
                return cached
            report(0,'Updating cached sequence')
            for index,part in enumerate(plan.parts):
                _check(cancel)
                service_priority()
                data = priority_regions.pop(index, None) or self.get(('region',part.key))
                if data is None:
                    native = native_block(part)
                    if native:
                        key, block = native
                        data = source(key)['blocks'][block]
                        priority_regions.pop(index, None)
                    if data is None:
                        decoded={}
                        data=_encode((get_image(f,decoded) for f in part.frames),plan.width,plan.height,cancel)
                        self.stats['region_builds']+=1
                    self.put(('region',part.key),data,len(data))
                else:self.stats['region_hits']+=1
                videos.append(data)
                if region_ready:region_ready(index)
                report(round(95*(index+1)/max(1,len(plan.parts))),'Updating cached sequence')
                now=time.monotonic()
                end_frame = part.start + len(part.frames)
                if (partial and index < len(plan.parts) - 1 and now - last_publish >= 1.5
                        and end_frame >= max(FPS, published_frames * 2)):
                    # Each prefix remuxes all earlier packets and encodes their
                    # audio again. Grow geometrically to bound that extra work.
                    partial(self.assemble(plan, videos, cancel, source), end_frame)
                    published_frames = end_frame
                    last_publish = time.monotonic()
            report(99,'Linking cached video and audio')
            data=self.assemble(plan,videos,cancel,source)
            _check(cancel)
            # Share the existing bounded LRU rather than retaining an
            # unbounded second copy of large player buffers.
            if len(data) <= self.max_bytes // 4:
                self._remember(assembled_key, data, len(data))
            report(100,'Ready')
            return data
        except RuntimeError:
            if cancel is not None and cancel.is_set():return None
            raise

    def assemble(self,plan,videos,cancel,source):
        """Remux video without re-encoding; encode cached PCM as continuous Opus."""
        memory=io.BytesIO();audio_arrays=OrderedDict()
        def samples(frame):
            if frame[0] == 'silence':
                return np.zeros((2, SAMPLES), dtype=np.float32)
            if frame[0] == 'mix':
                return samples(frame[1]) + samples(frame[2])
            if frame[0]=='source':
                _,key,index,*ident=frame
                if key not in audio_arrays:
                    item=source(key)
                    audio_arrays[key]=np.frombuffer(zlib.decompress(item['audio']),dtype=np.float32).reshape(2,-1)
                    while len(audio_arrays)>4:audio_arrays.popitem(last=False)
                audio_arrays.move_to_end(key)
                pcm=audio_arrays[key][:,index*SAMPLES:(index+1)*SAMPLES]
                if ident:
                    from .source_audio import apply_mix
                    pcm=apply_mix(pcm,{**plan.audio_settings.get(ident[0],{}),'_solo_active':plan.audio_settings.get('__solo__',False)})
                return pcm
            _, _, _, numerator, denominator, left, right = frame
            alpha = (np.arange(SAMPLES, dtype=np.float32) + (numerator - 1) * SAMPLES + 1) / (
                (denominator - 1) * SAMPLES + 1)
            return (1 - alpha) * samples(left) + alpha * samples(right)
        with av.open(io.BytesIO(videos[0])) as template,av.open(memory,'w',format='webm') as output:
            video=output.add_stream_from_template(template.streams.video[0])
            sound=output.add_stream('libopus',rate=RATE);sound.layout='stereo';sound.bit_rate=128000
            audio_cursor=0
            for part,data in zip(plan.parts,videos):
                _check(cancel)
                with av.open(io.BytesIO(data)) as block:
                    packets=[p for p in block.demux(video=0) if p.size and p.pts is not None]
                    for index,packet in enumerate(packets):
                        packet.stream=video;packet.pts=part.start+index;packet.dts=packet.pts
                        packet.time_base=Fraction(1,FPS);packet.duration=1
                        output.mux(packet)
                pcm=np.concatenate([samples(f) for f in (plan.audio_frames[part.start:part.start+len(part.frames)] if plan.audio_frames else part.frames)],axis=1)
                cursor=0
                while cursor<pcm.shape[1]:
                    size=min(960,pcm.shape[1]-cursor)
                    frame=av.AudioFrame.from_ndarray(np.ascontiguousarray(pcm[:,cursor:cursor+size]),format='fltp',layout='stereo')
                    frame.sample_rate=RATE;frame.pts=audio_cursor;frame.time_base=Fraction(1,RATE)
                    for packet in sound.encode(frame):output.mux(packet)
                    cursor+=size;audio_cursor+=size
            for packet in sound.encode(None):output.mux(packet)
        self.stats['assemblies']+=1
        return memory.getvalue()
