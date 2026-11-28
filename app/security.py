"""Cifrado de credenciales y manejo de API keys."""
import hashlib
import json
import secrets

from cryptography.fernet import Fernet

from . import config


def _fernet() -> Fernet:
    if not config.MASTER_KEY:
        raise RuntimeError(
            "Falta MASTER_KEY en .env. Genera una con:\n"
            "  python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    return Fernet(config.MASTER_KEY.encode())


def cifrar(datos: dict) -> str:
    return _fernet().encrypt(json.dumps(datos).encode()).decode()


def descifrar(texto: str) -> dict:
    return json.loads(_fernet().decrypt(texto.encode()))


def hash_key(api_key: str) -> str:
    return hashlib.sha256(api_key.encode()).hexdigest()


def nueva_api_key() -> tuple[str, str]:
    """Devuelve (api_key_en_claro, hash). La key en claro se muestra UNA vez."""
    key = "pk_" + secrets.token_urlsafe(32)
    return key, hash_key(key)


def nuevo_token() -> str:
    return "lt_" + secrets.token_urlsafe(24)


def nuevo_secreto_webhook() -> tuple[str, str]:
    """Devuelve (secreto_en_claro, secreto_cifrado)."""
    secreto = "whsec_" + secrets.token_urlsafe(32)
    return secreto, _fernet().encrypt(secreto.encode()).decode()


def leer_secreto_webhook(cifrado: str | None) -> str | None:
    return _fernet().decrypt(cifrado.encode()).decode() if cifrado else None


def revisar_master_key() -> None:
    """Falla al arrancar (y no en el primer pedido) si MASTER_KEY falta o no sirve."""
    try:
        _fernet()
    except ValueError as e:
        raise RuntimeError("MASTER_KEY no es una llave Fernet válida (32 bytes en base64)") from e
