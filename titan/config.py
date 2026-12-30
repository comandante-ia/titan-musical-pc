import json
import os
import sys
from pathlib import Path

VERSION = "1.5.0"
# Repo de GitHub donde se publican las versiones (el instalador se sube aqui)
GITHUB_REPO = "comandante-ia/titan-musical-pc"
APP_NAME = "TITAN MUSICAL"

AUDIO_EXTS = {".mp3", ".m4a", ".flac", ".ogg", ".opus", ".wav", ".wma", ".aac"}


def base_dir() -> Path:
    """Carpeta donde viven los recursos (assets, ffmpeg)."""
    if getattr(sys, "_MEIPASS", None):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


APPDATA = Path(os.environ.get("APPDATA") or (Path.home() / ".config")) / "TitanMusical"
APPDATA.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = APPDATA / "settings.json"
ERROR_FILE = APPDATA / "last_error.txt"


class Settings:
    defaults = {
        "music_dir": str(Path.home() / "Music" / "Titan Musical"),
        "quality": "320",
        "video_dir": str(Path.home() / "Videos" / "Titan Musical"),
        "video_quality": "1080",
        "volume": 80,
        "watch_quality": 720,
        "sort": "recent",
    }

    def __init__(self):
        self.data = dict(self.defaults)
        try:
            self.data.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
        Path(self.data["music_dir"]).mkdir(parents=True, exist_ok=True)

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v
        self.save()

    def save(self):
        try:
            SETTINGS_FILE.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass


def log_error(text: str):
    import time
    try:
        with open(ERROR_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} · v{VERSION} =====\n{text}\n")
        # evita que crezca sin fin
        if ERROR_FILE.stat().st_size > 200_000:
            data = ERROR_FILE.read_text(encoding="utf-8")[-100_000:]
            ERROR_FILE.write_text(data, encoding="utf-8")
    except Exception:
        pass
