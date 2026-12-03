import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import text

BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(BACKEND_DIR / ".env")
sys.path.insert(0, str(BACKEND_DIR))

from app.models.database import WEBOS_SCHEMA, engine, webos_table


def migrate(conn) -> None:
    table_name = webos_table("header_library")
    table_exists = conn.execute(
        text(
            "SELECT EXISTS ("
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = :schema_name AND table_name = :table_name"
            ")"
        ),
        {"schema_name": WEBOS_SCHEMA, "table_name": table_name.rsplit(".", 1)[-1]},
    ).scalar_one()
    if not table_exists:
        raise RuntimeError(f"Tabel {table_name} tidak ditemukan.")

    source_index_exists = conn.execute(
        text(
            "SELECT EXISTS ("
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = :schema_name AND table_name = :table_name "
            "AND column_name = 'source_column_index')"
        ),
        {
            "schema_name": WEBOS_SCHEMA,
            "table_name": table_name.rsplit(".", 1)[-1],
        },
    ).scalar_one()
    if not source_index_exists:
        conn.execute(
            text(
                f"ALTER TABLE {table_name} "
                "ADD COLUMN source_column_index INTEGER"
            )
        )
        conn.execute(
            text(
                f"UPDATE {table_name} "
                "SET source_column_index = column_index"
            )
        )
    else:
        missing_source_indexes = conn.execute(
            text(
                f"SELECT COUNT(*) FROM {table_name} "
                "WHERE source_column_index IS NULL"
            )
        ).scalar_one()
        if missing_source_indexes:
            missing_legacy_indexes = conn.execute(
                text(
                    f"SELECT COUNT(*) FROM {table_name} "
                    "WHERE source_column_index IS NULL AND column_index IS NULL"
                )
            ).scalar_one()
            if missing_legacy_indexes:
                raise RuntimeError(
                    f"{missing_legacy_indexes} baris Header Library tidak memiliki "
                    "source_column_index maupun column_index untuk backfill."
                )
            conn.execute(
                text(
                    f"UPDATE {table_name} "
                    "SET source_column_index = column_index "
                    "WHERE source_column_index IS NULL"
                )
            )
    missing_scope_rows = conn.execute(
        text(
            f"SELECT COUNT(*) FROM {table_name} hl "
            f"JOIN {webos_table('upload_table')} ut ON ut.table_id = hl.table_id "
            f"JOIN {webos_table('upload_batch')} ub ON ub.batch_id = ut.batch_id "
            "WHERE COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), "
            "NULLIF(BTRIM(ub.cedant_code), '')) IS NULL "
            "OR COALESCE(NULLIF(BTRIM(hl.dataset_type), ''), "
            "NULLIF(BTRIM(ub.dataset_type), '')) IS NULL"
        )
    ).scalar_one()
    if missing_scope_rows:
        raise RuntimeError(
            f"{missing_scope_rows} baris Header Library tidak memiliki cedant/dataset; "
            "index kanonis tidak dapat dibangun dengan scope yang benar."
        )
    _ensure_source_column_constraint(conn, table_name)
    conn.execute(text(_canonical_index_backfill_sql(table_name)))
    conn.execute(
        text(
            f"ALTER TABLE {table_name} "
            "ALTER COLUMN source_column_index SET NOT NULL"
        )
    )
    _ensure_source_column_constraint(conn, table_name)


def _ensure_source_column_constraint(conn, table_name: str) -> None:
    rows = conn.execute(
        text(
            "SELECT c.conname AS constraint_name, "
            "ARRAY_AGG(a.attname ORDER BY key_column.ordinality) AS columns "
            "FROM pg_constraint c "
            "JOIN pg_class t ON t.oid = c.conrelid "
            "JOIN pg_namespace n ON n.oid = t.relnamespace "
            "JOIN LATERAL UNNEST(c.conkey) WITH ORDINALITY "
            "AS key_column(attnum, ordinality) ON TRUE "
            "JOIN pg_attribute a "
            "ON a.attrelid = t.oid AND a.attnum = key_column.attnum "
            "WHERE n.nspname = :schema_name AND t.relname = :table_name "
            "AND c.contype = 'u' "
            "GROUP BY c.conname"
        ),
        {
            "schema_name": WEBOS_SCHEMA,
            "table_name": table_name.rsplit(".", 1)[-1],
        },
    ).mappings().all()
    constraints = {
        tuple(row["columns"]): row["constraint_name"]
        for row in rows
    }

    old_constraint = constraints.get(("table_id", "column_index"))
    if old_constraint:
        quoted_constraint = conn.dialect.identifier_preparer.quote(old_constraint)
        conn.execute(
            text(
                f"ALTER TABLE {table_name} "
                f"DROP CONSTRAINT {quoted_constraint}"
            )
        )

    if ("table_id", "source_column_index") not in constraints:
        conn.execute(
            text(
                f"ALTER TABLE {table_name} "
                "ADD CONSTRAINT uq_header_library_source_column "
                "UNIQUE (table_id, source_column_index)"
            )
        )


def _canonical_index_backfill_sql(table_name: str) -> str:
    return rf"""
WITH header_rows AS (
    SELECT
        hl.header_id,
        COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code) AS cedant_code,
        UPPER(COALESCE(NULLIF(BTRIM(hl.dataset_type), ''), ub.dataset_type)) AS dataset_type,
        CASE
            WHEN hl.original_header IS NULL OR BTRIM(hl.original_header) = ''
                OR BTRIM(hl.original_header) ~* '^unnamed:[[:space:]]*[0-9]+([.][0-9]+)?$'
                THEN 'header:' || hl.header_id::text
            ELSE LOWER(REGEXP_REPLACE(BTRIM(hl.original_header), '\s+', ' ', 'g'))
        END AS header_key,
        hl.table_id,
        ub.uploaded_at,
        COALESCE(hl.source_column_index, hl.column_index) AS source_column_index
    FROM {table_name} hl
    JOIN {webos_table("upload_table")} ut ON ut.table_id = hl.table_id
    JOIN {webos_table("upload_batch")} ub ON ub.batch_id = ut.batch_id
),
first_occurrences AS (
    SELECT DISTINCT ON (cedant_code, dataset_type, header_key)
        cedant_code,
        dataset_type,
        header_key,
        table_id,
        uploaded_at,
        source_column_index,
        header_id
    FROM header_rows
    WHERE cedant_code IS NOT NULL
        AND BTRIM(cedant_code) <> ''
        AND dataset_type IS NOT NULL
        AND BTRIM(dataset_type) <> ''
    ORDER BY
        cedant_code,
        dataset_type,
        header_key,
        uploaded_at,
        table_id,
        source_column_index,
        header_id
),
canonical_indexes AS (
    SELECT
        cedant_code,
        dataset_type,
        header_key,
        uploaded_at,
        ROW_NUMBER() OVER (
            PARTITION BY cedant_code, dataset_type
            ORDER BY uploaded_at, table_id, source_column_index, header_id
        )::INTEGER AS column_index
    FROM first_occurrences
)
UPDATE {table_name} target
SET column_index = canonical_indexes.column_index
FROM header_rows source
JOIN canonical_indexes
    ON canonical_indexes.cedant_code = source.cedant_code
    AND canonical_indexes.dataset_type = source.dataset_type
    AND canonical_indexes.header_key = source.header_key
WHERE target.header_id = source.header_id
"""


def run() -> None:
    with engine.begin() as conn:
        migrate(conn)
    print("Header Library canonical and source indexes are up to date.")


if __name__ == "__main__":
    run()
