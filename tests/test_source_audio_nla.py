import time,copy,subprocess
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PySide6.QtCore import Qt,QTimer,QPoint
from PySide6.QtTest import QTest,QSignalSpy
from PySide6.QtWidgets import QPushButton,QApplication
from test_video_extension_ui import window,APP
from ltx_prompt_director.models import Segment
from ltx_prompt_director.audio_tracks import AudioClip
from ltx_prompt_director.audio_properties import AudioStripProperties
from ltx_prompt_director.audio_preview import LivePCM
from ltx_prompt_director.source_audio import mix_values
from ltx_prompt_director.shot_preview_cache import PreviewCache,make_plan
from ltx_prompt_director.network_render import NetworkRenderController
from ltx_prompt_director.cast_preview import CastPreviewController
from ltx_prompt_director.bake_export import ffmpeg_path
from ltx_prompt_director.shot_sequence import _audio,probe,join_audio
def test_linked_soundtracks_properties_and_live_pcm(tmp_path):
 root=tmp_path;video=root/'source.mkv'
 subprocess.run([ffmpeg_path(),'-v','error','-y','-f','lavfi','-i','color=c=black:s=32x32:r=24:d=1','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=1','-c:v','libx264','-c:a','pcm_s16le','-shortest',str(video)],check=True)
 with patch.object(NetworkRenderController,'start'),patch.object(CastPreviewController,'discover'),patch.object(CastPreviewController,'enable_phone_preview'),patch.object(PreviewCache,'build',return_value=None),window(root) as w:
  for mode in ('shot_sequence','minimax_frames','minimax_references'):
   w.set_project_type(mode);w.grouped_sequence.data={}
   sequence=w.workspace_engine=='shot_sequence'
   w.segments=[Segment(f'Group {i+1}',str(video) if sequence else '','',kind='video' if sequence else 'text',duration=1,render_group=i,id=f'{mode}-{i}',media_duration_frames=24,shot_trimmed=True) for i in range(2)]
   w.render_group_options={str(i):dict(clip=dict(path=str(video),duration=1,media_duration_frames=24),blendLength=.5) for i in range(2)}
   w.shot_sequence_settings={'overlap':.5};w.refresh_timeline()
   if not sequence:w.grouped_sequence.refresh()
   APP.processEvents()
   timeline=w.shot_sequence_panel.shots;audio=w.audio_panel;timeline.attach_audio(audio)
   assert audio.lane_count>=5 and len(audio.source_clips)==2,(mode,[c.lane for c in audio.source_clips])
   if mode=='shot_sequence':assert [c.lane for c in audio.source_clips]==[3,4]
   assert timeline.source_lanes_height==timeline.lane_y(2)
   assert all(audio.canvas.properties_buttons[c.lane].isEnabled() for c in audio.source_clips)
   original=[s.to_dict() for s in w.segments];before=make_plan(w.shot_sequence_panel.sequence_shots,w.shot_sequence_panel.options())
   clips_before=[{k:c[k] for k in ('start','end','overlap')} for c in timeline.clips];source=audio.source_clips[0];audio.select(source.id)
   errors=[]
   def save_mix():
    try:
     d=next(d for d in w.findChildren(AudioStripProperties) if d.isVisible());labels=[b.text() for b in d.findChildren(QPushButton)]
     assert 'Save' in labels and 'Cancel' not in labels and '✕ Close' not in labels
     assert not d.start.isEnabled() and not d.source_in.isEnabled()
     live=LivePCM(np.full((2,2000),.1,np.float32),mix_values(d.draft));d.live.device=live;d.live.playing=True
     live.readData(400);cursor=live.cursor
     d.gain.setValue(-6-3*('shot_sequence','minimax_frames','minimax_references').index(mode));assert d.live.playing and d.live.device is live and live.cursor==cursor
     d.routing.setCurrentIndex(d.routing.findData('position'));d.pan.setValue(75);d.elevation.setValue(60);d.track.setValue(2)
     next(b for b in d.findChildren(QPushButton) if b.text()=='Save').click()
    except Exception as e:errors.append(e);APP.activeModalWidget().reject()
   QTimer.singleShot(0,save_mix);audio.show_clip_properties();assert not errors,errors
   assert [s.to_dict() for s in w.segments]==original
   assert 'source_audio' in w.shot_sequence_settings,(mode,[c.id for c in audio.source_clips],source.id)
   cfg=w.shot_sequence_settings['source_audio'][source._source_shot_id]
   assert cfg['pan']==.75 and cfg['height']==.6 and cfg['lane']==1
   after=make_plan(w.shot_sequence_panel.sequence_shots,w.shot_sequence_panel.options())
   assert [part.frames for part in before.parts]==[part.frames for part in after.parts]
   assert before.signature!=after.signature and before.count==after.count
   assert [(x['start'],x['end'],x['overlap']) for x in timeline.clips]==[(x['start'],x['end'],x['overlap']) for x in clips_before]
   if mode=='minimax_references':
    w.resize(1400,900);w.show();APP.processEvents();timeline.attach_audio(audio);timeline.resize_canvas();timeline.canvas.grab().save(str(root/'numbered-audio-lanes.png'))
   saved=w.project_payload(False);assert saved['shotSequence']['source_audio']==w.shot_sequence_settings['source_audio']
   # Source settings survive the normal project payload save/reopen.
   w.load_project_payload(copy.deepcopy(saved));APP.processEvents();assert w.shot_sequence_settings['source_audio'][source._source_shot_id]==cfg
   assert not any(getattr(c,'_source_shot_id',None) for c in audio.clips)
   if mode=='shot_sequence':
    timeline.attach_audio(audio);timeline._fit=False;timeline.scale=200;timeline.resize_canvas()
    source=audio.source_clips[-1];r=audio.canvas.clip_rect(source);point=QPoint(round(r.left()+40),round(r.center().y()))
    requests=QSignalSpy(timeline.overlap_requested)
    QTest.mousePress(audio.canvas,Qt.MouseButton.LeftButton,pos=point)
    QTest.mouseMove(audio.canvas,point-QPoint(20,0))
    QTest.mouseRelease(audio.canvas,Qt.MouseButton.LeftButton,pos=point-QPoint(20,0))
    assert requests.count()==1,requests.count()
    assert audio.source_clips[-1]._overlap_frames==round(timeline.clips[1]['overlap']*24)
 
  print('PASS five NLA lanes, linked soundtrack properties/Save, all three modes, preserved video joins and project roundtrip; no duplicated independent audio')
  # The source read cursor advances while live gain/pan changes apply to subsequent PCM.
  base=np.full((2,4000),.1,np.float32);c=AudioClip('live','',1);stream=LivePCM(base,mix_values(c))
  first=np.frombuffer(stream.readData(400),'<i2').copy();cursor=stream.cursor
  c.gain_db=-12;stream.config=mix_values(c);second=np.frombuffer(stream.readData(400),'<i2')
  assert stream.cursor==cursor+100 and abs(second).max()<abs(first).max()*.3
  c.routing='position';c.pan=1;stream.config=mix_values(c);third=np.frombuffer(stream.readData(400),'<i2').reshape(-1,2)
  assert abs(third[:,0]).max()<=1 and abs(third[:,1]).max()>0
  # Same audio source settings reach export before the unchanged join function.
  info=probe(str(video));base=_audio(info,None);muted=_audio({**info,'audio_mix':{'muted':True}},None)
  placed=_audio({**info,'audio_mix':{'routing':'position','pan':1,'gain_db':-6}},None)
  assert np.abs(base).max()>0 and not muted.any() and np.abs(placed[0]).max()<1e-6 and np.abs(placed[1]).max()>0
  print('PASS uninterrupted live PCM cursor and gain/pan updates; baked source mute/gain/spatial routing')
