"""La letra con sus tiempos, de lrclib.net (catalogo libre). Solo se le manda el nombre de la cancion."""
import hashlib
import json
import re
import unicodedata
import urllib.parse
import urllib.request

from .config import APPDATA, log_error

FOLDER = APPDATA / "letras"
_MARCA = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)]")
_SOBRA = r"oficial|official|video|lyric|letra|audio|\bhd\b|\b4k\b|visuali|remaster|clip|karaoke|estreno|en vivo|live"


def _words(s):
    n = "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")
    return set(re.sub(r"[\W_]+", " ", n).split())


def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w' ]+|_", " ", s)).strip()


def queries(title, channel):
    t = re.sub(rf"[(\[][^)\]]*(?:{_SOBRA})[^)\]]*[)\]]", " ", title, flags=re.I)
    short = next((p for p in re.split(r"\s*(?:\||｜|//|·|•)\s*", t) if len(_words(p)) > 1), t)
    clean = re.sub(r"\b(video ?clip|video|audio|oficial|official|lyrics?|letra|karaoke|hd|4k|estreno)\b", " ", short, flags=re.I)
    clean = _clean(re.sub(r"\b(ft|feat)\b\.?", " ", clean, flags=re.I))
    who = _clean(re.sub(r"(vevo|topic|oficial|official|music|m[uú]sica|channel|tv|records?|titan musical)", " ", channel or "", flags=re.I))
    out = [clean]
    if who and not _words(who) <= _words(clean):
        out.append(f"{clean} {who}")
    # "Artista - Cancion": a veces el nombre del artista viene distinto
    two = re.split(r"\s[-–—]\s", short)
    if len(two) > 1 and len(_words(two[1])) > 1:
        out.append(_clean(two[1]))
    return [q for q in dict.fromkeys(out) if q]


def _score(o, q, seconds, by_hand):
    timed = bool((o.get("syncedLyrics") or "").strip())
    if not timed and not (o.get("plainLyrics") or "").strip():
        return -1
    # que de verdad sea esa cancion: casi todas las palabras de su nombre tienen que venir en el titulo
    mine, its = _words(q), _words(re.sub(r"[(\[].*?[)\]]", " ", o.get("trackName") or ""))
    if not its or (not by_hand and len(its & mine) * 10 < len(its) * 7):
        return -1
    far = abs((o.get("duration") or 0) - seconds) if seconds > 0 else 20
    n = max(0, 40 - far) + (20 if _words(o.get("artistName")) & mine else 0) + len(its)
    return n + ((100 if far <= 4 else 45) if timed else 0)


def _ask(q):
    req = urllib.request.Request("https://lrclib.net/api/search?q=" + urllib.parse.quote(q), headers={"User-Agent": "TitanMusical"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(4_000_001)
    if len(data) > 4_000_000:
        raise ValueError("respuesta enorme")
    return [o for o in json.loads(data) if isinstance(o, dict)]


class Lyrics:
    def __init__(self, key, raw, shift=0):
        self.key, self.raw, self.shift = key, raw, shift   # shift: milisegundos (los videos traen introduccion)
        timed, loose = [], []
        for line in raw.splitlines():
            when, end = [], 0
            while m := _MARCA.match(line, end):
                when.append(int(int(m[1]) * 60_000 + float(m[2]) * 1000))
                end = m.end()
            t = line[end:].strip()
            timed += [(x, t or "♪") for x in when]
            if not when and t and not t.startswith("["):
                loose.append((-1, t))
        self.timed = bool(timed)
        self.lines = sorted(timed, key=lambda x: x[0]) or loose

    def at(self, ms):
        """Que renglon va en ese milisegundo (-1 = todavia no empieza)."""
        r = -1
        for i, (t, _) in enumerate(self.lines):
            if t + self.shift > ms:
                break
            r = i
        return r

    def save(self):
        try:
            FOLDER.mkdir(exist_ok=True)
            _file(self.key).write_text(json.dumps({"clave": self.key, "letra": self.raw, "ajuste": self.shift}, ensure_ascii=False), encoding="utf-8")
        except OSError as e:
            log_error(f"Letra: {e}")


def _file(key):
    return FOLDER / (hashlib.sha1(key.encode()).hexdigest()[:20] + ".json")


def find(key, title, channel, seconds, by_hand=None):
    """None = no hay letra de esa cancion. by_hand = lo que escribio la persona para buscarla."""
    if by_hand is None:
        try:
            d = json.loads(_file(key).read_text(encoding="utf-8"))
            if d["clave"] == key:
                return Lyrics(key, d["letra"], int(d["ajuste"]))
        except Exception:  # noqa: no estaba guardada
            pass
    best, points = None, -1
    for q in [by_hand] if by_hand else queries(title, channel):
        for o in _ask(q):
            n = _score(o, q, seconds, bool(by_hand))
            if n > points:
                best, points = o, n
        if points >= 100:
            break   # ya hay una con tiempos y que dura casi lo mismo
    if best is None:
        return None
    synced = (best.get("syncedLyrics") or "").strip()
    r = Lyrics(key, synced or best["plainLyrics"])
    if not r.lines:
        return None
    r.save()
    return r
