"""Las opciones que salen mientras escribes en Buscar, como en YouTube: primero lo que ya
buscaste tu en esta compu (relojito) y luego lo que sugiere YouTube (lupa)."""
import json
import re
import unicodedata
import urllib.parse
import urllib.request

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QMenu, QStyle, QStyledItemDelegate

from .config import APPDATA, log_error

URL = "https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=es&ie=utf-8&oe=utf-8&q="
FILE = APPDATA / "busquedas.json"
MAX_MINE = 40
SHOW = 11
ROW = 38
LINK = re.compile(r"://|www\.|youtu\.be|;|^lista:", re.I)


def ask(q):
    """Lo que sugiere YouTube. Sin internet: nada."""
    try:
        with urllib.request.urlopen(urllib.request.Request(URL + urllib.parse.quote(q), headers={"User-Agent": "Mozilla/5.0"}), timeout=5) as r:
            return [s.strip() for s in json.loads(r.read(200_000).decode("utf-8", "replace"))[1] if isinstance(s, str) and s.strip()]
    except Exception:  # noqa
        return []


def simple(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


class _Row(QStyledItemDelegate):
    def __init__(self, box):
        super().__init__(box)
        self.box = box

    def sizeHint(self, opt, ix):
        return QSize(100, ROW)

    def paint(self, p, opt, ix):
        text, mine = ix.data(Qt.ItemDataRole.DisplayRole), ix.data(Qt.ItemDataRole.UserRole)
        p.save()
        if opt.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver):
            p.fillRect(opt.rect, QColor("#2c2614"))
        r = opt.rect.adjusted(18, 0, -14, 0)
        f = QFont(opt.font)
        f.setPixelSize(15)
        p.setFont(f)
        p.setPen(QColor("#f2f2f2"))
        p.drawText(QRect(r.x(), r.y(), 26, r.height()), Qt.AlignmentFlag.AlignVCenter, "🕘" if mine else "🔍")
        # en negritas lo que te falta por escribir
        typed, x = self.box.typed, r.x() + 36
        n = len(typed) if typed and simple(text).startswith(simple(typed)) else 0
        if n:
            p.drawText(QRect(x, r.y(), r.right() - x, r.height()), Qt.AlignmentFlag.AlignVCenter, text[:n])
            x += QFontMetrics(f).horizontalAdvance(text[:n])
        f.setBold(bool(typed))
        p.setFont(f)
        rest = QFontMetrics(f).elidedText(text[n:], Qt.TextElideMode.ElideRight, r.right() - x)
        p.drawText(QRect(x, r.y(), r.right() - x, r.height()), Qt.AlignmentFlag.AlignVCenter, rest)
        p.restore()


class Suggest(QListWidget):
    """edit = la caja; go = buscar lo que dice la caja; run_bg = para no trabar la ventana."""

    def __init__(self, page, edit, go, run_bg):
        super().__init__(page)
        self.field, self.go, self.run_bg = edit, go, run_bg
        self.typed = ""
        self.ticket = 0          # para ignorar lo que llegue tarde
        self.mine = []
        try:
            self.mine = [s for s in json.loads(FILE.read_text(encoding="utf-8")) if isinstance(s, str)][:MAX_MINE]
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa
            log_error(f"Busquedas: {e}")
        self.setStyleSheet("QListWidget{background:#17171b;border:1px solid #3a3a42;border-radius:14px;padding:6px 0;}")
        self.setItemDelegate(_Row(self))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        self.itemClicked.connect(self.pick)
        self.wait = QTimer(self)
        self.wait.setSingleShot(True)
        self.wait.setInterval(180)      # espera a que dejes de teclear, para no preguntar por cada letra
        self.wait.timeout.connect(self.fetch)
        edit.textEdited.connect(self.update_list)
        edit.installEventFilter(self)
        page.installEventFilter(self)
        self.hide()

    # ------------------------------------------------ lo que ya buscaste
    def save(self):
        try:
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.mine, ensure_ascii=False), encoding="utf-8")
            tmp.replace(FILE)
        except OSError as e:
            log_error(f"Busquedas: {e}")

    def note(self, text):
        t = " ".join(text.lower().split())
        if t and len(t) <= 80 and not LINK.search(t):
            self.mine = [t] + [s for s in self.mine if s != t][:MAX_MINE - 1]
            self.save()

    def forget(self):
        self.mine = []
        self.save()

    def like(self, q):
        b = simple(q)
        r = [s for s in self.mine if simple(s).startswith(b) or " " + b in simple(s)]
        return r[:4 if q else SHOW]

    # ------------------------------------------------ que se ve
    def update_list(self, *_):
        self.typed = self.field.text().strip()
        self.ticket += 1
        self.wait.stop()
        if LINK.search(self.typed):
            self.close_list()
            return
        self.fill([])
        if self.typed:
            self.wait.start()

    def fetch(self):
        t, q = self.ticket, self.typed

        def came(r):
            if t == self.ticket and r:
                self.fill(r)
        self.run_bg(lambda: ask(q), came)

    def fill(self, others):
        mine = self.like(self.typed)
        self.clear()
        for s in (mine + [s for s in others if s not in mine])[:SHOW]:
            it = QListWidgetItem(s)
            it.setData(Qt.ItemDataRole.UserRole, s in mine)
            self.addItem(it)
        if not self.count():
            self.hide()
            return
        page = self.parentWidget()
        p = self.field.mapTo(page, QPoint(0, self.field.height() + 4))
        self.setGeometry(p.x(), p.y(), self.field.width(), min(self.count() * ROW + 14, page.height() - p.y() - 6))
        self.show()
        self.raise_()

    def close_list(self):
        self.ticket += 1
        self.wait.stop()
        self.hide()

    def pick(self, it):
        self.field.setText(it.text())
        self.close_list()
        self.go()

    def menu(self, pos):
        it = self.itemAt(pos)
        if it is None or not it.data(Qt.ItemDataRole.UserRole):
            return
        text, m = it.text(), QMenu(self)
        m.addAction("Quitar de tus búsquedas", lambda: self.drop(text))
        m.exec(self.viewport().mapToGlobal(pos))

    def drop(self, text):
        self.mine = [s for s in self.mine if s != text]
        self.save()
        self.update_list()

    def eventFilter(self, o, e):
        t = e.type()
        if o is not self.field:
            if t in (QEvent.Type.Resize, QEvent.Type.Hide):
                self.close_list()
            return False
        if t == QEvent.Type.MouseButtonRelease:
            self.update_list()        # al picarle a la caja salen las tuyas
        elif t == QEvent.Type.FocusOut and e.reason() != Qt.FocusReason.PopupFocusReason:
            self.close_list()
        elif t == QEvent.Type.KeyPress and not self.isHidden():
            if e.key() == Qt.Key.Key_Escape:
                self.close_list()
                return True
            if e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                n = self.count() + 1          # la ultima posicion es lo que tu escribiste
                at = self.currentRow() if self.currentRow() >= 0 else self.count()
                at = (at + (1 if e.key() == Qt.Key.Key_Down else -1)) % n
                self.setCurrentRow(at if at < self.count() else -1)
                self.field.setText(self.item(at).text() if at < self.count() else self.typed)
                self.wait.stop()
                self.ticket += 1
                return True
        return False
