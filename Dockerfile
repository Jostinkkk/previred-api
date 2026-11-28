# Imagen única para la API y el worker. Debian (y no la distro del servidor) porque Playwright
# trae las dependencias de Chromium para Debian; así no dependemos de la versión del servidor.
FROM python:3.15-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app
COPY requirements.txt .
# libatomic1: la necesita el Node que trae Playwright antes de poder instalar el resto.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && pip install --no-cache-dir -r requirements.txt \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY app ./app
COPY scripts ./scripts

# Sin root. data/ se monta desde el servidor (dueño uid 1000).
RUN useradd -m -u 1000 previred && mkdir -p /app/data && chown previred /app/data
USER previred
