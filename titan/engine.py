"""Motor de descargas: yt-dlp + ffmpeg. El motor se puede actualizar solo."""
import importlib
import importlib.machinery
import json
import os
import re
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import sesion
from .config import APPDATA, base_dir, log_error

ENGINE_DIR = APPDATA / "engine"
ENGINE_FILE = ENGINE_DIR / "yt-dlp"
ENGINE_NEW = ENGINE_DIR / "yt-dlp.new"     # recien bajado: se estrena al abrir la app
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
        if name in ("yt_dlp", "yt_dlp_ejs"):   # el motor nuevo trae su propio descifrador
            return importlib.machinery.PathFinder.find_spec(name, [str(ENGINE_FILE)])
        if name.startswith(("yt_dlp.", "yt_dlp_ejs.")) and path:
            return importlib.machinery.PathFinder.find_spec(name, path)
        return None


_yt = None


def ytdlp():
    global _yt
    if _yt is not None:
        return _yt
    if ENGINE_NEW.exists():
        # se cambia aqui y no al bajarlo: el motor va leyendo su archivo mientras trabaja
        try:
            os.replace(ENGINE_NEW, ENGINE_FILE)
        except OSError as e:
            log_error(f"No pude estrenar el motor: {e}")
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
            for m in [m for m in sys.modules if m.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")]:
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


def _zip_ok(path) -> bool:
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            return "yt_dlp/version.py" in z.namelist() and z.testzip() is None
    except Exception:  # noqa
        return False


_updating = threading.Lock()


def auto_update(failed=False, wait=6 * 3600):
    """Cada 3 dias baja callado el motor mas nuevo, para que siga jalando cuando YouTube cambia algo.
    failed = algo acaba de fallar: se revisa ya (a lo mas cada 6 horas). True si bajo uno nuevo."""
    with _updating:
        return _auto_update(wait if failed else 3 * 86400)


def _auto_update(wait):
    mark = ENGINE_DIR / "revisado"
    try:
        if time.time() - mark.stat().st_mtime < wait:
            return False
    except OSError:
        pass
    req = urllib.request.Request("https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest", headers={"User-Agent": "TitanMusical"})
    with urllib.request.urlopen(req, timeout=20) as r:
        tag = json.loads(r.read().decode("utf-8")).get("tag_name", "")

    def num(v):
        return [int(x) for x in re.findall(r"\d+", v)]
    new = num(tag) > num(engine_version()) and not ENGINE_NEW.exists()
    if new:
        update_engine()
    ENGINE_DIR.mkdir(parents=True, exist_ok=True)
    mark.touch()
    return new


def sound_of(url: str, video: bool):
    """La liga del sonido de lo que esta tocando (para bajarle la voz)."""
    if video and url in _calidades:
        return _calidades[url][1]["url"]
    hit = _ligas.get(("video", url) if video else url)
    return hit[0] if hit else None


def by_name(title: str) -> str:
    """El link de una cancion que solo trae su nombre."""
    r = section(re.sub(r"[^\w ]+", " ", title), 1, 1)
    if not r:
        raise RuntimeError("No encontre esa cancion")
    return r[0]["url"]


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
    if tmp.stat().st_size < 500_000 or not _zip_ok(tmp):
        tmp.unlink()
        raise RuntimeError("La descarga del motor vino incompleta")
    os.replace(tmp, ENGINE_NEW)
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


# con esto YouTube dice tambien cuando salio cada video de una lista
_DATES = {"extractor_args": {"youtubetab": {"approximate_date": [""]}}}


on_info = None      # channels.py lo usa: al abrir un video a veces viene su fecha y su canal


def _tell(url, info):
    try:
        if on_info and info:
            on_info(url, info)
    except Exception as e:  # noqa
        log_error(f"Fecha: {e}")


def _more(e):
    """La fecha y el canal, si vienen."""
    return {"date": e.get("timestamp") or 0, "channel_id": e.get("channel_id")}


def channel_id(url):
    """El id del canal a partir de su direccion."""
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True,
            "logger": _Quiet(), "socket_timeout": 20, "playlist_items": "1:1"}
    cid = _extrae(y, opts, url.rstrip("/") + "/videos", False).get("channel_id")
    if not re.fullmatch(r"UC[\w-]{22}", cid or ""):
        raise RuntimeError("No se supo de que canal es")
    return cid


def channel_videos(cid, name, first, last):
    """Los videos de un canal, del mas nuevo al mas viejo."""
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True,
            "logger": _Quiet(), "socket_timeout": 20, "playlist_items": f"{first}:{last}", **_DATES}
    info = _extrae(y, opts, f"https://www.youtube.com/channel/{cid}/videos", False)
    return [{"title": e.get("title") or "Sin titulo", "channel": name, "duration": e["duration"],
             "url": f"https://www.youtube.com/watch?v={e['id']}", "thumb": _thumb_for(e), "date": e.get("timestamp") or 0, "channel_id": cid}
            for e in info.get("entries") or [] if e and e.get("duration") and len(e.get("id") or "") == 11]


def search(query: str, n: int = 15):
    """Busca por texto o resuelve un link. Regresa lista de dicts."""
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist",
            "skip_download": True, "logger": _Quiet(), "socket_timeout": 20,
            "ignore_no_formats_error": True, **_DATES, **_runtime_opts()}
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
            **_more(e),
        })
    return out


REST = 15 * 60
_rest_until = 0


def wants_rest(msg):
    """YouTube pidio "confirma que no eres robot". Por un rato no se le pide nada por adelantado,
    solo lo que tu toques: entre menos se le insiste, mas pronto se le pasa."""
    global _rest_until
    low = str(msg).lower()
    if "not a bot" in low or "needs to be reloaded" in low:
        _rest_until = time.time() + REST
        return True
    return False


def resting():
    return time.time() < _rest_until


_ligas = {}   # link de la cancion -> (audio directo, hora en que caduca)


def stream_url(url: str, fresh=False) -> str:
    """Audio directo para oirlo sin bajarlo. La liga se reutiliza mientras no caduque."""
    hit = _ligas.get(url)
    if hit and not fresh and hit[1] > time.time():
        return hit[0]
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
            "logger": _Quiet(), "socket_timeout": 20,
            "format": "bestaudio[ext=m4a][protocol=https]/bestaudio[protocol=https]/best[protocol=https]/bestaudio/best",
            **_runtime_opts()}
    info = None
    if _is_youtube(url) and not fresh:
        # forma rapida (no descifra nada); si YouTube la rechaza se va por la normal
        rapido = {"youtube": {"player_client": ["visionos"], "player_skip": ["js"],
                              "skip": ["hls", "dash", "translated_subs"]}}
        try:
            info = _extrae(y, {**opts, "extractor_args": rapido}, url, False)
        except Exception as e:  # noqa
            log_error(f"Oir rapido no pudo, voy por el normal: {e}")
    if not info:
        info = _con_reintento(lambda: _extrae(y, opts, url, False), lambda *_: None)
    if info and info.get("entries"):
        info = next((e for e in info["entries"] if e), None)
    liga = (info or {}).get("url")
    if not liga:
        raise RuntimeError("La pagina no dio el audio")
    m = re.search(r"[?&]expire=(\d+)", liga)
    _ligas[url] = (liga, int(m.group(1)) - 300 if m else time.time() + 1800)
    return liga


_listas = {}      # numero -> lista de una sola calidad, para el reproductor
_servidor = None


def _servir(texto: str) -> str:
    """El reproductor abre la lista desde esta misma PC (127.0.0.1); nadie de afuera la ve."""
    global _servidor
    import http.server
    import secrets
    import threading
    if _servidor is None:
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                t = _listas.get(self.path)
                self.send_response(200 if t else 404)
                b = (t or "").encode()
                self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass
        _servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=_servidor.serve_forever, daemon=True).start()
    ruta = f"/{secrets.token_urlsafe(12)}.m3u8"
    while len(_listas) > 30:
        _listas.pop(next(iter(_listas)))
    _listas[ruta] = texto
    return f"http://127.0.0.1:{_servidor.server_port}{ruta}"


_calidades = {}   # link del video -> ({720: imagen, 1080: imagen...}, sonido, hora en que caduca)


def _nombre_calidad(f) -> int:
    """Como la llama YouTube: un video de cine de 1920x804 tambien es 1080p."""
    a, b = sorted((f["height"], f.get("width") or f["height"]))
    alto = max(a, round(b * 9 / 16))
    return min((144, 240, 360, 480, 720, 1080, 1440, 2160), key=lambda n: abs(n - alto))


def _guarda_calidades(url, info) -> bool:
    """Imagen y sonido vienen por separado, una imagen por cada calidad."""
    hls = [f for f in info.get("formats") or [] if "m3u8" in (f.get("protocol") or "") and f.get("url")]
    imagen = {_nombre_calidad(f): f for f in hls
              if str(f.get("vcodec")).startswith("avc1") and f.get("acodec") == "none" and f.get("height")}
    sonido = [f for f in hls if f.get("vcodec") in (None, "none") and f.get("acodec") != "none"]
    if not imagen or not sonido:
        return False
    _calidades[url] = (imagen, sonido[-1], time.time() + 3 * 3600)
    return True


def video_qualities(url: str):
    """Calidades que trae ese video, de mayor a menor. Vacio si todavia no se sabe."""
    return sorted(_calidades[url][0], reverse=True) if url in _calidades else []


def _lista_video(url, alto) -> str:
    """El reproductor quiere una lista con una sola calidad y su sonido."""
    imagen, a, _ = _calidades[url]
    v = imagen[max([n for n in imagen if n <= alto] or [min(imagen)])]
    return _servir('#EXTM3U\n#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="a",DEFAULT=YES,AUTOSELECT=YES,URI="%s"\n'
                   '#EXT-X-STREAM-INF:BANDWIDTH=%d,CODECS="%s,mp4a.40.2",AUDIO="a"\n%s\n'
                   % (a["url"], int((v.get("tbr") or 1500) * 1000), v["vcodec"], v["url"]))


_candados = {}


def video_url(url: str, fresh=False, alto=720) -> str:
    """Video con sonido para verlo sin bajarlo."""
    # si ya se esta preparando ese mismo video se espera a que quede, en vez de pedirlo dos veces
    with _candados.setdefault(url, threading.Lock()):
        return _video_url(url, fresh, alto)


def _video_url(url, fresh, alto):
    if not fresh and url in _calidades and _calidades[url][2] > time.time():
        return _lista_video(url, alto)
    clave = ("video", url)
    hit = _ligas.get(clave)
    if hit and not fresh and hit[1] > time.time():
        return hit[0]
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
            "logger": _Quiet(), "socket_timeout": 20, "ignore_no_formats_error": False, **_runtime_opts()}
    liga = None
    if _is_youtube(url):
        rapido = {"youtube": {"player_client": ["visionos"], "player_skip": ["js"], "skip": ["dash", "translated_subs"]}}
        for extra in ({"extractor_args": rapido}, {}):
            try:
                info = _extrae(y, {**opts, **extra}, url, False)
                _tell(url, info)
                if _guarda_calidades(url, info):
                    return _lista_video(url, alto)
            except Exception as e:  # noqa
                log_error(f"Ver sin bajar: {e}")
                if not extra:
                    raise
    if not liga:
        # otras paginas (o si YouTube no dio la lista): un archivo que ya trae imagen y sonido
        info = _con_reintento(lambda: _extrae(y, {**opts, "format": "best[height<=720][vcodec!=none][acodec!=none]/best[vcodec!=none][acodec!=none]"},
                                              url, False), lambda *_: None)
        if info and info.get("entries"):
            info = next((e for e in info["entries"] if e), None)
        liga = (info or {}).get("url")
    if not liga:
        raise RuntimeError("La pagina no dio el video")
    _ligas[clave] = (liga, time.time() + 3 * 3600)
    return liga


def similar(url: str, n: int = 25):
    """Musica parecida (la "radio" de YouTube), para que siga sola. Vacio si no es de YouTube."""
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url)
    if not m or not _is_youtube(url):
        return []
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True,
            "logger": _Quiet(), "socket_timeout": 20, "playlist_items": f"2:{n + 1}", **_DATES}
    info = _extrae(y, opts, f"https://www.youtube.com/watch?v={m.group(1)}&list=RD{m.group(1)}", False)
    return [{"title": e.get("title") or "Sin titulo", "channel": e.get("channel") or "", "duration": e["duration"],
             "url": f"https://www.youtube.com/watch?v={e['id']}", "thumb": _thumb_for(e), **_more(e)}
            for e in info.get("entries") or [] if e and e.get("duration") and e["duration"] <= 900]


def section(query: str, first: int, last: int):
    """Resultados del first al last de una busqueda, para el Inicio. Sin transmisiones en vivo."""
    y = ytdlp()
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True,
            "logger": _Quiet(), "socket_timeout": 20, "playlist_items": f"{first}:{last}", **_DATES}
    info = _extrae(y, opts, f"ytsearch{last}:{query}", False)
    return [{"title": e.get("title") or "Sin titulo", "channel": e.get("channel") or e.get("uploader") or "",
             "duration": e["duration"], "url": f"https://www.youtube.com/watch?v={e['id']}", "thumb": _thumb_for(e), **_more(e)}
            for e in info.get("entries") or [] if e and e.get("duration") and len(e.get("id") or "") == 11]


class MoreResults:
    """La misma busqueda, de donde se quedo: cada tanda pide nada mas la pagina que sigue."""

    def __init__(self, query, seen):
        self.query = query
        self.seen = set(seen)     # links que ya se ven
        self.it = None
        self.ended = False

    def next(self, n=20):
        y = ytdlp()
        out = []
        try:
            if self.it is None:
                opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "skip_download": True,
                        "logger": _Quiet(), "socket_timeout": 20, **_DATES}
                info = y.YoutubeDL(opts).extract_info(f"ytsearch1000:{self.query}", download=False, process=False)
                self.it = iter(info.get("entries") or [])
            while len(out) < n:
                e = next(self.it, None)
                if e is None:
                    self.ended = True
                    break
                url = f"https://www.youtube.com/watch?v={e.get('id')}"
                if len(e.get("id") or "") != 11 or url in self.seen:
                    continue
                self.seen.add(url)
                out.append({"title": e.get("title") or "Sin titulo", "channel": e.get("channel") or e.get("uploader") or "",
                            "duration": e.get("duration"), "url": url, "thumb": _thumb_for(e), **_more(e)})
        except Exception:  # noqa
            self.it = None        # se corto: a la otra empieza de nuevo y se salta lo ya visto
            if not out:
                raise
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
