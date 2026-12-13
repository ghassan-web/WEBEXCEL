"""
FastAPI entry point — IndonesiaRe RU Claims (OS Claims Hub) API
Run: uvicorn app.main:app --reload --port 8000
"""
import logging
<<<<<<< Updated upstream
=======
import os

>>>>>>> Stashed changes
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
<<<<<<< Updated upstream
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from .models.database import engine, fsi_engine, FSI_DB_SCHEMA, FSI_OSCLN_TABLE
from .routers import compare_router, master_router, oscln_router
=======
from sqlalchemy.exc import (
    InterfaceError as SQLAlchemyInterfaceError,
    OperationalError as SQLAlchemyOperationalError,
    SQLAlchemyError,
)

from .core.auth_cookies import ACCESS_COOKIE, REFRESH_COOKIE
from .models.database import (
    FSI_DB_SCHEMA,
    FSI_OSCLN_TABLE,
    engine,
    fsi_engine,
)
from .routers import auth_router, compare_router, master_router, oscln_router
>>>>>>> Stashed changes

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="IndonesiaRe RU Claims API",
    description="Backend API untuk OS Claims Hub (Upload, Mapping, Master Data, Customize Matching OSCLN, dan Auth/RBAC)",
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)


def _load_cors_origins() -> list[str]:
    raw = os.getenv("FRONTEND_ORIGINS") or os.getenv("CORS_ORIGINS") or ""
    defaults = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    parsed: list[str] = []
    seen: set[str] = set()
    for item in (raw.split(",") if raw.strip() else defaults):
        cleaned = item.strip().rstrip("/")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            parsed.append(cleaned)
    return parsed


origins = _load_cors_origins()


@app.on_event("shutdown")
def shutdown_event():
    try:
        engine.dispose()
        if fsi_engine is not None and fsi_engine is not engine:
            fsi_engine.dispose()
    except Exception as exc:
        logger.warning("Failed disposing DB engines on shutdown: %s", exc)


@app.middleware("http")
async def protect_cookie_requests(request: Request, call_next):
    """Reject cross-origin writes carrying browser session cookies (anti-CSRF)."""
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and (
        ACCESS_COOKIE in request.cookies
        or REFRESH_COOKIE in request.cookies
        or "access_token" in request.cookies
    ):
        origin = request.headers.get("origin")
        own_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
        if not origin or origin.rstrip("/") not in {*origins, own_origin}:
            return JSONResponse(
                status_code=403, content={"detail": "Origin tidak diizinkan."}
            )
    return await call_next(request)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(SQLAlchemyOperationalError)
@app.exception_handler(SQLAlchemyInterfaceError)
async def sqlalchemy_connection_error_handler(request: Request, exc: Exception):
    raw_msg = str(getattr(exc, "orig", exc)).splitlines()[0]
    logger.error("[DB_UNAVAILABLE] %s %s -> %s", request.method, request.url.path, raw_msg)
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "Koneksi ke server database terputus atau timeout. "
                "Pastikan VPN/jaringan database aktif lalu coba lagi sesaat."
            ),
            "error_type": "database_connection_error",
        },
    )


# ── Register routers ──
app.include_router(auth_router)
app.include_router(compare_router)
app.include_router(master_router)
app.include_router(oscln_router)


@app.exception_handler(OperationalError)
async def database_connection_error_handler(request: Request, exc: OperationalError):
    logger.error(
        "Database connection failed; returning service unavailable.",
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return JSONResponse(
        status_code=503,
        content={
            "detail": "Database unavailable. Check PostgreSQL connectivity and configuration."
        },
    )


@app.get("/", tags=["health"])
def root():
    return {"status": "ok", "message": "IndonesiaRe RU Claims API is running"}


@app.get("/health", tags=["health"])
def health(response: Response):
    fsi_status = "not_configured"
    if fsi_engine is not None:
        try:
            with fsi_engine.connect() as fsi_conn:
                fsi_conn.execute(text("SELECT 1")).scalar_one()
            fsi_status = "connected"
        except SQLAlchemyError:
            logger.warning("FSI DB health check failed")
            fsi_status = "disconnected"

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
    except SQLAlchemyError:
        logger.exception("Database health check failed")
        response.status_code = 503
        return {
            "status": "unhealthy",
            "database": "disconnected",
            "fsi_database": fsi_status,
        }
    return {
        "status": "healthy",
        "database": "connected",
        "fsi_database": fsi_status,
        "fsi_source": f"{FSI_DB_SCHEMA}.{FSI_OSCLN_TABLE}",
    }
