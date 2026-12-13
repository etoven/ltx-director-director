from pathlib import Path
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from ltx_prompt_director.audio_tracks import AudioClip
from ltx_prompt_director.audio_properties import AudioStripProperties
def test_audio_artwork_meter_palette_and_live_controls():
 app=QApplication.instance() or QApplication([]);owner=QWidget();owner.start_disk_job=lambda op,args,ready,failed,**kw:ready('44.1 kHz · MP3 · Stereo')
 c=AudioClip('Reference music.mp3','',182.375,peaks=[.2]*1024,routing='position',pan=.38,depth=.36,height=.22,spread=.15)
 before=c.to_dict();d=AudioStripProperties(SimpleNamespace(owner=owner),c);d.show();app.processEvents()
 assert not d.room.room_art.isNull() and not d.room.panner_art.isNull()
 r=d.room.room();QTest.mouseClick(d.room,Qt.MouseButton.LeftButton,pos=QPoint(round(r.left()+r.width()*.75),round(r.top()+r.height()*.25)))
 assert abs(d.pan.value()-50)<2 and abs(d.room_pan.value()-50)<2 and abs(d.depth.value()-25)<2
 # Exercise the native slider keyboard route and its linked numeric control.
 from ltx_prompt_director.audio_properties import AudioSlider
 sliders=d.findChildren(AudioSlider);gain=sliders[0];gain.setFocus();QTest.keyClick(gain,Qt.Key.Key_Right);assert d.gain.value()==.01
 meter=d.meters[0];meter.setValue(0);app.processEvents();image=meter.grab().toImage()
 for db,color in ((-47,'#397ba3'),(-19,'#44a7b8'),(-8.5,'#65bdab'),(-4.5,'#d0b947'),(-.5,'#af4d45')):
  x=round(1+(db+60)/60*(meter.width()-64));assert image.pixelColor(x,6).name()==color,(db,image.pixelColor(x,6).name())
 assert meter.peak==0;meter.setValue(-20);assert meter.peak==0
 assert c.to_dict()==before;d.reject();assert c.to_dict()==before
 print('PASS packaged raster assets loaded, live panner and linked pan controls, native gain slider, exact five meter colors, peak hold and Cancel preservation')
