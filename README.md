# Previred API

API REST que descarga **certificados de cotizaciones previsionales** desde el portal de [Previred](https://www.previred.com) usando un robot (Playwright). La instalas en tu propio servidor y tu sistema (RR.HH., ERP, CRM o un script) pide los certificados por HTTP.

> **Proyecto independiente.** No tiene ninguna relación con Previred ni está respaldado por Previred. Cada usuario entra con **sus propias credenciales** y es responsable de cumplir los términos de uso del portal. Ver [Aviso legal](#aviso-legal).

```
 Tu sistema (RR.HH., ERP, CRM, script)
            │  HTTPS + API key
            ▼
 ┌──────────────────────┐      cola       ┌──────────────┐     Playwright     ┌──────────┐
 │  API (FastAPI)       │ ──────────────▶ │   Worker     │ ─────────────────▶ │ Previred │
 │  conexiones, grupos, │   (tabla de     │  (robot)     │   login + PDFs     └──────────┘
 │  trabajos, archivos  │    trabajos)    └──────────────┘
 └──────────────────────┘
       claves cifradas (Fernet)
```

**Qué hace**

- Certificado de cotizaciones **por trabajador**, de un mes o de un rango de meses en un mismo PDF.
- **Grupos** con nombre (un edificio, una obra, una faena): pides todo el grupo o solo algunos RUT, y además de los PDF sueltos recibes uno solo con todos juntos.
- Cuentas que **administran varias empresas**: cada conexión queda fija en una empresa.
- Ventana **"Conectar con Previred"** para que el usuario escriba su clave en tu servidor y nunca en la app de un tercero.
- Avisos por **webhook firmado** cuando termina un pedido.

**Estado (noviembre 2026).** El login y el certificado por trabajador están probados contra el portal real. La **planilla pagada** todavía no: sus selectores están marcados `TODO` y un pedido `tipo: "planilla"` termina en error diciendo cuáles faltan. Si Previred cambia su portal, el robot puede dejar de funcionar hasta que se actualicen los selectores (ver [Cómo es el portal](#cómo-es-el-portal)).

## Aviso legal

Esto no es asesoría legal. Antes de usarlo en serio, revísalo con un abogado.

- **Términos de Previred.** El robot entra al portal igual que una persona, con el RUT y la clave de quien lo usa. Revisa que el uso automatizado sea compatible con los términos del portal y con tu relación con Previred. No lo uses con credenciales de otra persona sin su autorización.
- **Datos personales.** Los certificados traen RUT, remuneraciones y cotizaciones de trabajadores. Quien instala y opera una copia es responsable de tratarlos conforme a la ley: en Chile, la Ley 19.628 y la **Ley 21.719**, vigente desde el 1 de diciembre de 2026. Eso incluye tener una base legal para tratarlos, guardarlos solo el tiempo necesario (`RETENCION_DIAS`) y protegerlos.
- **Sin garantías.** Se entrega "tal cual", según la [licencia MIT](LICENSE). Los autores no responden por bloqueos de cuentas, datos incorrectos ni ningún otro daño derivado de su uso.

## Instalar en un servidor (Docker)

Necesitas un servidor Linux con Docker y, para HTTPS, un dominio que apunte a él.

```bash
git clone https://github.com/Jostinkkk/previred-api.git
cd previred-api
cp .env.example .env
mkdir -p data && sudo chown 1000:1000 data     # el contenedor no corre como root
```

Edita `.env`:

```bash
MASTER_KEY=...          # genera una:  openssl rand -base64 32 | tr '+/' '-_'
ROBOT_MODE=previred
PUBLIC_URL=https://previred.tudominio.cl
COMPOSE_PROFILES=caddy  # Caddy incluido, con certificado HTTPS automático
DOMINIO=previred.tudominio.cl
```

Guarda la `MASTER_KEY` en un gestor de claves. Sin ella no se pueden leer las claves guardadas, ni siquiera tú.

```bash
docker compose up -d --build
docker compose exec api python -m scripts.crear_cliente "Mi sistema" --redirect-uri https://mi-sistema.cl/previred/callback
```

Ese último comando muestra **una sola vez** la API key (`pk_...`) y el secreto de webhooks (`whsec_...`) de tu sistema. Después revisa que `https://previred.tudominio.cl/docs` cargue.

**¿Ya tienes un proxy (Caddy, Traefik, nginx) en ese servidor?** No pongas `COMPOSE_PROFILES`. En su lugar pon `PROXY_NETWORK=<red de Docker de tu proxy>` y `PROXY_EXTERNAL=true`, y apunta tu proxy a `previred-api:8000` (ejemplo en [deploy/Caddyfile](deploy/Caddyfile)).

**Respaldo.** `sh deploy/respaldo.sh` copia la base SQLite a `./respaldos` (o a `RESPALDO_DIR`) y borra las copias de más de 14 días. Para que corra todos los días, mira [deploy/previred-respaldo.cron](deploy/previred-respaldo.cron).

**Actualizar.** `git pull && docker compose up -d --build`. La base se migra sola al arrancar.

## Desarrollo local

Necesita Python 3.12 (3.10 como mínimo).

```bash
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
playwright install chromium

cp .env.example .env                   # Windows: copy; pega una MASTER_KEY (el comando está en el archivo)
pytest -q                              # robot falso + robot real contra un Previred simulado
```

En Mac, el Python que trae el sistema (3.9) no sirve. Con [uv](https://docs.astral.sh/uv/) bajas uno sin tocar el del sistema: `uv venv --python 3.12 .venv` y luego `uv pip install --python .venv/bin/python -r requirements-dev.txt`.

Para levantarlo, usa dos terminales con el entorno activado:

```bash
uvicorn app.main:app --reload          # API, docs en http://localhost:8000/docs
python -m app.worker                   # worker
python -m scripts.crear_cliente "Local" --redirect-uri http://localhost:3000/callback
```

Con `ROBOT_MODE=fake` (el valor por defecto) el robot no toca Previred y entrega PDF de prueba. Úsalo para desarrollar tu integración.

## Uso de la API

La documentación interactiva está en `/docs`. Todas las llamadas llevan `Authorization: Bearer pk_...`.

```bash
# 1. Conectar una cuenta de Previred (el login se valida en segundo plano)
curl -X POST https://previred.tudominio.cl/v1/conexiones -H "Authorization: Bearer pk_..." \
     -H "Content-Type: application/json" -d '{"rut":"12.345.678-5","clave":"...","rut_empresa":"76.123.456-7"}'
#    rut = la persona que entra a Previred; rut_empresa solo si administra varias (una conexión por empresa)
#    Consulta GET /v1/conexiones/{id} hasta que diga "activa" (o "error_login")

# 2. Pedir certificados
curl -X POST https://previred.tudominio.cl/v1/certificados -H "Authorization: Bearer pk_..." \
     -H "Content-Type: application/json" \
     -d '{"conexion_id":"con_...","tipo":"certificado_trabajador","periodo":"2026-06","periodo_hasta":"2026-09","ruts":["11.111.111-1"]}'
#    periodo_hasta es opcional: rango de meses en un mismo PDF
#    webhook_url es opcional: https a una IP pública, te avisa al terminar

# 3. Consultar y descargar
curl https://previred.tudominio.cl/v1/trabajos/job_... -H "Authorization: Bearer pk_..."
#    trae "urls" (un PDF por trabajador) y "pdf_unido" (todos juntos)
```

Un trabajo pasa por `en_cola` → `procesando` → `listo` o `error`. Pasados `RETENCION_DIAS` (30 por defecto) los PDF se borran y el trabajo queda `expirado`. Descargarlo entonces responde 410 y hay que pedirlo de nuevo.

En un certificado, los meses sin cotizaciones pagadas simplemente no aparecen, sin error. Un certificado puede tener varias páginas.

### Grupos (edificios, obras, faenas)

Guarda una vez quién trabaja en cada lugar:

```bash
POST /v1/grupos  {"conexion_id":"con_...","nombre":"Torre Norte","ruts":["11.111.111-1", ... 5 RUT]}
POST /v1/grupos  {"conexion_id":"con_...","nombre":"Torre Sur","ruts":[... 2 RUT]}
```

Si mandas el mismo nombre otra vez, el grupo se actualiza y no se duplica. `GET /v1/grupos?conexion_id=...` los lista, y `PATCH` y `DELETE /v1/grupos/{id}` los editan o borran.

Después pides los certificados de cualquiera de estas formas:

| Quieres…                         | Mandas en `/v1/certificados`             |
|----------------------------------|------------------------------------------|
| Todo el grupo                    | `"grupo_id": "grp_..."`                  |
| Solo algunos (3 de los 5)        | `"grupo_id": "grp_...", "ruts": [3 RUT]` |
| Uno o varios RUT sueltos         | `"ruts": [...]`                          |

Si mandas un RUT que no pertenece al grupo, la API te dice cuál. Cuando hay más de un certificado, la respuesta trae `pdf_unido`, un solo PDF con todos en el orden pedido. Se desactiva con `"unir_pdf": false`.

**Desde Excel** (columnas `RUT` y `Edificio`). Este script de ejemplo sincroniza los grupos y baja un PDF unido por edificio (`--solo "Torre Norte"` para uno solo):

```bash
export PREVIRED_API_KEY=pk_...         # Windows: set
export PREVIRED_API_URL=https://previred.tudominio.cl   # por defecto http://localhost:8000
python -m scripts.descargar_desde_excel trabajadores.xlsx --periodo 2026-10 --conexion con_...
```

### Webhooks firmados

`POST /v1/webhook-secreto` entrega (o cambia) tu secreto `whsec_...`, y se muestra una sola vez. Cada aviso trae el encabezado `X-Previred-Firma: t=<unix>,v1=<hex>`, con `v1 = HMAC-SHA256(secreto, "<t>.<cuerpo>")`. Recalcula la firma, compárala en tiempo constante y descarta los avisos con `t` de más de 5 minutos:

```python
import hashlib, hmac, time

def firma_valida(secreto: str, encabezado: str, cuerpo: bytes) -> bool:
    partes = dict(p.split("=", 1) for p in encabezado.split(","))
    esperado = hmac.new(secreto.encode(), f"{partes['t']}.".encode() + cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(partes["v1"], esperado) and abs(time.time() - int(partes["t"])) < 300
```

Solo se aceptan URLs `https` a IP públicas, y no se siguen redirecciones. Para avisar a un servicio de tu propia red, nómbralo en `WEBHOOK_HOSTS_INTERNOS`. Aun con la firma, trata el aviso solo como una señal y confirma el estado con `GET /v1/trabajos/{id}`.

### Límites

Por defecto:

- 120 peticiones por minuto por API key.
- 20 conexiones nuevas por hora por cliente (cada una es un login en Previred).
- 20 envíos por hora por IP en `/connect`.
- 300 RUT por pedido.

Al pasarse, la API responde 429 con `Retry-After`. Los límites se cambian en `.env`.

## "Conectar con Previred" para apps de terceros

1. La app pide `POST /v1/link-tokens {redirect_uri, state}` con su API key. La `redirect_uri` tiene que estar registrada en su cliente.
2. Abre la `url` devuelta en un popup. El usuario escribe su RUT y su clave **en tu servidor**, nunca en la app del tercero.
3. Tu servidor redirige a `redirect_uri?conexion_id=con_...&state=...`. El enlace es de un solo uso y vence en 15 minutos.
4. La app guarda el `conexion_id` y lo usa en `/v1/certificados`. Nunca ve la clave.

## Seguridad

- Las claves de Previred se guardan **cifradas** con Fernet usando la `MASTER_KEY`. Las API keys se guardan solo como hash.
- Cada cliente ve únicamente sus propias conexiones, grupos y archivos.
- `DELETE /v1/conexiones/{id}` borra la clave guardada.
- Los PDF y las capturas de error se borran a los `RETENCION_DIAS`.
- La app pone sus propios encabezados de seguridad (CSP en `/connect`, `no-store` en `/v1`).

¿Encontraste una falla? Repórtala en privado, como explica [SECURITY.md](SECURITY.md). No abras un issue público.

## Cómo es el portal

El robot real (`ROBOT_MODE=previred`) sabe dónde hacer clic gracias al diccionario `SELECTORES` de [app/robot/previred.py](app/robot/previred.py). Para grabar selectores nuevos:

```bash
playwright codegen --target python --lang es-CL https://www.previred.com
```

Ojo: codegen escribe en el código **todo lo que tecleas, incluida la clave**. Bórrala antes de copiar o compartir lo grabado.

Con `HEADLESS=false` ves el navegador mientras trabaja. Si algo falla, se guardan en `data/archivos/<trabajo>/` una captura `error_*.png` y el HTML de la página (`error_*.html`), o `error_*.htm` si Previred devolvió una página de error en vez del PDF. **Esas capturas pueden traer datos reales**: no las subas a un issue sin borrarlos antes.

Lo que se aprendió del portal (noviembre 2026):

- **Login**: portada → "Ingresar Aquí" → RUT (sin puntos ni guion) y contraseña → INGRESAR. Se entra con el **RUT de la persona**, no con el de la empresa.
- **Perfil**: después aparece una pantalla con tarjetas (Casa Particular, Independientes, Empresas…), y que aparezca significa que el login funcionó. La tarjeta es `<li id="empresa">` y "Ingresar" es un `<span>` que **solo se ve al pasar el mouse**, así que el robot hace hover y luego clic.
- **Varias empresas**: si el usuario administra más de una, aparece el "Administrador de Empresas". Es una tabla con un botón Ingresar por fila (`button.ingresar` con id `empresa#<RUT sin DV>#00#true`) y también un botón **Eliminar empresa**. El robot solo apunta al Ingresar de la fila pedida. Sin `rut_empresa` y con varias empresas, el trabajo falla diciendo cuáles hay.
- **Clave mala**: aparece la página "USUARIO O CLAVE INCORRECTA" con un link REINTENTAR, y la conexión queda en `error_login`. La caída del portal ("En estos Momentos no lo podemos Atender") usa la misma página, pero se trata como un error reintentable.
- **Certificado de cotizaciones**: Remuneraciones → Imprimir Documentos → Certificados de Cotizaciones. Luego:
  1. Tipo de consulta `#seleccion_certificado` = "1" (por trabajador).
  2. RUT en `#web_rut2` → "Agregar RUT".
  3. Período desde `#web_mesR0`/`#web_anoR0` hasta `#web_mesR1`/`#web_anoR1`.
  4. "Imprimir Certificado".
- **Los PDF no se descargan**: el botón hace un POST a `CtrlPdf` y Previred muestra el PDF en una ventana emergente. Volver a pedir esa URL por GET da una página de error, así que el robot intercepta las respuestas del POST original.
- **Más de una petición a `CtrlPdf`**: la primera responde solo el texto `/CtrlPdf` y el PDF llega en otra. El robot espera la que empieza con `%PDF`. Si no llega, deja `error_*_peticiones.txt` con la secuencia de peticiones.

## Contribuir

- Los tests nunca tocan el Previred real: usan el robot falso o un servidor local que imita al portal ([tests/test_previred_pdf.py](tests/test_previred_pdf.py)). Mantenlo así. No hagas pruebas en bucle contra el portal.
- No subas RUT, nombres, claves ni capturas reales en código, tests, issues ni pull requests. Usa RUT ficticios (por ejemplo `12.345.678-5`).
- El robot **nunca** debe hacer clic en botones que cambian algo en Previred (eliminar empresas, pagar, declarar). Solo lee y descarga.
- `pytest -q` tiene que pasar. GitHub Actions lo corre en cada pull request.

Pendiente, si quieres ayudar:

- Planilla pagada: grabar `menu_planillas_pagadas`, `select_periodo`, `boton_buscar` y `boton_descargar`.
- Reutilizar la sesión del navegador por conexión, para no hacer login en cada trabajo.
- Postgres y una cola en Redis para más volumen (el worker ya soporta varios procesos con Postgres).
- Bitácora de quién descargó qué.

## Estructura

```
app/main.py            API y ventana /connect
app/worker.py          procesa la cola
app/robot/previred.py  robot real (selectores aquí)
app/robot/fake.py      robot de prueba
app/db.py              modelos y migraciones simples
app/security.py        cifrado, API keys y secretos de webhook
app/webhooks.py        avisos firmados, solo a IP públicas
app/limites.py         límite de intentos
app/limpieza.py        borra PDFs viejos (RETENCION_DIAS)
scripts/               crear cliente, ejemplo de descarga desde Excel
deploy/                Caddyfile y respaldo
tests/                 pruebas (sin tocar Previred)
```

## Licencia

[MIT](LICENSE).
