"""Para el karaoke: baja la voz del cantante.

La voz casi siempre va al centro (igual en las dos bocinas): se resta un lado del otro y se
regresan los bajos, que tambien van al centro. No queda perfecto en todas. El reproductor se
queda mudo y ffmpeg da el mismo sonido, en el mismo segundo, ya sin la voz.
Apagado no toca nada.
"""
import os
import subprocess
import threading

from PySide6.QtCore import QObject, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices, QAudio

from . import engine
from .config import log_error

RATE = 44100
FILTER = ("aformat=sample_rates=44100:channel_layouts=stereo,asplit[a][b];[a]pan=mono|c0=0.8*c0-0.8*c1[s];"
          "[b]pan=mono|c0=0.5*c0+0.5*c1,lowpass=f=160:p=1,lowpass=f=160:p=1[l];[s][l]amix=inputs=2:normalize=0,pan=stereo|c0=c0|c1=c0")


def _bytes(ms):
    return int(ms * RATE / 1000) * 4


class _Reader:
    """Un ffmpeg que va dando el sonido desde cierto milisegundo."""

    def __init__(self, src, ms):
        self.buf = bytearray()
        self.room = threading.Condition()
        self.closed = self.ended = False
        exe = os.path.join(str(engine.ffmpeg_dir() or ""), "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        self.p = subprocess.Popen([exe, "-loglevel", "quiet", "-ss", f"{ms / 1000:.3f}", "-i", src, "-vn", "-filter_complex", FILTER,
                                   "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while True:
            data = self.p.stdout.read(16384)
            with self.room:
                if not data or self.closed:
                    self.ended = True
                    return
                self.buf += data
                while len(self.buf) > _bytes(15000) and not self.closed:
                    self.room.wait(1)

    def take(self, n):
        with self.room:
            n = min(n, len(self.buf)) // 4 * 4
            out = bytes(self.buf[:n])
            del self.buf[:n]
            self.room.notify()
            return out

    def close(self):
        with self.room:
            self.closed = True
            self.room.notify()
        self.p.kill()


class NoVoice(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.on = False
        self.src = self.reader = self.sink = self.out = None
        self.base = 0        # milisegundo de la cancion con que empezo el sink
        self.fails = 0
        self.checks = 0
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)

    def turn(self, on):
        self.on = on
        self.fails = 0
        if on:
            self.timer.start()
        else:
            self.timer.stop()
            self._stop()

    def _stop(self):
        self.win.audio.setMuted(False)
        if self.reader:
            self.reader.close()
        if self.sink:
            self.sink.stop()
            self.sink.deleteLater()
        self.reader = self.sink = self.out = self.src = None

    def _tick(self):
        w, p = self.win, self.win.player
        src = None if w.on_loading else w.sound_source()
        if src != self.src:
            self._stop()
            self.fails = 0
            self.src = src
        if not src or self.fails > 2:
            return
        if not w.is_playing or p.playbackRate() != 1:
            if p.playbackRate() != 1:
                self._stop()
            elif self.sink and self.sink.state() != QAudio.State.SuspendedState:
                self.sink.suspend()
            return
        now = p.position()
        if self.reader is None:
            self.base = now
            try:
                self.reader = _Reader(src, now)
            except OSError as e:
                log_error(f"Bajar la voz: {e}")
                self.fails = 9
            return
        if self.sink is None:
            late = max(0, now - self.base)
            have = len(self.reader.buf)
            if have >= _bytes(late + 400) or (self.reader.ended and have > _bytes(late)):
                self.reader.take(_bytes(late))
                self.base += late
                self._open()
            elif self.reader.ended or late > 14000:
                self.fails += 1
                self._again()
            return
        if self.sink.state() == QAudio.State.SuspendedState:
            self.sink.resume()
        self._feed()
        self.checks += 1
        if self.checks % 12 == 0:
            off = self.heard() - now
            if -1500 < off < -120:   # va atrasada: se salta ese cachito
                self.base += len(self.reader.take(_bytes(-off))) * 1000 / (RATE * 4)
            elif abs(off) > 120:     # adelantaste o regresaste la cancion
                self._again()

    def heard(self):
        """El milisegundo que se esta oyendo: lo entregado menos lo que falta por salir de la bocina."""
        waiting = (self.sink.bufferSize() - self.sink.bytesFree()) * 1000 / (RATE * 4)
        return self.base + self.sink.processedUSecs() / 1000 - waiting

    def _again(self):
        src = self.src
        self._stop()
        self.src = src

    def _open(self):
        f = QAudioFormat()
        f.setSampleRate(RATE)
        f.setChannelCount(2)
        f.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        dev = self.win.audio.device()
        self.sink = QAudioSink(dev if not dev.isNull() else QMediaDevices.defaultAudioOutput(), f)
        self.sink.setBufferSize(_bytes(250))
        self.sink.setVolume(self.win.audio.volume())
        self.out = self.sink.start()
        self.checks = 0
        if self.out is None:
            log_error("Bajar la voz: la bocina no abrio")
            self.fails = 9
            self._again()
            return
        self._feed()
        self.win.audio.setMuted(True)

    def _feed(self):
        self.sink.setVolume(self.win.audio.volume())
        n = self.sink.bytesFree()
        if n > 0:
            d = self.reader.take(n)
            if d:
                self.out.write(d)
