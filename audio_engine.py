"""Qt playback with a PyAV PCM fallback for missing Windows codecs (notably FLAC)."""
from pathlib import Path
import os
import tempfile
from PyQt5.QtCore import QObject, QThread, QTimer, QFile, QIODevice, pyqtSignal
from playback_types import Playback as QMediaPlayer, AudioStatus as QAudio


class DecodeAudio(QThread):
    ready = pyqtSignal(int, str, int)
    failed = pyqtSignal(int, str)

    def __init__(self, generation, path):
        super().__init__()
        self.generation, self.path = generation, path

    def run(self):
        temporary = None
        try:
            import av
            handle, temporary = tempfile.mkstemp(prefix='music-pcm-', suffix='.pcm')
            size = 0
            with os.fdopen(handle, 'wb') as output, av.open(self.path) as container:
                resampler = av.AudioResampler(format='s16', layout='stereo', rate=44100)
                for packet in container.demux(audio=0):
                    if self.isInterruptionRequested(): return
                    try:
                        frames = packet.decode()
                    except av.error.InvalidDataError:
                        # Some existing FLACs have a trailing tag/junk packet;
                        # retain valid decoded audio instead of discarding the song.
                        continue
                    for frame in frames:
                        for decoded in resampler.resample(frame):
                            data = bytes(decoded.planes[0])[:decoded.samples * 4]
                            output.write(data)
                            size += len(data)
                for decoded in resampler.resample(None):
                    data = bytes(decoded.planes[0])[:decoded.samples * 4]
                    output.write(data)
                    size += len(data)
            if not size: raise ValueError('没有可播放的音频流')
            if not self.isInterruptionRequested():
                self.ready.emit(self.generation, temporary, size * 1000 // 176400)
                temporary = None
        except Exception as error:
            self.failed.emit(self.generation, str(error))
        finally:
            if temporary:
                Path(temporary).unlink(missing_ok=True)


class AudioEngine(QObject):
    positionChanged = pyqtSignal(int)
    durationChanged = pyqtSignal(int)
    stateChanged = pyqtSignal(int)
    mediaStatusChanged = pyqtSignal(int)
    errorOccurred = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.qt = None
        self.notify_interval = 500
        self.mode = 'qt'
        self.path = ''
        self.generation = 0
        self.workers = []
        self.audio = None
        self.buffer = None
        self.pcm_path = None
        self.requested = False
        self._state = QMediaPlayer.StoppedState
        self._volume, self._muted = 60, False
        self._error, self._message = QMediaPlayer.NoError, ''
        self._duration, self.offset, self.pending_seek = 0, 0, 0
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(lambda: self.positionChanged.emit(self.position()))

    def setNotifyInterval(self, value):
        self.notify_interval = value
        if self.qt: self.qt.setNotifyInterval(value)

    def ensure_qt(self):
        if self.qt is not None: return
        from PyQt5.QtMultimedia import QMediaPlayer
        self.qt = QMediaPlayer(self)
        self.qt.positionChanged.connect(lambda value: self.positionChanged.emit(value) if self.mode == 'qt' else None)
        self.qt.durationChanged.connect(lambda value: self.durationChanged.emit(value) if self.mode == 'qt' else None)
        self.qt.stateChanged.connect(self.qt_state)
        self.qt.mediaStatusChanged.connect(self.qt_status)
        self.qt.error.connect(self.qt_error)
        self.qt.setNotifyInterval(self.notify_interval)
        self.qt.setVolume(self._volume)
        self.qt.setMuted(self._muted)

    def set_path(self, path):
        if not path and self.qt is None:
            self.path = ''
            self.set_state(QMediaPlayer.StoppedState)
            self.positionChanged.emit(0)
            return
        from PyQt5.QtCore import QUrl
        from PyQt5.QtMultimedia import QMediaContent
        self.setMedia(QMediaContent(QUrl.fromLocalFile(path)) if path else QMediaContent())

    def setMedia(self, content):
        if not content.canonicalUrl().isEmpty(): self.ensure_qt()
        self.generation += 1
        for worker in self.workers: worker.requestInterruption()
        self.requested = False
        self.mode = 'switching'
        if self.qt: self.qt.stop()
        if self.audio: self.audio.stop()
        self.release_pcm()
        self.timer.stop()
        self.buffer = None
        self._duration = self.offset = self.pending_seek = 0
        self._error, self._message = QMediaPlayer.NoError, ''
        self.path = content.canonicalUrl().toLocalFile()
        self.mode = 'qt'
        if self.qt: self.qt.setMedia(content)
        self.set_state(QMediaPlayer.StoppedState)
        self.positionChanged.emit(0)

    def play(self):
        self.requested = True
        if self.mode == 'qt' and self.qt: self.qt.play()
        elif self.mode == 'pcm':
            if self.audio.state() == QAudio.SuspendedState:
                self.audio.resume()
            else:
                self.start_pcm(self.pending_seek)
            self.timer.start()
            self.set_state(QMediaPlayer.PlayingState)

    def pause(self):
        self.requested = False
        if self.mode == 'qt' and self.qt: self.qt.pause()
        elif self.audio: self.audio.suspend()
        self.timer.stop()
        self.set_state(QMediaPlayer.PausedState)

    def stop(self):
        self.requested = False
        if self.mode == 'qt' and self.qt: self.qt.stop()
        elif self.audio: self.audio.stop()
        self.pending_seek = self.offset = 0
        self.timer.stop()
        self.set_state(QMediaPlayer.StoppedState)
        self.positionChanged.emit(0)

    def qt_state(self, state):
        if self.mode == 'qt': self.set_state(state)

    def qt_status(self, status):
        if self.mode != 'qt': return
        if status == QMediaPlayer.InvalidMedia and self.path:
            self.fallback()
        else:
            self.mediaStatusChanged.emit(status)

    def qt_error(self, error):
        if error and self.mode == 'qt':
            if self.path and Path(self.path).is_file(): self.fallback()
            else: self.fail(self.qt.errorString() or '文件不存在或不可读取')

    def fallback(self):
        if self.mode != 'qt': return
        self.mode = 'loading'
        self.qt.stop()
        self.mediaStatusChanged.emit(QMediaPlayer.LoadingMedia)
        worker = DecodeAudio(self.generation, self.path)
        self.workers.append(worker)
        worker.ready.connect(self.accept_pcm)
        worker.failed.connect(lambda generation, message: self.fail(message) if generation == self.generation else None)
        worker.finished.connect(lambda: self.release_worker(worker))
        worker.start()

    def release_worker(self, worker):
        if worker in self.workers: self.workers.remove(worker)
        worker.deleteLater()

    def release_pcm(self):
        if self.buffer:
            self.buffer.close()
            self.buffer.deleteLater()
            self.buffer = None
        if self.pcm_path:
            Path(self.pcm_path).unlink(missing_ok=True)
            self.pcm_path = None

    def accept_pcm(self, generation, path, duration):
        from PyQt5.QtMultimedia import QAudioFormat, QAudioOutput
        if generation != self.generation:
            Path(path).unlink(missing_ok=True)
            return
        if self.audio:
            self.audio.stop()
            self.audio.deleteLater()
        format = QAudioFormat()
        format.setSampleRate(44100)
        format.setChannelCount(2)
        format.setSampleSize(16)
        format.setCodec('audio/pcm')
        format.setByteOrder(QAudioFormat.LittleEndian)
        format.setSampleType(QAudioFormat.SignedInt)
        self.audio = QAudioOutput(format, self)
        self.audio.setVolume(0 if self._muted else self._volume / 100)
        self.audio.stateChanged.connect(self.pcm_state)
        self.release_pcm()
        self.pcm_path = path
        self.buffer = QFile(path, self)
        if not self.buffer.open(QIODevice.ReadOnly):
            self.fail('无法读取播放缓存')
            self.release_pcm()
            return
        self.mode = 'pcm'
        self._duration = duration
        self.durationChanged.emit(self._duration)
        self.mediaStatusChanged.emit(QMediaPlayer.LoadedMedia)
        if self.requested: self.play()

    def start_pcm(self, milliseconds):
        self.audio.stop()
        self.offset = max(0, min(int(milliseconds), self._duration))
        self.pending_seek = self.offset
        self.buffer.seek(self.offset * 176400 // 1000 // 4 * 4)
        self.audio.start(self.buffer)
        if self.audio.error() != QAudio.NoError: self.fail('音频输出设备未能打开')

    def pcm_state(self, state):
        if self.mode == 'pcm' and state == QAudio.IdleState and self.requested and self.buffer and self.buffer.atEnd():
            self.requested = False
            self.timer.stop()
            self.set_state(QMediaPlayer.StoppedState)
            self.mediaStatusChanged.emit(QMediaPlayer.EndOfMedia)

    def setPosition(self, value):
        if self.mode == 'qt' and self.qt: self.qt.setPosition(value)
        else:
            self.pending_seek = max(0, min(int(value), self._duration))
            if self.mode == 'pcm':
                if self.requested: self.start_pcm(self.pending_seek)
                else:
                    self.audio.stop()
                    self.offset = self.pending_seek
            self.positionChanged.emit(self.pending_seek)

    def position(self):
        if self.mode == 'qt' and self.qt: return self.qt.position()
        if self.mode == 'pcm' and self.audio:
            return min(self._duration, self.offset + int(self.audio.processedUSecs() // 1000))
        return self.pending_seek

    def duration(self):
        return self.qt.duration() if self.mode == 'qt' and self.qt else self._duration

    def state(self): return self._state
    def error(self): return self._error
    def errorString(self): return self._message

    def set_state(self, state):
        self._state = state
        self.stateChanged.emit(state)

    def fail(self, message):
        self._error, self._message = QMediaPlayer.FormatError, message
        self.requested = False
        self.set_state(QMediaPlayer.StoppedState)
        self.errorOccurred.emit(self._error)

    def setVolume(self, value):
        self._volume = value
        if self.qt: self.qt.setVolume(value)
        if self.audio: self.audio.setVolume(0 if self._muted else value / 100)

    def setMuted(self, value):
        self._muted = value
        if self.qt: self.qt.setMuted(value)
        if self.audio: self.audio.setVolume(0 if value else self._volume / 100)

    def shutdown(self):
        self.stop()
        self.generation += 1
        for worker in list(self.workers): worker.requestInterruption()
        for worker in list(self.workers): worker.wait(3000)
        self.release_pcm()
