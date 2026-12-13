import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Tambahkan backend directory ke sys.path
sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), "..")))

from app.models import Base, get_database_url  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

database_url = get_database_url()
if database_url:
    # Escape '%' untuk configparser jika password mengandung karakter '%'
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

# Tabel milik aplikasi OS Claims di schema public yang dikelola Alembic.
# Seluruh schema/tabel eksternal (public.users milik Portal Utama, clickhouse.*,
# rekonsiliasi.*, hasil_rekonsiliasi.*, public.ru_*, public.alembic_version, dll.)
# DIABAIKAN agar tidak pernah dibuat/diubah/ter-drop oleh Alembic OS Claims.
MANAGED_PUBLIC_TABLES = {
    "osc_upload_jobs",
    "osc_comparison_jobs",
    "osc_comparison_results",
    "osc_oscln_snapshots",
    "osc_oscln_rows",
}

OSC_VERSION_TABLE = "osc_alembic_version"


def include_object(obj, name, type_, reflected, compare_to):
    if type_ == "table":
        schema = getattr(obj, "schema", None) or "public"
        return schema == "public" and name in MANAGED_PUBLIC_TABLES
    if type_ in {"index", "unique_constraint", "foreign_key_constraint"}:
        table = getattr(obj, "table", None)
        if table is None:
            return False
        schema = getattr(table, "schema", None) or "public"
        return schema == "public" and table.name in MANAGED_PUBLIC_TABLES
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        include_object=include_object,
        version_table=OSC_VERSION_TABLE,
        version_table_schema="public",
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            include_object=include_object,
            version_table=OSC_VERSION_TABLE,
            version_table_schema="public",
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
