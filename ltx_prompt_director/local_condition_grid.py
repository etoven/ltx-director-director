"""Pack native-sized FL2VA conditions independently of the output canvas."""
import math
from dataclasses import replace


def patchable_latents(latents):
    """Retain every encoded cell; edge-pad an odd grid for 2x2 patch packing."""
    import torch.nn.functional as functional
    height,width=latents.shape[-2:]
    if height%2 or width%2:
        latents=functional.pad(latents,(0,width%2,0,height%2,0,0),mode='replicate')
    return latents


def pack_conditions(builder,pipe,packed,grids,times,indices,text_length,video_latents):
    """Insert the actual condition rows ahead of target audio/video rows."""
    import torch
    if not grids:return packed
    if len(grids)!=len(times) or len(grids)!=len(indices):
        raise ValueError('Native keyframe geometry and timeline anchors disagree.')
    positions=packed['img_position_ids'];device=positions.device;dtype=positions.dtype
    count=sum((height//2)*(width//2) for height,width in grids)
    used_before=int(packed['cu_seqlens'][1]);used=used_before+count
    length=builder._aligned_seq_len(used)
    coordinates=torch.zeros((1,length,3),dtype=dtype,device=device)
    coordinates[:,:text_length]=positions[:,:text_length]
    coordinates[:,text_length+count:used]=positions[:,text_length:used_before]
    cursor=text_length
    span=builder._temporal_position_span(int(video_latents.shape[2]))
    for (height,width),time,index in zip(grids,times,indices):
        frame,_=builder._frame_grid(height,width,math.sqrt(height*width))
        rows=frame.shape[0]
        timestamp=time if time is not None else (span-builder._FRAME_RESCALE if index==-1 else 0.)
        coordinates[0,cursor:cursor+rows,0]=float(text_length)+timestamp
        coordinates[0,cursor:cursor+rows,1:]=frame.to(device=device,dtype=dtype)
        cursor+=rows
    tags=torch.full((length,),-1,dtype=packed['token_tags'].dtype,device=device)
    tags[:text_length]=packed['token_tags'][:text_length]
    tags[text_length:text_length+count]=0
    tags[text_length+count:used]=packed['token_tags'][text_length:used_before]
    result={**packed,'seq_len':length,'img_position_ids':coordinates,'token_tags':tags,
            'img_pos':torch.cat((torch.arange(text_length,text_length+count,device=device),packed['img_pos']+count)),
            'audio_pos':packed['audio_pos']+count,
            'cu_seqlens':torch.tensor([0,used,length],device=device,dtype=packed['cu_seqlens'].dtype)}
    if getattr(pipe.dit,'vdn_enabled',False):
        for block in pipe.dit.blocks:
            layout=block.attn.layout
            block.attn.layout=replace(layout,seq_len=used,video_start=layout.video_start+count)
    return result

