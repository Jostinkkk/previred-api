"""Avisos por webhook: solo a direcciones públicas, firmados con HMAC.

Por qué: la URL la elige el cliente. Sin este filtro, cualquiera con una API key podría
hacer que el servidor llame a servicios internos (otros contenedores, 169.254.169.254…).

Firma (header X-Previred-Firma):  t=<unix>,v1=<hex>
    v1 = HMAC-SHA256(secreto_webhook, f"{t}.{cuerpo}")
El cliente recalcula v1 con su secreto y rechaza si no coincide o si t es muy viejo.
"""
import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import time
from urllib.parse import urlsplit

import httpx

from . import config

log = logging.getLogger("webhooks")


class UrlNoPermitida(ValueError):
    pass


def _host_interno_permitido(host: str) -> bool:
    return host.lower() in config.WEBHOOK_HOSTS_INTERNOS


def validar_url(url: str) -> str:
    """Revisión al recibir el pedido: forma de la URL (sin resolver DNS)."""
    partes = urlsplit(url)
    host = partes.hostname or ""
    if not host:
        raise UrlNoPermitida("webhook_url no tiene host")
    if partes.username or partes.password:
        raise UrlNoPermitida("webhook_url no puede llevar usuario ni clave")
    if _host_interno_permitido(host):
        if partes.scheme not in ("http", "https"):
            raise UrlNoPermitida("webhook_url debe ser http o https")
        return url
    if partes.scheme != "https":
        raise UrlNoPermitida("webhook_url debe ser https")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None  # es un nombre: se revisa al resolver, justo antes de enviar
    if ip is not None and not ip.is_global:
        raise UrlNoPermitida("webhook_url apunta a una dirección interna")
    if host.lower() == "localhost" or host.lower().endswith((".localhost", ".local", ".internal")):
        raise UrlNoPermitida("webhook_url apunta a una dirección interna")
    return url


def _ips_publicas(host: str, puerto: int) -> None:
    """Revisión al enviar: todas las IP del nombre deben ser públicas."""
    try:
        infos = socket.getaddrinfo(host, puerto, proto=socket.IPPROTO_TCP)
    except socket.gaierror as e:
        raise UrlNoPermitida(f"no se pudo resolver {host}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise UrlNoPermitida(f"{host} resuelve a una dirección interna ({ip})")


def firmar(secreto: str, cuerpo: bytes, t: int | None = None) -> str:
    t = int(time.time()) if t is None else t
    v1 = hmac.new(secreto.encode(), f"{t}.".encode() + cuerpo, hashlib.sha256).hexdigest()
    return f"t={t},v1={v1}"


def enviar(url: str, datos: dict, secreto: str | None) -> None:
    """Nunca lanza: un webhook caído no debe botar el worker."""
    try:
        validar_url(url)
        partes = urlsplit(url)
        if not _host_interno_permitido(partes.hostname):
            _ips_publicas(partes.hostname, partes.port or 443)
        cuerpo = json.dumps(datos, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "previred-api-webhook"}
        if secreto:
            headers["X-Previred-Firma"] = firmar(secreto, cuerpo)
        # Sin seguir redirecciones: una redirección podría llevar a una dirección interna.
        httpx.post(url, content=cuerpo, headers=headers, timeout=10, follow_redirects=False)
    except (httpx.HTTPError, UrlNoPermitida) as e:
        log.warning("Webhook a %s no enviado: %s", url, e)
