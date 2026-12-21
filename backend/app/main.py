"""
FastAPI entry point - IndonesiaRe RU Claims (OS Claims Hub) API
Run: uvicorn app.main:app --reload --port 8000
"""
import json
import logging
import os
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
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


_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH, override=True)


def _load_cors_origins() -> list[str]:
    """Read allowed CORS origins from .env (FRONTEND_ORIGINS / CORS_ORIGINS)."""
    raw = (os.getenv("FRONTEND_ORIGINS") or os.getenv("CORS_ORIGINS") or "").strip()
    if not raw:
        return []

    items: list[str]
    if raw.startswith("[") and raw.endswith("]"):
        try:
            loaded = json.loads(raw)
            items = [str(v) for v in loaded] if isinstance(loaded, list) else raw.split(",")
        except json.JSONDecodeError:
            items = raw.strip("[]").split(",")
    else:
        items = raw.strip("\"'").split(",")

    seen: set[str] = set()
    parsed: list[str] = []
    for item in items:
        cleaned = item.strip().strip("\"'").rstrip("/")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            parsed.append(cleaned)
    return parsed


# Credentialed browser requests require exact, trusted origins configured in .env.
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
    """Reject cross-origin writes that would otherwise carry browser cookies."""
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and (
        ACCESS_COOKIE in request.cookies
        or REFRESH_COOKIE in request.cookies
        or "access_token" in request.cookies
    ):
        origin = (request.headers.get("origin") or "").strip().rstrip("/")
        scheme = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
        own_origin = f"{scheme}://{host}" if host else ""
        if not origin or origin not in {*origins, own_origin}:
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
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Origin", "X-Requested-With"],
    expose_headers=["Content-Disposition", "Content-Length", "X-Export-Row-Count", "X-Export-Truncated"],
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
