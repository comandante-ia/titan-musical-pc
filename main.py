import sys
import threading
import traceback

from titan.config import log_error


def _hook(t, v, tb):
    log_error("".join(traceback.format_exception(t, v, tb)))


sys.excepthook = _hook
CANAL = "TitanMusical-listas"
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


def pasa_el_link(link):
    """Si Titan ya esta abierto, que esa ventana abra la lista. True si la recibio."""
    from PySide6.QtNetwork import QLocalSocket
    s = QLocalSocket()
    s.connectToServer(CANAL)
    if not s.waitForConnected(800):
        return False
    s.write(link.encode("utf-8")[:30000])
    ok = s.waitForBytesWritten(2000)
    s.disconnectFromServer()
    return ok


def escucha(app, w):
    """Recibe los links de listas que se abren con la app ya abierta."""
    from PySide6.QtNetwork import QLocalServer
    srv = QLocalServer(app)
    srv.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def llego():
        s = srv.nextPendingConnection()

        def leer():
            t = bytes(s.readAll().data()).decode("utf-8", "ignore")
            s.deleteLater()
            if t.startswith("titanmusical://"):
                w.open_link(t)
        s.disconnected.connect(leer)
    srv.newConnection.connect(llego)
    srv.listen(CANAL)
    return srv


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--probar-video":
        probar_video(sys.argv[2], sys.argv[3])
        return
    if sys.argv[1:2] == ["--chismoso"]:
        from titan import watch
        sys.exit(watch.main(sys.argv[2:] == ["otra"]))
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
    link = sys.argv[1] if len(sys.argv) == 2 and sys.argv[1].startswith("titanmusical://") else ""
    if link and pasa_el_link(link):
        return
    w = MainWindow()
    w.show()
    srv = escucha(app, w)  # noqa: F841 (se queda viva mientras la app)
    if link:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1200, lambda: w.open_link(link))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
