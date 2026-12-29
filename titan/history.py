"""Lo que oyes y ves, y en que segundo te quedaste. Vive solo en esta compu."""
import json
import re

from .config import APPDATA, log_error

FILE = APPDATA / "historial.json"
MAX = 200


def video_id(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url or "")
    return m.group(1) if m else None


class History:
    def __init__(self):
        self.items = {}   # id -> datos; el mas reciente al final
        try:
            for x in json.loads(FILE.read_text(encoding="utf-8")):
                if isinstance(x, dict) and re.fullmatch(r"[A-Za-z0-9_-]{11}", str(x.get("id"))):
                    self.items[x["id"]] = {"id": x["id"], "t": str(x.get("t") or "Sin titulo"), "c": str(x.get("c") or ""),
                                           "p": int(x.get("p") or 0), "d": int(x.get("d") or 0), "v": bool(x.get("v"))}
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa
            log_error(f"Historial: {e}")

    def save(self):
        try:
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(self.items.values()), ensure_ascii=False), encoding="utf-8")
            tmp.replace(FILE)
        except OSError as e:
            log_error(f"Historial: {e}")

    def note(self, url, title, channel, pos, dur, video):
        vid = video_id(url)
        if not vid:
            return
        old = self.items.pop(vid, {})
        self.items[vid] = {"id": vid, "t": title, "c": channel or old.get("c", ""), "p": max(0, int(pos)),
                           "d": int(dur) if dur > 0 else old.get("d", 0), "v": bool(video)}
        while len(self.items) > MAX:
            self.items.pop(next(iter(self.items)))
        self.save()

    def rows(self):
        """Como los resultados de una busqueda, el mas reciente primero."""
        return [{"title": x["t"], "channel": x["c"], "duration": x["d"] // 1000,
                 "url": f"https://www.youtube.com/watch?v={x['id']}", "thumb": f"https://i.ytimg.com/vi/{x['id']}/mqdefault.jpg"}
                for x in reversed(self.items.values())]

    def progress(self, url):
        """La rayita roja: de 0 a 1. 0 = no lo has visto."""
        x = self.items.get(video_id(url))
        return min(1.0, max(0.015, x["p"] / x["d"])) if x and x["d"] > 0 else 0

    def resume_at(self, url, only_long):
        """En que milisegundo te quedaste. 0 = desde el principio (apenas empezaba o ya lo acabaste)."""
        x = self.items.get(video_id(url))
        if not x or x["p"] < 10_000 or x["d"] <= 0 or x["p"] > x["d"] * .95:
            return 0
        return 0 if only_long and x["d"] < 8 * 60_000 else x["p"]

    def remove(self, url):
        if self.items.pop(video_id(url), None):
            self.save()

    def clear(self):
        self.items.clear()
        self.save()
