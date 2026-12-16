import sys
import threading
import traceback

from titan.config import log_error


def _hook(t, v, tb):
    log_error("".join(traceback.format_exception(t, v, tb)))


sys.excepthook = _hook
threading.excepthook = lambda a: _hook(a.exc_type, a.exc_value, a.exc_traceback)


def main():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("JG.TitanMusical.PC")
        except Exception:
            pass
    from PySide6.QtWidgets import QApplication
    from titan.ui import MainWindow
    app = QApplication(sys.argv)
    app.setApplicationName("Titan Musical")
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
