"""Crea un cliente de la API y muestra su API key (una sola vez).

    python -m scripts.crear_cliente "Empresa Demo" --redirect-uri http://localhost:3000/previred/callback
"""
import argparse

from app.db import Cliente, SessionLocal, init_db
from app.security import nueva_api_key, nuevo_secreto_webhook


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("nombre")
    ap.add_argument("--redirect-uri", action="append", default=[], help="Se puede repetir")
    a = ap.parse_args()
    init_db()
    key, h = nueva_api_key()
    secreto, secreto_cifrado = nuevo_secreto_webhook()
    with SessionLocal() as s:
        c = Cliente(nombre=a.nombre, api_key_hash=h, redirect_uris=a.redirect_uri,
                    webhook_secreto_cifrado=secreto_cifrado)
        s.add(c)
        s.commit()
        print(f"Cliente creado: {c.id} ({c.nombre})")
    print(f"API KEY (guárdala, no se vuelve a mostrar):\n  {key}")
    print(f"SECRETO WEBHOOK (para verificar la firma de los avisos):\n  {secreto}")


if __name__ == "__main__":
    main()
