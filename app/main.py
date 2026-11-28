"""API de Previred.

Levantar:  uvicorn app.main:app --reload
Docs interactivas: http://localhost:8000/docs
"""
import html
import re
from datetime import timedelta
from typing import Literal
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, Form, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator, model_validator

from . import config
from .db import Cliente, Conexion, Grupo, SessionLocal, TokenConexion, Trabajo, ahora, init_db
from .limites import Limitador
from .rut import limpiar_rut
from .security import cifrar, hash_key, nuevo_secreto_webhook, nuevo_token, revisar_master_key
from .webhooks import UrlNoPermitida, validar_url

app = FastAPI(title="Previred API", version="0.2.0")
revisar_master_key()
init_db()

limite_api = Limitador(config.LIMITE_PETICIONES_POR_MINUTO, 60)
limite_conexiones = Limitador(config.LIMITE_CONEXIONES_POR_HORA, 3600)
limite_connect = Limitador(config.LIMITE_CONNECT_POR_HORA, 3600)

# La ventana /connect: solo estilos en línea, nada de scripts, y no se puede incrustar en otro sitio.
_CSP_CONNECT = "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"


@app.middleware("http")
async def encabezados_seguridad(request: Request, call_next):
    """Para quien no tenga un proxy que los ponga (y no estorban si lo tiene)."""
    r = await call_next(request)
    r.headers.setdefault("X-Content-Type-Options", "nosniff")
    r.headers.setdefault("X-Frame-Options", "DENY")
    r.headers.setdefault("Referrer-Policy", "no-referrer")
    path = request.url.path
    if path == "/connect":
        r.headers["Content-Security-Policy"] = _CSP_CONNECT
    if path == "/connect" or path.startswith("/v1/"):
        r.headers["Cache-Control"] = "no-store"
    return r

PERIODO_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


# ---------- dependencias ----------
def get_db():
    with SessionLocal() as s:
        yield s


def get_cliente(authorization: str = Header(..., description="Bearer pk_..."), s=Depends(get_db)) -> Cliente:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Usa el header Authorization: Bearer <api_key>")
    c = s.query(Cliente).filter_by(api_key_hash=hash_key(authorization[7:].strip())).first()
    if not c:
        raise HTTPException(401, "API key inválida")
    limite_api.revisar(c.id)
    return c


def _conexion_del_cliente(s, conexion_id: str, cliente: Cliente) -> Conexion:
    con = s.get(Conexion, conexion_id)
    if not con or con.cliente_id != cliente.id:
        raise HTTPException(404, "Conexión no encontrada")
    return con


def _crear_conexion(s, cliente_id: str, rut: str, clave: str, rut_empresa: str | None = None) -> tuple[Conexion, Trabajo]:
    con = Conexion(cliente_id=cliente_id, rut_usuario=rut, rut_empresa=rut_empresa,
                   credenciales_cifradas=cifrar({"rut": rut, "clave": clave}))
    s.add(con)
    s.flush()
    t = Trabajo(cliente_id=cliente_id, conexion_id=con.id, tipo="validar_login")
    s.add(t)
    s.commit()
    return con, t


# ---------- esquemas ----------
class ConexionIn(BaseModel):
    rut: str = Field(..., examples=["12.345.678-5"], description="RUT de la persona que entra a Previred")
    clave: str = Field(..., min_length=1)
    rut_empresa: str | None = Field(None, examples=["76.123.456-7"],
                                    description="Empresa a usar si la cuenta administra varias")

    @field_validator("rut")
    @classmethod
    def _rut(cls, v):
        return limpiar_rut(v)

    @field_validator("rut_empresa")
    @classmethod
    def _rut_empresa(cls, v):
        return limpiar_rut(v) if v else None


class ConexionOut(BaseModel):
    id: str
    rut_usuario: str
    rut_empresa: str | None = None
    estado: str
    ultimo_error: str | None = None


class LinkTokenIn(BaseModel):
    redirect_uri: str
    state: str | None = None


def _limpiar_lista(ruts: list[str]) -> list[str]:
    if len(ruts) > config.MAX_RUTS_POR_PEDIDO:
        raise ValueError(f"Máximo {config.MAX_RUTS_POR_PEDIDO} RUT por pedido")
    vistos, out = set(), []
    for r in ruts:
        r = limpiar_rut(r)
        if r not in vistos:
            vistos.add(r)
            out.append(r)
    return out


class GrupoIn(BaseModel):
    conexion_id: str
    nombre: str = Field(..., min_length=1, examples=["Torre Norte"])
    ruts: list[str] = Field(..., min_length=1)

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, v):
        return v.strip()

    @field_validator("ruts")
    @classmethod
    def _ruts(cls, v):
        return _limpiar_lista(v)


class GrupoUpdate(BaseModel):
    nombre: str | None = None
    ruts: list[str] | None = None

    @field_validator("ruts")
    @classmethod
    def _ruts(cls, v):
        if v is not None and not v:
            raise ValueError("El grupo debe tener al menos un RUT")
        return _limpiar_lista(v) if v else v


class GrupoOut(BaseModel):
    id: str
    conexion_id: str
    nombre: str
    ruts: list[str]


class CertificadosIn(BaseModel):
    """Formas de pedir certificados por trabajador:
    - solo `ruts`               -> esos RUT (1 o varios)
    - solo `grupo_id`           -> todo el grupo (ej. todo el edificio)
    - `grupo_id` + `ruts`       -> solo esos RUT del grupo (ej. 3 de los 5)
    """
    conexion_id: str
    tipo: Literal["planilla", "certificado_trabajador"]
    periodo: str = Field(..., examples=["2026-06"], description="AAAA-MM (o el mes inicial si hay periodo_hasta)")
    periodo_hasta: str | None = Field(None, examples=["2026-09"],
                                      description="Solo certificados: mes final del rango, en un mismo PDF")
    grupo_id: str | None = None
    ruts: list[str] = Field(default_factory=list)
    unir_pdf: bool = Field(True, description="Además de los PDF sueltos, entrega uno solo con todos")
    webhook_url: str | None = None

    @field_validator("periodo", "periodo_hasta")
    @classmethod
    def _periodo(cls, v):
        if v is not None and not PERIODO_RE.match(v):
            raise ValueError("El período debe ser AAAA-MM, ej. 2026-10")
        return v

    @field_validator("webhook_url")
    @classmethod
    def _webhook(cls, v):
        if not v:
            return None
        try:
            return validar_url(v)
        except UrlNoPermitida as e:
            raise ValueError(str(e)) from e

    @model_validator(mode="after")
    def _ruts(self):
        if self.periodo_hasta:
            if self.tipo != "certificado_trabajador":
                raise ValueError("periodo_hasta solo sirve para certificado_trabajador")
            if self.periodo_hasta < self.periodo:  # AAAA-MM se ordena bien como texto
                raise ValueError("periodo_hasta no puede ser anterior a periodo")
            if self.periodo_hasta == self.periodo:
                self.periodo_hasta = None
        if self.tipo == "certificado_trabajador":
            if not self.ruts and not self.grupo_id:
                raise ValueError("Indica 'ruts', 'grupo_id' o ambos")
            self.ruts = _limpiar_lista(self.ruts)
        return self


class TrabajoOut(BaseModel):
    id: str
    tipo: str
    estado: str
    grupo: str | None = None
    ruts: list[str] = []
    archivos: list[str]
    urls: list[str]
    pdf_unido: str | None = Field(None, description="URL del PDF con todos los certificados juntos")
    error: str | None = None


def _trabajo_out(t: Trabajo) -> TrabajoOut:
    p = t.parametros or {}
    base = f"/v1/trabajos/{t.id}/archivos/"
    unido = p.get("pdf_unido")
    return TrabajoOut(
        id=t.id, tipo=t.tipo, estado=t.estado, grupo=p.get("grupo"), ruts=p.get("ruts") or [],
        archivos=t.archivos or [], error=t.error,
        urls=[base + a for a in (t.archivos or [])],
        pdf_unido=base + unido if unido else None,
    )


# ---------- conexiones ----------
@app.post("/v1/conexiones", status_code=201, tags=["Conexiones"])
def crear_conexion(body: ConexionIn, cliente=Depends(get_cliente), s=Depends(get_db)):
    """Uso servidor-a-servidor (o para ti mismo). Para apps de terceros usa /v1/link-tokens + /connect."""
    limite_conexiones.revisar(cliente.id)
    con, t = _crear_conexion(s, cliente.id, body.rut, body.clave, body.rut_empresa)
    return {"conexion": ConexionOut.model_validate(con, from_attributes=True), "trabajo_validacion": t.id}


@app.get("/v1/conexiones/{conexion_id}", response_model=ConexionOut, tags=["Conexiones"])
def ver_conexion(conexion_id: str, cliente=Depends(get_cliente), s=Depends(get_db)):
    return _conexion_del_cliente(s, conexion_id, cliente)


@app.delete("/v1/conexiones/{conexion_id}", response_model=ConexionOut, tags=["Conexiones"])
def revocar_conexion(conexion_id: str, cliente=Depends(get_cliente), s=Depends(get_db)):
    """Borra las credenciales guardadas. La conexión queda 'revocada'."""
    con = _conexion_del_cliente(s, conexion_id, cliente)
    con.credenciales_cifradas, con.estado = None, "revocada"
    s.commit()
    return con


# ---------- ventana "Conectar con Previred" ----------
@app.post("/v1/link-tokens", status_code=201, tags=["Conectar con Previred"])
def crear_link_token(body: LinkTokenIn, cliente=Depends(get_cliente), s=Depends(get_db)):
    """La app del cliente pide un token y abre la URL devuelta en un popup."""
    if body.redirect_uri not in (cliente.redirect_uris or []):
        raise HTTPException(400, "redirect_uri no registrada para este cliente")
    tok = TokenConexion(
        token=nuevo_token(), cliente_id=cliente.id, redirect_uri=body.redirect_uri, state=body.state,
        expira=ahora() + timedelta(minutes=config.LINK_TOKEN_MINUTOS),
    )
    s.add(tok)
    s.commit()
    return {"link_token": tok.token, "url": f"{config.PUBLIC_URL}/connect?link_token={tok.token}", "expira": tok.expira}


def _token_valido(s, token: str) -> TokenConexion:
    tok = s.get(TokenConexion, token)
    if not tok or tok.usado:
        raise HTTPException(400, "Enlace inválido o ya usado")
    expira = tok.expira if tok.expira.tzinfo else tok.expira.replace(tzinfo=ahora().tzinfo)
    if expira < ahora():
        raise HTTPException(400, "El enlace expiró, vuelve a intentarlo desde la app")
    return tok


_PAGINA = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Conectar con Previred</title>
<style>
body{{font-family:system-ui,sans-serif;background:#f3f5f9;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}}
.card{{background:#fff;padding:32px;border-radius:14px;box-shadow:0 6px 24px #0001;width:100%;max-width:380px}}
h1{{font-size:20px;margin:0 0 6px}} p{{color:#555;font-size:14px;line-height:1.4}}
label{{display:block;font-size:13px;margin:14px 0 4px;color:#333}}
input{{width:100%;box-sizing:border-box;padding:11px;border:1px solid #ccd;border-radius:8px;font-size:15px}}
button{{margin-top:20px;width:100%;padding:12px;border:0;border-radius:8px;background:#0b5cad;color:#fff;font-size:15px;cursor:pointer}}
.err{{color:#b00020;font-size:14px}} small{{color:#777;display:block;margin-top:14px}}
</style></head><body><form class="card" method="post" action="/connect">
<h1>Conectar con Previred</h1>
<p><b>{cliente}</b> quiere descargar tus planillas y certificados de cotizaciones.</p>
{error}
<input type="hidden" name="link_token" value="{token}">
<label>Tu RUT (con el que entras a Previred)</label><input name="rut" placeholder="12.345.678-5" required>
<label>Clave Previred</label><input name="clave" type="password" required>
<label>RUT de la empresa (si administras más de una)</label><input name="rut_empresa" placeholder="76.123.456-7">
<button type="submit">Conectar</button>
<small>Tu clave se guarda cifrada y solo se usa para descargar documentos. Puedes revocar el acceso cuando quieras.</small>
</form></body></html>"""


@app.get("/connect", response_class=HTMLResponse, include_in_schema=False)
def pagina_conectar(link_token: str = Query(...), s=Depends(get_db)):
    tok = _token_valido(s, link_token)
    cliente = s.get(Cliente, tok.cliente_id)
    return _PAGINA.format(cliente=html.escape(cliente.nombre), token=html.escape(link_token), error="")


@app.post("/connect", include_in_schema=False)
def enviar_conectar(request: Request, link_token: str = Form(...), rut: str = Form(...), clave: str = Form(...),
                    rut_empresa: str = Form(""), s=Depends(get_db)):
    limite_connect.revisar(request.client.host if request.client else "?")
    tok = _token_valido(s, link_token)
    try:
        rut = limpiar_rut(rut)
        rut_empresa = limpiar_rut(rut_empresa) if rut_empresa.strip() else None
    except ValueError as e:
        cliente = s.get(Cliente, tok.cliente_id)
        return HTMLResponse(_PAGINA.format(
            cliente=html.escape(cliente.nombre), token=html.escape(link_token),
            error=f'<p class="err">{html.escape(str(e))}</p>'), status_code=400)
    limite_conexiones.revisar(tok.cliente_id)
    con, _ = _crear_conexion(s, tok.cliente_id, rut, clave, rut_empresa)
    tok.usado = True
    s.commit()
    params = {"conexion_id": con.id}
    if tok.state:
        params["state"] = tok.state
    sep = "&" if "?" in tok.redirect_uri else "?"
    return RedirectResponse(f"{tok.redirect_uri}{sep}{urlencode(params)}", status_code=303)


# ---------- grupos (edificios, obras, faenas…) ----------
def _grupo_del_cliente(s, grupo_id: str, cliente: Cliente) -> Grupo:
    g = s.get(Grupo, grupo_id)
    if not g or g.cliente_id != cliente.id:
        raise HTTPException(404, "Grupo no encontrado")
    return g


@app.post("/v1/grupos", response_model=GrupoOut, tags=["Grupos"])
def guardar_grupo(body: GrupoIn, response: Response, cliente=Depends(get_cliente), s=Depends(get_db)):
    """Crea el grupo, o lo reemplaza si ya existe uno con ese nombre en la conexión.
    Así puedes re-sincronizar desde un Excel sin duplicar."""
    con = _conexion_del_cliente(s, body.conexion_id, cliente)
    g = s.query(Grupo).filter_by(conexion_id=con.id, nombre=body.nombre).first()
    if g:
        g.ruts = body.ruts
        response.status_code = 200
    else:
        g = Grupo(cliente_id=cliente.id, conexion_id=con.id, nombre=body.nombre, ruts=body.ruts)
        s.add(g)
        response.status_code = 201
    s.commit()
    return g


@app.get("/v1/grupos", response_model=list[GrupoOut], tags=["Grupos"])
def listar_grupos(conexion_id: str, cliente=Depends(get_cliente), s=Depends(get_db)):
    con = _conexion_del_cliente(s, conexion_id, cliente)
    return s.query(Grupo).filter_by(conexion_id=con.id).order_by(Grupo.nombre).all()


@app.get("/v1/grupos/{grupo_id}", response_model=GrupoOut, tags=["Grupos"])
def ver_grupo(grupo_id: str, cliente=Depends(get_cliente), s=Depends(get_db)):
    return _grupo_del_cliente(s, grupo_id, cliente)


@app.patch("/v1/grupos/{grupo_id}", response_model=GrupoOut, tags=["Grupos"])
def editar_grupo(grupo_id: str, body: GrupoUpdate, cliente=Depends(get_cliente), s=Depends(get_db)):
    g = _grupo_del_cliente(s, grupo_id, cliente)
    if body.nombre is not None:
        nombre = body.nombre.strip()
        otro = s.query(Grupo).filter_by(conexion_id=g.conexion_id, nombre=nombre).first()
        if otro and otro.id != g.id:
            raise HTTPException(409, f"Ya existe un grupo llamado '{nombre}'")
        g.nombre = nombre
    if body.ruts is not None:
        g.ruts = body.ruts
    s.commit()
    return g


@app.delete("/v1/grupos/{grupo_id}", status_code=204, tags=["Grupos"])
def borrar_grupo(grupo_id: str, cliente=Depends(get_cliente), s=Depends(get_db)):
    s.delete(_grupo_del_cliente(s, grupo_id, cliente))
    s.commit()


# ---------- certificados ----------
@app.post("/v1/certificados", status_code=202, response_model=TrabajoOut, tags=["Certificados"])
def pedir_certificados(body: CertificadosIn, cliente=Depends(get_cliente), s=Depends(get_db)):
    con = _conexion_del_cliente(s, body.conexion_id, cliente)
    if con.estado in ("revocada", "error_login"):
        raise HTTPException(409, f"La conexión está en estado '{con.estado}'. Vuelve a conectar.")
    ruts, nombre_grupo = body.ruts, None
    if body.tipo == "certificado_trabajador" and body.grupo_id:
        g = _grupo_del_cliente(s, body.grupo_id, cliente)
        if g.conexion_id != con.id:
            raise HTTPException(400, "El grupo pertenece a otra conexión")
        nombre_grupo = g.nombre
        if ruts:
            fuera = [r for r in ruts if r not in g.ruts]
            if fuera:
                raise HTTPException(400, f"Estos RUT no están en el grupo '{g.nombre}': {', '.join(fuera)}")
        else:
            ruts = list(g.ruts)
    t = Trabajo(
        cliente_id=cliente.id, conexion_id=con.id, tipo=body.tipo, webhook_url=body.webhook_url,
        parametros={"periodo": body.periodo, "periodo_hasta": body.periodo_hasta, "ruts": ruts, "grupo": nombre_grupo, "unir_pdf": body.unir_pdf},
    )
    s.add(t)
    s.commit()
    return _trabajo_out(t)


@app.get("/v1/trabajos/{trabajo_id}", response_model=TrabajoOut, tags=["Certificados"])
def ver_trabajo(trabajo_id: str, cliente=Depends(get_cliente), s=Depends(get_db)):
    t = s.get(Trabajo, trabajo_id)
    if not t or t.cliente_id != cliente.id:
        raise HTTPException(404, "Trabajo no encontrado")
    return _trabajo_out(t)


@app.get("/v1/trabajos/{trabajo_id}/archivos/{nombre}", tags=["Certificados"])
def descargar_archivo(trabajo_id: str, nombre: str, cliente=Depends(get_cliente), s=Depends(get_db)):
    t = s.get(Trabajo, trabajo_id)
    permitidos = set(t.archivos or []) | {(t.parametros or {}).get("pdf_unido")} if t else set()
    if t and t.cliente_id == cliente.id and t.estado == "expirado":
        raise HTTPException(410, f"Los archivos se borran a los {config.RETENCION_DIAS} días; pide el certificado de nuevo")
    if not t or t.cliente_id != cliente.id or nombre not in permitidos:
        raise HTTPException(404, "Archivo no encontrado")
    return FileResponse(config.FILES_DIR / t.id / nombre, media_type="application/pdf", filename=nombre)


# ---------- webhooks ----------
@app.post("/v1/webhook-secreto", tags=["Webhooks"])
def rotar_secreto_webhook(cliente=Depends(get_cliente), s=Depends(get_db)):
    """Crea (o cambia) el secreto con que se firman tus webhooks. Se muestra solo esta vez.

    Cada aviso trae `X-Previred-Firma: t=<unix>,v1=<hex>`, con
    `v1 = HMAC-SHA256(secreto, f"{t}.{cuerpo}")`. Recalcúlalo, compáralo en tiempo
    constante y rechaza avisos con `t` de hace más de 5 minutos."""
    secreto, cifrado = nuevo_secreto_webhook()
    cliente.webhook_secreto_cifrado = cifrado
    s.commit()
    return {"webhook_secreto": secreto}


@app.get("/health", include_in_schema=False)
def health():
    return {"ok": True, "robot": config.ROBOT_MODE}
