"""
FastAPI entry point - IndonesiaRe RU Claims (OS Claims Hub) API
Run: uvicorn app.main:app --reload --port 8000
"""
import json
import logging
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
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
    load_dotenv(_ENV_PATH, override=False)
else:
    load_dotenv(override=False)


def _normalize_origin(value: str) -> str:
    """Normalize origin string to exact browser Origin format (scheme://host[:port])."""
    cleaned = value.strip().strip("\"'").strip()
    if not cleaned:
        return ""
    if cleaned == "*":
        return "*"
    parsed = urlsplit(cleaned)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
    return cleaned.rstrip("/")


def _load_cors_origins() -> tuple[list[str], str | None]:
    """
    Read allowed CORS origins from environment / .env.
    Supports http:// and https:// origins, comma/semicolon/newline lists,
    quoted values, JSON arrays, wildcard (*), and optional CORS_ORIGIN_REGEX.
    """
    raw = ""
    for env_key in (
        "FRONTEND_ORIGINS",
        "CORS_ORIGINS",
        "ALLOWED_ORIGINS",
        "FRONTEND_ORIGIN",
        "CORS_ORIGIN",
        "FRONTEND_URL",
    ):
        val = (os.getenv(env_key) or "").strip()
        if val:
            raw = val
            break

    origin_regex = (
        os.getenv("CORS_ORIGIN_REGEX") or os.getenv("FRONTEND_ORIGIN_REGEX") or ""
    ).strip().strip("\"'") or None

    if not raw:
        return [], origin_regex

    items: list[str]
    stripped_raw = raw.strip()
    if stripped_raw.startswith("[") and stripped_raw.endswith("]"):
        try:
            loaded = json.loads(stripped_raw)
            items = [str(v) for v in loaded] if isinstance(loaded, list) else re.split(r"[,;\n]+", stripped_raw.strip("[]"))
        except json.JSONDecodeError:
            items = re.split(r"[,;\n]+", stripped_raw.strip("[]"))
    else:
        items = re.split(r"[,;\n]+", stripped_raw.strip("\"'"))

    seen: set[str] = set()
    parsed_origins: list[str] = []
    allow_all = False
    for item in items:
        normalized = _normalize_origin(item)
        if not normalized:
            continue
        if normalized == "*":
            allow_all = True
            continue
        if normalized not in seen:
            seen.add(normalized)
            parsed_origins.append(normalized)

    if allow_all and not origin_regex:
        origin_regex = r"^https?://.+$"

    return parsed_origins, origin_regex


# Credentialed browser requests require exact, trusted origins configured in env/.env.
origins, origin_regex = _load_cors_origins()
_compiled_origin_regex = re.compile(origin_regex) if origin_regex else None


def _is_origin_allowed(origin: str, own_origin: str) -> bool:
    if not origin:
        return False
    normalized = _normalize_origin(origin)
    if normalized in origins or (own_origin and normalized == _normalize_origin(own_origin)):
        return True
    if _compiled_origin_regex is not None and _compiled_origin_regex.fullmatch(normalized):
        return True
    return False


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
        origin = (request.headers.get("origin") or "").strip()
        scheme = (request.headers.get("x-forwarded-proto") or request.url.scheme).split(",")[0].strip()
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
        own_origin = f"{scheme}://{host}" if host else ""
        if not _is_origin_allowed(origin, own_origin):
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
    allow_origin_regex=origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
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
