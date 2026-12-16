"""Detectar USB y copiar musica con nombres compatibles con estereos."""
import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path


def list_drives():
    """Regresa [(ruta, etiqueta)] de memorias USB / discos extraibles."""
    out = []
    if sys.platform.startswith("win"):
        import ctypes
        k = ctypes.windll.kernel32
        bitmask = k.GetLogicalDrives()
        for i in range(26):
            if bitmask & (1 << i):
                root = f"{chr(65 + i)}:\\"
                try:
                    if k.GetDriveTypeW(root) == 2:  # DRIVE_REMOVABLE
                        label = ctypes.create_unicode_buffer(261)
                        k.GetVolumeInformationW(root, label, 261, None, None, None, None, 0)
                        free = shutil.disk_usage(root).free / 1024 ** 3
                        out.append((root, f"{root}  {label.value or 'USB'}  ({free:.1f} GB libres)"))
                except Exception:
                    pass
    else:
        for base in ("/media", "/run/media", "/Volumes"):
            b = Path(base)
            if b.exists():
                for p in b.glob("*/*") if base != "/Volumes" else b.glob("*"):
                    if p.is_dir():
                        out.append((str(p), str(p)))
    return out


def clean_name(name: str, simple: bool = True) -> str:
    stem, ext = os.path.splitext(name)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", stem)
    if simple:
        stem = unicodedata.normalize("NFKD", stem)
        stem = "".join(c for c in stem if not unicodedata.combining(c))
        stem = stem.encode("ascii", "ignore").decode()
        stem = re.sub(r"\((?:official|oficial|video|audio|lyrics|letra)[^)]*\)", "", stem, flags=re.I)
    stem = re.sub(r"\s+", " ", stem).strip(" .-_")
    return (stem[:90] or "cancion") + ext.lower()


def copy_files(files, dest_root, simple, progress, is_cancelled):
    """files: [(Path, subcarpeta)] -> copia a dest_root/Titan Musical/subcarpeta.
    progress(i, total, texto). Regresa (copiadas, saltadas)."""
    base = Path(dest_root) / "Titan Musical"
    total = len(files)
    done = skipped = 0
    for i, (src, sub) in enumerate(files, 1):
        if is_cancelled():
            break
        folder = base / clean_name(sub, False) if sub else base
        folder.mkdir(parents=True, exist_ok=True)
        dst = folder / clean_name(src.name, simple)
        progress(i - 1, total, f"{i}/{total} · {dst.name}")
        if dst.exists() and dst.stat().st_size == src.stat().st_size:
            skipped += 1
            continue
        shutil.copyfile(src, dst)
        done += 1
    progress(total, total, "Listo")
    return done, skipped
