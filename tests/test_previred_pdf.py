"""Robot real contra un servidor local que imita a Previred (no toca el portal).

- Login: perfil Empresa = OK; página con REINTENTAR = clave mala, salvo que diga
  "no lo podemos Atender" (portal caído, se reintenta).
- PDF: Previred lo abre en una ventana emergente (POST a CtrlPdf), no lo descarga.
"""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import pytest
from playwright.sync_api import sync_playwright

from app import config
from app.robot import previred
from app.robot.base import ErrorLogin, ErrorRobot
from app.robot.fake import _pdf_minimo
from app.robot.previred import RobotPrevired

PAGINAS = {
    "/": b'<a href="/login">Ingresar Aqu&iacute;</a>',
    "/login": b"""<form method="post" action="/login">
        <input name="rut" aria-label="Ingrese su RUT"><input name="clave" type="password" aria-label="Escriba su contrase&ntilde;a">
        <button>INGRESAR</button></form>""",
    "/menu": b"<span>Remuneraciones</span>",
    "/form": b"""<form method="post" action="/wEmpresas/CtrlPdf" target="_blank"><input type="hidden" name="rut" value="bueno">
        <button>Imprimir Certificado</button></form>
        <form method="post" action="/wEmpresas/CtrlPdf" target="_blank"><input type="hidden" name="rut" value="caido">
        <button>Imprimir Caido</button></form>""",
}
# Copia de la tarjeta real (nov 2026): "Ingresar" es un <span> que solo se ve al pasar el mouse.
PERFIL = b"""<style>.modulo .descripcion{visibility:hidden}.modulo:hover .descripcion{visibility:visible}</style>
    <ul><li id="independiente" class="modulo"><h3>Independientes</h3><div class="descripcion">
        <p>Para independientes. <span>Ingresar</span></p></div></li>
    <li id="empresa" class="modulo te"><h3>Empresas</h3><div class="descripcion">
        <p>Para pagar cotizaciones de trabajadores de Empresa. <span onclick="location='/menu'">Ingresar</span></p>
    </div></li></ul>"""
# Usuario con dos empresas: tras el perfil viene el "Administrador de Empresas" (copia de la tabla real).
PERFIL_VARIAS = PERFIL.replace(b"location='/menu'", b"location='/empresas'")
_FILA = """<tr><td><button id="empresa#{n}#00#true" class="ingresar" onclick="location='/menu?empresa={n}'">Ingresar</button></td>
    <td>{rut}</td><td><p>Empresa {n}</p></td>
    <td><button id="eliminar@x@{n}@00" class="eliminar" onclick="location='/eliminada'">Eliminar</button></td></tr>"""
PAGINAS["/empresas"] = ("<table>" + _FILA.format(n="76111111", rut="76.111.111-6")
                        + _FILA.format(n="76222222", rut="76.222.222-1") + "</table>").encode()
CAIDO = b'<p>En estos Momentos no lo podemos Atender</p><a href="/">REINTENTAR</a>'
CLAVE_MALA = b'<p>USUARIO O CLAVE INCORRECTA</p><p>El Rut o clave ingresada no corresponde</p><a href="/">REINTENTAR</a>'


class FalsoPrevired(BaseHTTPRequestHandler):
    def _responder(self, cuerpo: bytes, tipo="text/html; charset=utf-8"):
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):  # CtrlPdf pedido sin POST -> página de error, igual que Previred
        self._responder(PAGINAS.get(self.path.split("?")[0], CAIDO))

    def do_POST(self):
        datos = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path == "/login":
            clave = datos["clave"][0]
            self._responder({"buena": PERFIL, "varias": PERFIL_VARIAS, "caido": CAIDO}.get(clave, CLAVE_MALA))
        elif datos.get("rut") == ["bueno"]:
            self._responder(_pdf_minimo("Certificado"), "application/pdf")
        else:
            self._responder(CAIDO)

    def log_message(self, *a):
        pass


@pytest.fixture
def base(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), FalsoPrevired)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    monkeypatch.setattr(previred, "URL_INICIO", url + "/")
    monkeypatch.setattr(config, "HEADLESS", True)
    monkeypatch.setattr(previred, "ESPERA_TRAS_ERROR_MS", 1_000)
    yield url
    srv.shutdown()


@pytest.fixture
def robot(base, tmp_path):
    r = RobotPrevired("1-9", "x", tmp_path)
    r._pw = sync_playwright().start()
    r.browser = r._pw.chromium.launch()
    r.context = r.browser.new_context()
    r.page = r.context.new_page()
    r.page.goto(base + "/form")
    yield r
    r.cerrar()


def test_login_ok(base, tmp_path):
    with RobotPrevired("12345678-5", "buena", tmp_path) as r:
        assert r.page.url.endswith("/menu")


def test_login_elige_la_empresa_de_la_conexion(base, tmp_path):
    with RobotPrevired("12345678-5", "varias", tmp_path, rut_empresa="76222222-1") as r:
        assert r.page.url.endswith("/menu?empresa=76222222")


def test_login_varias_empresas_sin_elegir_avisa_cuales_hay(base, tmp_path):
    with pytest.raises(ErrorRobot, match="76111111, 76222222"):
        RobotPrevired("12345678-5", "varias", tmp_path).login()


def test_login_empresa_que_no_esta_en_la_cuenta(base, tmp_path):
    with pytest.raises(ErrorRobot, match="La empresa 11111111-1 no está"):
        RobotPrevired("12345678-5", "varias", tmp_path, rut_empresa="11111111-1").login()


def test_login_clave_mala(base, tmp_path):
    with pytest.raises(ErrorLogin):
        RobotPrevired("12345678-5", "mala", tmp_path).login()


def test_login_portal_caido_no_es_clave_mala(base, tmp_path):
    with pytest.raises(ErrorRobot, match="página de error"):
        RobotPrevired("12345678-5", "caido", tmp_path).login()


def test_guarda_pdf_de_la_ventana_emergente(robot):
    pdf = robot._capturar_pdf(robot.page.get_by_role("button", name="Imprimir Certificado"), "cert.pdf")
    assert pdf.read_bytes().startswith(b"%PDF")
    assert robot.context.pages == [robot.page]  # cerró la ventana emergente


def test_pagina_de_error_de_previred(robot):
    with pytest.raises(ErrorRobot, match="error_caido.htm"):
        robot._capturar_pdf(robot.page.get_by_role("button", name="Imprimir Caido"), "caido.pdf")
    assert b"no lo podemos Atender" in (robot.carpeta / "error_caido.htm").read_bytes()
