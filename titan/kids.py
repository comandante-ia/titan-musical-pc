"""Modo ninos: solo videos infantiles, y para salir se pide un PIN."""
import hashlib
import json
import math
import re
import secrets
import time
import unicodedata

from .config import APPDATA, log_error

FILE = APPDATA / "ninos.json"
SECTIONS = [
    ("🧸 Canciones", "canciones infantiles para niños"),
    ("🐮 La granja", "canciones de la granja infantiles"),
    ("📖 Cuentos", "cuentos infantiles para niños pequeños"),
    ("🔤 Aprender", "aprender numeros colores letras para niños"),
    ("🕺 A bailar", "canciones infantiles para bailar niños"),
    ("🌙 A dormir", "canciones de cuna para dormir bebes"),
]
# YouTube revuelve cosas que parecen de ninos y no lo son
_FEO = re.compile(r"terror|miedo|horror|creepy|sangr|muert|asesin|matar|zombi|parodia|broma|\+ ?18|solo adultos|para adultos|sexy"
                  r"|momo|huggy|poppy playtime|skibidi|fnaf|freddy|granny|\bgore\b|borrach|cerveza|narco|corrido|perreo|reggaeton"
                  r"|embaraz|pistola|\bexe\b")


def fit(r):
    t = unicodedata.normalize("NFD", f"{r['title']} {r.get('channel') or ''}".lower())
    return not _FEO.search("".join(c for c in t if unicodedata.category(c) != "Mn"))


class Kids:
    def __init__(self):
        self.d = {}
        try:
            d = json.loads(FILE.read_text(encoding="utf-8"))
            self.d = d if isinstance(d, dict) else {}
        except FileNotFoundError:
            pass
        except Exception as e:  # noqa
            log_error(f"Modo ninos: {e}")

    def _save(self):
        try:
            tmp = FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d), encoding="utf-8")
            tmp.replace(FILE)
        except OSError as e:
            log_error(f"Modo ninos: {e}")

    @property
    def on(self):
        return bool(self.d.get("activo"))

    def turn(self, on):
        self.d["activo"] = bool(on)
        self._save()   # de una vez: que cerrar la app no lo quite

    @property
    def has_pin(self):
        return bool(self.d.get("pin"))

    @staticmethod
    def _mix(salt, pin):
        return hashlib.sha256((salt + pin).encode()).hexdigest()

    def set_pin(self, pin):
        salt = secrets.token_hex(8)
        self.d.update(sal=salt, pin=self._mix(salt, pin), fallos=0)
        self._save()

    def wait(self):
        """Segundos que hay que esperar por fallar muchas veces (0 = ya puede)."""
        if self.d.get("fallos", 0) < 5:
            return 0
        return max(0, math.ceil(60 - abs(time.time() - self.d.get("ultimo", 0))))

    def opens(self, pin):
        if self.wait() > 0:
            return False
        ok = secrets.compare_digest(self._mix(self.d.get("sal", ""), pin), self.d.get("pin", ""))
        self.d.update(fallos=0 if ok else self.d.get("fallos", 0) + 1, ultimo=time.time())
        self._save()
        return ok
