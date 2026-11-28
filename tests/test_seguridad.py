"""Webhooks seguros, límites, encabezados y borrado de archivos viejos."""
import hashlib
import hmac
import socket
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import config, main, webhooks
from app.db import Cliente, SessionLocal, Trabajo, ahora
from app.limpieza import limpiar
from app.main import app
from app.security import nueva_api_key
from app.worker import procesar_pendientes

api = TestClient(app)
CALLBACK = "http://localhost:3000/callback"


def _cliente():
    key, h = nueva_api_key()
    with SessionLocal() as s:
        s.add(Cliente(nombre="Prueba", api_key_hash=h, redirect_uris=[CALLBACK]))
        s.commit()
    return {"Authorization": f"Bearer {key}"}


def _conexion(H):
    r = api.post("/v1/conexiones", json={"rut": "12345678-5", "clave": "buena"}, headers=H)
    procesar_pendientes()
    return r.json()["conexion"]["id"]


def _resuelve_a(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, 1, 6, "", (ip, 443))])


@pytest.fixture
def enviados(monkeypatch):
    lista = []
    monkeypatch.setattr(webhooks.httpx, "post", lambda url, **kw: lista.append((url, kw)))
    return lista


# ---------- webhooks ----------
@pytest.mark.parametrize("url", [
    "http://ejemplo.cl/aviso",              # sin https
    "https://127.0.0.1/x", "https://10.0.0.5/x", "https://192.168.1.10/x",
    "https://169.254.169.254/latest/meta-data", "https://[::1]/x",
    "https://localhost/x", "https://algo.internal/x",
    "https://usuario:clave@ejemplo.cl/x",
    "http://previred-api:8000/v1/conexiones",
    "ftp://ejemplo.cl/x",
])
def test_webhook_rechaza_direcciones_internas(url):
    with pytest.raises(webhooks.UrlNoPermitida):
        webhooks.validar_url(url)


def test_webhook_acepta_https_publico_y_hosts_internos_permitidos(monkeypatch):
    assert webhooks.validar_url("https://ejemplo.cl/aviso")
    monkeypatch.setattr(config, "WEBHOOK_HOSTS_INTERNOS", {"crm-api"})
    assert webhooks.validar_url("http://crm-api:3000/aviso")


def test_webhook_no_envia_si_el_nombre_resuelve_a_ip_interna(monkeypatch, enviados):
    _resuelve_a(monkeypatch, "10.1.2.3")  # DNS que apunta adentro
    webhooks.enviar("https://trampa.ejemplo.cl/x", {"a": 1}, "whsec_x")
    assert enviados == []


def test_api_rechaza_webhook_interno():
    H = _cliente()
    con = _conexion(H)
    r = api.post("/v1/certificados", headers=H, json={
        "conexion_id": con, "tipo": "planilla", "periodo": "2026-10",
        "webhook_url": "http://previred-api:8000/v1/conexiones"})
    assert r.status_code == 422 and "https" in r.text


def test_webhook_firmado_con_el_secreto_del_cliente(monkeypatch, enviados):
    H = _cliente()
    con = _conexion(H)
    secreto = api.post("/v1/webhook-secreto", headers=H).json()["webhook_secreto"]
    assert secreto.startswith("whsec_")
    _resuelve_a(monkeypatch, "93.184.216.34")
    r = api.post("/v1/certificados", headers=H, json={
        "conexion_id": con, "tipo": "planilla", "periodo": "2026-10", "webhook_url": "https://crm.ejemplo.cl/aviso"})
    procesar_pendientes()
    (url, kw), = enviados
    assert url == "https://crm.ejemplo.cl/aviso" and kw["follow_redirects"] is False
    firma = dict(p.split("=", 1) for p in kw["headers"]["X-Previred-Firma"].split(","))
    esperado = hmac.new(secreto.encode(), f"{firma['t']}.".encode() + kw["content"], hashlib.sha256).hexdigest()
    assert hmac.compare_digest(firma["v1"], esperado)
    assert r.json()["id"].encode() in kw["content"]


# ---------- límites ----------
def test_limite_de_conexiones_por_cliente(monkeypatch):
    monkeypatch.setattr(main.limite_conexiones, "maximo", 2)
    H = _cliente()
    cuerpo = {"rut": "12345678-5", "clave": "buena"}
    assert [api.post("/v1/conexiones", json=cuerpo, headers=H).status_code for _ in range(3)] == [201, 201, 429]
    procesar_pendientes()
    # Otro cliente no se ve afectado
    assert api.post("/v1/conexiones", json=cuerpo, headers=_cliente()).status_code == 201
    procesar_pendientes()


def test_limite_en_la_ventana_connect(monkeypatch):
    monkeypatch.setattr(main.limite_connect, "maximo", 1)
    datos = {"link_token": "lt_no_existe", "rut": "12345678-5", "clave": "x"}
    assert api.post("/connect", data=datos).status_code == 400
    r = api.post("/connect", data=datos)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_maximo_de_ruts_por_pedido(monkeypatch):
    monkeypatch.setattr(config, "MAX_RUTS_POR_PEDIDO", 2)
    H = _cliente()
    r = api.post("/v1/certificados", headers=H, json={
        "conexion_id": _conexion(H), "tipo": "certificado_trabajador", "periodo": "2026-10",
        "ruts": ["11.111.111-1", "22.222.222-2", "33.333.333-3"]})
    assert r.status_code == 422 and "Máximo 2" in r.text


# ---------- encabezados ----------
def test_encabezados_de_seguridad():
    H = _cliente()
    lt = api.post("/v1/link-tokens", json={"redirect_uri": CALLBACK}, headers=H)
    assert lt.headers["Cache-Control"] == "no-store"
    r = api.get(f"/connect?link_token={lt.json()['link_token']}")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert "script-src" not in r.headers["Content-Security-Policy"]  # default-src 'none' ya bloquea scripts
    assert r.headers["X-Content-Type-Options"] == "nosniff"


# ---------- borrado de archivos viejos ----------
def test_archivos_viejos_se_borran_y_el_trabajo_queda_expirado():
    H = _cliente()
    con = _conexion(H)
    t = api.post("/v1/certificados", headers=H, json={
        "conexion_id": con, "tipo": "certificado_trabajador", "periodo": "2026-10",
        "ruts": ["11.111.111-1", "22.222.222-2"]}).json()
    procesar_pendientes()
    hecho = api.get(f"/v1/trabajos/{t['id']}", headers=H).json()
    assert hecho["estado"] == "listo" and hecho["pdf_unido"]
    carpeta = config.FILES_DIR / t["id"]
    assert carpeta.exists()

    with SessionLocal() as s:
        assert limpiar(s) == 0  # todavía es nuevo
        s.get(Trabajo, t["id"]).actualizado = ahora() - timedelta(days=config.RETENCION_DIAS + 1)
        s.commit()
        assert limpiar(s) >= 1

    assert not carpeta.exists()
    viejo = api.get(f"/v1/trabajos/{t['id']}", headers=H).json()
    assert viejo["estado"] == "expirado" and viejo["archivos"] == [] and viejo["pdf_unido"] is None
    assert api.get(hecho["urls"][0], headers=H).status_code == 410


def test_error_inesperado_no_muestra_detalles_internos(monkeypatch):
    from app import worker
    H = _cliente()
    con = _conexion(H)

    def explota(*a, **k):
        raise RuntimeError("/app/data/algo_interno.db: disk I/O error")
    monkeypatch.setattr(worker, "crear_robot", explota)
    t = api.post("/v1/certificados", headers=H, json={"conexion_id": con, "tipo": "planilla", "periodo": "2026-10"}).json()
    procesar_pendientes()
    error = api.get(f"/v1/trabajos/{t['id']}", headers=H).json()["error"]
    assert "RuntimeError" in error and "/app/data" not in error
