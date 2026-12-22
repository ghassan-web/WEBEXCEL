import os
import re
import time
from pathlib import Path
from urllib.parse import quote_plus

import psycopg2
from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
if _ENV_PATH.exists():
    load_dotenv(_ENV_PATH, override=False)
else:
    load_dotenv(override=False)


def get_database_url() -> str:
    """
    Kembalikan connection URI PostgreSQL utama dalam bentuk string
    (dipakai konsisten oleh SQLAlchemy engine maupun Alembic env.py).
    """
    raw_url = (os.getenv("DATABASE_URL") or os.getenv("POSTGRE_DB_URL") or "").strip()
    if raw_url:
        if raw_url.startswith("postgresql://"):
            return raw_url.replace("postgresql://", "postgresql+psycopg2://", 1)
        return raw_url

    host = (os.getenv("DB_HOST") or "localhost").strip()
    port = (os.getenv("DB_PORT") or "5432").strip()
    database = (os.getenv("DB_DATABASE") or os.getenv("DB_NAME") or "postgres").strip()
    username = (os.getenv("DB_USERNAME") or os.getenv("DB_USER") or "postgres").strip()
    password = os.getenv("DB_PASSWORD") or ""
    safe_pwd = quote_plus(password) if password else ""
    return f"postgresql+psycopg2://{username}:{safe_pwd}@{host}:{port}/{database}"


def _attach_resilient_connect_listener(target_engine, label: str) -> None:
    """Auto-retry ringan untuk blip OpenVPN & buang stale connection dari pool."""
    if target_engine is None:
        return

    transient_markers = (
        "timeout expired",
        "timed out",
        "could not connect",
        "connection refused",
        "network is unreachable",
        "host is unreachable",
        "server closed the connection unexpectedly",
        "ssl syscall error",
        "eof detected",
        "broken pipe",
    )

    @event.listens_for(target_engine, "do_connect")
    def _do_connect_with_retry(dialect, conn_rec, cargs, cparams):
        max_attempts = 3
        backoff_delays = (0.5, 1.5)
        for attempt in range(1, max_attempts + 1):
            try:
                return dialect.connect(*cargs, **cparams)
            except (psycopg2.OperationalError, psycopg2.InterfaceError) as err:
                msg = str(err).lower()
                if not any(m in msg for m in transient_markers) or attempt >= max_attempts:
                    raise
                delay = backoff_delays[min(attempt - 1, len(backoff_delays) - 1)]
                print(f"[DB-RETRY] {label} attempt {attempt}/{max_attempts} gagal, retry {delay}s...")
                time.sleep(delay)

    @event.listens_for(target_engine, "handle_error")
    def _mark_vpn_disconnect(exception_context):
        orig = getattr(exception_context, "original_exception", None)
        if orig is None:
            return
        msg = str(orig).lower()
        if isinstance(orig, (psycopg2.InterfaceError, psycopg2.OperationalError)) and any(
            tok in msg
            for tok in (
                "connection already closed",
                "closed the connection",
                "server closed the connection",
                "connection not open",
                "terminating connection",
                "idle-in-transaction timeout",
                "ssl syscall",
                "eof detected",
                "broken pipe",
                "timeout expired",
            )
        ):
            exception_context.is_disconnect = True


db_schema = os.getenv("DB_SCHEMA", "").strip()
if db_schema and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", db_schema):
    raise RuntimeError("DB_SCHEMA must be a valid PostgreSQL schema name.")

WEBOS_SCHEMA = db_schema or "public"
RESULT_SCHEMA = os.getenv("RESULT_SCHEMA", "").strip() or WEBOS_SCHEMA
if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", RESULT_SCHEMA):
    raise RuntimeError("RESULT_SCHEMA must be a valid PostgreSQL schema name.")


def _validated_identifier(env_name: str, default: str) -> str:
    value = os.getenv(env_name, default).strip() or default
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", value):
        raise RuntimeError(f"{env_name} must be a valid PostgreSQL identifier.")
    return value


WEBOS_TABLES = {
    "header_library": _validated_identifier("WEBOS_HEADER_LIBRARY_TABLE", "webos_header_library"),
    "master_class_code": _validated_identifier("WEBOS_CLASS_CODE_TABLE", "webos_master_class_code"),
    "master_field": _validated_identifier("WEBOS_MASTER_FIELD_TABLE", "webos_master_field"),
    "mapping_cedant": _validated_identifier("WEBOS_MAPPING_CEDANT_TABLE", "webos_master_mapping_column_cedant"),
    "mapping_infopack": _validated_identifier("WEBOS_MAPPING_INFOPACK_TABLE", "webos_master_mapping_column_infopack"),
    "oscedant_code": _validated_identifier("WEBOS_OSCEDANT_CODE_TABLE", "webos_master_oscedant_code"),
    "raw_rows": _validated_identifier("WEBOS_RAW_ROWS_TABLE", "webos_raw_rows"),
    "upload_batch": _validated_identifier("WEBOS_UPLOAD_BATCH_TABLE", "webos_upload_batch"),
    "upload_table": _validated_identifier("WEBOS_UPLOAD_TABLE", "webos_upload_table"),
}


def webos_table(key: str) -> str:
    return f"{WEBOS_SCHEMA}.{WEBOS_TABLES[key]}"


connect_timeout = int(os.getenv("DB_CONNECT_TIMEOUT", "20").strip() or "20")
options_parts = [
    "-c tcp_keepalives_idle=30",
    "-c tcp_keepalives_interval=10",
    "-c tcp_keepalives_count=6",
]
if db_schema:
    options_parts.insert(0, f"-c search_path={db_schema},public")

connect_args = {
    "application_name": (os.getenv("DB_APPLICATION_NAME") or "IndonesiaRe - OS Claims")[:63],
    "connect_timeout": connect_timeout,
    "keepalives": 1,
    "keepalives_idle": 60,
    "keepalives_interval": 10,
    "keepalives_count": 6,
    "options": " ".join(options_parts),
}

DATABASE_URL = get_database_url()
DB_MODE = "postgresql"
DB_LAST_ERROR = None

engine = create_engine(
    DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_size=int(os.getenv("DB_POOL_SIZE") or 10),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW") or 15),
    pool_recycle=1800,
    pool_use_lifo=True,
    connect_args=connect_args,
)
_attach_resilient_connect_listener(engine, "primary-db")

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ── Secondary PostgreSQL connection: fsi_db (schema clickhouse -> oscln) ──────
FSI_DATABASE_URL = os.getenv("FSI_DATABASE_URL", "").strip()
FSI_DB_SCHEMA = os.getenv("FSI_DB_SCHEMA", "clickhouse").strip() or "clickhouse"
FSI_OSCLN_TABLE = os.getenv("FSI_OSCLN_TABLE", "oscln").strip() or "oscln"

if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", FSI_DB_SCHEMA):
    raise RuntimeError("FSI_DB_SCHEMA must be a valid PostgreSQL schema name.")
if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", FSI_OSCLN_TABLE):
    raise RuntimeError("FSI_OSCLN_TABLE must be a valid PostgreSQL table name.")

if not FSI_DATABASE_URL:
    fsi_host = os.getenv("FSI_DB_HOST", "").strip()
    fsi_database = os.getenv("FSI_DB_DATABASE", "").strip()
    if fsi_host or fsi_database:
        fsi_port = os.getenv("FSI_DB_PORT", os.getenv("DB_PORT", "5432")).strip()
        fsi_username = os.getenv("FSI_DB_USERNAME", os.getenv("DB_USERNAME", "")).strip()
        fsi_password = os.getenv("FSI_DB_PASSWORD", os.getenv("DB_PASSWORD", "")).strip()
        FSI_DATABASE_URL = URL.create(
            "postgresql+psycopg2",
            username=fsi_username or None,
            password=fsi_password or None,
            host=fsi_host or os.getenv("DB_HOST", "").strip() or "localhost",
            port=int(fsi_port) if fsi_port.isdigit() else 5432,
            database=fsi_database or "fsi_db",
        )

if FSI_DATABASE_URL:
    fsi_connect_args = {
        "application_name": "IndonesiaRe - OS Claims (fsi_db)",
        "connect_timeout": 10,
        "options": f"-c search_path={FSI_DB_SCHEMA},public",
    }
    fsi_engine = create_engine(
        FSI_DATABASE_URL,
        echo=False,
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_use_lifo=True,
        connect_args=fsi_connect_args,
    )
    _attach_resilient_connect_listener(fsi_engine, "fsi-db")
    FsiSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=fsi_engine)
else:
    # Single-DB fallback: jika fsi_db adalah database utama itu sendiri
    fsi_engine = engine
    FsiSessionLocal = SessionLocal


def get_fsi_db():
    if FsiSessionLocal is None:
        yield None
        return
    db = FsiSessionLocal()
    try:
        yield db
    finally:
        db.close()
