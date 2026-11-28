"""Configuración central. Todo sale de variables de entorno (.env)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

# SQLite para partir; para multi-cliente cambia a postgresql+psycopg://...
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'previred.db'}")

# Llave maestra Fernet para cifrar las claves de Previred.
# Generar: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
MASTER_KEY = os.getenv("MASTER_KEY", "")

FILES_DIR = Path(os.getenv("FILES_DIR", DATA_DIR / "archivos"))
FILES_DIR.mkdir(parents=True, exist_ok=True)

# "fake" = robot de prueba (no toca Previred) | "previred" = robot real con Playwright
ROBOT_MODE = os.getenv("ROBOT_MODE", "fake").strip().lower()
if ROBOT_MODE not in ("fake", "previred"):
    # Mejor fallar que entregar PDF de prueba en producción por una errata.
    raise RuntimeError(f"ROBOT_MODE debe ser 'fake' o 'previred', no {ROBOT_MODE!r}")
HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"

WORKER_POLL_SECONDS = float(os.getenv("WORKER_POLL_SECONDS", "2"))
LINK_TOKEN_MINUTOS = int(os.getenv("LINK_TOKEN_MINUTOS", "15"))
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:8000")

# Días que se guardan los PDF y capturas de error antes de borrarlos (0 = nunca).
RETENCION_DIAS = int(os.getenv("RETENCION_DIAS", "30"))

# Webhooks: por defecto solo https a IP públicas. Para avisar a un servicio de la misma
# red (ej. otro contenedor), poner su nombre acá separado por comas: WEBHOOK_HOSTS_INTERNOS=crm-api
WEBHOOK_HOSTS_INTERNOS = {h.strip().lower() for h in os.getenv("WEBHOOK_HOSTS_INTERNOS", "").split(",") if h.strip()}

# Límites de intentos (0 = sin límite).
LIMITE_PETICIONES_POR_MINUTO = int(os.getenv("LIMITE_PETICIONES_POR_MINUTO", "120"))  # por API key
LIMITE_CONEXIONES_POR_HORA = int(os.getenv("LIMITE_CONEXIONES_POR_HORA", "20"))      # por cliente: cada una es un login en Previred
LIMITE_CONNECT_POR_HORA = int(os.getenv("LIMITE_CONNECT_POR_HORA", "20"))            # por IP en la ventana /connect
MAX_RUTS_POR_PEDIDO = int(os.getenv("MAX_RUTS_POR_PEDIDO", "300"))
