"""Prueba de punta a punta con el robot falso:  pytest -q"""
from fastapi.testclient import TestClient

from app.db import Cliente, SessionLocal
from app.main import app
from app.security import nueva_api_key
from app.worker import procesar_pendientes

api = TestClient(app)
CALLBACK = "http://localhost:3000/callback"


def _cliente():
    key, h = nueva_api_key()
    with SessionLocal() as s:
        s.add(Cliente(nombre="Empresa Demo", api_key_hash=h, redirect_uris=[CALLBACK]))
        s.commit()
    return {"Authorization": f"Bearer {key}"}


def test_flujo_completo():
    H = _cliente()
    r = api.post("/v1/conexiones", json={"rut": "12.345.678-5", "clave": "buena"}, headers=H)
    assert r.status_code == 201, r.text
    con_id = r.json()["conexion"]["id"]
    assert procesar_pendientes() == 1
    assert api.get(f"/v1/conexiones/{con_id}", headers=H).json()["estado"] == "activa"

    r = api.post("/v1/certificados", headers=H, json={
        "conexion_id": con_id, "tipo": "certificado_trabajador", "periodo": "2026-10",
        "ruts": ["11.111.111-1", "22222222-2"]})
    assert r.status_code == 202, r.text
    tid = r.json()["id"]
    procesar_pendientes()
    t = api.get(f"/v1/trabajos/{tid}", headers=H).json()
    assert t["estado"] == "listo" and len(t["archivos"]) == 2
    pdf = api.get(t["urls"][0], headers=H)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


NORTE = ["11.111.111-1", "22.222.222-2", "33.333.333-3", "44.444.444-4", "55.555.555-5"]
SUR = ["66.666.666-6", "77.777.777-7"]


def _conexion_activa(H):
    con_id = api.post("/v1/conexiones", json={"rut": "12345678-5", "clave": "buena"}, headers=H).json()["conexion"]["id"]
    procesar_pendientes()
    return con_id


def _pedir(H, **body):
    r = api.post("/v1/certificados", headers=H, json={"tipo": "certificado_trabajador", "periodo": "2026-10", **body})
    if r.status_code != 202:
        return r
    procesar_pendientes()
    return api.get(f"/v1/trabajos/{r.json()['id']}", headers=H)


def test_grupos_edificio_completo_parcial_y_suelto():
    H = _cliente()
    con = _conexion_activa(H)
    norte = api.post("/v1/grupos", headers=H, json={"conexion_id": con, "nombre": "Torre Norte", "ruts": NORTE})
    assert norte.status_code == 201
    api.post("/v1/grupos", headers=H, json={"conexion_id": con, "nombre": "Torre Sur", "ruts": SUR})
    gid = norte.json()["id"]
    assert [g["nombre"] for g in api.get(f"/v1/grupos?conexion_id={con}", headers=H).json()] == ["Torre Norte", "Torre Sur"]

    # Edificio completo (5) -> 5 PDF + 1 unido de 5 páginas
    t = _pedir(H, conexion_id=con, grupo_id=gid).json()
    assert t["estado"] == "listo" and len(t["archivos"]) == 5 and t["grupo"] == "Torre Norte"
    unido = api.get(t["pdf_unido"], headers=H)
    assert unido.status_code == 200
    from io import BytesIO
    from pypdf import PdfReader
    assert len(PdfReader(BytesIO(unido.content)).pages) == 5

    # 3 de los 5
    t = _pedir(H, conexion_id=con, grupo_id=gid, ruts=NORTE[:3]).json()
    assert len(t["archivos"]) == 3 and t["ruts"] == ["11111111-1", "22222222-2", "33333333-3"]

    # Un RUT que no es del grupo -> error claro
    r = _pedir(H, conexion_id=con, grupo_id=gid, ruts=[SUR[0]])
    assert r.status_code == 400 and "66666666-6" in r.json()["detail"]

    # Un solo RUT suelto, sin grupo -> sin PDF unido
    t = _pedir(H, conexion_id=con, ruts=[SUR[1]]).json()
    assert len(t["archivos"]) == 1 and t["pdf_unido"] is None

    # Re-sincronizar Torre Norte (entró uno, salió otro) no duplica
    r = api.post("/v1/grupos", headers=H, json={"conexion_id": con, "nombre": "Torre Norte", "ruts": NORTE[1:] + SUR[:1]})
    assert r.status_code == 200 and r.json()["id"] == gid and len(r.json()["ruts"]) == 5

    # Otro cliente no ve el grupo
    assert api.get(f"/v1/grupos/{gid}", headers=_cliente()).status_code == 404


def test_clave_mala_y_aislamiento():
    H = _cliente()
    con_id = api.post("/v1/conexiones", json={"rut": "12345678-5", "clave": "mala"}, headers=H).json()["conexion"]["id"]
    procesar_pendientes()
    assert api.get(f"/v1/conexiones/{con_id}", headers=H).json()["estado"] == "error_login"
    r = api.post("/v1/certificados", headers=H, json={"conexion_id": con_id, "tipo": "planilla", "periodo": "2026-10"})
    assert r.status_code == 409
    # Otro cliente no puede ver esta conexión
    assert api.get(f"/v1/conexiones/{con_id}", headers=_cliente()).status_code == 404


def test_validaciones():
    H = _cliente()
    assert api.post("/v1/conexiones", json={"rut": "12.345.678-9", "clave": "x"}, headers=H).status_code == 422
    assert api.get("/v1/conexiones/x", headers={"Authorization": "Bearer nada"}).status_code == 401


def test_ventana_conectar_con_previred():
    H = _cliente()
    assert api.post("/v1/link-tokens", json={"redirect_uri": "http://malo.com"}, headers=H).status_code == 400
    lt = api.post("/v1/link-tokens", json={"redirect_uri": CALLBACK, "state": "abc"}, headers=H).json()
    assert "Conectar con Previred" in api.get(f"/connect?link_token={lt['link_token']}").text
    r = api.post("/connect", data={"link_token": lt["link_token"], "rut": "12345678-5", "clave": "buena"},
                 follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(CALLBACK + "?conexion_id=con_")
    assert "state=abc" in r.headers["location"]
    # El token es de un solo uso
    assert api.get(f"/connect?link_token={lt['link_token']}").status_code == 400


def test_conexion_con_empresa_fija():
    H = _cliente()
    r = api.post("/v1/conexiones", headers=H,
                 json={"rut": "12345678-5", "clave": "buena", "rut_empresa": "76.222.222-1"})
    assert r.status_code == 201, r.text
    assert r.json()["conexion"]["rut_empresa"] == "76222222-1"
    malo = {"rut": "12345678-5", "clave": "x", "rut_empresa": "76.222.222-2"}
    assert api.post("/v1/conexiones", json=malo, headers=H).status_code == 422
    # Desde la ventana /connect, el campo es opcional
    lt = api.post("/v1/link-tokens", json={"redirect_uri": CALLBACK}, headers=H).json()
    r = api.post("/connect", data={"link_token": lt["link_token"], "rut": "12345678-5", "clave": "buena",
                                   "rut_empresa": "76.111.111-6"}, follow_redirects=False)
    con_id = r.headers["location"].split("conexion_id=")[1].split("&")[0]
    assert api.get(f"/v1/conexiones/{con_id}", headers=H).json()["rut_empresa"] == "76111111-6"


def test_certificado_con_rango_de_meses():
    H = _cliente()
    con_id = _conexion_activa(H)
    base = {"conexion_id": con_id, "tipo": "certificado_trabajador", "ruts": ["10.000.013-k"]}
    r = api.post("/v1/certificados", headers=H, json={**base, "periodo": "2026-06", "periodo_hasta": "2026-09"})
    assert r.status_code == 202, r.text
    procesar_pendientes()
    t = api.get(f"/v1/trabajos/{r.json()['id']}", headers=H).json()
    assert t["estado"] == "listo" and t["archivos"] == ["certificado_10000013-K_2026-06_a_2026-09.pdf"]
    al_reves = {**base, "periodo": "2026-09", "periodo_hasta": "2026-06"}
    assert api.post("/v1/certificados", headers=H, json=al_reves).status_code == 422
    planilla = {"conexion_id": con_id, "tipo": "planilla", "periodo": "2026-06", "periodo_hasta": "2026-09"}
    assert api.post("/v1/certificados", headers=H, json=planilla).status_code == 422
