"""Ventana para entrar a tu cuenta en la página real."""
from urllib.parse import urlparse

from PySide6.QtCore import QUrl
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from . import sesion
from .style import GOLD


class _Page(QWebEnginePage):
    def createWindow(self, _tipo):
        return self  # "entrar con..." se abre aqui mismo

    def javaScriptConsoleMessage(self, *_):
        pass


class LoginDialog(QDialog):
    def __init__(self, parent, url):
        super().__init__(parent)
        self.dominio = sesion.base_domain(urlparse(url).hostname)
        self.setWindowTitle(f"Entrar a {self.dominio}")
        self.resize(900, 720)
        self.cookies = {}
        lay = QVBoxLayout(self)
        t = QLabel(f"Entra a tu cuenta de {self.dominio} y luego toca «Ya entré».")
        t.setStyleSheet(f"color:{GOLD};font-size:16px;font-weight:800;")
        lay.addWidget(t)
        self.dir = QLabel("")
        self.dir.setStyleSheet("color:#9a9a9a;font-weight:600;")
        lay.addWidget(self.dir)
        # perfil temporal: al cerrar no queda nada en disco, salvo lo cifrado
        self.profile = QWebEngineProfile(self)
        st = self.profile.cookieStore()
        st.cookieAdded.connect(self._mas)
        st.cookieRemoved.connect(self._menos)
        self.page = _Page(self.profile, self)
        self.view = QWebEngineView(self)
        self.view.setPage(self.page)
        self.view.urlChanged.connect(lambda u: self.dir.setText(f"Página: {u.scheme()}://{u.host()}"))
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        n = QLabel("Tu contraseña no la guarda Titan. La sesión queda cifrada en esta PC.")
        n.setStyleSheet("color:#9a9a9a;")
        row.addWidget(n, 1)
        bc = QPushButton("Cancelar")
        bc.clicked.connect(self.reject)
        bo = QPushButton("Ya entré")
        bo.setObjectName("gold")
        bo.clicked.connect(self.guardar)
        for b in (bc, bo):
            b.setAutoDefault(False)
            row.addWidget(b)
        lay.addLayout(row)
        self.view.load(QUrl(url))

    @staticmethod
    def _k(c):
        return bytes(c.name()).decode("latin-1"), c.domain(), c.path()

    def _mas(self, c):
        self.cookies[self._k(c)] = dict(
            name=bytes(c.name()).decode("latin-1"), value=bytes(c.value()).decode("latin-1"),
            domain=c.domain(), path=c.path(), secure=c.isSecure(),
            expires=None if c.isSessionCookie() else c.expirationDate().toSecsSinceEpoch())

    def _menos(self, c):
        self.cookies.pop(self._k(c), None)

    def guardar(self):
        propias = [c for c in self.cookies.values() if sesion.base_domain(c["domain"]) == self.dominio]
        if sesion.is_logged(self.dominio, propias):
            sesion.save(propias, self.dominio)
            self.accept()
        else:
            self.dir.setText("Todavía no veo tu sesión. Termina de entrar y vuelve a tocar «Ya entré».")

    def done(self, r):
        # la pagina se destruye antes que el perfil
        self.view.stop()
        self.view.setPage(None)
        self.page.deleteLater()
        super().done(r)
