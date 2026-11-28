"""Configuración común: base temporal, robot falso y una MASTER_KEY de prueba.
Va antes de importar la app, porque app.config lee el entorno al cargarse."""
import os
import tempfile

os.environ.update(DATA_DIR=tempfile.mkdtemp(), ROBOT_MODE="fake",
                  MASTER_KEY="ZmFrZWtleWZha2VrZXlmYWtla2V5ZmFrZWtleTEyMzQ=")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _sin_limites_acumulados():
    from app import main
    for lim in (main.limite_api, main.limite_conexiones, main.limite_connect):
        lim.reiniciar()
