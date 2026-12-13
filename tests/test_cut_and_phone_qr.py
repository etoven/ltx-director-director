from pathlib import Path
from unittest.mock import patch
import time,urllib.request
import pytest
import numpy as np
cv2=pytest.importorskip("cv2")
from test_video_extension_ui import window,APP,prepare
from ltx_prompt_director.cast_preview import CastPreviewController
from ltx_prompt_director.network_render import NetworkRenderController
from ltx_prompt_director.blend_timing import playback_overlap
def test_cut_size_and_scannable_phone_preview(tmp_path):
 root=tmp_path
 with patch.object(NetworkRenderController,'start'),patch.object(CastPreviewController,'discover'),window(root) as w:
  prepare(w);w.add_extension_tile.click();w.resize(1500,950);w.show();APP.processEvents()
  box=w._extension_boxes[1];w.pixels_per_second=180;w.position_extension_boxes();before=box.width()
  box.mode.setCurrentIndex(box.mode.findData('cut'));APP.processEvents()
  assert box.width()==before,(before,box.width())
  assert not box.mode.isHidden() and not box.side.isHidden(),(before,box.width(),box.mode.isHidden(),box.side.isHidden())
  assert playback_overlap(w.extension_transition(1))==0
  w.refresh_extension_boxes();w.position_extension_boxes();APP.processEvents()
  assert w._extension_boxes[1].width()==before
  cast=w.cast_preview;end=time.monotonic()+5
  while not cast.phone_codes and time.monotonic()<end:APP.processEvents();time.sleep(.01)
  assert len(cast.phone_codes)==2
  w.project_preview_dock.show();w.project_preview_dock.raise_();APP.processEvents()
  w.project_preview_panel.fullscreen_window.resize(1200,800);w.project_preview_panel.fullscreen_window.show();APP.processEvents()
  code=cast.phone_codes[0];url=code.url
  assert '/'+cast.server.token+'/canvas' in url and '127.0.0.1' not in url
  for qr in cast.phone_codes:
   data=qr.pixmap().toImage().convertToFormat(qr.pixmap().toImage().Format.Format_RGB888)
   image=np.frombuffer(data.constBits(),np.uint8).reshape(data.height(),data.bytesPerLine())[:,:data.width()*3].reshape(data.height(),data.width(),3)
   decoded,_,_=cv2.QRCodeDetector().detectAndDecode(image)
   assert decoded==url,(decoded,url,image.shape)
  page=urllib.request.urlopen(url,timeout=3).read().decode()
  assert 'id="phoneQR"' in page
  png=urllib.request.urlopen(url.rsplit('/',1)[0]+'/phone-qr.png',timeout=3).read()
  decoded,_,_=cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(np.frombuffer(png,np.uint8),cv2.IMREAD_COLOR))
  assert decoded==url
  w.project_preview_panel.video_surface.grab().save(str(root/'preview-qr.png'))
  print('PASS CUT keeps editor size after rebuild, playback remains cut; embedded/fullscreen and served QR decode to reachable session page')
