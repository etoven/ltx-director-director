"""Bounded PCM audition with live mix updates and uninterrupted sample position."""
import copy
import numpy as np
from PySide6.QtCore import QObject,QIODevice,QTimer,Signal
from PySide6.QtMultimedia import QAudioFormat,QAudioSink,QtAudio
from .source_audio import apply_mix,mix_values


class LivePCM(QIODevice):
    def __init__(self,samples,config,parent=None):
        super().__init__(parent);self.samples=samples;self.cursor=0;self.config=dict(config)
        self.levels=(-60.,-60.);self.open(QIODevice.OpenModeFlag.ReadOnly)
    def isSequential(self):return True
    def bytesAvailable(self):return max(1,self.samples.shape[1])*4+super().bytesAvailable()
    def readData(self,maximum):
        count=maximum//4
        length=self.samples.shape[1]
        if count<=0 or not length:return b''
        indices=(np.arange(count)+self.cursor)%length
        block=apply_mix(self.samples[:,indices],self.config)
        self.cursor+=count
        peaks=np.max(np.abs(block),axis=1)
        self.levels=tuple(float(20*np.log10(max(1e-3,value))) for value in peaks)
        return (np.clip(block.T,-1,1)*32767).astype('<i2').tobytes()
    def writeData(self,data):return -1


class LiveAudioPreview(QObject):
    positionChanged=Signal(int)
    stopped=Signal()
    def __init__(self,parent):
        super().__init__(parent);self.sink=None;self.device=None;self.playing=False
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.tick)
    def start(self,samples,clip):
        self.stop();fmt=QAudioFormat();fmt.setSampleRate(48000);fmt.setChannelCount(2);fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self.device=LivePCM(samples,mix_values(clip),self);self.sink=QAudioSink(fmt,self)
        self.sink.setBufferSize(4800);self.playing=True;self.sink.start(self.device);self.timer.start()
    def set_mix(self,clip):
        if self.device is not None:self.device.config=mix_values(clip)
    def tick(self):
        if self.sink is None:return
        self.positionChanged.emit((self.sink.processedUSecs()//1000)%max(1,round(self.device.samples.shape[1]/48)))
        if self.sink.state()==QtAudio.State.IdleState:self.sink.resume()
    def stop(self):
        self.timer.stop();self.playing=False
        self.stopped.emit()
        if self.sink is not None:self.sink.stop();self.sink.deleteLater();self.sink=None
        if self.device is not None:self.device.close();self.device.deleteLater();self.device=None
