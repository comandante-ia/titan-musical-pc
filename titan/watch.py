"""El chismoso: TitanMusical.exe --chismoso

Una vez al dia prueba buscar, oir, ver y bajar, sin abrir la ventana ni tocar tu musica.
Si algo falla baja el motor corregido (si ya salio) y vuelve a probar. Solo avisa si algo anda mal.
"""
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from . import engine
from .config import APPDATA, base_dir, log_error

LOG = APPDATA / "chismoso.json"
SONG = "cielito lindo mariachi"


def _get(url, n=65536):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Range": f"bytes=0-{n - 1}"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read(n)


def _download(url):
    with tempfile.TemporaryDirectory() as d:
        engine.download(url, Path(d), "128", lambda *_: None, lambda: False)
        if not any(p.stat().st_size > 100_000 for p in Path(d).glob("*.mp3")):
            raise RuntimeError("no quedo el mp3")


def _video(url):
    m3u8 = _get(engine.video_url(url, True, 360)).decode("utf-8", "ignore")
    links = [x for x in m3u8.splitlines() if x.startswith("http")]
    if not links or not _get(links[-1]):
        raise RuntimeError("el video no contesto")


def check():
    """{prueba: "" si jalo, o por que no}"""
    out, songs = {}, []

    def one(name, fn):
        try:
            fn()
            out[name] = ""
        except Exception as e:  # noqa
            out[name] = str(e)[:300] or type(e).__name__

    def search():
        songs.extend(x for x in engine.section(SONG, 1, 8) if 60 < x["duration"] < 420)
        if not songs:
            raise RuntimeError("no salio nada")
    one("buscar", search)
    # una fija, por si lo que fallo fue la busqueda
    url = songs[0]["url"] if songs else "https://www.youtube.com/watch?v=0dkHZYeIGIk"
    one("oir", lambda: _get(engine.stream_url(url, True)) or 1 / 0)
    one("ver", lambda: _video(url))
    one("bajar", lambda: _download(url))
    return out


def online():
    try:
        urllib.request.urlopen("https://www.youtube.com/generate_204", timeout=15).close()
        return True
    except Exception:  # noqa
        return False


def notify(title, text):
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon
    app = QApplication.instance() or QApplication(sys.argv[:1])
    t = QSystemTrayIcon(QIcon(str(base_dir() / "assets" / "icon.ico")))
    t.show()
    t.showMessage(title, text, t.icon(), 15000)
    QTimer.singleShot(16000, app.quit)
    app.exec()


def main(again=False):
    if not online():
        return 0      # sin internet no se puede saber nada
    r = check()
    bad = [k for k, v in r.items() if v]
    if bad and not online():
        return 0
    if bad and not again:
        try:
            new = engine.auto_update(True, 0)
        except Exception as e:  # noqa
            log_error(f"Chismoso: {e}")
            new = False
        if new:           # el motor nuevo se estrena en otro arranque
            cmd = [sys.executable] + ([] if getattr(sys, "frozen", False) else [sys.argv[0]])
            return subprocess.run(cmd + ["--chismoso", "otra"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
    try:
        log = json.loads(LOG.read_text(encoding="utf-8"))
    except Exception:  # noqa
        log = []
    log = (log + [{"cuando": time.strftime("%Y-%m-%d %H:%M"), "motor": engine.engine_version(), "motor_nuevo": again, "pruebas": r}])[-60:]
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    if bad:
        notify("Titan Musical: algo no jaló", "Falló " + ", ".join(bad) + ". Todavía no hay motor que lo arregle; "
               "mañana vuelvo a revisar. Lo que ya bajaste suena normal.")
    elif again:
        notify("Titan Musical: ya quedó", "YouTube cambió algo, bajé el motor nuevo y ya jala todo.")
    return len(bad)
