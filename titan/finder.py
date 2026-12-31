"""La busqueda como en YouTube: titulos en espanol, vistas, fecha y la foto del canal.
Si YouTube cambia algo y esto falla, se busca con el motor de siempre (engine.search).
"""
import json
import re
import time
import urllib.request

from . import engine
from .config import log_error

ONLY_VIDEOS = "EgIQAfABAQ=="
AGO = re.compile(r"hace (\d+) (segundo|minuto|hora|d[ií]a|semana|mes|año)")
UNITS = {"segundo": 1, "minuto": 60, "hora": 3600, "semana": 7 * 86400, "mes": 2630016, "año": 365 * 86400}


class More:
    """Lo que sigue de una busqueda. Se usa igual que engine.MoreResults."""

    def __init__(self, token, seen):
        self.token = token
        self.seen = set(seen)
        self.ended = token is None

    def next(self):
        out = []
        for _ in range(3):      # a veces una tanda trae puros repetidos
            rows, self.token = _ask({"continuation": self.token})
            for r in rows:
                if r["url"] not in self.seen:
                    self.seen.add(r["url"])
                    out.append(r)
            if out or self.token is None:
                break
        self.ended = self.token is None or not out
        return out


def search(text):
    """(videos, lo que sigue)"""
    try:
        rows, token = _ask({"query": text, "params": ONLY_VIDEOS})
        if rows:
            rows = list({r["url"]: r for r in rows}.values())
            return rows, More(token, [r["url"] for r in rows])
    except Exception as e:  # noqa
        log_error(f"Buscador: {e!r}")
    rows = engine.search(text)
    return rows, engine.MoreResults(text, [r["url"] for r in rows]) if rows else None


def _ask(body):
    body["context"] = {"client": {"clientName": "WEB", "clientVersion": "2.20261215.01.00", "hl": "es-419", "gl": "MX"}}
    req = urllib.request.Request("https://www.youtube.com/youtubei/v1/search?prettyPrint=false", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    return read(json.loads(urllib.request.urlopen(req, timeout=12).read()), time.time())


def read(root, now):
    rows = []
    for v in _all(root, "videoRenderer"):
        vid, title = v.get("videoId") or "", _text(v, "title")
        if len(vid) != 11 or not title:
            continue
        # si el video es de varios canales no viene uno solo: ese dato se queda sin saber
        ids = [str(b.get("browseId")) for b in _all(v.get("ownerText"), "browseEndpoint")]
        photos = [t["url"] for x in _all(v.get("channelThumbnailSupportedRenderers"), "thumbnail")
                  for t in x.get("thumbnails") or [] if t.get("url")]
        rows.append({"title": title, "channel": _text(v, "ownerText"), "duration": _seconds(_text(v, "lengthText")),
                     "url": f"https://www.youtube.com/watch?v={vid}", "thumb": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                     "views": _text(v, "shortViewCountText"), "date": _date(_text(v, "publishedTimeText"), now),
                     "channel_id": ids[0] if len(ids) == 1 and re.fullmatch(r"UC[\w-]{22}", ids[0]) else None,
                     "photo": photos[-1] if photos else None})
    tokens = [c.get("token") for x in _all(root, "continuationItemRenderer") for c in _all(x, "continuationCommand")]
    return rows, tokens[-1] if tokens else None


def _all(o, name):
    """Todos los objetos con ese nombre, esten donde esten."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k == name and isinstance(v, dict):
                yield v
            else:
                yield from _all(v, name)
    elif isinstance(o, list):
        for v in o:
            yield from _all(v, name)


def _text(o, field):
    t = o.get(field) or {}
    return (t.get("simpleText") or "".join(r.get("text") or "" for r in t.get("runs") or [])).strip()


def _seconds(t):
    s = 0
    for x in t.split(":"):
        if not x.strip().isdigit():
            return 0
        s = s * 60 + int(x)
    return s


def _date(t, now):
    """"hace 3 semanas" -> mas o menos cuando fue"""
    m = AGO.search(t)
    return now - int(m[1]) * UNITS.get(m[2], 86400) - 60 if m else 0
