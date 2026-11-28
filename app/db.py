"""Modelos de base de datos.

Cliente   = una app que usa la API (ej. tu sistema de RR.HH. o tu ERP).
Conexion  = credenciales de Previred de un usuario final, cifradas.
Trabajo   = una tarea para el robot (validar login, descargar planilla, certificados).
TokenConexion = token de un solo uso para abrir la ventana "Conectar con Previred".
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint, create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import DATABASE_URL


def _id(prefijo: str):
    return lambda: f"{prefijo}_{uuid.uuid4().hex[:20]}"


def ahora() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Cliente(Base):
    __tablename__ = "clientes"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id("cli"))
    nombre: Mapped[str] = mapped_column(String)
    api_key_hash: Mapped[str] = mapped_column(String, unique=True, index=True)
    redirect_uris: Mapped[list] = mapped_column(JSON, default=list)
    # Secreto para firmar webhooks, cifrado con MASTER_KEY (hay que poder leerlo para firmar).
    webhook_secreto_cifrado: Mapped[str | None] = mapped_column(Text, nullable=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)


class Conexion(Base):
    __tablename__ = "conexiones"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id("con"))
    cliente_id: Mapped[str] = mapped_column(ForeignKey("clientes.id"), index=True)
    rut_usuario: Mapped[str] = mapped_column(String)  # solo para mostrar; la clave va cifrada
    # Empresa en la que entra el robot cuando el usuario administra varias (None = la única que tenga).
    rut_empresa: Mapped[str | None] = mapped_column(String, nullable=True)
    credenciales_cifradas: Mapped[str | None] = mapped_column(Text, nullable=True)
    # pendiente | activa | error_login | revocada
    estado: Mapped[str] = mapped_column(String, default="pendiente")
    ultimo_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)


class Trabajo(Base):
    __tablename__ = "trabajos"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id("job"))
    cliente_id: Mapped[str] = mapped_column(ForeignKey("clientes.id"), index=True)
    conexion_id: Mapped[str] = mapped_column(ForeignKey("conexiones.id"), index=True)
    # validar_login | planilla | certificado_trabajador
    tipo: Mapped[str] = mapped_column(String)
    parametros: Mapped[dict] = mapped_column(JSON, default=dict)
    # en_cola | procesando | listo | error | expirado (archivos borrados tras RETENCION_DIAS)
    estado: Mapped[str] = mapped_column(String, default="en_cola", index=True)
    archivos: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    webhook_url: Mapped[str | None] = mapped_column(String, nullable=True)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)


class Grupo(Base):
    """Conjunto de trabajadores con nombre: un edificio, una obra, una faena…"""
    __tablename__ = "grupos"
    __table_args__ = (UniqueConstraint("conexion_id", "nombre", name="uq_grupo_nombre"),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id("grp"))
    cliente_id: Mapped[str] = mapped_column(ForeignKey("clientes.id"), index=True)
    conexion_id: Mapped[str] = mapped_column(ForeignKey("conexiones.id"), index=True)
    nombre: Mapped[str] = mapped_column(String)
    ruts: Mapped[list] = mapped_column(JSON, default=list)
    creado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora)
    actualizado: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=ahora, onupdate=ahora)


class TokenConexion(Base):
    __tablename__ = "tokens_conexion"
    token: Mapped[str] = mapped_column(String, primary_key=True)
    cliente_id: Mapped[str] = mapped_column(ForeignKey("clientes.id"))
    redirect_uri: Mapped[str] = mapped_column(String)
    state: Mapped[str | None] = mapped_column(String, nullable=True)
    expira: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    usado: Mapped[bool] = mapped_column(default=False)


_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
    # create_all no agrega columnas a tablas que ya existen: migraciones a mano, solo agregar.
    for tabla, columna, tipo in [("conexiones", "rut_empresa", "VARCHAR"),
                                 ("clientes", "webhook_secreto_cifrado", "TEXT")]:
        if columna not in {c["name"] for c in inspect(engine).get_columns(tabla)}:
            with engine.begin() as cx:
                cx.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}"))
