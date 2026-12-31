import os
import random
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
from pathlib import Path
import queue as _queue

from PySide6.QtCore import (Qt, QSize, QUrl, QThread, QThreadPool, QRunnable, QObject, Signal, QTimer, QRect, QPoint, QEvent)
from PySide6.QtGui import (QCursor, QPen, QPixmap, QIcon, QPainter, QPainterPath, QColor, QFont, QFontMetrics, QShortcut,
                           QKeySequence, QActionGroup, QDesktopServices, QGuiApplication)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QListWidget, QListWidgetItem, QStackedWidget, QToolButton, QSlider,
                               QMenu, QStyledItemDelegate, QStyle, QDialog, QComboBox, QProgressBar,
                               QFileDialog, QMessageBox, QInputDialog, QPlainTextEdit, QAbstractItemView,
                               QCheckBox, QButtonGroup, QSizePolicy)

from . import channels, engine, finder, library, lists, sesion, updater, usb
from .history import History, video_id
from .kids import Kids
from .saved import Saved
from .suggest import Suggest
from .config import (APP_NAME, VERSION, GITHUB_REPO, ERROR_FILE, Settings, base_dir, log_error)
from .style import QSS, GOLD

# ---------------------------------------------------------------- utilidades


HOME = 3      # pagina de Inicio
HISTORY = 50  # categoria del Inicio


class _Sig(QObject):
    ok = Signal(object)
    fail = Signal(str)


class _Fn(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.s = _Sig()
        self.setAutoDelete(False)

    def run(self):
        try:
            r = self.fn()
        except Exception as e:  # noqa
            log_error(traceback.format_exc())
            self.s.fail.emit(str(e))
            return
        self.s.ok.emit(r)


_alive = set()


def run_bg(fn, ok=None, fail=None, pool=None):
    t = _Fn(fn)
    _alive.add(t)
    if ok:
        t.s.ok.connect(ok)
    if fail:
        t.s.fail.connect(fail)
    t.s.ok.connect(lambda *_: _alive.discard(t))
    t.s.fail.connect(lambda *_: _alive.discard(t))
    (pool or QThreadPool.globalInstance()).start(t)


def fmt_time(sec):
    sec = int(max(0, sec))
    return f"{sec // 60}:{sec % 60:02d}"


def rounded(pm: QPixmap, r=10) -> QPixmap:
    out = QPixmap(pm.size())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, pm.width(), pm.height(), r, r)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


_cover_cache = {}


def placeholder(size):
    pm = QPixmap(size, size)
    pm.fill(QColor("#2a2208"))
    p = QPainter(pm)
    p.setPen(QColor(GOLD))
    f = QFont("Segoe UI", int(size * 0.45))
    p.setFont(f)
    p.drawText(QRect(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "♪")
    p.end()
    return pm


def square_pix(data: bytes, size: int):
    pm = QPixmap()
    if not data or not pm.loadFromData(data):
        return None
    pm = pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    x = (pm.width() - size) // 2
    y = (pm.height() - size) // 2
    return pm.copy(x, y, size, size)


def cover_pix(path: Path, size=56) -> QPixmap:
    key = (str(path), size)
    if key in _cover_cache:
        return _cover_cache[key]
    pm = square_pix(library.cover_bytes(path), size) or placeholder(size)
    pm = rounded(pm, 8)
    _cover_cache[key] = pm
    return pm


# ---------------------------------------------------------------- lista de canciones

class SongList(QListWidget):
    playRequested = Signal(object)
    favRequested = Signal(object)

    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def mouseReleaseEvent(self, e):
        it = self.itemAt(e.pos())
        if it is not None and e.button() == Qt.MouseButton.LeftButton and not (e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)):
            w = self.viewport().width()
            if e.pos().x() > w - 64:
                self.playRequested.emit(it)
                return
            if w - 120 < e.pos().x() <= w - 64:
                self.favRequested.emit(it)
                return
        super().mouseReleaseEvent(e)


class SongDelegate(QStyledItemDelegate):
    def __init__(self, win):
        super().__init__()
        self.win = win

    def sizeHint(self, opt, idx):
        return QSize(opt.rect.width(), 72)

    def paint(self, p, opt, idx):
        song = idx.data(Qt.ItemDataRole.UserRole)
        r = opt.rect
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if opt.state & QStyle.StateFlag.State_Selected:
            p.fillRect(r, QColor(217, 176, 56, 40))
        elif opt.state & QStyle.StateFlag.State_MouseOver:
            p.fillRect(r, QColor(255, 255, 255, 14))
        p.drawPixmap(r.left() + 12, r.top() + 8, cover_pix(song.path, 56))
        current = self.win.current_path == song.path
        tcol = QColor(GOLD) if current else QColor("#ffffff")
        right = r.right() - 130
        x = r.left() + 80
        f = QFont("Segoe UI", 11)
        f.setBold(True)
        p.setFont(f)
        p.setPen(tcol)
        fm = QFontMetrics(f)
        p.drawText(QRect(x, r.top() + 10, right - x, 26), Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(song.title, Qt.TextElideMode.ElideRight, right - x))
        f2 = QFont("Segoe UI", 9)
        f2.setBold(True)
        p.setFont(f2)
        p.setPen(QColor("#9a9a9a"))
        meta = song.meta() + (f" · {fmt_time(song.duration)}" if song.duration else "")
        p.drawText(QRect(x, r.top() + 38, right - x, 22), Qt.AlignmentFlag.AlignVCenter, meta)
        # corazon
        fav = self.win.store.is_fav(song.name)
        hf = QFont("Segoe UI Symbol", 15)
        p.setFont(hf)
        p.setPen(QColor("#ff4d5e") if fav else QColor("#555555"))
        p.drawText(QRect(r.right() - 118, r.top(), 50, r.height()), Qt.AlignmentFlag.AlignCenter, "♥" if fav else "♡")
        # play / pausa
        p.setPen(QColor(GOLD))
        pf = QFont("Segoe UI Symbol", 17)
        p.setFont(pf)
        playing = current and self.win.is_playing
        p.drawText(QRect(r.right() - 62, r.top(), 52, r.height()), Qt.AlignmentFlag.AlignCenter, "❚❚" if playing else "▶")
        p.restore()


class ClickSlider(QSlider):
    """Slider que salta donde haces clic."""
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.maximum() > 0:
            v = self.minimum() + (self.maximum() - self.minimum()) * e.position().x() / max(1, self.width())
            self.setValue(int(v))
            self.sliderMoved.emit(int(v))
        super().mousePressEvent(e)


# ---------------------------------------------------------------- descargas

class OnlineSong:
    """Resultado de la busqueda que se oye sin bajarlo. En la cola hace de cancion."""
    path = None

    def __init__(self, r, video=False):
        self.video = video
        self.title = r["title"]
        self.url = r["url"]          # "" = solo se sabe el nombre; se busca al ponerla
        self.thumb = r.get("thumb")
        self.channel = r.get("channel") or ""
        self.start = 0               # milisegundo donde empieza


def down_icon(color="#d4af37", s=40):
    """Flechita de descarga dibujada (el emoji sale distinto en cada Windows)."""
    pm = QPixmap(s, s)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(color), s * 0.11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    m = s // 2
    p.drawLine(m, int(s * .14), m, int(s * .62))
    p.drawLine(m, int(s * .62), int(s * .29), int(s * .41))
    p.drawLine(m, int(s * .62), int(s * .71), int(s * .41))
    p.drawLine(int(s * .18), int(s * .86), int(s * .82), int(s * .86))
    p.end()
    return QIcon(pm)


class FullBar(QWidget):
    """Controles de la pantalla completa: salen al mover el mouse y se esconden solos."""

    def __init__(self, page):
        super().__init__(page, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("player")
        self.page = page
        win = self.win = page.win
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 8, 16, 8)
        self.play = QPushButton("▶")
        self.play.setObjectName("play")
        self.play.clicked.connect(win.toggle_play)
        ant = QPushButton("⏮")
        sig = QPushButton("⏭")
        for b, f in ((ant, win.prev_song), (sig, win.next_song)):
            b.setObjectName("icon")
            b.clicked.connect(f)
        self.time = QLabel("0:00 / 0:00")
        self.time.setStyleSheet("font-weight:700;")
        self.seek = ClickSlider(Qt.Orientation.Horizontal)
        self.seek.sliderMoved.connect(win.player.setPosition)
        self.dl = QPushButton("Descargar")
        self.dl.setObjectName("outline")
        self.dl.setIcon(down_icon())
        self.dl.clicked.connect(lambda: win.pick_download(self.dl))
        salir = QPushButton("⛶ Salir")
        salir.setObjectName("outline")
        salir.clicked.connect(page.toggle_full)
        for w in (ant, self.play, sig, self.time):
            h.addWidget(w)
        h.addWidget(self.seek, 1)
        h.addWidget(self.dl)
        h.addWidget(salir)
        self.last = None
        self.moved = 0.0
        self.tick = QTimer(self)
        self.tick.setInterval(150)
        self.tick.timeout.connect(self.refresh)

    def start(self):
        self.last = None
        self.tick.start()
        self.refresh()

    def stop(self):
        self.tick.stop()
        self.hide()
        self.page.screen.unsetCursor()

    def refresh(self):
        s = self.page.screen
        if not s.isFullScreen():
            self.stop()
            return
        pos = QCursor.pos()
        if pos != self.last:
            self.last = pos
            self.moved = time.monotonic()
        ver = (time.monotonic() - self.moved < 2.5 or not self.win.is_playing or self.seek.isSliderDown()
               or QApplication.activePopupWidget() is not None or (self.isVisible() and self.geometry().contains(pos)))
        # si te cambiaste a otro programa no se queda estorbando encima
        if QApplication.applicationState() != Qt.ApplicationState.ApplicationActive:
            ver = False
        if ver:
            p = self.win.player
            if not self.seek.isSliderDown():
                self.seek.setRange(0, p.duration())
                self.seek.setValue(p.position())
            self.time.setText("Cargando..." if self.win.on_loading else f"{fmt_time(p.position() / 1000)} / {fmt_time(p.duration() / 1000)}")
            self.play.setText("❚❚" if self.win.is_playing else "▶")
            if not self.isVisible():
                g = s.screen().geometry()
                alto = self.sizeHint().height()
                self.setGeometry(g.x() + 24, g.bottom() - alto - 24, g.width() - 48, alto)
                self.show()
                self.raise_()
                s.unsetCursor()
        elif self.isVisible():
            self.hide()
            s.setCursor(Qt.CursorShape.BlankCursor)


class VideoPage(QWidget):
    """Pantalla para ver el video. Un clic o espacio: pausa; doble clic o F: pantalla completa; Esc: regresar."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.full = None
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(12, 6, 12, 6)
        top = QHBoxLayout()
        b = QPushButton("← Regresar")
        b.setObjectName("outline")
        b.setToolTip("El audio sigue sonando")
        b.clicked.connect(win.close_video)
        self.title = QLabel("")
        self.title.setStyleSheet("font-weight:800;font-size:15px;")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.speed = QPushButton("1x")
        self.speed.setObjectName("outline")
        self.speed.setToolTip("Velocidad")
        self.speed.clicked.connect(self.pick_speed)
        self.quality = QPushButton("720p")
        self.quality.setObjectName("outline")
        self.quality.setToolTip("Calidad del video")
        self.quality.clicked.connect(self.pick_quality)
        self.lyr = QPushButton("🎤 Letra")
        self.lyr.setObjectName("outline")
        self.lyr.setToolTip("Ver la letra; el video se queda en chiquito")
        self.lyr.clicked.connect(win.open_lyrics)
        f = QPushButton("⛶ Pantalla completa")
        f.setObjectName("outline")
        f.clicked.connect(self.toggle_full)
        top.addWidget(b)
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(self.title)
        self.channel = QPushButton("")
        self.channel.setStyleSheet("background:transparent;border:none;color:#9a9a9a;font-weight:600;font-size:12px;text-align:left;padding:0;")
        self.channel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.channel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.channel.setToolTip("Ver más videos de este canal")
        self.channel.clicked.connect(lambda: win.online and win.see_channel({"url": win.online.url, "channel": win.online.channel}))
        names.addWidget(self.channel)
        top.addLayout(names, 1)
        self.follow = QPushButton("＋ Seguir")
        self.follow.setObjectName("outline")
        self.follow.setToolTip("Sus videos nuevos salen en Inicio → Siguiendo")
        self.follow.clicked.connect(lambda: win.online and win.toggle_follow({"url": win.online.url, "channel": win.online.channel}))
        top.addWidget(self.follow)
        top.addWidget(self.lyr)
        top.addWidget(self.speed)
        top.addWidget(self.quality)
        top.addWidget(f)
        self.v.addLayout(top)
        # La pantalla flota encima de este hueco: es la misma que se encoge a la ventanita
        self.hole = QWidget()
        self.hole.installEventFilter(self)
        self.v.addWidget(self.hole, 1)
        self.screen = QVideoWidget(win.root)
        self.screen.setStyleSheet("background:black;")
        self.screen.installEventFilter(self)
        self.screen.hide()
        self.bar = FullBar(self)
        # Un clic pausa y dos llenan la pantalla: se espera tantito para saber cual fue
        self.click = QTimer(self)
        self.click.setSingleShot(True)
        self.click.setInterval(250)
        self.click.timeout.connect(self.one_click)
        self.clicked_pause = False
        self.double = False
        self.opened = 0.0

    def show_channel(self):
        """El canal, cuando salio el video y si lo sigues."""
        s = self.win.online
        ok = bool(s and s.video and s.channel and engine._is_youtube(s.url or "") and not self.win.kids.on)
        self.channel.setVisible(ok)
        self.follow.setVisible(ok)
        if ok:
            cid, date = channels.known(s.url)
            self.channel.setText(" · ".join(x for x in (s.channel, channels.ago(date)) if x).replace("&", "&&") + "  ›")
            self.follow.setText("✓ Siguiendo" if cid and self.win.channels.follows(cid) else "＋ Seguir")

    def pick_quality(self):
        s = self.win.online
        hay = engine.video_qualities(s.url) if s else []
        m = QMenu(self)
        if not hay:
            m.addAction("Este video trae una sola calidad" if s and not self.win.on_loading else "Espera a que cargue").setEnabled(False)
        for n in hay:
            a = m.addAction({1080: "1080p · Full HD", 720: "720p · HD", 360: "360p · gasta poco internet"}.get(n, f"{n}p"))
            a.setCheckable(True)
            a.setChecked(self.quality.text() == f"{n}p")
            a.triggered.connect(lambda _=False, n=n: self.set_quality(n))
        m.exec(self.quality.mapToGlobal(QPoint(0, self.quality.height())))

    def set_quality(self, n):
        self.win.settings["watch_quality"] = n
        s = self.win.online
        if s and s.video:
            self.win.start_online(s, pos=max(self.win.player.position(), self.win.on_retry_pos))   # sigue en el mismo segundo

    def show_quality(self, s):
        hay = [n for n in engine.video_qualities(s.url) if n <= self.win.settings["watch_quality"]]
        todas = engine.video_qualities(s.url)
        self.quality.setText(f"{hay[0] if hay else todas[-1]}p" if todas else "Calidad")

    def pick_speed(self):
        m = QMenu(self)
        for v in (0.5, 0.75, 1, 1.25, 1.5, 1.75, 2):
            a = m.addAction("Normal" if v == 1 else f"{v}x")
            a.setCheckable(True)
            a.setChecked(self.win.player.playbackRate() == v)
            a.triggered.connect(lambda _=False, v=v: self.set_speed(v))
        m.exec(self.speed.mapToGlobal(QPoint(0, self.speed.height())))

    def set_speed(self, v):
        self.win.player.setPlaybackRate(v)
        self.speed.setText(f"{v}x")

    def one_click(self):
        self.clicked_pause = True
        self.win.toggle_play()

    def toggle_full(self):
        full = not self.screen.isFullScreen()
        self.screen.setFullScreen(full)
        if full:
            self.screen.activateWindow()
            self.screen.setFocus()
            self.bar.start()
        else:
            self.bar.stop()
            self.win.fit_screen()
            QTimer.singleShot(0, self.win.fit_screen)

    def jump(self, ms):
        p = self.win.player
        if not self.win.on_loading and p.duration() > 0:
            p.setPosition(max(0, min(p.position() + ms, p.duration() - 1000)))

    def eventFilter(self, o, e):
        if o is self.hole:
            if e.type() in (QEvent.Type.Resize, QEvent.Type.Move):
                self.win.fit_screen()
            return False
        if self.win.mini is not None and not self.win.mini.isHidden():
            return self.win.mini.eventFilter(o, e)
        if (e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick)
                and time.monotonic() - self.opened < 0.6):
            return True   # es el segundo clic de cuando lo abrio con doble clic
        if e.type() == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            self.clicked_pause = self.double = False
        if e.type() == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton:
            if not self.double and not self.win.on_loading:
                self.click.start()
            return True
        if e.type() == QEvent.Type.MouseButtonDblClick and e.button() == Qt.MouseButton.LeftButton:
            self.double = True
            self.click.stop()
            if self.clicked_pause:   # fue doble clic lento: se deshace la pausa del primero
                self.clicked_pause = False
                self.win.toggle_play()
            self.toggle_full()
            return True
        if e.type() == QEvent.Type.KeyPress:
            if e.key() == Qt.Key.Key_Escape and self.screen.isFullScreen() or e.key() == Qt.Key.Key_F:
                self.toggle_full()
                return True
            if e.key() == Qt.Key.Key_Space and self.screen.isFullScreen():
                self.win.toggle_play()
                return True
            if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
                self.jump(10000 if e.key() == Qt.Key.Key_Right else -10000)
                return True
        return super().eventFilter(o, e)


class DownloadWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(int, str)
    failed = Signal(int, str, bool)   # el bool: se arregla entrando con tu cuenta

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.q = _queue.Queue()
        self.cancelled = set()
        self.files = {}       # descarga -> nombres de archivo, para meterlos a su playlist
        self._stop = False

    def add(self, did, url, kind="audio"):
        # la calidad se fija al ponerla en cola
        self.q.put((did, url, kind, self.settings["video_quality" if kind == "video" else "quality"]))

    def cancel(self, did):
        self.cancelled.add(did)

    def run(self):
        while not self._stop:
            try:
                did, url, kind, quality = self.q.get(timeout=0.5)
            except _queue.Empty:
                continue
            if did in self.cancelled:
                self.failed.emit(did, "Cancelada", False)
                continue
            try:
                prog = lambda pct, txt, d=did: self.progress.emit(d, pct, txt)  # noqa: E731
                canc = lambda d=did: self._stop or d in self.cancelled  # noqa: E731
                if kind == "video":
                    path = engine.download_video(url, Path(self.settings["video_dir"]), quality, prog, canc)
                    self.done.emit(did, path)
                else:
                    info = engine.download(url, Path(self.settings["music_dir"]), quality, prog, canc)
                    self.files[did] = [os.path.basename(f) for f in engine._final_files(info)]
                    self.done.emit(did, "")
            except engine.Cancelled:
                self.failed.emit(did, "Cancelada", False)
            except Exception as e:  # noqa
                log_error(f"Descarga fallo {url}\n{traceback.format_exc()}")
                self.failed.emit(did, engine.explain(e), engine.wants_login(e))

    def stop(self):
        self._stop = True


class UsbCopyWorker(QThread):
    progress = Signal(int, int, str)
    finished_ok = Signal(int, int)
    failed = Signal(str)

    def __init__(self, files, dest, simple):
        super().__init__()
        self.files, self.dest, self.simple = files, dest, simple
        self.cancel = False

    def run(self):
        try:
            d, s = usb.copy_files(self.files, self.dest, self.simple,
                                  lambda i, t, x: self.progress.emit(i, t, x), lambda: self.cancel)
            self.finished_ok.emit(d, s)
        except Exception as e:  # noqa
            log_error(traceback.format_exc())
            self.failed.emit(str(e))


class UsbDialog(QDialog):
    def __init__(self, win, preselected):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Copiar música a USB")
        self.setMinimumWidth(680)
        self.worker = None
        self.sources = []  # (texto, [(Path, subcarpeta)])
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        t = QLabel("Copiar a USB")
        t.setStyleSheet(f"color:{GOLD};font-size:22px;font-weight:800;")
        lay.addWidget(t)

        lay.addWidget(QLabel("1. Elige la USB"))
        row = QHBoxLayout()
        self.drives = QComboBox()
        self.drives.setMinimumHeight(38)
        b1 = QPushButton("Buscar de nuevo")
        b1.clicked.connect(self.refresh_drives)
        b2 = QPushButton("Elegir carpeta...")
        b2.clicked.connect(self.pick_folder)
        row.addWidget(self.drives, 1)
        row.addWidget(b1)
        row.addWidget(b2)
        lay.addLayout(row)

        lay.addWidget(QLabel("2. ¿Qué quieres copiar?"))
        self.what = QComboBox()
        self.what.setMinimumHeight(38)
        lay.addWidget(self.what)
        self.chk_folder = QCheckBox("Guardar dentro de una carpeta con el nombre de la lista")
        self.chk_folder.setChecked(True)
        self.chk_simple = QCheckBox("Nombres compatibles con estéreo de carro (sin acentos ni símbolos)")
        self.chk_simple.setChecked(True)
        lay.addWidget(self.chk_folder)
        lay.addWidget(self.chk_simple)

        self.bar = QProgressBar()
        self.bar.setVisible(False)
        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        self.msg.setStyleSheet("color:#9a9a9a;")
        lay.addWidget(self.bar)
        lay.addWidget(self.msg)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.b_close = QPushButton("Cerrar")
        self.b_close.clicked.connect(self.close_clicked)
        self.b_go = QPushButton("Copiar ahora")
        self.b_go.setObjectName("gold")
        self.b_go.clicked.connect(self.start)
        btns.addWidget(self.b_close)
        btns.addWidget(self.b_go)
        lay.addLayout(btns)

        self.build_sources(preselected)
        self.refresh_drives()

    def build_sources(self, preselected):
        s = self.win
        songs = {x.name: x for x in s.songs}
        if preselected:
            self.what.addItem(f"Canciones seleccionadas ({len(preselected)})")
            self.sources.append(([(x.path, "") for x in preselected], False))
        favs = [songs[n] for n in s.store.favs if n in songs]
        self.what.addItem(f"Favoritas ({len(favs)})")
        self.sources.append(([(x.path, "Favoritas") for x in favs], True))
        for name, names in s.store.playlists.items():
            lst = [songs[n] for n in names if n in songs]
            self.what.addItem(f"Playlist: {name} ({len(lst)})")
            self.sources.append(([(x.path, name) for x in lst], True))
        self.what.addItem(f"Toda mi música ({len(s.songs)})")
        self.sources.append(([(x.path, "") for x in s.songs], False))

    def refresh_drives(self):
        cur = self.drives.currentData()
        self.drives.clear()
        for path, label in usb.list_drives():
            self.drives.addItem(label, path)
        if self.drives.count() == 0:
            self.drives.addItem("No veo ninguna USB (conéctala y toca Buscar de nuevo)", None)
        else:
            self.msg.setText("")

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Elige la USB o carpeta destino")
        if d:
            self.drives.insertItem(0, d, d)
            self.drives.setCurrentIndex(0)

    def start(self):
        dest = self.drives.currentData()
        if not dest:
            self.msg.setText("Primero conecta la USB y toca «Buscar de nuevo», o elige una carpeta.")
            return
        files, use_folder = self.sources[self.what.currentIndex()]
        if not files:
            self.msg.setText("Esa lista está vacía.")
            return
        if not self.chk_folder.isChecked() or not use_folder:
            files = [(p, "") for p, _ in files]
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.b_go.setEnabled(False)
        self.worker = UsbCopyWorker(files, dest, self.chk_simple.isChecked())
        self.worker.progress.connect(self.on_progress)
        self.worker.finished_ok.connect(self.on_done)
        self.worker.failed.connect(self.on_fail)
        self.worker.start()

    def on_progress(self, i, total, txt):
        self.bar.setMaximum(max(total, 1))
        self.bar.setValue(i)
        self.msg.setText(txt)

    def on_done(self, done, skipped):
        self.bar.setValue(self.bar.maximum())
        extra = f" ({skipped} ya estaban)" if skipped else ""
        self.msg.setText(f"✅ Listo: {done} canciones copiadas{extra}. Ya puedes expulsar la USB con seguridad.")
        self.msg.setStyleSheet(f"color:{GOLD};font-weight:700;")
        self.b_go.setEnabled(True)

    def on_fail(self, err):
        self.msg.setText(f"❌ No se pudo copiar: {err}")
        self.b_go.setEnabled(True)

    def close_clicked(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel = True
            self.worker.wait(3000)
        self.accept()


class ErrorDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Último reporte de error")
        self.resize(720, 460)
        lay = QVBoxLayout(self)
        self.txt = QPlainTextEdit()
        self.txt.setReadOnly(True)
        try:
            data = ERROR_FILE.read_text(encoding="utf-8")
        except Exception:
            data = ""
        self.txt.setPlainText(data[-12000:] if data else "Sin errores guardados. Todo bien 💪")
        lay.addWidget(self.txt)
        row = QHBoxLayout()
        row.addStretch(1)
        bc = QPushButton("Copiar")
        bc.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.txt.toPlainText()))
        bb = QPushButton("Borrar reporte")
        bb.clicked.connect(self.clear)
        bx = QPushButton("Cerrar")
        bx.setObjectName("gold")
        bx.clicked.connect(self.accept)
        for b in (bc, bb, bx):
            row.addWidget(b)
        lay.addLayout(row)

    def clear(self):
        try:
            ERROR_FILE.unlink()
        except Exception:
            pass
        self.txt.setPlainText("Sin errores guardados. Todo bien 💪")


# ---------------------------------------------------------------- ventana principal

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} · v{VERSION}")
        self.resize(980, 780)
        self.setMinimumSize(640, 560)
        self.settings = Settings()
        self.store = library.Store()
        self.history = History()
        self.saved = Saved()
        self.channels = channels.Channels()
        self.mini = None
        self.kids = Kids()
        self.noted = 0          # segundo que se apunto en el historial
        self.dl_lists = {}      # descarga -> playlist a la que va
        self.songs = []
        self.view = []          # canciones visibles
        self.queue = []
        self.qidx = -1
        self.current_path = None
        self.online = None      # lo que se esta oyendo sin bajar
        self.on_loading = False
        self.on_set = False    # el reproductor ya tiene la liga (y no la cancion anterior)
        self.on_fails = 0
        self.on_retry_pos = self.on_from = self.last_pos = 0
        self.on_btns = []
        self.is_playing = False
        self.shuffle = False
        self.filter_mode = "all"   # all | favs | playlist:<n>
        self.dl_rows = {}
        self.dl_next = 1
        self.dl_active = 0
        self.results = []

        icon = base_dir() / "assets" / "icon.ico"
        if icon.exists():
            self.setIcon = QIcon(str(icon))
            self.setWindowIcon(self.setIcon)
        self.setStyleSheet(QSS)

        # reproductor
        self.devices = QMediaDevices(self)
        self.audio = QAudioOutput()
        self.audio.setVolume(self.settings["volume"] / 100)
        self.apply_audio_device()
        self.devices.audioOutputsChanged.connect(self.apply_audio_device)
        self.player = QMediaPlayer()
        self.player.setAudioOutput(self.audio)
        self.player.positionChanged.connect(self.on_pos)
        self.player.durationChanged.connect(self.on_dur)
        self.player.playbackStateChanged.connect(self.on_state)
        self.player.mediaStatusChanged.connect(self.on_status)
        self.player.errorOccurred.connect(lambda e, s: log_error(f"Reproductor: {e} {s}"))
        self.player.errorOccurred.connect(self.on_online_error)

        self.worker = DownloadWorker(self.settings)
        self.worker.progress.connect(self.on_dl_progress)
        self.worker.done.connect(self.on_dl_done)
        self.worker.failed.connect(self.on_dl_failed)
        self.worker.start()

        from .novoice import NoVoice
        self.no_voice = NoVoice(self)
        self.build_ui()
        self.player.setVideoOutput(self.video_page.screen)
        self.apply_kids()
        self.reload_library()
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self.toggle_play,
                  context=Qt.ShortcutContext.WindowShortcut)
        for k in (Qt.Key.Key_MediaTogglePlayPause, Qt.Key.Key_MediaPlay, Qt.Key.Key_MediaPause, Qt.Key.Key_Pause):
            QShortcut(QKeySequence(k), self, activated=self.toggle_play, context=Qt.ShortcutContext.ApplicationShortcut)
        QTimer.singleShot(4000, lambda: self.check_update(False))
        QTimer.singleShot(60000, lambda: run_bg(engine.auto_update))

    # ------------------------------------------------ construccion UI
    def build_ui(self):
        root = self.root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # encabezado
        head = QWidget()
        head.setObjectName("header")
        h = QHBoxLayout(head)
        h.setContentsMargins(22, 16, 22, 14)
        logo = QLabel()
        lp = base_dir() / "assets" / "toby.png"
        if lp.exists():
            logo.setPixmap(QPixmap(str(lp)).scaled(68, 68, Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation))
        h.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(2)
        trow = QHBoxLayout()
        t = QLabel("TITAN MUSICAL")
        t.setObjectName("title")
        b = QLabel("PRO MAX")
        b.setObjectName("badge")
        trow.addWidget(t)
        trow.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        trow.addStretch(1)
        col.addLayout(trow)
        self.sub = QLabel("J&G · by Jorge · 0 canciones")
        self.sub.setObjectName("sub")
        col.addWidget(self.sub)
        h.addLayout(col, 1)
        self.btn_menu = QPushButton("⚙")
        self.btn_menu.setObjectName("icon")
        self.btn_menu.setToolTip("Ajustes")
        self.btn_menu.clicked.connect(self.show_menu)
        h.addWidget(self.btn_menu)
        v.addWidget(head)

        # paginas
        self.pages = QStackedWidget()
        v.addWidget(self.pages, 1)
        self.pages.addWidget(self.build_search_page())
        self.pages.addWidget(self.build_downloads_page())
        self.pages.addWidget(self.build_library_page())
        from .home import HomePage   # aqui, porque home.py usa cosas de este archivo
        self.home = HomePage(self)
        self.pages.addWidget(self.home)
        self.video_page = VideoPage(self)
        self.pages.addWidget(self.video_page)
        self.video_from = HOME
        from .extras import LyricsPage, MiniVideo
        self.lyrics_page = LyricsPage(self)
        self.pages.addWidget(self.lyrics_page)
        self.lyrics_from = HOME
        self.mini = MiniVideo(self, root)
        self.pages.currentChanged.connect(lambda _: (self.place_video(), QTimer.singleShot(0, self.fit_screen)))
        self.pages.installEventFilter(self)

        # reproductor
        pw = QWidget()
        pw.setObjectName("player")
        pl = QHBoxLayout(pw)
        pl.setContentsMargins(12, 8, 16, 8)
        self.p_cover = QLabel()
        self.p_cover.setFixedSize(52, 52)
        self.p_cover.setPixmap(placeholder(52))
        pl.addWidget(self.p_cover)
        info = QVBoxLayout()
        info.setSpacing(0)
        self.p_title = QLabel("Elige una canción")
        self.p_title.setStyleSheet("font-weight:800;font-size:15px;")
        self.p_title.setMinimumWidth(120)
        self.p_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.p_time = QLabel("0:00 / 0:00")
        self.p_time.setStyleSheet("color:#9a9a9a;font-weight:600;")
        info.addWidget(self.p_title)
        info.addWidget(self.p_time)
        pl.addLayout(info, 4)
        for x in (self.p_cover, self.p_title, self.p_time):
            x.installEventFilter(self)
        self.b_video = QPushButton("📺")
        self.b_video.setObjectName("icon")
        self.b_video.setToolTip("Regresar al video, donde va")
        self.b_video.clicked.connect(self.back_to_video)
        self.b_video.setVisible(False)
        pl.addWidget(self.b_video)
        self.b_lyr = QPushButton("🎤")
        self.b_lyr.setObjectName("icon")
        self.b_lyr.setToolTip("Letra y karaoke")
        self.b_lyr.clicked.connect(self.open_lyrics)
        self.b_lyr.setVisible(False)
        pl.addWidget(self.b_lyr)
        # descargar lo que estas oyendo o viendo sin regresar a la busqueda
        self.b_dl = QPushButton("Descargar")
        self.b_dl.setObjectName("outline")
        self.b_dl.setIcon(down_icon())
        self.b_dl.setToolTip("Descargar esta canción o su video")
        self.b_dl.clicked.connect(lambda: self.pick_download(self.b_dl))
        self.b_dl.setVisible(False)
        pl.addWidget(self.b_dl)
        self.seek = ClickSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.sliderMoved.connect(self.player.setPosition)
        pl.addWidget(self.seek, 2)
        self.b_prev = QPushButton("⏮")
        self.b_prev.setObjectName("icon")
        self.b_prev.clicked.connect(self.prev_song)
        self.b_play = QPushButton("▶")
        self.b_play.setObjectName("play")
        self.b_play.clicked.connect(self.toggle_play)
        self.b_next = QPushButton("⏭")
        self.b_next.setObjectName("icon")
        self.b_next.clicked.connect(self.next_song)
        for w in (self.b_prev, self.b_play, self.b_next):
            pl.addWidget(w)
        vol_i = QLabel("🔊")
        self.vol = ClickSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(self.settings["volume"])
        self.vol.setFixedWidth(90)
        self.vol.valueChanged.connect(self.set_volume)
        pl.addWidget(vol_i)
        pl.addWidget(self.vol)
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(12, 6, 12, 6)
        wl.addWidget(pw)
        v.addWidget(wrap)

        # navegacion
        nav = QWidget()
        nav.setObjectName("nav")
        nl = QHBoxLayout(nav)
        nl.setContentsMargins(20, 6, 20, 8)
        nl.addStretch(1)
        self.nav_group = QButtonGroup(self)
        self.nav_btns = []
        for i, (ic, tx) in enumerate([("🔍", "Buscar"), ("⬇", "Descargas"), ("🎵", "Mi Música"), ("🏠", "Inicio")]):
            bt = QToolButton()
            bt.setObjectName("navbtn")
            bt.setText(f"{ic}  {tx}")
            bt.setCheckable(True)
            bt.setCursor(Qt.CursorShape.PointingHandCursor)
            bt.clicked.connect(lambda _=False, k=i: self.on_nav(k))
            self.nav_group.addButton(bt)
            if i == HOME:   # es la pagina 3, pero se ve primero
                nl.insertSpacing(1, 16)
                nl.insertWidget(1, bt)
            else:
                nl.addWidget(bt)
                nl.addSpacing(16)
            self.nav_btns.append(bt)
        nl.addStretch(1)
        v.addWidget(nav)
        self.go(HOME)

    def on_nav(self, i):
        if i == HOME and self.pages.currentIndex() == HOME:
            self.home.refresh()   # tocar Inicio estando en Inicio trae cosas nuevas
        self.go(i)

    def go(self, i):
        if self.player.playbackRate() != 1:
            self.video_page.set_speed(1)   # la velocidad es solo para el video
        self.pages.setCurrentIndex(i)
        self.nav_btns[i].setChecked(True)

    # -- Buscar
    def build_search_page(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(22, 12, 22, 6)
        row = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setPlaceholderText("Busca canción, artista o video, o pega un link de cualquier página")
        self.q.returnPressed.connect(self.do_search)
        bs = QPushButton("Buscar")
        bs.setObjectName("gold")
        bs.clicked.connect(self.do_search)
        row.addWidget(self.q, 1)
        row.addWidget(bs)
        l.addLayout(row)
        self.status = QLabel("")
        self.status.setObjectName("status")
        l.addWidget(self.status)
        self.res_list = QListWidget()
        self.res_list.setSpacing(2)
        self.res_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.res_list.verticalScrollBar().setSingleStep(30)
        self.res_list.verticalScrollBar().valueChanged.connect(self.more_results)
        self.more = None          # la busqueda que se puede seguir bajando
        self.more_busy = False
        # lo que se busca por nombre sale en grande; un link pegado sale en la lista de siempre
        from .results import ResultCards
        self.res_cards = ResultCards(self)
        self.res_cards.verticalScrollBar().valueChanged.connect(self.more_results)
        self.res_pages = QStackedWidget()
        self.res_pages.addWidget(self.res_list)
        self.res_pages.addWidget(self.res_cards)
        self.res_pages.setCurrentIndex(1)
        l.addWidget(self.res_pages, 1)
        self.set_status_ready()
        self.suggest = Suggest(w, self.q, self.do_search, run_bg)   # opciones mientras escribes
        return w

    def set_status_ready(self):
        self.status.setText(f"Listo · {self.quality_text()}")

    def quality_text(self):
        return (f"música {self.settings['quality']} kbps · "
                f"video {engine.video_quality_name(self.settings['video_quality'])}")

    def do_search(self):
        text = self.q.text().strip()
        self.suggest.close_list()
        if not text:
            return
        if lists.has_link(text):
            self.q.clear()
            self.open_link(text)
            return
        if not engine.as_link(text):
            self.suggest.note(text)
        self.status.setText("Buscando...")
        self.more = None
        self.more_busy = False
        self.res_list.clear()
        self.res_cards.show_videos([])
        self.asked = text
        if engine.as_link(text):
            run_bg(lambda: engine.search(text), lambda r: self.asked == text and self.on_results(r, text), self.on_search_fail)
        else:
            run_bg(lambda: finder.search(text), lambda x: self.asked == text and self.on_found(*x), self.on_search_fail)

    def on_search_fail(self, msg):
        link = engine.as_link(self.q.text())
        if link and engine.wants_login(msg):
            self.status.setText("Esa página pide cuenta para ver el video.")
            r = QMessageBox.question(self, "Pide cuenta", "Esa página pide iniciar sesión para ver el video.\n"
                                     "¿Entrar con tu cuenta?")
            if r == QMessageBox.StandardButton.Yes and self.open_login(sesion.login_url(link)):
                self.do_search()
            return
        if link:
            self.status.setText(f"No pude abrir ese link. {engine.explain(msg)}")
            return
        self.status.setText("No pude buscar. Revisa tu internet o usa ⚙ → Actualizar motor de descargas.")
        self.heal(msg)

    def heal(self, msg):
        """Algo fallo y no fue el internet: puede que YouTube cambio algo. Se busca callado un motor corregido."""
        low = msg.lower()
        if any(k in low for k in engine._RED) or "timed out" in low:
            return
        run_bg(lambda: engine.auto_update(True), lambda new: new and self.status.setText(
            "Bajé un motor más nuevo. Cierra y abre Titan Musical para estrenarlo."))

    def more_results(self, *_):
        """Al ir bajando salen mas, como en YouTube."""
        sb, m = self.res_cards.verticalScrollBar(), self.more
        if m is None or m.ended or self.more_busy or len(self.results) >= 400 or sb.value() < sb.maximum() - 2 * self.res_cards.height():
            return
        self.more_busy = True
        self.status.setText(f"{len(self.results)} resultados · trayendo más...")

        def came(new):
            self.more_busy = False
            if self.more is not m:
                return      # ya busco otra cosa
            self.results = self.results + new
            self.res_cards.add(channels.remember(new))
            self.status.setText(f"{len(self.results)} resultados · {self.quality_text()}")

        def failed(msg):
            self.more_busy = False
            if self.more is m:
                self.status.setText(f"{len(self.results)} resultados · no pude traer más, revisa tu internet")
        run_bg(m.next, came, failed)

    def on_found(self, results, more):
        """Lo que se busco por nombre, en tarjetas grandes."""
        self.res_pages.setCurrentIndex(1)
        self.on_btns = []
        self.results = results
        self.res_cards.show_videos(channels.remember(results))
        self.more = more
        self.status.setText(f"{len(results)} resultados · {self.quality_text()}" if results
                            else "No encontré nada. Prueba con otras palabras.")

    def on_results(self, results, text=""):
        """Lo que salio de un link pegado."""
        self.res_pages.setCurrentIndex(0)
        self.results = results
        self.res_list.clear()
        self.on_btns = []
        if not results:
            self.status.setText("No encontré nada. Prueba con otras palabras.")
            return
        self.status.setText(f"{len(results)} resultados · {self.quality_text()}")
        self.add_results(results)

    def add_results(self, results):
        channels.remember(results)
        for r in results:
            it = QListWidgetItem()
            it.setSizeHint(QSize(100, 74))
            self.res_list.addItem(it)
            w = QWidget()
            hl = QHBoxLayout(w)
            hl.setContentsMargins(6, 4, 6, 4)
            th = QLabel()
            th.setFixedSize(96, 54)
            th.setPixmap(placeholder(54).scaled(96, 54))
            hl.addWidget(th)
            col = QVBoxLayout()
            col.setSpacing(1)
            tt = QLabel(r["title"])
            tt.setStyleSheet("font-weight:800;font-size:14px;")
            tt.setWordWrap(False)
            dur = fmt_time(r["duration"]) if r.get("duration") else ""
            sb = QLabel(" · ".join(x for x in (r.get("channel"), channels.ago(r.get("date")), dur) if x))
            w.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            w.customContextMenuRequested.connect(lambda p, ww=w, rr=r: self.result_menu(ww, rr, p))
            sb.setStyleSheet("color:#9a9a9a;font-weight:600;")
            col.addWidget(tt)
            col.addWidget(sb)
            hl.addLayout(col, 1)
            bo = QPushButton("▶ Oír")
            bo.setObjectName("outline")
            bo.setToolTip("Oírla sin descargarla")
            bo.clicked.connect(lambda _=False, rr=r: self.play_online(rr))
            hl.addWidget(bo)
            self.on_btns.append((bo, r["url"]))
            bv = QPushButton("👁 Ver")
            bv.setObjectName("outline")
            bv.setToolTip("Ver el video sin descargarlo")
            bv.clicked.connect(lambda _=False, rr=r: self.play_online(rr, True))
            hl.addWidget(bv)
            for txt, kind in (("🎵 Música", "audio"), ("🎬 Video", "video")):
                bd = QPushButton(txt)
                bd.setObjectName("outline")
                bd.clicked.connect(lambda _=False, rr=r, b=bd, k=kind: self.start_download(rr, b, k))
                hl.addWidget(bd)
            self.res_list.setItemWidget(it, w)
            if r.get("thumb"):
                run_bg(lambda u=r["thumb"]: urllib.request.urlopen(
                    urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=15).read(),
                    lambda data, lab=th: self._set_thumb(lab, data))

    def _set_thumb(self, label, data):
        pm = QPixmap()
        if pm.loadFromData(data):
            pm = pm.scaled(96, 54, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            label.setPixmap(rounded(pm.copy((pm.width() - 96) // 2, (pm.height() - 54) // 2, 96, 54), 8))

    # -- Descargas
    def build_downloads_page(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(22, 14, 22, 6)
        row = QHBoxLayout()
        self.dl_folder_lbl = QLabel()
        self.dl_folder_lbl.setObjectName("info")
        row.addWidget(self.dl_folder_lbl, 1)
        bv = QPushButton("🎬 Abrir videos")
        bv.clicked.connect(self.open_videos)
        bo = QPushButton("📂 Abrir música")
        bo.clicked.connect(lambda: self.open_path(self.settings["music_dir"]))
        bc = QPushButton("Cambiar carpeta")
        bc.clicked.connect(self.change_folder)
        row.addWidget(bo)
        row.addWidget(bv)
        row.addWidget(bc)
        l.addLayout(row)
        self.dl_list = QListWidget()
        self.dl_list.setSpacing(4)
        l.addWidget(self.dl_list, 1)
        self.dl_empty = QLabel("Aquí verás tus descargas.\nVe a «Buscar», busca algo y toca Música o Video.")
        self.dl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.dl_empty.setStyleSheet("color:#6a6a6a;font-size:15px;")
        l.addWidget(self.dl_empty)
        self.refresh_folder_label()
        return w

    def refresh_folder_label(self):
        self.dl_folder_lbl.setText(f"Música: {self.settings['music_dir']}\nVideos: {self.settings['video_dir']}")

    def open_videos(self):
        Path(self.settings["video_dir"]).mkdir(parents=True, exist_ok=True)
        self.open_path(self.settings["video_dir"])

    def change_video_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de videos", self.settings["video_dir"])
        if d:
            self.settings["video_dir"] = d
            self.refresh_folder_label()

    def pick_download(self, btn):
        s = self.online
        if s is None:
            return
        m = QMenu(btn)
        r = {"title": s.title, "url": s.url, "thumb": s.thumb}
        for texto, kind in (("🎵  Música (MP3)", "audio"), ("🎬  Video", "video")):
            m.addAction(texto).triggered.connect(lambda _=False, k=kind: self.download_playing(r, k))
        alto = m.sizeHint().height()
        m.exec(btn.mapToGlobal(QPoint(0, -alto - 4)))

    def download_menu(self, r, where):
        m = QMenu(self)
        for texto, kind in (("🎵  Música (MP3)", "audio"), ("🎬  Video", "video")):
            m.addAction(texto).triggered.connect(lambda _=False, k=kind: self.start_download(r, None, k))
        m.exec(where)

    def download_playing(self, r, kind):
        self.start_download(r, None, kind)
        for b in (self.b_dl, self.video_page.bar.dl):
            b.setText("✔ Bajando")
            QTimer.singleShot(3000, lambda b=b: b.setText("Descargar"))

    def start_download(self, r, btn=None, kind="audio"):
        did = self.dl_next
        self.dl_next += 1
        if btn:
            btn.setText("✔ En cola")
            btn.setEnabled(False)
        it = QListWidgetItem()
        it.setSizeHint(QSize(100, 70))
        self.dl_list.insertItem(0, it)
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(8, 6, 8, 6)
        col = QVBoxLayout()
        col.setSpacing(3)
        t = QLabel(("🎬  " if kind == "video" else "🎵  ") + r["title"])
        t.setStyleSheet("font-weight:800;")
        bar = QProgressBar()
        bar.setRange(0, 100)
        st = QLabel("En cola...")
        st.setStyleSheet("color:#9a9a9a;font-weight:600;")
        col.addWidget(t)
        col.addWidget(bar)
        col.addWidget(st)
        hl.addLayout(col, 1)
        bver = QPushButton("▶ Ver")
        bver.setObjectName("gold")
        bver.setVisible(False)
        hl.addWidget(bver)
        bses = QPushButton("🔑 Usar mi cuenta")
        bses.setObjectName("outline")
        bses.setVisible(False)
        bses.clicked.connect(lambda _=False: self.login_and_retry(r, kind, bses))
        hl.addWidget(bses)
        bx = QPushButton("✕")
        bx.setObjectName("icon")
        bx.clicked.connect(lambda: self.worker.cancel(did))
        hl.addWidget(bx)
        self.dl_list.setItemWidget(it, w)
        self.dl_rows[did] = (bar, st, bx, bver, bses)
        self.dl_empty.setVisible(False)
        self.dl_active += 1
        self.nav_btns[1].setText(f"⬇  Descargas ({self.dl_active})")
        if r["url"]:
            self.worker.add(did, r["url"], kind)
        else:       # de una lista que te pasaron, sin link: se busca por su nombre
            run_bg(lambda: engine.by_name(r["title"]), lambda u: self.worker.add(did, u, kind),
                   lambda m: self.on_dl_failed(did, "No encontré esa canción"))

    def _dl_finish_counter(self):
        self.dl_active = max(0, self.dl_active - 1)
        self.nav_btns[1].setText(f"⬇  Descargas ({self.dl_active})" if self.dl_active else "⬇  Descargas")

    def on_dl_progress(self, did, pct, txt):
        row = self.dl_rows.get(did)
        if row:
            row[0].setValue(pct)
            row[1].setText(txt)

    def on_dl_done(self, did, path):
        row = self.dl_rows.get(did)
        names, playlist = self.worker.files.pop(did, []), self.dl_lists.pop(did, None)
        if names and playlist:
            self.store.add_to_playlist(playlist, names)
        if row:
            row[0].setValue(100)
            if path:
                row[1].setText(f"✅ Video listo · {os.path.basename(path)}")
                row[3].clicked.connect(lambda _=False, p=path: self.open_path(p))
                row[3].setVisible(True)
            else:
                row[1].setText("✅ Lista en Mi Música")
            row[1].setStyleSheet(f"color:{GOLD};font-weight:700;")
            row[2].setVisible(False)
        self._dl_finish_counter()
        if not path:
            self.reload_library()

    def open_login(self, url):
        """Abre la pagina real para entrar. True si se guardo la sesion."""
        from .login import LoginDialog
        return LoginDialog(self, url).exec() == QDialog.DialogCode.Accepted

    def login_and_retry(self, r, kind, btn):
        if self.open_login(sesion.login_url(r["url"])):
            btn.setVisible(False)
            self.start_download(r, None, kind)

    def login_other(self):
        t, ok = QInputDialog.getText(self, "Otra página", "Escribe la página (ejemplo: dailymotion.com):")
        t = t.strip()
        if ok and t:
            self.open_login(t if t.lower().startswith(("http://", "https://")) else "https://" + t)

    def logout_all(self):
        d = sesion.domains()
        if not d:
            QMessageBox.information(self, "Mis cuentas", "No hay ninguna sesión guardada.")
            return
        r = QMessageBox.question(self, "Mis cuentas", "¿Borrar de Titan las sesiones de " + ", ".join(d) + "?")
        if r == QMessageBox.StandardButton.Yes:
            sesion.clear()

    def on_dl_failed(self, did, msg, login=False):
        if not login and msg != "Cancelada":
            self.heal(msg)
        self.dl_lists.pop(did, None)
        row = self.dl_rows.get(did)
        if row:
            row[1].setText(f"❌ {msg}")
            row[1].setStyleSheet("color:#ff6a6a;font-weight:700;")
            row[4].setVisible(login)
            row[2].setVisible(False)
        self._dl_finish_counter()

    # -- Mi Musica
    def build_library_page(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(22, 12, 22, 6)
        row = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("🔍  Buscar en mi música")
        self.filter.textChanged.connect(self.refresh_view)
        row.addWidget(self.filter, 1)
        self.b_sort = QPushButton("≡")
        self.b_sort.setObjectName("icon")
        self.b_sort.setToolTip("Ordenar")
        self.b_sort.clicked.connect(self.sort_menu)
        self.b_shuf = QPushButton("🔀")
        self.b_shuf.setObjectName("icon")
        self.b_shuf.setCheckable(True)
        self.b_shuf.setToolTip("Aleatorio")
        self.b_shuf.toggled.connect(lambda c: setattr(self, "shuffle", c))
        b_usb = QPushButton("💾  Copiar a USB")
        b_usb.setObjectName("gold")
        b_usb.clicked.connect(lambda: self.open_usb())
        row.addWidget(self.b_sort)
        row.addWidget(self.b_shuf)
        row.addWidget(b_usb)
        l.addLayout(row)

        self.chips_box = QHBoxLayout()
        self.chips_box.setSpacing(8)
        l.addLayout(self.chips_box)
        self.info = QLabel("")
        self.info.setObjectName("info")
        il = QHBoxLayout()
        il.addWidget(self.info, 1)
        self.b_share = QPushButton("🎁 Pasar por WhatsApp")
        self.b_share.setObjectName("outline")
        self.b_share.setToolTip("Mandar esta lista a alguien que tenga Titan Musical")
        self.b_share.clicked.connect(lambda: self.share_songs(self.info_name, self.view))
        self.b_share.setVisible(False)
        il.addWidget(self.b_share)
        l.addLayout(il)
        self.lst = SongList()
        self.lst.setItemDelegate(SongDelegate(self))
        self.lst.playRequested.connect(self.play_item)
        self.lst.favRequested.connect(self.fav_item)
        self.lst.itemDoubleClicked.connect(self.play_item)
        self.lst.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.lst.customContextMenuRequested.connect(self.song_menu)
        l.addWidget(self.lst, 1)
        return w

    def rebuild_chips(self):
        while self.chips_box.count():
            it = self.chips_box.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        self.chip_group = QButtonGroup(self)

        def chip(text, mode):
            b = QPushButton(text)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setChecked(self.filter_mode == mode)
            b.clicked.connect(lambda _=False, m=mode: self.set_filter(m))
            if mode.startswith("playlist:"):
                b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                b.customContextMenuRequested.connect(lambda pos, m=mode, bb=b: self.playlist_menu(m, bb))
            self.chip_group.addButton(b)
            self.chips_box.addWidget(b)

        chip("Todas", "all")
        chip("❤  Favoritas", "favs")
        for n in self.store.playlists:
            chip(f"🎶 {n}", f"playlist:{n}")
        nb = QPushButton("+ Nueva playlist")
        nb.setObjectName("outline")
        nb.clicked.connect(self.new_playlist)
        self.chips_box.addWidget(nb)
        self.chips_box.addStretch(1)

    def set_filter(self, mode):
        self.filter_mode = mode
        self.refresh_view()

    def reload_library(self):
        run_bg(lambda: library.scan(Path(self.settings["music_dir"])), self.on_scanned)

    def on_scanned(self, songs):
        self.songs = songs
        self.rebuild_chips()
        self.refresh_view()
        self.home.start()

    def refresh_view(self):
        sort = self.settings["sort"]
        songs = list(self.songs)
        if self.filter_mode == "favs":
            songs = [s for s in songs if self.store.is_fav(s.name)]
        elif self.filter_mode.startswith("playlist:"):
            names = self.store.playlists.get(self.filter_mode[9:], [])
            by = {s.name: s for s in songs}
            songs = [by[n] for n in names if n in by]
        q = self.filter.text().strip().lower()
        if q:
            songs = [s for s in songs if q in s.title.lower() or q in s.artist.lower()]
        if not self.filter_mode.startswith("playlist:"):
            if sort == "name":
                songs.sort(key=lambda s: s.title.lower())
            elif sort == "size":
                songs.sort(key=lambda s: -s.size)
            else:
                songs.sort(key=lambda s: -s.mtime)
        self.view = songs
        self.lst.clear()
        for s in songs:
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, s)
            self.lst.addItem(it)
        names = {"recent": "Recientes", "name": "Nombre", "size": "Tamaño"}
        label = {"all": "Todas", "favs": "Favoritas"}.get(self.filter_mode, self.filter_mode[9:])
        self.info.setText(f"{label} · {len(songs)} canciones · {names.get(sort, '')}")
        self.info_name = label
        self.b_share.setVisible(self.filter_mode != "all" and bool(songs))
        self.sub.setText(f"J&G · by Jorge · {len(self.songs)} canciones")

    def sort_menu(self):
        m = QMenu(self)
        for key, txt in (("recent", "Recientes"), ("name", "Nombre"), ("size", "Tamaño")):
            a = m.addAction(txt)
            a.triggered.connect(lambda _=False, k=key: (self.settings.__setitem__("sort", k), self.refresh_view()))
        m.exec(self.b_sort.mapToGlobal(QPoint(0, self.b_sort.height())))

    def new_playlist(self):
        name, ok = QInputDialog.getText(self, "Nueva playlist", "Nombre de la playlist:")
        if ok and name.strip():
            self.store.new_playlist(name.strip())
            self.filter_mode = f"playlist:{name.strip()}"
            self.rebuild_chips()
            self.refresh_view()

    def playlist_menu(self, mode, btn):
        m = QMenu(self)
        a_share = m.addAction("🎁  Pasar por WhatsApp")
        a = m.addAction("Borrar playlist")
        act = m.exec(btn.mapToGlobal(QPoint(0, btn.height())))
        if act == a_share:
            by = {s.name: s for s in self.songs}
            self.share_songs(mode[9:], [by[n] for n in self.store.playlists.get(mode[9:], []) if n in by])
        elif act == a:
            self.store.delete_playlist(mode[9:])
            self.filter_mode = "all"
            self.rebuild_chips()
            self.refresh_view()

    def selected_songs(self):
        return [i.data(Qt.ItemDataRole.UserRole) for i in self.lst.selectedItems()]

    def song_menu(self, pos):
        it = self.lst.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():
            self.lst.clearSelection()
            it.setSelected(True)
        sel = self.selected_songs()
        m = QMenu(self)
        a_play = m.addAction("▶  Reproducir")
        a_fav = m.addAction("♥  Quitar de favoritas" if all(self.store.is_fav(s.name) for s in sel) else "♥  Agregar a favoritas")
        pm = m.addMenu("🎶  Agregar a playlist")
        for n in self.store.playlists:
            pm.addAction(n)
        pm.addSeparator()
        a_newpl = pm.addAction("+ Nueva playlist...")
        a_share = m.addAction("🎁  Pasar por WhatsApp")
        a_usb = m.addAction("💾  Copiar a USB")
        a_open = m.addAction("📂  Mostrar en carpeta")
        m.addSeparator()
        a_del = m.addAction("🗑  Eliminar del disco")
        act = m.exec(self.lst.viewport().mapToGlobal(pos))
        if act is None:
            return
        if act == a_play:
            self.play_item(it)
        elif act == a_fav:
            allf = all(self.store.is_fav(s.name) for s in sel)
            for s in sel:
                if self.store.is_fav(s.name) == allf:
                    self.store.toggle_fav(s.name)
            self.lst.viewport().update()
            if self.filter_mode == "favs":
                self.refresh_view()
        elif act == a_newpl:
            name, ok = QInputDialog.getText(self, "Nueva playlist", "Nombre de la playlist:")
            if ok and name.strip():
                self.store.add_to_playlist(name.strip(), [s.name for s in sel])
                self.rebuild_chips()
        elif act == a_share:
            self.share_songs(sel[0].title if len(sel) == 1 else "Mis canciones", sel)
        elif act == a_usb:
            self.open_usb(sel)
        elif act == a_open:
            self.reveal(sel[0].path)
        elif act == a_del:
            self.delete_songs(sel)
        elif act.parent() is pm:
            self.store.add_to_playlist(act.text(), [s.name for s in sel])

    def delete_songs(self, sel):
        r = QMessageBox.question(self, "Eliminar", f"¿Eliminar {len(sel)} canción(es) del disco? No se puede deshacer.")
        if r != QMessageBox.StandardButton.Yes:
            return
        for s in sel:
            if self.current_path == s.path:
                self.player.stop()
                self.player.setSource(QUrl())
                self.current_path = None
            try:
                s.path.unlink()
                self.store.forget(s.name)
            except Exception as e:
                log_error(f"No pude borrar {s.path}: {e}")
        self.reload_library()

    def fav_item(self, it):
        s = it.data(Qt.ItemDataRole.UserRole)
        self.store.toggle_fav(s.name)
        if self.filter_mode == "favs":
            self.refresh_view()
        else:
            self.lst.viewport().update()

    def open_usb(self, preselected=None):
        if not self.songs:
            QMessageBox.information(self, "USB", "Todavía no tienes canciones. Descarga algunas primero.")
            return
        sel = preselected if preselected is not None else self.selected_songs()
        UsbDialog(self, sel).exec()

    # ------------------------------------------------ reproduccion
    def play_item(self, it):
        row = self.lst.row(it)
        self.queue = list(self.view)
        self.qidx = row
        self.play_current()

    def play_current(self):
        if not (0 <= self.qidx < len(self.queue)):
            return
        self.note_history()      # donde se quedo la que estaba
        s = self.queue[self.qidx]
        self.current_path = s.path
        if s.path is None:
            pos, s.start = s.start, 0
            self.start_online(s, pos=pos)
            return
        self.online = None
        self.on_loading = False
        self.paint_online()
        self.player.setSource(QUrl.fromLocalFile(str(s.path)))
        self.player.play()
        self.p_title.setText(s.title)
        self.p_cover.setPixmap(cover_pix(s.path, 52))
        self.lst.viewport().update()
        self.song_changed()

    # -- oir sin descargar
    def open_video(self):
        if self.pages.currentWidget() is not self.video_page:
            i = self.pages.currentIndex() if self.pages.currentWidget() is not self.lyrics_page else self.lyrics_from
            if i <= HOME:
                self.video_from = i
        self.mini.closed = False
        self.video_page.opened = time.monotonic()
        self.pages.setCurrentWidget(self.video_page)

    def close_video(self):
        if self.video_page.screen.isFullScreen():
            self.video_page.toggle_full()
        self.go(min(self.video_from, HOME))

    # -- el video en chiquito y regresar a el
    def eventFilter(self, o, e):
        if o is getattr(self, "pages", None):
            if e.type() in (QEvent.Type.Resize, QEvent.Type.Move):
                QTimer.singleShot(0, self.mini.settle)
        elif (e.type() == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton
                and self.online and o in (self.p_cover, self.p_title, self.p_time)):
            self.back_to_video()
        return super().eventFilter(o, e)

    def place_video(self):
        """En grande si estas en el video; si te saliste, en la esquina."""
        here = self.pages.currentWidget() is self.video_page
        show = bool(self.online and self.online.video and not here and not self.mini.closed)
        if show == self.mini.isHidden():
            self.mini.settle()
            self.mini.setVisible(show)
            self.mini.raise_()
            s = self.video_page.screen
            s.setCursor(Qt.CursorShape.PointingHandCursor if show else Qt.CursorShape.ArrowCursor)
            s.setToolTip("Clic: regresar al video · Arrástralo a otra esquina" if show else "")
        self.fit_screen()
        self.b_video.setVisible(self.online is not None and not here)
        hand = Qt.CursorShape.PointingHandCursor if self.online and not here else Qt.CursorShape.ArrowCursor
        for x in (self.p_cover, self.p_title, self.p_time):
            x.setCursor(hand)

    def fit_screen(self):
        """Acomoda la pantalla de video en su hueco: el grande, el chiquito o ninguno."""
        if self.mini is None:
            return      # apenas se esta armando la ventana
        s = self.video_page.screen
        if s.isFullScreen():
            return
        here = self.pages.currentWidget() is self.video_page
        hole = self.video_page.hole if here else self.mini.hole
        if not here and self.mini.isHidden():
            s.hide()
            return
        s.setGeometry(QRect(hole.mapTo(self.root, QPoint(0, 0)), hole.size()))
        if s.isHidden():
            s.show()
        s.raise_()

    def back_to_video(self):
        """Abre en grande lo que esta sonando, en el segundo donde va."""
        if self.online is None:
            return
        self.open_video()
        if not self.online.video:
            self.switch_kind(True)

    def switch_kind(self, video):
        """De oir a ver (o al reves) sin empezar de nuevo. Sigue sonando mientras se consigue lo otro."""
        s = self.online
        s.wanted = video
        alto = self.settings["watch_quality"]
        if video:
            self.video_page.title.setText("Cargando el video · " + s.title)

        def ready(_=None):
            if self.online is not s or getattr(s, "wanted", None) != video or s.video == video:
                return
            for x in self.queue:
                if x.path is None:
                    x.video = video
            self.start_online(s, pos=self.on_retry_pos if self.on_loading else self.player.position())

        def failed(_):
            if self.online is s and video and not s.video:
                self.video_page.title.setText("No pude traer el video · " + s.title)
        if self.on_loading:
            ready()      # todavia no suena: no hay nada que cuidar
        else:
            run_bg(lambda: engine.video_url(s.url, False, alto) if video else engine.stream_url(s.url), ready, failed)

    # -- letra
    def song_info(self):
        """(clave, titulo, canal, segundos) de lo que esta puesto, para buscar su letra."""
        if self.online:
            return (video_id(self.online.url) or self.online.url or self.online.title, self.online.title, self.online.channel,
                    self.player.duration() / 1000)
        s = next((x for x in self.queue if x.path is not None and x.path == self.current_path), None)
        return (s.name, s.title, s.artist, s.duration) if s else None

    def sound_source(self):
        if self.online:
            return engine.sound_of(self.online.url, self.online.video)
        return str(self.current_path) if self.current_path else None

    # -- canales que sigues
    def with_channel(self, r, then):
        """then(canal). Casi siempre ya se sabe de quien es; si no, se pregunta por detras."""
        cid = channels.known(r["url"])[0]
        if cid:
            then({"id": cid, "n": r["channel"]})
            return
        self.setCursor(Qt.CursorShape.BusyCursor)

        def ok(ch):
            self.unsetCursor()
            then(ch)

        def failed(m):
            self.unsetCursor()
            log_error(f"Canal: {m}")
            QMessageBox.information(self, "Titan Musical", "No pude saber de qué canal es. Intenta otra vez.")
        run_bg(lambda: channels.who(r["url"], r["channel"]), ok, failed)

    def toggle_follow(self, r):
        def then(ch):
            self.set_follow(ch, not self.channels.follows(ch["id"]))
        self.with_channel(r, then)

    def set_follow(self, ch, on):
        self.channels.set(ch, on)
        self.video_page.show_channel()
        self.home.follow_changed()
        self.status.setText(f"Sigues a {ch['n']}. Lo nuevo sale en Inicio → Siguiendo" if on else f"Ya no sigues a {ch['n']}")

    def see_channel(self, r):
        self.with_channel(r, self.open_channel)

    def open_channel(self, ch):
        if self.kids.on:
            return
        if self.video_page.screen.isFullScreen():
            self.video_page.toggle_full()
        self.go(HOME)
        self.home.open_channel(ch)

    def channel_actions(self, m, r):
        """Lo del canal en el menu del clic derecho."""
        if self.kids.on or not r.get("channel") or not engine._is_youtube(r["url"]):
            return
        cid = r.get("channel_id") or channels.known(r["url"])[0]
        name = r["channel"].replace("&", "&&")
        m.addAction(f"👤  Ver más de {name}").triggered.connect(lambda: self.see_channel(r))
        m.addAction(f"✓  Dejar de seguir a {name}" if cid and self.channels.follows(cid) else f"＋  Seguir a {name}").triggered.connect(lambda: self.toggle_follow(r))

    def save_action(self, m, r):
        """Guardar un video para despues, sin bajarlo."""
        if self.kids.on or not video_id(r["url"]):
            return
        have = self.saved.has(r["url"])

        def change():
            self.saved.set(r, not have)
            self.home.saved_changed()
            self.status.setText("Ya no está en Guardados" if have else "Guardado. Está en Inicio → 🔖 Guardados")
        m.addAction("🔖  Quitar de Guardados" if have else "🔖  Guardar").triggered.connect(change)

    def result_menu(self, w, r, pos):
        m = QMenu(self)
        self.channel_actions(m, r)
        if m.actions():
            m.exec(w.mapToGlobal(pos))

    def song_changed(self):
        self.video_page.show_channel()
        self.b_lyr.setVisible(not self.kids.on and self.song_info() is not None)
        if self.pages.currentWidget() is self.lyrics_page:
            self.lyrics_page.load()

    def open_lyrics(self):
        if self.kids.on:
            return
        if self.pages.currentWidget() is self.lyrics_page:
            self.close_lyrics()
            return
        if self.video_page.screen.isFullScreen():
            self.video_page.toggle_full()
        if self.player.playbackRate() != 1:
            self.video_page.set_speed(1)
        self.lyrics_from = self.pages.currentIndex()
        self.mini.closed = False
        self.pages.setCurrentWidget(self.lyrics_page)
        self.lyrics_page.load()

    def close_lyrics(self):
        if self.pages.widget(self.lyrics_from) is self.video_page and self.online and self.online.video:
            self.open_video()
        else:
            self.go(min(self.lyrics_from, HOME))

    # -- historial
    def note_history(self, pos=None):
        s = self.online
        if s and not self.kids.on and (pos is not None or not self.on_loading):
            self.noted = self.last_pos if pos is None else pos
            self.history.note(s.url, s.title, s.channel, self.noted, self.player.duration(), s.video)

    def clear_history(self):
        r = QMessageBox.question(self, "Historial", "¿Borrar todo tu historial? Tus canciones no se tocan.")
        if r == QMessageBox.StandardButton.Yes:
            self.history.clear()
            self.suggest.forget()
            self.home.refresh() if self.home.section == HISTORY else self.home.list.viewport().update()

    # -- pasar y recibir listas
    def share_songs(self, name, songs):
        self.share(name, [(lists.id_in_file(s.path), s.title) for s in songs[:lists.MAX]], len(songs))

    def share(self, name, songs, total=0):
        text = lists.message(name, songs)
        QGuiApplication.clipboard().setText(text)
        box = QMessageBox(self)
        box.setWindowTitle("Pasar por WhatsApp")
        box.setText("Listo, ya está copiada." + (f"\nVan las primeras {lists.MAX} de {total}." if total > lists.MAX else ""))
        box.setInformativeText("Abre WhatsApp, escoge a quién y pégala con Ctrl+V.\nQuien tenga Titan Musical la abre con un toque.")
        b = box.addButton("Abrir WhatsApp", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cerrar", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is b:
            link = "https://wa.me/?text=" + urllib.parse.quote(text)
            # los links muy largos los corta Windows: ahi se pega a mano
            QDesktopServices.openUrl(QUrl(link if len(link) < 1900 else "https://web.whatsapp.com/"))

    def paste_list(self):
        t = QGuiApplication.clipboard().text()
        if not lists.has_link(t):
            t, ok = QInputDialog.getText(self, "Abrir una lista", "Pega aquí el mensaje o el link que te pasaron:")
            if not ok or not t.strip():
                return
        self.open_link(t)

    def open_link(self, text):
        """Una lista que te pasaron (link de WhatsApp)."""
        if self.kids.on:
            return
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()
        d = lists.unpack(text)
        if d is None:
            QMessageBox.information(self, "Lista", "A ese link le falta la lista. Pide que te lo pasen otra vez.")
            return
        name, songs = d
        from .extras import ListDialog
        dlg = ListDialog(self, name, songs)
        dlg.exec()
        if dlg.choice == "bajar":
            self.download_list(name, songs)
        elif dlg.choice:
            self.play_online(songs[0], dlg.choice == "ver", songs)

    def download_list(self, name, songs):
        self.go(1)
        if len(songs) > 1:
            self.store.new_playlist(name)
            self.rebuild_chips()
        have = {lists.id_of(s["url"]) for s in songs} - {""}

        def go(mine):
            for s in songs:
                n = mine.get(lists.id_of(s["url"]))
                if n:                       # esa ya la tienes: nada mas se acomoda en la lista
                    if len(songs) > 1:
                        self.store.add_to_playlist(name, [n])
                    continue
                did = self.dl_next
                if len(songs) > 1:
                    self.dl_lists[did] = name
                self.start_download(s)
        mine = list(self.songs)
        run_bg(lambda: {i: s.name for s in mine for i in [lists.id_in_file(s.path)] if i in have}, go)

    # -- modo ninos
    def apply_kids(self):
        on = self.kids.on
        for i, b in enumerate(self.nav_btns):
            b.setVisible(not on or i == HOME)
        self.video_page.lyr.setVisible(not on)
        self.video_page.bar.dl.setVisible(not on)
        self.btn_menu.setText("🔒" if on else "⚙")
        self.btn_menu.setToolTip("Salir del modo niños" if on else "Ajustes")
        self.home.set_kids()
        self.go(HOME)

    def enter_kids(self):
        if not self.kids.has_pin:
            a = self.ask_pin("Inventa un PIN de 4 números o más.\nTe lo va a pedir para salir del modo niños:")
            if a is None:
                return
            if len(a) < 4:
                QMessageBox.information(self, "Modo niños", "El PIN debe tener 4 números o más.")
                return
            if self.ask_pin("Escríbelo otra vez:") != a:
                QMessageBox.information(self, "Modo niños", "No coinciden. Intenta otra vez.")
                return
            self.kids.set_pin(a)
        self.change_kids(True)

    def leave_kids(self):
        w = self.kids.wait()
        if w:
            QMessageBox.information(self, "Modo niños", f"Muchos intentos. Espera {w} segundos.")
            return
        a = self.ask_pin("Escribe tu PIN para salir del modo niños:")
        if a is None:
            return
        if self.kids.opens(a):
            self.change_kids(False)
        else:
            QMessageBox.information(self, "Modo niños", "Ese no es el PIN.")

    def ask_pin(self, text):
        t, ok = QInputDialog.getText(self, "Modo niños", text, QLineEdit.EchoMode.Password)
        return t.strip() if ok else None

    def change_kids(self, on):
        self.note_history()
        if self.video_page.screen.isFullScreen():
            self.video_page.toggle_full()
        self.lyrics_page.voice.setChecked(False)
        self.lyrics_page.toggle_voice(False)
        self.stop_online()          # lo que sonaba no se queda en la cola del otro modo
        self.current_path = None
        self.kids.turn(on)
        self.apply_kids()
        self.song_changed()

    def play_online(self, r, video=False, results=None, pos=0):
        if self.online and self.online.url and self.online.url == r["url"]:
            if self.online.video != video:
                if video:
                    self.open_video()
                self.switch_kind(video)
            elif video:
                self.open_video()
            else:
                self.toggle_play()
            return
        if video:
            self.open_video()
        results = self.results if results is None else results
        self.queue = [OnlineSong(x, video) for x in results]
        self.qidx = next((i for i, x in enumerate(results) if x is r), 0)
        self.queue[self.qidx].start = pos
        self.on_fails = 0
        self.play_current()

    def start_online(self, s, fresh=False, pos=0):
        self.online = s
        self.on_loading = True
        self.on_set = False
        self.on_retry_pos = self.on_from = self.last_pos = pos
        self.player.stop()
        self.player.setSource(QUrl())
        self.p_title.setText(s.title)
        self.p_time.setText(f"Cargando... sigue en {fmt_time(pos / 1000)}" if pos and not fresh else "Cargando...")
        if s.video:
            self.video_page.title.setText("Cargando · " + s.title)
        if not fresh:
            self.p_cover.setPixmap(placeholder(52))
            if s.thumb:
                run_bg(lambda: urllib.request.urlopen(
                    urllib.request.Request(s.thumb, headers={"User-Agent": "Mozilla/5.0"}), timeout=15).read(),
                    lambda data: self.online is s and self.p_cover.setPixmap(square_pix(data, 52) or placeholder(52)))
        alto = self.settings["watch_quality"]
        video = s.video

        def liga():
            s.url = s.url or engine.by_name(s.title)
            return engine.video_url(s.url, fresh, alto) if video else engine.stream_url(s.url, fresh)
        run_bg(liga, lambda u: s.video == video and self.on_online_ready(s, u),
               lambda m: s.video == video and self.on_online_fail(s, m))
        self.lst.viewport().update()
        self.paint_online()
        self.song_changed()

    def on_online_ready(self, s, liga):
        if self.online is not s or not self.on_loading:
            return   # ya pico otra o la paro mientras cargaba
        self.on_set = True
        self.video_page.show_channel()
        self.player.setSource(QUrl(liga))
        self.player.play()

    def on_online_fail(self, s, msg):
        if self.online is not s:
            return
        self.on_loading = False
        if engine.wants_rest(msg):       # brincar no sirve, todas fallan igual: se espera y se intenta ahi mismo
            self.heal(msg)
            pos = max(self.on_from, s.start)
            s.rests = getattr(s, "rests", 0) + 1
            if s.rests <= 2:
                self.on_loading = True
                self.status.setText("YouTube pidió un respiro. Sigo intentando...")
                self.p_time.setText("YouTube pidió un respiro. Sigo intentando...")
                QTimer.singleShot(8000 if s.rests == 1 else 20000,
                                  lambda: self.online is s and self.on_loading and self.start_online(s, False, pos))
                return
            self.on_fails = 0
            self.stop_online()
            self.status.setText("YouTube no deja abrir videos ahorita. Intenta en unos minutos; tu música descargada sí suena.")
            self.p_time.setText("Espera unos minutos")
            return
        self.on_fails += 1
        self.heal(msg)
        low = msg.lower()
        sin_red = any(k in low for k in engine._RED) or "timed out" in low
        if not sin_red and self.on_fails < 3 and len(self.queue) > 1:
            self.status.setText("Esa no se pudo oír, va la que sigue.")
            self.next_song()
            return
        self.on_fails = 0
        self.stop_online()
        self.status.setText("No pude oírla. Revisa tu internet." if sin_red else "No se pudo oír. Intenta con otra.")

    def on_online_error(self, *_):
        """La liga caduco o se corto el internet: se pide otra una sola vez y sigue donde iba."""
        s = self.online
        if s is None or self.player.source().isEmpty():
            return
        pos = max(self.player.position(), self.last_pos, self.on_retry_pos)
        if pos > self.on_from + 10000:
            s.retried = False   # si avanzo, el corte es nuevo: vale la pena otro intento
        if getattr(s, "retried", False):
            QTimer.singleShot(0, lambda: self.on_online_fail(s, "sin audio"))
            return
        s.retried = True
        QTimer.singleShot(0, lambda: self.online is s and self.start_online(s, True, pos))

    def keep_going(self):
        """Como YouTube: cuando ya casi se acaba la lista se le agrega musica parecida."""
        if self.kids.on:
            return   # la radio de YouTube se puede ir a cosas que no son de ninos
        q, s = self.queue, self.online
        if len(q) - 1 - self.qidx > 2 or len(q) > 400 or getattr(self, "on_more", None) is q:
            return
        self.on_more = q

        def llegaron(mas):
            self.on_more = None
            if self.queue is q:   # si ya puso otra cosa, no se le mete nada
                ya = {getattr(x, "url", None) for x in q}
                q.extend(OnlineSong(x, s.video) for x in mas if x["url"] not in ya)
        run_bg(lambda: engine.similar(s.url), llegaron, lambda m: setattr(self, "on_more", None))

    def stop_online(self):
        self.online = None
        self.on_loading = False
        self.player.stop()
        self.player.setSource(QUrl())
        self.p_title.setText("Elige una canción")
        self.p_time.setText("0:00 / 0:00")
        self.p_cover.setPixmap(placeholder(52))
        self.queue = []
        self.qidx = -1
        self.paint_online()

    def paint_online(self):
        self.b_dl.setVisible(self.online is not None and not self.kids.on)
        self.place_video()
        if self.online:
            self.mini.title.setText(self.online.title)
            self.mini.play.setText("❚❚" if self.is_playing or self.on_loading else "▶")
        self.home.list.viewport().update()
        self.res_cards.viewport().update()
        url = self.online.url if self.online else None
        for b, u in self.on_btns:
            b.setText("▶ Oír" if u != url or self.online.video else "Cargando..." if self.on_loading
                      else "❚❚ Pausa" if self.is_playing else "▶ Seguir")

    def toggle_play(self):
        if self.online and self.on_loading:
            self.stop_online()   # se arrepintio mientras cargaba
            return
        if self.player.source().isEmpty():
            if self.view and not self.kids.on:
                self.queue = list(self.view)
                self.qidx = 0
                self.play_current()
            return
        if self.is_playing:
            self.player.pause()
        else:
            self.player.play()

    def next_song(self):
        if not self.queue:
            return
        if self.shuffle and len(self.queue) > 1:
            n = self.qidx
            while n == self.qidx:
                n = random.randrange(len(self.queue))
            self.qidx = n
        else:
            self.qidx = (self.qidx + 1) % len(self.queue)
        self.play_current()

    def prev_song(self):
        if not self.queue:
            return
        if self.player.position() > 3000:
            self.player.setPosition(0)
            return
        self.qidx = (self.qidx - 1) % len(self.queue)
        self.play_current()

    def set_volume(self, v):
        self.audio.setVolume(v / 100)
        self.settings["volume"] = v

    def on_pos(self, ms):
        if self.on_loading:
            return
        self.last_pos = ms
        self.lyrics_page.tick(ms)
        if self.online and self.is_playing and abs(ms - self.noted) >= 10000:
            self.note_history()
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.p_time.setText(f"{fmt_time(ms / 1000)} / {fmt_time(self.player.duration() / 1000)}")

    def on_dur(self, ms):
        self.seek.setRange(0, ms)

    def on_state(self, st):
        self.is_playing = st == QMediaPlayer.PlaybackState.PlayingState
        self.b_play.setText("❚❚" if self.is_playing else "▶")
        if st == QMediaPlayer.PlaybackState.PausedState:
            self.note_history()
        self.paint_online()
        self.lst.viewport().update()

    def on_status(self, st):
        if self.online and self.on_loading and self.on_set and st in (QMediaPlayer.MediaStatus.LoadedMedia,
                                                      QMediaPlayer.MediaStatus.BufferedMedia):
            self.on_loading = False
            self.on_fails = 0
            if not self.kids.on:
                self.home.note(self.online.url)
            self.note_history(self.on_retry_pos)
            if self.online.video:
                self.video_page.title.setText(self.online.title)
                self.video_page.show_quality(self.online)
            if self.on_retry_pos:
                self.player.setPosition(self.on_retry_pos)
                self.on_retry_pos = 0
            self.paint_online()
            self.keep_going()
            # deja lista la que sigue para que casi no haya silencio
            sig = self.queue[(self.qidx + 1) % len(self.queue)] if self.queue else None
            if sig is not None and sig.path is None and sig.url and sig is not self.online and not self.shuffle and not engine.resting():
                alto = self.settings["watch_quality"]
                run_bg(lambda: engine.video_url(sig.url, False, alto) if sig.video else engine.stream_url(sig.url), fail=engine.wants_rest)
        if (st == QMediaPlayer.MediaStatus.EndOfMedia and self.online
                and self.last_pos < self.player.duration() - 8000):
            self.on_online_error()   # no se acabo: se corto el internet a media cancion
            return
        if st == QMediaPlayer.MediaStatus.EndOfMedia:
            self.note_history(self.player.duration())
            self.next_song()

    # ------------------------------------------------ menu de ajustes
    def show_menu(self):
        if self.kids.on:
            self.leave_kids()
            return
        m = QMenu(self)
        m.addAction("🧸  Modo niños").triggered.connect(self.enter_kids)
        m.addAction("🎁  Abrir una lista que me pasaron").triggered.connect(self.paste_list)
        if self.channels.items:
            fm = m.addMenu(f"🔔  Canales que sigues ({len(self.channels.items)})")
            for ch in self.channels.items:
                one = fm.addMenu(ch["n"].replace("&", "&&"))
                one.addAction("👤  Ver sus videos").triggered.connect(lambda _=False, c=ch: self.open_channel(c))
                one.addAction("➖  Dejar de seguir").triggered.connect(lambda _=False, c=ch: self.set_follow(c, False))
        m.addSeparator()
        qm = m.addMenu(f"🎚  Calidad de audio: {self.settings['quality']} kbps")
        grp = QActionGroup(qm)
        for q in ("320", "256", "192", "128"):
            a = qm.addAction(f"{q} kbps")
            a.setCheckable(True)
            a.setChecked(self.settings["quality"] == q)
            grp.addAction(a)
            a.triggered.connect(lambda _=False, qq=q: self.set_quality(qq))
        vm = m.addMenu(f"🎬  Calidad de video: {engine.video_quality_name(self.settings['video_quality'])}")
        vgrp = QActionGroup(vm)
        for q, name in engine.VIDEO_QUALITIES:
            a = vm.addAction(name)
            a.setCheckable(True)
            a.setChecked(self.settings["video_quality"] == q)
            vgrp.addAction(a)
            a.triggered.connect(lambda _=False, qq=q: self.set_video_quality(qq))
        cm = m.addMenu("🔑  Mis cuentas (videos que piden sesión)")
        con = sesion.domains()
        for name, u in sesion.LOGINS:
            hay = sesion.base_domain(QUrl(u).host()) in con
            cm.addAction(f"{'✔  ' if hay else ''}{name}").triggered.connect(lambda _=False, uu=u: self.open_login(uu))
        cm.addAction("Otra página...").triggered.connect(self.login_other)
        cm.addSeparator()
        cm.addAction("Borrar mis sesiones").triggered.connect(self.logout_all)
        am = m.addMenu("🔊  Salida de audio")
        agrp = QActionGroup(am)
        cur = self.settings.data.get("audio_device", "")
        a0 = am.addAction("Predeterminada de Windows")
        a0.setCheckable(True)
        a0.setChecked(not cur)
        agrp.addAction(a0)
        a0.triggered.connect(lambda _=False: self.set_audio_device(""))
        for d in QMediaDevices.audioOutputs():
            a = am.addAction(d.description())
            a.setCheckable(True)
            a.setChecked(d.description() == cur)
            agrp.addAction(a)
            a.triggered.connect(lambda _=False, n=d.description(): self.set_audio_device(n))
        m.addAction("📂  Carpeta de música...").triggered.connect(self.change_folder)
        m.addAction("🎬  Carpeta de videos...").triggered.connect(self.change_video_folder)
        m.addAction("💾  Copiar música a USB").triggered.connect(lambda: self.open_usb())
        m.addAction("🕘  Borrar mi historial").triggered.connect(self.clear_history)
        m.addSeparator()
        m.addAction("⬆  Buscar actualización de la app").triggered.connect(lambda: self.check_update(True))
        m.addAction("⚙  Actualizar motor de descargas").triggered.connect(self.update_engine)
        m.addAction("🔗  Compartir app con mi familia").triggered.connect(self.share_app)
        m.addAction("🧾  Ver último reporte de error").triggered.connect(lambda: ErrorDialog(self).exec())
        m.addSeparator()
        m.addAction(f"ℹ  TITAN MUSICAL · v{VERSION}").triggered.connect(self.about)
        m.exec(self.btn_menu.mapToGlobal(QPoint(self.btn_menu.width() - 280, self.btn_menu.height())))

    def apply_audio_device(self):
        """Usa la salida elegida (o la predeterminada de Windows) y la sigue si cambia."""
        want = self.settings.data.get("audio_device", "")
        dev = None
        if want:
            for d in QMediaDevices.audioOutputs():
                if d.description() == want:
                    dev = d
                    break
        self.audio.setDevice(dev or QMediaDevices.defaultAudioOutput())

    def set_audio_device(self, name):
        self.settings["audio_device"] = name
        self.apply_audio_device()

    def set_quality(self, q):
        self.settings["quality"] = q
        self.set_status_ready()

    def set_video_quality(self, q):
        self.settings["video_quality"] = q
        self.set_status_ready()

    def change_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Carpeta de música", self.settings["music_dir"])
        if d:
            self.settings["music_dir"] = d
            self.refresh_folder_label()
            self.reload_library()

    def open_path(self, p):
        try:
            if sys.platform.startswith("win"):
                os.startfile(p)  # noqa
            elif sys.platform == "darwin":
                subprocess.Popen(["open", p])
            else:
                subprocess.Popen(["xdg-open", p])
        except Exception as e:
            log_error(str(e))

    def reveal(self, path: Path):
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            self.open_path(str(path.parent))

    def update_engine(self):
        self.status.setText("Actualizando motor de descargas...")
        run_bg(engine.update_engine,
               lambda msg: QMessageBox.information(self, "Motor de descargas", msg),
               lambda err: QMessageBox.warning(self, "Motor de descargas", f"No se pudo actualizar:\n{err}"))

    def share_app(self):
        link = f"https://github.com/{GITHUB_REPO}/releases/latest"
        QGuiApplication.clipboard().setText(
            f"Descarga TITAN MUSICAL para PC aquí: {link}  (baja el archivo TitanMusical-Setup.exe)")
        QMessageBox.information(self, "Compartir", "Listo, copié el link de descarga.\nPégalo en WhatsApp para tu familia.")

    def about(self):
        QMessageBox.information(
            self, "TITAN MUSICAL",
            f"TITAN MUSICAL PRO MAX · v{VERSION}\nJ&G · by Jorge\n\nMotor de descargas (yt-dlp): {engine.engine_version()}\n"
            f"Música en: {self.settings['music_dir']}\nVideos en: {self.settings['video_dir']}")

    # ------------------------------------------------ auto-actualizacion
    def check_update(self, manual):
        if self.kids.on:
            return
        def done(res):
            if res is None:
                if manual:
                    QMessageBox.information(self, "Actualización", f"Ya tienes la última versión (v{VERSION}). 💪")
                return
            ver, url = res
            r = QMessageBox.question(self, "Actualización disponible",
                                     f"Hay una versión nueva: v{ver}\n¿Actualizar ahora? La app se reinicia sola.")
            if r == QMessageBox.StandardButton.Yes:
                self.do_update(url)

        def fail(err):
            if manual:
                QMessageBox.warning(self, "Actualización", f"No pude revisar actualizaciones:\n{err}")

        run_bg(updater.check, done, fail)

    def do_update(self, url):
        self.status.setText("Bajando actualización...")
        self.go(0)
        run_bg(lambda: updater.download(url, lambda p: None), self._install_update,
               lambda e: QMessageBox.warning(self, "Actualización", f"No se pudo bajar:\n{e}"))

    def _install_update(self, path):
        updater.run_installer(path)
        QApplication.quit()

    def closeEvent(self, e):
        self.note_history()
        self.no_voice.turn(False)
        self.home.close_pools()
        self.res_cards.pics.clear()
        self.player.stop()
        self.worker.stop()
        self.worker.wait(2000)
        super().closeEvent(e)
