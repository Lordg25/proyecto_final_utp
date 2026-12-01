import logging
import os
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("incidencias-api")

INSTANCE_NAME = os.getenv("INSTANCE_NAME", "api-local")
DB_HOST = os.getenv("DB_HOST", "db")
DB_PORT = int(os.getenv("DB_PORT", "5432"))
DB_NAME = os.getenv("DB_NAME", "incidencias_db")
DB_USER = os.getenv("DB_USER", "admin")
DB_PASSWORD = os.getenv("DB_PASSWORD", "admin123")


@contextmanager
def get_db_connection():
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        connect_timeout=3,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(max_retries: int = 15, delay_seconds: float = 1.0) -> None:
    query = """
    CREATE TABLE IF NOT EXISTS incidencias (
        id SERIAL PRIMARY KEY,
        titulo VARCHAR(200) NOT NULL,
        descripcion TEXT NOT NULL,
        prioridad VARCHAR(20) NOT NULL DEFAULT 'media',
        estado VARCHAR(30) NOT NULL DEFAULT 'abierto',
        creado_en TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """
    for attempt in range(1, max_retries + 1):
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_xact_lock(987654);")
                    cur.execute(query)
            logger.info("[%s] Tabla 'incidencias' verificada/creada en PostgreSQL.", INSTANCE_NAME)
            return
        except psycopg2.Error as exc:
            logger.warning(
                "[%s] Intento %d/%d conectando a PostgreSQL falló: %s",
                INSTANCE_NAME,
                attempt,
                max_retries,
                exc,
            )
            if attempt == max_retries:
                raise
            time.sleep(delay_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


STATIC_DIR = Path(__file__).parent / "static"
DASHBOARD_PATH = STATIC_DIR / "index.html"

app = FastAPI(
    title="API de Gestión de Incidencias TI",
    description="Microservicio REST conectado a PostgreSQL con balanceo de carga en Nginx.",
    version="1.0.0",
    lifespan=lifespan,
    swagger_ui_parameters={"defaultModelsExpandDepth": -1, "docExpansion": "list"},
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard_ui():
    return HTMLResponse(
        content=DASHBOARD_PATH.read_text(encoding="utf-8"),
        headers={"X-Instance-Name": INSTANCE_NAME},
    )


class IncidenciaCreate(BaseModel):
    titulo: str = Field(..., min_length=1, max_length=200, examples=["Falla de red en laboratorio 2"])
    descripcion: str = Field(..., min_length=1, examples=["Los equipos no obtienen dirección IP por DHCP"])
    prioridad: str = Field(default="media", min_length=1, max_length=20, examples=["alta"])
    estado: str = Field(default="abierto", min_length=1, max_length=30, examples=["abierto"])


class IncidenciaUpdateEstado(BaseModel):
    estado: str = Field(..., min_length=1, max_length=30, examples=["en_proceso"])


def serializar_incidencia(row: dict) -> dict:
    return {
        "id": row["id"],
        "titulo": row["titulo"],
        "descripcion": row["descripcion"],
        "prioridad": row["prioridad"],
        "estado": row["estado"],
        "creado_en": row["creado_en"].isoformat() if row["creado_en"] else None,
    }


@app.exception_handler(HTTPException)
async def custom_http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "instancia": INSTANCE_NAME,
            "error": exc.detail,
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "instancia": INSTANCE_NAME,
            "error": "Datos de entrada inválidos",
            "detalles": exc.errors(),
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    logger.exception("[%s] Error interno no controlado", INSTANCE_NAME)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "instancia": INSTANCE_NAME,
            "error": "Error interno del servidor",
            "detalle": str(exc),
        },
    )


@app.get("/health")
def health_check():
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()
        return {
            "status": "ok",
            "instancia": INSTANCE_NAME,
            "db": "conectada",
        }
    except psycopg2.Error as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "error",
                "instancia": INSTANCE_NAME,
                "db": "desconectada",
                "detalle": str(exc),
            },
        )


@app.post("/incidencias", status_code=status.HTTP_201_CREATED)
def crear_incidencia(payload: IncidenciaCreate):
    query = """
    INSERT INTO incidencias (titulo, descripcion, prioridad, estado)
    VALUES (%s, %s, %s, %s)
    RETURNING id, titulo, descripcion, prioridad, estado, creado_en;
    """
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                query,
                (payload.titulo, payload.descripcion, payload.prioridad, payload.estado),
            )
            nueva = cur.fetchone()

    return {
        "instancia": INSTANCE_NAME,
        "mensaje": "Incidencia registrada correctamente",
        "incidencia": serializar_incidencia(nueva),
    }


@app.get("/incidencias")
def listar_incidencias():
    query = """
    SELECT id, titulo, descripcion, prioridad, estado, creado_en
    FROM incidencias
    ORDER BY id DESC;
    """
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query)
            filas = cur.fetchall()

    incidencias = [serializar_incidencia(f) for f in filas]
    return {
        "instancia": INSTANCE_NAME,
        "total": len(incidencias),
        "incidencias": incidencias,
    }


@app.get("/incidencias/{id}")
def obtener_incidencia(id: int):
    query = """
    SELECT id, titulo, descripcion, prioridad, estado, creado_en
    FROM incidencias
    WHERE id = %s;
    """
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (id,))
            fila = cur.fetchone()

    if not fila:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incidencia con id {id} no encontrada",
        )

    return {
        "instancia": INSTANCE_NAME,
        "incidencia": serializar_incidencia(fila),
    }


@app.patch("/incidencias/{id}")
def actualizar_estado_incidencia(id: int, payload: IncidenciaUpdateEstado):
    query = """
    UPDATE incidencias
    SET estado = %s
    WHERE id = %s
    RETURNING id, titulo, descripcion, prioridad, estado, creado_en;
    """
    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, (payload.estado, id))
            actualizada = cur.fetchone()

    if not actualizada:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incidencia con id {id} no encontrada",
        )

    return {
        "instancia": INSTANCE_NAME,
        "mensaje": "Estado de incidencia actualizado correctamente",
        "incidencia": serializar_incidencia(actualizada),
    }


@app.delete("/incidencias/{id}")
def eliminar_incidencia(id: int):
    query = "DELETE FROM incidencias WHERE id = %s RETURNING id;"
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, (id,))
            eliminada = cur.fetchone()

    if not eliminada:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incidencia con id {id} no encontrada",
        )

    return {
        "instancia": INSTANCE_NAME,
        "mensaje": "Incidencia eliminada correctamente",
        "id_eliminado": id,
    }
