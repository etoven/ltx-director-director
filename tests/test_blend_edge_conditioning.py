"""Focused blend-window and conditional-latent contract; no model weights."""
from types import SimpleNamespace
from pathlib import Path
import copy,json
import pytest
from ltx_prompt_director.models import Segment
from ltx_prompt_director.blend_conditioning import outgoing_spec,outgoing_reference,append_outgoing
from ltx_prompt_director.video_extensions import continuation_reference
from ltx_prompt_director.queue_persistence import video_spec
from ltx_prompt_director.local_conditioning import render_conditioning_inputs,install_ref2va_conditioning,ref2va_audio_window,ref2va_video_window


def test_text_edges_use_asymmetric_trimmed_windows_and_survive_queue_spec(tmp_path,monkeypatch):
    # An audio/video source and a silent source cover both boundary media types.
    from test_group_prompt_context import owner_fixture
    owner,groups,movie=owner_fixture(tmp_path)
    owner.render_group_duration=lambda group:4
    owner.render_group_options['2']=dict(clip=dict(path=str(movie),duration=3,trim_start=12),attachmentRevision=7)
    owner.extension_transition=lambda group:dict(blend='perceptual_crossfade',overlap=(22 if group==1 else 39)/24,side='destination')
    incoming=continuation_reference(movie,3,22/24,trim_start=12)
    spec=outgoing_spec(owner,1,groups[1]);outgoing=outgoing_reference(spec,4)
    assert incoming['start']==pytest.approx(.5+3-22/24) and incoming['timeline_time']==0
    assert outgoing['start']==.5 and outgoing['duration']==39/24
    from ltx_prompt_director.local_generation import align_h3_frames
    target_length = align_h3_frames(4) / 24
    assert outgoing['timeline_time'] == pytest.approx(target_length - 39 / 24)
    assert outgoing['timeline_end'] == target_length
    assert outgoing['blend_frames']==39 and outgoing['blend_side']=='destination'
    assert 'audio_path' not in outgoing
    assert outgoing_spec(owner,2,groups[2]) is None
    original=groups[1][-1].kind;groups[1][-1].kind='image'
    assert outgoing_spec(owner,1,groups[1]) is None
    groups[1][-1].kind=original
    owner.extension_transition=lambda group:dict(blend='cut',overlap=0,side='source')
    assert outgoing_spec(owner,1,groups[1]) is None
    persisted=json.loads(json.dumps(video_spec(dict(kind='video',duration=4),groups[1],[],outgoing=spec)))
    restored=append_outgoing([],persisted['outgoing'],4,'fl2va')
    assert restored[0]['timeline_time'] == pytest.approx(target_length - 19 / 24)
    with_audio={**outgoing,'audio_path':str(movie)}
    assert 'audio_path' not in render_conditioning_inputs([with_audio],[],'fl2va')[0]
    assert render_conditioning_inputs([with_audio],[],'ref2va')[0]['audio_path']==str(movie)
    from ltx_prompt_director.render_cache import block_signature
    request=dict(kind='video',profile={},conditioning=[outgoing])
    before=block_signature(request,groups[1]);request['conditioning'][0]['start']+=1/24
    assert block_signature(request,groups[1])!=before


def test_ref2va_uses_native_video_audio_masks_without_reference_blocks():
    import importlib.util
    if importlib.util.find_spec('diffsynth') is None:pytest.skip('Runs against the copied private backend')
    import torch
    from PIL import Image
    # Load the installed backend's unit definitions without importing its
    # unrelated model catalogue. The fixture never loads model weights.
    import ast,importlib.util,types,sys,math
    from unittest.mock import patch
    import numpy as np
    backend=Path(importlib.util.find_spec('diffsynth').origin).parent
    class Unit:
        def __init__(self,**fields):self.__dict__.update(fields)
    namespace=dict(torch=torch,np=np,math=math,PipelineUnit=Unit)
    names={'MiniMaxH3Unit_PackedSequenceBuilder','MiniMaxH3Unit_VideoRetakeEmbedder','MiniMaxH3Unit_AudioRetakeEmbedder'}
    nodes=[node for node in ast.parse((backend/'pipelines/minimax_h3_audio_video.py').read_text()).body if isinstance(node,ast.ClassDef) and node.name in names]
    exec('from __future__ import annotations\n'+ast.unparse(ast.Module(body=nodes,type_ignores=[])),namespace)
    MiniMaxH3Unit_PackedSequenceBuilder=namespace['MiniMaxH3Unit_PackedSequenceBuilder']
    MiniMaxH3Unit_VideoRetakeEmbedder=namespace['MiniMaxH3Unit_VideoRetakeEmbedder']
    MiniMaxH3Unit_AudioRetakeEmbedder=namespace['MiniMaxH3Unit_AudioRetakeEmbedder']
    audio_module=types.ModuleType('diffsynth.utils.data.audio')
    nodes=[node for node in ast.parse((backend/'utils/data/audio.py').read_text()).body if isinstance(node,ast.FunctionDef) and node.name in {'convert_to_stereo','resample_waveform'}]
    exec('from __future__ import annotations\n'+ast.unparse(ast.Module(body=nodes,type_ignores=[])),{'torch':torch},audio_module.__dict__)
    from ltx_prompt_director.local_model_cache import job_scope
    pipe=SimpleNamespace(device='cpu',torch_dtype=torch.float32)
    pipe.preprocess_video=lambda frames,**kw:torch.from_numpy(np.stack([np.asarray(frame) for frame in frames])).permute(3,0,1,2).unsqueeze(0).float()/255
    video,audio,builder=MiniMaxH3Unit_VideoRetakeEmbedder(),MiniMaxH3Unit_AudioRetakeEmbedder(),MiniMaxH3Unit_PackedSequenceBuilder()
    pipe.units=[video,audio,builder];pipe.load_models_to_device=lambda names:None
    encoded=[]
    def encode(tensor,**kwargs):
        encoded.append(tensor.shape[2]);count=(tensor.shape[2]-5)//17*5+2
        return torch.full((1,24,count,4,4),.6)
    pipe.video_vae=SimpleNamespace(encode_video=encode)
    pipe.audio_vae=SimpleNamespace(sample_rate=32000,hop_length=800,
        encode_audio=lambda waveform,**kw:torch.full((2,32,math.ceil(waveform.shape[-1]/800)),.3))
    frames=[Image.new('RGB',(64,64),'red') for _ in range(11)]
    head=dict(kind='video',name='Incoming',duration=22/24,timeline_time=0,boundary='incoming')
    tail=dict(kind='video',name='Outgoing',duration=22/24,timeline_time=(362-22)/24,boundary='outgoing')
    trims = [ref2va_audio_window(ref) for ref in (head, tail)]
    wave = torch.ones(2, round(32000 * 11 / 24))
    old_video=video.process;old_audio=audio.process
    with patch.dict(sys.modules,{'diffsynth.utils.data.audio':audio_module}),job_scope(pipe):
        install_ref2va_conditioning(pipe,[(ref2va_video_window(head),frames),(ref2va_video_window(tail),frames)],
                                    lambda *a,**k:None,
                                    audio_conditions=[(trim,wave,32000) for trim in trims])
        inputs=video.process(pipe,None,None,torch.zeros(1,24,107,4,4),64,64,362,True,128,64)
        sound=audio.process(pipe,None,None,torch.zeros(2,32,603))
        vm=inputs['denoise_mask_video'];am=sound['denoise_mask_audio']
        assert vm[:,:,:4].eq(0).all() and vm[:,:,4:104].eq(1).all() and vm[:,:,104:].eq(0).all()
        assert am[...,:19].eq(0).all() and am[...,19:585].eq(1).all() and am[...,585:].eq(0).all()
        assert inputs['input_latents_video'][:,:,0].eq(.6).all()
        assert sound['input_latents_audio'][...,0].eq(.3).all()
        assert set(inputs)=={'input_latents_video','denoise_mask_video'}
        assert set(sound)=={'input_latents_audio','denoise_mask_audio'}
        assert encoded==[22,22]
    assert video.process==old_video and audio.process==old_audio


def test_keyframes_start_image_in_last_segment_keeps_following_blend(tmp_path):
    from PIL import Image
    from test_group_prompt_context import owner_fixture
    from ltx_prompt_director.local_conditioning import align_conditioning_timeline, video_references
    from ltx_prompt_director.local_generation import align_h3_frames
    from ltx_prompt_director.local_worker import read_reference_video

    owner, groups, movie = owner_fixture(tmp_path)
    owner.render_group_duration = lambda group: 4
    group_two_start = tmp_path / 'group-two-start.png'
    group_three_start = tmp_path / 'group-three-start.png'
    Image.new('RGB', (32, 32), 'blue').save(group_two_start)
    Image.new('RGB', (32, 32), 'red').save(group_three_start)
    groups[1] = [
        Segment('Lead', '', '', 'text', 'text', '', 3, render_group=1),
        Segment('Late start anchor', str(group_two_start), str(group_two_start), 'image', 'start',
                '', 1, render_group=1),
    ]
    groups[2] = [Segment('Opening anchor', str(group_three_start), str(group_three_start),
                         'image', 'start', '', 4, render_group=2)]

    def conditions():
        spec = outgoing_spec(owner, 1, groups[1], 'fl2va')
        saved = json.loads(json.dumps(video_spec(dict(kind='video', duration=4), groups[1], [], outgoing=spec)))
        return append_outgoing(video_references(groups[1], [], 4), saved['outgoing'], 4, 'fl2va')

    own, end = align_conditioning_timeline(conditions(), 4)
    assert own['path'] == str(group_two_start) and own['timeline_time'] < 4
    assert end['path'] == str(group_three_start) and end['kind'] == 'image'
    assert round(end['timeline_time'] * 24) == align_h3_frames(4) - 1

    # The outgoing tail matches the second half of the following opening window.
    owner.render_group_options['2'] = {'clip': dict(path=str(movie), duration=3, trim_start=12)}
    own, outgoing = conditions()
    assert own['path'] == str(group_two_start)
    assert outgoing['path'] == str(movie) and outgoing['boundary'] == 'outgoing'
    assert outgoing['start'] == pytest.approx(.5 + 11 / 24)
    assert outgoing['timeline_start'] == pytest.approx(align_h3_frames(4) / 24 - 11 / 24)
    assert round(outgoing['timeline_end'] * 24) % 17 == 5
    aligned_out = align_conditioning_timeline([outgoing], 4)[0]
    assert aligned_out['duration'] == 11 / 24
    assert aligned_out['timeline_time'] == outgoing['timeline_start']
    frames = read_reference_video(outgoing['path'], start=outgoing['start'],
                                  duration=outgoing['duration'], width=64, height=48)
    assert len(frames) == outgoing['blend_frames'] == 11
    assert all(frame.getpixel((32, 24))[0] < 40 for frame in frames)
    assert 'audio_path' not in outgoing

    groups[1][-1].role = 'end'
    pending_end, replacement = conditions()
    assert pending_end['path'] == str(group_two_start)
    assert replacement['path'] == str(movie) and replacement['blend_frames'] == 11
    blend = owner.extension_transition
    owner.extension_transition = lambda group: {'blend': 'cut', 'overlap': 0, 'side': 'source'}
    kept, = conditions()
    assert kept['path'] == str(group_two_start) and kept['role'] == 'end'
    owner.extension_transition = blend
    owner.render_group_options.pop('2')
    groups[2][0].role = 'end'
    kept, = conditions()
    assert kept['path'] == str(group_two_start)


def test_keyframes_missing_edge_has_no_reference_and_short_source_is_not_filled(tmp_path):
    from test_group_prompt_context import owner_fixture
    from ltx_prompt_director.blend_conditioning import append_incoming
    from ltx_prompt_director.local_worker import read_reference_video

    owner, groups, movie = owner_fixture(tmp_path)
    groups[2][0].kind = 'image'
    groups[2][0].role = 'end'
    groups[2][0].media_path = str(tmp_path / 'reference.png')
    assert read_reference_video(movie, start=4, duration=.5, fill_tail=False) == []
    assert len(read_reference_video(movie, start=3.75, duration=.5, fill_tail=False)) == 6
    assert len(read_reference_video(movie, start=3.75, duration=.5)) == 12
    refs = []
    append_incoming(refs, tmp_path / 'missing.mp4', 4, .5, 'fl2va', 0, 'source')
    assert outgoing_spec(owner, 1, groups[1], 'fl2va') is None
    assert refs == []
    append_incoming(refs, movie, 4, 2, 'fl2va', 0, 'source')
    incoming, = refs
    assert incoming['timeline_time'] == 0 and incoming['blend_frames'] == 22
    assert incoming['start'] == pytest.approx(2)
    refs = []
    append_incoming(refs, movie, 4, 22 / 24, 'fl2va', 0, 'source')
    assert refs[0]['start'] == pytest.approx(4 - 22 / 24)
    assert refs[0]['blend_frames'] == 11
    # Project archives can round 1/24 seconds to six decimal places.
    rounded_length = 3.333333
    refs = []
    append_incoming(refs, movie, rounded_length, 22 / 24, 'fl2va', 0, 'source')
    assert refs[0]['start'] == pytest.approx(58 / 24)


def test_keyframes_blend_overwrites_only_positions_with_real_frames():
    from ltx_prompt_director.blend_timing import conditioning_edge_frames
    from ltx_prompt_director.local_conditioning import keep_uncovered_images

    assert [conditioning_edge_frames(22 / 24, edge, 'source')
            for edge in ('outgoing', 'incoming')] == [11, 11]
    assert [conditioning_edge_frames(39 / 24, edge, 'destination')
            for edge in ('outgoing', 'incoming')] == [19, 20]
    assert [conditioning_edge_frames(2, edge, 'source')
            for edge in ('outgoing', 'incoming')] == [22, 22]
    assert [conditioning_edge_frames(78 / 24, edge, 'source')
            for edge in ('outgoing', 'incoming')] == [39, 39]
    leading = (dict(timeline_time=72/24, role='start', timeline_index=0), 'leading')
    covered = (dict(timeline_time=97/24, role='start', timeline_index=1), 'covered')
    final = (dict(timeline_time=106/24, role='end', timeline_index=2), 'end')
    edge = dict(boundary='outgoing', timeline_time=96/24)
    assert keep_uncovered_images([leading, covered, final], [(edge, [object()] * 11)]) == [leading]
    assert keep_uncovered_images([leading, covered, final], [(edge, [object()] * 3)]) == [leading, final]
    assert keep_uncovered_images([leading, covered, final], [(edge, [])]) == [leading, covered, final]


def test_borrowed_webm_frames_keep_order_and_are_center_cropped_in_memory(tmp_path):
    import av
    from PIL import Image
    from ltx_prompt_director.local_worker import read_reference_video

    path = tmp_path / 'bordered.webm'
    with av.open(str(path), 'w') as movie:
        stream = movie.add_stream('libvpx-vp9', rate=24)
        stream.width, stream.height, stream.pix_fmt = 160, 80, 'yuv420p'
        for index in range(24):
            image = Image.new('RGB', (160, 80), 'black')
            image.paste((32 + index * 8, 64, 128), (12, 0, 148, 80))
            for packet in stream.encode(av.VideoFrame.from_image(image)):
                movie.mux(packet)
        for packet in stream.encode(None):
            movie.mux(packet)

    before = path.read_bytes()
    frames = read_reference_video(path, start=2/24, duration=11/24,
                                  width=96, height=64, fill_tail=False, crop_matte=True)
    assert path.read_bytes() == before
    assert len(frames) == 11 and all(frame.size == (96, 64) for frame in frames)
    red = [frame.getpixel((0, 32))[0] for frame in frames]
    assert red == pytest.approx([32 + index * 8 for index in range(2, 13)], abs=5)
    assert all(frame.getpixel((95, 32))[2] >= 120 for frame in frames)

    crops = read_reference_video(path, start=2/24, duration=11/24,
                                 width=96, height=64, fill_tail=False, crop_matte=True,
                                 crop_aspect=(960, 544))
    assert len(crops) == 11 and all(frame.size == (136, 77) for frame in crops)
    assert [frame.getpixel((50, 30))[0] for frame in crops] == pytest.approx(red, abs=5)


def test_keyframes_end_still_crops_to_render_aspect_without_stretching():
    from PIL import Image
    from ltx_prompt_director.local_worker import _fit_timeline_image

    source = Image.new('RGB', (2155, 1367), 'red')
    source.paste('green', (0, 60, 2155, 1307))
    fitted = _fit_timeline_image(source, (960, 544), (960, 544))

    assert fitted.size == (2155, 1221)
    assert fitted.getpixel((1077, 0)) == fitted.getpixel((1077, 1220)) == (0, 128, 0)
    assert _fit_timeline_image(Image.new('RGB', (960, 544)), (960, 544), (960, 544)).size == (960, 544)
    assert source.getpixel((1077, 0)) == (255, 0, 0)
    reference = _fit_timeline_image(source, (960, 544))
    assert reference.getpixel((480, 0)) == (255, 0, 0)


@pytest.mark.parametrize('overlap_frames', [22, 39, 56])
def test_ref2va_audio_borrows_only_its_half_of_the_blend(overlap_frames):
    overlap = overlap_frames / 24
    half = overlap / 2
    duration = 362 / 24
    incoming = dict(boundary='incoming', start=3, timeline_time=0, duration=overlap)
    outgoing = dict(boundary='outgoing', start=.5, timeline_time=duration-overlap, duration=overlap)

    head = ref2va_audio_window(incoming)
    tail = ref2va_audio_window(outgoing)
    assert head['start'] == 3 and head['timeline_time'] == 0
    assert head['duration'] == tail['duration'] == half
    assert tail['start'] == pytest.approx(.5 + half)
    assert tail['timeline_time'] == pytest.approx(duration - half)
    assert tail['timeline_time'] + tail['duration'] == pytest.approx(duration)
    assert outgoing['duration'] == incoming['duration'] == overlap
    ordinary = dict(start=.5, timeline_time=2, duration=3)
    assert ref2va_audio_window(ordinary) == ordinary



@pytest.mark.parametrize(("total", "side", "outgoing", "incoming"), [
    (22, "source", 11, 11),
    (39, "source", 20, 19),
    (39, "destination", 19, 20),
])
def test_ref2va_video_reads_only_the_group_side_of_the_join(total, side, outgoing, incoming):
    overlap = total / 24
    head = ref2va_video_window(dict(boundary='incoming', blend_side=side, start=3,
                                    timeline_time=0, duration=overlap))
    tail = ref2va_video_window(dict(boundary='outgoing', blend_side=side, start=.5,
                                    timeline_time=(362-total)/24, duration=overlap))
    assert (tail['blend_frames'], head['blend_frames']) == (outgoing, incoming)
    assert head['start'] == 3 and head['timeline_end'] == incoming / 24
    assert tail['start'] == pytest.approx(.5 + incoming / 24)
    assert tail['timeline_time'] == pytest.approx((362-outgoing) / 24)
    assert tail['timeline_end'] == pytest.approx(362 / 24)


def test_blend_widget_counts_available_references_and_excludes_neighbor_end_still(tmp_path):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from ltx_prompt_director.extension_timeline import BlendDiagram, ExtensionBrackets

    app = QApplication.instance() or QApplication([])
    previous_movie = tmp_path / 'group-two.mp4'
    next_movie = tmp_path / 'group-three.mp4'
    still = tmp_path / 'end.jpg'
    for path in (previous_movie, next_movie, still):
        path.touch()
    groups = {
        1: [Segment('Group 2 end', str(still), '', 'image', 'end', '', 15, render_group=1)],
        2: [Segment('Group 3 end', str(still), '', 'image', 'end', '', 15, render_group=2)],
    }
    owner = SimpleNamespace(
        render_groups=lambda: groups,
        workspace_engine='minimax_frames',
        render_group_definition=lambda group: {'engine': 'minimax_frames'},
        render_group_duration=lambda group: 15,
        extension_transition=lambda group: {'blend': 'perceptual_crossfade', 'overlap': 22/24, 'side': 'source'},
        render_group_options={'1': {'clip': {'path': str(previous_movie), 'duration': 15}}})
    diagram = BlendDiagram(owner, 2)
    owner._extension_boxes = {2: SimpleNamespace(diagram=diagram)}
    brackets = ExtensionBrackets(owner)
    assert brackets.group_blend_counts([1, 2]) == {1: [None, 0], 2: [11, None]}
    assert '0 outgoing reference frames · 11 incoming reference frames' in diagram.toolTip()

    groups[2][0].role = 'start'
    diagram.update_details()
    assert diagram.reference_counts == (1, 0)

    groups[2][0].role = 'end'
    owner.render_group_options['2'] = {'clip': {'path': str(next_movie), 'duration': 15}}
    diagram.update_details()
    assert brackets.group_blend_counts([1, 2]) == {1: [None, 11], 2: [11, None]}

    from zipfile import ZipFile
    from PIL import Image
    from ltx_prompt_director.project_archive import source_dimensions
    from ltx_prompt_director.ui import SegmentCard

    original = tmp_path / 'original.png'
    Image.new('RGB', (2155, 1367), 'red').save(original)
    archive = tmp_path / 'project.LTXD'
    with ZipFile(archive, 'w') as packed:
        packed.write(original, 'media/end.png')
    segment = Segment('Archived End', str(tmp_path / 'lazy.png'), '', 'image', 'end', '', 4)
    segment._archive_source = (str(archive), 'media/end.png')
    card = SegmentCard(segment, 0, 100, 70, engine='minimax_frames', encoder_size=(960, 544))
    card.source_resolution = source_dimensions(segment)
    card.resize(300, 170)
    card.show()
    app.processEvents()
    card.update_resolution_badge((960, 544))
    assert card.resolution_badge.text() == '2155×1367 → 2155×1221 · 30:17'
    assert card.resolution_badge.isVisible()
    card.close()
    for widget in (card, diagram, brackets):
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
