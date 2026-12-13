import copy,subprocess
from pathlib import Path
from unittest.mock import patch
from ltx_prompt_director.bake_export import ffmpeg_path
from PySide6.QtWidgets import QWidget
from test_video_extension_ui import window,APP
from ltx_prompt_director.models import Segment
from ltx_prompt_director.network_render import NetworkRenderController
from ltx_prompt_director.cast_preview import CastPreviewController
from ltx_prompt_director.shot_preview_cache import PreviewCache
def test_existing_uploaded_soundtrack_in_keyframes(tmp_path):
 root=tmp_path;path=str(root/'upload.mkv')
 subprocess.run([ffmpeg_path(),'-v','error','-y','-f','lavfi','-i','color=c=black:s=32x32:r=24:d=1','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=1','-c:v','libx264','-c:a','pcm_s16le','-shortest',path],check=True)
 with patch.object(NetworkRenderController,'start'),patch.object(CastPreviewController,'discover'),patch.object(CastPreviewController,'enable_phone_preview'),patch.object(PreviewCache,'build',return_value=None),window(root) as w:
  w.set_project_type('minimax_frames');w.grouped_sequence.data={}
  w.segments=[Segment('Existing upload',path,'','video',duration=.5,trim_start=6,media_duration_frames=24,id='uploaded',render_group=0,shot_trimmed=True),Segment('Next group','','','text',duration=1,render_group=1)]
  w.render_group_options={'0':{'attachedVideoOnly':True,'requestedLength':.5},'1':{'requestedLength':1,'blendLength':.25}}
  w.refresh_timeline();w.grouped_sequence.refresh();APP.processEvents()
  t=w.shot_sequence_panel.shots;a=w.audio_panel
  assert a.timeline_scroll is a.scroll and t.conditioning_audio is None
  assert len(a.source_clips)==1 and a.source_clips[0].media_path==path,(w.workspace_engine,[(c.media_path,c.trim_start,c.duration_frames) for c in a.source_clips],[(s.kind,s.media_path) for s in w.segments],w.render_group_options)
  assert a.source_clips[0].trim_start==6 and a.source_clips[0].duration_frames==12
  assert 'clip' not in w.render_group_options['0'] # resolving legacy media doesn't rewrite the project attachment
  original=[(s.id,s.duration,s.trim_start,s.render_group,s.kind,s.prompt) for s in w.segments];joins=copy.deepcopy(w.shot_sequence_settings.get('shot_transitions'))
  payload=w.project_payload(True);w.load_project_payload(copy.deepcopy(payload));w.grouped_sequence.refresh();APP.processEvents()
  assert len(a.source_clips)==1 and a.source_clips[0].media_path==w.segments[0].media_path and Path(a.source_clips[0].media_path).is_file()
  assert [(s.id,s.duration,s.trim_start,s.render_group,s.kind,s.prompt) for s in w.segments]==original and w.shot_sequence_settings.get('shot_transitions')==joins
  # Reopening clears the derived list even when video preview inputs don't change.
  a.source_clips=[];signature=w.shot_sequence_panel._signature;w.shot_sequence_panel.refresh()
  assert w.shot_sequence_panel._signature==signature and len(a.source_clips)==1
  # The hidden/floating dock isn't a reliable way to find the main window.
  floating=QWidget()
  with patch.object(t,'window',return_value=floating):
   a.source_clips=[];t.sync_source_audio();assert len(a.source_clips)==1
  ident=t.clips[0]['id'];full=[i/100 for i in range(100)]
  t.set_waveform(ident,full[25:75],full)
  assert a.source_clips[0].peaks==full
  assert not a.scroll.isHidden() and a.canvas.properties_buttons[3].isEnabled()
  print('PASS legacy uploaded video in Keyframes, no manual NLA attachment, project reopen/unchanged preview, floating dock, full-source waveform, existing trims and blends preserved')
