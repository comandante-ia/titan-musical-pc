"""Sesiones del usuario para videos que piden cuenta.

El usuario entra en la página real, dentro de una ventana de la app. Aquí solo se
guardan las cookies de esa página, cifradas por Windows (solo las abre este usuario
en esta PC). La contraseña nunca pasa por la app.
"""
import json
import sys
import time
from http.cookiejar import Cookie
from urllib.parse import urlparse

from .config import APPDATA, log_error

FILE = APPDATA / "sesion.bin"

LOGINS = [("Facebook", "https://www.facebook.com/login"),
          ("Instagram", "https://www.instagram.com/accounts/login/"),
          ("TikTok", "https://www.tiktok.com/login"),
          ("X (Twitter)", "https://x.com/i/flow/login"),
          ("Vimeo", "https://vimeo.com/log_in")]

# Cookie que solo existe cuando ya entraste (las demas las ponen a cualquier visitante)
_CLAVE = {"facebook.com": "c_user", "instagram.com": "sessionid", "tiktok.com": "sessionid", "x.com": "auth_token"}

_ALIAS = {"fb.watch": "facebook.com", "fb.com": "facebook.com", "twitter.com": "x.com",
          "youtu.be": "youtube.com", "instagr.am": "instagram.com"}


def base_domain(host: str) -> str:
    host = (host or "").lower().strip(".")
    if host.replace(".", "").isdigit():
        return host
    p = host.split(".")
    n = 3 if len(p) > 2 and len(p[-1]) == 2 and p[-2] in ("com", "co", "org", "net", "gob", "edu") else 2
    b = ".".join(p[-n:])
    return _ALIAS.get(b, b)


def is_logged(dominio: str, cookies: list) -> bool:
    clave = _CLAVE.get(dominio)
    return any(c["name"] == clave for c in cookies) if clave else bool(cookies)


def login_url(url: str) -> str:
    b = base_domain(urlparse(url).hostname)
    for _, u in LOGINS:
        if base_domain(urlparse(u).hostname) == b:
            return u
    if b == "youtube.com":
        return "https://www.youtube.com/"
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}/"


def _dpapi(data: bytes, proteger: bool) -> bytes:
    if not sys.platform.startswith("win"):
        raise RuntimeError("Solo disponible en Windows")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    ent, sal = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    c = ctypes.windll.crypt32
    fn = c.CryptProtectData if proteger else c.CryptUnprotectData
    if not fn(ctypes.byref(ent), None, None, None, None, 1, ctypes.byref(sal)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(sal.p, sal.n)
    finally:
        k = ctypes.windll.kernel32
        k.LocalFree.argtypes = [ctypes.c_void_p]
        k.LocalFree(ctypes.cast(sal.p, ctypes.c_void_p))


def load() -> list:
    try:
        ahora = time.time()
        lst = json.loads(_dpapi(FILE.read_bytes(), False).decode("utf-8"))
        return [c for c in lst if not c.get("expires") or c["expires"] > ahora]
    except FileNotFoundError:
        return []
    except Exception as e:  # noqa
        log_error(f"No pude leer las sesiones: {e}")
        return []


def save(nuevas: list, dominio: str):
    """Reemplaza la sesion de ese dominio y conserva las demas."""
    otras = [c for c in load() if base_domain(c["domain"]) != dominio]
    FILE.write_bytes(_dpapi(json.dumps(otras + nuevas).encode("utf-8"), True))


def clear():
    FILE.unlink(missing_ok=True)


def domains() -> list:
    return sorted({base_domain(c["domain"]) for c in load()})


def cookies_for(url: str) -> list:
    """Cookies (http.cookiejar) de la pagina de ese link; vacio si no hay sesion."""
    b = base_domain(urlparse(url).hostname)
    out = []
    for c in load():
        if base_domain(c["domain"]) != b:
            continue
        punto = c["domain"].startswith(".")
        out.append(Cookie(0, c["name"], c["value"], None, False, c["domain"], punto, punto,
                          c.get("path") or "/", True, bool(c.get("secure")), c.get("expires"),
                          not c.get("expires"), None, None, {}))
    return out
