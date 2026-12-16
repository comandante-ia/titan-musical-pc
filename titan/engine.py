"""Motor de descargas: yt-dlp + ffmpeg. El motor se puede actualizar solo."""
import importlib
import importlib.machinery
import os
import sys
import urllib.request
from pathlib import Path

from .config import APPDATA, base_dir, log_error

ENGINE_DIR = APPDATA / "engine"
ENGINE_FILE = ENGINE_DIR / "yt-dlp"
ENGINE_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"

# Con --windowed no hay consola: evita que yt-dlp truene al escribir
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")


class _EngineFinder:
    """Hace que 'import yt_dlp' use la copia actualizada (AppData) antes que la incluida."""

    @classmethod
    def find_spec(cls, name, path=None, target=None):
        if name == "yt_dlp":
            return importlib.machinery.PathFinder.find_spec(name, [str(ENGINE_FILE)])
        if name.startswith("yt_dlp.") and path:
            return importlib.machinery.PathFinder.find_spec(name, path)
        return None


_yt = None


def ytdlp():
    global _yt
    if _yt is not None:
        return _yt
    if ENGINE_FILE.exists():
        sys.meta_path.insert(0, _EngineFinder)
        try:
            import yt_dlp  # noqa
            _yt = yt_dlp
            return _yt
        except Exception as e:
            log_error(f"Motor actualizado no cargo, uso el incluido: {e}")
            if _EngineFinder in sys.meta_path:
                sys.meta_path.remove(_EngineFinder)
            for m in [m for m in sys.modules if m == "yt_dlp" or m.startswith("yt_dlp.")]:
                del sys.modules[m]
            try:
                ENGINE_FILE.unlink()
            except Exception:
                pass
    import yt_dlp  # noqa
    _yt = yt_dlp
    return _yt


def engine_version() -> str:
    try:
        return ytdlp().version.__version__
    except Exception:
        return "?"


def update_engine() -> str:
    """Baja el yt-dlp mas nuevo. Se usa al reiniciar la app."""
    ENGINE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = ENGINE_FILE.with_suffix(".tmp")
    req = urllib.request.Request(ENGINE_URL, headers={"User-Agent": "TitanMusical"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
    if tmp.stat().st_size < 500_000:
        tmp.unlink()
        raise RuntimeError("La descarga del motor vino incompleta")
    os.replace(tmp, ENGINE_FILE)
    return "Motor de descargas actualizado. Cierra y abre la app para usarlo."


def deno_path():
    for name in ("deno.exe", "deno"):
        c = base_dir() / "ffmpeg" / name
        if c.exists():
            return str(c)
    return None


def ffmpeg_dir():
    cand = base_dir() / "ffmpeg"
    if (cand / "ffmpeg.exe").exists() or (cand / "ffmpeg").exists():
        return str(cand)
    return None  # usa el que haya en el PATH


class _Quiet:
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): pass


def _thumb_for(e):
    th = [t for t in (e.get("thumbnails") or []) if t.get("url")]
    if th:
        return min(th, key=lambda t: abs((t.get("width") or 320) - 320))["url"]
    vid = e.get("id")
    return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid else None


def search(query: str, n: int = 15):
    """Busca por texto o resuelve un link. Regresa lista de dicts."""
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist",
            "skip_download": True, "logger": _Quiet(), "socket_timeout": 20}
    is_link = query.strip().lower().startswith(("http://", "https://"))
    target = query.strip() if is_link else f"ytsearch{n}:{query.strip()}"
    with y.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(target, download=False)
    entries = info.get("entries") if info else None
    if entries is None:
        entries = [info]
    out = []
    for e in entries:
        if not e:
            continue
        vid = e.get("id")
        url = e.get("webpage_url") or e.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else None)
        if url and not url.startswith("http"):
            url = f"https://www.youtube.com/watch?v={vid or url}"
        if not url:
            continue
        out.append({
            "title": e.get("title") or "Sin titulo",
            "channel": e.get("channel") or e.get("uploader") or "",
            "duration": e.get("duration"),
            "url": url,
            "thumb": _thumb_for(e),
        })
    return out


class Cancelled(Exception):
    pass


def download(url: str, out_dir: Path, quality: str, progress, is_cancelled):
    """Baja el audio en mp3 con caratula y datos. progress(pct, texto)."""
    y = ytdlp()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def hook(d):
        if is_cancelled():
            raise Cancelled()
        if d["status"] == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if tot:
                pct = int(d.get("downloaded_bytes", 0) * 100 / tot)
                sp = d.get("speed")
                progress(min(pct, 99), f"Descargando {pct}%" + (f" · {sp/1024/1024:.1f} MB/s" if sp else ""))
        elif d["status"] == "finished":
            progress(99, f"Convirtiendo a mp3 {quality} kbps...")

    one = ("list=" not in url) or ("watch?v=" in url)
    base_opts = {
        "format": "bestaudio/best",
        "outtmpl": str(out_dir / "%(title).150B.%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": one,
        "writethumbnail": True,
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(quality)},
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"},
            {"key": "FFmpegMetadata", "add_metadata": True},
            {"key": "EmbedThumbnail"},
        ],
        "quiet": True, "no_warnings": True, "noprogress": True, "logger": _Quiet(),
        "progress_hooks": [hook],
        "retries": 5, "fragment_retries": 5, "socket_timeout": 30,
        "concurrent_fragment_downloads": 4,
        "overwrites": False,
        "remote_components": ["ejs:github"],
    }
    ff = ffmpeg_dir()
    if ff:
        base_opts["ffmpeg_location"] = ff
    dn = deno_path()
    if dn:
        base_opts["js_runtimes"] = {"deno": {"path": dn}}

    # Si YouTube responde 403, se reintenta con otros "clientes" de YouTube
    attempts = [None, ["tv"], ["web_safari"], ["mweb"], ["ios"]]
    last = None
    for i, clients in enumerate(attempts):
        opts = dict(base_opts)
        if clients:
            opts["extractor_args"] = {"youtube": {"player_client": clients}}
        try:
            with y.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            progress(100, "Listo")
            return info
        except Cancelled:
            raise
        except Exception as e:  # noqa
            last = e
            txt = str(e)
            if i < len(attempts) - 1 and any(k in txt for k in ("403", "Forbidden", "format is not available", "Requested format")):
                progress(1, f"YouTube dijo 403, probando otro método ({i + 2}/{len(attempts)})...")
                continue
            raise
    raise last
