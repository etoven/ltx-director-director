"""Qt playback preferences; inference GPU configuration is independent."""
import os

HARDWARE_PLAYBACK_KEY = "playback/hardware_acceleration"


def hardware_playback_enabled(settings=None):
    if settings is None:
        from PySide6.QtCore import QSettings
        # Explicit identity is available before QApplication is constructed.
        settings = QSettings("PromptDirector", "Prompt Director")
    return settings.value(HARDWARE_PLAYBACK_KEY, False, bool)


def configure_playback(environ=None, platform=None, enabled=None):
    environ = os.environ if environ is None else environ
    if enabled is None:
        try:
            enabled = hardware_playback_enabled()
        except ModuleNotFoundError:
            enabled = False  # Startup reports missing Qt dependencies itself.
    if not enabled:
        # A comma is Qt FFmpeg's documented empty hardware-backend list.
        # Set before Qt Multimedia initializes; retain explicit user overrides.
        environ.setdefault("QT_FFMPEG_DECODING_HW_DEVICE_TYPES", ",")
        environ.setdefault("QT_DISABLE_HW_TEXTURES_CONVERSION", "1")


def video_frame_image(frame):
    """Make an owned CPU image without QVideoFrame.toImage's offscreen GPU pass.

    Qt can create an EGL/QRhi context even for software-decoded YUV video in
    toImage(). Mapping the decoded planes and converting with libswscale keeps
    preview/cast capture out of that driver path.
    """
    from PySide6.QtGui import QImage
    from PySide6.QtMultimedia import QVideoFrame,QVideoFrameFormat
    if not frame.isValid() or not frame.map(QVideoFrame.MapMode.ReadOnly):return QImage()
    try:
        fmt=frame.surfaceFormat();pixel=fmt.pixelFormat();name=pixel.name
        width,height=frame.width(),frame.height()
        image_format=QVideoFrameFormat.imageFormatFromPixelFormat(pixel)
        if image_format!=QImage.Format.Format_Invalid:
            return QImage(frame.bits(0),width,height,frame.bytesPerLine(0),image_format).copy()
        if name=='Format_Jpeg':return QImage.fromData(bytes(frame.bits(0)))
        formats={'Format_YUV420P':'yuv420p','Format_YV12':'yuv420p',
                 'Format_YUV422P':'yuv422p','Format_NV12':'nv12','Format_NV21':'nv21',
                 'Format_UYVY':'uyvy422','Format_YUYV':'yuyv422',
                 'Format_P010':'p010le','Format_P016':'p016le','Format_YUV420P10':'yuv420p10le',
                 'Format_ARGB8888':'argb','Format_ARGB8888_Premultiplied':'argb',
                 'Format_XRGB8888':'0rgb','Format_ABGR8888':'abgr','Format_XBGR8888':'0bgr'}
        if name not in formats:return QImage()
        import av
        converted=av.VideoFrame(width,height,formats[name])
        for index,plane in enumerate(converted.planes):
            source_index=3-index if name=='Format_YV12' and index else index
            stride=frame.bytesPerLine(source_index);source=frame.bits(source_index)
            buffer=bytearray(plane.buffer_size);count=min(stride,plane.line_size)
            for row in range(plane.height):
                chunk=source[row*stride:row*stride+count]
                offset=row*plane.line_size;buffer[offset:offset+len(chunk)]=chunk
            plane.update(buffer)
        # Preserve the decoder's matrix and full/limited range metadata.
        spaces={'ColorSpace_BT709':1,'ColorSpace_BT601':5,'ColorSpace_BT2020':9}
        if fmt.colorSpace().name in spaces:converted.colorspace=spaces[fmt.colorSpace().name]
        if fmt.colorRange().name=='ColorRange_Full':converted.color_range=2
        elif fmt.colorRange().name=='ColorRange_Video':converted.color_range=1
        rgb=converted.to_ndarray(format='rgb24')
        return QImage(rgb.data,width,height,rgb.strides[0],QImage.Format.Format_RGB888).copy()
    finally:
        frame.unmap()
