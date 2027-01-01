"""Linked rendered soundtracks displayed with independent NLA audio strips."""
import copy
import math
from types import SimpleNamespace
from .audio_tracks import AudioClip,speaker_gains

MIX_FIELDS=('lane','muted','solo','gain_db','routing','pan','depth','height','spread','dimmed')


def mix_values(clip):
    values = {key: getattr(clip, key) for key in MIX_FIELDS}
    if hasattr(clip, '_source_origin_frame'):
        values['offset_frames'] = clip.start_frame - clip._source_origin_frame
        values['in_delta'] = clip.trim_start - clip._source_in
        values['out_delta'] = clip.trim_start + clip.duration_frames - clip._source_out
    return values


def source_window(start, first, end, total, mix):
    """Map audio edits relative to the original picture window."""
    origin = max(0, start + int(mix.get('offset_frames', 0)))
    left = min(total - 1, max(0, first + int(mix.get('in_delta', 0))))
    right = max(left + 1, min(total, end + int(mix.get('out_delta', 0))))
    return origin, left, right - left


def shifted_strips(clips, joins, mixes):
    """Offsets follow the shot when its neighbors or transitions change."""
    start = 0
    for index, (clip, mix) in enumerate(zip(clips, mixes)):
        if index:
            start -= joins[index - 1]
        if any(mix.get(key) for key in ('offset_frames', 'in_delta', 'out_delta')):
            first = clip['trim_start']
            yield index, source_window(start, first, first + clip['frames'], clip['source_frames'], mix)
        start += clip['frames']



def sync_source_strips(panel,timeline):
    configs=timeline._options.get('source_audio',{})
    result=[]
    for index,(shot,span) in enumerate(zip(timeline._shots,timeline.clips)):
        if not shot.media_path:continue
        total=max(span['source_frames'],span['source_end'])
        cfg=configs.get(shot.id,{})
        clip=AudioClip(shot.name+' · rendered audio',shot.media_path,total/24,
            start_frame=round(span['start']*24),trim_start=span['source_start'],
            duration_frames=span['source_end']-span['source_start'],
            id='source-audio:'+shot.id,peaks=list(span.get('source_peaks') or span.get('peaks',[])))
        for key in MIX_FIELDS:
            if key in cfg:setattr(clip,key,cfg[key])
        clip.lane=max(0,int(cfg.get('lane',3+index%2)))
        clip._source_origin_frame = clip.start_frame
        clip._source_in = clip.trim_start
        clip._source_out = clip.trim_start + clip.duration_frames
        clip.start_frame, clip.trim_start, clip.duration_frames = source_window(
            clip.start_frame, clip._source_in, clip._source_out, total, cfg)
        clip._source_segment=copy.copy(shot);clip._source_shot_id=shot.id;clip._source_original=mix_values(clip)
        clip._overlap_frames=round(span['overlap']*24)
        clip._out_overlap_frames=round(timeline.clips[index+1]['overlap']*24) if index+1<len(timeline.clips) else 0
        result.append(clip)
    panel.source_clips=result
    panel.update_extent()


def persist_source_strips(panel):
    changed={clip._source_shot_id:mix_values(clip) for clip in panel.source_clips
             if mix_values(clip)!=clip._source_original}
    if not changed:return False
    settings=copy.deepcopy(panel.owner.shot_sequence_settings)
    settings.setdefault('source_audio',{}).update(changed)
    panel.owner.shot_sequence_settings=settings
    panel.owner.shot_sequence_panel.refresh()
    return True


def apply_mix(pcm,config,layout='stereo'):
    """Apply mix placement to already decoded PCM; used by live audition/cache."""
    import numpy as np
    if config.get('muted') or (config.get('_solo_active') and not config.get('solo')):
        return np.zeros_like(pcm)
    gain=10**(max(-60,min(12,float(config.get('gain_db',0))))/20)*(.1 if config.get('dimmed') else 1)
    if config.get('routing','source')=='source':return pcm*gain
    params=SimpleNamespace(routing=config.get('routing','source'),pan=config.get('pan',0),
        depth=config.get('depth',0),height=config.get('height',0),spread=config.get('spread',0))
    mono=pcm.sum(axis=0)/math.sqrt(pcm.shape[0])
    return np.asarray(speaker_gains(params,layout),dtype=np.float32)[:,None]*mono[None,:]*gain


def sequence_solo(owner,shots):
    configs=owner.shot_sequence_settings.get('source_audio',{})
    return (any(configs.get(shot.id,{}).get('solo',False) for shot in shots) or
            (owner.audio_panel.enabled.isChecked() and any(c.solo for c in owner.audio_panel.clips)))
