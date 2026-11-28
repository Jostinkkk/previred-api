"""Ejemplo de cliente: lee un Excel (RUT, Edificio), guarda cada edificio como
grupo en la API y baja un PDF unido por edificio, listo para adjuntar a la factura.

    export PREVIRED_API_KEY=pk_...    (y PREVIRED_API_URL si no es http://localhost:8000)
    python -m scripts.descargar_desde_excel trabajadores.xlsx --periodo 2026-10 --conexion con_xxx
    python -m scripts.descargar_desde_excel trabajadores.xlsx --periodo 2026-10 --conexion con_xxx --solo "Torre Norte"

El Excel debe tener en la fila 1 las columnas "RUT" y "Edificio".
Es un ejemplo de cómo integrar la API desde tu propio sistema.
"""
import argparse
import os
import re
import time
from collections import defaultdict
from pathlib import Path

import httpx
from openpyxl import load_workbook


def leer_excel(ruta: str) -> dict[str, list[str]]:
    ws = load_workbook(ruta, read_only=True).active
    filas = ws.iter_rows(values_only=True)
    enc = [str(c).strip().lower() if c else "" for c in next(filas)]
    i_rut, i_edif = enc.index("rut"), enc.index("edificio")
    por_edificio = defaultdict(list)
    for f in filas:
        if f[i_rut]:
            por_edificio[str(f[i_edif] or "Sin edificio").strip()].append(str(f[i_rut]))
    return por_edificio


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("excel")
    ap.add_argument("--periodo", required=True, help="AAAA-MM")
    ap.add_argument("--conexion", required=True, help="con_...")
    ap.add_argument("--solo", action="append", help="Pedir solo estos edificios (se puede repetir)")
    ap.add_argument("--api", default=os.getenv("PREVIRED_API_URL", "http://localhost:8000"))
    ap.add_argument("--salida", default="certificados")
    a = ap.parse_args()

    api = httpx.Client(base_url=a.api, headers={"Authorization": f"Bearer {os.environ['PREVIRED_API_KEY']}"}, timeout=60)

    # 1. Sincronizar grupos (crea o actualiza cada edificio)
    trabajos = {}
    for edificio, ruts in leer_excel(a.excel).items():
        g = api.post("/v1/grupos", json={"conexion_id": a.conexion, "nombre": edificio, "ruts": ruts})
        g.raise_for_status()
        if a.solo and edificio not in a.solo:
            continue
        # 2. Pedir el grupo completo
        r = api.post("/v1/certificados", json={
            "conexion_id": a.conexion, "tipo": "certificado_trabajador",
            "periodo": a.periodo, "grupo_id": g.json()["id"]})
        r.raise_for_status()
        trabajos[edificio] = r.json()["id"]
        print(f"{edificio}: {len(ruts)} trabajadores -> {trabajos[edificio]}")

    # 3. Esperar y descargar
    pendientes = dict(trabajos)
    while pendientes:
        time.sleep(3)
        for edificio, tid in list(pendientes.items()):
            t = api.get(f"/v1/trabajos/{tid}").json()
            if t["estado"] in ("en_cola", "procesando"):
                continue
            del pendientes[edificio]
            if t["estado"] == "error":
                print(f"  ✗ {edificio}: {t['error']}")
                continue
            # El nombre viene del Excel: sin "/" ni "..", para no escribir fuera de --salida.
            carpeta = Path(a.salida) / a.periodo / (re.sub(r"[^\w\- ]", "_", edificio).strip(" .") or "sin_nombre")
            carpeta.mkdir(parents=True, exist_ok=True)
            urls = t["urls"] + ([t["pdf_unido"]] if t["pdf_unido"] else [])
            for url in urls:
                (carpeta / url.rsplit("/", 1)[-1]).write_bytes(api.get(url).content)
            print(f"  ✓ {edificio}: {len(t['archivos'])} certificados en {carpeta}")


if __name__ == "__main__":
    main()
