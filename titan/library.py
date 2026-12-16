"""Biblioteca de musica: escanea la carpeta, favoritas y playlists."""
import json
import time
from dataclasses import dataclass
from pathlib import Path

from .config import APPDATA, AUDIO_EXTS, log_error

try:
    import mutagen
except Exception:  # pragma: no cover
    mutagen = None


@dataclass
class Song:
    path: Path
    title: str
    artist: str
    duration: float
    size: int
    mtime: float

    @property
    def name(self):
        return self.path.name

    def meta(self):
        mb = self.size / 1024 / 1024
        d = time.strftime("%d %b %Y", time.localtime(self.mtime)).lower()
        return f"{mb:.1f} MB · {d}"


def _read(p: Path) -> Song:
    st = p.stat()
    title, artist, dur = p.stem, "", 0.0
    if mutagen is not None:
        try:
            f = mutagen.File(p, easy=True)
            if f is not None:
                dur = float(getattr(f.info, "length", 0) or 0)
                t = f.get("title")
                a = f.get("artist")
                if t:
                    title = str(t[0])
                if a:
                    artist = str(a[0])
        except Exception:
            pass
    return Song(p, title, artist, dur, st.st_size, st.st_mtime)


def scan(folder: Path):
    folder = Path(folder)
    songs = []
    if not folder.exists():
        return songs
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            try:
                songs.append(_read(p))
            except Exception as e:
                log_error(f"No pude leer {p}: {e}")
    return songs


def cover_bytes(path: Path):
    """Caratula incrustada (bytes) o None."""
    if mutagen is None:
        return None
    try:
        f = mutagen.File(path)
        if f is None:
            return None
        tags = f.tags
        if tags is None:
            return None
        # mp3 (ID3)
        for k in tags.keys():
            if str(k).startswith("APIC"):
                return tags[k].data
        # m4a
        if "covr" in tags and tags["covr"]:
            return bytes(tags["covr"][0])
        # flac
        pics = getattr(f, "pictures", None)
        if pics:
            return pics[0].data
    except Exception:
        pass
    return None


class Store:
    """Favoritas y playlists (se guardan por nombre de archivo)."""

    def __init__(self):
        self.file = APPDATA / "library.json"
        self.favs = []
        self.playlists = {}
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            self.favs = d.get("favs", [])
            self.playlists = d.get("playlists", {})
        except Exception:
            pass

    def save(self):
        try:
            self.file.write_text(json.dumps({"favs": self.favs, "playlists": self.playlists},
                                            ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:
            log_error(f"No pude guardar la biblioteca: {e}")

    def is_fav(self, name):
        return name in self.favs

    def toggle_fav(self, name):
        if name in self.favs:
            self.favs.remove(name)
        else:
            self.favs.append(name)
        self.save()

    def new_playlist(self, title):
        self.playlists.setdefault(title, [])
        self.save()

    def add_to_playlist(self, title, names):
        lst = self.playlists.setdefault(title, [])
        for n in names:
            if n not in lst:
                lst.append(n)
        self.save()

    def delete_playlist(self, title):
        self.playlists.pop(title, None)
        self.save()

    def forget(self, name):
        if name in self.favs:
            self.favs.remove(name)
        for l in self.playlists.values():
            if name in l:
                l.remove(name)
        self.save()
