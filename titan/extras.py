"""El video en chiquito, la pantalla de la letra y la ventana de una lista que te pasaron."""
import time

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from . import lyrics
from .style import GOLD
from .ui import run_bg


class MiniVideo(QFrame):
    """El marco del video en una esquina mientras exploras. Se arrastra; un clic lo regresa a grande.

    Adentro va la misma pantalla de video, encogida (ver MainWindow.place_video). Cambiarle de
    pantalla al reproductor (setVideoOutput) con el video andando tumba la app de vez en cuando.
    """
    W, H = 320, 180
    GAP = 14

    def __init__(self, win, area):
        super().__init__(area)
        self.win = win
        self.setObjectName("mini")
        self.setStyleSheet(f"#mini {{ background:#16161a; border:2px solid {GOLD}; }}")
        self.corner = (1, 1)      # derecha, abajo
        self.closed = False
        self.grab_at = self.start = None
        v = QVBoxLayout(self)
        v.setContentsMargins(2, 2, 2, 2)
        v.setSpacing(0)
        self.hole = QWidget()
        self.hole.setFixedSize(self.W, self.H)
        v.addWidget(self.hole)
        self.strip = QWidget()
        self.strip.installEventFilter(self)
        h = QHBoxLayout(self.strip)
        h.setContentsMargins(10, 2, 4, 2)
        h.setSpacing(2)
        self.title = QLabel("")
        self.title.setStyleSheet("font-weight:700;font-size:12px;")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        h.addWidget(self.title, 1)
        self.play = self._button("❚❚", "Pausa", win.toggle_play)
        for b in (self.play, self._button("⛶", "Regresar al video", win.back_to_video),
                  self._button("✕", "Quitar la ventanita (sigue sonando)", self.dismiss)):
            h.addWidget(b)
        v.addWidget(self.strip)
        self.adjustSize()
        self.hide()

    @staticmethod
    def _button(text, tip, fn):
        b = QPushButton(text)
        b.setStyleSheet(f"QPushButton{{background:transparent;color:{GOLD};font-size:15px;padding:4px 9px;border-radius:12px;}}"
                        "QPushButton:hover{background:#2b2208;}")
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(fn)
        return b

    def dismiss(self):
        self.closed = True
        self.win.place_video()

    def _room(self):
        a = self.win.pages.geometry()
        return a.adjusted(self.GAP, self.GAP, -self.GAP - 10 - self.width(), -self.GAP - self.height())

    def moveEvent(self, e):
        super().moveEvent(e)
        self.win.fit_screen()

    def settle(self):
        r = self._room()
        self.move(r.right() + 1 if self.corner[0] else r.left(), max(r.top(), r.bottom() + 1) if self.corner[1] else r.top())

    def eventFilter(self, o, e):
        t = e.type()
        if t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and e.button() == Qt.MouseButton.LeftButton:
            self.grab_at, self.start = e.globalPosition().toPoint(), self.pos()
            self.moved = False
            return True
        if t == QEvent.Type.MouseMove and self.grab_at is not None:
            d = e.globalPosition().toPoint() - self.grab_at
            if self.moved or d.manhattanLength() > QApplication.startDragDistance():
                self.moved = True
                r = self._room()
                p = self.start + d
                self.move(max(r.left(), min(p.x(), r.right() + 1)), max(r.top(), min(p.y(), max(r.top(), r.bottom() + 1))))
            return True
        if t == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton and self.grab_at is not None:
            self.grab_at = None
            if self.moved:
                r = self._room()
                self.corner = (int(self.x() > r.center().x()), int(self.y() > r.center().y()))
                self.settle()
            else:
                QTimer.singleShot(0, self.win.back_to_video)
            return True
        return super().eventFilter(o, e)


class LyricsPage(QWidget):
    """La letra avanza con la cancion. Un clic en un renglon brinca ahi."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.key = None
        self.lyr = None
        self.now = -1
        self.touched = 0.0      # si moviste la lista a mano, se espera antes de regresarla
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 8, 18, 4)
        top = QHBoxLayout()

        def button(text, tip, fn):
            b = QPushButton(text)
            b.setObjectName("outline")
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(fn)
            return b
        self.title = QLabel("")
        self.title.setStyleSheet("font-weight:800;font-size:15px;")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.sooner = button("− 0.5 s", "La letra va atrasada: que salga antes", lambda: self.shift(-500))
        self.later = button("+ 0.5 s", "La letra va adelantada: que salga después", lambda: self.shift(500))
        self.offset = QLabel("")
        self.offset.setObjectName("info")
        self.voice = button("🎤 Bajar la voz", "Para que cantes tú. En unas canciones se nota más que en otras", self.toggle_voice)
        self.voice.setCheckable(True)
        top.addWidget(button("← Regresar", "", win.close_lyrics))
        top.addWidget(self.title, 1)
        for w in (self.offset, self.sooner, self.later, self.voice,
                  button("🔍", "Buscar otra letra", self.search)):
            top.addWidget(w)
        v.addLayout(top)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setSpacing(5)
        self.list.verticalScrollBar().setSingleStep(30)
        self.list.itemClicked.connect(self.jump)
        self.list.viewport().installEventFilter(self)
        self.list.verticalScrollBar().sliderPressed.connect(self.touch)
        v.addWidget(self.list, 1)
        self.slide = QPropertyAnimation(self.list.verticalScrollBar(), b"value", self)
        self.slide.setDuration(350)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.font_ = QFont("Segoe UI")
        self.font_.setPointSize(20)
        self.font_.setBold(True)

    def toggle_voice(self, on):
        self.win.no_voice.turn(on)
        self.voice.setText("🎤 Voz bajita" if on else "🎤 Bajar la voz")

    # ------------------------------------------------ traer
    def load(self):
        """Se llama al abrirla y cada que cambia la cancion."""
        song = self.win.song_info()
        if song is None:
            self.key = self.lyr = None
            self.title.setText("")
            self.message("Pon una canción y aquí sale su letra.")
            return
        if song[0] == self.key:
            return
        self.title.setText(song[1])
        self.ask(song, None)

    def ask(self, song, by_hand):
        key = self.key = song[0]
        self.lyr = None
        self.message("Buscando la letra...")

        def ok(r):
            if self.key == key:
                self.show_lyrics(r)

        def failed(_):
            if self.key == key:
                self.key = None      # para que vuelva a intentar
                self.message("No pude traer la letra. Revisa tu internet y toca 🔍.")
        run_bg(lambda: lyrics.find(*song, by_hand), ok, failed)

    def search(self):
        song = self.win.song_info()
        if song is None:
            return
        t, ok = QInputDialog.getText(self, "Buscar la letra", "Escribe la canción y quién la canta:", text=lyrics.queries(song[1], "")[0] if lyrics.queries(song[1], "") else "")
        if ok and t.strip():
            self.ask(song, t.strip())

    # ------------------------------------------------ mostrar
    def message(self, t):
        self.list.clear()
        self.now = -1
        self._line(t, "#9a9a9a")
        self.paint_shift()

    def _line(self, t, color):
        it = QListWidgetItem(t)
        it.setFont(self.font_)
        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        it.setForeground(QBrush(QColor(color)))
        self.list.addItem(it)

    def show_lyrics(self, r):
        self.lyr = r
        if r is None:
            self.message("No encontré la letra de esta.\nToca 🔍 y escribe la canción y quién la canta.")
            return
        self.list.clear()
        self.now = -1
        for _, t in r.lines:
            self._line(t, "#6f6f76" if r.timed else "#f2f2f2")
        self.list.scrollToTop()
        self.touched = 0
        self.paint_shift()
        self.tick(self.win.player.position())

    def paint_shift(self):
        timed = bool(self.lyr and self.lyr.timed)
        self.sooner.setVisible(timed)
        self.later.setVisible(timed)
        s = self.lyr.shift if timed else 0
        self.offset.setText(f"{s / 1000:+.1f} s" if s else "Esta letra no trae tiempos" if self.lyr and not timed else "")

    def shift(self, ms):
        if self.lyr:
            self.lyr.shift += ms
            self.lyr.save()
            self.paint_shift()
            self.tick(self.win.player.position())

    def jump(self, it):
        i = self.list.row(it)
        if self.lyr and self.lyr.timed and i < len(self.lyr.lines) and not self.win.on_loading:
            self.touched = 0
            self.win.player.setPosition(max(0, self.lyr.lines[i][0] + self.lyr.shift))

    def tick(self, ms):
        if not self.lyr or not self.lyr.timed or not self.isVisible():
            return
        i = self.lyr.at(ms)
        if i == self.now:
            return
        for k, color in ((self.now, "#6f6f76"), (i, GOLD)):
            if 0 <= k < self.list.count():
                self.list.item(k).setForeground(QBrush(QColor(color)))
        self.now = i
        if time.monotonic() - self.touched > 4:
            self.center(i)

    def center(self, i):
        it = self.list.item(max(0, i))
        if it is None:
            return
        r = self.list.visualItemRect(it)
        sb = self.list.verticalScrollBar()
        self.slide.stop()
        self.slide.setStartValue(sb.value())
        self.slide.setEndValue(max(0, min(sb.maximum(), sb.value() + r.center().y() - self.list.viewport().height() // 2)))
        self.slide.start()

    def touch(self):
        self.touched = time.monotonic()
        self.slide.stop()

    def eventFilter(self, o, e):
        if e.type() == QEvent.Type.Wheel:
            self.touch()
        return super().eventFilter(o, e)

    def showEvent(self, e):
        super().showEvent(e)
        self.now = -1 if self.now < 0 else self.now
        QTimer.singleShot(0, lambda: self.lyr and self.lyr.timed and self.center(self.now))


class ListDialog(QDialog):
    """La lista que te pasaron: oirla o bajarla completa."""

    def __init__(self, win, name, songs):
        super().__init__(win)
        self.setWindowTitle("Te pasaron música")
        self.setMinimumSize(460, 420)
        self.choice = None
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        t = QLabel(f"🎁 {name}" if len(songs) > 1 else "🎵 Te pasaron una canción")
        t.setTextFormat(Qt.TextFormat.PlainText)
        t.setWordWrap(True)
        t.setStyleSheet(f"color:{GOLD};font-weight:800;font-size:20px;")
        v.addWidget(t)
        n = QLabel("1 canción" if len(songs) == 1 else f"{len(songs)} canciones")
        n.setObjectName("info")
        v.addWidget(n)
        l = QListWidget()
        l.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        l.setSpacing(3)
        for i, s in enumerate(songs, 1):
            l.addItem(f"{i}.  {s['title']}")
        v.addWidget(l, 1)
        h = QHBoxLayout()
        for text, what, name_ in (("Cerrar", None, ""), ("⬇ Bajar" if len(songs) == 1 else "⬇ Bajar todas", "bajar", "outline"),
                                  ("👁 Ver", "ver", "outline"), ("▶ Oír", "oir", "gold")):
            b = QPushButton(text)
            if name_:
                b.setObjectName(name_)
            b.clicked.connect(lambda _=False, w=what: self.pick(w))
            h.addWidget(b)
            if what is None:
                h.addStretch(1)
        b.setDefault(True)
        v.addLayout(h)

    def pick(self, what):
        self.choice = what
        self.accept()
