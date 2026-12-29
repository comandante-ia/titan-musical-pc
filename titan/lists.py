"""Pasar una lista por WhatsApp. La lista va adentro del link (no se sube a ningun lado).

Es el mismo link de la APK: se abre en el cel o en la compu.
"""
import base64
import json
import re
import zlib

from .config import log_error

PAGE = "https://comandante-ia.github.io/titan-musical-releases/lista.html"
MAX = 60
_LINK = re.compile(r"(?:lista\.html#|titanmusical://lista/?\?d=)([A-Za-z0-9_-]{8,20000})")
_FROM = re.compile(r"(?:youtube\.com/watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})")


def _clean(s):
    t = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f*]+", " ", s or "")).strip()
    return t[:50].strip()


def id_of(url):
    m = _FROM.search(url or "")
    return m.group(1) if m else ""


def id_in_file(path):
    """Las canciones que baja Titan traen adentro de que video salieron."""
    try:
        import mutagen
        tags = mutagen.File(path).tags or {}
        for k in tags.keys():
            if not str(k).startswith(("APIC", "covr")):
                m = _FROM.search(str(tags[k]))
                if m:
                    return m.group(1)
    except Exception as e:  # noqa
        log_error(f"No pude ver de donde salio {path}: {e}")
    return ""


def pack(name, songs):
    """songs = [(id o "", titulo)]"""
    d = json.dumps([_clean(name)] + [[i, _clean(t)] for i, t in songs[:MAX]], ensure_ascii=False, separators=(",", ":"))
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return base64.urlsafe_b64encode(c.compress(d.encode("utf-8")) + c.flush()).decode().rstrip("=")


def message(name, songs):
    go = songs[:MAX]
    if len(go) == 1:
        t = f"🎵 Te paso esta: *{_clean(go[0][1])}*\n"
    else:
        t = f"🎁 Te paso mi lista *{_clean(name)}* ({len(go)} canciones):\n" + "".join(f"• {_clean(x)}\n" for _, x in go[:8])
        if len(go) > 8:
            t += f"• y {len(go) - 8} más\n"
    return f"{t}\nÁbrela en Titan Musical 🦁\n{PAGE}#{pack(name, go)}"


def has_link(text):
    return bool(_LINK.search(text or ""))


def unpack(text):
    """(nombre, [resultados]) o None. Viene de fuera: se revisa todo."""
    m = _LINK.search(text or "")
    if not m:
        return None
    try:
        raw = base64.urlsafe_b64decode(m[1] + "=" * (-len(m[1]) % 4))
        d = json.loads(zlib.decompressobj(-15).decompress(raw, 100_000).decode("utf-8"))
        songs = []
        for x in d[1:]:
            vid, t = str(x[0]), _clean(str(x[1]))
            ok = re.fullmatch(r"[A-Za-z0-9_-]{11}", vid)
            if ok or t:
                # sin id se busca por su nombre cuando se vaya a oir
                songs.append({"title": t or "Canción", "channel": "", "duration": None,
                              "url": f"https://www.youtube.com/watch?v={vid}" if ok else "",
                              "thumb": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if ok else None})
            if len(songs) == MAX:
                break
        return (_clean(str(d[0])) or "Lista", songs) if songs else None
    except Exception:  # noqa: link roto o con trampa
        return None
