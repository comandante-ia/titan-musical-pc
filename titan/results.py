"""Los resultados de Buscar en grande, como en YouTube: foto del canal, vistas, fecha y los tres puntitos."""
import urllib.request
from collections import OrderedDict

from PySide6.QtCore import QPoint, QRect, Qt, QThreadPool
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QListWidgetItem, QMenu, QStyle

from . import channels
from .home import MAX_IMAGES, CardDelegate, Cards, _load_image
from .history import video_id
from .style import GOLD
from .ui import fmt_time, run_bg


def zones(r):
    card = r.adjusted(4, 4, -4, -4)
    img = QRect(card.x() + 4, card.y() + 4, card.width() - 8, (card.width() - 8) * 9 // 16)
    y = img.bottom() + 8
    photo = QRect(img.x() + 2, y, 34, 34)
    dots = QRect(card.right() - 34, y - 2, 32, 32)
    x = photo.right() + 10
    return {"card": card, "img": img, "canal": photo, "mas": dots, "title": QRect(x, y - 2, dots.left() - x - 4, 40),
            "channel": QRect(x, y + 40, card.right() - x - 6, 17), "views": QRect(x, y + 57, card.right() - x - 6, 17),
            "oir": QRect(img.x() + 8, img.bottom() - 35, 84, 28)}


class ResultCards(Cards):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.list = self          # para el que pinta, esta es la pagina y la lista
        self.section = None
        self.videos = []
        self.images = OrderedDict()   # link -> miniatura | None (viene en camino) | False (fallo)
        self.pics = QThreadPool(self)
        self.pics.setMaxThreadCount(4)
        self.setItemDelegate(ResultDelegate(self))
        self.clicked_on.connect(self.on_click)
        self.menu_on.connect(self.menu)

    def zone(self, pos):
        it = self.itemAt(pos)
        if it is None:
            return None, ""
        z = zones(self.visualItemRect(it))
        if not z["card"].contains(pos):
            return None, ""
        return it, next((k for k in ("oir", "mas", "canal") if z[k].contains(pos)), "ver")

    def show_videos(self, videos):
        self.videos = []
        self.clear()
        for u in [u for u, pm in self.images.items() if pm is False]:
            del self.images[u]
        self.add(videos)
        self.scrollToTop()

    def add(self, videos):
        self.videos = self.videos + videos
        for r in videos:
            it = QListWidgetItem(r["title"])
            it.setData(Qt.ItemDataRole.UserRole, r)
            self.addItem(it)

    # ------------------------------------------------ imagenes
    def _get(self, key, load):
        if key in self.images:
            self.images.move_to_end(key)
            return self.images[key] or None
        self.images[key] = None
        while len(self.images) > MAX_IMAGES * 2:
            self.images.popitem(last=False)

        def ok(img):
            self.images[key] = QPixmap.fromImage(img)
            self.viewport().update()
        run_bg(load, ok, lambda m: self.images.__setitem__(key, False), self.pics)
        return None

    def image(self, url):
        width = int((self.gridSize().width() - 16) * self.devicePixelRatioF())
        return self._get(url, lambda: _load_image(url, width))

    def photo(self, r):
        url = r.get("photo")
        if not url:
            return None
        return self._get(url, lambda: _load_photo(url))

    # ------------------------------------------------ lo que se toca
    def on_click(self, r, zone, where):
        # Qt regresa una copia: se busca el mismo de la lista
        r = next((x for x in self.videos if x["url"] == r["url"]), r)
        if zone == "mas":
            self.menu(r, where)
        elif zone == "canal" and r.get("channel"):
            self.win.see_channel(r)
        else:
            self.play(r, zone != "oir")

    def play(self, r, video):
        self.win.play_online(r, video, self.videos, self.win.history.resume_at(r["url"], True))

    def menu(self, r, where):
        r = next((x for x in self.videos if x["url"] == r["url"]), r)
        m = QMenu(self)
        m.addAction("👁  Ver").triggered.connect(lambda: self.play(r, True))
        m.addAction("▶  Oír").triggered.connect(lambda: self.play(r, False))
        m.addSeparator()
        m.addAction("🎵  Descargar música").triggered.connect(lambda: self.win.start_download(r, None, "audio"))
        m.addAction("🎬  Descargar video").triggered.connect(lambda: self.win.start_download(r, None, "video"))
        m.addSeparator()
        self.win.save_action(m, r)
        m.addAction("🎁  Pasar por WhatsApp").triggered.connect(lambda: self.win.share(r["title"], [(video_id(r["url"]) or "", r["title"])]))
        self.win.channel_actions(m, r)
        m.exec(where)


def _load_photo(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    img = QImage.fromData(urllib.request.urlopen(req, timeout=15).read())
    if img.isNull():
        raise ValueError("foto vacia")
    return img


class ResultDelegate(CardDelegate):
    def paint(self, p, opt, idx):
        r = idx.data(Qt.ItemDataRole.UserRole)
        page, win = self.page, self.page.win
        z = zones(opt.rect)
        mouse = page.viewport().mapFromGlobal(page.cursor().pos())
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
        pm = page.image(r["url"])
        if pm:
            p.drawPixmap(img, pm)
        else:
            p.fillRect(img, QColor("#1b1b20"))
        if over and img.contains(mouse):
            p.fillRect(img, QColor(0, 0, 0, 50))
        seen = win.history.progress(r["url"])
        if seen:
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
            b = QRect(img.right() - w - 8, img.bottom() - 31, w, 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 200))
            p.drawRoundedRect(b, 5, 5)
            p.setPen(QColor("#ffffff"))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, t)
        # oir sin ver
        hearing = now and not win.online.video
        p.setPen(QPen(QColor(GOLD), 1))
        p.setBrush(QColor("#4a3a0c") if over and z["oir"].contains(mouse) else QColor(0, 0, 0, 200))
        p.drawRoundedRect(z["oir"], 14, 14)
        p.setPen(QColor(GOLD))
        p.drawText(z["oir"], Qt.AlignmentFlag.AlignCenter, "▶ Oír" if not hearing else "Cargando" if win.on_loading
                   else "❚❚ Pausa" if win.is_playing else "▶ Seguir")
        # la foto del canal, o su inicial
        c = z["canal"]
        circle = QPainterPath()
        circle.addEllipse(c)
        pm = page.photo(r)
        p.save()
        p.setClipPath(circle)
        if pm:
            p.drawPixmap(c, pm)
        else:
            p.fillRect(c, QColor("#2a2415"))
            p.setFont(self.f_title)
            p.drawText(c, Qt.AlignmentFlag.AlignCenter, next((x for x in r.get("channel") or "" if x.isalnum()), "♪").upper())
        p.restore()
        # los tres puntitos
        d = z["mas"]
        p.setPen(Qt.PenStyle.NoPen)
        if over and d.contains(mouse):
            p.setBrush(QColor(255, 255, 255, 40))
            p.drawEllipse(d)
        p.setBrush(QColor("#ffffff"))
        for i in (-6, 0, 6):
            p.drawEllipse(d.center() + QPoint(1, i), 2, 2)
        p.setPen(QColor(GOLD) if now else QColor("#ffffff"))
        p.setFont(self.f_title)
        self._two_lines(p, z["title"], r["title"])
        p.setFont(self.f_small)
        p.setPen(QColor("#9a9a9a"))
        for k, t in (("channel", r.get("channel") or ""),
                     ("views", " · ".join(x for x in (r.get("views"), channels.ago(r.get("date"))) if x))):
            p.drawText(z[k], Qt.AlignmentFlag.AlignVCenter, fm.elidedText(t, Qt.TextElideMode.ElideRight, z[k].width()))
        p.restore()
