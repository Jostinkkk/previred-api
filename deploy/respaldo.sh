#!/bin/sh
# Respaldo de la base SQLite: copia consistente aunque la API esté escribiendo.
#   sh deploy/respaldo.sh          (a mano, o por cron: ver deploy/previred-respaldo.cron)
# Variables: RESPALDO_DIR (por defecto ./respaldos) y RESPALDO_DIAS (por defecto 14).
# Ojo: sin la MASTER_KEY del .env las claves guardadas no se pueden descifrar. La llave
# NO va en el respaldo: guárdala aparte, en un gestor de claves.
# Los PDF no se respaldan: se vuelven a bajar de Previred. Con Postgres usa pg_dump en su lugar.
set -eu
umask 077
RAIZ=$(cd "$(dirname "$0")/.." && pwd)
DESTINO=${RESPALDO_DIR:-$RAIZ/respaldos}
DIAS=${RESPALDO_DIAS:-14}
FECHA=$(TZ=America/Santiago date +%F)
mkdir -p "$DESTINO"
cd "$RAIZ"
docker compose exec -T worker python -c "
import sqlite3
o = sqlite3.connect('/app/data/previred.db'); d = sqlite3.connect('/app/data/respaldo.tmp')
o.backup(d); d.close(); o.close()"
# Se crea dentro del contenedor (sin el umask de aquí): dejarlo solo para quien corre el respaldo.
chown "$(id -u):$(id -g)" data/respaldo.tmp && chmod 600 data/respaldo.tmp
mv data/respaldo.tmp "$DESTINO/previred-db-$FECHA.sqlite"
find "$DESTINO" -name 'previred-db-*' -type f -mtime +"$DIAS" -delete
