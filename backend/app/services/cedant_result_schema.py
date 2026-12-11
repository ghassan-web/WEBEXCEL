import re
from .header_archive import header_owner

from fastapi import HTTPException
from .sql_identifiers import text_identifier_preparer
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..models.database import RESULT_SCHEMA, WEBOS_SCHEMA, WEBOS_TABLES, webos_table


RESULT_METADATA_COLUMNS = {
    "id",
    "cedant_code",
    "class_code",
    "upload_table_id",
    "excel_row_number",
    "reporting_month",
    "reporting_year",
    "file_name",
    "sheet_name",
    "created_at",
}
RESERVED_RESULT_COLUMNS = RESULT_METADATA_COLUMNS | {"treaty_type"}
RESULT_METADATA_TYPES = {
    "id": "int8",
    "cedant_code": "varchar",
    "class_code": "varchar",
    "upload_table_id": "int8",
    "excel_row_number": "int4",
    "reporting_month": "int4",
    "reporting_year": "int4",
    "file_name": "text",
    "sheet_name": "text",
    "created_at": "timestamptz",
}
FIELD_SQL_TYPES = {
    "text": ("TEXT", {"text", "varchar"}),
    "string": ("TEXT", {"text", "varchar"}),
    "date": ("DATE", {"date"}),
    "decimal": ("NUMERIC(30, 2)", {"numeric"}),
    "numeric": ("NUMERIC(30, 2)", {"numeric"}),
    "integer": ("INTEGER", {"int4"}),
    "int": ("INTEGER", {"int4"}),
}
REQUIRED_FOREIGN_KEYS = {
    ("cedant_code", WEBOS_SCHEMA, WEBOS_TABLES["oscedant_code"], "cedant_code"),
    ("upload_table_id", WEBOS_SCHEMA, WEBOS_TABLES["upload_table"], "table_id"),
}


def result_table_name(short_name: str, dataset_type: str = "OS CEDANT") -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (short_name or "").lower()).strip("_")
    prefix = (
        "webos_claim_infopack"
        if dataset_type.strip().upper() in {"INFOPACK", "INFO_PACK", "INFO-PACK"}
        else "webos_claim_cedant"
    )
    name = f"{prefix}_{slug}"
    if not slug or len(name) > 63:
        raise HTTPException(
            status_code=422,
            detail=f"Nama cedant '{short_name}' tidak dapat digunakan untuk nama tabel hasil.",
        )
    return name


def infopack_result_table_name(short_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (short_name or "").lower()).strip("_")
    name = f"webos_claim_infopack_{slug}"
    if not slug or len(name) > 63:
        raise HTTPException(
            status_code=422,
            detail=f"Nama cedant '{short_name}' tidak dapat digunakan untuk nama tabel hasil Infopack.",
        )
    return name


def _truncate_pg_identifier(name: str, max_bytes: int = 63) -> str:
    encoded = name.encode("utf-8")
    if len(encoded) <= max_bytes:
        return name
    trimmed = encoded[:max_bytes]
    while trimmed:
        try:
            return trimmed.decode("utf-8").rstrip()
        except UnicodeDecodeError:
            trimmed = trimmed[:-1]
    return name[:max_bytes]


def normalize_result_column_name(
    header: str,
    *,
    used_names: set[str] | None = None,
    existing_by_casefold: dict[str, str] | None = None,
) -> str:
    """Normalisasi header dari header_library menjadi nama kolom PostgreSQL yang aman."""
    cleaned = " ".join(str(header or "").split())
    if not cleaned:
        return ""
    metadata_cf = {name.casefold() for name in RESERVED_RESULT_COLUMNS}
    used_cf = {name.casefold() for name in (used_names or set())}

    if existing_by_casefold and cleaned.casefold() in existing_by_casefold:
        existing_name = existing_by_casefold[cleaned.casefold()]
        if existing_name.casefold() not in metadata_cf and existing_name.casefold() not in used_cf:
            return existing_name

    candidate = cleaned
    if candidate.casefold() in metadata_cf:
        candidate = f"{candidate}_src"
    candidate = _truncate_pg_identifier(candidate, 63)
    if candidate.casefold() in metadata_cf:
        candidate = _truncate_pg_identifier(f"{candidate}_src", 63)

    if candidate.casefold() not in used_cf:
        return candidate

    suffix = 2
    while True:
        suffix_str = f"_{suffix}"
        base = _truncate_pg_identifier(candidate, 63 - len(suffix_str.encode("utf-8")))
        numbered = f"{base}{suffix_str}"
        if numbered.casefold() not in used_cf and numbered.casefold() not in metadata_cf:
            return numbered
        suffix += 1


def load_header_library_columns(
    db: Session,
    *,
    cedant_code: str,
    table_id: int,
    dataset_type: str = "OS CEDANT",
) -> list[dict]:
    """Memuat seluruh header dari header_library untuk cedant dan dataset terkait."""
    owner_id = header_owner(db, table_id)
    normalized_dataset_type = (
        "INFOPACK"
        if str(dataset_type).strip().upper() in {"INFOPACK", "INFO_PACK", "INFO-PACK"}
        else "OS CEDANT"
    )
    rows = db.execute(
        text(
            "SELECT hl.table_id, hl.column_index, hl.source_column_index, "
            "hl.original_header "
            f"FROM {webos_table('header_library')} hl "
            f"JOIN {webos_table('upload_table')} ut ON ut.table_id = hl.table_id "
            f"JOIN {webos_table('upload_batch')} ub ON ub.batch_id = ut.batch_id "
            "WHERE COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code) = :cedant_code "
            "AND UPPER(COALESCE(NULLIF(BTRIM(hl.dataset_type), ''), ub.dataset_type)) = :dataset_type "
            "AND (hl.table_id = :table_id OR ut.status IN ('ready', 'processed')) "
            "AND hl.original_header IS NOT NULL "
            "AND BTRIM(hl.original_header) <> '' "
            "ORDER BY hl.column_index ASC, hl.table_id ASC, "
            "hl.source_column_index ASC, hl.header_id ASC"
        ),
        {
            "cedant_code": cedant_code,
            "dataset_type": normalized_dataset_type,
            "table_id": owner_id,
        },
    ).all()
    entries: list[dict] = []
    for row in rows:
        if isinstance(row, dict):
            row_table_id = row.get("table_id")
            col_index = row.get("column_index")
            source_col_index = row.get("source_column_index")
            orig_header = row.get("original_header")
        else:
            row_table_id, col_index, source_col_index, orig_header = (
                row[0],
                row[1],
                row[2],
                row[3],
            )
        if int(row_table_id) == owner_id:
            row_table_id = table_id  # Current source columns belong to this logical upload.
        if orig_header is None or not str(orig_header).strip():
            continue
        entries.append(
            {
                "table_id": int(row_table_id),
                "column_index": int(col_index) if col_index is not None else None,
                "source_column_index": (
                    int(source_col_index) if source_col_index is not None else None
                ),
                "original_header": str(orig_header),
            }
        )
    return entries


def resolve_library_result_columns(
    *,
    library_entries: list[dict],
    table_id: int,
    mapped_result_columns: set[str],
    existing_columns: dict[str, dict] | None = None,
    has_class_code_mapping: bool = False,
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Memetakan header dari header_library menjadi kolom hasil (1 tabel 1 cedant).

    Returns:
      - all_library_columns: {pg_column: original_header} untuk seluruh header cedant (termasuk upload sebelumnya).
      - current_sheet_columns: {pg_column: original_header} khusus sheet `table_id` saat ini.
    """
    mapped_cf = {col.casefold() for col in mapped_result_columns}
    existing_by_cf = {
        col.casefold(): col
        for col in (existing_columns or {})
        if col.casefold() not in {name.casefold() for name in RESERVED_RESULT_COLUMNS}
    }

    all_library_columns: dict[str, str] = {}
    current_sheet_columns: dict[str, str] = {}
    used_per_table: dict[int, set[str]] = {}
    global_by_cf: dict[str, str] = dict(existing_by_cf)

    for entry in library_entries:
        orig_header = entry["original_header"]
        cleaned = " ".join(orig_header.split())
        if not cleaned:
            continue
        if cleaned.casefold() in mapped_cf:
            continue
        if has_class_code_mapping and cleaned.casefold() in {"class_code", "class code"}:
            continue

        entry_table_id = entry["table_id"]
        used_in_sheet = used_per_table.setdefault(entry_table_id, set(mapped_result_columns))
        pg_col = normalize_result_column_name(
            cleaned,
            used_names=used_in_sheet,
            existing_by_casefold=global_by_cf,
        )
        if not pg_col or pg_col.casefold() in mapped_cf:
            continue
        used_in_sheet.add(pg_col)
        global_by_cf.setdefault(pg_col.casefold(), pg_col)
        all_library_columns.setdefault(pg_col, orig_header)
        if entry_table_id == table_id:
            current_sheet_columns[pg_col] = orig_header

    return all_library_columns, current_sheet_columns


def result_column_name(
    field_name: str,
    source_header: str,
    first_mapping_headers: dict[str, str] | None = None,
) -> str:
    canonical_field = {
        "doc_no": "loss_ref",
    }.get(field_name, field_name)
    return (first_mapping_headers or {}).get(canonical_field) or source_header


def sql_type_for_field(data_type: str) -> tuple[str, set[str]]:
    try:
        return FIELD_SQL_TYPES[data_type.strip().lower()]
    except KeyError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Tipe field hasil cedant belum didukung: {data_type!r}.",
        ) from exc


def _quoted_table(db: Session, table_name: str) -> str:
    preparer = text_identifier_preparer(db)
    return f"{preparer.quote_schema(RESULT_SCHEMA)}.{preparer.quote(table_name)}"


def _table_columns(db: Session, table_name: str) -> dict[str, dict]:
    rows = db.execute(
        text(
            "SELECT column_name, udt_name, is_nullable, is_identity, column_default "
            "FROM information_schema.columns "
            "WHERE table_schema = :result_schema AND table_name = :table_name"
        ),
        {"result_schema": RESULT_SCHEMA, "table_name": table_name},
    ).mappings()
    return {row["column_name"]: dict(row) for row in rows}


def resolve_result_columns(
    db: Session,
    *,
    table_name: str,
    cedant_code: str,
    mapping: dict[str, str],
    catalog: list[dict],
    dataset_type: str = "OS CEDANT",
) -> dict[str, str]:
    """Keep each cedant's first mapped header as the result column for that field."""
    normalized_dataset_type = str(dataset_type).strip().upper()
    if normalized_dataset_type in {"INFOPACK", "INFO_PACK", "INFO-PACK"}:
        mapping_table = webos_table("mapping_infopack")
        normalized_dataset_type = "INFOPACK"
    else:
        mapping_table = webos_table("mapping_cedant")
        normalized_dataset_type = "OS CEDANT"

    source_fields: dict[str, list[str]] = {}
    for field_name, source_header in mapping.items():
        if (
            not source_header
            or field_name == "class_code"
            or (normalized_dataset_type == "INFOPACK" and field_name == "cob")
        ):
            continue
        source_key = str(source_header).strip().casefold()
        source_fields.setdefault(source_key, []).append(field_name)
    for source_key, field_names in source_fields.items():
        if len(set(field_names)) > 1:
            labels = ", ".join(sorted(set(field_names)))
            source_label = next(
                str(source_header).strip()
                for field_name, source_header in mapping.items()
                if str(source_header).strip().casefold() == source_key
            )
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Header sumber '{source_label}' dipetakan ke lebih dari satu field: "
                    f"{labels}. Setiap field harus menggunakan header Excel yang berbeda."
                ),
            )

    table_exists = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = :result_schema AND table_name = :table_name)"
        ),
        {"result_schema": RESULT_SCHEMA, "table_name": table_name},
    ).scalar_one()
    existing_columns = _table_columns(db, table_name) if table_exists else {}

    history = db.execute(
        text(
            "SELECT f.field_name, m.header_name "
            f"FROM {mapping_table} m "
            f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
            "WHERE m.cedant_code = :cedant_code "
            "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type "
            "AND f.default_source = 'column' "
            "AND m.header_name IS NOT NULL "
            "ORDER BY m.mapping_version ASC, m.column_index ASC NULLS LAST, "
            "m.mapping_id ASC"
        ),
        {"cedant_code": cedant_code, "dataset_type": normalized_dataset_type},
    ).mappings()
    first_mapping_headers: dict[str, str] = {}
    for row in history:
        canonical_field = row["field_name"]
        if normalized_dataset_type != "INFOPACK":
            canonical_field = {
                "doc_no": "loss_ref",
                "title": "insured",
            }.get(canonical_field, canonical_field)
        first_mapping_headers.setdefault(canonical_field, row["header_name"])

    if normalized_dataset_type == "INFOPACK":
        # A configured version is not proof that a column was ever created.
        # Anchor each field to its first successful upload and physical column.
        # Never join fields by similar header text (Gross and Currency differ).
        existing_by_cf = {
            name.casefold(): name for name in existing_columns
            if name.casefold() not in {col.casefold() for col in RESERVED_RESULT_COLUMNS}
        }
        successful_history = db.execute(text(
            "SELECT f.field_name, m.header_name "
            f"FROM {webos_table('upload_table')} ut "
            f"JOIN {webos_table('upload_batch')} ub ON ub.batch_id = ut.batch_id "
            f"JOIN {mapping_table} m ON m.cedant_code = ub.cedant_code "
            "AND m.mapping_version = ut.mapping_version "
            f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
            "WHERE ub.cedant_code = :cedant_code "
            "AND UPPER(BTRIM(ub.dataset_type)) = :dataset_type "
            "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type "
            "AND f.default_source = 'column' AND m.source_type = 'column' "
            "AND ut.confirmed_at IS NOT NULL AND m.header_name IS NOT NULL "
            "ORDER BY ut.confirmed_at, ut.table_id, m.mapping_id"
        ), {"cedant_code": cedant_code, "dataset_type": normalized_dataset_type}).mappings()
        established = {}
        for row in successful_history:
            physical = existing_by_cf.get(str(row["header_name"]).casefold())
            if physical:
                established.setdefault(row["field_name"], physical)
        # Compatibility for existing tables whose old upload metadata is absent.
        # Only reuse a header belonging to this field, never another field.
        for field_name, header in first_mapping_headers.items():
            physical = existing_by_cf.get(str(header).casefold())
            if physical:
                established.setdefault(field_name, physical)
        first_mapping_headers = established

    fields = {
        field["field_name"]: field
        for field in catalog
        if field.get("default_source") == "column"
    }
    resolved: dict[str, str] = {}
    destination_fields: dict[str, str] = {}
    for field_name, source_header in mapping.items():
        if (
            not source_header
            or field_name == "class_code"
            or (normalized_dataset_type == "INFOPACK" and field_name == "cob")
        ):
            continue
        canonical_field = field_name
        if normalized_dataset_type != "INFOPACK":
            canonical_field = {
                "doc_no": "loss_ref",
                "title": "insured",
            }.get(canonical_field, canonical_field)
        field = fields.get(canonical_field)
        if not field:
            raise HTTPException(
                status_code=422,
                detail=f"Field mapping '{field_name}' tidak memiliki definisi kolom hasil.",
            )

        result_header = result_column_name(
            field_name,
            source_header,
            first_mapping_headers,
        )
        if len(result_header) > 63 or result_header.casefold() in {
            name.casefold() for name in RESERVED_RESULT_COLUMNS
        }:
            raise HTTPException(
                status_code=422,
                detail=f"Header hasil '{result_header}' tidak dapat digunakan.",
            )
        previous_field = destination_fields.get(result_header)
        if previous_field and previous_field != canonical_field:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Kolom hasil '{result_header}' digunakan oleh lebih dari "
                    "satu field mapping."
                ),
            )
        destination_fields[result_header] = canonical_field
        resolved[field_name] = result_header

    return resolved


def _has_unique_upload_row(db: Session, table_name: str) -> bool:
    rows = db.execute(
        text(
            "SELECT tc.constraint_name, kcu.column_name "
            "FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "ON tc.constraint_schema = kcu.constraint_schema "
            "AND tc.table_name = kcu.table_name "
            "AND tc.constraint_name = kcu.constraint_name "
            "WHERE tc.table_schema = :result_schema "
            "AND tc.table_name = :table_name AND tc.constraint_type = 'UNIQUE'"
        ),
        {"result_schema": RESULT_SCHEMA, "table_name": table_name},
    ).mappings()
    by_name: dict[str, set[str]] = {}
    for row in rows:
        by_name.setdefault(row["constraint_name"], set()).add(row["column_name"])
    return any(
        columns == {"upload_table_id", "excel_row_number"}
        for columns in by_name.values()
    )


def _foreign_keys(db: Session, table_name: str) -> set[tuple[str, str, str, str]]:
    rows = db.execute(
        text(
            "SELECT source_column.attname, target_schema.nspname, target_table.relname, "
            "target_column.attname "
            "FROM pg_constraint constraint_row "
            "JOIN pg_class source_table ON source_table.oid = constraint_row.conrelid "
            "JOIN pg_namespace source_schema ON source_schema.oid = source_table.relnamespace "
            "JOIN pg_class target_table ON target_table.oid = constraint_row.confrelid "
            "JOIN pg_namespace target_schema ON target_schema.oid = target_table.relnamespace "
            "JOIN LATERAL unnest(constraint_row.conkey) WITH ORDINALITY "
            "AS source_key(attnum, ordinal) ON TRUE "
            "JOIN pg_attribute source_column ON source_column.attrelid = source_table.oid "
            "AND source_column.attnum = source_key.attnum "
            "JOIN LATERAL unnest(constraint_row.confkey) WITH ORDINALITY "
            "AS target_key(attnum, ordinal) ON target_key.ordinal = source_key.ordinal "
            "JOIN pg_attribute target_column ON target_column.attrelid = target_table.oid "
            "AND target_column.attnum = target_key.attnum "
            "WHERE constraint_row.contype = 'f' "
            "AND source_schema.nspname = :result_schema "
            "AND source_table.relname = :table_name"
        ),
        {"result_schema": RESULT_SCHEMA, "table_name": table_name},
    )
    return {tuple(row) for row in rows}


def _create_table(
    db: Session,
    table_name: str,
    source_columns: dict[str, dict],
) -> None:
    preparer = text_identifier_preparer(db)
    quote = preparer.quote
    constraints = [
        f"CONSTRAINT {quote(f'fk_{table_name[:40]}_cedant')} "
        "FOREIGN KEY (cedant_code) "
        f"REFERENCES {webos_table('oscedant_code')} (cedant_code)",
        f"CONSTRAINT {quote(f'fk_{table_name[:40]}_upload')} "
        "FOREIGN KEY (upload_table_id) "
        f"REFERENCES {webos_table('upload_table')} (table_id)",
        f"CONSTRAINT {quote(f'uq_{table_name[:44]}_upload_row')} "
        "UNIQUE (upload_table_id, excel_row_number)",
    ]
    columns = [
        '"id" BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY',
        '"cedant_code" VARCHAR(50) NOT NULL',
        '"class_code" VARCHAR(50)',
        '"upload_table_id" BIGINT NOT NULL',
        '"excel_row_number" INTEGER NOT NULL',
    ]
    columns.extend(
        f"{quote(header)} {details['sql_type']}"
        for header, details in source_columns.items()
    )
    columns.extend(
        [
            '"reporting_month" INTEGER NOT NULL',
            '"reporting_year" INTEGER NOT NULL',
            '"file_name" TEXT NOT NULL',
            '"sheet_name" TEXT NOT NULL',
            '"created_at" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP',
        ]
    )
    db.execute(
        text(
            f"CREATE TABLE {_quoted_table(db, table_name)} "
            f"({', '.join(columns + constraints)})"
        )
    )


def ensure_result_table(
    db: Session,
    *,
    table_name: str,
    mapping: dict[str, str],
    catalog: list[dict],
    dataset_type: str = "OS CEDANT",
    library_columns: dict[str, str] | None = None,
    column_order: list[str] | None = None,
) -> None:
    schema_exists = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.schemata "
            "WHERE schema_name = :result_schema)"
        ),
        {"result_schema": RESULT_SCHEMA},
    ).scalar_one()
    if not schema_exists:
        raise HTTPException(
            status_code=422,
            detail=f"Schema {RESULT_SCHEMA} tidak tersedia untuk tabel hasil cedant.",
        )

    fields = {
        field["field_name"]: field
        for field in catalog
        if field.get("default_source") == "column"
    }
    if dataset_type.strip().upper() in {"INFOPACK", "INFO_PACK", "INFO-PACK"}:
        fields.setdefault(
            "cob",
            {
                "field_name": "cob",
                "default_source": "column",
                "data_type": "text",
            },
        )
    mapped_source_columns = {}
    for raw_field, header in mapping.items():
        if not header or raw_field == "class_code":
            continue
        field_name = raw_field
        if table_name.startswith(("webos_claim_cedant_", "os_claim_cedant_")):
            field_name = {
                "doc_no": "loss_ref",
                "title": "insured",
            }.get(field_name, field_name)
        result_header = result_column_name(field_name, header)
        field = fields.get(field_name)
        if not field:
            raise HTTPException(
                status_code=422,
                detail=f"Field mapping '{raw_field}' tidak memiliki definisi kolom di master_field.",
            )
        if len(result_header) > 63 or result_header.casefold() in {
            name.casefold() for name in RESERVED_RESULT_COLUMNS
        }:
            raise HTTPException(
                status_code=422,
                detail=f"Header sumber '{result_header}' tidak dapat dipakai sebagai kolom hasil.",
            )
        sql_type, compatible_types = sql_type_for_field(field["data_type"])
        existing = mapped_source_columns.get(result_header)
        if existing and existing["sql_type"] != sql_type:
            raise HTTPException(
                status_code=422,
                detail=f"Kolom hasil '{result_header}' dipetakan ke tipe data yang berbeda.",
            )
        mapped_source_columns[result_header] = {
            "sql_type": sql_type,
            "compatible_types": compatible_types,
            "from_library_only": False,
        }

    library_source_columns = {}
    mapped_cf = {name.casefold() for name in mapped_source_columns}
    for pg_col in (library_columns or {}):
        if pg_col.casefold() in mapped_cf:
            continue
        if len(pg_col.encode("utf-8")) > 63 or pg_col.casefold() in {
            name.casefold() for name in RESERVED_RESULT_COLUMNS
        }:
            continue
        library_source_columns[pg_col] = {
            "sql_type": "TEXT",
            "compatible_types": {"text", "varchar"},
            "from_library_only": True,
        }

    source_columns = {}
    if column_order:
        by_cf = {
            **{k.casefold(): (k, v) for k, v in library_source_columns.items()},
            **{k.casefold(): (k, v) for k, v in mapped_source_columns.items()},
        }
        for ordered_name in column_order:
            item = by_cf.get(ordered_name.casefold())
            if item and item[0] not in source_columns:
                source_columns[item[0]] = item[1]
    for k, v in mapped_source_columns.items():
        source_columns.setdefault(k, v)
    for k, v in library_source_columns.items():
        source_columns.setdefault(k, v)

    if not source_columns:
        return

    table_exists = db.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = :result_schema AND table_name = :table_name)"
        ),
        {"result_schema": RESULT_SCHEMA, "table_name": table_name},
    ).scalar_one()
    if not table_exists:
        _create_table(db, table_name, source_columns)

    columns = _table_columns(db, table_name)
    missing_metadata = RESULT_METADATA_COLUMNS - columns.keys()
    if missing_metadata:
        raise HTTPException(
            status_code=422,
            detail=(
                f"{RESULT_SCHEMA}.{table_name} tidak memiliki metadata wajib (kemungkinan tabel sudah dipakai modul lain): "
                + ", ".join(sorted(missing_metadata))
            ),
        )
    for name, expected_udt in RESULT_METADATA_TYPES.items():
        if columns[name]["udt_name"] != expected_udt:
            raise HTTPException(
                status_code=422,
                detail=f"Jenis metadata hasil {RESULT_SCHEMA}.{table_name}.{name} tidak cocok.",
            )
    required_non_null = RESULT_METADATA_COLUMNS - {"class_code"}
    if any(columns[name]["is_nullable"] != "NO" for name in required_non_null):
        raise HTTPException(
            status_code=422,
            detail=f"Metadata wajib {RESULT_SCHEMA}.{table_name} harus NOT NULL.",
        )
    if (
        columns["id"]["is_identity"] != "YES"
        and not columns["id"]["column_default"]
    ) or not columns["created_at"]["column_default"]:
        raise HTTPException(
            status_code=422,
            detail=f"ID/timestamp default {RESULT_SCHEMA}.{table_name} tidak tersedia.",
        )

    if not _has_unique_upload_row(db, table_name):
        raise HTTPException(
            status_code=422,
            detail=(
                f"{RESULT_SCHEMA}.{table_name} belum memiliki unique "
                "(upload_table_id, excel_row_number); tidak dapat dipakai sebagai tabel hasil WebOS."
            ),
        )
    missing_fks = REQUIRED_FOREIGN_KEYS - _foreign_keys(db, table_name)
    if missing_fks:
        raise HTTPException(
            status_code=422,
            detail=(
                f"{RESULT_SCHEMA}.{table_name} belum memiliki foreign key provenance WebOS; "
                "tidak dapat dipakai sebagai tabel hasil WebOS."
            ),
        )

    for header, details in source_columns.items():
        column = columns.get(header)
        if column is None:
            db.execute(
                text(
                    f"ALTER TABLE {_quoted_table(db, table_name)} "
                    f"ADD COLUMN {text_identifier_preparer(db).quote(header)} "
                    f"{details['sql_type']}"
                )
            )
        elif (
            column["udt_name"] not in details["compatible_types"]
            and not details.get("from_library_only")
        ):
            raise HTTPException(
                status_code=422,
                detail=f"Jenis kolom hasil {RESULT_SCHEMA}.{table_name}.{header} tidak cocok.",
            )
