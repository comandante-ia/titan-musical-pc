"""Los canales que sigues y sus videos nuevos. Sin cuenta: la lista vive solo en esta compu.
Tambien la fecha de cada video, dicha como la dice YouTube ("hace 3 dias").
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import engine
from .config import APPDATA, log_error

FILE = APPDATA / "canales.json"
DAY = 86400
MAX_ROWS = 300
STEP = 30
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015", "m": "http://search.yahoo.com/mrss/"}

_known = OrderedDict()      # id del video -> (canal, fecha)
_lock = threading.Lock()
_reached = {}               # hasta que video va cada canal


def _vid(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else None


def remember(rows):
    with _lock:
        for r in rows:
            v = _vid(r.get("url"))
            if v and (r.get("channel_id") or r.get("date")):
                _known[v] = (r.get("channel_id"), r.get("date") or 0)
                _known.move_to_end(v)
        while len(_known) > 3000:
            _known.popitem(last=False)
    return rows


def _from_info(url, info):
    """Al abrir un video: se completa lo que no se sabia de el, sin preguntar nada extra."""
    cid, date = known(url)
    day = info.get("upload_date")
    if not date:
        date = info.get("timestamp") or (datetime.strptime(day + "+0000", "%Y%m%d%z").timestamp() if day else 0)
    remember([{"url": url, "channel_id": cid or info.get("channel_id"), "date": date}])


engine.on_info = _from_info


def known(url):
    with _lock:
        return _known.get(_vid(url), (None, 0))


# ---------------------------------------------------------------- fechas

def _many(n, one, more):
    return f"hace {n} {one if n == 1 else more}"


def ago(date, now=None):
    if not date:
        return ""
    s = max(0, int((now or time.time()) - date))
    only_day = int(date) % DAY == 0      # YouTube a veces solo dice el dia: esas caen justo a medianoche
    if not only_day or s < DAY / 2:
        if s < 3600:
            return _many(max(1, s // 60), "minuto", "minutos")
        if s < DAY:
            return _many(s // 3600, "hora", "horas")
    d = max(1, int(s / DAY + .5) if only_day else s // DAY)
    if d < 7:
        return _many(d, "día", "días")
    if d < 28:
        return _many(d // 7, "semana", "semanas")
    if d < 360:
        return _many(min(11, max(1, int(d / 30.44 + .5))), "mes", "meses")
    return _many(max(1, (d + 5) // 365), "año", "años")


def is_new(r):
    return bool(r.get("date")) and time.time() - r["date"] < 7 * DAY


# ---------------------------------------------------------------- los que sigues

class Channels:
    def __init__(self):
        self.items = []      # {"id", "n"}, el mas reciente primero
        try:
            for x in json.loads(FILE.read_text(encoding="utf-8")):
                if isinstance(x, dict) and re.fullmatch(r"UC[\w-]{22}", str(x.get("id"))):
                    self.items.append({"id": x["id"], "n": str(x.get("n") or "Canal")})
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa
            log_error(f"Canales: {e}")

    def follows(self, cid):
        return any(x["id"] == cid for x in self.items)

    def set(self, ch, on):
        self.items = ([{"id": ch["id"], "n": ch["n"]}] if on else []) + [x for x in self.items if x["id"] != ch["id"]]
        try:
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False), encoding="utf-8")
            tmp.replace(FILE)
        except OSError as e:
            log_error(f"Canales: {e}")


# ---------------------------------------------------------------- traer de internet

def _get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=10).read()


def who(url, name):
    """De que canal es un video. Casi siempre ya se sabe; si no, se le pregunta a YouTube."""
    cid = known(url)[0]
    if cid:
        return {"id": cid, "n": name}
    o = json.loads(_get("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(f"https://www.youtube.com/watch?v={_vid(url)}", safe="")))
    cid = engine.channel_id(o["author_url"])
    remember([{"url": url, "channel_id": cid, "date": known(url)[1]}])
    return {"id": cid, "n": o.get("author_name") or name}


def _feed(ch, kind):
    root = ET.fromstring(_get(f"https://www.youtube.com/feeds/videos.xml?playlist_id={kind}{ch['id'][2:]}"))
    out = []
    for e in root.findall("a:entry", NS):
        v = e.findtext("yt:videoId", "", NS)
        date = datetime.fromisoformat(e.findtext("a:published", "", NS)).timestamp()
        st = e.find(".//m:statistics", NS)
        views = int(st.get("views") or 0) if st is not None else 1
        # las que estan en vivo ahorita o apenas van a empezar todavia no se pueden ver
        if not v or (kind == "UULV" and (views == 0 or time.time() - date < 6 * 3600)):
            continue
        out.append({"title": e.findtext("a:title", "", NS) or "Sin titulo", "channel": e.findtext("a:author/a:name", "", NS) or ch["n"],
                    "duration": None, "url": f"https://www.youtube.com/watch?v={v}", "thumb": f"https://i.ytimg.com/vi/{v}/mqdefault.jpg",
                    "date": date, "channel_id": ch["id"]})
    return out


def _latest(ch):
    """Los 15 mas recientes: videos normales y transmisiones que ya acabaron. Sin Shorts."""
    out, bad = [], None
    ok = 0
    for kind in ("UULF", "UULV"):
        try:
            out += _feed(ch, kind)
            ok += 1
        except urllib.error.HTTPError as e:
            if e.code == 404:
                ok += 1        # no tiene de esos
            else:
                bad = e
        except Exception as e:  # noqa
            bad = e
    if not ok:
        raise bad
    return sorted(out, key=lambda r: -r["date"])


def news(items):
    """Lo mas nuevo de todos los que sigues, del mas reciente al mas viejo."""
    if not items:
        return []

    def one(ch):
        try:
            return _latest(ch)
        except Exception as e:  # noqa
            log_error(f"Canales: {e}")
            return None
    with ThreadPoolExecutor(min(6, len(items))) as ex:
        got = list(ex.map(one, items))
    if all(g is None for g in got):
        raise RuntimeError("No contesto ningun canal")
    return remember(sorted((r for g in got if g for r in g), key=lambda r: -r["date"])[:MAX_ROWS])


def for_home(items, shown):
    """Para "Para ti": lo de esta semana que no te ha salido, 2 por canal y 4 en total."""
    out, n = [], {}
    try:
        for r in news(items):
            if is_new(r) and _vid(r["url"]) not in shown and n.get(r["channel_id"], 0) < 2 and len(out) < 4:
                n[r["channel_id"]] = n.get(r["channel_id"], 0) + 1
                out.append(r)
    except Exception as e:  # noqa
        log_error(f"Canales: {e}")
    return out


def videos(ch, have):
    """Todo lo de un canal, por tandas. have = lo que ya se ve."""
    if not have:
        _reached[ch["id"]] = 0
        try:
            r = _latest(ch)
            if r:
                return remember(r)
        except Exception as e:  # noqa
            log_error(f"Canales: {e}")
    seen = {x["url"] for x in have}
    for _ in range(3):
        first = _reached.get(ch["id"], 0) + 1
        got = engine.channel_videos(ch["id"], ch["n"], first, first + STEP - 1)
        if not got:
            return []
        _reached[ch["id"]] = first + STEP - 1
        new = [x for x in got if x["url"] not in seen]
        if new:
            return remember(new)
    return []
