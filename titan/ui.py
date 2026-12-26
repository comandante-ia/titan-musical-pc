import os
import random
import subprocess
import sys
import threading
import traceback
import urllib.request
from pathlib import Path
import queue as _queue

from PySide6.QtCore import (Qt, QSize, QUrl, QThread, QThreadPool, QRunnable, QObject, Signal, QTimer, QRect, QPoint)
from PySide6.QtGui import (QPixmap, QIcon, QPainter, QPainterPath, QColor, QFont, QFontMetrics, QShortcut,
                           QKeySequence, QActionGroup, QGuiApplication)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QListWidget, QListWidgetItem, QStackedWidget, QToolButton, QSlider,
                               QMenu, QStyledItemDelegate, QStyle, QDialog, QComboBox, QProgressBar,
                               QFileDialog, QMessageBox, QInputDialog, QPlainTextEdit, QAbstractItemView,
                               QCheckBox, QButtonGroup, QSizePolicy)

from . import engine, library, sesion, updater, usb
from .config import (APP_NAME, VERSION, GITHUB_REPO, ERROR_FILE, Settings, base_dir, log_error)
from .style import QSS, GOLD

# ---------------------------------------------------------------- utilidades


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


def run_bg(fn, ok=None, fail=None):
    t = _Fn(fn)
    _alive.add(t)
    if ok:
        t.s.ok.connect(ok)
    if fail:
        t.s.fail.connect(fail)
    t.s.ok.connect(lambda *_: _alive.discard(t))
    t.s.fail.connect(lambda *_: _alive.discard(t))
    QThreadPool.globalInstance().start(t)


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

class DownloadWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(int, str)
    failed = Signal(int, str, bool)   # el bool: se arregla entrando con tu cuenta

    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.q = _queue.Queue()
        self.cancelled = set()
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
                    engine.download(url, Path(self.settings["music_dir"]), quality, prog, canc)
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
        self.songs = []
        self.view = []          # canciones visibles
        self.queue = []
        self.qidx = -1
        self.current_path = None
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

        self.worker = DownloadWorker(self.settings)
        self.worker.progress.connect(self.on_dl_progress)
        self.worker.done.connect(self.on_dl_done)
        self.worker.failed.connect(self.on_dl_failed)
        self.worker.start()

        self.build_ui()
        self.reload_library()
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self.toggle_play,
                  context=Qt.ShortcutContext.WindowShortcut)
        QTimer.singleShot(4000, lambda: self.check_update(False))

    # ------------------------------------------------ construccion UI
    def build_ui(self):
        root = QWidget()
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
        for i, (ic, tx) in enumerate([("🔍", "Buscar"), ("⬇", "Descargas"), ("🎵", "Mi Música")]):
            bt = QToolButton()
            bt.setObjectName("navbtn")
            bt.setText(f"{ic}  {tx}")
            bt.setCheckable(True)
            bt.setCursor(Qt.CursorShape.PointingHandCursor)
            bt.clicked.connect(lambda _=False, k=i: self.go(k))
            self.nav_group.addButton(bt)
            nl.addWidget(bt)
            self.nav_btns.append(bt)
            nl.addSpacing(16)
        nl.addStretch(1)
        v.addWidget(nav)
        self.go(2)

    def go(self, i):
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
        l.addWidget(self.res_list, 1)
        self.set_status_ready()
        return w

    def set_status_ready(self):
        self.status.setText(f"Listo · {self.quality_text()}")

    def quality_text(self):
        return (f"música {self.settings['quality']} kbps · "
                f"video {engine.video_quality_name(self.settings['video_quality'])}")

    def do_search(self):
        text = self.q.text().strip()
        if not text:
            return
        self.status.setText("Buscando...")
        self.res_list.clear()
        run_bg(lambda: engine.search(text), self.on_results, self.on_search_fail)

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

    def on_results(self, results):
        self.results = results
        self.res_list.clear()
        if not results:
            self.status.setText("No encontré nada. Prueba con otras palabras.")
            return
        self.status.setText(f"{len(results)} resultados · {self.quality_text()}")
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
            sb = QLabel(" · ".join(x for x in (r.get("channel"), dur) if x))
            sb.setStyleSheet("color:#9a9a9a;font-weight:600;")
            col.addWidget(tt)
            col.addWidget(sb)
            hl.addLayout(col, 1)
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
        self.worker.add(did, r["url"], kind)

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
        l.addWidget(self.info)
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
        a = m.addAction("Borrar playlist")
        if m.exec(btn.mapToGlobal(QPoint(0, btn.height()))) == a:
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
        s = self.queue[self.qidx]
        self.current_path = s.path
        self.player.setSource(QUrl.fromLocalFile(str(s.path)))
        self.player.play()
        self.p_title.setText(s.title)
        self.p_cover.setPixmap(cover_pix(s.path, 52))
        self.lst.viewport().update()

    def toggle_play(self):
        if self.player.source().isEmpty():
            if self.view:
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
        if not self.seek.isSliderDown():
            self.seek.setValue(ms)
        self.p_time.setText(f"{fmt_time(ms / 1000)} / {fmt_time(self.player.duration() / 1000)}")

    def on_dur(self, ms):
        self.seek.setRange(0, ms)

    def on_state(self, st):
        self.is_playing = st == QMediaPlayer.PlaybackState.PlayingState
        self.b_play.setText("❚❚" if self.is_playing else "▶")
        self.lst.viewport().update()

    def on_status(self, st):
        if st == QMediaPlayer.MediaStatus.EndOfMedia:
            self.next_song()

    # ------------------------------------------------ menu de ajustes
    def show_menu(self):
        m = QMenu(self)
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
        self.player.stop()
        self.worker.stop()
        self.worker.wait(2000)
        super().closeEvent(e)
