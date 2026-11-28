"""Robot de prueba: no entra a Previred, genera PDFs de mentira.

Sirve para desarrollar y probar la API y tus integraciones sin tocar el portal.
Usa la clave "mala" para simular un login fallido.
"""
from pathlib import Path

from .base import ErrorLogin, RobotBase


def _pdf_minimo(texto: str) -> bytes:
    contenido = f"BT /F1 14 Tf 60 750 Td ({texto}) Tj ET".encode("latin-1", "replace")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(contenido) + contenido + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


class RobotFake(RobotBase):
    def login(self) -> None:
        if self.clave == "mala":
            raise ErrorLogin("RUT o clave incorrectos (simulado)")

    def planilla_pagada(self, periodo: str) -> list[Path]:
        p = self.carpeta / f"planilla_{periodo}.pdf"
        p.write_bytes(_pdf_minimo(f"PRUEBA - Planilla pagada {periodo} - empresa {self.rut}"))
        return [p]

    def certificado_trabajador(self, rut_trabajador: str, periodo: str, hasta: str | None = None) -> list[Path]:
        nombre = self._nombre_periodo(periodo, hasta)
        p = self.carpeta / f"certificado_{rut_trabajador}_{nombre}.pdf"
        p.write_bytes(_pdf_minimo(f"PRUEBA - Certificado {rut_trabajador} {nombre}"))
        return [p]
