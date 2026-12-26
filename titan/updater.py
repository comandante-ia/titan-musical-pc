"""Auto-actualizacion de la app desde las Releases de GitHub."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

from .config import GITHUB_REPO, VERSION

ASSET_NAME = "TitanMusical-Setup.exe"


def _ver(v: str):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4]) or (0,)


def check():
    """Regresa (version_nueva, url_instalador) si hay algo mas nuevo, si no None."""
    url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    req = urllib.request.Request(url, headers={"User-Agent": "TitanMusical", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read().decode("utf-8"))
    tag = data.get("tag_name", "")
    if _ver(tag) <= _ver(VERSION):
        return None
    for a in data.get("assets", []):
        if a.get("name") == ASSET_NAME:
            return tag.lstrip("v"), a["browser_download_url"]
    return None


def download(url: str, progress):
    path = os.path.join(tempfile.gettempdir(), ASSET_NAME)
    req = urllib.request.Request(url, headers={"User-Agent": "TitanMusical"})
    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = r.read(1 << 17)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if total:
                progress(int(got * 100 / total))
    return path


def run_installer(path: str):
    """Instala encima en silencio y vuelve a abrir la app."""
    flags = 0x00000008 if sys.platform.startswith("win") else 0  # DETACHED_PROCESS
    # El antivirus suele tener ocupado el instalador recien bajado (WinError 32)
    for i in range(30):
        try:
            subprocess.Popen([path, "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                             creationflags=flags, close_fds=True)
            return
        except PermissionError:
            if i == 29:
                raise
            time.sleep(1)
