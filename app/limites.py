"""Límite de intentos en memoria (ventana deslizante).

Sirve porque la API corre en un solo proceso. Si algún día hay varias réplicas,
pasar esto a Redis.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException


class Limitador:
    def __init__(self, maximo: int, segundos: int):
        self.maximo, self.segundos = maximo, segundos
        self._marcas: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def revisar(self, clave: str) -> None:
        """Cuenta un intento; lanza 429 si se pasó del máximo."""
        if self.maximo <= 0:
            return
        ahora = time.monotonic()
        with self._lock:
            marcas = self._marcas[clave]
            while marcas and marcas[0] <= ahora - self.segundos:
                marcas.popleft()
            if len(marcas) >= self.maximo:
                espera = int(marcas[0] + self.segundos - ahora) + 1
                raise HTTPException(429, "Demasiados intentos, espera un poco",
                                    headers={"Retry-After": str(espera)})
            marcas.append(ahora)
            if len(self._marcas) > 10_000:  # que no crezca sin fin
                for k in [k for k, v in self._marcas.items() if not v]:
                    del self._marcas[k]

    def reiniciar(self) -> None:
        with self._lock:
            self._marcas.clear()
