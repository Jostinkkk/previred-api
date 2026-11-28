"""Borra los PDF y capturas de error viejos, y los enlaces de conexión vencidos.

Los archivos traen RUT, sueldos y cotizaciones de terceros: no se guardan para siempre.
Pasados RETENCION_DIAS el trabajo queda en estado 'expirado' y hay que pedirlo de nuevo.
"""
import logging
import shutil
import time
from datetime import timedelta

from sqlalchemy import delete, select

from . import config
from .db import TokenConexion, Trabajo, ahora

log = logging.getLogger("limpieza")


def limpiar(s) -> int:
    """Devuelve cuántos trabajos expiró. RETENCION_DIAS=0 desactiva el borrado."""
    if config.RETENCION_DIAS <= 0:
        return 0
    limite = ahora() - timedelta(days=config.RETENCION_DIAS)
    viejos = s.scalars(select(Trabajo).where(
        Trabajo.estado.in_(("listo", "error")), Trabajo.actualizado < limite)).all()
    for t in viejos:
        shutil.rmtree(config.FILES_DIR / t.id, ignore_errors=True)
        t.estado, t.archivos = "expirado", []
        t.parametros = {k: v for k, v in (t.parametros or {}).items() if k != "pdf_unido"}
    # Carpetas que no son de ningún trabajo vivo (ej. tras borrar la base): por fecha del disco.
    corte = time.time() - config.RETENCION_DIAS * 86400
    vivos = set(s.scalars(select(Trabajo.id).where(Trabajo.estado != "expirado")))
    for carpeta in config.FILES_DIR.iterdir():
        if carpeta.is_dir() and carpeta.name not in vivos and carpeta.stat().st_mtime < corte:
            shutil.rmtree(carpeta, ignore_errors=True)
    s.execute(delete(TokenConexion).where(TokenConexion.expira < ahora() - timedelta(days=1)))
    s.commit()
    if viejos:
        log.info("Expirados %d trabajos (más de %d días)", len(viejos), config.RETENCION_DIAS)
    return len(viejos)
