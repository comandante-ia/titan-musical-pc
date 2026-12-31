"""Los videos que guardas para despues, sin bajarlos. Viven solo en esta compu."""
import json

from .config import APPDATA, log_error
from .history import video_id

FILE = APPDATA / "guardados.json"
MAX = 500
KEEP = ("title", "channel", "duration", "url", "thumb", "date", "channel_id", "views", "photo")


class Saved:
    def __init__(self):
        self.items = {}      # id -> video; el mas reciente al final
        try:
            for r in json.loads(FILE.read_text(encoding="utf-8")):
                if isinstance(r, dict) and r.get("title") and video_id(r.get("url")):
                    self.items[video_id(r["url"])] = r
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa
            log_error(f"Guardados: {e}")

    def has(self, url):
        return video_id(url) in self.items

    def rows(self):
        return [dict(r) for r in reversed(self.items.values())]

    def set(self, r, on):
        vid = video_id(r["url"])
        if not vid:
            return
        self.items.pop(vid, None)
        if on:
            self.items[vid] = {k: r[k] for k in KEEP if r.get(k)}
            while len(self.items) > MAX:
                self.items.pop(next(iter(self.items)))
        try:
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(self.items.values()), ensure_ascii=False), encoding="utf-8")
            tmp.replace(FILE)
        except OSError as e:
            log_error(f"Guardados: {e}")
