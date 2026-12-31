"""Pantalla de Inicio: categorias arriba y videos abajo, que no se acaban.

Sin cuenta: "Para ti" se arma con lo que oyes en ESTA compu (se guarda aqui y no se
manda a ningun lado mas que la busqueda normal a YouTube). Es el mismo Inicio de la APK.
"""
import json
import random
import re
import time
import urllib.request
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt, QEvent, QPoint, QRect, QSize, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap, QTextLayout
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QLabel, QLayout, QListWidget, QListWidgetItem, QMenu,
                               QProgressBar, QPushButton, QStyledItemDelegate, QStyle, QVBoxLayout, QWidget)

from . import channels, engine, kids
from .config import APPDATA, log_error
from .style import GOLD
from .ui import HISTORY, down_icon, fmt_time, run_bg

# (nombre, busqueda). {y} = el ano actual. La primera se arma con tus gustos
SECTIONS = [
    ("✨ Para ti", None),
    ("🔥 Estrenos", "estrenos musica mexicana {y} video oficial"),
    ("🎺 Banda", "banda sinaloense exitos {y} video oficial"),
    ("🤠 Norteñas", "norteñas exitos {y} video oficial"),
    ("🎻 Mariachi", "mariachi exitos video oficial"),
    ("💃 Cumbias", "cumbias exitos {y} video oficial"),
    ("❤ Románticas", "musica romantica en español video oficial"),
    ("🎸 Rock", "rock en español clasicos video oficial"),
    ("🎧 Reggaetón", "reggaeton exitos {y} video oficial"),
    ("🙏 Cristiana", "musica cristiana {y} video oficial"),
    ("🎤 Karaoke", "karaoke español exitos"),
    ("🧸 Niños", "canciones infantiles cortas"),
]
KIDS = 100       # de aqui en adelante son las categorias del modo ninos
SAVED = 53       # los que guardaste para despues
FOLLOWING, CHANNEL = 51, 52       # los canales que sigues, y los videos de uno solo
BATCH = 20
MAX_VIDEOS = 500
MAX_IMAGES = 180        # las miniaturas que se guardan en memoria; las demas se vuelven a pedir
MAX_TASTES = 40
LONG = 15 * 60            # las mezclas de horas van al final
FRESH_FOR = 15 * 60       # cada que entras hay cosas nuevas, sin pedirlas a cada rato
ENOUGH = 10               # con estos nuevos ya no hace falta repetir
MAX_SHOWN = 800
CACHE = APPDATA / "inicio"
TASTES = APPDATA / "gustos.json"
SHOWN = APPDATA / "mostrados.json"


# ---------------------------------------------------------------- tus gustos y lo guardado

def _read(path, empty):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, type(empty)) else empty
    except Exception:
        return empty


def _write(path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        log_error(f"Inicio: {e}")


def video_id(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else None


def note(url):
    """Apunta lo que oiste para armar "Para ti"."""
    vid = video_id(url)
    if vid:
        g = [x for x in _read(TASTES, []) if x != vid]
        _write(TASTES, [vid] + g[:MAX_TASTES - 1])


def _cache_file(i):
    return CACHE / f"inicio_{i}.json"


def saved(i):
    return channels.remember([r for r in _read(_cache_file(i), []) if isinstance(r, dict) and r.get("url") and r.get("title")])


def age(i):
    try:
        return time.time() - _cache_file(i).stat().st_mtime
    except OSError:
        return float("inf")


# ---------------------------------------------------------------- traer de internet

def _mix(lists):
    """Una de cada lista, para que no salga todo lo mismo junto."""
    out = []
    for i in range(max((len(x) for x in lists), default=0)):
        out += [x[i] for x in lists if i < len(x)]
    return out


def _all(fn, items):
    """La misma pregunta para varias al mismo tiempo; una mala no tumba a las demas."""
    def one(x):
        try:
            return fn(x)
        except Exception as e:  # noqa
            log_error(f"Inicio: {e}")
            return None
    if not items:
        return []
    with ThreadPoolExecutor(3) as ex:
        return [r for r in ex.map(one, items) if r]


_reached = {}      # hasta que resultado va cada busqueda


def _no_repeat(r, shown):
    """Primero lo que no te ha salido. Lo repetido solo si no alcanza."""
    new = [x for x in r if video_id(x["url"]) not in shown]
    return new + [x for x in r if video_id(x["url"]) in shown][:max(0, ENOUGH - len(new))]


def _genre(query, have, shown):
    """La busqueda es la misma cada vez: se va mas abajo hasta juntar cosas que no te han salido."""
    q = query.format(y=time.localtime().tm_year)
    first = _reached.get(q, len(have)) + 1 if have else 1
    seen, r = {x["url"] for x in have}, []
    for _ in range(3):
        if sum(video_id(x["url"]) not in shown for x in r) >= ENOUGH:
            break
        last = first + (BATCH if have else 2 * BATCH) - 1
        try:
            got = engine.section(q, first, last)
        except Exception:
            if not r:
                raise
            break
        if not got:
            break
        for x in got:
            if x["url"] not in seen:
                seen.add(x["url"])
                r.append(x)
        _reached[q] = last
        first = last + 1
    r = _no_repeat(r, shown)
    return [x for x in r if x["duration"] <= LONG] + [x for x in r if x["duration"] > LONG]


def _whats_new(channels):
    """Lo nuevo de uno de los canales que mas te salen en el historial."""
    n = Counter(c for c in (re.sub(r"[^\w ]+", " ", c or "").strip() for c in channels) if c)
    if not n:
        return []
    c = random.choice(n.most_common(5))[0]
    return [x for x in engine.section(f"{c} estreno {time.localtime().tm_year}", 1, 20) if x["duration"] <= LONG]


def _for_you(have, titles, shown, channels, follow=()):
    if have:   # seguir bajando: mas de lo que va saliendo
        seeds = [video_id(x["url"]) for x in have[::-3][:2]]
    else:
        g = _read(TASTES, [])
        if len(g) < 3:
            # primera vez: se parte de tus canciones descargadas
            names = [n for n in (re.sub(r"[^\w ]+", " ", t).strip() for t in titles) if n][:3 - len(g)]
            for r in _all(lambda n: engine.section(n, 1, 1), names):
                vid = video_id(r[0]["url"])
                if vid not in g:
                    g.append(vid)
        rest = g[1:]
        random.shuffle(rest)
        seeds = g[:1] + rest[:2]
    jobs = [lambda v=v: engine.similar(f"https://www.youtube.com/watch?v={v}", 24) for v in seeds]
    if not have:
        jobs.append(lambda: _whats_new(channels))
    first = [] if have else channels_new(follow, shown)      # primero lo nuevo de los que sigues
    r = _no_repeat(_unique(first + _mix(_all(lambda f: f(), jobs))), shown)
    return r if r or have else _genre(SECTIONS[1][1], have, shown)


def channels_new(follow, shown):
    return channels.for_home(follow, shown) if follow else []


def _unique(r):
    return list({x["url"]: x for x in r}.values())


def fetch(i, have, titles, shown=frozenset(), artists=(), follow=(), channel=None):
    """Regresa solo lo nuevo. have = lo que ya se ve (vacio si es desde cero)."""
    if i == FOLLOWING:
        r = [] if have else channels.news(follow)
    elif i == CHANNEL:
        return channels.videos(channel, have)
    elif i >= KIDS:
        r = [x for x in _genre(kids.SECTIONS[i - KIDS][1], have, shown) if kids.fit(x)]
    else:
        r = _for_you(have, titles, shown, artists, follow) if i == 0 else _genre(SECTIONS[i][1], have, shown)
    seen = {x["url"] for x in have}
    new = []
    for x in r:
        if x["url"] not in seen:
            seen.add(x["url"])
            new.append(x)
    if new and not have:
        _write(_cache_file(i), new)
    return channels.remember(new)


def _load_image(url, width):
    """La miniatura ya recortada a 16:9 y del tamano que se ocupa."""
    vid = video_id(url)
    req = urllib.request.Request(f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", headers={"User-Agent": "Mozilla/5.0"})
    img = QImage.fromData(urllib.request.urlopen(req, timeout=15).read())
    if img.isNull():
        raise ValueError("miniatura vacia")
    h = img.width() * 9 // 16
    img = img.copy(0, max(0, (img.height() - h) // 2), img.width(), min(h, img.height()))
    return img.scaledToWidth(min(width, img.width()), Qt.TransformationMode.SmoothTransformation)


# ---------------------------------------------------------------- pantalla

class FlowLayout(QLayout):
    """Acomoda los botones en fila y baja al siguiente renglon cuando ya no caben."""

    def __init__(self, parent=None, gap=6):
        super().__init__(parent)
        self.items = []
        self.gap = gap
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, it):
        self.items.append(it)

    def count(self):
        return len(self.items)

    def itemAt(self, i):
        return self.items[i] if 0 <= i < len(self.items) else None

    def takeAt(self, i):
        return self.items.pop(i) if 0 <= i < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._place(QRect(0, 0, w, 0), False)

    def setGeometry(self, r):
        super().setGeometry(r)
        self._place(r, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self.items:
            s = s.expandedTo(it.minimumSize())
        return s

    def _place(self, r, move):
        x, y, row = r.x(), r.y(), 0
        for it in self.items:
            if it.isEmpty():
                continue      # las categorias escondidas no ocupan lugar
            s = it.sizeHint()
            if x > r.x() and x + s.width() > r.x() + r.width():
                x, y, row = r.x(), y + row + self.gap, 0
            if move:
                it.setGeometry(QRect(QPoint(x, y), s))
            x += s.width() + self.gap
            row = max(row, s.height())
        return y + row - r.y()


class Cards(QListWidget):
    menu_on = Signal(object, object)           # video, punto en la pantalla
    clicked_on = Signal(object, str, object)   # video, zona (ver | oir | bajar), punto en la pantalla

    def __init__(self):
        super().__init__()
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.verticalScrollBar().setSingleStep(40)
        self.pressed_on = None
        self.no_down = False     # en el modo ninos no se descarga
        self.fit()

    def fit(self):
        w = max(200, self.viewport().width() - 2)
        cell = w // max(1, round(w / 310))
        size = QSize(cell, (cell - 16) * 9 // 16 + 100)
        if size != self.gridSize():
            self.setGridSize(size)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def zone(self, pos):
        it = self.itemAt(pos)
        if it is None:
            return None, ""
        z = zones(self.visualItemRect(it))
        if not z["card"].contains(pos):
            return None, ""
        return it, next((k for k in ("oir", "bajar") if z[k].contains(pos) and not (k == "bajar" and self.no_down)), "ver")

    def contextMenuEvent(self, e):
        it, _ = self.zone(e.pos())
        if it is not None:
            self.menu_on.emit(it.data(Qt.ItemDataRole.UserRole), e.globalPos())

    def mousePressEvent(self, e):
        self.pressed_on = self.zone(e.position().toPoint()) if e.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        pos = e.position().toPoint()
        it, z = self.zone(pos)
        was, self.pressed_on = self.pressed_on, None
        if e.button() == Qt.MouseButton.LeftButton and it is not None and was and was[0] is it and was[1] == z:
            self.clicked_on.emit(it.data(Qt.ItemDataRole.UserRole), z, self.viewport().mapToGlobal(pos))

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        it, _ = self.zone(e.position().toPoint())
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if it else Qt.CursorShape.ArrowCursor)
        self.viewport().update()

    def keyPressEvent(self, e):
        it = self.currentItem()
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and it is not None:
            self.clicked_on.emit(it.data(Qt.ItemDataRole.UserRole), "ver", self.viewport().mapToGlobal(QPoint(0, 0)))
            return
        super().keyPressEvent(e)


def zones(r):
    """Donde va cada cosa dentro de la tarjeta."""
    card = r.adjusted(4, 4, -4, -4)
    img = QRect(card.x() + 4, card.y() + 4, card.width() - 8, (card.width() - 8) * 9 // 16)
    y = card.bottom() - 34
    down = QRect(card.right() - 40, y, 36, 28)
    hear = QRect(down.left() - 88, y, 82, 28)
    return {"card": card, "img": img, "title": QRect(img.x() + 2, img.bottom() + 6, img.width() - 4, 40),
            "channel": QRect(img.x() + 2, y, hear.left() - img.x() - 8, 28), "oir": hear, "bajar": down}


class CardDelegate(QStyledItemDelegate):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.down = down_icon()
        self.f_title = self._font(10.5)
        self.f_small = self._font(9)

    @staticmethod
    def _font(size):
        f = QFont("Segoe UI")
        f.setPointSizeF(size)
        f.setBold(True)
        return f

    def sizeHint(self, opt, idx):
        return self.page.list.gridSize()

    def paint(self, p, opt, idx):
        r = idx.data(Qt.ItemDataRole.UserRole)
        win = self.page.win
        z = zones(opt.rect)
        mouse = self.page.list.viewport().mapFromGlobal(self.page.cursor().pos())
        over = bool(opt.state & QStyle.StateFlag.State_MouseOver)
        now = win.online is not None and win.online.url == r["url"]
        p.save()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if over or now:
            p.setPen(QPen(QColor(GOLD), 1.4) if now else Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 16))
            p.drawRoundedRect(z["card"], 14, 14)
        img = z["img"]
        path = QPainterPath()
        path.addRoundedRect(img, 12, 12)
        p.save()
        p.setClipPath(path)
        pm = self.page.image(r["url"])
        if pm:
            p.drawPixmap(img, pm)
        else:
            p.fillRect(img, QColor("#1b1b20"))
            p.setPen(QColor("#5a4a14"))
            p.setFont(QFont("Segoe UI", 26))
            p.drawText(img, Qt.AlignmentFlag.AlignCenter, "♪")
        if over and img.contains(mouse):
            p.fillRect(img, QColor(0, 0, 0, 70))
        p.restore()
        if over and img.contains(mouse):
            c = img.center()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(GOLD))
            p.drawEllipse(c, 23, 23)
            tri = QPainterPath()
            tri.moveTo(c.x() - 6, c.y() - 10)
            tri.lineTo(c.x() - 6, c.y() + 10)
            tri.lineTo(c.x() + 11, c.y())
            tri.closeSubpath()
            p.fillPath(tri, QColor("#1a1400"))
        # por donde vas
        seen = 0 if win.kids.on else win.history.progress(r["url"])
        if seen:
            p.save()
            p.setClipPath(path)
            p.fillRect(QRect(img.x(), img.bottom() - 4, img.width(), 5), QColor(255, 255, 255, 70))
            p.fillRect(QRect(img.x(), img.bottom() - 4, int(img.width() * seen), 5), QColor("#ff2b2b"))
            p.restore()
        # duracion
        p.setFont(self.f_small)
        fm = QFontMetrics(self.f_small)
        s = int(r.get("duration") or 0)
        if s:
            t = f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else fmt_time(s)
            w = fm.horizontalAdvance(t) + 12
            b = QRect(img.right() - w - 6, img.bottom() - 27, w, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 200))
            p.drawRoundedRect(b, 5, 5)
            p.setPen(QColor("#ffffff"))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, t)
        if channels.is_new(r) and self.page.section != HISTORY and not win.kids.on:
            b = QRect(img.x() + 7, img.y() + 7, fm.horizontalAdvance("Nuevo") + 16, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(GOLD))
            p.drawRoundedRect(b, 10, 10)
            p.setPen(QColor("#0b0b0b"))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, "Nuevo")
        # titulo en dos renglones
        p.setPen(QColor(GOLD) if now else QColor("#ffffff"))
        p.setFont(self.f_title)
        self._two_lines(p, z["title"], r["title"])
        p.setFont(self.f_small)
        p.setPen(QColor("#9a9a9a"))
        c, when = z["channel"], channels.ago(r.get("date"))
        name = fm.elidedText(r.get("channel") or "", Qt.TextElideMode.ElideRight, c.width())
        if when:      # el canal arriba y cuando salio abajo
            p.drawText(QRect(c.x(), c.y() - 4, c.width(), 17), Qt.AlignmentFlag.AlignVCenter, name)
            p.drawText(QRect(c.x(), c.y() + 13, c.width(), 17), Qt.AlignmentFlag.AlignVCenter, when)
        else:
            p.drawText(c, Qt.AlignmentFlag.AlignVCenter, name)
        # oir y bajar
        hearing = now and not win.online.video
        for k in ("oir",) if self.page.list.no_down else ("oir", "bajar"):
            p.setPen(QPen(QColor(GOLD), 1))
            p.setBrush(QColor("#2b2208") if over and z[k].contains(mouse) else Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(z[k], 14, 14)
        p.setPen(QColor(GOLD))
        p.drawText(z["oir"], Qt.AlignmentFlag.AlignCenter, "▶ Oír" if not hearing else "Cargando" if win.on_loading
                   else "❚❚ Pausa" if win.is_playing else "▶ Seguir")
        if not self.page.list.no_down:
            self.down.paint(p, z["bajar"].adjusted(10, 6, -10, -6))
        p.restore()

    def _two_lines(self, p, rect, text):
        fm = QFontMetrics(self.f_title)
        lay = QTextLayout(text, self.f_title)
        lay.beginLayout()
        line = lay.createLine()
        line.setLineWidth(rect.width())
        # Qt cuenta en utf-16 (un emoji vale 2) y Python no
        cut = len(text.encode("utf-16-le")[:line.textLength() * 2].decode("utf-16-le", "ignore"))
        lay.endLayout()
        h = rect.height() // 2
        p.drawText(QRect(rect.x(), rect.y(), rect.width(), h), Qt.AlignmentFlag.AlignVCenter, text[:cut].rstrip())
        if text[cut:].strip():
            p.drawText(QRect(rect.x(), rect.y() + h, rect.width(), h), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(text[cut:].strip(), Qt.TextElideMode.ElideRight, rect.width()))


class HomePage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.section = 0
        self.channel = None      # el canal que estas viendo
        self.ticket = 0          # para ignorar lo que llegue de una categoria que ya cambiaste
        self.fetching = False
        self.ended = False
        self.retry_at = 0        # si se corto el internet, no insiste a cada rato
        self.started = False
        self.asked = False       # tocaste Inicio: quieres cosas nuevas ya
        self.tried = 0
        self.waiting = None      # llegaron nuevos mientras ibas mas abajo: no se te mueve nada
        self.shown = OrderedDict.fromkeys(x for x in _read(SHOWN, []) if isinstance(x, str))
        self.save_shown = QTimer(self)
        self.save_shown.setSingleShot(True)
        self.save_shown.setInterval(4000)
        self.save_shown.timeout.connect(self.keep_shown)
        self.videos = []
        self.images = OrderedDict()   # link -> miniatura | None (viene en camino) | False (fallo)
        self.net = QThreadPool(self)
        self.net.setMaxThreadCount(2)
        self.pics = QThreadPool(self)
        self.pics.setMaxThreadCount(4)
        self.ahead = QThreadPool(self)
        self.ahead.setMaxThreadCount(1)
        self.prepared = {}       # link -> hora en que se preparo

        v = QVBoxLayout(self)
        v.setContentsMargins(18, 10, 12, 0)
        v.setSpacing(6)
        box = QWidget()
        flow = FlowLayout(box)
        self.group = QButtonGroup(self)
        names = [(i, n) for i, (n, _) in enumerate(SECTIONS)]
        names[1:1] = [(HISTORY, "🕘 Historial"), (FOLLOWING, "🔔 Siguiendo"), (SAVED, "🔖 Guardados"), (CHANNEL, "👤")]
        for i, name in names + [(KIDS + i, n) for i, (n, _) in enumerate(kids.SECTIONS)]:
            b = QPushButton(name)
            b.setObjectName("chip")
            b.setStyleSheet("padding: 7px 8px;")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=i: self.open(k))
            self.group.addButton(b, i)
            flow.addWidget(b)
        v.addWidget(box)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(3)
        keep = self.bar.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.bar.setSizePolicy(keep)
        v.addWidget(self.bar)
        self.list = Cards()
        self.list.setItemDelegate(CardDelegate(self))
        self.list.clicked_on.connect(self.on_click)
        self.list.menu_on.connect(self.card_menu)
        self.list.verticalScrollBar().valueChanged.connect(self.on_scroll)
        self.list.viewport().installEventFilter(self)
        v.addWidget(self.list, 1)
        self.empty = QPushButton("", self.list)
        self.empty.setStyleSheet("background:transparent;color:#9a9a9a;font-size:16px;")
        self.empty.clicked.connect(lambda: self.fetch(False))

        self.pill = QPushButton("↑  Videos nuevos", self.list)
        self.pill.setStyleSheet("background:#d4af37;color:#0b0b0b;font-weight:800;font-size:14px;border-radius:18px;padding:9px 18px;")
        self.pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pill.clicked.connect(self.put_new)
        self.pill.hide()
        # si dejas Titan abierto, al rato tambien hay cosas nuevas
        self.clock = QTimer(self)
        self.clock.setInterval(60_000)
        self.clock.timeout.connect(self.look_for_new)
        self.clock.start()

        # si dejas el mouse sobre un video se va preparando, para que abra mas rapido
        self.hover = QTimer(self)
        self.hover.setSingleShot(True)
        self.hover.setInterval(900)
        self.hover.timeout.connect(self.prepare)
        self.set_kids()

    # ------------------------------------------------ que se ve
    def set_kids(self):
        """Pone las categorias que tocan, segun este o no el modo ninos."""
        on = self.win.kids.on
        for b in self.group.buttons():
            b.setVisible((self.group.id(b) >= KIDS) == on and (self.group.id(b) != CHANNEL or self.channel is not None))
        self.list.no_down = on
        first = KIDS if on else 0
        self.group.button(first).setChecked(True)
        self.section = -1
        if self.started:
            self.open(first)
        else:
            self.section = first
            self.show_videos(saved(first))
            self.paint_state(None)

    def start(self):
        """Ya se leyo tu musica: ahora si se puede armar "Para ti"."""
        if not self.started:
            self.started = True
            if self.section not in (HISTORY, SAVED, CHANNEL) and (not self.videos or age(self.section) > FRESH_FOR):
                self.fetch(False)

    def look_for_new(self):
        if (self.started and self.isVisible() and self.window().isActiveWindow() and self.section not in (HISTORY, SAVED, CHANNEL) and self.waiting is None
                and (self.section != FOLLOWING or self.win.channels.items)
                and age(self.section) > FRESH_FOR and time.monotonic() - self.tried > 60):
            self.fetch(False)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.look_for_new)

    def put_new(self):
        if self.waiting is not None:
            self.ended = False
            self.show_videos(self.waiting)

    def place_pill(self):
        self.pill.setVisible(self.waiting is not None)
        self.pill.adjustSize()
        self.pill.move((self.list.viewport().width() - self.pill.width()) // 2, 12)
        self.pill.raise_()

    def keep_shown(self):
        while len(self.shown) > MAX_SHOWN:
            self.shown.popitem(last=False)
        _write(SHOWN, list(self.shown))

    def open_channel(self, ch):
        """Todo lo de un canal, con su propio boton junto a "Siguiendo"."""
        self.channel = ch
        b = self.group.button(CHANNEL)
        b.setText("👤 " + (ch["n"] if len(ch["n"]) <= 28 else ch["n"][:27] + "…").replace("&", "&&"))
        b.show()
        b.setChecked(True)
        self.section = -1
        self.open(CHANNEL)

    def follow_changed(self):
        """Empezaste a seguir a alguien o lo dejaste: Siguiendo se vuelve a armar."""
        _cache_file(FOLLOWING).unlink(missing_ok=True)
        if self.section == FOLLOWING:
            self.asked = True
            self.fetching = False
            self.fetch(False)

    def open(self, i):
        self.asked = False
        if i == HISTORY:
            self.section = i
            self.ticket += 1
            self.fetching = False
            self.net.clear()
            self.show_videos(self.win.history.rows())
            self.paint_state("Aquí va a salir lo que oigas y veas,\npara seguirle donde te quedaste.")
            return
        if i == SAVED:
            self.section = i
            self.ticket += 1
            self.fetching = False
            self.net.clear()
            self.show_videos(channels.remember(self.win.saved.rows()))
            self.paint_state("Aquí van los videos que guardes para después.\nEn Buscar, toca los tres puntitos ⋮ y luego «Guardar».")
            return
        if i == self.section and self.videos:
            self.refresh()
            return
        self.section = i
        self.ticket += 1
        self.fetching = self.ended = False
        self.net.clear()
        self.show_videos(saved(i))   # lo de la vez pasada sale al instante
        self.paint_state(None)
        if not self.videos or (i != CHANNEL and age(i) > FRESH_FOR):
            self.fetch(False)

    def refresh(self):
        if self.section in (HISTORY, SAVED):
            self.open(self.section)
            return
        self.list.scrollToTop()
        if self.waiting is not None:
            self.put_new()
            return
        self.asked = True
        self.fetch(False)

    def fetch(self, more):
        if self.section in (HISTORY, SAVED) or self.fetching or (more and (self.ended or not self.videos or len(self.videos) >= MAX_VIDEOS or time.monotonic() < self.retry_at)):
            return
        self.fetching = True
        if not more:
            self.tried = time.monotonic()
        self.ticket += 1
        t, i, have = self.ticket, self.section, list(self.videos) if more else []
        songs = sorted(self.win.songs, key=lambda s: (not self.win.store.is_fav(s.name), -s.mtime))
        titles = [f"{s.title} {s.artist}" for s in songs[:3]]
        shown, artists = set(self.shown), [r["channel"] for r in self.win.history.rows()]
        follow, channel = list(self.win.channels.items), self.channel
        self.paint_state(None)

        def failed(m):
            log_error(f"Inicio: {m}")
            self.arrived(t, more, None)
        run_bg(lambda: fetch(i, have, titles, shown, artists, follow, channel), lambda r: self.arrived(t, more, r), failed, self.net)

    def arrived(self, t, more, new):
        if t != self.ticket:
            return
        self.fetching = False
        if new and more:
            self.add(new)
        elif new and not self.asked and self.videos and self.list.verticalScrollBar().value() > 0:
            self.waiting = new
            self.place_pill()
        elif new:
            self.ended = False
            self.show_videos(new)
        elif more and new is None:
            self.retry_at = time.monotonic() + 5    # se corto: al seguir bajando vuelve a intentar
        elif more:
            self.ended = True
        if not more:
            self.asked = False
        if self.section == FOLLOWING and new == [] and not more:
            self.show_videos([])
        if self.section == FOLLOWING and not self.win.channels.items:
            self.paint_state("Todavía no sigues a nadie.\nAbre un video y toca «＋ Seguir».")
            return
        self.paint_state("No pude traer los videos.\nRevisa tu internet y toca aquí." if new is None
                         else "No encontré videos.\nToca aquí para intentar otra vez.")

    def show_videos(self, videos):
        self.videos = []
        self.waiting = None
        self.pill.hide()
        self.list.clear()
        for u in [u for u, pm in self.images.items() if pm is False]:
            del self.images[u]   # las miniaturas que fallaron se vuelven a pedir
        self.add(videos)
        self.list.scrollToTop()

    def add(self, videos):
        self.videos += videos
        for r in videos:
            it = QListWidgetItem(r["title"])   # para lectores de pantalla; lo que se ve lo pinta CardDelegate
            it.setData(Qt.ItemDataRole.UserRole, r)
            self.list.addItem(it)

    def paint_state(self, msg):
        self.bar.setVisible(self.fetching)
        self.empty.setVisible(not self.videos)
        self.empty.setText("Preparando tu música..." if self.fetching or msg is None else msg)
        self.center_empty()

    def center_empty(self):
        self.empty.setGeometry(0, max(0, self.list.height() // 2 - 50), self.list.width(), 90)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self.center_empty)
        QTimer.singleShot(0, self.place_pill)

    def on_scroll(self, y):
        if y > 0 and y >= self.list.verticalScrollBar().maximum() - 2 * self.list.gridSize().height():
            self.fetch(True)

    # ------------------------------------------------ miniaturas
    def image(self, url):
        vid = video_id(url)
        if self.section not in (HISTORY, SAVED) and next(reversed(self.shown), None) != vid and vid:
            if vid not in self.shown:
                self.save_shown.start()
            self.shown[vid] = None
            self.shown.move_to_end(vid)
        if url in self.images:
            self.images.move_to_end(url)
            return self.images[url] or None
        self.images[url] = None
        while len(self.images) > MAX_IMAGES:
            self.images.popitem(last=False)
        width = int((self.list.gridSize().width() - 16) * self.devicePixelRatioF())

        def ok(img):
            self.images[url] = QPixmap.fromImage(img)
            self.list.viewport().update()
        run_bg(lambda: _load_image(url, width), ok, lambda m: self.images.__setitem__(url, False), self.pics)
        return None

    # ------------------------------------------------ lo que se toca
    def on_click(self, r, zone, where):
        self.hover.stop()
        # Qt regresa una copia: se busca el mismo de la lista
        r = next((x for x in self.videos if x["url"] == r["url"]), r)
        if zone == "bajar":
            self.win.download_menu(r, where)
        else:
            self.play(r, zone == "ver")

    def play(self, r, video):
        pos = 0 if self.win.kids.on else self.win.history.resume_at(r["url"], self.section != HISTORY)
        self.win.play_online(r, video, self.videos, pos)

    def card_menu(self, r, where):
        if self.win.kids.on:
            return
        r = next((x for x in self.videos if x["url"] == r["url"]), r)
        m = QMenu(self)
        m.addAction("👁  Ver").triggered.connect(lambda: self.play(r, True))
        m.addAction("▶  Oír").triggered.connect(lambda: self.play(r, False))
        m.addAction("🎵  Descargar música").triggered.connect(lambda: self.win.start_download(r, None, "audio"))
        m.addAction("🎬  Descargar video").triggered.connect(lambda: self.win.start_download(r, None, "video"))
        m.addAction("🎁  Pasar por WhatsApp").triggered.connect(lambda: self.win.share(r["title"], [(video_id(r["url"]) or "", r["title"])]))
        self.win.save_action(m, r)
        self.win.channel_actions(m, r)
        if self.win.history.progress(r["url"]):
            m.addAction("🕘  Quitar del historial").triggered.connect(lambda: self.forget(r))
        m.exec(where)

    def saved_changed(self):
        if self.section == SAVED:
            y = self.list.verticalScrollBar().value()
            self.open(SAVED)
            self.list.verticalScrollBar().setValue(y)

    def forget(self, r):
        self.win.history.remove(r["url"])
        if self.section == HISTORY:
            y = self.list.verticalScrollBar().value()
            self.open(HISTORY)
            self.list.verticalScrollBar().setValue(y)
        self.list.viewport().update()

    def eventFilter(self, o, e):
        if e.type() == QEvent.Type.MouseMove:
            self.hover.start()
        elif e.type() in (QEvent.Type.Leave, QEvent.Type.Wheel):
            self.hover.stop()
        return super().eventFilter(o, e)

    def prepare(self):
        it, _ = self.list.zone(self.list.viewport().mapFromGlobal(self.cursor().pos()))
        now = time.time()
        self.prepared = {u: t for u, t in self.prepared.items() if now - t < 3600}
        # uno a la vez y con tope, para no llenar de preguntas a YouTube
        if it is None or not self.isVisible() or self.win.on_loading or self.ahead.activeThreadCount() or len(self.prepared) >= 15 or engine.resting():
            return
        url = it.data(Qt.ItemDataRole.UserRole)["url"]
        if url in self.prepared:
            return
        self.prepared[url] = now
        height = self.win.settings["watch_quality"]
        run_bg(lambda: engine.video_url(url, False, height), fail=engine.wants_rest, pool=self.ahead)

    note = staticmethod(note)

    def close_pools(self):
        self.hover.stop()
        for p in (self.net, self.pics, self.ahead):
            p.clear()
