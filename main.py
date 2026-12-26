import sys
import threading
import traceback

from titan.config import log_error


def _hook(t, v, tb):
    log_error("".join(traceback.format_exception(t, v, tb)))


sys.excepthook = _hook
threading.excepthook = lambda a: _hook(a.exc_type, a.exc_value, a.exc_traceback)


def probar_video(url, carpeta):
    """TitanMusical.exe --probar-video LINK CARPETA: baja sin abrir la ventana y deja resultado.txt"""
    from pathlib import Path
    from titan import engine
    try:
        r = "OK " + engine.download_video(url, Path(carpeta), "720", lambda *_: None, lambda: False)
    except Exception as e:  # noqa
        r = f"FALLO {engine.explain(e)} | {e}"
    Path(carpeta).mkdir(parents=True, exist_ok=True)
    (Path(carpeta) / "resultado.txt").write_text(f"{r}\nmotor {engine.engine_version()}", encoding="utf-8")


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--probar-video":
        probar_video(sys.argv[2], sys.argv[3])
        return
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("JG.TitanMusical.PC")
        except Exception:
            pass
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QApplication
    from titan.ui import MainWindow
    # lo pide la ventana de "Mis cuentas"
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("Titan Musical")
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
