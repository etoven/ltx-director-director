import copy
import os
from types import SimpleNamespace

import pytest
from ltx_prompt_director.local_conditioning import video_references
from ltx_prompt_director.models import Segment


def test_timeline_media_precedes_panel_references_and_preserves_timing():
    segments=[Segment('Opening','/opening.png','',role='start',duration=3),
              Segment('Action','','',kind='text',duration=1),
              Segment('Source clip','/clip.mp4','',kind='video',duration=4,trim_start=48),
              Segment('Ending','/ending.png','',role='end',duration=2)]
    panel=[dict(name='Identity',image='data:image/png;base64,example',role='identity'),
           dict(kind='video',path='/voice.mp4',audio_path='/voice.wav',audio_only=True)]
    before=copy.deepcopy([s.to_dict() for s in segments]);original=copy.deepcopy(panel)
    refs=video_references(segments,panel,15)
    assert [r.get('path') for r in refs[:3]]==['/opening.png','/clip.mp4','/ending.png']
    assert [r['timeline_time'] for r in refs[:3]]==[0,4,10]
    assert refs[1]['start']==2 and refs[1]['duration']==4
    assert refs[3]['name']=='Identity' and refs[4]['kind']=='audio' and refs[4]['path']=='/voice.wav'
    assert before==[s.to_dict() for s in segments] and original==panel


def test_out_of_range_conditioning_is_not_silently_discarded():
    with pytest.raises(ValueError,match='beyond'):
        video_references([Segment('Ending','/last.png','',role='end',duration=15)],[],5)


def test_video_conditioning_keeps_every_frame_and_uses_bounded_tiles():
    from unittest.mock import Mock
    from ltx_prompt_director.local_conditioning import configure_video_conditioning_encoder
    encode=Mock();encoder=type('MiniMaxH3Unit_ReferenceEncoder',(),{})()
    encode_ref=Mock(side_effect=lambda pipe,frames,*args:('rows',7,2,2,frames))
    encoder._encode_video_ref=encode_ref
    pipe=SimpleNamespace(video_vae=SimpleNamespace(encode_video=encode),units=[encoder])
    configure_video_conditioning_encoder(pipe,[dict(kind='video',timeline_time=0)])
    pipe.video_vae.encode_video('video',dtype='bf16',process_image=False)
    encode.assert_called_with('video',dtype='bf16',process_image=False,tiled=True,tile_size=128,tile_overlap=64)
    pipe.video_vae.encode_video('image',dtype='bf16',process_image=True)
    encode.assert_called_with('image',dtype='bf16',process_image=True)
    frames=list(range(23))
    result=encoder._encode_video_ref(pipe,frames,22,32,1024)
    padded=encode_ref.call_args.args[1]
    assert padded[:23]==frames and len(padded)==39 and padded[23:]==[22]*16
    assert encode_ref.call_args.args[2]==39
    assert result[4]==frames
    assert encoder._trim_reference_video_length(pipe,39)==39
    with pytest.raises(ValueError,match='padded'):encoder._trim_reference_video_length(pipe,23)


@pytest.mark.parametrize('count',[1,4,5,22,23,24,35,48,360])
def test_video_padding_never_discards_source_frames(count):
    from ltx_prompt_director.local_conditioning import pad_video_conditioning_frames
    frames=list(range(count));padded=pad_video_conditioning_frames(frames)
    assert padded[:count]==frames and frames==list(range(count))
    assert len(padded)>=max(5,count) and len(padded)%17==5
    assert all(frame==frames[-1] for frame in padded[count:])


@pytest.mark.parametrize('output_frames', [345, 362])
def test_outgoing_11_frame_blend_uses_output_token_grid(output_frames):
    import numpy as np
    from ltx_prompt_director.local_conditioning import blend_token_window, outgoing_conditioning_grid

    scale = 5 / 3
    local_starts = np.array([0, 1, 5, 9, 13, 17, 18])
    start = output_frames - 11
    origin, prefix = outgoing_conditioning_grid({'timeline_time': start / 24})
    assert origin % 17 == 0 and origin + prefix == start
    chosen = blend_token_window(local_starts * scale, prefix, 11, scale)
    assert (origin + local_starts[chosen]).tolist() == [output_frames - 13, output_frames - 9, output_frames - 5, output_frames - 4]
    # Include the token crossing the start: it contains the next clip's
    # opening frames, despite starting in repeated prefix padding.
    assert origin + local_starts[chosen][0] <= start
    short = blend_token_window(local_starts * scale, 21, 1, scale)
    assert local_starts[short].tolist() == [18]


def test_memory_allowance_counts_video_temporal_rows():
    from ltx_prompt_director.local_conditioning import reference_token_budget
    image=reference_token_budget([dict(kind='image')],960,544,362)
    short=reference_token_budget([dict(kind='video',duration=2)],960,544,362)
    long=reference_token_budget([dict(kind='video',duration=15)],960,544,362)
    assert image==4096 and long>short>=image
    assert long>9*image


@pytest.mark.skipif(os.environ.get('DIRECTOR_TEST_ML')!='1',reason='Private ML runtime CPU test')
def test_fl2va_native_condition_lane_consumes_all_video_frames_and_keeps_keyframes():
    import torch
    from PIL import Image
    from diffsynth.pipelines.minimax_h3_audio_video import (
        MiniMaxH3Pipeline, MiniMaxH3Unit_KeyframeEncoder, MiniMaxH3Unit_PackedSequenceBuilder)
    from diffsynth.diffusion.base_pipeline import PipelineUnitRunner
    from ltx_prompt_director.local_conditioning import install_fl2va_video_conditioning
    from ltx_prompt_director.local_model_cache import job_scope

    encoder = MiniMaxH3Unit_KeyframeEncoder()
    builder = MiniMaxH3Unit_PackedSequenceBuilder()
    encoded = []

    def encode(tensor, **options):
        encoded.append((tensor.clone(), options))
        count = 1 if options.get('process_image') else (tensor.shape[2]-5)//17*5+2
        return torch.ones(1,24,count,4,4)

    pipe = MiniMaxH3Pipeline(device='cpu', torch_dtype=torch.float32)
    pipe.units = [encoder, builder]
    pipe.video_vae = SimpleNamespace(encode_video=encode)
    pipe.dit = SimpleNamespace(vdn_enabled=False)
    pipe.load_models_to_device = lambda names: None
    frames = [Image.new('RGB', (64,64), (index*9,0,0)) for index in range(24)]
    segment = dict(name='Previous block',timeline_time=0,duration=1)
    inputs = dict(keyframes=[Image.new('RGB',(64,64),'blue')],keyframe_indices=[-1],
                  video_latents=torch.zeros(1,24,27,4,4),audio_latents=torch.zeros(2,32,100),
                  height=64,width=64,rand_device='cpu',seed=5,cfg_scale=1)
    prompt = dict(prompt_embeds=torch.zeros(11,8),text_token_tags=torch.ones(11,dtype=torch.long))
    runner = PipelineUnitRunner()
    with job_scope(pipe):
        install_fl2va_video_conditioning(pipe, [(segment,frames)], lambda *args,**kwargs:None,
            image_conditions=[(dict(name='Group 2 checkpoint', timeline_time=3.67, role='start'), Image.new('RGB',(64,64),'green'))])
        inputs, positive, negative = runner(encoder, pipe, inputs, prompt.copy(), {})
        inputs, positive, negative = runner(builder, pipe, inputs, positive, negative)
        assert len(encoded) == 3
        video, options = encoded[2]
        assert video.shape[2] == 39 and options['tiled']
        assert video[0,0,23,0,0] != video[0,0,0,0,0]
        assert torch.equal(video[:,:,24:], video[:,:,23:24].expand(-1,-1,15,-1,-1))
        assert inputs['keyframe_cond_anchor'].shape == (14*4,96)
        packed = positive['packed']
        positions = packed['img_position_ids'][0,packed['img_pos'][:14*4],0]
        assert torch.all(positions[:4] > 11)
        assert torch.all(positions[4:8] == 11 + 3.67*24*builder._FRAME_RESCALE)
        assert torch.all(positions[8:12] == 11)
        assert positions[-1] == 11 + 23*builder._FRAME_RESCALE
        assert 'ref_blocks' not in inputs and 'retake_video' not in inputs
    assert 'process' not in vars(encoder) and 'process' not in vars(builder)


@pytest.mark.skipif(os.environ.get('DIRECTOR_TEST_ML')!='1',reason='Private ML runtime CPU test')
def test_packaged_vae_converters_accept_lazy_disk_mappings():
    from ltx_prompt_director.local_h3_quant import video_vae_keys, audio_vae_keys
    class LazyWeights:
        def __iter__(self):return iter(('latents_mean','latents_std'))
        def __getitem__(self,key):raise AssertionError('Normalization metadata must not be loaded.')
    assert video_vae_keys(LazyWeights())=={}
    assert audio_vae_keys(LazyWeights())=={}


@pytest.mark.skipif(os.environ.get('DIRECTOR_TEST_ML')!='1',reason='Private ML runtime CPU test')
def test_ref2va_timeline_coordinates_match_target_grid_and_preserve_panel_refs():
    import torch
    from diffsynth.pipelines.minimax_h3_audio_video import MiniMaxH3Unit_PackedSequenceBuilder
    from ltx_prompt_director.local_conditioning import install_timeline_positions
    builder=MiniMaxH3Unit_PackedSequenceBuilder()
    pipe=SimpleNamespace(units=[builder],device='cpu')
    video=torch.zeros(1,24,12,4,6);audio=torch.zeros(2,32,82)
    blocks=[dict(kind='image',latent_t=1,latent_h=4,latent_w=6),
            dict(kind='video',latent_t=7,latent_h=4,latent_w=6,ref_audio_t=0,prepared_frames=list(range(12))),
            dict(kind='image',latent_t=1,latent_h=4,latent_w=6)]
    kwargs=dict(ref_blocks=blocks,text_token_tags=torch.ones(11,dtype=torch.long))
    baseline=builder.process(pipe,torch.zeros(11,8),video,audio,**kwargs)['packed']
    events=[]
    install_timeline_positions(pipe,[dict(name='End',timeline_time=1.5),dict(name='Clip',timeline_time=.5),dict(name='Style')],
        lambda kind,**data:events.append(data))
    result=builder.process(pipe,torch.zeros(11,8),video,audio,**kwargs)['packed']
    positions=result['img_position_ids'];ids=result['img_pos'];target_rows=12*6
    origin=positions[0,ids[-target_rows],0]
    assert torch.all(positions[0,ids[:6],0]==origin+36*builder._FRAME_RESCALE)
    expected=origin+12*builder._FRAME_RESCALE+builder._video_t_grid(7,0).clamp(max=11*builder._FRAME_RESCALE).repeat_interleave(6)
    assert torch.equal(positions[0,ids[6:48],0],expected)
    assert torch.equal(positions[0,ids[48:54]],baseline['img_position_ids'][0,ids[48:54]])
    assert torch.equal(positions[0,ids[-target_rows:]],baseline['img_position_ids'][0,ids[-target_rows:]])
    for key in ('img_pos','audio_pos','token_tags','cu_seqlens'):
        assert torch.equal(result[key],baseline[key])
    assert len(events)==2


@pytest.mark.skipif(os.environ.get('DIRECTOR_TEST_ML')!='1',reason='Private ML runtime CPU test')
def test_native_video_encoder_receives_tail_frames_instead_of_truncating_them():
    import torch
    from PIL import Image
    from diffsynth.pipelines.minimax_h3_audio_video import MiniMaxH3Unit_ReferenceEncoder
    from ltx_prompt_director.local_conditioning import configure_video_conditioning_encoder
    received=[]
    def encode(pixels,**kwargs):
        received.append(pixels[0,0,:,0,0].tolist())
        temporal=(pixels.shape[2]-5)//17*5+2
        return torch.zeros(1,24,temporal,2,2)
    encoder=MiniMaxH3Unit_ReferenceEncoder()
    pipe=SimpleNamespace(video_vae=SimpleNamespace(encode_video=encode),units=[encoder],
        width_division_factor=32,height_division_factor=32,device='cpu',torch_dtype=torch.float32)
    def preprocess(frames,**kwargs):
        return torch.tensor([f.getpixel((0,0))[0] for f in frames]).view(1,1,-1,1,1).expand(1,3,-1,32,32).float()
    pipe.preprocess_video=preprocess
    configure_video_conditioning_encoder(pipe,[dict(kind='video',timeline_time=0)])
    frames=[Image.new('RGB',(32,32),(i,0,0)) for i in range(24)]
    rows,temporal,h,w,prepared=encoder._encode_video_ref(pipe,frames,124,32,1024)
    assert received[0][:24]==list(range(24)) and received[0][24:]==[23]*15
    assert temporal==12 and len(prepared)==24
    assert [f.getpixel((0,0))[0] for f in prepared]==list(range(24))


@pytest.mark.skipif(os.environ.get('DIRECTOR_TEST_ML')!='1',reason='Private ML runtime CPU test')
@pytest.mark.parametrize('indices',[[0],[-1],[-1,0]])
def test_native_first_last_toggle_positions_do_not_depend_on_image_order(indices):
    import torch
    from diffsynth.pipelines.minimax_h3_audio_video import MiniMaxH3Unit_PackedSequenceBuilder
    from ltx_prompt_director.local_generation import align_h3_frames
    builder=MiniMaxH3Unit_PackedSequenceBuilder()
    count=align_h3_frames(15);temporal=(count-5)//17*5+2
    pipe=SimpleNamespace(device='cpu',dit=SimpleNamespace(vdn_enabled=False))
    packed=builder.process(pipe,torch.zeros(11,8),torch.zeros(1,24,temporal,4,6),torch.zeros(2,32,604),
        text_token_tags=torch.ones(11,dtype=torch.long),keyframe_cond_anchor=torch.zeros(len(indices)*6,96),
        keyframe_indices=indices)['packed']
    target=packed['img_pos'][len(indices)*6:]
    origin=packed['img_position_ids'][0,target[0],0]
    for index,role in enumerate(indices):
        frame=0 if role==0 else count-1
        condition=packed['img_pos'][index*6:(index+1)*6]
        torch.testing.assert_close(packed['img_position_ids'][0,condition,0],(origin+frame*builder._FRAME_RESCALE).expand(6))


def test_standard_uses_timed_visual_conditions_without_reference_audio():
    from ltx_prompt_director.local_conditioning import render_conditioning_inputs
    inputs=[dict(kind='video', path='/attached-group-1.mp4', audio_path='/attached-group-1.mp4',
                 continuation=True, timeline_time=0, start=14, duration=22/24),
            dict(kind='image', path='/condition.png', timeline_time=3.67, role='start'),
            dict(kind='audio', path='/reference.wav')]
    panel=[dict(kind='image', path='/identity.png')]
    before=copy.deepcopy(inputs)
    result=render_conditioning_inputs(inputs,panel,'fl2va')
    assert len(result)==2 and 'audio_path' not in result[0]
    assert result[0]['path']=='/attached-group-1.mp4' and result[0]['timeline_time']==0
    assert result[0]['duration']==22/24 and result[1]['timeline_time']==3.67
    assert inputs==before
    assert render_conditioning_inputs(inputs,panel,'ref2va')==inputs+panel
