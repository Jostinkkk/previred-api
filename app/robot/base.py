"""Contrato que cumple cualquier robot (real o de prueba).

El robot inicia sesión al entrar al bloque `with` y cierra el navegador al salir.
"""
from pathlib import Path


class ErrorLogin(Exception):
    """RUT o clave incorrectos (no reintentar: la conexión queda en error_login)."""


class ErrorRobot(Exception):
    """Falló algo en el portal (cambió la página, timeout, etc.). Se puede reintentar."""


class RobotBase:
    def __init__(self, rut: str, clave: str, carpeta: Path, rut_empresa: str | None = None):
        self.rut = rut
        self.clave = clave
        self.rut_empresa = rut_empresa  # "76111111-6"; None = la única empresa del usuario
        self.carpeta = Path(carpeta)
        self.carpeta.mkdir(parents=True, exist_ok=True)

    def __enter__(self):
        self.login()
        return self

    def __exit__(self, *exc):
        self.cerrar()
        return False

    # --- a implementar ---
    def login(self) -> None:
        raise NotImplementedError

    def cerrar(self) -> None:
        pass

    def planilla_pagada(self, periodo: str) -> list[Path]:
        """periodo 'AAAA-MM'. Devuelve los PDFs descargados."""
        raise NotImplementedError

    def certificado_trabajador(self, rut_trabajador: str, periodo: str, hasta: str | None = None) -> list[Path]:
        """Certificado de `periodo` a `hasta` ('AAAA-MM'; None = solo `periodo`)."""
        raise NotImplementedError

    @staticmethod
    def _nombre_periodo(periodo: str, hasta: str | None) -> str:
        return f"{periodo}_a_{hasta}" if hasta and hasta != periodo else periodo
