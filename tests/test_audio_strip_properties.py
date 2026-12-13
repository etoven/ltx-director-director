import time,wave,copy
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PySide6.QtCore import QTimer,QPoint,Qt
from PySide6.QtTest import QTest
from test_video_extension_ui import window,APP
from ltx_prompt_director.audio_tracks import AudioClip,speaker_gains
from ltx_prompt_director.audio_properties import AudioStripProperties
from ltx_prompt_director.network_render import NetworkRenderController
from ltx_prompt_director.cast_preview import CastPreviewController
from ltx_prompt_director.shot_sequence import _mix_timeline_audio
from ltx_prompt_director.bake_export import write_export
def test_audio_properties_and_height_export(tmp_path):
 root=tmp_path;path=root/'fixture.wav'
 t=np.arange(96000)/48000;samples=(np.sin(2*np.pi*440*t)*.25*32767).astype('<i2')
 with wave.open(str(path),'wb') as out:out.setnchannels(1);out.setsampwidth(2);out.setframerate(48000);out.writeframes(samples.tobytes())
 with patch.object(NetworkRenderController,'start'),patch.object(CastPreviewController,'discover'),patch.object(CastPreviewController,'enable_phone_preview'),window(root) as w:
  panel=w.audio_panel;clip=AudioClip('Reference music.wav',str(path),2,peaks=[.25]*100);panel.clips=[clip];panel.select(clip.id)
  dialog=AudioStripProperties(panel,clip);dialog.show();APP.processEvents()
  dialog.start.setValue(1);dialog.end.setValue(2.5);dialog.source_in.setValue(.25);dialog.track.setValue(3)
  dialog.routing.setCurrentIndex(dialog.routing.findData('position'));dialog.pan.setValue(100);dialog.depth.setValue(100);dialog.elevation.setValue(100);dialog.spread.setValue(20);dialog.gain.setValue(-6);dialog.dim.setChecked(True)
  assert clip.start_frame==0 and clip.routing=='source'
  assert dialog.draft.start_frame==24 and dialog.draft.duration_frames==36 and dialog.draft.trim_start==6 and dialog.draft.lane==2
  dialog.preview_audio();deadline=time.monotonic()+6
  while dialog.samples is None and time.monotonic()<deadline:APP.processEvents();time.sleep(.01)
  assert dialog.samples is not None,dialog.message.text()
  from ltx_prompt_director.source_audio import apply_mix,mix_values
  assert 0<float(np.abs(apply_mix(dialog.samples,mix_values(dialog.draft))).max())<.02
  dialog.grab().save(str(root/'audio-properties.png'))
  draft=copy.deepcopy(dialog.draft);dialog.reject();assert clip.to_dict()['gain_db']==0
  # Exercise the actual properties entry point and Close commit.
  errors=[]
  def edit_dialog():
   try:
    d=next(x for x in w.findChildren(AudioStripProperties) if x.isVisible());d.gain.setValue(-3);d.pan.setValue(25);d.routing.setCurrentIndex(d.routing.findData('position'));d.elevation.setValue(80);d.accept()
   except Exception as error:errors.append(error);APP.activeModalWidget().reject()
  QTimer.singleShot(0,edit_dialog);panel.show_clip_properties();assert not errors,errors
  assert clip.gain_db==-3 and clip.height==.8 and clip.pan==.25
  restored=AudioClip.from_dict(clip.to_dict());assert restored.to_dict()==clip.to_dict()
  positioned=AudioClip('height',str(path),2,routing='position',pan=1,depth=1,height=1)
  gains=speaker_gains(positioned,'7.1.4');assert np.argmax(gains)==11 and gains[11]>.999
  mix=np.zeros((12,96000),np.float32);_mix_timeline_audio(mix,[positioned],None,layout='7.1.4')
  assert np.abs(mix[11]).max()>.24 and np.abs(mix[:11]).max()<1e-6
  write_export(root/'height.wav',iter(()),mix,48,dict(bake_format='wav',bake_layout='7.1.4',crf=18),None,lambda *_:None)
  import av
  with av.open(str(root/'height.wav')) as result:assert result.streams.audio[0].codec_context.channels==12
  print('PASS dialog timing/mix, processed preview, Cancel, Close, field roundtrip and actual 12-channel height PCM export')
