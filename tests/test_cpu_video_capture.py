from pathlib import Path
import sys,threading,time
import numpy as np
import av
from PySide6.QtCore import QSize,QUrl,QTimer
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QVideoFrame,QVideoFrameFormat,QVideoSink,QMediaPlayer
from PySide6.QtWidgets import QApplication
from ltx_prompt_director.video_runtime import configure_playback,video_frame_image
def test_cpu_video_capture_formats_and_native_decode(tmp_path):
 configure_playback(enabled=False)
 app=QApplication.instance() or QApplication([])
 rgb=np.empty((10,18,3),np.uint8);rgb[:,:9]=[220,40,40];rgb[:,9:]=[40,190,80]
 for name,av_format in [('YUV420P','yuv420p'),('YUV422P','yuv422p'),('NV12','nv12'),('NV21','nv21'),('P010','p010le'),('P016','p016le'),('YUV420P10','yuv420p10le')]:
  source=av.VideoFrame.from_ndarray(rgb,'rgb24').reformat(format=av_format)
  fmt=QVideoFrameFormat(QSize(18,10),getattr(QVideoFrameFormat.PixelFormat,'Format_'+name))
  fmt.setColorSpace(QVideoFrameFormat.ColorSpace.ColorSpace_BT601);fmt.setColorRange(QVideoFrameFormat.ColorRange.ColorRange_Video)
  frame=QVideoFrame(fmt);assert frame.map(QVideoFrame.MapMode.WriteOnly)
  for i,plane in enumerate(source.planes):
   data=memoryview(plane);stride=frame.bytesPerLine(i);bits=frame.bits(i)
   for row in range(plane.height):
    n=min(stride,plane.line_size);bits[row*stride:row*stride+n]=data[row*plane.line_size:row*plane.line_size+n]
  frame.unmap();image=video_frame_image(frame);assert not image.isNull(),name
  data=np.frombuffer(image.constBits(),np.uint8).reshape(10,image.bytesPerLine())[:,:54].reshape(10,18,3).copy()
  assert np.max(np.abs(data.astype(int)-source.to_ndarray(format='rgb24').astype(int)))<=2,name
  assert not frame.isMapped()
 print('PASS padded-plane CPU conversion for all seven decoded YUV formats')
 path=tmp_path/'fixture.mp4'
 with av.open(str(path),'w') as output:
  stream=output.add_stream('libx264',rate=24);stream.width=96;stream.height=64;stream.pix_fmt='yuv420p'
  for n in range(24):
   for packet in stream.encode(av.VideoFrame.from_ndarray(np.full((64,96,3),[30,150,70],np.uint8),'rgb24')):output.mux(packet)
  for packet in stream.encode():output.mux(packet)
 player=QMediaPlayer();sink=QVideoSink();player.setVideoSink(sink);images=[]
 def received(frame):
  if frame.isValid():images.append(video_frame_image(frame))
 sink.videoFrameChanged.connect(received);player.setSource(QUrl.fromLocalFile(str(path)));player.play()
 end=time.monotonic()+5
 while len(images)<8 and time.monotonic()<end:app.processEvents();time.sleep(.01)
 assert len(images)>=8 and all(not image.isNull() for image in images),len(images)
 player.stop();player.setSource(QUrl());print('PASS native Qt decoded playback: eight frames captured without the GPU conversion path')
