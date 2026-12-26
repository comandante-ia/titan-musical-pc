"""Motor de descargas: yt-dlp + ffmpeg. El motor se puede actualizar solo."""
import importlib
import importlib.machinery
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from . import sesion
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
    if e.get("thumbnail"):
        return e["thumbnail"]
    vid = e.get("id")
    yt = "youtube" in str(e.get("ie_key") or e.get("extractor_key") or "youtube").lower()
    return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg" if vid and yt else None


_LINK = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}/\S+$", re.I)


def as_link(text: str):
    """Regresa el link listo para usar (acepta 'youtu.be/xxx' sin https) o None."""
    t = text.strip()
    if t.lower().startswith(("http://", "https://")):
        return t
    if _LINK.match(t):
        return "https://" + t
    return None


def _runtime_opts():
    """ffmpeg y deno incluidos en la app."""
    o = {"remote_components": ["ejs:github"]}
    ff = ffmpeg_dir()
    if ff:
        o["ffmpeg_location"] = ff
    dn = deno_path()
    if dn:
        o["js_runtimes"] = {"deno": {"path": dn}}
    return o


def search(query: str, n: int = 15):
    """Busca por texto o resuelve un link. Regresa lista de dicts."""
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist",
            "skip_download": True, "logger": _Quiet(), "socket_timeout": 20,
            "ignore_no_formats_error": True, **_runtime_opts()}
    target = as_link(query) or f"ytsearch{n}:{query.strip()}"
    info = _con_reintento(lambda: _extrae(y, opts, target, False), lambda *_: None)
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
        **_runtime_opts(),
    }
    return _run(url, base_opts, progress)


def _is_youtube(url):
    return bool(re.search(r"(?:youtube(?:-nocookie)?\.com|youtu\.be)/", url, re.I))


_RED = ("getaddrinfo", "could not resolve", "failed to resolve", "name resolution", "dns server")


_PIDE_SESION = ("login required", "log in", "logged-in", "logged in", "sign in", "cookies", "registered users",
                "private video", "video is private", "members-only", "join this channel", "http error 401")


def wants_login(err) -> bool:
    """True si el video podria bajar entrando con la cuenta del usuario."""
    low = str(err).lower()
    return "drm protect" not in low and any(k in low for k in _PIDE_SESION)


def _extrae(y, opts, url, download=True):
    """Primero sin cuenta; solo si la pagina la pide, con la sesion que guardo el usuario."""
    try:
        with y.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=download)
    except Exception as e:  # noqa
        cookies = sesion.cookies_for(url) if wants_login(e) else []
        if not cookies:
            raise
    with y.YoutubeDL(opts) as ydl:
        for c in cookies:
            ydl.cookiejar.set_cookie(c)
        return ydl.extract_info(url, download=download)


def _con_reintento(fn, progress, veces=3, pausa=3):
    """Si el internet parpadea al buscar la página, espera tantito y vuelve a intentar."""
    for i in range(veces):
        try:
            return fn()
        except Cancelled:
            raise
        except Exception as e:  # noqa
            if i == veces - 1 or not any(k in str(e).lower() for k in _RED):
                raise
            progress(1, "Parpadeó el internet, reintentando...")
            time.sleep(pausa)


def _run(url, base_opts, progress):
    y = ytdlp()
    # Si YouTube responde 403, se reintenta con otros "clientes" de YouTube
    attempts = [None, ["tv"], ["web_safari"], ["mweb"], ["ios"]] if _is_youtube(url) else [None]
    last = None
    for i, clients in enumerate(attempts):
        opts = dict(base_opts)
        if clients:
            opts["extractor_args"] = {"youtube": {"player_client": clients}}
        try:
            info = _con_reintento(lambda o=opts: _extrae(y, o, url), progress)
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


# ---------------------------------------------------------------- video

VIDEO_QUALITIES = [("max", "Máxima (hasta 4K u 8K)"), ("1080", "1080p"), ("720", "720p"),
                   ("480", "480p"), ("360", "360p")]


def video_quality_name(q):
    return "máxima" if q == "max" else f"{q}p"


# H265 al ultimo: Windows no lo abre sin comprar una extension (TikTok lo usa mucho)
_NO265 = "[vcodec!~=?'^(h265|hev1|hvc1|hevc|bytevc)']"
_VIDEO_FORMAT = f"bv*{_NO265}+ba/b{_NO265}/bv*+ba/b/bv*"


def _video_sort(quality):
    # Primero la resolucion pedida (o la mas cercana) y luego H264 + AAC,
    # que es lo que abre cualquier PC, celular, tele o USB.
    res = "res" if quality == "max" else f"res:{quality}"
    return [res, "vcodec:h264", "acodec:m4a"]


def _final_files(info):
    out = []
    for e in (info or {}).get("entries") or [info or {}]:
        for d in (e or {}).get("requested_downloads") or []:
            if d.get("filepath"):
                out.append(d["filepath"])
    return out


def download_video(url: str, out_dir: Path, quality: str, progress, is_cancelled):
    """Baja el video con su audio, en mp4 siempre que se pueda. Regresa la ruta del archivo."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    partes = set()
    tope = [0]
    avisa = progress

    def progress(pct, txt):
        # algunas páginas van corrigiendo el tamaño: que la barra no se regrese
        tope[0] = max(tope[0], pct)
        avisa(tope[0], txt)

    def hook(d):
        for k in ("tmpfilename", "filename"):
            if d.get(k):
                partes.add(d[k])
        if is_cancelled():
            raise Cancelled()
        inf = d.get("info_dict") or {}
        solo_audio = inf.get("vcodec") == "none"
        que = "audio" if solo_audio else "video"
        if d["status"] == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            got = d.get("downloaded_bytes") or 0
            frac = got / tot if tot else None
            if frac is None and d.get("fragment_count"):
                frac = (d.get("fragment_index") or 0) / d["fragment_count"]
            sp = d.get("speed")
            vel = f" · {sp/1024/1024:.1f} MB/s" if sp else ""
            if frac is None:
                progress(5, f"Bajando {que}: {got/1024/1024:.1f} MB{vel}")
                return
            frac = min(frac, 1)
            peso = f" de {tot/1024/1024:.0f} MB" if tot else ""
            progress(int(90 + 8 * frac) if solo_audio else int(90 * frac),
                     f"Bajando {que} {int(frac*100)}%{peso}{vel}")
        elif d["status"] == "finished":
            progress(98 if solo_audio else 90, "Preparando el archivo...")

    def pp_hook(d):
        if d.get("status") == "started" and d.get("postprocessor") == "Merger":
            progress(99, "Uniendo video y audio...")

    yt = _is_youtube(url)
    # Fuera de YouTube muchos videos se llaman igual: el id evita que se confundan
    directo = re.search(r"\.(?:mp4|webm|mkv|mov|m4v)(?:\?|$)", url, re.I)
    ident = "" if yt or directo else " [%(id).40s]"
    opts = {
        "format": _VIDEO_FORMAT,
        "format_sort": _video_sort(quality),
        "merge_output_format": "mp4/mkv",
        "outtmpl": str(out_dir / f"%(title).120B{ident}%(height& {{}}p|)s.%(ext)s"),
        "windowsfilenames": True,
        "noplaylist": ("list=" not in url) or ("watch?v=" in url),
        "postprocessors": [
            {"key": "FFmpegVideoRemuxer", "preferedformat": "mov>mp4/flv>mp4/ts>mp4/m4v>mp4"},
            {"key": "FFmpegMetadata", "add_metadata": True},
        ],
        "quiet": True, "no_warnings": True, "noprogress": True, "logger": _Quiet(),
        "progress_hooks": [hook], "postprocessor_hooks": [pp_hook],
        "retries": 5, "fragment_retries": 5, "socket_timeout": 30,
        "concurrent_fragment_downloads": 4,
        "overwrites": False,
        **_runtime_opts(),
    }
    try:
        info = _run(url, opts, avisa)
    except Cancelled:
        _borra_partes(partes)
        raise
    files = _final_files(info)
    if not files or not Path(files[0]).exists():
        raise RuntimeError("La página no entregó ningún archivo de video")
    return files[0]


def _borra_partes(partes):
    """Un video cancelado puede dejar cientos de MB a medias."""
    for p in partes:
        p = Path(p)
        for x in [p, p.with_name(p.name + ".part"), p.with_name(p.name + ".ytdl"),
                  *p.parent.glob(_glob_escape(p.name) + "-Frag*")]:
            try:
                x.unlink()
            except Exception:
                pass


def _glob_escape(s):
    import glob
    return glob.escape(s)


_ERRORES = [
    (("drm protect",), "Este video trae candado anticopia (DRM), como Netflix o Disney. No se puede bajar."),
    (("private video", "this video is private"), "Es un video privado: solo baja si tu cuenta tiene permiso de verlo."),
    (("sign in to confirm your age", "age-restricted", "age restricted"), "La página pide iniciar sesión para confirmar la edad."),
    (("ip address is blocked",), "Esa página no deja bajar este video desde tu conexión."),
    (("not a bot",), "YouTube desconfió de tu conexión. Espera un rato e intenta otra vez."),
    (("login required", "log in", "logged-in", "logged in", "sign in", "cookies", "registered users", "http error 401"), "Esa página pide cuenta para verlo, o ya lo borraron."),
    (("members-only", "join this channel"), "Es solo para miembros del canal."),
    (("available in your country", "geo restrict", "geo-restrict", "from your location"), "No está disponible en México."),
    (("unsupported url",), "No encontré un video en ese link."),
    (("no space left", "errno 28"), "Se llenó el disco. Libera espacio e intenta otra vez."),
    (("getaddrinfo", "resolve", "timed out", "timeout", "unable to connect", "connection"), "Falló el internet. Intenta otra vez."),
    (("403", "forbidden"), "La página bloqueó la descarga. Prueba ⚙ → Actualizar motor de descargas."),
    (("unavailable", "404", "removed"), "El video ya no está disponible."),
]


def explain(err) -> str:
    """Error del motor en español claro."""
    txt = str(err).replace("ERROR: ", "")
    low = txt.lower()
    for claves, msg in _ERRORES:
        if any(c in low for c in claves):
            return msg
    return txt[:180]
