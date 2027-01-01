"""Audition the assembled sequence while seeking, preserving playback intent."""
from PySide6.QtCore import QObject, QTimer
from PySide6.QtMultimedia import QMediaPlayer


class AudioScrubber(QObject):
    def __init__(self,player,parent=None):
        super().__init__(parent)
        self.player=player;self.active=False;self.dragging=False;self.resume=False;self.target=None
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(140)
        self.timer.timeout.connect(self.finish)
        # Let the decoder produce audio between mouse events. Keep only the
        # newest outstanding seek and always deliver the release position.
        self.sample = QTimer(self, interval=65, singleShot=True)
        self.sample.timeout.connect(self.flush_sample)
        self.pending = False

    def begin(self):
        if not self.active:
            self.resume=self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState
        self.sample.stop();self.pending=False
        self.target=None
        self.active=True;self.dragging=True;self.timer.stop()

    def seek(self,position):
        if not self.active:
            self.resume=self.player.playbackState()==QMediaPlayer.PlaybackState.PlayingState
        self.active=True;self.target=position
        self.timer.start()
        self.pending = True
        if not self.sample.isActive():
            self.flush_sample()

    def flush_sample(self):
        if not self.pending or not self.active:
            return
        self.pending = False
        self.sample.start()
        self.player.setPosition(self.target)
        # The player already has the sequence's mixed audio and video. Brief
        # playback provides an audible sample even when the transport is paused.
        if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            self.player.play()

    def end(self):
        self.dragging=False
        if self.target is None:
            self.cancel()
        elif self.active:
            self.flush_sample()
            self.timer.start()

    def finish(self):
        if not self.active or self.target is None:return
        if not self.resume:
            self.player.pause();self.player.setPosition(self.target)
        if not self.dragging:self.active=False

    def cancel(self):
        self.sample.stop();self.pending=False
        self.timer.stop();self.active=False;self.dragging=False;self.resume=False;self.target=None
