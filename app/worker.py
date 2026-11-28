"""Worker: toma trabajos de la cola y se los pasa al robot.

Correr en otra terminal:  python -m app.worker

Es un proceso aparte a propósito: el robot se demora (abre un navegador), así la
API responde al tiro y el trabajo se hace en segundo plano.
Para escalar: cambiar esta cola en BD por Redis/RQ o Celery y levantar varios workers.
"""
import logging
import re
import time
from pathlib import Path

from pypdf import PdfWriter
from sqlalchemy import select

from . import config
from . import webhooks
from .db import Cliente, Conexion, SessionLocal, Trabajo, init_db
from .limpieza import limpiar
from .robot import ErrorLogin, ErrorRobot, crear_robot
from .security import descifrar, leer_secreto_webhook

log = logging.getLogger("worker")


def _tomar_siguiente(s) -> Trabajo | None:
    q = select(Trabajo).where(Trabajo.estado == "en_cola").order_by(Trabajo.creado).limit(1)
    if not config.DATABASE_URL.startswith("sqlite"):
        q = q.with_for_update(skip_locked=True)  # varios workers en Postgres sin pisarse
    t = s.scalars(q).first()
    if t:
        t.estado = "procesando"
        s.commit()
    return t


def _avisar_webhook(t: Trabajo, s) -> None:
    if not t.webhook_url:
        return
    cliente = s.get(Cliente, t.cliente_id)
    webhooks.enviar(
        t.webhook_url,
        {"trabajo_id": t.id, "estado": t.estado, "grupo": (t.parametros or {}).get("grupo"),
         "archivos": t.archivos, "pdf_unido": (t.parametros or {}).get("pdf_unido"), "error": t.error},
        leer_secreto_webhook(cliente.webhook_secreto_cifrado if cliente else None),
    )


def _unir_pdfs(archivos: list[Path], carpeta: Path, grupo: str | None, periodo: str) -> Path:
    """Junta todos los certificados en un PDF, en el mismo orden en que se pidieron."""
    base = re.sub(r"[^\w\- ]", "", grupo or "certificados").strip().replace(" ", "_") or "certificados"
    destino = carpeta / f"{base}_{periodo}_completo.pdf"
    w = PdfWriter()
    for a in archivos:
        w.append(str(a))
    with open(destino, "wb") as f:
        w.write(f)
    return destino


def procesar(t: Trabajo, s) -> None:
    con = s.get(Conexion, t.conexion_id)
    if not con or con.estado == "revocada" or not con.credenciales_cifradas:
        t.estado, t.error = "error", "La conexión fue revocada"
        return
    cred = descifrar(con.credenciales_cifradas)
    carpeta = config.FILES_DIR / t.id
    p = t.parametros or {}
    try:
        archivos = []
        with crear_robot(cred["rut"], cred["clave"], carpeta, con.rut_empresa) as robot:
            if t.tipo == "planilla":
                archivos = robot.planilla_pagada(p["periodo"])
            elif t.tipo == "certificado_trabajador":
                for rut in p["ruts"]:
                    archivos += robot.certificado_trabajador(rut, p["periodo"], p.get("periodo_hasta"))
            # validar_login: basta con haber entrado al "with"
        con.estado, con.ultimo_error = "activa", None
        t.archivos = [a.name for a in archivos]
        if p.get("unir_pdf") and len(archivos) > 1:
            unido = _unir_pdfs(archivos, carpeta, p.get("grupo"), p.get("periodo", ""))
            t.parametros = {**p, "pdf_unido": unido.name}  # reasignar para que SQLAlchemy lo guarde
        t.estado = "listo"
    except ErrorLogin as e:
        con.estado, con.ultimo_error = "error_login", str(e)
        t.estado, t.error = "error", str(e)
    except ErrorRobot as e:
        t.estado, t.error = "error", str(e)
    except Exception as e:  # noqa: BLE001 — nunca botar el worker por un trabajo
        # El detalle queda en el log del servidor; al cliente no se le muestran rutas ni internos.
        log.exception("Error inesperado en %s", t.id)
        t.estado, t.error = "error", f"Error inesperado ({type(e).__name__}). Revisa el log del worker para {t.id}."


def procesar_pendientes(max_trabajos: int | None = None) -> int:
    """Procesa la cola. Devuelve cuántos trabajos hizo. Útil para tests."""
    hechos = 0
    while max_trabajos is None or hechos < max_trabajos:
        with SessionLocal() as s:
            t = _tomar_siguiente(s)
            if not t:
                break
            log.info("Procesando %s (%s)", t.id, t.tipo)
            procesar(t, s)
            s.commit()
            _avisar_webhook(t, s)
            hechos += 1
    return hechos


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    init_db()
    log.info("Worker iniciado (robot=%s, retención=%s días)", config.ROBOT_MODE, config.RETENCION_DIAS)
    ultima_limpieza = 0.0
    while True:
        if time.monotonic() - ultima_limpieza > 3600:
            try:
                with SessionLocal() as s:
                    limpiar(s)
            except Exception:  # noqa: BLE001 — la limpieza no debe botar el worker
                log.exception("Falló la limpieza")
            ultima_limpieza = time.monotonic()
        if not procesar_pendientes():
            time.sleep(config.WORKER_POLL_SECONDS)


if __name__ == "__main__":
    main()
