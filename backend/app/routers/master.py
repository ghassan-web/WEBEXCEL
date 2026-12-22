"""
Router: /api/master
Handles single-file upload → append to Master, and Master data retrieval.
All endpoints are scoped to the caller's session_id (X-Session-ID header).
The export endpoint accepts session_id as a query param (window.location.href workaround).

Target tables:
  - master_os_cedant_web   → tipe_data contains "OS Cedant" (default)
  - master_os_infopack_web → tipe_data contains "infopack"
"""
import json
import hashlib
import logging
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from itertools import islice
from numbers import Number
from pathlib import Path
from typing import Iterator, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from ..services.sql_identifiers import text_identifier_preparer
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..models import (
    get_db, get_session_id,
    RESULT_SCHEMA, WEBOS_SCHEMA, WEBOS_TABLES, webos_table,
    UploadJob, MasterOsCedant, MasterOsInfopack,
    ScannedSchema,
)
from ..services.upload_currency import validate_upload_currency
from ..services.header_archive import archive_headers, header_owner, owner_expression as header_owner_expression, detach_header_archive, has_dependents
from ..services.excel_service import (
    ingest_excel, ingest_excel_raw, iter_ingest_excel_raw_sheets,
    ingest_kbins, inspect_excel_workbook, select_workbook_sheets, read_infopack_sheet,
    get_sheet_names, read_excel_with_password, is_excel_encrypted,
    ExcelPasswordRequiredError, ExcelPasswordInvalidError, KBINS_TIPE_DATA,
)
from ..services.cedant_result_schema import (
    RESULT_METADATA_COLUMNS,
    _table_columns as _result_table_columns,
    ensure_result_table,
    infopack_result_table_name,
    load_header_library_columns,
    resolve_library_result_columns,
    resolve_result_columns,
    result_table_name,
)

router = APIRouter(prefix="/api/master", tags=["master"])
logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB
# Six bind parameters per cell keeps each bulk statement within PostgreSQL limits.
RAW_CELL_INSERT_BATCH_SIZE = 1000

CEDANT_TABLE   = "master_os_cedant_web"
INFOPACK_TABLE = "master_os_infopack_web"
MASTER_SCHEMA = WEBOS_SCHEMA
INFOPACK_TIPE_KEYWORDS = ("infopack", "info_pack", "info-pack")


_REQUIRED_LEGACY_MASTER_COLUMNS: dict[str, set[str]] = {
    CEDANT_TABLE: {
        "id",
        "cedant_code",
        "doc_no",
        "dol",
        "outstanding",
        "currency",
        "month",
        "year",
        "file_name",
        "sheet_name",
        "upload_batch_id",
    },
    INFOPACK_TABLE: {
        "id",
        "cedant_code",
        "class_code",
        "title",
        "value",
        "row_index",
        "month",
        "year",
        "file_name",
        "sheet_name",
        "dol",
        "cob",
        "gross",
        "tsi",
        "upload_batch_id",
    },
    "master_scanned_schemas": {
        "id",
        "job_id",
        "session_id",
        "cedant_code",
        "cedant_name",
        "tipe_data",
        "bulan",
        "tahun",
        "file_name",
        "sheet_name",
        "scanned_headers",
        "column_mapping",
        "unmapped_headers",
        "sample_row",
        "total_columns",
        "total_rows",
    },
}


def _optional_table_exists(
    db: Session,
    table_name: str,
    schema: str = WEBOS_SCHEMA,
) -> bool:
    """Memeriksa apakah tabel opsional tersedia di database target."""
    return bool(
        db.execute(
            text(
                "SELECT EXISTS ("
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = :schema AND table_name = :table_name"
                ")"
            ),
            {"schema": schema, "table_name": table_name},
        ).scalar()
    )


def _legacy_master_table_usable(
    db: Session,
    table_name: str,
    schema: str = MASTER_SCHEMA,
) -> bool:
    """
    Memastikan tabel legacy (master_os_cedant_web / master_os_infopack_web /
    master_scanned_schemas) hanya dipakai jika eksis DAN memiliki seluruh kolom
    yang dibutuhkan (termasuk upload_batch_id). Jika di fsi_db terdapat tabel
    lama dengan skema berbeda, aplikasi otomatis memakai tabel webos_claim_*.
    """
    required = _REQUIRED_LEGACY_MASTER_COLUMNS.get(table_name)
    if not required:
        return _optional_table_exists(db, table_name, schema=schema)
    cols = db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = :schema AND table_name = :table_name"
        ),
        {"schema": schema, "table_name": table_name},
    ).scalars().all()
    if not cols:
        return False
    existing = {str(col).lower() for col in cols}
    return required.issubset(existing)


def _safe_user_error_message(exc: Exception, prefix: str) -> str:
    """
    Menyusun pesan error singkat yang aman untuk ditampilkan ke pengguna
    tanpa membocorkan query SQL mentah atau data baris parameter.
    """
    raw = str(exc or "").strip()
    orig = getattr(exc, "orig", None)
    orig_name = type(orig).__name__ if orig is not None else type(exc).__name__

    if isinstance(exc, SQLAlchemyError) or "[SQL:" in raw or "[parameters:" in raw:
        if orig_name == "UndefinedColumn":
            reason = "Struktur kolom tabel database tidak sesuai. Hubungi tim IT untuk memeriksa log server."
        elif orig_name == "UndefinedTable":
            reason = "Tabel target database belum tersedia. Hubungi tim IT untuk memeriksa skema database."
        elif orig_name == "UniqueViolation":
            reason = "Terdeteksi duplikasi data saat menyimpan ke database."
        elif orig_name == "NotNullViolation":
            reason = "Ada kolom wajib yang kosong saat menyimpan ke database."
        elif orig_name == "ForeignKeyViolation":
            reason = "Referensi data master (cedant/field) tidak ditemukan di database."
        elif orig_name in {
            "InvalidTextRepresentation",
            "NumericValueOutOfRange",
            "DatetimeFieldOverflow",
            "DataError",
        }:
            reason = "Format nilai angka atau tanggal pada sheet tidak valid untuk disimpan ke database."
        else:
            reason = "Terjadi kesalahan saat menyimpan ke database. Periksa kembali data sheet atau hubungi tim IT."
        return f"{prefix}: {reason}"

    cleaned = re.split(r"\[SQL:|\[parameters:|\(Background on this error", raw, maxsplit=1)[0]
    cleaned = " ".join(cleaned.split()).strip(" .:")
    if not cleaned:
        return f"{prefix}."
    if len(cleaned) > 200:
        cleaned = cleaned[:197].rstrip() + "..."
    return f"{prefix}: {cleaned}"


def _master_raw_row_lookup_key(
    cedant_code: Optional[str],
    claim_no: Optional[str],
    sheet_name: Optional[str],
    source_file: Optional[str],
    period_number: Optional[str | int],
    period_year: Optional[str | int],
) -> tuple[str, str, str, str, str, str]:
    """Membentuk kunci konsisten untuk mencari raw row berdasarkan cedant, klaim, file, sheet, dan periode."""
    return (
        str(cedant_code or "").strip(),
        str(claim_no or "").strip(),
        str(sheet_name or "").strip().casefold(),
        str(source_file or "").strip().casefold(),
        str(period_number or "").strip(),
        str(period_year or "").strip(),
    )


def _target_table(tipe_data: str) -> str:
    """Memilih tabel Master tujuan berdasarkan tipe data upload."""
    td = (tipe_data or "").lower()
    for kw in INFOPACK_TIPE_KEYWORDS:
        if kw in td:
            return INFOPACK_TABLE
    return CEDANT_TABLE


def _qualified_master_table(table: str) -> str:
    """Memvalidasi nama tabel Master dan menambahkan nama schema database."""
    if table not in (CEDANT_TABLE, INFOPACK_TABLE):
        raise ValueError(f"Tabel Master tidak dikenal: {table}")
    return f"{MASTER_SCHEMA}.{table}"


def _synchronize_header_library_identity(db: Session) -> None:
    """Menyelaraskan identity sequence header library dengan ID maksimum yang sudah tersimpan."""
    header_library_table = webos_table("header_library")
    sequence_name = db.execute(
        text(
            "SELECT pg_get_serial_sequence("
            ":table_name, 'header_id')"
        ),
        {"table_name": header_library_table},
    ).scalar_one_or_none()
    if not sequence_name:
        raise RuntimeError(
            f"{header_library_table}.header_id tidak memiliki identity sequence."
        )

    db.execute(
        text(f"LOCK TABLE {header_library_table} IN SHARE ROW EXCLUSIVE MODE")
    )
    db.execute(
        text(
            "WITH table_state AS ("
            "SELECT COALESCE(MAX(header_id), 0) AS max_id "
            f"FROM {header_library_table}"
            "), sequence_state AS ("
            "SELECT last_value FROM pg_sequences "
            "WHERE to_regclass(format('%I.%I', schemaname, sequencename)) "
            "= CAST(:sequence_name AS regclass)"
            ") "
            "SELECT setval("
            "CAST(:sequence_name AS regclass), "
            "GREATEST(table_state.max_id, COALESCE(sequence_state.last_value, 0), 1), "
            "table_state.max_id > 0 OR COALESCE(sequence_state.last_value, 0) > 0"
            ") "
            "FROM table_state CROSS JOIN sequence_state"
        ),
        {"sequence_name": sequence_name},
    )


def _synchronize_mapping_table_identity(db: Session, mapping_table: str) -> None:
    """
    Sinkronkan identity sequence `mapping_id` pada tabel mapping kolom
    sebelum INSERT agar tidak pernah bentrok UniqueViolation setelah seed/import DB.
    """
    allowed_tables = {
        webos_table("mapping_cedant"),
        webos_table("mapping_infopack"),
    }
    if mapping_table not in allowed_tables:
        return
    sequence_name = db.execute(
        text("SELECT pg_get_serial_sequence(:table_name, 'mapping_id')"),
        {"table_name": mapping_table},
    ).scalar_one_or_none()
    if not sequence_name:
        return

    db.execute(text(f"LOCK TABLE {mapping_table} IN SHARE ROW EXCLUSIVE MODE"))
    db.execute(
        text(
            "WITH table_state AS ("
            f"SELECT COALESCE(MAX(mapping_id), 0) AS max_id FROM {mapping_table}"
            "), sequence_state AS ("
            "SELECT last_value FROM pg_sequences "
            "WHERE to_regclass(format('%I.%I', schemaname, sequencename)) "
            "= CAST(:sequence_name AS regclass)"
            ") "
            "SELECT setval("
            "CAST(:sequence_name AS regclass), "
            "GREATEST(table_state.max_id, COALESCE(sequence_state.last_value, 0), 1), "
            "table_state.max_id > 0 OR COALESCE(sequence_state.last_value, 0) > 0"
            ") "
            "FROM table_state CROSS JOIN sequence_state"
        ),
        {"sequence_name": sequence_name},
    )


def _columns_for(table: str) -> list:
    """Menentukan kolom Master yang digunakan untuk ekspor."""
    if table == INFOPACK_TABLE:
        return ["cedant_code", "class_code", "title", "value",
                "row_index", "month", "year", "file_name", "sheet_name",
                "dol", "cob", "gross", "tsi"]
    return ["cedant_code", "doc_no", "dol", "outstanding",
            "currency", "month", "year", "file_name", "sheet_name"]


OUTSTANDING_PATTERNS = (
    r"^Orig Currency Amt$", r"^Amount_Net_OS$", r"^outstanding$",
    r"^net_outstanding$", r"^OS$", r"^net_os$", r"^R/I Share Amount$",
    r"^Remain OS", r"^Outstanding Claim$", r"^Sum of Outstanding$",
    r"^RENDO SHARE$", r"^NET BALANCE$", r"^NET_AMT$",
    r"^Saldo Akhir Tagih$", r"^AMOUNT$", r"outstanding|balance",
)
DOL_PATTERNS = (
    r"^Trans Desc/DOL$", r"^DOL$", r"^DOL \(Date of Loss\)$",
    r"^DATE OF LOSS$", r"^Date of Loss$", r"^date_of_loss$",
    r"^loss_date$", r"^Tgl\. DOL$", r"^DOCL$", r"^Loss Date$",
    r"^D\.O\.L$", r"^LossClaim$", r"^tg_kejadian$",
    r"date.*(loss|incident|accident|occurrence)|"
    r"(loss|incident|accident|occurrence).*date|"
    r"tanggal.*(loss|kejadian|kerugian)|"
    r"(loss|kejadian|kerugian).*tanggal|\bdol\b",
)
CURRENCY_PATTERNS = (
    r"^Currency$", r"^Curr$", r"^curr$", r"^Mata Uang$",
    r"^currency$", r"^CCY$", r"^ccy$", r"\bcurr(?:ency)?\b",
)
DOC_NO_PATTERNS = (
    r"doc.*(no|number|ref)",
    r"ref(erence)?.*(no|number)|^(loss|claim)\s*ref(erence)?$",
    r"claim.*(no|number|ref|reference|id)",
    r"(policy|certificate).*(no|number|ref)",
    r"^no$",
    r"nomor",
)
INFOPACK_LOSS_REF_PATTERNS = (
    r"\bpla(?:\s*[/.-]?\s*(?:no|number))?\b",
    r"doc.*(no|number|ref)",
    r"loss.*(ref|reference|no|number)",
    r"claim.*(no|number|ref|reference|id)",
    r"ref(erence)?.*(no|number)",
    r"invoice.*(no|number|ref)",
    r"(nomor|no\.?)\s*(klaim|dokumen)",
)
DOC_NO_DATE_HEADER_PATTERNS = (
    r"\bdate\b",
    r"\bdol\b",
    r"\btgl\b",
    r"\btanggal\b",
    r"kejadian|incident|accident|occurrence",
)
CLASS_CODE_PATTERNS = (
    r"^Class Code$", r"^class_code$", r"^classcode$", r"class.*code",
)
INSURED_PATTERNS = (
    r"^Insured$", r"^Insured Name$", r"^Tertanggung$",
    r"^Nama Tertanggung$", r"insured|tertanggung",
)
VALUE_PATTERNS = (
    r"^Gross$", r"^Gross Premium$", r"^Gross Amount$",
    r"^Value$", r"^value$", r"gross|value",
)
COB_PATTERNS = (
    r"\bcob\b", r"class of business", r"business class",
)
GROSS_PATTERNS = (
    r"^Gross$", r"^Gross Premium$", r"^Gross Amount$", r"gross",
    r"incurred|bruto", r"(claim|loss)\s*(amount|value)",
)
TSI_PATTERNS = (
    r"^TSI\b", r"^Total Sum Insured$", r"^Sum Insured$",
    r"total.*sum.*insured",
)


def _find(data: dict, *patterns) -> str:
    """Mengambil nilai pertama yang terisi dari kolom yang cocok dengan pola header."""
    for pat in patterns:
        for k, v in data.items():
            if re.search(pat, k, re.IGNORECASE):
                val = str(v).strip() if v is not None else ""
                if val and val.lower() not in ("", "nan", "none", "-"):
                    return val
    return ""


def _find_doc_no(data: dict) -> str:
    """Mencari nomor klaim atau dokumen tanpa keliru mengambil nilai tanggal."""
    for pattern in DOC_NO_PATTERNS:
        for header, value in data.items():
            header_name = str(header).strip()
            if not re.search(pattern, header_name, re.IGNORECASE):
                continue
            if any(
                re.search(date_pattern, header_name, re.IGNORECASE)
                for date_pattern in DOC_NO_DATE_HEADER_PATTERNS
            ):
                continue
            candidate = str(value).strip() if value is not None else ""
            if not candidate or candidate.lower() in ("nan", "none", "-"):
                continue
            if re.fullmatch(
                r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})"
                r"(?:[ T].*)?",
                candidate,
            ) and _parse_dol(candidate):
                continue
            return candidate[:255]
    return ""


def _parse_number(val) -> Optional[float]:
    """Mengubah nilai angka dari Excel ke float dengan menangani format pemisah dan tanda negatif."""
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-", "n/a"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1]
    s = s.replace(" ", "").replace("\u00a0", "").replace("Rp", "").replace("$", "")
    has_comma, has_dot = "," in s, "." in s
    if has_comma and has_dot:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif has_comma:
        s = s.replace(",", "") if s.count(",") > 1 else s.replace(",", ".")
    try:
        n = float(s)
    except ValueError:
        return None
    return -n if neg else n


def _parse_decimal(val) -> Optional[Decimal]:
    """Mengubah nilai nominal ke Decimal agar nilai uang tetap presisi."""
    if val is None:
        return None
    value = str(val).strip()
    if not value or value.lower() in ("nan", "none", "-", "n/a"):
        return None
    negative = value.startswith("(") and value.endswith(")")
    if negative:
        value = value[1:-1]
    value = re.sub(r"(?i)\b(?:idr|rp)\b", "", value)
    value = value.replace(" ", "").replace("\u00a0", "").replace("$", "")
    has_comma, has_dot = "," in value, "." in value
    if has_comma and has_dot:
        if value.rfind(",") > value.rfind("."):
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "")
    elif has_comma:
        value = value.replace(",", "") if value.count(",") > 1 else value.replace(",", ".")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def _parse_dol(val) -> Optional[date]:
    """Mengubah berbagai format tanggal Excel menjadi objek date."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-", "n/a"):
        return None
    # Normalize Indonesian month names without depending on the OS locale.
    indonesian_months = {
        "januari": 1, "jan": 1, "februari": 2, "pebruari": 2,
        "feb": 2, "maret": 3, "mar": 3, "april": 4, "apr": 4,
        "mei": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7,
        "agustus": 8, "agu": 8, "ags": 8, "agt": 8,
        "september": 9, "sep": 9, "sept": 9,
        "oktober": 10, "okt": 10, "november": 11, "nov": 11,
        "desember": 12, "des": 12,
    }
    def normalize_indonesian_date(match):
        day, month, year = match.groups()
        month_number = indonesian_months.get(month.casefold())
        if month_number is None:
            return match.group(0)
        return f"{day}/{month_number:02d}/{year}"

    s = re.sub(
        r"(?<!\w)(\d{1,2})[\s./-]+([A-Za-z]+)\.?[\s/-]+(\d{4}|\d{2})(?!\d)",
        normalize_indonesian_date,
        s,
    )
    date_token = (
        r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
        r"|\d{4}[/-]\d{1,2}[/-]\d{1,2}"
        r"|\d{1,2}[- ](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
        r"[- ]\d{2,4})"
    )
    embedded_dol = re.search(
        rf"\bDOL\b\s*[:/-]?\s*({date_token})\b",
        s,
        re.IGNORECASE,
    )
    extracted_date = embedded_dol or re.search(
        rf"(?<!\d)({date_token})(?!\d)",
        s,
    )
    if extracted_date:
        s = extracted_date.group(1)
    if re.fullmatch(r"\d{5}(\.\d+)?", s):
        try:
            from datetime import timedelta
            return date(1899, 12, 30) + timedelta(days=int(float(s)))
        except Exception:
            pass
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y",
                "%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y", "%m-%d-%y",
                "%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%d %b %y",
                "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    try:
        from dateutil import parser as dparser
        return dparser.parse(s, dayfirst=True).date()
    except Exception:
        return None


def _detect_file_name(original: str) -> str:
    """Mengambil nama file dari path upload tanpa menyertakan direktori."""
    if not original:
        return ""
    return re.split(r"[\\/]", original.strip())[-1]


def _normalize_field_name(value: str) -> str:
    """Menormalkan nama field ke format huruf kecil dengan pemisah underscore."""
    return re.sub(r"[^a-z0-9]+", "_", (value or "").strip().lower()).strip("_")


def _canonical_field_name(value: str) -> str:
    """Mengubah alias field yang dikenal menjadi nama field kanonis aplikasi."""
    normalized = _normalize_field_name(value)
    return {
        "claim_no": "doc_no",
        "claim_number": "doc_no",
        "loss_ref": "doc_no",
        "loss_reference": "doc_no",
        "date_of_loss": "dol",
        "loss_date": "dol",
        "net_outstanding": "outstanding",
        "currency_code": "currency",
        "class_of_business": "cob",
        "gross_amount": "gross",
        "total_sum_insured": "tsi",
        "sum_insured": "tsi",
        "insured": "title",
    }.get(normalized, normalized)


def _load_confirmed_upload_mapping(
    db: Session,
    cedant_code: str,
    dataset_type: str,
    sheet_name: str,
    table_id: Optional[int] = None,
) -> tuple[Optional[int], dict]:
    """Mengambil mapping terakhir yang dikonfirmasi dari kolom SQL normal."""
    mapping_table = _mapping_table_for_dataset(dataset_type)
    table_filter = "AND t.table_id = :table_id " if table_id is not None else "AND m.is_active = TRUE "
    params = {
        "cedant_code": cedant_code,
        "dataset_type": dataset_type.upper(),
        "sheet_name": sheet_name,
    }
    if table_id is not None:
        params["table_id"] = table_id
    try:
        rows = db.execute(
            text(
                "SELECT t.table_id, t.mapping_version, f.field_name, "
                "m.header_name, m.column_index "
                f"FROM {webos_table('upload_table')} t "
                f"JOIN {webos_table('upload_batch')} b ON b.batch_id = t.batch_id "
                f"JOIN {mapping_table} m ON m.mapping_version = t.mapping_version "
                "AND m.cedant_code = b.cedant_code "
                f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
                "WHERE b.cedant_code = :cedant_code "
                "AND UPPER(BTRIM(b.dataset_type)) = :dataset_type "
                "AND t.sheet_name = :sheet_name "
                "AND t.status = 'ready' AND t.mapping_version IS NOT NULL "
                "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type "
                f"{table_filter}"
                "ORDER BY t.mapping_version DESC, t.confirmed_at DESC NULLS LAST, "
                "t.table_id DESC"
            ),
            params,
        ).mappings().all()
    except Exception as exc:
        logger.exception("Could not load confirmed upload mapping for cedant=%s", cedant_code)
        raise HTTPException(
            status_code=500,
            detail=f"Gagal membaca mapping dari riwayat upload cedant {cedant_code}.",
        ) from exc
    header_cache: dict[int, list[str]] = {}
    mappings_by_version: dict[int, dict[str, str]] = {}
    for row in rows:
        version = int(row["mapping_version"])
        header_name = row.get("header_name")
        if not header_name and row.get("column_index") is not None:
            table_id = int(row["table_id"])
            if table_id not in header_cache:
                header_cache[table_id] = _table_headers(db, table_id)
            headers = header_cache[table_id]
            column_index = int(row["column_index"])
            if 0 < column_index <= len(headers):
                header_name = headers[column_index - 1]
        if header_name:
            mappings_by_version.setdefault(version, {})[
                str(row["field_name"])
            ] = str(header_name)
    if mappings_by_version:
        version = max(mappings_by_version)
        return version, mappings_by_version[version]
    return None, {}


def _normalize_mapping_value(value: str) -> str:
    """Menormalkan teks header agar perbandingan tidak peka kapitalisasi atau spasi berlebih."""
    return re.sub(r"\s+", " ", (value or "").strip()).casefold()


def _infopack_headers_are_equivalent(field: str, selected: str, configured: str) -> bool:
    """Memeriksa apakah dua nama header memiliki arti yang sama untuk field Infopack tertentu."""
    def semantic_header(value: str) -> str:
        normalized = _normalize_mapping_value(value)
        return re.sub(r"(?:\.\d+|_\d+)$", "", normalized).strip()

    selected_header = semantic_header(selected)
    configured_header = semantic_header(configured)
    if not selected_header or not configured_header:
        return False

    if field == "gross":
        def is_claim_amount(header: str) -> bool:
            if " / " in header and re.fullmatch(r"curr?|currency|ccy|share|rate|%", header.rsplit(" / ", 1)[-1].strip()):
                return False
            if re.search(r"\bpremium\b", header):
                return False
            return bool(
                re.fullmatch(r"gross", header)
                or re.search(r"\bgross\b.*\b(?:claim|loss|amount|value|incurred)\b", header)
                or re.search(r"\b(?:claim|loss)\s*(?:amount|value)\b", header)
                or re.search(r"\bbruto\b(?:.*\b(?:claim|loss|amount)\b)?", header)
            )

        return is_claim_amount(selected_header) and is_claim_amount(configured_header)

    if field == "surplus_outstanding":
        def is_surplus(header: str) -> bool:
            if re.search(r"\bpremium\b|\btsi\b|sum\s*insured|\bpercent|\brate\b", header):
                return False
            return bool(
                re.fullmatch(r"(?:sur\s*plus|spl)", header.rsplit(" / ", 1)[-1].strip())
                or re.search(
                    r"\bsur\s*plus\b.*\b(?:outstanding|os|claim|loss|amount|share)\b",
                    header,
                )
                or re.search(
                    r"\b(?:outstanding|os|claim|loss|amount|share)\b.*\bsur\s*plus\b",
                    header,
                )
            )

        return is_surplus(selected_header) and is_surplus(configured_header)

    if field == "qs_outstanding":
        def is_quota_share(header: str) -> bool:
            if re.search(r"\bpremium\b|\btsi\b|sum\s*insured|\bpercent|\brate\b", header):
                return False
            return bool(
                re.fullmatch(r"(?:q\s*/\s*s|qs|qts)", header.rsplit(" / ", 1)[-1].strip())
                or re.search(r"\bquota[\s_-]*share\b", header)
                or re.search(r"\bq\s*/\s*s\b", header)
                or re.search(
                    r"\b(?:qs|qts)\b.*\b(?:outstanding|os|claim|loss|amount)\b",
                    header,
                )
                or re.search(
                    r"\b(?:outstanding|os|claim|loss|amount)\b.*\b(?:qs|qts)\b",
                    header,
                )
            )

        return is_quota_share(selected_header) and is_quota_share(configured_header)

    equivalent_header_patterns = {
        "loss_ref": INFOPACK_LOSS_REF_PATTERNS,
        "class_code": CLASS_CODE_PATTERNS + COB_PATTERNS,
        "insured": INSURED_PATTERNS,
        "dol": DOL_PATTERNS,
        "currency": CURRENCY_PATTERNS,
        "policy_number": (r"\bpolicy\s*(?:no\.?|number|#)",),
        "policy_comm_date": (
            r"\b(?:policy\s*)?(?:commencement|comm|inception|start)(?:\s*date)?\b",
        ),
        "policy_expiry_date": (
            r"\b(?:policy\s*)?(?:expiry|expiration|end)(?:\s*date)?\b",
        ),
        "tsi": TSI_PATTERNS,
    }

    patterns = equivalent_header_patterns.get(field)
    if not patterns:
        return False

    def matches_field(header: str) -> bool:
        if field in {"surplus_outstanding", "qs_outstanding"} and re.search(
            r"\bpremium\b", header
        ):
            return False
        target = header.rsplit(" / ", 1)[-1] if field == "currency" else header.replace(" / ", " ")
        return any(re.search(pattern, target, re.IGNORECASE) for pattern in patterns)

    return matches_field(selected_header) and matches_field(configured_header)


def _infopack_header_matches_field(field: str, header: str) -> bool:
    """Memeriksa apakah header sesuai dengan nama kanonis suatu field Infopack."""
    canonical_headers = {
        "loss_ref": "Loss Ref / Claim No",
        "class_code": "Class Code",
        "insured": "Insured Name",
        "dol": "Date of Loss",
        "gross": "Gross (100% Claim)",
        "surplus_outstanding": "Surplus Outstanding",
        "qs_outstanding": "QS Outstanding",
        "currency": "Currency",
        "policy_number": "Policy Number",
        "policy_comm_date": "Policy Commencement Date",
        "policy_expiry_date": "Policy Expiry Date",
        "tsi": "Total Sum Insured",
    }
    canonical = canonical_headers.get(field)
    return bool(
        canonical
        and _infopack_headers_are_equivalent(field, header, canonical)
    )


def _match_infopack_mapping_header(
    configured_header: str,
    headers: list[str],
) -> Optional[str]:
    """Mencari header Excel yang sama dengan header rule melalui pencocokan teks dan bentuk ringkas."""
    normalized = _normalize_mapping_value(configured_header)
    exact = next(
        (
            header
            for header in headers
            if _normalize_mapping_value(header) == normalized
        ),
        None,
    )
    if exact:
        return exact

    def compact(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", _normalize_mapping_value(value))

    compact_configured = compact(configured_header)
    compact_matches = [
        header
        for header in headers
        if compact(header) == compact_configured
    ]
    if len(compact_matches) == 1:
        return compact_matches[0]

    without_number_suffix = re.sub(r"(?:no|number)$", "", compact_configured)
    suffix_matches = [
        header
        for header in headers
        if compact(header) == without_number_suffix
    ]
    return suffix_matches[0] if len(suffix_matches) == 1 else None


def _match_infopack_field_header(
    configured_header: str,
    field_name: str,
    headers: list[str],
) -> Optional[str]:
    """Mencocokkan header rule ke header upload secara langsung atau berdasarkan arti field."""
    exact_match = _match_infopack_mapping_header(configured_header, headers)
    if exact_match and " / " in exact_match and field_name in {"gross", "currency", "surplus_outstanding", "qs_outstanding"} and not _infopack_header_matches_field(field_name, exact_match):
        exact_match = None
    if exact_match:
        return exact_match

    semantic_matches = [
        header
        for header in headers
        if _infopack_headers_are_equivalent(field_name, configured_header, header)
    ]
    return semantic_matches[0] if len(semantic_matches) == 1 else None


def _is_unnamed_header(header: Optional[str]) -> bool:
    """Memeriksa apakah nama header merupakan placeholder untuk sel header kosong."""
    return bool(
        header
        and re.fullmatch(
            r"unnamed:\s*\d+(?:\.\d+)?",
            str(header).strip(),
            re.IGNORECASE,
        )
    )


def _header_library_key(header: Optional[str]) -> Optional[str]:
    if not header or not str(header).strip() or _is_unnamed_header(header) or str(header).startswith("[Tanpa header —"):
        return None
    return " ".join(str(header).split()).lower()


def _build_header_library_insert_rows(
    headers: list[str],
    existing_rows: list[dict],
) -> list[dict]:
    """Reuse per-cedant/dataset header indexes and preserve sheet source positions."""
    canonical_by_header: dict[str, int] = {}
    last_index = 0
    for row in existing_rows:
        index = row.get("column_index")
        if index is None:
            continue
        index = int(index)
        last_index = max(last_index, index)
        key = _header_library_key(row.get("original_header"))
        if key:
            canonical_by_header.setdefault(key, index)

    insert_rows = []
    for source_column_index, header in enumerate(headers, start=1):
        original_header = (
            None
            if not str(header).strip() or _is_unnamed_header(header)
            else header
        )
        key = _header_library_key(original_header)
        column_index = canonical_by_header.get(key) if key else None
        if column_index is None:
            last_index += 1
            column_index = last_index
            if key:
                canonical_by_header[key] = column_index
        insert_rows.append(
            {
                "column_index": column_index,
                "source_column_index": source_column_index,
                "original_header": original_header,
            }
        )
    return insert_rows


def _header_library_insert_rows(
    db: Session,
    cedant_code: str,
    dataset_type: str,
    headers: list[str],
) -> list[dict]:
    normalized_dataset_type = _dataset_type(dataset_type)
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": f"header-library-index:{cedant_code}:{normalized_dataset_type}"},
    )
    existing_rows = db.execute(
        text(
            "SELECT hl.original_header, hl.column_index "
            f"FROM {webos_table('header_library')} hl "
            f"JOIN {webos_table('upload_table')} ut ON ut.table_id = hl.table_id "
            f"JOIN {webos_table('upload_batch')} ub ON ub.batch_id = ut.batch_id "
            "WHERE COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code) "
            "= :cedant_code "
            "AND UPPER(COALESCE(NULLIF(BTRIM(hl.dataset_type), ''), ub.dataset_type)) "
            "= :dataset_type "
            "ORDER BY ub.uploaded_at ASC NULLS LAST, hl.table_id ASC, "
            "hl.source_column_index ASC, hl.header_id ASC"
        ),
        {
            "cedant_code": cedant_code,
            "dataset_type": normalized_dataset_type,
        },
    ).mappings().all()
    return _build_header_library_insert_rows(headers, existing_rows)


def _resolve_mapping_catalog_indexes(
    db: Session,
    cedant_code: str,
    dataset_type: str,
    mapping: dict[str, str],
    table_id: Optional[int] = None,
) -> dict[str, Optional[int]]:
    """Resolve catalog identities, never infer them from Excel column positions."""
    sheet_filter = "AND h.table_id = :table_id " if table_id is not None else ""
    parameters = {
        "cedant_code": cedant_code,
        "dataset_type": _dataset_type(dataset_type),
    }
    if table_id is not None:
        parameters["table_id"] = header_owner(db, table_id)
    rows = db.execute(
        text(
            "SELECT h.original_header, h.column_index, h.source_column_index "
            f"FROM {webos_table('header_library')} h "
            f"JOIN {webos_table('upload_table')} t ON t.table_id = h.table_id "
            f"JOIN {webos_table('upload_batch')} b ON b.batch_id = t.batch_id "
            "WHERE COALESCE(NULLIF(BTRIM(h.cedant_code), ''), b.cedant_code) "
            "= :cedant_code "
            "AND UPPER(BTRIM(COALESCE(NULLIF(BTRIM(h.dataset_type), ''), "
            "b.dataset_type))) = :dataset_type "
            "AND h.column_index IS NOT NULL "
            + sheet_filter
        ),
        parameters,
    ).mappings().all()
    by_header: dict[str, set[int]] = {}
    by_source: dict[int, set[int]] = {}
    for row in rows:
        index = int(row["column_index"])
        key = _header_library_key(row.get("original_header"))
        if key:
            by_header.setdefault(key, set()).add(index)
        if table_id is not None and row.get("source_column_index") is not None:
            by_source.setdefault(int(row["source_column_index"]), set()).add(index)

    resolved = {}
    for field_name, header in mapping.items():
        key = _header_library_key(header)
        if key:
            candidates = by_header.get(key, set())
        else:
            source_index = _unnamed_header_column_index(header)
            candidates = by_source.get(source_index, set()) if table_id is not None else set()
        if len(candidates) > 1:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Header '{header}' memiliki beberapa nomor katalog "
                    f"untuk cedant {cedant_code}: {sorted(candidates)}. "
                    "Periksa header library sebelum menyimpan mapping."
                ),
            )
        resolved[field_name] = next(iter(candidates)) if candidates else None
    return resolved


def _refresh_mapping_catalog_indexes(
    db: Session,
    context: dict,
    version: int,
    mapping: dict[str, str],
    catalog: list[dict],
    indexes: dict[str, Optional[int]],
) -> None:
    """Backfill/reconcile indexes when an existing mapping version is reused."""
    field_ids = _mapping_field_ids(catalog)
    updates = [
        {
            "cedant_code": context["cedant_code"],
            "mapping_version": version,
            "field_id": field_ids[field_name],
            "column_index": indexes[field_name],
        }
        for field_name in mapping
        if field_name in field_ids and indexes.get(field_name) is not None
    ]
    if updates:
        mapping_table = _mapping_table_for_dataset(context["dataset_type"])
        db.execute(
            text(
                f"UPDATE {mapping_table} SET column_index = :column_index "
                "WHERE cedant_code = :cedant_code "
                "AND mapping_version = :mapping_version "
                "AND field_id = :field_id AND source_type = 'column' "
                "AND column_index IS DISTINCT FROM :column_index"
            ),
            updates,
        )


def _unnamed_header_column_index(header: str) -> Optional[int]:
    """Mengubah nomor pada header Unnamed menjadi indeks kolom Excel berbasis satu."""
    match = re.fullmatch(
        r"unnamed:\s*(\d+)(?:\.\d+)?",
        str(header).strip(),
        re.IGNORECASE,
    )
    return int(match.group(1)) + 1 if match else None


def _infer_headerless_loss_ref(
    headers: list[str],
    sample_rows: list[dict],
) -> Optional[str]:
    """Mencari kandidat Loss Ref tanpa header dari posisi kolom dan contoh nilainya."""
    for index, header in enumerate(headers):
        if (
            not _is_unnamed_header(header)
            or _unnamed_header_column_index(header) != index + 1
            or index == 0
            or index + 1 >= len(headers)
        ):
            continue
        previous_header = _normalize_mapping_value(headers[index - 1])
        next_header = _normalize_mapping_value(headers[index + 1])
        if "policy" not in previous_header or not (
            "insured" in next_header or "name" in next_header
        ):
            continue
        values = [
            str(row.get(header) or "").strip()
            for row in sample_rows
            if isinstance(row, dict) and row.get(header) not in (None, "")
        ][:10]
        if values and all(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./_-]*", value)
            and re.search(r"\d", value)
            for value in values
        ):
            return header
    return None


def _mapping_table_for_dataset(dataset_type: str) -> str:
    """Memilih tabel database Mapping Rules berdasarkan jenis dataset."""
    if str(dataset_type).strip().upper() == "INFOPACK":
        return webos_table("mapping_infopack")
    if str(dataset_type).strip().upper() == "OS CEDANT":
        return webos_table("mapping_cedant")
    raise ValueError(f"Dataset mapping tidak didukung: {dataset_type}")


def _load_column_mapping(
    db: Session,
    cedant_code: str,
    sheet_name: str,
    is_infopack: bool,
    file_name: Optional[str] = None,
) -> dict:
    """
    Load mappings from the dataset-specific mapping table.
    Returns dict: { field_name: excel_column_name }
    Misal: { "doc_no": "DocNo", "dol": "DOL", "outstanding": "Amount_Net_OS" }

    Rules are shared by cedant and dataset because the WEBOS mapping tables
    do not contain a sheet or file scope column.
    """
    if not cedant_code:
        return {}
    mapping_table = _mapping_table_for_dataset(
        "INFOPACK" if is_infopack else "OS CEDANT"
    )
    try:
        rows = db.execute(
            text(
                "SELECT m.header_name AS excel_name, f.field_name, "
                "m.mapping_version "
                f"FROM {mapping_table} m "
                f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
                "WHERE m.cedant_code = :cc "
                "AND m.is_active = TRUE "
                "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type "
                "ORDER BY m.mapping_version DESC"
            ),
            {
                "cc": cedant_code,
                "dataset_type": "INFOPACK" if is_infopack else "OS CEDANT",
            },
        ).mappings().all()
    except Exception as exc:
        logger.exception("Could not load upload mapping for cedant=%s", cedant_code)
        raise HTTPException(
            status_code=500,
            detail=f"Gagal membaca mapping kolom untuk cedant {cedant_code}.",
        ) from exc

    active_mapping = {}
    if not is_infopack:
        by_version: dict[int, dict[str, str]] = {}
        for row in rows:
            excel_name = (row.get("excel_name") or "").strip()
            field_name = _canonical_field_name(row.get("field_name") or "")
            if not excel_name or not field_name:
                continue
            by_version.setdefault(int(row["mapping_version"]), {}).setdefault(
                field_name, excel_name
            )
        for _, version_mapping in sorted(by_version.items(), reverse=True):
            if {"doc_no", "outstanding"} <= version_mapping.keys():
                active_mapping = version_mapping
                break
        if not active_mapping and by_version:
            active_mapping = by_version[max(by_version)]

    else:
        by_version: dict[int, dict[str, str]] = {}
        for row in rows:
            excel_name = row.get("excel_name") or ""
            field_name = _mapping_key(row.get("field_name") or "")
            if not excel_name or not field_name:
                continue

            version = int(row["mapping_version"])
            by_version.setdefault(version, {}).setdefault(field_name, excel_name)
        if by_version:
            active_mapping = by_version[max(by_version)]

    _, stored_mapping = _load_confirmed_upload_mapping(
        db,
        cedant_code,
        "INFOPACK" if is_infopack else "OS CEDANT",
        sheet_name,
    )
    history_mapping = {
        (
            _mapping_key(str(field_name))
            if is_infopack
            else _canonical_field_name(str(field_name))
        ): str(header).strip()
        for field_name, header in stored_mapping.items()
        if header is not None and str(header).strip()
    }
    if is_infopack and rows:
        return active_mapping
    return {**history_mapping, **active_mapping}


def _build_os_mapping_profiles(rows: list[dict]) -> list[dict]:
    """Menyusun profil Mapping Rules OS Cedant per cedant dan versi."""
    profiles = {}
    for row in rows:
        if str(row.get("dataset_type") or "").strip().upper() != "OS CEDANT":
            continue
        excel_name = str(row.get("excel_name") or "").strip()
        field_name = _canonical_field_name(str(row.get("field_name") or ""))
        if not field_name or not excel_name:
            continue

        cedant_code = str(row.get("cedant_code") or "").strip()
        cedant_name = str(row.get("cedant_name") or cedant_code or "—").strip()
        version = int(row.get("mapping_version") or 0)
        key = (cedant_code, version)
        profile = profiles.setdefault(
            key,
            {
                "tipe_data": "OS Cedant",
                "cedant": cedant_name,
                "cedantCode": cedant_code,
                "sheetNames": [],
                "sheetMet": "All sheets",
                "mappingVersion": version,
                "mapping": {},
            },
        )
        profile["mapping"].setdefault(field_name, excel_name)

    result = list(profiles.values())
    for profile in result:
        profile["lossRef"] = profile["mapping"].get("doc_no", "—")
        profile["outstanding"] = profile["mapping"].get("outstanding", "—")
        profile["dateOfLoss"] = profile["mapping"].get("dol", "—")
        profile["status"] = (
            "READY" if {"doc_no", "outstanding"} <= profile["mapping"].keys() else "INCOMPLETE"
        )
    return result


def _build_mapping_version_profiles(rows: list[dict]) -> list[dict]:
    """Menyusun seluruh versi Mapping Rules menjadi profil untuk ditampilkan di UI."""
    profiles = {}
    for row in rows:
        dataset_type = str(row.get("dataset_type") or "").strip().upper()
        if dataset_type not in {"OS CEDANT", "INFOPACK"}:
            continue
        field_name = _canonical_field_name(row.get("field_name") or "")
        header_name = str(row.get("excel_name") or "").strip()
        if not field_name or not header_name:
            continue

        cedant_code = str(row.get("cedant_code") or "")
        version = int(row.get("mapping_version") or 0)
        key = (cedant_code, dataset_type, version)
        profile = profiles.setdefault(
            key,
            {
                "tipe_data": "Infopack" if dataset_type == "INFOPACK" else "OS Cedant",
                "cedant": row.get("cedant_name") or cedant_code or "—",
                "cedantCode": cedant_code,
                "sheetNames": [],
                "sheetMet": "All sheets",
                "mappingVersion": version,
                "versionToken": 0,
                "mapping": {},
            },
        )
        profile["versionToken"] = max(profile["versionToken"], int(row.get("mapping_id") or 0))
        profile["mapping"].setdefault(field_name, header_name)

    return sorted(
        profiles.values(),
        key=lambda profile: (
            profile["tipe_data"],
            profile["cedant"].casefold(),
            profile["sheetMet"].casefold(),
            profile["mappingVersion"],
        ),
    )


def _normalize_manual_mapping(mapping: dict, catalog: list[dict]) -> dict[str, str]:
    """Memvalidasi dan menormalkan mapping yang dikirim pengguna sebelum disimpan."""
    if not isinstance(mapping, dict) or not mapping:
        raise HTTPException(status_code=422, detail="Mapping harus berisi field dan header.")

    column_fields = {
        _mapping_key(str(field["field_name"])): field
        for field in catalog
        if field.get("default_source") == "column"
    }
    normalized = {}
    for raw_field, raw_header in mapping.items():
        field_key = _mapping_key(str(raw_field))
        field = column_fields.get(field_key)
        if not field:
            raise HTTPException(
                status_code=422,
                detail=f"Field mapping '{raw_field}' bukan field kolom yang tersedia.",
            )
        if not isinstance(raw_header, str) or not raw_header.strip():
            raise HTTPException(
                status_code=422,
                detail=f"Header untuk field '{raw_field}' wajib diisi.",
            )
        canonical_field = _canonical_field_name(str(field["field_name"]))
        if canonical_field in normalized:
            raise HTTPException(
                status_code=422,
                detail=f"Field mapping '{canonical_field}' dikirim lebih dari sekali.",
            )
        normalized[canonical_field] = raw_header.strip()
    return normalized


@router.get("/mappings", summary="Ambil mapping kolom aktif dari database")
def get_column_mappings(db: Session = Depends(get_db)):
    """Mengambil profil Mapping Rules, riwayat versi, field, dan daftar cedant dari database."""
    from ..models.database import DB_MODE, DB_LAST_ERROR

    try:
        mapping_rows = []
        for mapping_key, dataset_type in (
            ("mapping_cedant", "OS CEDANT"),
            ("mapping_infopack", "INFOPACK"),
        ):
            mapping_rows.extend(
                dict(row)
                for row in db.execute(
                    text(
                        "SELECT m.cedant_code, "
                        "COALESCE(NULLIF(BTRIM(c.cedant_name), ''), m.cedant_code) "
                        "AS cedant_name, m.header_name AS excel_name, f.field_name, "
                        "f.dataset_type, m.mapping_version, m.mapping_id, m.is_active "
                        f"FROM {webos_table(mapping_key)} m "
                        f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
                        f"LEFT JOIN {webos_table('oscedant_code')} c "
                        "ON c.cedant_code = m.cedant_code "
                        "WHERE UPPER(BTRIM(f.dataset_type)) = :dataset_type "
                        "ORDER BY cedant_name, cedant_code, m.mapping_version, f.field_name"
                    ),
                    {"dataset_type": dataset_type},
                ).mappings().all()
            )
        mapping_fields = db.execute(
            text(
                "SELECT field_name, dataset_type, default_source "
                f"FROM {webos_table('master_field')} ORDER BY field_id"
            )
        ).mappings().all()
        cedants = db.execute(
            text(
                "SELECT DISTINCT ON (cedant_code) cedant_code, cedant_short_name, "
                "COALESCE(NULLIF(BTRIM(cedant_name), ''), cedant_code) AS cedant_name "
                f"FROM {webos_table('oscedant_code')} "
                "WHERE cedant_code IS NOT NULL "
                "AND LOWER(BTRIM(COALESCE(is_active::text, ''))) "
                "IN ('active', 'true', 't', '1') "
                "ORDER BY cedant_code, cedant_name"
            )
        ).mappings().all()
    except Exception as exc:
        return {
            "profiles": [],
            "cedants": [],
            "mapping_versions": [],
            "mapping_fields": [],
            "db_connected": False,
            "db_mode": DB_MODE,
            "db_error": DB_LAST_ERROR or str(exc),
        }

    normalized_mapping_fields = {}
    for row in mapping_fields:
        if row.get("default_source") != "column":
            continue
        dataset_type = str(row.get("dataset_type") or "").strip().upper()
        field_name = _canonical_field_name(str(row.get("field_name") or ""))
        if dataset_type not in {"OS CEDANT", "INFOPACK"} or not field_name:
            continue
        key = (dataset_type, field_name)
        normalized_mapping_fields.setdefault(
            key,
            {
                "field_name": field_name,
                "dataset_type": "Infopack" if dataset_type == "INFOPACK" else "OS Cedant",
            },
        )

    version_profiles = _build_mapping_version_profiles(
        [row for row in mapping_rows if row.get("is_active", True)]
    )
    latest_profiles = {}
    for profile in version_profiles:
        key = (profile["cedantCode"], profile["tipe_data"])
        current = latest_profiles.get(key)
        if current is None or profile["mappingVersion"] > current["mappingVersion"]:
            latest_profiles[key] = profile

    result = list(latest_profiles.values())
    for profile in result:
        field_names = set(profile["mapping"])
        is_infopack = profile["tipe_data"] == "Infopack"
        profile["lossRef"] = (
            profile["mapping"].get("doc_no")
            or profile["mapping"].get("title")
            or "—"
        )
        profile["outstanding"] = (
            profile["mapping"].get("outstanding")
            or profile["mapping"].get("value")
            or profile["mapping"].get("gross")
            or "—"
        )
        profile["dateOfLoss"] = profile["mapping"].get("dol", "—")
        profile["status"] = (
            "READY"
            if (
                is_infopack
                and field_names & {"class_code", "classcode", "title"}
            )
            or (
                not is_infopack
                and {"doc_no", "outstanding"} <= field_names
            )
            else "INCOMPLETE"
        )
    return {
        "profiles": result,
        "mapping_versions": version_profiles,
        "mapping_fields": list(normalized_mapping_fields.values()),
        "cedants": [
            {
                "cedant_code": row["cedant_code"],
                "cedant_name": row["cedant_name"],
                "cedant_short_name": row.get("cedant_short_name"),
            }
            for row in cedants
        ],
        "db_connected": True,
    }


@router.post("/mappings", summary="Tambahkan versi mapping untuk cedant")
def add_mapping_version(
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    session_id: str = Depends(get_session_id),
):
    """Memvalidasi lalu menyimpan satu versi Mapping Rules baru untuk cedant dan dataset."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="Payload mapping harus berupa object.")
    raw_dataset_type = str(
        payload.get("dataset_type") or payload.get("tipe_data") or ""
    ).strip()
    normalized_dataset_type = _normalize_field_name(raw_dataset_type)
    if normalized_dataset_type in {"infopack", "info_pack", "info_pack_claim"}:
        dataset_type = "INFOPACK"
    elif normalized_dataset_type in {"os_cedant", "os_claim_cedant", "os_claim"}:
        dataset_type = "OS CEDANT"
    else:
        raise HTTPException(
            status_code=422,
            detail="Dataset harus OS Cedant atau Infopack.",
        )

    cedant_code = str(payload.get("cedant_code") or "").strip()
    if not cedant_code:
        raise HTTPException(status_code=422, detail="Kode cedant wajib dipilih.")
    mapping = payload.get("mapping")
    replacement = payload.get("replace_version")
    if replacement is not None and (
        not isinstance(replacement, dict)
        or any(type(replacement.get(key)) is not int or replacement[key] < 1
               for key in ("version_number", "version_token"))
    ):
        raise HTTPException(status_code=422, detail="Identitas versi mapping tidak valid.")

    try:
        cedant_record = db.execute(
            text(
                f"SELECT cedant_code FROM {webos_table('oscedant_code')} "
                "WHERE cedant_code = :cedant_code"
            ),
            {"cedant_code": cedant_code},
        ).first()
        if not cedant_record:
            raise HTTPException(
                status_code=422,
                detail=f"Kode cedant '{cedant_code}' tidak terdaftar.",
            )

        catalog = _load_field_catalog(db, dataset_type)
        normalized_mapping = _normalize_manual_mapping(mapping, catalog)
        catalog = _register_mapped_insured(db, dataset_type, normalized_mapping, catalog)
        mapping_table = _mapping_table_for_dataset(dataset_type)
        field_by_key = {
            _mapping_key(str(field["field_name"])): field
            for field in catalog
            if field.get("default_source") == "column"
        }
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {
                "lock_key": (
                    f"claim-on-duty:mapping:{cedant_code}:{dataset_type}"
                )
            },
        )
        if replacement is not None:
            _archive_active_mapping_version(
                db, cedant_code, dataset_type,
                replacement["version_number"], replacement["version_token"],
            )
        max_version = db.execute(
            text(
                "SELECT MAX(m.mapping_version) "
                f"FROM {mapping_table} m "
                f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
                "WHERE m.cedant_code = :cedant_code "
                "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type"
            ),
            {"cedant_code": cedant_code, "dataset_type": dataset_type},
        ).scalar()
        max_upload_version = db.execute(
            text(
                "SELECT MAX(t.mapping_version) "
                f"FROM {webos_table('upload_table')} t "
                f"JOIN {webos_table('upload_batch')} b ON b.batch_id = t.batch_id "
                "WHERE b.cedant_code = :cedant_code "
                "AND UPPER(BTRIM(b.dataset_type)) = :dataset_type"
            ),
            {"cedant_code": cedant_code, "dataset_type": dataset_type},
        ).scalar()
        version = max(int(max_version or 0), int(max_upload_version or 0)) + 1
        catalog_indexes = _resolve_mapping_catalog_indexes(
            db, cedant_code, dataset_type, normalized_mapping
        )
        inserts = [
            {
                "cedant_code": cedant_code,
                "field_id": int(field_by_key[_mapping_key(field_name)]["field_id"]),
                "mapping_version": version,
                "source_type": "column",
                "column_index": catalog_indexes[field_name],
                "header_name": header_name,
                "created_by": session_id,
            }
            for field_name, header_name in normalized_mapping.items()
        ]
        _synchronize_mapping_table_identity(db, mapping_table)
        db.execute(
            text(
                f"INSERT INTO {mapping_table} "
                "(cedant_code, field_id, mapping_version, source_type, column_index, "
                "header_name, is_active, created_by) "
                "VALUES (:cedant_code, :field_id, :mapping_version, :source_type, "
                ":column_index, :header_name, TRUE, :created_by)"
            ),
            inserts,
        )
        db.commit()
        return {
            "cedant_code": cedant_code,
            "dataset_type": dataset_type,
            "sheet_names": [],
            "mapping_version": version,
            "mapping": normalized_mapping,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        logger.exception("Failed creating mapping version")
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=_safe_user_error_message(exc, "Gagal menambahkan mapping"),
        ) from exc


def _extract_cedant_row_with_mapping(
    r: dict,
    cedant_code: str,
    bulan: str,
    tahun: str,
    file_name: str,
    sheet_name: str,
    col_map: dict,
) -> dict:
    """
    Versi _extract_cedant_row yang menggunakan column mapping dari DB.
    col_map: { field_name: excel_column_name }
    Misal: { "doc_no": "DocNo", "dol": "DOL", "outstanding": "Amount_Net_OS" }
    """
    data = r.get("data", {})

    normalized_columns = {
        _normalize_mapping_value(str(column)): column for column in data
    }

    def mapped_value(field: str) -> str:
        excel_col = col_map.get(field)
        if not excel_col:
            return ""
        column = normalized_columns.get(_normalize_mapping_value(excel_col))
        value = data.get(column) if column is not None else None
        result = str(value).strip() if value is not None else ""
        return result if result.lower() not in ("", "nan", "none", "-") else ""

    def get_col(field: str, fallback_patterns: tuple) -> str:
        """Ambil nilai dari data menggunakan mapping atau fallback patterns."""
        value = mapped_value(field)
        if value:
            return value
        # Fallback ke pattern matching
        return _find(data, *fallback_patterns)

    # doc_no
    doc_no_raw = mapped_value("doc_no") or _find_doc_no(data) or None
    if not doc_no_raw:
        # Fallback ke pk
        pk_raw = str(r.get("pk") or "").strip()
        if pk_raw.lower() not in ("", "nan", "none", "-") and not _parse_dol(pk_raw):
            doc_no_raw = pk_raw

    # dol
    raw_dol = get_col("dol", DOL_PATTERNS)
    dol = _parse_dol(raw_dol) if raw_dol else None

    # outstanding
    raw_os = get_col("outstanding", OUTSTANDING_PATTERNS)
    outstanding = _parse_number(raw_os) if raw_os else None

    # currency
    currency = get_col("currency", CURRENCY_PATTERNS) or None
    if currency and len(currency) > 10:
        currency = currency[:10]

    return {
        "cedant_code": (cedant_code or "")[:50] or None,
        "doc_no":      (doc_no_raw or "")[:255] or None,
        "dol":         dol,
        "outstanding": outstanding,
        "currency":    currency,
        "month":       int(bulan) if bulan and str(bulan).isdigit() else None,
        "year":        int(tahun) if tahun and str(tahun).isdigit() else None,
        "file_name":   file_name or None,
        "sheet_name":  sheet_name or None,
    }


def _resolve_cedant_code(db: Session, cedant_name: str) -> Optional[str]:
    """Look up a cedant code from the existing cedant master."""
    if not cedant_name:
        return None
    name = cedant_name.strip()
    try:
        exact_codes = db.execute(
            text(
                f"SELECT DISTINCT cedant_code FROM {webos_table('oscedant_code')} "
                "WHERE LOWER(BTRIM(cedant_name)) = LOWER(:name) "
                "AND cedant_code IS NOT NULL"
            ),
            {"name": name},
        ).scalars().all()
        if len(exact_codes) == 1:
            return exact_codes[0]

        partial_codes = db.execute(
            text(
                f"SELECT DISTINCT cedant_code FROM {webos_table('oscedant_code')} "
                "WHERE LOWER(cedant_name) LIKE LOWER(:pattern) AND cedant_code IS NOT NULL"
            ),
            {"pattern": f"%{name}%"},
        ).scalars().all()
        return partial_codes[0] if len(partial_codes) == 1 else None
    except Exception as exc:
        logger.exception("Could not resolve cedant code for name=%s", name)
        raise HTTPException(status_code=500, detail="Gagal mencari kode cedant.") from exc


def _detect_cedant_from_mapping(db: Session, rows: list, sheet_name: str):
    """Resolve a cedant from active or previously confirmed mappings."""
    data = next((row.get("data") for row in rows if row.get("data")), {})
    headers = {_normalize_mapping_value(str(header)) for header in data}
    if not headers:
        return None, None

    try:
        mappings = db.execute(
            text(
                "SELECT m.cedant_code, c.cedant_name, m.header_name AS excel_name, "
                "f.field_name "
                f"FROM {webos_table('mapping_cedant')} m "
                f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
                f"LEFT JOIN {webos_table('oscedant_code')} c ON c.cedant_code = m.cedant_code "
                "WHERE m.is_active = TRUE AND m.cedant_code IS NOT NULL "
                "AND UPPER(BTRIM(f.dataset_type)) = 'OS CEDANT'"
            )
        ).mappings().all()
    except Exception as exc:
        logger.exception("Could not detect cedant from saved mappings")
        raise HTTPException(
            status_code=500,
            detail="Gagal mendeteksi cedant dari mapping tersimpan.",
        ) from exc

    candidates = {}
    for mapping in mappings:
        field_name = _canonical_field_name(mapping.get("field_name") or "")
        if field_name not in {"doc_no", "outstanding", "dol", "currency"}:
            continue
        excel_name = mapping.get("excel_name") or ""
        if _normalize_mapping_value(excel_name) not in headers:
            continue

        code = mapping["cedant_code"]
        candidate = candidates.setdefault(
            code, {"name": mapping.get("cedant_name"), "fields": set()}
        )
        candidate["fields"].add(field_name)

    candidates = {
        code: candidate
        for code, candidate in candidates.items()
        if "doc_no" in candidate["fields"]
    }
    if not candidates:
        return None, None

    best_score = max(len(candidate["fields"]) for candidate in candidates.values())
    best = [
        (code, candidate)
        for code, candidate in candidates.items()
        if len(candidate["fields"]) == best_score
    ]
    if len(best) != 1:
        logger.warning(
            "Cedant mapping is ambiguous for sheet=%s (%s candidates)",
            sheet_name,
            len(best),
        )
        return None, None

    code, candidate = best[0]
    return code, candidate["name"]


def _extract_cedant_row(r, cedant_code, bulan, tahun, file_name, sheet_name):
    """Membentuk record OS Cedant dari satu baris Excel dengan pencarian header berbasis pola."""
    data = r.get("data", {})

    # doc_no: gunakan pk langsung (itu adalah loss ref / claim no dari kolom mapping)
    pk_raw = str(r.get("pk") or "").strip()
    if pk_raw.lower() in ("nan", "none", "-"):
        pk_raw = ""

    # Cek apakah pk berbentuk pure tanggal (mis "2026-07-23 00:00:00" atau "23/07/2026")
    # Jika iya, coba cari doc_no dari kolom lain di data
    _is_date_pk = False
    if pk_raw:
        parsed = _parse_dol(pk_raw)
        if parsed and re.match(r"^\d{4}-\d{2}-\d{2}|^\d{2}/\d{2}/\d{4}|^\d{2}-\d{2}-\d{4}", pk_raw):
            _is_date_pk = True

    if _is_date_pk:
        # Cari dari kolom yang namanya mengandung "ref", "no", "claim" tapi BUKAN date/dol
        doc_no = _find_doc_no(data) or None
    else:
        doc_no = pk_raw[:255] if pk_raw else _find_doc_no(data) or None

    # dol: cari dari DOL patterns di data
    raw_dol = _find(data, *DOL_PATTERNS)
    dol = _parse_dol(raw_dol) if raw_dol else None

    # outstanding
    raw_os = _find(data, *OUTSTANDING_PATTERNS)
    outstanding = _parse_number(raw_os) if raw_os else None

    # currency
    currency = _find(data, *CURRENCY_PATTERNS) or None
    if currency and len(currency) > 10:
        currency = currency[:10]

    return {
        "cedant_code": (cedant_code or "")[:50] or None,
        "doc_no":      doc_no or None,
        "dol":         dol,
        "outstanding": outstanding,
        "currency":    currency,
        "month":       int(bulan) if bulan and str(bulan).isdigit() else None,
        "year":        int(tahun) if tahun and str(tahun).isdigit() else None,
        "file_name":   file_name or None,
        "sheet_name":  sheet_name or None,
    }


def _extract_infopack_row(
    r, cedant_code, bulan, tahun, file_name, sheet_name, row_index, col_map=None
):
    """Membentuk record Infopack dari satu baris Excel menggunakan mapping dan fallback header."""
    data = r.get("data", {})
    col_map = col_map or {}
    normalized_columns = {
        _normalize_mapping_value(str(column)): column for column in data
    }

    def get_col(field, fallback_patterns):
        excel_col = col_map.get(field)
        if excel_col:
            column = normalized_columns.get(_normalize_mapping_value(str(excel_col)))
            value = data.get(column) if column is not None else None
            mapped_value = str(value).strip() if value is not None else ""
            if mapped_value and mapped_value.lower() not in ("nan", "none", "-"):
                return mapped_value
        return _find(data, *fallback_patterns)

    class_code = get_col("class_code", CLASS_CODE_PATTERNS) or None
    if class_code and len(class_code) > 50:
        class_code = class_code[:50]
    title = get_col("title", INSURED_PATTERNS) or None
    value = get_col("value", VALUE_PATTERNS) or None
    loss_ref = get_col("loss_ref", INFOPACK_LOSS_REF_PATTERNS) or None
    raw_dol = get_col("dol", DOL_PATTERNS)
    raw_gross = get_col("gross", GROSS_PATTERNS)
    raw_tsi = get_col("tsi", TSI_PATTERNS)
    cob = get_col("cob", COB_PATTERNS) or None
    raw_surplus_outstanding = get_col(
        "surplus_outstanding",
        (r"\bsurplus\b.*\b(outstanding|os)\b", r"\bsurplus\s*(?:os|outstanding)\b"),
    )
    raw_qs_outstanding = get_col(
        "qs_outstanding",
        (r"\b(?:qs|quota\s*share)\b.*\b(outstanding|os)\b",),
    )
    if cob and len(cob) > 100:
        cob = cob[:100]
    return {
        "cedant_code": (cedant_code or "")[:50] or None,
        "class_code":  class_code,
        "title":       title,
        "value":       value,
        "loss_ref":    loss_ref,
        "row_index":   row_index,
        "month":       int(bulan) if bulan and str(bulan).isdigit() else None,
        "year":        int(tahun) if tahun and str(tahun).isdigit() else None,
        "file_name":   file_name or None,
        "sheet_name":  sheet_name or None,
        "dol":         _parse_dol(raw_dol) if raw_dol else None,
        "_raw_dol":    raw_dol,
        "cob":         cob,
        "gross":       _parse_decimal(raw_gross),
        "_raw_gross":  raw_gross,
        "tsi":         _parse_decimal(raw_tsi),
        "surplus_outstanding": _parse_decimal(raw_surplus_outstanding),
        "qs_outstanding": _parse_decimal(raw_qs_outstanding),
        "_raw_surplus_outstanding": raw_surplus_outstanding,
        "_raw_qs_outstanding": raw_qs_outstanding,
    }


def _raw_primary_key(row: dict, row_index: int, rows_by_source_index: dict) -> str:
    """Menentukan nilai primary key untuk arsip raw row dari hasil normalisasi atau sumber baris."""
    mapped_row = rows_by_source_index.get(row_index) or {}
    value = mapped_row.get("doc_no") or mapped_row.get("title")
    if value in (None, "") and mapped_row.get("row_index") is not None:
        value = mapped_row["row_index"]
    if value in (None, ""):
        value = row.get("pk")
    return str(value or "").strip()


def _lock_upload_period(
    db: Session,
    *,
    cedant_code: str,
    month: int,
    year: int,
    batch_id: int,
) -> bool:
    """Mengunci periode dan menentukan apakah batch upload sudah pernah diproses."""
    lock_key = f"{cedant_code}|{month}|{year}"
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": lock_key},
    )
    already_replaced_in_batch = db.execute(
        text(
            "SELECT EXISTS ("
            f"SELECT 1 FROM {webos_table('upload_table')} "
            "WHERE batch_id = :batch_id AND confirmed_at IS NOT NULL"
            ")"
        ),
        {"batch_id": batch_id},
    ).scalar_one()
    return not already_replaced_in_batch


def _normalize_treaty_type(value: Optional[str]) -> Optional[str]:
    """Accept only explicit treaty types; never guess from file names."""
    value = str(value or "").strip().upper().replace("_", "-")
    value = re.sub(r"\s+", "-", value)
    if not value:
        return None
    if value not in {"PROPORTIONAL", "NON-PROPORTIONAL"}:
        raise HTTPException(status_code=422, detail="Tipe INFOPACK harus PROPORTIONAL atau NON-PROPORTIONAL.")
    return value


def _ensure_upload_treaty_type(db: Session) -> None:
    db.execute(text(
        f"ALTER TABLE {webos_table('upload_batch')} "
        "ADD COLUMN IF NOT EXISTS treaty_type TEXT"
    ))


def _classify_identical_infopack_batches(
    db: Session, *, cedant_code: str, month: int, year: int,
    file_hash: str, treaty_type: Optional[str],
) -> None:
    """Explicitly classify only untyped copies of the exact same workbook."""
    if not treaty_type:
        return
    db.execute(text(
        f"UPDATE {webos_table('upload_batch')} SET treaty_type = :treaty_type "
        "WHERE cedant_code = :cedant_code AND dataset_type = 'INFOPACK' "
        "AND reporting_month = :month AND reporting_year = :year "
        "AND file_hash = :file_hash AND treaty_type IS NULL"
    ), {"treaty_type": treaty_type, "cedant_code": cedant_code,
        "month": month, "year": year, "file_hash": file_hash})


def _replace_cedant_master_period(
    db: Session,
    *,
    cedant_code: str,
    month: int,
    year: int,
    batch_id: int,
    master_table: str = CEDANT_TABLE,
) -> tuple[int, bool]:
    """Lock only: _write_cedant_rows updates matching claims without wiping a period."""
    _lock_upload_period(
        db,
        cedant_code=cedant_code,
        month=month,
        year=year,
        batch_id=batch_id,
    )
    return 0, False


def _write_cedant_rows(
    db: Session,
    rows: list,
    *,
    period_locked: bool = False,
    upload_batch_id: Optional[int] = None,
) -> dict:
    """Menyimpan baris OS Cedant dengan deduplikasi dan pembaruan dalam periode laporan."""
    if not rows:
        return {"inserted": 0, "skipped": 0, "updated": 0}

    rows_with_data = [
        row for row in rows
        if any(row.get(field) not in (None, "") for field in ("doc_no", "dol", "outstanding", "currency"))
    ]
    empty_rows_skipped = len(rows) - len(rows_with_data)
    rows = rows_with_data
    if not rows:
        return {"inserted": 0, "skipped": empty_rows_skipped, "updated": 0}

    periods = sorted(
        {
            (
                str(row.get("cedant_code") or ""),
                int(row["month"]) if row.get("month") is not None else None,
                int(row["year"]) if row.get("year") is not None else None,
            )
            for row in rows
        },
        key=lambda period: tuple("" if value is None else str(value) for value in period),
    )
    if not period_locked:
        for cedant_code, month, year in periods:
            lock_key = f"{cedant_code}|{month}|{year}"
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": lock_key},
            )

    # A claim is replaceable only within its reporting period.
    rows_with_key   = [r for r in rows if r.get("doc_no")]
    rows_without_key = [r for r in rows if not r.get("doc_no")]

    doc_nos = [r["doc_no"] for r in rows_with_key]
    existing: dict = {}
    if doc_nos:
        for row in (
            db.query(
                MasterOsCedant.id,
                MasterOsCedant.cedant_code,
                MasterOsCedant.doc_no,
                MasterOsCedant.month,
                MasterOsCedant.year,
            )
            .filter(MasterOsCedant.doc_no.in_(doc_nos))
            .order_by(MasterOsCedant.id.desc())
            .all()
        ):
            key = (row[1] or "", row[2] or "", row[3], row[4])
            existing.setdefault(key, row[0])

    to_insert, to_update, skipped = [], [], empty_rows_skipped
    seen = set()
    for r in rows_with_key:
        key = (
            r.get("cedant_code") or "",
            r.get("doc_no") or "",
            r.get("month"),
            r.get("year"),
        )
        if key in seen:
            skipped += 1
            continue
        seen.add(key)

        existing_id = existing.get(key)
        if existing_id is not None:
            to_update.append({
                "id": existing_id,
                "dol": r.get("dol"),
                "outstanding": r.get("outstanding"),
                "currency": r.get("currency"),
                "file_name": r.get("file_name"),
                "sheet_name": r.get("sheet_name"),
            })
        else:
            to_insert.append(r)

    to_insert.extend(rows_without_key)

    BATCH = 1000
    for i in range(0, len(to_insert), BATCH):
        db.execute(
            text(f"INSERT INTO {_qualified_master_table(CEDANT_TABLE)} "
                 "(cedant_code, doc_no, dol, outstanding, currency, month, year, file_name, sheet_name, upload_batch_id) "
                 "VALUES (:cedant_code, :doc_no, :dol, :outstanding, :currency, :month, :year, :file_name, :sheet_name, :upload_batch_id)"),
            [
                {**row, "upload_batch_id": upload_batch_id}
                for row in to_insert[i:i + BATCH]
            ],
        )
    for i in range(0, len(to_update), BATCH):
        db.execute(
            text(
                f"UPDATE {_qualified_master_table(CEDANT_TABLE)} AS target SET "
                "dol = :dol, outstanding = :outstanding, currency = :currency, "
                "file_name = :file_name, sheet_name = :sheet_name "
                "WHERE target.id = :id"
            ),
            to_update[i:i + BATCH],
        )
    return {
        "inserted": len(to_insert),
        "skipped": skipped,
        "updated": len(to_update),
    }


def _write_infopack_rows(
    db: Session,
    rows: list,
    *,
    upload_batch_id: Optional[int] = None,
) -> dict:
    """Menambahkan baris Infopack secara idempotent berdasarkan file, sheet, dan nomor baris."""
    if not rows:
        return {"inserted": 0, "skipped": 0, "updated": 0}
    first = rows[0]
    lock_key = "|".join(
        str(first.get(field) or "")
        for field in ("cedant_code", "file_name", "month", "year", "sheet_name")
    )
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": lock_key},
    )
    existing_rows = db.execute(
        text(
            f"SELECT row_index FROM {_qualified_master_table(INFOPACK_TABLE)} "
            "WHERE cedant_code IS NOT DISTINCT FROM :cedant_code "
            "AND file_name IS NOT DISTINCT FROM :file_name "
            "AND month IS NOT DISTINCT FROM :month "
            "AND year IS NOT DISTINCT FROM :year "
            "AND sheet_name IS NOT DISTINCT FROM :sheet_name"
        ),
        {
            "cedant_code": first.get("cedant_code"),
            "file_name": first.get("file_name"),
            "month": first.get("month"),
            "year": first.get("year"),
            "sheet_name": first.get("sheet_name"),
        },
    ).scalars().all()
    existing_indices = set(existing_rows)
    rows_by_index = {}
    for row in rows:
        index = row.get("row_index")
        if index in existing_indices or index in rows_by_index:
            continue
        rows_by_index[index] = row
    skipped = len(rows) - len(rows_by_index)
    rows = list(rows_by_index.values())
    if not rows:
        return {"inserted": 0, "skipped": skipped, "updated": 0}
    BATCH = 1000
    inserted = 0
    persisted_fields = (
        "cedant_code", "class_code", "title", "value", "row_index", "month",
        "year", "file_name", "sheet_name", "dol", "cob", "gross", "tsi",
    )
    for i in range(0, len(rows), BATCH):
        parameters = [
            {
                **{field: row.get(field) for field in persisted_fields},
                "upload_batch_id": upload_batch_id,
            }
            for row in rows[i:i + BATCH]
        ]
        db.execute(
            text(f"INSERT INTO {_qualified_master_table(INFOPACK_TABLE)} "
                 "(cedant_code, class_code, title, value, row_index, month, year, file_name, "
                 "sheet_name, dol, cob, gross, tsi, upload_batch_id) "
                 "VALUES (:cedant_code, :class_code, :title, :value, :row_index, :month, :year, "
                 ":file_name, :sheet_name, :dol, :cob, :gross, :tsi, :upload_batch_id)"),
            parameters,
        )
        inserted += len(rows[i:i + BATCH])
    return {"inserted": inserted, "skipped": skipped, "updated": 0}


CEDANT_TARGET_SCHEMA = [
    {
        "dbField": "insured",
        "label": "Insured",
        "required": False,
        "sqlType": "TEXT",
        "description": "Nama tertanggung",
    },
    {
        "dbField": "doc_no",
        "label": "Loss Ref / Document No",
        "required": True,
        "sqlType": "VARCHAR(255)",
        "description": "Nomor dokumen / referensi klaim utama (Primary Key)",
    },
    {
        "dbField": "outstanding",
        "label": "Outstanding Claim (Net OS)",
        "required": True,
        "sqlType": "NUMERIC(30, 2)",
        "description": "Nilai nominal cadangan klaim outstanding",
    },
    {
        "dbField": "dol",
        "label": "Date of Loss (DOL)",
        "required": False,
        "sqlType": "DATE",
        "description": "Tanggal terjadinya kerugian / klaim",
    },
    {
        "dbField": "currency",
        "label": "Currency (Mata Uang)",
        "required": False,
        "sqlType": "VARCHAR(10)",
        "description": "Kode mata uang klaim (IDR, USD, dll.)",
    },
]

INFOPACK_TARGET_SCHEMA = [
    {
        "dbField": "loss_ref",
        "label": "Loss Ref / Claim No",
        "required": True,
        "sqlType": "TEXT",
        "description": "Nomor referensi atau nomor klaim",
    },
    {
        "dbField": "class_code",
        "label": "Class Code",
        "required": False,
        "sqlType": "VARCHAR(50)",
        "description": "Kode kelas bisnis dari kolom Excel",
    },
    {
        "dbField": "insured",
        "label": "Insured",
        "required": False,
        "sqlType": "TEXT",
        "description": "Nama tertanggung",
    },
    {
        "dbField": "dol",
        "label": "Date of Loss (DOL)",
        "required": True,
        "sqlType": "DATE",
        "description": "Tanggal terjadinya kerugian",
    },
    {
        "dbField": "gross",
        "label": "Gross (100% Claim)",
        "required": False,
        "sqlType": "NUMERIC(30, 2)",
        "description": "Nilai klaim pada basis 100%",
    },
    {
        "dbField": "surplus_outstanding",
        "label": "Surplus Outstanding",
        "required": False,
        "sqlType": "NUMERIC",
        "description": "Porsi klaim outstanding Surplus",
    },
    {
        "dbField": "qs_outstanding",
        "label": "QS Outstanding",
        "required": False,
        "sqlType": "NUMERIC",
        "description": "Porsi klaim outstanding Quota Share",
    },
    {
        "dbField": "currency",
        "label": "Currency",
        "required": False,
        "sqlType": "TEXT",
        "description": "Kode mata uang",
    },
    {
        "dbField": "policy_number",
        "label": "Policy Number",
        "required": False,
        "sqlType": "TEXT",
        "description": "Nomor polis (opsional)",
    },
    {
        "dbField": "policy_comm_date",
        "label": "Policy Commencement Date",
        "required": False,
        "sqlType": "DATE",
        "description": "Tanggal mulai polis (opsional)",
    },
    {
        "dbField": "policy_expiry_date",
        "label": "Policy Expiry Date",
        "required": False,
        "sqlType": "DATE",
        "description": "Tanggal akhir polis (opsional)",
    },
]

INFOPACK_REQUIRED_FIELDS = ("loss_ref", "dol")
INFOPACK_FIELD_LABELS = {
    "loss_ref": "Loss Ref",
    "dol": "DOL",
    "class_code": "COB",
    "cob": "COB",
    "gross": "Gross",
    "surplus_outstanding": "Surplus Outstanding",
    "qs_outstanding": "QS Outstanding",
}
MAPPING_FIELD_ALIASES = {
    "doc_no": "loss_ref",
    "title": "insured",
    "class_of_business": "cob",
    "gross_amount": "gross",
    "total_sum_insured": "tsi",
    "sum_insured": "tsi",
}
VIRTUAL_MAPPING_FIELDS = {"cob", "tsi", "value", "doc_no", "title", "outstanding"}


def _validate_infopack_headers(columns: list[str], col_map: dict) -> None:
    """Memastikan Loss Ref dan DOL terpetakan serta sumber pilihan lainnya tersedia."""
    available = {_normalize_mapping_value(str(column)) for column in columns}
    normalized_mapping = {
        _infopack_mapping_key(str(field)): header for field, header in col_map.items()
    }
    missing = []
    for field in INFOPACK_REQUIRED_FIELDS:
        header = normalized_mapping.get(field)
        if not header or _normalize_mapping_value(str(header)) not in available:
            missing.append(INFOPACK_FIELD_LABELS[field])
    unavailable_optional = [
        INFOPACK_FIELD_LABELS.get(field, field)
        for field, header in normalized_mapping.items()
        if (
            field not in INFOPACK_REQUIRED_FIELDS
            and header
            and _normalize_mapping_value(str(header)) not in available
        )
    ]
    if missing:
        raise HTTPException(
            status_code=422,
            detail="Kolom wajib Infopack tidak ditemukan atau belum dipetakan: "
            + ", ".join(missing),
        )
    if unavailable_optional:
        logger.warning(
            "Ignoring Infopack mappings to unavailable optional headers: %s",
            ", ".join(unavailable_optional),
        )


def _validate_infopack_rows(
    rows_by_index: dict[int, dict],
    *,
    row_numbers_are_excel: bool = False,
) -> None:
    """Validate DOL only; unparseable optional values are stored as NULL."""
    invalid_rows = []
    relevant_fields = (
        "loss_ref", "insured", "value", "dol", "cob", "gross",
        "surplus_outstanding", "qs_outstanding",
    )
    for row_index, row in rows_by_index.items():
        if not any(row.get(field) not in (None, "") for field in relevant_fields):
            continue
        missing = []
        for field in ("dol",):
            raw_value = row.get(f"_raw_{field}")
            has_raw_value = (
                raw_value is not None
                and str(raw_value).strip().lower() not in ("", "nan", "none", "-", "n/a")
            )
            if has_raw_value and row.get(field) is None:
                raw_preview = " ".join(str(raw_value).split())
                if len(raw_preview) > 80:
                    raw_preview = raw_preview[:77] + "..."
                missing.append(
                    f"{INFOPACK_FIELD_LABELS[field]} '{raw_preview}' (nilai tidak valid)"
                )
        if missing:
            excel_row = row_index if row_numbers_are_excel else row_index + 2
            invalid_rows.append(f"{excel_row} ({', '.join(missing)})")
    if invalid_rows:
        details = "; ".join(invalid_rows[:20])
        if len(invalid_rows) > 20:
            details += f"; dan {len(invalid_rows) - 20} baris lainnya"
        raise HTTPException(
            status_code=422,
            detail=f"Nilai Infopack yang terisi tidak valid pada baris Excel: {details}.",
        )


def _dataset_type(tipe_data: str) -> str:
    """Menormalkan pilihan tipe data upload menjadi kode dataset internal."""
    target = _target_table(tipe_data)
    return "INFOPACK" if target == INFOPACK_TABLE else "OS CEDANT"


def _workflow_required_fields(dataset_type: str) -> tuple[str, ...]:
    """Mengembalikan field wajib minimum untuk setiap dataset."""
    if dataset_type == "INFOPACK":
        return INFOPACK_REQUIRED_FIELDS
    return ("loss_ref", "outstanding")


def _load_field_catalog(db: Session, dataset_type: str) -> list[dict]:
    """Memuat definisi field dan tipe datanya dari master_field."""
    catalog = [
        dict(row)
        for row in db.execute(
            text(
                "SELECT field_id, field_name, data_type, default_source "
                f"FROM {webos_table('master_field')} "
                "WHERE UPPER(BTRIM(dataset_type)) = :dataset_type "
                "ORDER BY field_id"
            ),
            {"dataset_type": dataset_type},
        ).mappings()
    ]
    if not any(field["field_name"] == "insured" for field in catalog):
        catalog.append({
            "field_id": None,
            "field_name": "insured",
            "data_type": "text",
            "default_source": "column",
        })
    return catalog


def _register_mapped_insured(db, dataset_type, mapping, catalog):
    """Register the upload field only when a user saves an Insured mapping."""
    if not mapping.get("insured") or any(
        field["field_name"] == "insured" and field["field_id"] is not None
        for field in catalog
    ):
        return catalog
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"claim-on-duty:master-field:{dataset_type}:insured"},
    )
    master_field = webos_table("master_field")
    db.execute(
        text(
            f"INSERT INTO {master_field} (dataset_type, field_name, data_type, default_source) "
            "SELECT :dataset_type, 'insured', 'text', 'column' WHERE NOT EXISTS ("
            f"SELECT 1 FROM {master_field} WHERE UPPER(BTRIM(dataset_type)) = :dataset_type "
            "AND field_name = 'insured')"
        ),
        {"dataset_type": dataset_type},
    )
    return _load_field_catalog(db, dataset_type)


def _target_schema_for_catalog(dataset_type: str, catalog: list[dict]) -> list[dict]:
    """Menyusun skema field tujuan yang tersedia untuk dataset dan katalog saat ini."""
    if dataset_type != "INFOPACK":
        return CEDANT_TARGET_SCHEMA
    column_fields = {
        field["field_name"]: field
        for field in catalog
        if field.get("default_source") == "column"
    }
    return [
        {
            **target,
            **(
                {
                    "fieldId": column_fields[target["dbField"]].get("field_id"),
                    "dataType": column_fields[target["dbField"]].get("data_type"),
                }
                if target["dbField"] in column_fields
                else {}
            ),
        }
        for target in INFOPACK_TARGET_SCHEMA
        if target["dbField"] != "cob" and target["dbField"] in column_fields
    ]


def _mapping_key(field_name: str) -> str:
    """Menormalkan nama field mapping dan menerapkan alias yang dikenal."""
    normalized = _normalize_field_name(field_name)
    return MAPPING_FIELD_ALIASES.get(normalized, normalized)


def _infopack_mapping_key(field_name: str) -> str:
    """Menormalkan field Infopack, termasuk menyatukan alias COB ke Class Code."""
    field = _mapping_key(field_name)
    return "class_code" if field == "cob" else field


def _auto_mapping_for_catalog(
    headers: list[str],
    dataset_type: str,
    catalog: list[dict],
    existing_mapping: Optional[dict] = None,
    protected_fields: Optional[set[str]] = None,
    allow_fallback_when_rule_misses: bool = False,
) -> dict[str, str]:
    """Membuat mapping otomatis dari rules dan pola header lalu membatasi ke field yang didukung."""
    is_infopack = dataset_type == "INFOPACK"
    if is_infopack:
        mapping_for_match = {}
        for field_name, header in (existing_mapping or {}).items():
            field_key = _infopack_mapping_key(str(field_name))
            if field_key == "class_code" and _mapping_key(str(field_name)) == "cob":
                mapping_for_match.setdefault(field_key, header)
            else:
                mapping_for_match[field_key] = header
        if allow_fallback_when_rule_misses:
            resolved_mapping = {}
            for field_name, header in mapping_for_match.items():
                if not header:
                    continue
                resolved_header = _match_infopack_field_header(
                    str(header),
                    field_name,
                    headers,
                )
                if resolved_header:
                    resolved_mapping[field_name] = resolved_header
            mapping_for_match = resolved_mapping
        for field_name in protected_fields or ():
            mapping_for_match.setdefault(_infopack_mapping_key(field_name), None)
    else:
        mapping_field_aliases = {
            "doc_no": "doc_no",
            "loss_ref": "doc_no",
            "title": "title",
            "insured": "title",
        }
        mapping_for_match = {
            mapping_field_aliases.get(field_name, field_name): header
            for field_name, header in (existing_mapping or {}).items()
        }
        for field_name in protected_fields or ():
            match_field = mapping_field_aliases.get(field_name, field_name)
            mapping_for_match.setdefault(match_field, None)
    inferred = _auto_match_headers_for_sheet(
        headers, is_infopack, mapping_for_match
    )
    allowed = {
        field["field_name"]
        for field in catalog
        if field.get("default_source") == "column"
    }
    allowed.update(
        VIRTUAL_MAPPING_FIELDS - {"cob"} if is_infopack else VIRTUAL_MAPPING_FIELDS
    )
    result = {}
    for field_name, header in inferred.items():
        key = (
            _infopack_mapping_key(field_name)
            if is_infopack
            else _mapping_key(field_name)
        )
        if key in allowed and header in headers:
            if key != "class_code" or field_name == "class_code":
                result[key] = header
            else:
                result.setdefault(key, header)
    return result


def _infopack_rule_mapping(
    headers: list[str],
    catalog: list[dict],
    rule_mapping: dict[str, str],
    sample_rows: Optional[list[dict]] = None,
) -> dict[str, str]:
    """Menerapkan rule Infopack, fallback semantik, dan pemeriksaan header ambigu."""
    inferred = _auto_mapping_for_catalog(
        headers,
        "INFOPACK",
        catalog,
        rule_mapping,
        allow_fallback_when_rule_misses=True,
    )
    matched_rule_fields = {
        _infopack_mapping_key(str(field))
        for field, configured_header in rule_mapping.items()
        if configured_header
        and _match_infopack_field_header(
            str(configured_header),
            _infopack_mapping_key(str(field)),
            headers,
        )
    }
    # Parent labels must not make a currency subcolumn look like the gross amount.
    if any(" / " in header for header in headers):
        allowed = {_infopack_mapping_key(field['field_name']) for field in catalog if field.get('default_source') == 'column'}
        for field in ("gross", "currency", "surplus_outstanding", "qs_outstanding", "dol"):
            if field not in allowed or field in matched_rule_fields:
                continue
            candidates = [header for header in headers if _infopack_header_matches_field(field, header)]
            if len(candidates) == 1:
                inferred[field] = candidates[0]
            elif inferred.get(field) and not _infopack_header_matches_field(field, inferred[field]):
                inferred.pop(field)
    for field, selected_header in list(inferred.items()):
        semantic_matches = [
            header
            for header in headers
            if _infopack_headers_are_equivalent(field, selected_header, header)
        ]
        duplicate_bases = {
            _duplicate_header_family(header)[0]
            for header in semantic_matches
        }
        if len(semantic_matches) > 1 and len(duplicate_bases) > 1:
            if field in matched_rule_fields:
                continue
            inferred.pop(field)
    if inferred.get("gross") and inferred.get("value") == inferred["gross"]:
        inferred.pop("value")
    if " / " in str(inferred.get("value", "")) and not _infopack_header_matches_field("gross", inferred['value']):
        inferred.pop('value', None)
    samples = [
        row.get("data", row)
        for row in sample_rows or []
        if isinstance(row, dict)
    ]
    headerless_loss_ref = _infer_headerless_loss_ref(headers, samples)
    if headerless_loss_ref:
        inferred["loss_ref"] = headerless_loss_ref
    return inferred


def _suggest_existing_mapping(
    db: Session,
    cedant_code: str,
    dataset_type: str,
    sheet_name: str,
    headers: list[str],
    catalog: list[dict],
    file_name: Optional[str] = None,
) -> tuple[Optional[int], dict[str, str], set[str]]:
    """Prioritaskan versi dengan header tersimpan yang paling cocok; tahun bukan kunci."""
    mapping_table = _mapping_table_for_dataset(dataset_type)
    rows = db.execute(
        text(
            "SELECT m.mapping_version, f.field_name, m.header_name, "
            "m.column_index "
            f"FROM {mapping_table} m "
            f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
            "WHERE m.cedant_code = :cedant_code "
            "AND m.is_active = TRUE "
            "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type "
            "ORDER BY m.mapping_version DESC, m.column_index"
        ),
        {"cedant_code": cedant_code, "dataset_type": dataset_type},
    ).mappings()
    header_lookup = {_normalize_mapping_value(header): header for header in headers}
    catalog_fields = {
        field["field_name"]
        for field in catalog
        if field.get("default_source") == "column"
    }
    exact_fields_by_version: dict[int, set[str]] = {}
    expected_fields_by_version: dict[int, set[str]] = {}
    by_version: dict[int, dict[str, str]] = {}
    configured_fields_by_version: dict[int, set[str]] = {}
    all_rule_fields: set[str] = set()
    for row in rows:
        raw_field_name = row.get("field_name") or ""
        field_name = raw_field_name
        is_legacy_cob_rule = False
        if dataset_type.upper() == "INFOPACK":
            is_legacy_cob_rule = _mapping_key(field_name) == "cob"
            field_name = _infopack_mapping_key(field_name)
        header_name = row.get("header_name") or ""
        column_index = row.get("column_index")
        indexed_header = (
            headers[int(column_index) - 1]
            if dataset_type.upper() != "INFOPACK" and column_index is not None
            and 0 < int(column_index) <= len(headers)
            else ""
        )
        if dataset_type.upper() == "INFOPACK":
            if field_name in catalog_fields and (header_name or indexed_header):
                configured_header = (
                    header_lookup.get(_normalize_mapping_value(header_name))
                    if header_name
                    else indexed_header
                ) or (
                    _match_infopack_field_header(header_name, field_name, headers)
                    if header_name
                    else None
                )
                if configured_header:
                    all_rule_fields.add(field_name)
        if field_name not in catalog_fields or not (header_name or indexed_header):
            continue
        version = int(row["mapping_version"])
        by_version.setdefault(version, {})
        expected_fields_by_version.setdefault(version, set()).add(field_name)
        exact_matches = [h for h in headers if header_name and _normalize_mapping_value(h) == _normalize_mapping_value(header_name)]
        if len(exact_matches) == 1:
            exact_fields_by_version.setdefault(version, set()).add(field_name)
        header = (
            header_lookup.get(_normalize_mapping_value(header_name))
            if header_name
            else indexed_header
        )
        if not header and header_name and dataset_type.upper() == "INFOPACK":
            header = _match_infopack_field_header(
                header_name,
                field_name,
                headers,
            )
        if not header:
            continue
        configured_fields_by_version.setdefault(version, set()).add(field_name)
        if is_legacy_cob_rule:
            by_version[version].setdefault(field_name, header)
        else:
            by_version[version][field_name] = header

    if dataset_type.upper() == "INFOPACK" and configured_fields_by_version:
        # First compare stored header names (case/whitespace insensitive).
        # Semantic SPL/QS inference must not make a newer, different format win.
        compatible = [v for v in configured_fields_by_version if exact_fields_by_version.get(v)]
        if not compatible:
            return None, {}, set()
        version = max(compatible, key=lambda v: (
            len(exact_fields_by_version.get(v, set())),
            len(configured_fields_by_version[v]),
            -len(expected_fields_by_version.get(v, set()) - configured_fields_by_version[v]),
            v,
        ))
        return (
            version,
            by_version.get(version, {}),
            configured_fields_by_version[version],
        )
    if dataset_type.upper() == "INFOPACK" and rows:
        return None, {}, all_rule_fields

    required = _workflow_required_fields(dataset_type)
    ranked = sorted(
        by_version.items(),
        key=lambda item: (
            sum(bool(item[1].get(field)) for field in required),
            len(item[1]),
            item[0],
        ),
        reverse=True,
    )
    if not ranked:
        version, stored_mapping = _load_confirmed_upload_mapping(
            db,
            cedant_code,
            dataset_type,
            sheet_name,
        )
        header_lookup = {
            _normalize_mapping_value(header): header
            for header in headers
        }
        selected = {}
        configured_fields = set()
        for raw_field, raw_header in stored_mapping.items():
            raw_key = _mapping_key(str(raw_field))
            field_name = (
                _infopack_mapping_key(str(raw_field))
                if dataset_type == "INFOPACK"
                else raw_key
            )
            if field_name not in catalog_fields or not raw_header:
                continue
            configured_fields.add(field_name)
            header = header_lookup.get(_normalize_mapping_value(str(raw_header)))
            if header:
                if dataset_type == "INFOPACK" and raw_key == "cob":
                    selected.setdefault(field_name, header)
                else:
                    selected[field_name] = header
        return (version, selected, configured_fields) if configured_fields else (None, {}, set())
    version, selected = ranked[0]
    return version, selected, configured_fields_by_version.get(version, set())


def _normalize_requested_mapping(
    mapping: dict,
    headers: list[str],
    catalog: list[dict],
    dataset_type: str,
) -> dict[str, str]:
    """Memvalidasi pilihan mapping pengguna terhadap header dan field yang tersedia."""
    if not isinstance(mapping, dict):
        raise HTTPException(status_code=422, detail="mapping harus berupa JSON object.")
    is_infopack = dataset_type.strip().upper() == "INFOPACK"
    allowed = {
        field["field_name"]
        for field in catalog
        if field.get("default_source") == "column"
    } | (
        VIRTUAL_MAPPING_FIELDS - {"cob"}
        if is_infopack
        else VIRTUAL_MAPPING_FIELDS
    )
    header_lookup = {_normalize_mapping_value(header): header for header in headers}
    normalized: dict[str, str] = {}
    for raw_field, raw_header in mapping.items():
        field = (
            _infopack_mapping_key(str(raw_field))
            if is_infopack
            else _mapping_key(str(raw_field))
        )
        if field not in allowed:
            raise HTTPException(
                status_code=422,
                detail=f"Field mapping '{raw_field}' tidak tersedia untuk {dataset_type}.",
            )
        if raw_header in (None, ""):
            continue
        header = header_lookup.get(_normalize_mapping_value(str(raw_header)))
        if not header:
            raise HTTPException(
                status_code=422,
                detail=f"Header '{raw_header}' tidak ditemukan pada sheet.",
            )
        if field in normalized and normalized[field] != header:
            label = "Class Code / COB" if is_infopack and field == "class_code" else field
            raise HTTPException(
                status_code=422,
                detail=f"Field '{label}' hanya dapat dipetakan ke satu kolom.",
            )
        normalized[field] = header
    if not is_infopack and dataset_type.strip().upper() == "OS CEDANT":
        source_fields: dict[str, list[str]] = {}
        for field_name, header in normalized.items():
            if field_name == "class_code":
                continue
            source_fields.setdefault(header.casefold(), []).append(field_name)
        duplicate_sources = {
            header: field_names
            for header, field_names in source_fields.items()
            if len(field_names) > 1
        }
        if duplicate_sources:
            header_key, field_names = next(iter(duplicate_sources.items()))
            source_header = next(
                header for header in normalized.values()
                if header.casefold() == header_key
            )
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Header sumber '{source_header}' dipetakan ke lebih dari satu field: "
                    f"{', '.join(sorted(field_names))}. "
                    "Setiap field harus menggunakan header Excel yang berbeda."
                ),
            )
    return normalized


def _workflow_mapping_status(
    mapping: dict[str, str],
    dataset_type: str,
    workflow_metadata: Optional[dict] = None,
    required_mapping_fields: Optional[set[str]] = None,
) -> tuple[bool, list[str]]:
    """Menentukan kelengkapan mapping berdasarkan field wajib untuk dataset."""
    if dataset_type == "INFOPACK":
        mapping = {
            _infopack_mapping_key(str(field)): header
            for field, header in mapping.items()
        }
    required_fields = _workflow_required_fields(dataset_type)
    missing = [
        field
        for field in required_fields
        if not mapping.get(field)
    ]
    if (
        dataset_type == "INFOPACK"
        and "class_code" in missing
        and workflow_metadata
        and workflow_metadata.get("__cob")
    ):
        missing.remove("class_code")
    return not missing, missing


def _missing_infopack_mapping_rule_fields(
    mapping: dict[str, str],
    rule_fields: set[str],
) -> set[str]:
    """Mencari field wajib dari rules Infopack yang belum mendapat pilihan kolom."""
    normalized_mapping = {
        _infopack_mapping_key(str(field)): header
        for field, header in mapping.items()
    }
    required_fields = {
        _infopack_mapping_key(field) for field in INFOPACK_REQUIRED_FIELDS
    }
    missing = {
        _infopack_mapping_key(str(field))
        for field in rule_fields
        if (
            _infopack_mapping_key(str(field)) in required_fields
            and not normalized_mapping.get(_infopack_mapping_key(str(field)))
        )
    }
    return missing


def _validate_infopack_mapping_rules(
    mapping: dict[str, str],
    rule_mapping: dict[str, str],
    rule_fields: set[str],
) -> set[str]:
    """Mengembalikan field yang berubah agar mapping sumber baru dapat disimpan sebagai versi."""
    if not rule_fields:
        return set()
    normalized_rule_mapping = {
        _infopack_mapping_key(str(field)): header
        for field, header in rule_mapping.items()
    }
    normalized_mapping = {
        _infopack_mapping_key(str(field)): header
        for field, header in mapping.items()
    }
    normalized_rule_fields = {
        _infopack_mapping_key(field) for field in rule_fields
    }
    mismatched_fields = set()
    for field in normalized_rule_fields:
        selected_header = str(normalized_mapping.get(field) or "")
        configured_header = str(normalized_rule_mapping.get(field) or "")
        if not selected_header:
            if field in INFOPACK_REQUIRED_FIELDS:
                mismatched_fields.add(field)
        elif configured_header:
            if (
                _normalize_mapping_value(selected_header)
                != _normalize_mapping_value(configured_header)
                and not _infopack_headers_are_equivalent(
                    field,
                    selected_header,
                    configured_header,
                )
            ):
                mismatched_fields.add(field)
        elif not _infopack_header_matches_field(field, selected_header):
            mismatched_fields.add(field)
    return mismatched_fields


def _auto_confirm_mapped_sheets(
    db: Session,
    session_id: str,
    sheets: list[dict],
) -> None:
    """Mengonfirmasi otomatis sheet upload yang mapping-nya lengkap dan valid."""
    for sheet in sheets:
        if sheet.get("header_review_required"):
            continue
        if sheet["status"] != "needs_review" or not sheet["mapping_complete"]:
            continue
        try:
            payload = {"mapping": sheet["suggested_mapping"]}
            workflow_metadata = sheet.get("workflow_metadata") or {}
            if workflow_metadata.get("__cob"):
                payload["cob"] = workflow_metadata["__cob"]
            confirmed = confirm_upload_table_mapping(
                sheet["table_id"],
                payload,
                db,
                session_id,
            )
        except HTTPException as exc:
            sheet["error_message"] = str(exc.detail)
            continue

        sheet.update(
            {
                "status": "ready",
                "mapping_version": confirmed["mapping_version"],
                "rows_appended": confirmed["rows_appended"],
                "rows_updated": confirmed["rows_updated"],
                "rows_skipped": confirmed["rows_skipped"],
            }
        )


def _duplicate_header_family(header: str) -> tuple[str, int]:
    """Memisahkan nama dasar header dari suffix pembeda kolom duplikat."""
    normalized = _normalize_mapping_value(header)
    match = re.match(r"^(.*?)(?:\.(\d+)|_(\d+))?$", normalized)
    if not match:
        return normalized, 0
    suffix = match.group(2) or match.group(3)
    return match.group(1), int(suffix or 0)


def _raw_value(data: dict, mapping: dict[str, str], *fields: str) -> str:
    """Mengambil nilai sumber sesuai mapping, termasuk saat header yang sama muncul lebih dari sekali."""
    for field in fields:
        header = mapping.get(field)
        if not header:
            continue
        candidates = []
        for source_header in str(header).split("|"):
            source_header = source_header.strip()
            if not source_header:
                continue
            source_family, _ = _duplicate_header_family(source_header)
            family_headers = [
                candidate
                for candidate in data
                if _duplicate_header_family(str(candidate))[0] == source_family
            ]
            candidates.extend(
                sorted(
                    family_headers or [source_header],
                    key=lambda candidate: _duplicate_header_family(str(candidate))[1],
                    reverse=True,
                )
            )
        for candidate in dict.fromkeys(candidates):
            value = data.get(candidate)
            if value is not None and str(value).strip().lower() not in ("", "nan", "none", "-"):
                return str(value).strip()
    return ""


def _is_summary_label(value) -> bool:
    """Recognize summary labels, not arbitrary descriptions containing 'total'."""
    label = _normalize_mapping_value(str(value or ""))
    label = re.sub(r"[\s:;=()\[\]—–_-]+", " ", label).strip()
    return bool(re.fullmatch(
        r"(?:grand\s+total|sub\s*total|total)"
        r"(?:\s+(?:amount|amounts|claim|claims|outstanding|os|balance|"
        r"net|nett|gross|premium|premiums|paid|incurred|reserve|reserves|"
        r"losses|recovery|recoveries|all|business|for|in|"
        r"idr|usd|eur|gbp|sgd|jpy|aud|hkd|cny|myr|krw|php|"
        r"[12]\d{3}))*",
        label,
    ))


def _is_claim_summary_row(data: dict, mapping: dict[str, str]) -> bool:
    """Exclude explicit totals/repeated headers for both upload datasets."""
    mapped_headers = {str(header) for header in mapping.values() if header}
    workbook_headers = {
        _normalize_mapping_value(str(header))
        for header in data
        if header is not None
    }
    repeated_header_matches = sum(
        1
        for header in mapped_headers
        if _normalize_mapping_value(
            _raw_value(data, {"value": header}, "value")
        )
        in workbook_headers
    )
    if (
        len(mapped_headers) >= 3
        and repeated_header_matches >= max(3, (len(mapped_headers) + 1) // 2)
    ):
        return True
    claim_ref = _raw_value(data, mapping, "loss_ref", "doc_no")
    if not mapping.get("loss_ref") and not mapping.get("doc_no"):
        claim_ref = _find_doc_no(data)
    if claim_ref and not _is_summary_label(claim_ref):
        return False
    # Inspect every source cell, including columns not selected in mapping.
    # Sparsity, position at the bottom, or a zero amount alone is not proof.
    return any(_is_summary_label(value) for value in data.values())


def _is_infopack_summary_row(data: dict, mapping: dict[str, str]) -> bool:
    """Compatibility entry point for Infopack callers."""
    return _is_claim_summary_row(data, mapping)


def _iter_raw_cell_rows(
    table_id: int,
    cedant_code: str,
    headers: list[str],
    source_rows: list[dict],
) -> Iterator[dict]:
    first_excel_row = next(
        (
            int(row["excel_row"])
            for row in source_rows
            if row.get("excel_row") is not None
        ),
        None,
    )
    for ordinal, source_row in enumerate(source_rows, start=1):
        excel_row = source_row.get("excel_row")
        row_number = (
            int(excel_row) - first_excel_row + 1
            if excel_row is not None and first_excel_row is not None
            else ordinal
        )
        data = source_row.get("data") or {}
        cell_types = source_row.get("cell_types") or {}
        for source_column_index, header in enumerate(headers, start=1):
            value = data.get(header)
            cell_type = cell_types.get(header)
            if not cell_type:
                if value is None:
                    cell_type = "blank"
                elif isinstance(value, bool):
                    cell_type = "boolean"
                elif isinstance(value, Number):
                    cell_type = "number"
                elif isinstance(value, (date, datetime)):
                    cell_type = "date"
                else:
                    cell_type = "text"
            yield {
                "table_id": table_id,
                "cedant_code": cedant_code,
                "row_number": row_number,
                "source_column_index": source_column_index,
                "cell_value": (
                    None
                    if value is None or cell_type == "blank"
                    else str(value)
                ),
                "cell_type": cell_type,
            }


def _build_raw_cell_rows(
    table_id: int,
    cedant_code: str,
    headers: list[str],
    source_rows: list[dict],
) -> list[dict]:
    """Flatten sheet rows into one SQL record per source cell."""
    return list(_iter_raw_cell_rows(table_id, cedant_code, headers, source_rows))


def _insert_raw_cell_rows(
    db: Session,
    table_id: int,
    cedant_code: str,
    headers: list[str],
    source_rows: list[dict],
) -> None:
    columns = (
        "table_id",
        "cedant_code",
        "row_number",
        "source_column_index",
        "cell_value",
        "cell_type",
    )
    cells = iter(_iter_raw_cell_rows(table_id, cedant_code, headers, source_rows))
    while True:
        batch = list(islice(cells, RAW_CELL_INSERT_BATCH_SIZE))
        if not batch:
            return

        values = []
        parameters = {}
        for row_index, cell in enumerate(batch):
            placeholders = []
            for column in columns:
                parameter_name = f"{column}_{row_index}"
                placeholders.append(f":{parameter_name}")
                parameters[parameter_name] = cell[column]
            values.append(f"({', '.join(placeholders)})")

        insert_sql = text(
            f"INSERT INTO {webos_table('raw_rows')} "
            f"({', '.join(columns)}) VALUES {', '.join(values)}"
        )
        db.execute(insert_sql, parameters)


def _read_workflow_raw_rows(
    db: Session,
    *,
    session_id: str,
    cedant_code: str,
    file_name: str,
    sheet_name: str,
    month: int,
    year: int,
    table_id: int,
) -> list[tuple[dict, dict]]:
    """Rebuild sheet rows from per-cell SQL records, ordered by source row and column."""
    rows = db.execute(
        text(
            "SELECT r.row_number, r.source_column_index, r.cell_value, "
            "COALESCE(NULLIF(BTRIM(h.original_header), ''), "
            "'Unnamed: ' || (r.source_column_index - 1)::text) AS header_name "
            f"FROM {webos_table('raw_rows')} r "
            f"JOIN {webos_table('upload_table')} u ON u.table_id = r.table_id "
            f"JOIN {webos_table('upload_batch')} b ON b.batch_id = u.batch_id "
            f"LEFT JOIN {webos_table('header_library')} h "
            f"ON h.table_id = {header_owner_expression(db, 'u')} "
            "AND h.source_column_index = r.source_column_index "
            "WHERE r.table_id = :table_id AND r.cedant_code = :cedant_code "
            "AND u.sheet_name = :sheet_name AND b.file_name = :file_name "
            "AND b.reporting_month = :month AND b.reporting_year = :year "
            "AND b.uploaded_by = :session_id "
            "ORDER BY r.row_number, r.source_column_index"
        ),
        {
            "table_id": table_id,
            "cedant_code": cedant_code,
            "sheet_name": sheet_name,
            "file_name": file_name,
            "month": month,
            "year": year,
            "session_id": session_id,
        },
    ).mappings().all()
    grouped: dict[int, dict] = {}
    for row in rows:
        row_number = int(row["row_number"])
        header_name = str(row["header_name"])
        value = row.get("cell_value")
        grouped.setdefault(row_number, {})[header_name] = (
            "" if value is None else str(value)
        )
    return [
        (data, {"excel_row": row_number})
        for row_number, data in sorted(grouped.items())
    ]


def _mapping_field_ids(catalog: list[dict]) -> dict[str, int]:
    """Membuat lookup nama field ke ID master_field untuk penyimpanan rule."""
    return {
        field["field_name"]: int(field["field_id"])
        for field in catalog
        if field["field_id"] is not None
    }


def _upload_table_context(
    db: Session,
    table_id: int,
    session_id: str,
    *,
    for_update: bool = False,
) -> dict:
    """Memuat metadata batch dan sheet sekaligus memastikan upload milik sesi pemanggil."""
    _ensure_upload_treaty_type(db)
    lock_clause = " FOR UPDATE OF t" if for_update else ""
    row = db.execute(
        text(
            "SELECT t.table_id, t.batch_id, t.sheet_name, t.sheet_index, "
            "t.mapping_version, t.status AS table_status, "
            "b.cedant_code, b.dataset_type, b.file_name, b.reporting_month, "
            "b.reporting_year, b.uploaded_by, b.uploaded_at, b.treaty_type, "
            "b.status AS batch_status, b.storage_path, b.file_hash "
            f"FROM {webos_table('upload_table')} t "
            f"JOIN {webos_table('upload_batch')} b ON b.batch_id = t.batch_id "
            "WHERE t.table_id = :table_id AND b.uploaded_by = :session_id"
            + lock_clause
        ),
        {"table_id": table_id, "session_id": session_id},
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Sheet upload tidak ditemukan.")
    context = dict(row)
    if str(context.get("dataset_type", "")).upper() in {"INFOPACK", "OS CEDANT"}:
        _ensure_infopack_header_schema(db)
        bounds = db.execute(text(
            f"SELECT header_start_row, header_end_row, header_review_required FROM {webos_table('upload_table')} WHERE table_id = :table_id"
        ), {"table_id": table_id}).mappings().first()
        if bounds:
            context.update(dict(bounds))
        context['data_ranges'] = [(r[0],r[1]) for r in db.execute(text(f"SELECT start_row, end_row FROM {WEBOS_SCHEMA}.webos_upload_data_range WHERE table_id = :id ORDER BY range_no"), {'id': table_id}).all()] or None
    return context


def _upload_job_for_context(db: Session, context: dict) -> Optional[UploadJob]:
    """Mencari job kompatibilitas terdekat tanpa menyimpan job ID di WEBOS JSON."""
    if not _optional_table_exists(db, "osc_upload_jobs", schema="public"):
        return None
    dataset_type = str(context["dataset_type"]).strip().upper()
    display_type = "Infopack" if dataset_type == "INFOPACK" else "OS Cedant"
    jobs = (
        db.query(UploadJob)
        .filter(
            UploadJob.session_id == context["uploaded_by"],
            UploadJob.file_name == context["file_name"],
            UploadJob.bulan == f"{int(context['reporting_month']):02d}",
            UploadJob.tahun == str(context["reporting_year"]),
            UploadJob.tipe_data == display_type,
        )
        .order_by(UploadJob.created_at.desc(), UploadJob.id.desc())
        .all()
    )
    if not jobs:
        return None
    uploaded_at = context.get("uploaded_at")
    if uploaded_at is None:
        return jobs[0]

    def time_distance(job: UploadJob) -> float:
        if job.created_at is None:
            return float("inf")
        created_at = job.created_at
        if created_at.tzinfo != uploaded_at.tzinfo:
            created_at = created_at.replace(tzinfo=None)
            comparable_upload = uploaded_at.replace(tzinfo=None)
        else:
            comparable_upload = uploaded_at
        return abs((created_at - comparable_upload).total_seconds())

    return min(
        jobs,
        key=lambda job: (
            time_distance(job),
            -int(job.id),
        ),
    )


def _table_headers(db: Session, table_id: int) -> list[str]:
    """Mengambil header sheet tersimpan menurut urutan kolom aslinya."""
    return [
        row[0]
        or (
            f"Unnamed: {int(row[1]) - 1}"
            if row[1] is not None
            else ""
        )
        for row in db.execute(
            text(
                f"SELECT original_header, source_column_index "
                f"FROM {webos_table('header_library')} "
                "WHERE table_id = :table_id ORDER BY source_column_index"
            ),
            {"table_id": header_owner(db, table_id)},
        ).all()
    ]


def _persist_headerless_loss_ref_as_null(
    db: Session,
    table_id: int,
    header: Optional[str],
) -> None:
    """Mencatat kembali header Loss Ref kosong sebagai NULL pada Header Library."""
    column_index = (
        _unnamed_header_column_index(header)
        if header and _is_unnamed_header(header)
        else None
    )
    if column_index is None:
        return
    if header_owner(db, table_id) != table_id or has_dependents(db, table_id):
        return  # Preserve shared archive; this is only a cosmetic placeholder update.
    db.execute(
        text(
            f"UPDATE {webos_table('header_library')} "
            "SET original_header = NULL "
            "WHERE table_id = :table_id AND source_column_index = :column_index "
            "AND original_header = :header"
        ),
        {
            "table_id": table_id,
            "column_index": column_index,
            "header": header,
        },
    )


def _mapping_fingerprint(mapping: dict[str, str]) -> tuple:
    """Membuat representasi stabil mapping untuk membandingkan versi."""
    return tuple(
        sorted(
            (field, _normalize_mapping_value(header))
            for field, header in mapping.items()
        )
    )


def _column_mapping_rules(
    mapping: dict[str, str],
    catalog: list[dict],
) -> dict[str, str]:
    """Menyaring mapping agar hanya field yang bersumber dari kolom yang dipakai."""
    column_fields = {
        field["field_name"]
        for field in catalog
        if field.get("default_source") == "column"
    }
    return {
        field_name: header
        for field_name, header in mapping.items()
        if field_name in column_fields
    }


def _find_identical_mapping_version(
    mapping: dict[str, str],
    versions: list[tuple[int, dict[str, str]]],
    catalog: list[dict],
) -> Optional[int]:
    """Mencari versi terdahulu yang memiliki mapping kolom identik."""
    fingerprint = _mapping_fingerprint(_column_mapping_rules(mapping, catalog))
    for version, candidate in versions:
        if _mapping_fingerprint(_column_mapping_rules(candidate, catalog)) == fingerprint:
            return version
    return None


def _validate_required_mapping_catalog(dataset_type: str, catalog: list[dict]) -> None:
    """Memastikan katalog database mendefinisikan sumber kolom bagi field wajib."""
    column_fields = {
        field["field_name"]
        for field in catalog
        if field.get("default_source") == "column"
    }
    missing = [
        field
        for field in _workflow_required_fields(dataset_type)
        if field not in column_fields
    ]
    if missing:
        raise HTTPException(
            status_code=500,
            detail=(
                "master_field belum memiliki definisi sumber kolom untuk field wajib: "
                + ", ".join(missing)
                + ". Jalankan backend/scripts/provision_upload_point2_3.py --apply."
            ),
        )


def _select_legacy_mapping_version(
    db: Session,
    context: dict,
    table_id: int,
    mapping: dict[str, str],
    catalog: list[dict],
) -> tuple[int, bool]:
    """Menggunakan ulang atau membuat versi mapping untuk alur legacy dan Infopack."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": f"claim-on-duty:mapping:{context['cedant_code']}:{context['dataset_type'].upper()}"},
    )
    mapping_table = _mapping_table_for_dataset(context["dataset_type"])
    headers = _table_headers(db, table_id)
    fingerprint = _mapping_fingerprint(mapping)
    column_mapping = _column_mapping_rules(mapping, catalog)
    catalog_indexes = _resolve_mapping_catalog_indexes(
        db, context["cedant_code"], context["dataset_type"], column_mapping, table_id
    )

    persistable_fields = {
        field["field_name"]
        for field in catalog
        if field.get("default_source") == "column"
    }
    if set(mapping) <= persistable_fields:
        db_history = db.execute(
            text(
                "SELECT m.mapping_version, f.field_name, m.header_name, "
                "m.column_index "
                f"FROM {mapping_table} m "
                f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
                "WHERE m.cedant_code = :cedant_code "
                "AND m.is_active = TRUE "
                "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type "
                "ORDER BY m.mapping_version DESC"
            ),
            {
                "cedant_code": context["cedant_code"],
                "dataset_type": context["dataset_type"].upper(),
            },
        ).mappings()
        db_versions: dict[int, dict[str, str]] = {}
        for row in db_history:
            field_name = row.get("field_name")
            header_name = row.get("header_name")
            column_index = row.get("column_index")
            if (
                not header_name
                and column_index is not None
                and 0 < int(column_index) <= len(headers)
            ):
                header_name = headers[int(column_index) - 1]
            if field_name in persistable_fields and header_name:
                db_versions.setdefault(int(row["mapping_version"]), {})[field_name] = header_name
        for existing_version, existing_mapping in db_versions.items():
            if _mapping_fingerprint(existing_mapping) == fingerprint:
                _refresh_mapping_catalog_indexes(
                    db, context, existing_version, column_mapping, catalog, catalog_indexes
                )
                return existing_version, False

    existing = db.execute(
        text(
            f"SELECT MAX(mapping_version) FROM {mapping_table} m "
            f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
            "WHERE m.cedant_code = :cedant_code "
            "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type"
        ),
        {
            "cedant_code": context["cedant_code"],
            "dataset_type": context["dataset_type"].upper(),
        },
    ).scalar()
    table_max = db.execute(
        text(
            f"SELECT MAX(t.mapping_version) FROM {webos_table('upload_table')} t "
            f"JOIN {webos_table('upload_batch')} b ON b.batch_id = t.batch_id "
            "WHERE b.cedant_code = :cedant_code "
            "AND UPPER(BTRIM(b.dataset_type)) = :dataset_type"
        ),
        {
            "cedant_code": context["cedant_code"],
            "dataset_type": context["dataset_type"].upper(),
        },
    ).scalar()
    version = max(int(existing or 0), int(table_max or 0)) + 1
    field_ids = _mapping_field_ids(catalog)
    inserts = []
    for field in catalog:
        field_name = field["field_name"]
        if field.get("default_source") != "column" or not mapping.get(field_name):
            continue
        header = mapping[field_name]
        column_index = catalog_indexes.get(field_name)
        inserts.append({
            "cedant_code": context["cedant_code"],
            "field_id": field_ids[field_name],
            "mapping_version": version,
            "source_type": "column",
            "column_index": column_index,
            "header_name": None if _is_unnamed_header(header) else header,
            "created_by": context["uploaded_by"],
        })
    if inserts:
        _synchronize_mapping_table_identity(db, mapping_table)
        db.execute(
            text(
                f"INSERT INTO {mapping_table} "
                "(cedant_code, field_id, mapping_version, source_type, column_index, "
                "header_name, is_active, created_by) "
                "VALUES (:cedant_code, :field_id, :mapping_version, :source_type, "
                ":column_index, :header_name, TRUE, :created_by)"
            ),
            inserts,
        )
    return version, True


def _select_mapping_version(
    db: Session,
    context: dict,
    table_id: int,
    mapping: dict[str, str],
    catalog: list[dict],
) -> tuple[int, bool]:
    """Memilih atau membuat versi mapping berdasarkan snapshot kolom upload."""
    if context["dataset_type"].upper() != "OS CEDANT":
        return _select_legacy_mapping_version(db, context, table_id, mapping, catalog)

    _validate_required_mapping_catalog(context["dataset_type"].upper(), catalog)
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {
            "lock_key": (
                f"claim-on-duty:mapping:{context['cedant_code']}:"
                f"{context['dataset_type'].upper()}"
            )
        },
    )
    column_mapping = _column_mapping_rules(mapping, catalog)

    catalog_indexes = _resolve_mapping_catalog_indexes(
        db, context["cedant_code"], context["dataset_type"], column_mapping, table_id
    )

    db_history = db.execute(
        text(
            "SELECT m.mapping_version, f.field_name, m.header_name "
            f"FROM {webos_table('mapping_cedant')} m "
            f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
            "WHERE m.cedant_code = :cedant_code "
            "AND m.is_active = TRUE "
            "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type "
            "ORDER BY m.mapping_version DESC"
        ),
        {
            "cedant_code": context["cedant_code"],
            "dataset_type": context["dataset_type"].upper(),
        },
    ).mappings()
    db_versions: dict[int, dict[str, str]] = {}
    for row in db_history:
        field_name = row.get("field_name")
        header_name = row.get("header_name")
        if field_name and header_name:
            db_versions.setdefault(int(row["mapping_version"]), {})[field_name] = header_name
    identical = _find_identical_mapping_version(
        column_mapping,
        list(db_versions.items()),
        catalog,
    )
    if identical is not None:
        _refresh_mapping_catalog_indexes(
            db, context, identical, column_mapping, catalog, catalog_indexes
        )
        return identical, False

    existing = db.execute(
        text(
            f"SELECT MAX(mapping_version) FROM {webos_table('mapping_cedant')} m "
            f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
            "WHERE m.cedant_code = :cedant_code "
            "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type"
        ),
        {
            "cedant_code": context["cedant_code"],
            "dataset_type": context["dataset_type"].upper(),
        },
    ).scalar()
    table_max = db.execute(
        text(
            f"SELECT MAX(t.mapping_version) FROM {webos_table('upload_table')} t "
            f"JOIN {webos_table('upload_batch')} b ON b.batch_id = t.batch_id "
            "WHERE b.cedant_code = :cedant_code "
            "AND UPPER(BTRIM(b.dataset_type)) = :dataset_type"
        ),
        {
            "cedant_code": context["cedant_code"],
            "dataset_type": context["dataset_type"].upper(),
        },
    ).scalar()
    version = max(int(existing or 0), int(table_max or 0)) + 1
    field_ids = _mapping_field_ids(catalog)
    inserts = []
    for field_name, header in column_mapping.items():
        inserts.append({
            "cedant_code": context["cedant_code"],
            "field_id": field_ids[field_name],
            "mapping_version": version,
            "source_type": "column",
            "column_index": catalog_indexes[field_name],
            "header_name": header,
            "created_by": context["uploaded_by"],
        })
    if inserts:
        mapping_cedant_table = webos_table("mapping_cedant")
        _synchronize_mapping_table_identity(db, mapping_cedant_table)
        db.execute(
            text(
                f"INSERT INTO {mapping_cedant_table} "
                "(cedant_code, field_id, mapping_version, source_type, column_index, "
                "header_name, is_active, created_by) "
                "VALUES (:cedant_code, :field_id, :mapping_version, :source_type, "
                ":column_index, :header_name, TRUE, :created_by)"
            ),
            inserts,
        )
    return version, True


def _normalize_cob(db: Session, value: str) -> tuple[Optional[str], Optional[str]]:
    """Mencocokkan nilai Class of Business ke master kode kelas bisnis."""
    cob = (value or "").strip()
    if not cob:
        return None, None
    match = db.execute(
        text(
            f"SELECT class_code, class_name FROM {webos_table('master_class_code')} "
            "WHERE UPPER(BTRIM(class_code)) = UPPER(:value) "
            "OR UPPER(BTRIM(class_mcode)) = UPPER(:value) "
            "OR UPPER(BTRIM(class_name)) = UPPER(:value) "
            "ORDER BY CASE "
            "WHEN UPPER(BTRIM(class_code)) = UPPER(:value) THEN 0 "
            "WHEN UPPER(BTRIM(class_mcode)) = UPPER(:value) THEN 1 ELSE 2 END "
            "LIMIT 1"
        ),
        {"value": cob},
    ).mappings().first()
    if match:
        return match["class_code"], (match["class_name"] or "").strip() or cob
    return (cob[:50] or None), cob[:100] or None


def _build_workflow_cedant_row(
    data: dict,
    mapping: dict[str, str],
    context: dict,
) -> dict:
    """Membentuk record OS Cedant dari raw row dan mapping yang dikonfirmasi."""
    raw_dol = _raw_value(data, mapping, "dol") or _find(data, *DOL_PATTERNS)
    raw_outstanding = _raw_value(data, mapping, "outstanding")
    raw_currency = context.get("__currency") or _raw_value(data, mapping, "currency")
    return {
        "cedant_code": context["cedant_code"],
        "class_code": context.get("__cob") or _raw_value(data, mapping, "class_code", "cob") or None,
        "doc_no": (
            _raw_value(data, mapping, "loss_ref", "doc_no")
            or _find_doc_no(data)
        )[:255] or None,
        "dol": _parse_dol(raw_dol) if raw_dol else None,
        "outstanding": _parse_decimal(raw_outstanding),
        "currency": raw_currency[:10] or None,
        "_currency_constant": context.get("__currency"),
        "month": int(context["reporting_month"]),
        "year": int(context["reporting_year"]),
        "file_name": context["file_name"],
        "sheet_name": context["sheet_name"],
    }


def _has_cedant_result_values(row: dict) -> bool:
    """Memeriksa apakah record OS Cedant memiliki setidaknya satu nilai yang layak disimpan."""
    return any(
        row.get(field) not in (None, "")
        for field in ("doc_no", "dol", "outstanding", "currency")
    )


def _cedant_result_table_name(
    short_name: str,
    dataset_type: str = "OS CEDANT",
) -> str:
    """Menentukan nama tabel hasil cedant berdasarkan short name dan tipe dataset."""
    return result_table_name(short_name, dataset_type)


def _delete_cedant_result_period(
    db: Session,
    *,
    table_name: str,
    cedant_code: str,
    month: int,
    year: int,
) -> int:
    """Menghapus hasil rekonsiliasi cedant untuk periode yang akan diganti."""
    preparer = text_identifier_preparer(db)
    quoted_table = preparer.quote(table_name)
    quoted_schema = preparer.quote_schema(RESULT_SCHEMA)
    result = db.execute(
        text(
            f"DELETE FROM {quoted_schema}.{quoted_table} "
            "WHERE cedant_code = :cedant_code "
            "AND reporting_month = :month "
            "AND reporting_year = :year"
        ),
        {
            "cedant_code": cedant_code,
            "month": month,
            "year": year,
        },
    )
    return max(result.rowcount or 0, 0)


def _coerce_library_cell_value(raw_value, udt_name: str):
    """Menyesuaikan nilai mentah kolom header_library dengan tipe kolom PostgreSQL tujuan."""
    if raw_value is None:
        return None
    if isinstance(raw_value, str):
        stripped = raw_value.strip()
        if not stripped:
            return None
    else:
        stripped = str(raw_value).strip()
        if not stripped:
            return None

    normalized_udt = (udt_name or "text").strip().lower()
    if normalized_udt == "date":
        return _parse_dol(raw_value)
    if normalized_udt == "numeric":
        return _parse_decimal(raw_value)
    if normalized_udt in {"int2", "int4", "int8"}:
        try:
            return int(Decimal(stripped.replace(",", "")))
        except (InvalidOperation, ValueError):
            return None
    return stripped


def _write_cedant_result_rows(
    db: Session,
    *,
    cedant_code: str,
    table_id: int,
    month: int,
    year: int,
    file_name: str,
    sheet_name: str,
    mapping: dict[str, str],
    catalog: list[dict],
    rows: list[tuple[dict, dict, int]],
    replace_period: bool = False,
    dataset_type: str = "OS CEDANT",
    treaty_type: Optional[str] = None,
) -> tuple[str, int, int]:
    """Menyiapkan skema tujuan dan menyimpan hasil OS Cedant atau Infopack per baris Excel."""
    is_infopack = dataset_type.strip().upper() == "INFOPACK"
    treaty_type = _normalize_treaty_type(treaty_type) if is_infopack else None
    if is_infopack and not treaty_type:
        raise HTTPException(status_code=422, detail="Pilih tipe INFOPACK sebelum menyimpan. Upload lama perlu disiapkan ulang dengan tipe yang benar.")
    short_name = db.execute(
        text(
            f"SELECT cedant_short_name FROM {webos_table('oscedant_code')} "
            "WHERE cedant_code = :cedant_code"
        ),
        {"cedant_code": cedant_code},
    ).scalar()
    if not short_name:
        raise HTTPException(
            status_code=422,
            detail=f"Short name cedant '{cedant_code}' belum tersedia di master cedant.",
        )

    table_name = _cedant_result_table_name(str(short_name), dataset_type)
    result_source_mapping = dict(mapping)
    # A fixed currency is a field value, not an Excel header. Resolve its existing
    # destination by field identity (or create the canonical currency column).
    constant_currency = next((normalized.get('_currency_constant') for _,normalized,_ in rows if normalized.get('_currency_constant')), None)
    if constant_currency:
        result_source_mapping['currency'] = 'currency'
    if dataset_type.strip().upper() == "INFOPACK":
        if not result_source_mapping.get("class_code") and result_source_mapping.get("cob"):
            result_source_mapping["class_code"] = result_source_mapping["cob"]
        result_source_mapping.pop("cob", None)
    field_data_types = {
        str(field.get("field_name") or ""): str(field.get("data_type") or "")
        .strip()
        .lower()
        for field in catalog
    }
    result_mapping = resolve_result_columns(
        db,
        table_name=table_name,
        cedant_code=cedant_code,
        mapping=result_source_mapping,
        catalog=catalog,
        dataset_type=dataset_type,
    )
    library_entries = load_header_library_columns(
        db,
        cedant_code=cedant_code,
        table_id=table_id,
        dataset_type=dataset_type,
    )
    column_order: list[str] = []
    if library_entries:
        mapped_by_source_cf = {
            " ".join(str(source_header).split()).casefold(): result_mapping[field_name]
            for field_name, source_header in result_source_mapping.items()
            if source_header and field_name != "class_code" and field_name in result_mapping
        }
        for entry in library_entries:
            if entry["table_id"] != table_id:
                continue
            cleaned_cf = " ".join(entry["original_header"].split()).casefold()
            col_name = mapped_by_source_cf.get(cleaned_cf)
            if col_name and col_name not in column_order:
                column_order.append(col_name)
    ensure_result_table(
        db,
        table_name=table_name,
        mapping=result_mapping,
        catalog=catalog,
        dataset_type=dataset_type,
        library_columns=None,
        column_order=column_order or None,
    )

    if is_infopack:
        preparer = text_identifier_preparer(db)
        db.execute(text(
            f"ALTER TABLE {preparer.quote_schema(RESULT_SCHEMA)}.{preparer.quote(table_name)} "
            "ADD COLUMN IF NOT EXISTS treaty_type TEXT"
        ))
        # Historical type is recoverable only from explicit batch metadata.
        db.execute(text(
            f"UPDATE {preparer.quote_schema(RESULT_SCHEMA)}.{preparer.quote(table_name)} AS target "
            "SET treaty_type = batch.treaty_type "
            f"FROM {webos_table('upload_table')} sheet "
            f"JOIN {webos_table('upload_batch')} batch ON batch.batch_id = sheet.batch_id "
            "WHERE target.upload_table_id = sheet.table_id AND target.treaty_type IS NULL "
            "AND batch.treaty_type IN ('PROPORTIONAL', 'NON-PROPORTIONAL') "
            "AND target.cedant_code = :cedant_code"
        ), {"cedant_code": cedant_code})
    table_columns = {
        row[0]
        for row in db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = :result_schema AND table_name = :table_name"
            ),
            {"result_schema": RESULT_SCHEMA, "table_name": table_name},
        ).all()
    }
    mapped_columns: dict[str, tuple[str, str]] = {}
    for field_name, header in result_source_mapping.items():
        if not header:
            continue
        if field_name == "class_code":
            continue
        result_column = result_mapping.get(field_name)
        if not result_column:
            raise HTTPException(
                status_code=422,
                detail=f"Kolom tujuan hasil untuk field '{field_name}' tidak ditemukan.",
            )
        if result_column in {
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
        }:
            raise HTTPException(
                status_code=422,
                detail=f"Kolom hasil '{result_column}' bentrok dengan metadata tabel hasil.",
            )
        if result_column in mapped_columns:
            raise HTTPException(
                status_code=422,
                detail=f"Lebih dari satu mapping menggunakan kolom hasil '{result_column}'.",
            )
        mapped_columns[result_column] = (field_name, header)

    if not mapped_columns:
        return table_name, 0, 0

    library_insert_columns: dict[str, str] = {}
    column_udt_types: dict[str, str] = {}

    missing_mapped_columns = set(mapped_columns) - table_columns
    if missing_mapped_columns:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Kolom mapping {', '.join(sorted(missing_mapped_columns))} belum tersedia "
                f"di {RESULT_SCHEMA}.{table_name}."
            ),
        )

    metadata_values = {
        "cedant_code": cedant_code,
        "class_code": None,
        "upload_table_id": table_id,
        "reporting_month": month,
        "reporting_year": year,
        "file_name": file_name,
        "sheet_name": sheet_name,
    }
    if is_infopack:
        metadata_values["treaty_type"] = treaty_type
    missing_metadata = set(metadata_values) - table_columns
    if missing_metadata:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Kolom metadata {', '.join(sorted(missing_metadata))} belum tersedia di "
                f"{RESULT_SCHEMA}.{table_name}."
            ),
        )
    if "excel_row_number" not in table_columns:
        raise HTTPException(
            status_code=422,
            detail=f"Kolom excel_row_number belum tersedia di {RESULT_SCHEMA}.{table_name}.",
        )

    ordered_value_columns: list[str] = []
    seen_insert_cf: set[str] = set()
    for col_name in column_order:
        if (col_name in mapped_columns or col_name in library_insert_columns) and col_name.casefold() not in seen_insert_cf:
            ordered_value_columns.append(col_name)
            seen_insert_cf.add(col_name.casefold())
    for col_name in mapped_columns:
        if col_name.casefold() not in seen_insert_cf:
            ordered_value_columns.append(col_name)
            seen_insert_cf.add(col_name.casefold())
    for col_name in library_insert_columns:
        if col_name.casefold() not in seen_insert_cf:
            ordered_value_columns.append(col_name)
            seen_insert_cf.add(col_name.casefold())

    insert_columns = [
        "cedant_code",
        "class_code",
        "upload_table_id",
        "excel_row_number",
        *ordered_value_columns,
        "reporting_month",
        "reporting_year",
        "file_name",
        "sheet_name",
        *(["treaty_type"] if is_infopack else []),
    ]
    preparer = text_identifier_preparer(db)
    quoted_table = preparer.quote(table_name)
    quoted_schema = preparer.quote_schema(RESULT_SCHEMA)
    quoted_columns = ", ".join(preparer.quote(column) for column in insert_columns)
    value_names = [f"value_{index}" for index in range(len(insert_columns))]
    insert_sql = text(
        f"INSERT INTO {quoted_schema}.{quoted_table} ({quoted_columns}) "
        f"VALUES ({', '.join(':' + name for name in value_names)}) "
        + ("ON CONFLICT (upload_table_id, excel_row_number) DO UPDATE SET "
            + ", ".join(
                f"{preparer.quote(column)} = EXCLUDED.{preparer.quote(column)}"
                for column in insert_columns
                if column not in {"upload_table_id", "excel_row_number"}
            )
        )
    )

    parameters = []
    for source_data, normalized, excel_row in rows:
        if not excel_row:
            raise HTTPException(
                status_code=422,
                detail="Nomor baris Excel tidak tersedia untuk penyimpanan hasil cedant.",
            )
        values = {
            **metadata_values,
            "excel_row_number": int(excel_row),
        }
        class_code_header = mapping.get("class_code") or mapping.get("cob")
        if class_code_header:
            values["class_code"] = (
                normalized.get("class_code") or source_data.get(class_code_header)
            )
        else:
            values["class_code"] = normalized.get("class_code")
        for result_column, (field_name, source_header) in mapped_columns.items():
            if field_name == "currency" and constant_currency:
                values[result_column] = constant_currency
            elif field_name == "outstanding":
                values[result_column] = normalized.get("outstanding")
            elif field_name == "dol" and dataset_type.strip().upper() != "INFOPACK":
                values[result_column] = normalized.get("dol")
            elif (
                dataset_type.strip().upper() == "INFOPACK"
                and (
                    field_name == "dol"
                    or field_data_types.get(field_name) == "date"
                )
            ):
                raw_date = normalized.get(field_name)
                if raw_date is None:
                    raw_date = source_data.get(source_header)
                parsed_date = _parse_dol(raw_date)
                if (
                    field_name == "dol"
                    and
                    raw_date is not None
                    and str(raw_date).strip().lower() not in ("", "nan", "none", "-", "n/a")
                    and parsed_date is None
                ):
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            f"Nilai tanggal '{source_header}' tidak valid pada "
                            f"baris Excel {excel_row}."
                        ),
                    )
                values[result_column] = parsed_date
            elif dataset_type.strip().upper() == "INFOPACK" and field_name in {
                "gross",
                "surplus_outstanding",
                "qs_outstanding",
                "tsi",
            }:
                values[result_column] = _parse_decimal(normalized.get(field_name))
            elif dataset_type.strip().upper() == "INFOPACK" and field_name in {
                "insured",
                "title",
            }:
                values[result_column] = normalized.get("title") or source_data.get(
                    source_header
                )
            elif dataset_type.strip().upper() == "INFOPACK" and field_name == "cob":
                values[result_column] = normalized.get("cob") or source_data.get(
                    source_header
                )
            else:
                values[result_column] = source_data.get(source_header)
        for pg_col, orig_header in library_insert_columns.items():
            raw_cell = source_data.get(orig_header)
            if raw_cell is None:
                cleaned_header = " ".join(orig_header.split())
                if cleaned_header in source_data:
                    raw_cell = source_data.get(cleaned_header)
            values[pg_col] = _coerce_library_cell_value(
                raw_cell,
                column_udt_types.get(pg_col, "text"),
            )
        parameters.append(
            {name: values.get(column) for name, column in zip(value_names, insert_columns)}
        )

    replaced = 0
    # Replacements are driven by claims in this sheet, never by period/file alone.
    # Keep all detail rows in the current batch, including repeated claim refs.
    loss_column = result_mapping.get("loss_ref") or result_mapping.get("doc_no")
    claim_refs = sorted({
        _raw_value(source, mapping, "loss_ref", "doc_no")
        for source, _, _ in rows
    } - {""})
    if parameters and loss_column and claim_refs:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
                   {"lock_key": f"{cedant_code}|{month}|{year}"})
        type_clause = " AND target.treaty_type = :treaty_type" if is_infopack else ""
        deleted = db.execute(text(
            f"DELETE FROM {quoted_schema}.{quoted_table} AS target "
            "WHERE target.cedant_code = :cedant_code "
            "AND target.reporting_month = :month AND target.reporting_year = :year "
            f"AND BTRIM(CAST(target.{preparer.quote(loss_column)} AS TEXT)) = ANY(CAST(:claim_refs AS TEXT[])) "
            + type_clause +
            f" AND NOT EXISTS (SELECT 1 FROM {webos_table('upload_table')} current_sheet "
            f"JOIN {webos_table('upload_table')} old_sheet ON old_sheet.table_id = target.upload_table_id "
            "WHERE current_sheet.table_id = :table_id AND old_sheet.batch_id = current_sheet.batch_id)"
        ), {"cedant_code": cedant_code, "month": month, "year": year,
            "treaty_type": treaty_type, "claim_refs": claim_refs, "table_id": table_id})
        replaced = max(deleted.rowcount or 0, 0)
    if not parameters:
        return table_name, 0, replaced

    result = db.execute(insert_sql, parameters)
    return table_name, max(result.rowcount or 0, 0), replaced


def _write_infopack_result_rows(
    db: Session,
    *,
    cedant_code: str,
    batch_id: int,
    table_id: int,
    month: int,
    year: int,
    file_name: str,
    sheet_name: str,
    mapping: dict[str, str],
    catalog: list[dict],
    rows: list[tuple[dict, dict, int]],
) -> tuple[str, int, int]:
    """Menyimpan hasil Infopack ke tabel hasil cedant dengan metadata sumber upload."""
    short_name = db.execute(
        text(
            f"SELECT cedant_short_name FROM {webos_table('oscedant_code')} "
            "WHERE cedant_code = :cedant_code"
        ),
        {"cedant_code": cedant_code},
    ).scalar()
    if not short_name:
        raise HTTPException(
            status_code=422,
            detail=f"Short name cedant '{cedant_code}' belum tersedia di master cedant.",
        )

    table_name = infopack_result_table_name(str(short_name))
    result_mapping = resolve_result_columns(
        db,
        table_name=table_name,
        cedant_code=cedant_code,
        mapping=mapping,
        catalog=catalog,
        dataset_type="INFOPACK",
    )
    ensure_result_table(
        db,
        table_name=table_name,
        mapping=result_mapping,
        catalog=catalog,
    )

    table_columns = {
        row[0]
        for row in db.execute(
            text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = :result_schema AND table_name = :table_name"
            ),
            {"result_schema": RESULT_SCHEMA, "table_name": table_name},
        ).all()
    }
    mapped_columns: dict[str, tuple[str, str]] = {}
    for field_name, header in mapping.items():
        if not header or field_name == "class_code":
            continue
        result_column = result_mapping.get(field_name)
        if not result_column:
            raise HTTPException(
                status_code=422,
                detail=f"Kolom tujuan hasil untuk field '{field_name}' tidak ditemukan.",
            )
        if result_column in RESULT_METADATA_COLUMNS:
            raise HTTPException(
                status_code=422,
                detail=f"Kolom hasil '{result_column}' bentrok dengan metadata tabel hasil.",
            )
        if result_column in mapped_columns:
            raise HTTPException(
                status_code=422,
                detail=f"Lebih dari satu mapping menggunakan kolom hasil '{result_column}'.",
            )
        mapped_columns[result_column] = (field_name, header)

    if not mapped_columns:
        return table_name, 0, 0

    missing_mapped_columns = set(mapped_columns) - table_columns
    if missing_mapped_columns:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Kolom mapping {', '.join(sorted(missing_mapped_columns))} belum tersedia "
                f"di {RESULT_SCHEMA}.{table_name}."
            ),
        )

    already_replaced = db.execute(
        text(
            "SELECT EXISTS ("
            f"SELECT 1 FROM {webos_table('upload_table')} "
            "WHERE batch_id = :batch_id AND confirmed_at IS NOT NULL"
            ")"
        ),
        {"batch_id": batch_id},
    ).scalar_one()
    replaced = 0
    if not already_replaced:
        replaced = _delete_cedant_result_period(
            db,
            table_name=table_name,
            cedant_code=cedant_code,
            month=month,
            year=year,
        )

    metadata_values = {
        "cedant_code": cedant_code,
        "class_code": None,
        "upload_table_id": table_id,
        "excel_row_number": None,
        "reporting_month": month,
        "reporting_year": year,
        "file_name": file_name,
        "sheet_name": sheet_name,
    }
    missing_metadata = set(metadata_values) - table_columns
    if missing_metadata:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Kolom metadata {', '.join(sorted(missing_metadata))} belum tersedia "
                f"di {RESULT_SCHEMA}.{table_name}."
            ),
        )

    insert_columns = [
        "cedant_code",
        "class_code",
        "upload_table_id",
        "excel_row_number",
        *mapped_columns,
        "reporting_month",
        "reporting_year",
        "file_name",
        "sheet_name",
    ]
    preparer = text_identifier_preparer(db)
    quoted_table = preparer.quote(table_name)
    quoted_schema = preparer.quote_schema(RESULT_SCHEMA)
    quoted_columns = ", ".join(preparer.quote(column) for column in insert_columns)
    value_names = [f"value_{index}" for index in range(len(insert_columns))]
    insert_sql = text(
        f"INSERT INTO {quoted_schema}.{quoted_table} ({quoted_columns}) "
        f"VALUES ({', '.join(':' + name for name in value_names)}) "
        "ON CONFLICT (upload_table_id, excel_row_number) DO NOTHING"
    )

    parameters = []
    for source_data, normalized, excel_row in rows:
        if not excel_row:
            raise HTTPException(
                status_code=422,
                detail="Nomor baris Excel tidak tersedia untuk penyimpanan hasil Infopack.",
            )
        values = {
            **metadata_values,
            "excel_row_number": int(excel_row),
        }
        values["class_code"] = normalized.get("class_code")
        for result_column, (field_name, source_header) in mapped_columns.items():
            if field_name in {
                "dol",
                "gross",
                "tsi",
                "cob",
                "title",
                "value",
                "surplus_outstanding",
                "qs_outstanding",
            }:
                values[result_column] = normalized.get(field_name)
            else:
                values[result_column] = source_data.get(source_header)
        parameters.append(
            {name: values.get(column) for name, column in zip(value_names, insert_columns)}
        )

    if not parameters:
        return table_name, 0, replaced

    result = db.execute(insert_sql, parameters)
    return table_name, max(result.rowcount or 0, 0), replaced


def _build_workflow_infopack_row(
    db: Session,
    data: dict,
    mapping: dict[str, str],
    context: dict,
    excel_row: int,
) -> dict:
    """Membentuk dan menormalkan record Infopack dari raw row dan mapping terpilih."""
    class_code_source = (
        _raw_value(data, mapping, "class_code")
        or _raw_value(data, mapping, "cob")
        or context.get("__cob")
    )
    normalized_class_code, normalized_cob = _normalize_cob(
        db,
        class_code_source or "",
    )
    raw_dol = _raw_value(data, mapping, "dol")
    raw_gross = _raw_value(data, mapping, "gross", "value")
    raw_tsi = _raw_value(data, mapping, "tsi")
    raw_surplus_outstanding = _raw_value(data, mapping, "surplus_outstanding")
    raw_qs_outstanding = _raw_value(data, mapping, "qs_outstanding")
    loss_ref = _raw_value(data, mapping, "loss_ref")
    title = _raw_value(data, mapping, "insured", "title")
    raw_value = _raw_value(data, mapping, "value") or raw_gross
    return {
        "cedant_code": context["cedant_code"],
        "class_code": normalized_class_code,
        "title": title or None,
        "loss_ref": loss_ref or None,
        "value": raw_value or None,
        "row_index": excel_row,
        "month": int(context["reporting_month"]),
        "year": int(context["reporting_year"]),
        "file_name": context["file_name"],
        "sheet_name": context["sheet_name"],
        "dol": _parse_dol(raw_dol) if raw_dol else None,
        "_raw_dol": raw_dol,
        "cob": normalized_cob,
        "currency": context.get("__currency") or _raw_value(data, mapping, "currency") or None,
        "_currency_constant": context.get("__currency"),
        "gross": _parse_decimal(raw_gross),
        "_raw_gross": raw_gross,
        "tsi": _parse_decimal(raw_tsi),
        "surplus_outstanding": _parse_decimal(raw_surplus_outstanding),
        "qs_outstanding": _parse_decimal(raw_qs_outstanding),
        "_raw_surplus_outstanding": raw_surplus_outstanding,
        "_raw_qs_outstanding": raw_qs_outstanding,
    }


def _save_master_upload(
    db: Session,
    job: Optional[UploadJob],
    *,
    file_bytes: bytes,
    session_id: str,
    cedant_code: str,
    cedant_name: Optional[str],
    target_table: str,
    bulan: str,
    tahun: str,
    file_name: str,
    sheet_name: str,
    scanned_headers: list[str],
    effective_col_map: dict,
    raw_result: dict,
    rows_by_index: dict[int, dict],
    treaty_type: Optional[str] = None,
) -> tuple[int, int, dict]:
    """Menyimpan upload kompatibilitas beserta batch, header, raw row, Master, dan hasil cedant."""
    try:
        month = int(bulan)
        year = int(tahun)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="Bulan dan tahun pelaporan harus berupa angka.")
    if (
        not 1 <= month <= 12
        or len(str(tahun).strip()) != 4
        or not 1900 <= year <= 9999
    ):
        raise HTTPException(
            status_code=422,
            detail="Bulan harus 1-12 dan tahun harus antara 1900-9999.",
        )
    if not cedant_code:
        raise HTTPException(status_code=422, detail="Cedant wajib dipilih atau berhasil dideteksi.")
    if len(cedant_code) > 10:
        raise HTTPException(status_code=422, detail="Kode cedant melebihi batas 10 karakter.")

    cedant_exists = db.execute(
        text(f"SELECT 1 FROM {webos_table('oscedant_code')} WHERE cedant_code = :code"),
        {"code": cedant_code},
    ).scalar()
    if not cedant_exists:
        raise HTTPException(
            status_code=422,
            detail=f"Kode cedant '{cedant_code}' tidak terdaftar pada {WEBOS_TABLES['oscedant_code']}.",
        )

    available_sheets = get_sheet_names(file_bytes)
    try:
        sheet_index = available_sheets.index(sheet_name) + 1
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Sheet '{sheet_name}' tidak ditemukan pada workbook.",
        ) from exc

    dataset_type = "INFOPACK" if target_table == INFOPACK_TABLE else "OS CEDANT"
    display_type = "Infopack" if target_table == INFOPACK_TABLE else "OS Cedant"
    treaty_type = _normalize_treaty_type(treaty_type) if dataset_type == "INFOPACK" else None
    if dataset_type == "INFOPACK" and not treaty_type:
        raise HTTPException(status_code=422, detail="Pilih tipe INFOPACK sebelum menyimpan.")
    _ensure_upload_treaty_type(db)
    batch_id = db.execute(
        text(
            f"INSERT INTO {webos_table('upload_batch')} "
            "(cedant_code, dataset_type, file_name, reporting_month, reporting_year, "
            "file_hash, uploaded_by, treaty_type, status) "
            "VALUES (:cedant_code, :dataset_type, :file_name, :reporting_month, "
            ":reporting_year, :file_hash, :uploaded_by, :treaty_type, 'processed') "
            "RETURNING batch_id"
        ),
        {
            "cedant_code": cedant_code,
            "dataset_type": dataset_type,
            "file_name": file_name,
            "reporting_month": month,
            "reporting_year": year,
            "file_hash": hashlib.sha256(file_bytes).hexdigest(),
            "treaty_type": treaty_type,
            "uploaded_by": session_id,
        },
    ).scalar_one()
    _classify_identical_infopack_batches(
        db, cedant_code=cedant_code, month=month, year=year,
        file_hash=hashlib.sha256(file_bytes).hexdigest(), treaty_type=treaty_type,
    )
    table_id = db.execute(
        text(
            f"INSERT INTO {webos_table('upload_table')} "
            "(batch_id, sheet_name, sheet_index, status) "
            "VALUES (:batch_id, :sheet_name, :sheet_index, 'processed') "
            "RETURNING table_id"
        ),
        {
            "batch_id": batch_id,
            "sheet_name": sheet_name,
            "sheet_index": sheet_index,
        },
    ).scalar_one()

    if scanned_headers:
        _synchronize_header_library_identity(db)
        header_rows = _header_library_insert_rows(
            db, cedant_code, dataset_type, scanned_headers
        )
        archive_headers(db, table_id, cedant_code, dataset_type, header_rows)

    is_infopack = target_table == INFOPACK_TABLE
    has_master_table = _legacy_master_table_usable(db, target_table)
    if is_infopack or not has_master_table:
        period_rows_replaced = 0
        replace_period = (
            _lock_upload_period(
                db,
                cedant_code=cedant_code,
                month=month,
                year=year,
                batch_id=batch_id,
            )
            if rows_by_index
            else False
        )
        stats = {"inserted": 0, "skipped": 0, "updated": 0}
    else:
        period_rows_replaced, replace_period = _replace_cedant_master_period(
            db,
            cedant_code=cedant_code,
            month=month,
            year=year,
            batch_id=batch_id,
        )
        stats = _write_cedant_rows(
            db,
            list(rows_by_index.values()),
            period_locked=True,
            upload_batch_id=batch_id,
        )
    stats["period_rows_replaced"] = period_rows_replaced
    source_rows = raw_result.get("rows") or []
    sample_row_data = source_rows[0]["data"] if source_rows else {}
    mapped_excel_cols = {
        part.strip()
        for value in effective_col_map.values()
        if value
        for part in str(value).split("|")
        if part.strip()
    }
    unmapped_headers = [header for header in scanned_headers if header not in mapped_excel_cols]
    effective_job_id = job.id if job is not None else batch_id

    if not is_infopack and _legacy_master_table_usable(db, "master_scanned_schemas"):
        # Simpan metadata struktur Excel per file/sheet, bukan seluruh isi baris.
        db.add(
            ScannedSchema(
                job_id=effective_job_id,
                session_id=session_id,
                cedant_code=cedant_code,
                cedant_name=cedant_name,
                tipe_data=display_type,
                bulan=str(bulan),
                tahun=str(tahun),
                file_name=file_name,
                sheet_name=sheet_name,
                scanned_headers=json.dumps(scanned_headers, ensure_ascii=False),
                column_mapping=json.dumps(effective_col_map, ensure_ascii=False),
                unmapped_headers=json.dumps(unmapped_headers, ensure_ascii=False),
                sample_row=json.dumps(sample_row_data, ensure_ascii=False),
                total_columns=len(scanned_headers),
                total_rows=raw_result["total_rows"],
            )
        )
    _insert_raw_cell_rows(
        db,
        table_id,
        cedant_code,
        scanned_headers,
        source_rows,
    )

    result_table_name = None
    result_rows_appended = 0
    result_rows_replaced = 0
    result_context = {
        "cedant_code": cedant_code,
        "reporting_month": month,
        "reporting_year": year,
        "file_name": file_name,
        "sheet_name": sheet_name,
    }
    result_rows = []
    for index, source_row in enumerate(source_rows):
        source_data = dict(source_row.get("data") or {})
        if not source_data:
            continue
        if _is_claim_summary_row(source_data, effective_col_map):
            continue
        excel_row = int(source_row.get("excel_row", index + 2))
        if is_infopack:
            normalized = rows_by_index.get(excel_row)
            if not normalized:
                continue
        else:
            normalized = _build_workflow_cedant_row(
                source_data, effective_col_map, result_context
            )
            if not _has_cedant_result_values(normalized):
                continue
        result_rows.append((source_data, normalized, excel_row))
    result_table_name, result_rows_appended, result_rows_replaced = _write_cedant_result_rows(
        db,
        cedant_code=cedant_code,
        table_id=table_id,
        month=month,
        year=year,
        file_name=file_name,
        sheet_name=sheet_name,
        mapping=effective_col_map,
        catalog=_load_field_catalog(db, dataset_type),
        rows=result_rows,
        replace_period=replace_period,
        dataset_type=dataset_type,
        treaty_type=treaty_type,
    )
    stats["result_table"] = result_table_name
    stats["result_rows_appended"] = result_rows_appended
    stats["result_rows_replaced"] = result_rows_replaced
    if is_infopack or not has_master_table:
        stats["inserted"] = result_rows_appended
        stats["skipped"] = max(len(source_rows) - result_rows_appended, 0)

    if job is not None:
        job.sheet_name = sheet_name or job.sheet_name
        job.status = "done"
        job.total_rows = raw_result["total_rows"]
        job.rows_appended = stats["inserted"]
        job.rows_skipped = stats["skipped"]
    db.commit()
    return batch_id, table_id, stats


def _match_header_by_patterns(columns: list[str], patterns: tuple) -> str:
    """Mengembalikan header pertama yang cocok dengan salah satu pola yang diberikan."""
    for pat in patterns:
        for col in columns:
            if re.search(pat, str(col).strip(), re.IGNORECASE):
                return str(col)
    return ""


def _auto_match_headers_for_sheet(
    columns: list[str],
    is_infopack: bool,
    db_col_map: dict,
) -> dict:
    """
    Petakan daftar nama kolom Excel (`columns`) ke field utama DB.
    Prioritas:
    1. Mapping aktif dari tabel `master_mapping_column` (`db_col_map`)
    2. Regex fallback patterns
    """
    lower_lookup = {str(c).strip().lower(): str(c) for c in columns}
    matched: dict[str, str] = {}
    rule_fields = set((db_col_map or {}).keys())

    def has_mapping_rule(*field_names: str) -> bool:
        return any(field_name in rule_fields for field_name in field_names)

    def resolve_header(value: str) -> str:
        if is_infopack:
            return _match_infopack_mapping_header(value, columns) or ""
        return lower_lookup.get(value.strip().lower(), "")

    # 1. Coba dari db_col_map terlebih dahulu
    for field_name, excel_col in (db_col_map or {}).items():
        if not excel_col:
            continue
        if "|" in str(excel_col):
            parts = [p.strip() for p in str(excel_col).split("|") if p.strip()]
            resolved_parts = [resolve_header(part) for part in parts]
            if all(resolved_parts):
                matched[field_name] = "|".join(resolved_parts)
        else:
            found = resolve_header(str(excel_col).strip())
            if found:
                matched[field_name] = found

    # 2. Fallback regex untuk field yang belum terpetakan
    if is_infopack:
        if not matched.get("loss_ref") and not has_mapping_rule("loss_ref", "doc_no"):
            m = _match_header_by_patterns(columns, INFOPACK_LOSS_REF_PATTERNS)
            if m:
                matched["loss_ref"] = m
        if not matched.get("insured") and not has_mapping_rule("insured", "title"):
            m = _match_header_by_patterns(
                columns, INSURED_PATTERNS + (r"title|uraian|description|nama",)
            )
            if m:
                matched["insured"] = m
        if not matched.get("title") and not has_mapping_rule("title", "insured"):
            m = _match_header_by_patterns(columns, INSURED_PATTERNS + (r"title|uraian|description|nama",))
            if m:
                matched["title"] = m
        if not matched.get("value") and not has_mapping_rule("value"):
            m = _match_header_by_patterns(columns, VALUE_PATTERNS + OUTSTANDING_PATTERNS)
            if m:
                matched["value"] = m
        for field_name, patterns in (
            ("class_code", CLASS_CODE_PATTERNS),
            ("dol", DOL_PATTERNS),
            ("cob", COB_PATTERNS),
            ("gross", GROSS_PATTERNS),
            ("tsi", TSI_PATTERNS),
            ("currency", CURRENCY_PATTERNS),
            ("policy_number", (r"policy\s*(?:no|number|#)", r"policy\s*number")),
            (
                "policy_comm_date",
                (r"policy\s*(?:commencement|comm|inception|start)\s*date",),
            ),
            (
                "policy_expiry_date",
                (r"policy\s*(?:expiry|expiration|end)\s*date",),
            ),
            (
                "surplus_outstanding",
                (
                    r"\bsurplus\b",
                    r"\bspl\b",
                    r"\bsur\s+plus\b",
                ),
            ),
            (
                "qs_outstanding",
                (
                    r"\bq\s*/\s*s\b",
                    r"\b(?:qs|qts)\b",
                    r"\bquota[\s_-]*share\b",
                ),
            ),
        ):
            if not matched.get(field_name) and not has_mapping_rule(field_name):
                m = _match_header_by_patterns(columns, patterns)
                if m:
                    matched[field_name] = m
    else:
        if not matched.get("doc_no") and not has_mapping_rule("doc_no", "loss_ref"):
            m = _match_header_by_patterns(columns, DOC_NO_PATTERNS)
            if m:
                matched["doc_no"] = m
        if not matched.get("title") and not has_mapping_rule("title", "insured"):
            m = _match_header_by_patterns(columns, INSURED_PATTERNS + (r"^Name_TTG$",))
            if m:
                matched["title"] = m
        if not matched.get("outstanding") and not has_mapping_rule("outstanding"):
            m = _match_header_by_patterns(columns, OUTSTANDING_PATTERNS)
            if m:
                matched["outstanding"] = m
        if not matched.get("dol") and not has_mapping_rule("dol"):
            m = _match_header_by_patterns(columns, DOL_PATTERNS)
            if m:
                matched["dol"] = m
        if not matched.get("currency") and not has_mapping_rule("currency"):
            m = _match_header_by_patterns(columns, CURRENCY_PATTERNS)
            if m:
                matched["currency"] = m

    return matched


# ═══════════════════════════════════════════════════════════
# POST /api/master/inspect
# ═══════════════════════════════════════════════════════════

def _archive_active_mapping_version(
    db: Session, cedant_code: str, dataset_type: str, mapping_version: int, version_token: int
) -> int:
    """Archive a version while the caller holds the cedant and dataset lock."""
    mapping_table = _mapping_table_for_dataset(dataset_type)
    fields_table = webos_table("master_field")
    params = {"cedant_code": cedant_code, "dataset_type": dataset_type, "version": mapping_version}
    version_scope = (
        "m.cedant_code = :cedant_code AND m.mapping_version = :version "
        "AND m.field_id = f.field_id AND UPPER(BTRIM(f.dataset_type)) = :dataset_type AND m.is_active = TRUE"
    )
    current_token = db.execute(
        text(f"SELECT MAX(m.mapping_id) FROM {mapping_table} m JOIN {fields_table} f ON {version_scope}"),
        params,
    ).scalar()
    if current_token is None:
        raise HTTPException(status_code=404, detail="Versi mapping sudah tidak tersedia. Muat ulang halaman.")
    if int(current_token) != version_token:
        raise HTTPException(status_code=409, detail="Versi mapping sudah berubah. Muat ulang halaman.")
    archived = db.execute(
        text(f"UPDATE {mapping_table} m SET is_active = FALSE FROM {fields_table} f WHERE {version_scope}"),
        params,
    ).rowcount
    return archived


@router.delete("/mappings/{mapping_version}", summary="Arsipkan versi mapping tanpa mengubah riwayat upload")
def delete_mapping_version(
    mapping_version: int,
    cedant_code: str = Query(..., min_length=1),
    dataset_type: str = Query(...),
    version_token: int = Query(..., gt=0),
    db: Session = Depends(get_db),
    session_id: str = Depends(get_session_id),
):
    dataset_type = dataset_type.strip().upper()
    cedant_code = cedant_code.strip()
    if dataset_type not in {"OS CEDANT", "INFOPACK"} or not cedant_code or mapping_version < 1:
        raise HTTPException(status_code=422, detail="Identitas versi mapping tidak valid.")

    try:
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
            {"lock_key": f"claim-on-duty:mapping:{cedant_code}:{dataset_type}"},
        )
        archived = _archive_active_mapping_version(
            db, cedant_code, dataset_type, mapping_version, version_token
        )
        db.commit()
        return {"archived_fields": archived}
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.exception("Failed deleting mapping version")
        raise HTTPException(status_code=500, detail="Gagal menghapus versi mapping.") from exc


@router.post("/inspect", summary="Scan sheet dan seluruh header kolom dari file Excel sebelum disimpan")
async def inspect_master_excel(
    tipe_data:   Optional[str] = Form("OS Cedant"),
    cedant:      Optional[str] = Form(None),
    cedant_code: Optional[str] = Form(None),
    excel_password: Optional[str] = Form(None),
    sheet_names: Optional[list[str]] = Form(None),
    list_only: bool = Form(False),
    header_start_row: Optional[int] = Form(None),
    header_end_row: Optional[int] = Form(None),
    data_start_rows: Optional[list[int]] = Form(None),
    data_end_rows: Optional[list[int]] = Form(None),
    file:        UploadFile    = File(...),
    db:          Session       = Depends(get_db),
    session_id:  str           = Depends(get_session_id),
):
    """Memindai workbook untuk menampilkan sheet, header, contoh nilai, dan saran mapping."""
    if not file.filename.lower().endswith((".xlsx", ".xls", ".xlsm", ".xlsb")):
        raise HTTPException(status_code=400, detail="File harus berformat .xlsx, .xls, .xlsm, atau .xlsb")

    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File melebihi batas 50 MB")

    try:
        scan_options = {
            "infopack_headers": _dataset_type(tipe_data or "OS Cedant") == "INFOPACK" or header_start_row is not None,
            "sheet_names": sheet_names, "list_only": list_only,
            "header_start_row": header_start_row, "header_end_row": header_end_row,
            "data_ranges": _data_ranges_from_form(data_start_rows, data_end_rows),
        }
        info = inspect_excel_workbook(
            file_bytes, password=excel_password, **scan_options
        )
    except ExcelPasswordRequiredError as e:
        raise HTTPException(
            status_code=422,
            detail={"code": "EXCEL_PASSWORD_REQUIRED", "message": str(e)},
        )
    except ExcelPasswordInvalidError as e:
        raise HTTPException(
            status_code=422,
            detail={"code": "EXCEL_PASSWORD_INVALID", "message": str(e)},
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.exception("Failed to inspect Excel workbook")
        raise HTTPException(status_code=500, detail=f"Gagal memindai struktur file Excel: {e}")

    if info.get("list_only"):
        return {"status": "success", "file_name": file.filename, **info}

    target_table = _target_table(tipe_data or "OS Cedant")
    is_infopack = target_table == INFOPACK_TABLE
    dataset_type = _dataset_type(tipe_data or "OS Cedant")
    catalog = _load_field_catalog(db, dataset_type) if is_infopack else []
    if is_infopack and not catalog:
        raise HTTPException(
            status_code=500,
            detail="master_field tidak memiliki field untuk dataset INFOPACK.",
        )
    resolved_cedant = (cedant_code or "").strip()
    if not resolved_cedant and cedant:
        resolved_cedant = _resolve_cedant_code(db, cedant) or ""
    detected_cedant_name = (cedant or "").strip()

    # Jika cedant belum dipilih, coba deteksi dari header sheet default atau nama file
    default_sheet = info.get("default_sheet") or ""
    default_cols = info.get("sheet_columns", {}).get(default_sheet, [])
    if not resolved_cedant and default_cols:
        dummy_rows = [{"pk": "", "data": {c: "1" for c in default_cols}}]
        det_code, det_name = _detect_cedant_from_mapping(db, dummy_rows, default_sheet)
        if det_code:
            resolved_cedant = det_code
            detected_cedant_name = det_name or detected_cedant_name

    auto_mappings: dict[str, dict] = {}
    mapping_rule_fields_by_sheet: dict[str, list[str]] = {}
    for sh, cols in (info.get("sheet_columns") or {}).items():
        if is_infopack:
            _, db_col_map, mapping_rule_fields = (
                _suggest_existing_mapping(
                    db,
                    resolved_cedant,
                    dataset_type,
                    sh,
                    cols,
                    catalog,
                    file.filename,
                )
                if resolved_cedant
                else (None, {}, set())
            )
            mapping_rule_fields_by_sheet[sh] = sorted(mapping_rule_fields)
            auto_mappings[sh] = _infopack_rule_mapping(
                cols,
                catalog,
                db_col_map,
                info.get("sheet_samples", {}).get(sh),
            )
        else:
            db_col_map = (
                _load_column_mapping(
                    db,
                    resolved_cedant,
                    sh,
                    False,
                )
                if resolved_cedant
                else {}
            )
            auto_mappings[sh] = _auto_match_headers_for_sheet(
                cols,
                False,
                db_col_map,
            )

    return {
        "status": "success",
        "file_name": file.filename,
        "detected_file_tag": _detect_file_name(file.filename),
        "cedant_code": resolved_cedant or None,
        "cedant_name": detected_cedant_name or None,
        "tipe_data": "Infopack" if is_infopack else "OS Cedant",
        "available_sheets": info["available_sheets"],
        "scanned_sheets": info.get("scanned_sheets", info["available_sheets"]),
        "list_only": False,
        "default_sheet": info["default_sheet"],
        "sheet_columns": info["sheet_columns"],
        "sheet_samples": info["sheet_samples"],
        "sheet_row_counts": info["sheet_row_counts"],
        "sheet_previews": info.get("sheet_previews", {}),
        "auto_mappings": auto_mappings,
        "mapping_rule_fields_by_sheet": mapping_rule_fields_by_sheet,
        "target_schema": _target_schema_for_catalog(dataset_type, catalog),
    }


def _data_ranges_from_form(starts, ends):
    if starts is None and ends is None:
        return None
    if not starts or len(starts) != len(ends or []):
        raise HTTPException(status_code=422, detail="Rentang baris isi tidak lengkap.")
    return list(zip(starts, ends))


def _save_data_ranges(db, table_id, ranges):
    db.execute(text(f"DELETE FROM {WEBOS_SCHEMA}.webos_upload_data_range WHERE table_id = :id"), {'id': table_id})
    if ranges:
        db.execute(text(f"INSERT INTO {WEBOS_SCHEMA}.webos_upload_data_range (table_id, range_no, start_row, end_row) VALUES (:id, :n, :a, :b)"),
                   [{'id': table_id, 'n': n+1, 'a': a, 'b': b} for n,(a,b) in enumerate(ranges)])


def _ensure_infopack_header_schema(db: Session) -> None:
    db.execute(text(f"CREATE TABLE IF NOT EXISTS {WEBOS_SCHEMA}.webos_upload_data_range (table_id BIGINT NOT NULL REFERENCES {webos_table('upload_table')}(table_id) ON DELETE CASCADE, range_no INTEGER NOT NULL, start_row INTEGER NOT NULL CHECK(start_row >= 1), end_row INTEGER NOT NULL CHECK(end_row >= start_row), PRIMARY KEY(table_id, range_no))"))
    existing = {row[0] for row in db.execute(text(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = :schema AND table_name = :table"
    ), {"schema": WEBOS_SCHEMA, "table": WEBOS_TABLES['upload_table']}).all()}
    definitions = {"header_start_row": "INTEGER", "header_end_row": "INTEGER", "header_review_required": "BOOLEAN DEFAULT FALSE"}
    missing = [f"ADD COLUMN IF NOT EXISTS {name} {definition}" for name, definition in definitions.items() if name not in existing]
    if missing:
        db.execute(text(f"ALTER TABLE {webos_table('upload_table')} " + ", ".join(missing)))


def _infopack_source_root() -> Path:
    return Path(__file__).resolve().parents[2] / "uploads" / "infopack_sources"


def _store_infopack_source(content: bytes, batch_id: int) -> str:
    root = _infopack_source_root()
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{int(batch_id)}_{hashlib.sha256(content).hexdigest()[:16]}.bin"
    path.write_bytes(content)
    return str(path)


def _load_infopack_source(context: dict) -> Optional[bytes]:
    stored = context.get("storage_path")
    if not stored:
        return None
    path = Path(stored).resolve()
    if not path.is_relative_to(_infopack_source_root().resolve()) or not path.is_file():
        return None
    return path.read_bytes()


@router.get("/tables/{table_id}/header-preview", summary="Preview header asli InfoPack untuk tinjau")
def get_infopack_header_preview(table_id: int, db: Session = Depends(get_db), session_id: str = Depends(get_session_id)):
    context = _upload_table_context(db, table_id, session_id)
    if context['dataset_type'].upper() not in {'INFOPACK', 'OS CEDANT'}:
        raise HTTPException(status_code=400, detail="Preview ini khusus INFOPACK.")
    source = _load_infopack_source(context)
    if source is None:
        return {"available": False, "requires_source_file": True, "message": "File sumber upload lama belum tersimpan. Unggah ulang file Excel yang sama untuk meninjau header."}
    try:
        parsed = read_infopack_sheet(source, context['sheet_name'], header_start_row=context.get('header_start_row'), header_end_row=context.get('header_end_row'), data_ranges=context.get('data_ranges'))
        preview = parsed['header_preview']
        preview['needs_review'] = bool(context.get('header_review_required'))
        return preview
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/tables/{table_id}/header-preview", summary="Baca ulang satu sheet InfoPack dengan batas header pilihan user")
async def reparse_infopack_header(
    table_id: int, header_start_row: Optional[int] = Form(None), header_end_row: Optional[int] = Form(None),
    data_start_rows: Optional[list[int]] = Form(None), data_end_rows: Optional[list[int]] = Form(None),
    preview_only: bool = Form(False),
    file: Optional[UploadFile] = File(None), excel_password: Optional[str] = Form(None),
    db: Session = Depends(get_db), session_id: str = Depends(get_session_id),
):
    context = _upload_table_context(db, table_id, session_id, for_update=True)
    if context['dataset_type'].upper() not in {'INFOPACK', 'OS CEDANT'}:
        raise HTTPException(status_code=400, detail="Pembacaan ulang ini khusus INFOPACK.")
    if context['table_status'] in {'ready', 'skipped'}:
        raise HTTPException(status_code=409, detail="Sheet sudah diproses; gunakan upload baru untuk mengganti data.")
    source = _load_infopack_source(context)
    if file is not None:
        uploaded = await file.read()
        if len(uploaded) > MAX_FILE_SIZE:
            raise HTTPException(status_code=413, detail="File melebihi batas 50 MB.")
        if not context.get('file_hash') or hashlib.sha256(uploaded).hexdigest() != context['file_hash']:
            raise HTTPException(status_code=422, detail="Gunakan file Excel asli yang sama dengan upload ini.")
        try:
            source = read_excel_with_password(uploaded, password=excel_password).getvalue() if is_excel_encrypted(uploaded) else uploaded
        except (ExcelPasswordRequiredError, ExcelPasswordInvalidError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if source is None:
        raise HTTPException(status_code=422, detail="Unggah file sumber yang sama terlebih dahulu.")
    if not preview_only and (header_start_row is None or header_end_row is None):
        raise HTTPException(status_code=422, detail="Tentukan baris awal dan akhir header.")
    try:
        parsed = read_infopack_sheet(source, context['sheet_name'], header_start_row=None if preview_only else header_start_row, header_end_row=None if preview_only else header_end_row, data_ranges=None if preview_only else _data_ranges_from_form(data_start_rows, data_end_rows))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if preview_only:
        return {"header_preview": parsed['header_preview']}
    try:
        # Detach/promote shared header ownership before replacing this sheet only.
        detach_header_archive(db, table_id)
        db.execute(text(f"DELETE FROM {webos_table('raw_rows')} WHERE table_id = :table_id"), {'table_id': table_id})
        db.execute(text(f"DELETE FROM {webos_table('header_library')} WHERE table_id = :table_id"), {'table_id': table_id})
        header_rows = _header_library_insert_rows(db, context['cedant_code'], context['dataset_type'], parsed['columns'])
        archive_headers(db, table_id, context['cedant_code'], context['dataset_type'], header_rows)
        _insert_raw_cell_rows(db, table_id, context['cedant_code'], parsed['columns'], parsed['rows'])
        db.execute(text(f"UPDATE {webos_table('upload_table')} SET header_start_row = :first, header_end_row = :last, header_review_required = FALSE, mapping_version = NULL, status = 'needs_review', error_message = NULL WHERE table_id = :table_id"),
            {'first': header_start_row, 'last': header_end_row, 'table_id': table_id})
        _save_data_ranges(db, table_id, parsed.get('data_ranges', []))
        source_path = _store_infopack_source(source, context['batch_id'])
        db.execute(text(f"UPDATE {webos_table('upload_batch')} SET storage_path = :path, status = 'needs_review' WHERE batch_id = :batch_id"), {'path': source_path, 'batch_id': context['batch_id']})
        result = get_upload_table_mapping(table_id, db, session_id)
        result['header_preview'] = parsed['header_preview']
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.post("/prepare", summary="Simpan batch, semua sheet, header, dan raw rows untuk konfirmasi mapping")
async def prepare_master_upload(
    bulan: str = Form(...),
    tahun: str = Form(...),
    tipe_data: str = Form(...),
    treaty_type: Optional[str] = Form(None),
    cedant: Optional[str] = Form(None),
    cedant_code: Optional[str] = Form(None),
    sheet_name: Optional[str] = Form(None),
    sheet_names: Optional[list[str]] = Form(None),
    header_sheet_names: Optional[list[str]] = Form(None),
    header_start_rows: Optional[list[int]] = Form(None),
    header_end_rows: Optional[list[int]] = Form(None),
    data_range_sheet_names: Optional[list[str]] = Form(None),
    data_start_rows: Optional[list[int]] = Form(None),
    data_end_rows: Optional[list[int]] = Form(None),
    skip_sheet_name: Optional[str] = Form(None),
    defer_confirmation: bool = Form(False),
    excel_password: Optional[str] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    session_id: str = Depends(get_session_id),
):
    """Menyiapkan batch upload semua sheet, menyimpan header dan raw row, lalu menyarankan mapping."""
    if not file.filename.lower().endswith((".xlsx", ".xls", ".xlsm", ".xlsb")):
        raise HTTPException(status_code=400, detail="File harus berformat .xlsx, .xls, .xlsm, atau .xlsb")
    try:
        month = int(bulan)
        year = int(tahun)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Bulan dan tahun harus berupa angka.") from exc
    if (
        not 1 <= month <= 12
        or len(str(tahun).strip()) != 4
        or not 1900 <= year <= 9999
    ):
        raise HTTPException(
            status_code=422,
            detail="Bulan harus 1-12 dan tahun harus antara 1900-9999.",
        )

    raw_bytes = await file.read()
    if len(raw_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File melebihi batas 50 MB")
    file_name = _detect_file_name(file.filename)
    if len(file_name) > 255:
        raise HTTPException(status_code=422, detail="Nama file melebihi batas 255 karakter.")
    if not (cedant_code or cedant):
        raise HTTPException(status_code=422, detail="Cedant wajib dipilih.")

    resolved_cedant = (cedant_code or "").strip()
    if not resolved_cedant:
        resolved_cedant = _resolve_cedant_code(db, cedant or "") or ""
    if not resolved_cedant:
        raise HTTPException(status_code=422, detail="Cedant tidak ditemukan pada master cedant.")
    if len(resolved_cedant) > 10:
        raise HTTPException(status_code=422, detail="Kode cedant melebihi batas 10 karakter.")

    dataset_type = _dataset_type(tipe_data)
    resolved_treaty_type = _normalize_treaty_type(treaty_type) if dataset_type == "INFOPACK" else None
    if dataset_type == "INFOPACK" and not resolved_treaty_type:
        raise HTTPException(status_code=422, detail="Pilih tipe INFOPACK: PROPORTIONAL atau NON-PROPORTIONAL.")
    display_type = "Infopack" if dataset_type == "INFOPACK" else "OS Cedant"
    cedant_record = db.execute(
        text(
            f"SELECT cedant_name FROM {webos_table('oscedant_code')} "
            "WHERE cedant_code = :cedant_code"
        ),
        {"cedant_code": resolved_cedant},
    ).first()
    if not cedant_record:
        raise HTTPException(
            status_code=422,
            detail=f"Kode cedant '{resolved_cedant}' tidak terdaftar pada master cedant.",
        )
    cedant_name = (cedant or cedant_record[0] or resolved_cedant).strip()
    has_upload_jobs = _optional_table_exists(db, "osc_upload_jobs", schema="public")
    has_scanned_schemas = (
        dataset_type != "INFOPACK"
        and _legacy_master_table_usable(db, "master_scanned_schemas")
    )
    job = None
    if has_upload_jobs:
        job = UploadJob(
            session_id=session_id,
            bulan=f"{month:02d}",
            tahun=str(year),
            tipe_data=display_type,
            primary_key_col="",
            file_name=file_name,
            cedant=cedant_name,
            status="processing",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
    workflow_metadata = {"__job_id": job.id} if job is not None else {}

    batch_id = None
    try:
        source_bytes = raw_bytes
        if is_excel_encrypted(raw_bytes):
            try:
                source_bytes = read_excel_with_password(
                    raw_bytes, password=excel_password
                ).getvalue()
            except ExcelPasswordRequiredError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "EXCEL_PASSWORD_REQUIRED", "message": str(exc)},
                ) from exc
            except ExcelPasswordInvalidError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"code": "EXCEL_PASSWORD_INVALID", "message": str(exc)},
                ) from exc
        available_sheets = get_sheet_names(source_bytes)
        if sheet_names is not None:
            try:
                selected_sheets = select_workbook_sheets(available_sheets, sheet_names)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif sheet_name:
            if sheet_name not in available_sheets:
                raise HTTPException(
                    status_code=422,
                    detail=f"Sheet '{sheet_name}' tidak ditemukan pada workbook.",
                )
            selected_sheets = [sheet_name]
        else:
            selected_sheets = available_sheets
        if skip_sheet_name and skip_sheet_name not in available_sheets:
            raise HTTPException(
                status_code=422,
                detail=f"Sheet '{skip_sheet_name}' tidak ditemukan pada workbook.",
            )
        if not selected_sheets:
            raise HTTPException(status_code=422, detail="Workbook tidak memiliki sheet.")

        catalog = _load_field_catalog(db, dataset_type)
        if not catalog:
            raise HTTPException(
                status_code=500,
                detail=f"master_field tidak memiliki field untuk dataset {dataset_type}.",
            )
        if dataset_type == "OS CEDANT":
            _validate_required_mapping_catalog(dataset_type, catalog)
        workbook_sheets = []
        total_rows = 0
        header_ranges = {}
        if dataset_type in {"INFOPACK", "OS CEDANT"}:
            _ensure_infopack_header_schema(db)
            if header_sheet_names or header_start_rows or header_end_rows:
                if not header_sheet_names or len(header_sheet_names) != len(header_start_rows or []) or len(header_sheet_names) != len(header_end_rows or []):
                    raise HTTPException(status_code=422, detail="Rentang header per sheet tidak lengkap.")
                for name, first, last in zip(header_sheet_names, header_start_rows, header_end_rows):
                    if name not in selected_sheets or not 1 <= first <= last <= 200:
                        raise HTTPException(status_code=422, detail="Sheet atau rentang header tidak valid.")
                    header_ranges[name] = {"header_start_row": first, "header_end_row": last}
        if data_range_sheet_names or data_start_rows or data_end_rows:
            ranges = _data_ranges_from_form(data_start_rows, data_end_rows)
            if len(data_range_sheet_names or []) != len(ranges):
                raise HTTPException(status_code=422, detail="Sheet untuk rentang isi tidak lengkap.")
            for name, pair in zip(data_range_sheet_names, ranges):
                if name not in header_ranges:
                    raise HTTPException(status_code=422, detail="Terapkan batas header pada sheet sebelum batas isi.")
                header_ranges[name].setdefault('data_ranges', []).append(pair)
        _ensure_upload_treaty_type(db)
        batch_id = db.execute(
            text(
                f"INSERT INTO {webos_table('upload_batch')} "
                "(cedant_code, dataset_type, file_name, reporting_month, reporting_year, "
                "file_hash, uploaded_by, treaty_type, status) "
                "VALUES (:cedant_code, :dataset_type, :file_name, :month, :year, "
                ":file_hash, :uploaded_by, :treaty_type, 'needs_review') RETURNING batch_id"
            ),
            {
                "cedant_code": resolved_cedant,
                "dataset_type": dataset_type,
                "file_name": file_name,
                "month": month,
                "year": year,
                "file_hash": hashlib.sha256(raw_bytes).hexdigest(),
                "treaty_type": resolved_treaty_type,
                "uploaded_by": session_id,
            },
        ).scalar_one()
        if dataset_type in {"INFOPACK", "OS CEDANT"}:
            source_path = _store_infopack_source(source_bytes, batch_id)
            db.execute(text(f"UPDATE {webos_table('upload_batch')} SET storage_path = :path WHERE batch_id = :batch_id"), {"path": source_path, "batch_id": batch_id})
        _classify_identical_infopack_batches(
            db, cedant_code=resolved_cedant, month=month, year=year,
            file_hash=hashlib.sha256(raw_bytes).hexdigest(),
            treaty_type=resolved_treaty_type,
        )
        db.commit()
        effective_job_id = job.id if job is not None else batch_id
        workflow_metadata.setdefault("__job_id", effective_job_id)

        header_sequence_synchronized = False
        for selected_sheet, parsed in iter_ingest_excel_raw_sheets(
            source_bytes,
            selected_sheets,
            **({"infopack_headers": dataset_type == "INFOPACK", "header_ranges": header_ranges}),
        ):
            sheet_index = available_sheets.index(selected_sheet) + 1
            headers = parsed["columns"]
            sheet_workflow_metadata = dict(workflow_metadata)
            if dataset_type == "INFOPACK":
                sheet_cob = (parsed.get("sheet_metadata") or {}).get("cob")
                if sheet_cob:
                    sheet_workflow_metadata["__cob"] = sheet_cob
            if not headers:
                table_id = db.execute(
                    text(
                        f"INSERT INTO {webos_table('upload_table')} "
                        "(batch_id, sheet_name, sheet_index, mapping_version, status) "
                        "VALUES (:batch_id, :sheet_name, :sheet_index, NULL, 'skipped') "
                        "RETURNING table_id"
                    ),
                    {
                        "batch_id": batch_id,
                        "sheet_name": selected_sheet,
                        "sheet_index": sheet_index,
                    },
                ).scalar_one()
                _, missing = _workflow_mapping_status(
                    {},
                    dataset_type,
                    required_mapping_fields=set(),
                )
                workbook_sheets.append(
                    {
                        "table_id": table_id,
                        "sheet_name": selected_sheet,
                        "sheet_index": sheet_index,
                        "total_rows": 0,
                        "headers": [],
                        "suggested_mapping": {},
                        "suggested_version": None,
                        "mapping_complete": False,
                        "missing_fields": list(missing),
                        "status": "skipped",
                    }
                )
                continue
            if not header_sequence_synchronized:
                _synchronize_header_library_identity(db)
                header_sequence_synchronized = True
            existing_version, existing_map, mapping_rule_fields = _suggest_existing_mapping(
                db,
                resolved_cedant,
                dataset_type,
                selected_sheet,
                headers,
                catalog,
                file_name,
            )
            if dataset_type == "INFOPACK":
                auto_map = _infopack_rule_mapping(
                    headers,
                    catalog,
                    existing_map,
                    parsed["rows"],
                )
            else:
                auto_map = _auto_mapping_for_catalog(
                    headers,
                    dataset_type,
                    catalog,
                    existing_map,
                    mapping_rule_fields,
                )
            proposed_mapping = {**auto_map, **existing_map}
            if dataset_type == "INFOPACK":
                headerless_loss_ref = _infer_headerless_loss_ref(
                    headers,
                    [row["data"] for row in parsed["rows"]],
                )
                if headerless_loss_ref:
                    proposed_mapping["loss_ref"] = headerless_loss_ref
            sheet_status = (
                "skipped"
                if selected_sheet == skip_sheet_name
                or not parsed["total_rows"]
                else "needs_review"
            )
            table_id = db.execute(
                text(
                    f"INSERT INTO {webos_table('upload_table')} "
                    "(batch_id, sheet_name, sheet_index, mapping_version, status) "
                    "VALUES (:batch_id, :sheet_name, :sheet_index, NULL, :status) "
                    "RETURNING table_id"
                ),
                {
                    "batch_id": batch_id,
                    "sheet_name": selected_sheet,
                    "sheet_index": sheet_index,
                    "status": sheet_status,
                },
            ).scalar_one()
            header_rows = _header_library_insert_rows(db, resolved_cedant, dataset_type, headers)
            archive_headers(db, table_id, resolved_cedant, dataset_type, header_rows)
            sample = parsed["rows"][0]["data"] if parsed["rows"] else {}
            header_review_required = False
            if dataset_type == "INFOPACK" or selected_sheet in header_ranges:
                _save_data_ranges(db, table_id, parsed.get("data_ranges", []))
                header_review_required = bool((parsed.get("header_preview") or {}).get("needs_review"))
                db.execute(text(
                    f"UPDATE {webos_table('upload_table')} SET header_start_row = :first, header_end_row = :last, header_review_required = :review WHERE table_id = :table_id"
                ), {"first": parsed.get("header_start_row"), "last": parsed.get("header_end_row"), "review": header_review_required, "table_id": table_id})
            mapped_headers = set(proposed_mapping.values())
            if has_scanned_schemas:
                # Simpan metadata header, mapping, dan contoh baris untuk sheet ini.
                db.add(
                    ScannedSchema(
                        job_id=effective_job_id,
                        session_id=session_id,
                        cedant_code=resolved_cedant,
                        cedant_name=cedant_name,
                        tipe_data=display_type,
                        bulan=f"{month:02d}",
                        tahun=str(year),
                        file_name=file_name,
                        sheet_name=selected_sheet,
                        scanned_headers=json.dumps(headers, ensure_ascii=False),
                        column_mapping=json.dumps(proposed_mapping, ensure_ascii=False),
                        unmapped_headers=json.dumps(
                            [header for header in headers if header not in mapped_headers],
                            ensure_ascii=False,
                        ),
                        sample_row=json.dumps(sample, ensure_ascii=False),
                        total_columns=len(headers),
                        total_rows=parsed["total_rows"],
                    )
                )
            _insert_raw_cell_rows(
                db,
                table_id,
                resolved_cedant,
                headers,
                parsed["rows"],
            )
            total_rows += parsed["total_rows"]
            complete, missing = _workflow_mapping_status(
                proposed_mapping,
                dataset_type,
                sheet_workflow_metadata,
                mapping_rule_fields,
            )
            if dataset_type == "INFOPACK" and mapping_rule_fields:
                missing_rule_fields = _missing_infopack_mapping_rule_fields(
                    proposed_mapping,
                    mapping_rule_fields,
                )
                if missing_rule_fields:
                    complete = False
                    missing = sorted(set(missing) | missing_rule_fields)
            if dataset_type == "INFOPACK" and not any(
                proposed_mapping.get(field)
                for field in ("loss_ref", "class_code", "dol")
            ):
                complete = False
            if header_review_required:
                complete = False
            workbook_sheets.append(
                {
                    "table_id": table_id,
                    "sheet_name": selected_sheet,
                    "sheet_index": sheet_index,
                    "total_rows": parsed["total_rows"],
                    "headers": headers,
                    "suggested_mapping": proposed_mapping,
                    "suggested_version": existing_version,
                    "workflow_metadata": {
                        key: value
                        for key, value in sheet_workflow_metadata.items()
                        if key == "__cob"
                    },
                    "mapping_complete": complete,
                    "header_review_required": header_review_required,
                    "missing_fields": list(missing),
                    "status": sheet_status,
                }
            )

        if not workbook_sheets:
            raise HTTPException(
                status_code=422,
                detail="Tidak ada sheet dengan header yang bisa diproses.",
            )
        if job is not None:
            job.total_rows = total_rows
            job.status = "processing"
            job.rows_appended = job.rows_appended or 0
            job.rows_skipped = job.rows_skipped or 0
        db.commit()

        # An explicit InfoPack selection must pass the per-sheet review UI first.
        if sheet_names is None and not defer_confirmation:
            _auto_confirm_mapped_sheets(db, session_id, workbook_sheets)

        pending_tables = db.execute(
            text(
                f"SELECT COUNT(*) FROM {webos_table('upload_table')} "
                "WHERE batch_id = :batch_id AND status NOT IN ('ready', 'skipped')"
            ),
            {"batch_id": batch_id},
        ).scalar_one()
        batch_status = "needs_review" if pending_tables else "ready"
        db.execute(
            text(
                f"UPDATE {webos_table('upload_batch')} SET status = :status "
                "WHERE batch_id = :batch_id"
            ),
            {"status": batch_status, "batch_id": batch_id},
        )
        if job is not None:
            job.status = "processing" if pending_tables else "done"
        db.commit()
        return {
            "job_id": effective_job_id,
            "batch_id": batch_id,
            "cedant_code": resolved_cedant,
            "dataset_type": dataset_type,
            "file_name": file_name,
            "reporting_month": month,
            "reporting_year": year,
            "treaty_type": resolved_treaty_type,
            "status": batch_status,
            "sheets": workbook_sheets,
        }
    except HTTPException as exc:
        db.rollback()
        if batch_id is not None:
            db.execute(
                text(
                    f"UPDATE {webos_table('upload_batch')} SET status = 'error', "
                    "error_message = :error WHERE batch_id = :batch_id"
                ),
                {"error": str(exc.detail), "batch_id": batch_id},
            )
        if job is not None:
            failed_job = db.get(UploadJob, job.id)
            if failed_job:
                failed_job.status = "error"
                failed_job.error_message = str(exc.detail)
                db.commit()
            elif batch_id is not None:
                db.commit()
        elif batch_id is not None:
            db.commit()
        raise
    except Exception as exc:
        logger.exception("Failed preparing upload batch")
        db.rollback()
        if batch_id is not None:
            db.execute(
                text(
                    f"UPDATE {webos_table('upload_batch')} SET status = 'error', "
                    "error_message = :error WHERE batch_id = :batch_id"
                ),
                {"error": str(exc), "batch_id": batch_id},
            )
        if job is not None:
            failed_job = db.get(UploadJob, job.id)
            if failed_job:
                failed_job.status = "error"
                failed_job.error_message = str(exc)
                db.commit()
            elif batch_id is not None:
                db.commit()
        elif batch_id is not None:
            db.commit()
        raise HTTPException(
            status_code=500,
            detail=_safe_user_error_message(exc, "Gagal menyiapkan batch upload"),
        ) from exc


@router.get("/tables/{table_id}/mapping", summary="Ambil katalog field, kandidat header, contoh nilai, dan mapping sheet")
def get_upload_table_mapping(
    table_id: int,
    db: Session = Depends(get_db),
    session_id: str = Depends(get_session_id),
):
    """Mengambil katalog field, kandidat header, contoh nilai, dan mapping untuk review sheet."""
    context = _upload_table_context(db, table_id, session_id)
    headers = _table_headers(db, table_id)
    dataset_type = context["dataset_type"].upper()
    catalog = _load_field_catalog(db, dataset_type)
    raw_rows = _read_workflow_raw_rows(
        db,
        session_id=session_id,
        cedant_code=context["cedant_code"],
        file_name=context["file_name"],
        sheet_name=context["sheet_name"],
        month=int(context["reporting_month"]),
        year=int(context["reporting_year"]),
        table_id=table_id,
    )
    samples = [data for data, _ in raw_rows[:5]]
    if context["table_status"] == "ready":
        current_version, existing_map = _load_confirmed_upload_mapping(
            db,
            context["cedant_code"],
            dataset_type,
            context["sheet_name"],
            table_id=table_id,
        )
    else:
        current_version, existing_map, _ = _suggest_existing_mapping(
            db,
            context["cedant_code"],
            dataset_type,
            context["sheet_name"],
            headers,
            catalog,
            context["file_name"] if dataset_type == "INFOPACK" else None,
        )
    field_details = []
    for field in catalog:
        field_name = field["field_name"]
        if dataset_type == "INFOPACK" and field_name == "cob":
            continue
        field_details.append({
            **field,
            "required": field_name in _workflow_required_fields(dataset_type),
            "required_any_group": None,
            "candidate_headers": [
                {
                    "header": header,
                    "column_index": column_index,
                    "sample_values": [
                        str(sample[header]).strip()
                        for sample in samples
                        if sample.get(header) not in (None, "")
                    ],
                }
                for column_index, header in enumerate(headers, start=1)
            ] if field.get("default_source") == "column" else [],
        })
    if dataset_type == "INFOPACK":
        auto_mapping = _infopack_rule_mapping(
            headers,
            catalog,
            existing_map,
            [{"data": data} for data in samples],
        )
    else:
        auto_mapping = _auto_mapping_for_catalog(
            headers,
            dataset_type,
            catalog,
            existing_map,
        )
    suggested_mapping = {**auto_mapping, **existing_map}
    return {
        "table_id": table_id,
        "batch_id": context["batch_id"],
        "header_review_required": bool(context.get("header_review_required")),
        "cedant_code": context["cedant_code"],
        "dataset_type": dataset_type,
        "file_name": context["file_name"],
        "sheet_name": context["sheet_name"],
        "sheet_index": context["sheet_index"],
        "status": context["table_status"],
        "mapping_version": context["mapping_version"],
        "suggested_version": current_version,
        "suggested_mapping": suggested_mapping,
        "field_catalog": field_details,
        "headers": headers,
        "sample_rows": [
            {
                "excel_row": metadata.get("excel_row"),
                "values": data,
            }
            for data, metadata in raw_rows[:5]
        ],
        "total_rows": len(raw_rows),
    }


def _validated_upload_class_code(db, value):
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(status_code=422, detail="Pilih Class Code internal yang valid.")
    code = db.execute(text(f"SELECT BTRIM(class_code) FROM {webos_table('master_class_code')} WHERE UPPER(BTRIM(class_code))=UPPER(:code)"), {'code':value.strip()}).scalar()
    if not code:
        raise HTTPException(status_code=422, detail="Class Code tidak ditemukan pada master kode kelas.")
    return code


@router.post("/tables/{table_id}/confirm", summary="Konfirmasi mapping, versioning, validasi, dan simpan hasil Master")
def confirm_upload_table_mapping(
    table_id: int,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
    session_id: str = Depends(get_session_id),
):
    """Memvalidasi mapping pilihan, menormalkan baris, menyimpan hasil, dan memperbarui status batch."""
    try:
        context = _upload_table_context(db, table_id, session_id, for_update=True)
        if context.get("header_review_required"):
            raise HTTPException(status_code=422, detail="Periksa dan terapkan batas header sheet ini sebelum menyimpan mapping.")
        if context["table_status"] in {"ready", "skipped"}:
            raise HTTPException(
                status_code=409,
                detail="Sheet ini sudah selesai diproses atau ditandai tidak dipakai.",
            )
        workflow_metadata = {}
        fixed_currency = payload.get("currency_constant")
        if fixed_currency is not None:
            fixed_currency = validate_upload_currency(fixed_currency)
            workflow_metadata['__currency'] = fixed_currency
        fixed_class = payload.get("class_code_constant")
        if fixed_class is not None:
            fixed_class = _validated_upload_class_code(db, fixed_class)
            workflow_metadata['__cob'] = fixed_class
        if not fixed_class and payload.get("cob"):
            workflow_metadata["__cob"] = str(payload["cob"])
        catalog = _load_field_catalog(db, context["dataset_type"].upper())
        headers = _table_headers(db, table_id)
        raw_rows = _read_workflow_raw_rows(
            db,
            session_id=session_id,
            cedant_code=context["cedant_code"],
            file_name=context["file_name"],
            sheet_name=context["sheet_name"],
            month=int(context["reporting_month"]),
            year=int(context["reporting_year"]),
            table_id=table_id,
        )
        _, rule_mapping, rule_fields = _suggest_existing_mapping(
            db,
            context["cedant_code"],
            context["dataset_type"].upper(),
            context["sheet_name"],
            headers,
            catalog,
            context["file_name"],
        )
        if context["dataset_type"].upper() == "INFOPACK":
            default_mapping = _infopack_rule_mapping(
                headers,
                catalog,
                rule_mapping,
                [{"data": data} for data, _ in raw_rows[:5]],
            )
        else:
            default_mapping = _auto_mapping_for_catalog(
                headers,
                context["dataset_type"].upper(),
                catalog,
                rule_mapping,
                rule_fields,
            )
        suggested_mapping = {**default_mapping, **rule_mapping}
        requested = payload.get("mapping", suggested_mapping)
        if fixed_class and isinstance(requested, dict):
            requested = {k:v for k,v in requested.items() if k not in {'class_code','cob'}}
        if fixed_currency and isinstance(requested, dict):
            requested = {k:v for k,v in requested.items() if k != 'currency'}
        mapping = _normalize_requested_mapping(
            requested,
            headers,
            catalog,
            context["dataset_type"].upper(),
        )
        if context["dataset_type"].upper() == "INFOPACK":
            mapping_rule_mismatches = _validate_infopack_mapping_rules(
                mapping,
                rule_mapping,
                rule_fields,
            )
            if mapping_rule_mismatches:
                logger.info(
                    "Creating a shared Infopack mapping version for "
                    "cedant=%s file=%s sheet=%s fields=%s",
                    context["cedant_code"],
                    context["file_name"],
                    context["sheet_name"],
                    ", ".join(sorted(mapping_rule_mismatches)),
                )
        complete, missing = _workflow_mapping_status(
            mapping,
            context["dataset_type"].upper(),
            workflow_metadata,
            rule_fields if context["dataset_type"].upper() == "INFOPACK" else None,
        )
        if not complete:
            labels = {
                "loss_ref": "Loss Ref / Doc No",
                "outstanding": "Outstanding",
                "dol": "DOL",
                "class_code": "COB",
                "gross": "Gross",
            }
            raise HTTPException(
                status_code=422,
                detail="Field wajib belum dipetakan: "
                + ", ".join(labels.get(field, field) for field in missing),
            )
        if not raw_rows:
            raise HTTPException(status_code=422, detail="Sheet tidak memiliki raw row untuk diproses.")

        table = _target_table(context["dataset_type"])
        catalog = _register_mapped_insured(
            db, context["dataset_type"].upper(), mapping, catalog
        )
        version, created_version = _select_mapping_version(
            db, context, table_id, mapping, catalog
        )
        normalized_rows = []
        for data, metadata in raw_rows:
            if _is_claim_summary_row(data, mapping):
                continue
            if table == INFOPACK_TABLE:
                row_context = {**context, **workflow_metadata}
                normalized = _build_workflow_infopack_row(
                    db,
                    data,
                    mapping,
                    row_context,
                    int(metadata["excel_row"]),
                )
                mapped_values = [
                    _raw_value(data, mapping, field)
                    for field in set(mapping)
                ]
                if not any(mapped_values):
                    continue
                normalized_rows.append((data, normalized, int(metadata["excel_row"])))
            else:
                normalized = _build_workflow_cedant_row(data, mapping, {**context, **workflow_metadata})
                mapped_values = [
                    _raw_value(data, mapping, field)
                    for field in set(mapping)
                ]
                if not any(mapped_values):
                    continue
                if not _has_cedant_result_values(normalized):
                    continue
                normalized_rows.append((data, normalized, int(metadata["excel_row"])))

        has_master_table = _legacy_master_table_usable(db, table)
        upload_job = _upload_job_for_context(db, context)
        period_rows_replaced, replace_period = 0, False
        if normalized_rows:
            if table == INFOPACK_TABLE or not has_master_table:
                replace_period = _lock_upload_period(
                    db,
                    cedant_code=context["cedant_code"],
                    month=int(context["reporting_month"]),
                    year=int(context["reporting_year"]),
                    batch_id=context["batch_id"],
                )
            else:
                period_rows_replaced, replace_period = _replace_cedant_master_period(
                    db,
                    cedant_code=context["cedant_code"],
                    month=int(context["reporting_month"]),
                    year=int(context["reporting_year"]),
                    batch_id=context["batch_id"],
                    master_table=table,
                )
        result_rows_replaced = 0
        result_table_name = None
        result_rows_appended = 0
        if table == INFOPACK_TABLE:
            rows_by_index = {
                int(row["row_index"]): row for _, row, _ in normalized_rows
            }
            _validate_infopack_rows(rows_by_index, row_numbers_are_excel=True)
            result_rows = [
                (source_data, normalized, excel_row)
                for source_data, normalized, excel_row in normalized_rows
            ]
            result_table_name, result_rows_appended, result_rows_replaced = _write_cedant_result_rows(
                db,
                cedant_code=context["cedant_code"],
                table_id=table_id,
                month=int(context["reporting_month"]),
                year=int(context["reporting_year"]),
                file_name=context["file_name"],
                sheet_name=context["sheet_name"],
                mapping=mapping,
                catalog=catalog,
                rows=result_rows,
                replace_period=replace_period,
                dataset_type="INFOPACK",
                treaty_type=context.get("treaty_type"),
            )
            stats = {
                "inserted": result_rows_appended,
                "skipped": max(len(raw_rows) - result_rows_appended, 0),
                "updated": 0,
            }
        else:
            if has_master_table:
                stats = _write_cedant_rows(
                    db,
                    [row for _, row, _ in normalized_rows],
                    period_locked=True,
                    upload_batch_id=int(context["batch_id"]),
                )
                stats["skipped"] += len(raw_rows) - len(normalized_rows)
            else:
                stats = {
                    "inserted": 0,
                    "skipped": len(raw_rows) - len(normalized_rows),
                    "updated": 0,
                }
            result_rows = []
            result_rows.extend(
                (source_data, normalized, excel_row)
                for source_data, normalized, excel_row in normalized_rows
            )
            result_table_name, result_rows_appended, result_rows_replaced = _write_cedant_result_rows(
                db,
                cedant_code=context["cedant_code"],
                table_id=table_id,
                month=int(context["reporting_month"]),
                year=int(context["reporting_year"]),
                file_name=context["file_name"],
                sheet_name=context["sheet_name"],
                mapping=mapping,
                catalog=catalog,
                rows=result_rows,
                replace_period=replace_period,
            )
            if not has_master_table:
                stats["inserted"] = result_rows_appended

        db.execute(
            text(
                f"UPDATE {webos_table('upload_table')} "
                "SET mapping_version = :mapping_version, "
                "confirmed_at = CURRENT_TIMESTAMP, confirmed_by = :confirmed_by, "
                "status = 'ready', error_message = NULL "
                "WHERE table_id = :table_id"
            ),
            {
                "mapping_version": version,
                "confirmed_by": session_id,
                "table_id": table_id,
            },
        )
        remaining = db.execute(
            text(
                f"SELECT COUNT(*) FROM {webos_table('upload_table')} "
                "WHERE batch_id = :batch_id AND status NOT IN ('ready', 'skipped')"
            ),
            {"batch_id": context["batch_id"]},
        ).scalar_one()
        batch_status = "needs_review" if remaining else "ready"
        db.execute(
            text(
                f"UPDATE {webos_table('upload_batch')} SET status = :status, error_message = NULL "
                "WHERE batch_id = :batch_id"
            ),
            {"status": batch_status, "batch_id": context["batch_id"]},
        )
        if upload_job:
            upload_job.rows_appended = (upload_job.rows_appended or 0) + stats["inserted"]
            upload_job.rows_skipped = (upload_job.rows_skipped or 0) + stats["skipped"]
            if not remaining:
                upload_job.status = "done"
        db.commit()
        return {
            "batch_id": context["batch_id"],
            "table_id": table_id,
            "mapping_version": version,
            "mapping_version_created": created_version,
            "status": "ready",
            "batch_status": batch_status,
            "target_table": table,
            "rows_appended": stats["inserted"],
            "rows_updated": stats["updated"],
            "rows_replaced": period_rows_replaced,
            "period_replaced": bool(period_rows_replaced or result_rows_replaced),
            "rows_skipped": stats["skipped"],
            "result_table": result_table_name,
            "result_rows_appended": result_rows_appended,
            "result_rows_replaced": result_rows_replaced,
        }
    except HTTPException as exc:
        db.rollback()
        if exc.status_code == 409:
            raise
        try:
            context_for_error = _upload_table_context(db, table_id, session_id)
            db.execute(
                text(
                    f"UPDATE {webos_table('upload_table')} SET status = 'needs_review', "
                    "error_message = :error WHERE table_id = :table_id"
                ),
                {"error": str(exc.detail), "table_id": table_id},
            )
            db.execute(
                text(
                    f"UPDATE {webos_table('upload_batch')} SET status = 'needs_review', "
                    "error_message = :error WHERE batch_id = :batch_id"
                ),
                {"error": str(exc.detail), "batch_id": context_for_error["batch_id"]},
            )
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Could not record upload mapping validation error")
        raise
    except Exception as exc:
        logger.exception("Failed confirming upload mapping table_id=%s", table_id)
        db.rollback()
        safe_error = _safe_user_error_message(exc, "Gagal mengonfirmasi mapping upload")
        try:
            context_for_error = _upload_table_context(db, table_id, session_id)
            db.execute(
                text(
                    f"UPDATE {webos_table('upload_table')} SET status = 'needs_review', "
                    "error_message = :error WHERE table_id = :table_id"
                ),
                {"error": safe_error, "table_id": table_id},
            )
            db.execute(
                text(
                    f"UPDATE {webos_table('upload_batch')} SET status = 'needs_review', "
                    "error_message = :error WHERE batch_id = :batch_id"
                ),
                {"error": safe_error, "batch_id": context_for_error["batch_id"]},
            )
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Could not record upload mapping processing error")
        raise HTTPException(
            status_code=500,
            detail=safe_error,
        ) from exc


@router.post("/tables/{table_id}/skip", summary="Tandai sheet upload tidak dipakai")
def skip_upload_table(
    table_id: int,
    db: Session = Depends(get_db),
    session_id: str = Depends(get_session_id),
):
    """Menandai sheet dalam batch sebagai tidak dipakai tanpa memproses datanya."""
    try:
        context = _upload_table_context(db, table_id, session_id, for_update=True)
        if context["table_status"] == "ready":
            raise HTTPException(
                status_code=409,
                detail="Sheet yang sudah diproses ke Master tidak dapat dilewati.",
            )
        if context["table_status"] == "skipped":
            return {
                "batch_id": context["batch_id"],
                "table_id": table_id,
                "status": "skipped",
                "batch_status": context["batch_status"],
            }

        db.execute(
            text(
                f"UPDATE {webos_table('upload_table')} "
                "SET status = 'skipped', error_message = NULL "
                "WHERE table_id = :table_id"
            ),
            {"table_id": table_id},
        )
        remaining = db.execute(
            text(
                f"SELECT COUNT(*) FROM {webos_table('upload_table')} "
                "WHERE batch_id = :batch_id AND status NOT IN ('ready', 'skipped')"
            ),
            {"batch_id": context["batch_id"]},
        ).scalar_one()
        batch_status = "needs_review" if remaining else "ready"
        db.execute(
            text(
                f"UPDATE {webos_table('upload_batch')} "
                "SET status = :status, error_message = NULL "
                "WHERE batch_id = :batch_id"
            ),
            {"status": batch_status, "batch_id": context["batch_id"]},
        )

        upload_job = _upload_job_for_context(db, context)
        if upload_job and not remaining:
            upload_job.status = "done"

        db.commit()
        return {
            "batch_id": context["batch_id"],
            "table_id": table_id,
            "status": "skipped",
            "batch_status": batch_status,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        logger.exception("Failed skipping upload table_id=%s", table_id)
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail=_safe_user_error_message(exc, "Gagal menandai sheet tidak dipakai"),
        ) from exc


# ═══════════════════════════════════════════════════════════
# POST /api/master/upload
# ═══════════════════════════════════════════════════════════

@router.post("/upload", summary="Unggah satu file Excel, simpan seluruh header & baris lengkap, serta append kolom inti ke Master")
async def upload_to_master(
    bulan:           str           = Form(...),
    tahun:           str           = Form(...),
    tipe_data:       str           = Form(...),
    treaty_type:     Optional[str] = Form(None),
    primary_key_col: Optional[str] = Form(None),
    cedant:          Optional[str] = Form(None),
    cedant_code:     Optional[str] = Form(None),
    sheet_name:      Optional[str] = Form(None),
    custom_mapping:  Optional[str] = Form(None),
    file:            UploadFile    = File(...),
    db:              Session       = Depends(get_db),
    session_id:      str           = Depends(get_session_id),
):
    """Menangani alur upload satu file dan menyimpan data Master melalui endpoint kompatibilitas."""
    if not file.filename.lower().endswith((".xlsx", ".xls", ".xlsm", ".xlsb")):
        raise HTTPException(status_code=400, detail="File harus berformat .xlsx, .xls, .xlsm, atau .xlsb")

    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="File melebihi batas 50 MB")

    parsed_custom_map: dict = {}
    if custom_mapping:
        try:
            raw_cm = json.loads(custom_mapping)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=422, detail="custom_mapping harus berupa JSON object yang valid.") from exc
        if not isinstance(raw_cm, dict):
            raise HTTPException(status_code=422, detail="custom_mapping harus berupa JSON object.")
        parsed_custom_map = {
            _canonical_field_name(str(key)): str(value).strip()
            for key, value in raw_cm.items()
            if value and str(value).strip()
        }

    pk_col = (
        (primary_key_col or "").strip()
        or parsed_custom_map.get("doc_no")
        or parsed_custom_map.get("title")
        or None
    )
    # Gunakan cedant_code dari frontend jika ada, fallback ke lookup DB
    resolved_cedant = (cedant_code or "").strip() or _resolve_cedant_code(db, cedant or "") or ""
    target_table = _target_table(tipe_data)
    is_infopack  = target_table == INFOPACK_TABLE

    job = None
    if _optional_table_exists(db, "osc_upload_jobs", schema="public"):
        job = UploadJob(
            session_id=session_id, bulan=bulan, tahun=tahun, tipe_data=tipe_data,
            primary_key_col=pk_col or "", file_name=file.filename,
            sheet_name=sheet_name or None, cedant=cedant or None, status="processing",
        )
        db.add(job)
        db.commit()
        db.refresh(job)

    try:
        is_kbins = (cedant or "").strip().upper().startswith("KB INS")
        if is_kbins:
            from msoffcrypto.exceptions import InvalidKeyError
            try:
                result = ingest_kbins(file_bytes, cedant or "")
            except InvalidKeyError:
                raise HTTPException(status_code=400, detail="Password Excel salah.") from None
        else:
            result = ingest_excel(file_bytes, pk_col or "", sheet_name or None)
        sheet_val = result.get("sheet", "")
        raw_result = ingest_excel_raw(
            file_bytes,
            sheet_val,
            decrypt_password=is_kbins,
            **({"infopack_headers": True} if is_infopack else {}),
        )
        if job is not None:
            job.sheet_name = sheet_val or job.sheet_name
        detected_cedant_name = cedant
        if not resolved_cedant:
            resolved_cedant, detected_cedant_name = _detect_cedant_from_mapping(
                db, result["rows"], sheet_val
            )
            if resolved_cedant and not cedant and job is not None:
                job.cedant = detected_cedant_name
        if not resolved_cedant:
            logger.warning(
                "Could not resolve cedant code from active mappings for file=%s sheet=%s",
                file.filename,
                sheet_val,
            )

        detected_name = _detect_file_name(file.filename)
        scanned_headers = raw_result.get("columns") or result.get("columns") or (
            list(result["rows"][0]["data"].keys())
            if result.get("rows") and result["rows"][0].get("data")
            else []
        )
        if is_infopack:
            infopack_catalog = _load_field_catalog(db, "INFOPACK")
            _, db_col_map, mapping_rule_fields = (
                _suggest_existing_mapping(
                    db,
                    resolved_cedant,
                    "INFOPACK",
                    sheet_val,
                    scanned_headers,
                    infopack_catalog,
                    file.filename,
                )
                if resolved_cedant
                else (None, {}, set())
            )
            auto_col_map = _infopack_rule_mapping(
                scanned_headers,
                infopack_catalog,
                db_col_map,
            )
            effective_col_map = {**auto_col_map, **db_col_map}
            if not mapping_rule_fields:
                effective_col_map.update(parsed_custom_map)
            _validate_infopack_mapping_rules(
                effective_col_map,
                db_col_map,
                mapping_rule_fields,
            )
            _validate_infopack_headers(scanned_headers, effective_col_map)
        else:
            db_col_map = (
                _load_column_mapping(
                    db,
                    resolved_cedant,
                    sheet_val,
                    False,
                )
                if resolved_cedant
                else {}
            )
            auto_col_map = _auto_match_headers_for_sheet(
                scanned_headers,
                False,
                {},
            )
            effective_col_map = {
                **auto_col_map,
                **db_col_map,
                **parsed_custom_map,
            }
        if is_infopack:
            rows_by_index = {}
            for idx, source_row in enumerate(raw_result.get("rows", [])):
                if not source_row.get("data"):
                    continue
                if _is_infopack_summary_row(
                    source_row["data"],
                    effective_col_map,
                ):
                    continue
                excel_row = source_row.get("excel_row", idx + 2)
                extracted = _extract_infopack_row(
                    source_row,
                    resolved_cedant,
                    bulan,
                    tahun,
                    detected_name,
                    sheet_val,
                    excel_row,
                    effective_col_map,
                )
                if any(
                    extracted.get(field) not in (None, "")
                    for field in (
                        "class_code", "title", "value", "dol", "cob", "gross", "tsi",
                    )
                ):
                    rows_by_index[excel_row] = extracted
            _validate_infopack_rows(rows_by_index, row_numbers_are_excel=True)
        else:
            if effective_col_map:
                logger.info(
                    "Using column mapping for %s sheet=%s: %s",
                    resolved_cedant,
                    sheet_val,
                    effective_col_map,
                )
                rows_to_write = [
                    _extract_cedant_row_with_mapping(
                        source_row,
                        resolved_cedant,
                        bulan,
                        tahun,
                        detected_name,
                        sheet_val,
                        effective_col_map,
                    )
                    for source_row in result["rows"]
                    if not _is_claim_summary_row(
                        source_row.get("data") or {}, effective_col_map
                    )
                ]
            else:
                rows_to_write = [
                    _extract_cedant_row(
                        source_row, resolved_cedant, bulan, tahun, detected_name, sheet_val
                    )
                    for source_row in result["rows"]
                    if not _is_claim_summary_row(
                        source_row.get("data") or {}, effective_col_map
                    )
                ]
            rows_by_index = dict(enumerate(rows_to_write))

        batch_id, table_id, stats = _save_master_upload(
            db,
            job,
            file_bytes=file_bytes,
            session_id=session_id,
            cedant_code=resolved_cedant or "",
            cedant_name=(job.cedant if job is not None else None) or detected_cedant_name,
            target_table=target_table,
            bulan=bulan,
            tahun=tahun,
            file_name=detected_name,
            sheet_name=sheet_val,
            scanned_headers=scanned_headers,
            effective_col_map=effective_col_map,
            raw_result=raw_result,
            rows_by_index=rows_by_index,
            treaty_type=treaty_type,
        )
        mapped_excel_cols = {
            part.strip()
            for value in effective_col_map.values()
            if value
            for part in str(value).split("|")
            if part.strip()
        }
        unmapped_headers = [
            header for header in scanned_headers if header not in mapped_excel_cols
        ]
        return {
            "job_id": job.id if job is not None else batch_id,
            "batch_id": batch_id,
            "table_id": table_id,
            "sheet": sheet_val,
            "target_table": target_table,
            "cedant_code": resolved_cedant or None,
            "file_name": detected_name,
            "total_rows": raw_result["total_rows"],
            "rows_appended": stats["inserted"],
            "rows_skipped": stats["skipped"],
            "rows_updated": stats["updated"],
            "rows_replaced": stats.get("period_rows_replaced", 0),
            "period_replaced": bool(
                stats.get("period_rows_replaced", 0)
                or stats.get("result_rows_replaced", 0)
            ),
            "result_table": stats.get("result_table"),
            "result_rows_appended": stats.get("result_rows_appended", 0),
            "result_rows_replaced": stats.get("result_rows_replaced", 0),
            "total_columns": len(scanned_headers),
            "scanned_headers": scanned_headers,
            "column_mapping": effective_col_map,
            "unmapped_headers": unmapped_headers,
            "message": (
                (
                    f"Klaim dengan loss ref dan periode yang sama diganti: {stats.get('period_rows_replaced', 0)} baris "
                    f"Master dan {stats.get('result_rows_replaced', 0)} baris hasil lama "
                    f"dihapus; {stats['inserted']} baris Master dan "
                    f"{stats.get('result_rows_appended', 0)} baris hasil baru disimpan. "
                )
                if (
                    stats.get("period_rows_replaced", 0)
                    or stats.get("result_rows_replaced", 0)
                )
                else (
                    f"Upload berhasil. {stats['inserted']} baris ditambahkan, "
                    f"{stats['updated']} baris diperbarui, {stats['skipped']} dilewati. "
                )
            ) + f"({len(scanned_headers)} kolom header disimpan).",
        }
    except HTTPException as exc:
        db.rollback()
        if job is not None:
            job.status = "error"
            job.error_message = str(exc.detail)
            db.commit()
        raise
    except ValueError as exc:
        db.rollback()
        if job is not None:
            job.status = "error"
            job.error_message = str(exc)
            db.commit()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Failed to persist master upload")
        db.rollback()
        if job is not None:
            job.status = "error"
            job.error_message = str(exc)
            db.commit()
        raise HTTPException(
            status_code=500,
            detail=_safe_user_error_message(exc, "Gagal menyimpan upload ke database"),
        ) from exc


# ═══════════════════════════════════════════════════════════
# GET /api/master/headers
# ═══════════════════════════════════════════════════════════

@router.get("/headers", summary="Ambil katalog seluruh header Excel yang sudah di-scan dan dikumpulkan")
def get_scanned_headers(
    tipe_data:  Optional[str] = Query(None),
    cedant:     Optional[str] = Query(None),
    db:         Session       = Depends(get_db),
    session_id: str           = Depends(get_session_id),
):
    """Mengambil ringkasan hasil scan header dan skema upload sebelumnya."""
    if not _legacy_master_table_usable(db, "master_scanned_schemas"):
        where = ["hl.original_header IS NOT NULL", "BTRIM(hl.original_header) <> ''"]
        params: dict = {}
        if tipe_data:
            params["dataset_type"] = (
                "INFOPACK" if _target_table(tipe_data) == INFOPACK_TABLE else "OS CEDANT"
            )
            where.append(
                "UPPER(COALESCE(NULLIF(BTRIM(hl.dataset_type), ''), ub.dataset_type)) = :dataset_type"
            )
        if cedant:
            where.append(
                "COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code) = :cedant"
            )
            params["cedant"] = cedant.strip()
        rows = db.execute(
            text(
                "SELECT ut.table_id, ub.batch_id, "
                "COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code) AS cedant_code, "
                "COALESCE(NULLIF(BTRIM(c.cedant_name), ''), ub.cedant_code) AS cedant_name, "
                "UPPER(COALESCE(NULLIF(BTRIM(hl.dataset_type), ''), ub.dataset_type)) AS dataset_type, "
                "ub.reporting_month, ub.reporting_year, ub.file_name, ut.sheet_name, "
                "ut.mapping_version, ub.uploaded_at, hl.original_header "
                f"FROM {webos_table('header_library')} hl "
                f"JOIN {webos_table('upload_table')} ut ON ut.table_id = hl.table_id "
                f"JOIN {webos_table('upload_batch')} ub ON ub.batch_id = ut.batch_id "
                f"LEFT JOIN {webos_table('oscedant_code')} c "
                "ON c.cedant_code = COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code) "
                f"WHERE {' AND '.join(where)} "
                "ORDER BY ub.uploaded_at DESC, ut.table_id DESC, "
                "hl.source_column_index ASC "
                "LIMIT 2000"
            ),
            params,
        ).mappings().all()
        collected_headers: list[str] = []
        seen_headers: set[str] = set()
        grouped: dict[int, dict] = {}
        for row in rows:
            hdr = str(row["original_header"]).strip()
            if hdr and hdr not in seen_headers:
                seen_headers.add(hdr)
                collected_headers.append(hdr)
            tid = int(row["table_id"])
            entry = grouped.get(tid)
            if entry is None:
                _, applied = _load_confirmed_upload_mapping(
                    db,
                    str(row.get("cedant_code") or ""),
                    str(row.get("dataset_type") or ""),
                    str(row.get("sheet_name") or ""),
                    table_id=tid,
                )
                entry = {
                    "id": tid,
                    "job_id": int(row["batch_id"]),
                    "cedant_code": row["cedant_code"],
                    "cedant_name": row["cedant_name"],
                    "tipe_data": "Infopack" if row["dataset_type"] == "INFOPACK" else "OS Cedant",
                    "bulan": f"{int(row['reporting_month']):02d}" if row.get("reporting_month") else "",
                    "tahun": str(row["reporting_year"] or ""),
                    "file_name": row["file_name"],
                    "sheet_name": row["sheet_name"],
                    "scanned_headers": [],
                    "column_mapping": applied,
                    "unmapped_headers": [],
                    "sample_row": {},
                    "total_columns": 0,
                    "total_rows": None,
                    "created_at": row["uploaded_at"].isoformat() if row.get("uploaded_at") else None,
                }
                grouped[tid] = entry
            entry["scanned_headers"].append(hdr)
            entry["total_columns"] = len(entry["scanned_headers"])
        schema_list = list(grouped.values())[:100]
        return {
            "total_schemas": len(schema_list),
            "collected_headers": collected_headers,
            "schemas": schema_list,
        }

    q = db.query(ScannedSchema)
    if tipe_data:
        is_info = _target_table(tipe_data) == INFOPACK_TABLE
        q = q.filter(ScannedSchema.tipe_data == ("Infopack" if is_info else "OS Cedant"))
    if cedant:
        q = q.filter(ScannedSchema.cedant_code == cedant)

    schemas = q.order_by(ScannedSchema.id.desc()).limit(100).all()

    collected_headers: list[str] = []
    seen_headers: set[str] = set()
    schema_list = []

    for s in schemas:
        try:
            hdrs = json.loads(s.scanned_headers) if s.scanned_headers else []
        except Exception:
            hdrs = []
        try:
            col_map = json.loads(s.column_mapping) if s.column_mapping else {}
        except Exception:
            col_map = {}
        try:
            unmapped = json.loads(s.unmapped_headers) if s.unmapped_headers else []
        except Exception:
            unmapped = []
        try:
            sample = json.loads(s.sample_row) if s.sample_row else {}
        except Exception:
            sample = {}

        for h in hdrs:
            if h and h not in seen_headers:
                seen_headers.add(h)
                collected_headers.append(h)

        schema_list.append({
            "id": s.id,
            "job_id": s.job_id,
            "cedant_code": s.cedant_code,
            "cedant_name": s.cedant_name,
            "tipe_data": s.tipe_data,
            "bulan": s.bulan,
            "tahun": s.tahun,
            "file_name": s.file_name,
            "sheet_name": s.sheet_name,
            "scanned_headers": hdrs,
            "column_mapping": col_map,
            "unmapped_headers": unmapped,
            "sample_row": sample,
            "total_columns": s.total_columns,
            "total_rows": s.total_rows,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        })

    return {
        "total_schemas": len(schema_list),
        "collected_headers": collected_headers,
        "schemas": schema_list,
    }


@router.get("/header-library", include_in_schema=False)
@router.get(
    "/activity-log/headers",
    summary="Ambil header upload untuk Activity Log",
)
def get_activity_log_headers(
    tipe_data: Optional[str] = Query(None),
    cedant: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    session_id: str = Depends(get_session_id),
):
    """Mengambil daftar header per kolom beserta metadata file dan sheet."""
    source_sql = (
        f" FROM {webos_table('header_library')} hl "
        f"JOIN {webos_table('upload_table')} ut ON ut.table_id = hl.table_id "
        f"JOIN {webos_table('upload_batch')} ub ON ub.batch_id = ut.batch_id "
        f"LEFT JOIN {webos_table('oscedant_code')} c "
        "ON c.cedant_code = COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code)"
    )
    where = ["ub.uploaded_by = :session_id"]
    params = {"session_id": session_id}

    if tipe_data:
        params["dataset_type"] = (
            "INFOPACK" if _target_table(tipe_data) == INFOPACK_TABLE else "OS CEDANT"
        )
        where.append(
            "UPPER(COALESCE(NULLIF(BTRIM(hl.dataset_type), ''), ub.dataset_type)) "
            "= :dataset_type"
        )
    if cedant:
        where.append(
            "COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code) = :cedant"
        )
        params["cedant"] = cedant.strip()
    if search and search.strip():
        where.append(
            "(LOWER(COALESCE(hl.original_header, '')) LIKE LOWER(:search) "
            "OR LOWER(COALESCE(ub.file_name, '')) LIKE LOWER(:search) "
            "OR LOWER(COALESCE(ut.sheet_name, '')) LIKE LOWER(:search))"
        )
        params["search"] = f"%{search.strip()}%"

    where_sql = " WHERE " + " AND ".join(where)
    total = db.execute(
        text("SELECT COUNT(*)" + source_sql + where_sql), params
    ).scalar_one()
    rows = db.execute(
        text(
            "SELECT hl.header_id, "
            "COALESCE(NULLIF(BTRIM(hl.cedant_code), ''), ub.cedant_code) AS cedant_code, "
            "COALESCE(NULLIF(BTRIM(c.cedant_name), ''), ub.cedant_code) AS cedant_name, "
            "ub.file_name, ub.batch_id, ut.table_id, ut.sheet_name, "
            "hl.column_index, hl.source_column_index, hl.original_header, "
            "ut.mapping_version, "
            "ut.status AS upload_status, ub.uploaded_at"
            + source_sql
            + where_sql
            + " ORDER BY ub.uploaded_at DESC, hl.header_id DESC "
            "LIMIT :limit OFFSET :skip"
        ),
        {**params, "limit": limit, "skip": skip},
    ).mappings().all()
    return {"total": total, "headers": [dict(row) for row in rows]}


# ═══════════════════════════════════════════════════════════
# GET /api/master/data
# ═══════════════════════════════════════════════════════════

def _list_webos_result_tables(
    db: Session,
    *,
    is_infopack: bool,
    cedant: Optional[str] = None,
) -> list[tuple[str, str]]:
    """Mengambil daftar tabel hasil per-cedant (webos_claim_*) yang tersedia di RESULT_SCHEMA."""
    prefix = "webos_claim_infopack_" if is_infopack else "webos_claim_cedant_"
    dataset_type = "INFOPACK" if is_infopack else "OS CEDANT"
    if cedant:
        short_name = db.execute(
            text(
                f"SELECT cedant_short_name FROM {webos_table('oscedant_code')} "
                "WHERE cedant_code = :cedant_code"
            ),
            {"cedant_code": cedant.strip()},
        ).scalar()
        if not short_name:
            return []
        target_name = result_table_name(str(short_name), dataset_type)
        if not _optional_table_exists(db, target_name, schema=RESULT_SCHEMA):
            return []
        return [(target_name, cedant.strip())]

    names = db.execute(
        text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = :result_schema AND table_type = 'BASE TABLE' "
            "AND table_name LIKE :prefix ESCAPE '\\' "
            "ORDER BY table_name"
        ),
        {"result_schema": RESULT_SCHEMA, "prefix": prefix.replace("_", "\\_") + "%"},
    ).scalars().all()
    return [(name, "") for name in names]


def _first_mapping_col_by_field(
    db: Session,
    *,
    cedant_code: str,
    is_infopack: bool,
) -> dict[str, str]:
    """Mengambil nama kolom hasil pertama per field untuk satu cedant."""
    mapping_table = _mapping_table_for_dataset("INFOPACK" if is_infopack else "OS CEDANT")
    rows = db.execute(
        text(
            "SELECT f.field_name, m.header_name "
            f"FROM {mapping_table} m "
            f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
            "WHERE m.cedant_code = :cedant_code "
            "AND UPPER(BTRIM(f.dataset_type)) = :dataset_type "
            "AND f.default_source = 'column' "
            "AND m.header_name IS NOT NULL "
            "ORDER BY m.mapping_version ASC, m.column_index ASC NULLS LAST, m.mapping_id ASC"
        ),
        {
            "cedant_code": cedant_code,
            "dataset_type": "INFOPACK" if is_infopack else "OS CEDANT",
        },
    ).mappings().all()
    mapping: dict[str, str] = {}
    for row in rows:
        field_name = str(row["field_name"] or "").strip()
        if field_name and field_name not in mapping:
            mapping[field_name] = str(row["header_name"])
    return mapping


def _raw_cell_lookups_for_master_rows(
    db: Session,
    master_rows: list[dict],
    *,
    is_infopack: bool,
) -> tuple[dict[tuple, dict], dict[tuple, dict], list[str]]:
    primary_keys = {
        str(
            (row.get("title") if is_infopack else row.get("doc_no")) or ""
        ).strip()
        for row in master_rows
        if (row.get("title") if is_infopack else row.get("doc_no"))
    }
    batch_ids = {
        int(row["upload_batch_id"])
        for row in master_rows
        if row.get("upload_batch_id") is not None
    }
    if not primary_keys or not batch_ids:
        return {}, {}, []

    cedant_codes = {
        str(row.get("cedant_code") or "")
        for row in master_rows
        if row.get("cedant_code")
    }
    mapping_by_cedant = {
        cedant_code: _first_mapping_col_by_field(
            db,
            cedant_code=cedant_code,
            is_infopack=is_infopack,
        )
        for cedant_code in cedant_codes
    }
    key_fields = (
        ("loss_ref", "insured", "title", "doc_no")
        if is_infopack
        else ("loss_ref", "doc_no")
    )
    key_headers = {
        mapping.get(field_name)
        for mapping in mapping_by_cedant.values()
        for field_name in key_fields
        if mapping.get(field_name)
    }
    if not key_headers:
        return {}, {}, []

    cell_rows = db.execute(
        text(
            "WITH matching_rows AS ("
            "SELECT DISTINCT r.table_id, r.row_number "
            f"FROM {webos_table('raw_rows')} r "
            f"JOIN {webos_table('upload_table')} u ON u.table_id = r.table_id "
            f"JOIN {webos_table('header_library')} h "
            f"ON h.table_id = {header_owner_expression(db, 'u')} "
            "AND h.source_column_index = r.source_column_index "
            "WHERE u.batch_id = ANY(:batch_ids) "
            "AND CAST(r.cell_value AS TEXT) = ANY(:primary_keys) "
            "AND h.original_header = ANY(:key_headers)"
            ") "
            "SELECT u.batch_id, r.table_id, r.cedant_code, u.sheet_name, "
            "r.row_number, r.source_column_index, r.cell_value, "
            "COALESCE(NULLIF(BTRIM(h.original_header), ''), "
            "'Unnamed: ' || (r.source_column_index - 1)::text) AS header_name "
            f"FROM {webos_table('raw_rows')} r "
            f"JOIN matching_rows m "
            "ON m.table_id = r.table_id AND m.row_number = r.row_number "
            f"JOIN {webos_table('upload_table')} u ON u.table_id = r.table_id "
            f"JOIN {webos_table('header_library')} h "
            f"ON h.table_id = {header_owner_expression(db, 'u')} "
            "AND h.source_column_index = r.source_column_index "
            "ORDER BY u.batch_id DESC, r.table_id, r.row_number, r.source_column_index"
        ),
        {
            "batch_ids": list(batch_ids),
            "primary_keys": list(primary_keys),
            "key_headers": list(key_headers),
        },
    ).mappings().all()

    grouped: dict[tuple, dict] = {}
    headers: list[str] = []
    seen_headers: set[str] = set()
    for cell in cell_rows:
        header_name = str(cell["header_name"])
        if header_name not in seen_headers:
            seen_headers.add(header_name)
            headers.append(header_name)
        group_key = (
            int(cell["batch_id"]),
            int(cell["table_id"]),
            str(cell["cedant_code"] or ""),
            str(cell["sheet_name"] or ""),
            int(cell["row_number"]),
        )
        value = cell.get("cell_value")
        grouped.setdefault(group_key, {})[header_name] = (
            "" if value is None else str(value)
        )

    raw_lookup: dict[tuple, dict] = {}
    raw_lookup_by_excel_row: dict[tuple, dict] = {}
    for (_, _, cedant_code, sheet_name, row_number), data in grouped.items():
        mapping = mapping_by_cedant.get(cedant_code, {})
        primary_key = next(
            (
                str(data.get(mapping[field_name]) or "").strip()
                for field_name in key_fields
                if mapping.get(field_name)
                and str(data.get(mapping[field_name]) or "").strip() in primary_keys
            ),
            "",
        )
        if not primary_key:
            continue
        raw_lookup.setdefault((cedant_code, primary_key, sheet_name), data)
        raw_lookup.setdefault((cedant_code, primary_key), data)
        raw_lookup_by_excel_row.setdefault(
            (cedant_code, row_number, sheet_name),
            data,
        )
    return raw_lookup, raw_lookup_by_excel_row, headers


def _mapped_insured_value(row, field_map):
    """Read only the mapped insured field, including its intentional empty value."""
    column = field_map.get("insured") or field_map.get("title")
    return row.get(column) if column else None


def _master_result_field_map(db, *, cedant_code, is_infopack):
    mapping = _first_mapping_col_by_field(db, cedant_code=cedant_code, is_infopack=is_infopack)
    tables = _list_webos_result_tables(db, is_infopack=is_infopack, cedant=cedant_code)
    if not tables: return mapping
    table = tables[0][0]
    cols = _result_table_columns(db, table)
    dataset = 'INFOPACK' if is_infopack else 'OS CEDANT'
    catalog = [dict(r) for r in db.execute(text(f"SELECT field_id,field_name,data_type,default_source FROM {webos_table('master_field')} WHERE UPPER(BTRIM(dataset_type))=:dataset"), {'dataset':dataset}).mappings()]
    eligible = {f:h for f,h in mapping.items() if f not in {'class_code','cob'}}
    # Old versions can point two fields at one header. Resolve each field independently
    # in that case; viewing/correcting data must not fail on historical mapping conflicts.
    if len({str(h).casefold() for h in eligible.values()}) != len(eligible):
        resolved = {}
        for f,h in eligible.items():
            resolved.update(resolve_result_columns(db, table_name=table, cedant_code=cedant_code, mapping={f:h}, catalog=catalog, dataset_type=dataset))
    else:
        resolved = resolve_result_columns(db, table_name=table, cedant_code=cedant_code, mapping=eligible, catalog=catalog, dataset_type=dataset) if eligible else {}
    result = {f:h for f,h in resolved.items() if h in cols}
    for f,h in mapping.items():
        if f not in result and h in cols: result[f]=h
    if 'class_code' in cols: result['class_code']='class_code'
    for f in ('loss_ref','insured','dol','gross','surplus_outstanding','qs_outstanding','outstanding','currency'):
        if f not in result and f in cols: result[f]=f
    return result


def _read_master_data_from_result_tables(
    db: Session,
    *,
    is_infopack: bool,
    cedant: Optional[str],
    search: Optional[str],
    skip: int,
    limit: int,
    filters: Optional[dict] = None,
) -> dict:
    """Membaca data Master langsung dari tabel webos_claim_* ketika master_os_*_web tidak tersedia."""
    tables = _list_webos_result_tables(db, is_infopack=is_infopack, cedant=cedant)
    if not tables:
        return {"total": 0, "scanned_headers": [], "rows": []}

    preparer = text_identifier_preparer(db)
    quoted_schema = preparer.quote_schema(RESULT_SCHEMA)
    metadata_cf = {col.casefold() for col in RESULT_METADATA_COLUMNS}
    cedant_names = {
        row["cedant_code"]: (row["cedant_name"] or row["cedant_code"])
        for row in db.execute(
            text(f"SELECT cedant_code, cedant_name FROM {webos_table('oscedant_code')}")
        ).mappings().all()
    }
    scanned_headers: list[str] = []
    seen_hdrs: set[str] = set()
    all_items: list[dict] = []
    total = 0

    for tname, filter_cedant in tables:
        cols_info = _result_table_columns(db, tname)
        if not RESULT_METADATA_COLUMNS <= cols_info.keys():
            continue
        for col_name in cols_info:
            if col_name.casefold() not in metadata_cf and col_name not in seen_hdrs:
                seen_hdrs.add(col_name)
                scanned_headers.append(col_name)

        where = []
        params: dict = {}
        if filter_cedant:
            where.append("cedant_code = :cedant_code")
            params["cedant_code"] = filter_cedant
        if search and search.strip():
            params["q"] = f"%{search.strip()}%"
            search_parts = [
                f"LOWER(COALESCE(CAST({preparer.quote(col)} AS TEXT), '')) LIKE LOWER(:q)"
                for col in cols_info
                if col not in {"id", "created_at", "upload_table_id", "excel_row_number"}
            ]
            if search_parts:
                where.append("(" + " OR ".join(search_parts) + ")")

        if filters and any(filters.values()):
            scope_code = filter_cedant or db.execute(text(f"SELECT cedant_code FROM {quoted_schema}.{preparer.quote(tname)} WHERE cedant_code IS NOT NULL LIMIT 1")).scalar()
            mapped = _master_result_field_map(db, cedant_code=scope_code, is_infopack=is_infopack) if scope_code else {}
            aliases = {'loss_ref':'loss_ref','title':'insured','cob':'class_code'}
            for key,value in filters.items():
                if not value: continue
                column = mapped.get(aliases.get(key,key))
                if key in {'cedant_code','class_code'}: column=key if key in cols_info else None
                if key == 'cedant_name':
                    if str(value).casefold() not in str(cedant_names.get(scope_code,'')).casefold(): where.append('FALSE')
                    continue
                if key == 'period':
                    expression="CAST(reporting_month AS TEXT) || '/' || CAST(reporting_year AS TEXT)"
                elif column in cols_info:
                    expression=f"CAST({preparer.quote(column)} AS TEXT)"
                else:
                    where.append('FALSE');continue
                params[f'filter_{key}']=f'%{value}%'
                where.append(f"LOWER(COALESCE({expression},'')) LIKE LOWER(:filter_{key})")

        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        quoted_tbl = f"{quoted_schema}.{preparer.quote(tname)}"
        tbl_count = db.execute(
            text(f"SELECT COUNT(*) FROM {quoted_tbl}{where_sql}"),
            params,
        ).scalar() or 0
        total += int(tbl_count)

        fetched = db.execute(
            text(f"SELECT * FROM {quoted_tbl}{where_sql} ORDER BY id DESC LIMIT :lim"),
            {**params, "lim": skip + limit},
        ).mappings().all()

        field_cols_cache: dict[str, dict[str, str]] = {}
        for row in fetched:
            cc = str(row.get("cedant_code") or "")
            if cc not in field_cols_cache:
                field_cols_cache[cc] = _master_result_field_map(
                    db, cedant_code=cc, is_infopack=is_infopack
                )
            fmap = field_cols_cache[cc]
            full_cols = {
                k: (
                    v.strftime("%Y-%m-%d")
                    if hasattr(v, "strftime")
                    else (str(v) if v is not None else "")
                )
                for k, v in row.items()
                if k.casefold() not in metadata_cf
            }
            dol_col = fmap.get("dol")
            dol_val = row.get(dol_col) if dol_col else None
            dol_str = (
                dol_val.strftime("%Y-%m-%d")
                if hasattr(dol_val, "strftime")
                else str(dol_val or "")
            )
            cname = cedant_names.get(cc, cc)
            if is_infopack:
                loss_ref_col = fmap.get("loss_ref")
                gross_col = fmap.get("gross")
                os_col = fmap.get("surplus_outstanding") or fmap.get("qs_outstanding")
                insured_value = _mapped_insured_value(row, fmap)
                title_val = str(insured_value) if insured_value is not None else ""
                gross_val = row.get(gross_col) if gross_col else None
                val_val = row.get(os_col) if os_col else None
                base_row_data = {
                    **full_cols,
                    "cedant_code": cc,
                    "cedant_name": cname,
                    "class_code": row.get("class_code"),
                    "loss_ref": row.get(fmap.get("loss_ref")),
                    "surplus_outstanding": str(row.get(fmap.get("surplus_outstanding"))) if row.get(fmap.get("surplus_outstanding")) is not None else "",
                    "qs_outstanding": str(row.get(fmap.get("qs_outstanding"))) if row.get(fmap.get("qs_outstanding")) is not None else "",
                    "title": title_val,
                    "insured": title_val,
                    "value": str(val_val) if val_val is not None else "",
                    "row_index": row.get("excel_row_number"),
                    "month": row.get("reporting_month"),
                    "year": row.get("reporting_year"),
                    "file_name": row.get("file_name"),
                    "sheet": row.get("sheet_name"),
                    "dol": dol_str,
                    "cob": row.get("class_code"),
                    "gross": str(gross_val) if gross_val is not None else "",
                    "tsi": "",
                    "_cedant": cc,
                }
                pk_val = title_val or str(row.get("excel_row_number") or row.get("id"))
            else:
                loss_ref_col = fmap.get("loss_ref") or fmap.get("doc_no")
                os_col = fmap.get("outstanding")
                curr_col = fmap.get("currency")
                doc_no_val = row.get(loss_ref_col) if loss_ref_col else None
                os_val = row.get(os_col) if os_col else None
                curr_val = row.get(curr_col) if curr_col else None
                base_row_data = {
                    **full_cols,
                    "doc_no": doc_no_val,
                    "class_code": row.get("class_code"),
                    "dol": dol_str,
                    "cedant_code": cc,
                    "cedant_name": cname,
                    "outstanding": str(os_val) if os_val is not None else "",
                    "currency": curr_val,
                    "month": row.get("reporting_month"),
                    "year": row.get("reporting_year"),
                    "file_name": row.get("file_name"),
                    "sheet": row.get("sheet_name"),
                    "_cedant": cc,
                }
                pk_val = doc_no_val

            all_items.append(
                {
                    "id": f"{tname}:{row.get('id')}",
                    "tipe_data": "Infopack" if is_infopack else "OS Cedant",
                    "bulan": str(row.get("reporting_month") or ""),
                    "tahun": str(row.get("reporting_year") or ""),
                    "cedant": cc,
                    "cedant_name": cname,
                    "primary_key_value": pk_val,
                    "upload_batch_id": row.get("upload_table_id"),
                    "source_job_id": None,
                    "sheet_name": row.get("sheet_name"),
                    "row_data": base_row_data,
                    "full_row_data": full_cols,
                    "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
                }
            )

    return {
        "total": total,
        "scanned_headers": scanned_headers,
        "rows": all_items[skip : skip + limit],
    }


@router.get("/data", summary="Ambil data Master beserta seluruh kolom hasil scan (paginated)")
def get_master_data(
    tipe_data:  Optional[str] = Query(None),
    source_results: bool = Query(False),
    cedant:     Optional[str] = Query(None),
    search:     Optional[str] = Query(None),
    loss_ref:   Optional[str] = Query(None),
    cedant_code: Optional[str] = Query(None),
    cedant_name: Optional[str] = Query(None),
    dol:        Optional[str] = Query(None),
    currency:   Optional[str] = Query(None),
    outstanding: Optional[str] = Query(None),
    class_code: Optional[str] = Query(None),
    title:      Optional[str] = Query(None),
    value:      Optional[str] = Query(None),
    sheet_name: Optional[str] = Query(None),
    period:     Optional[str] = Query(None),
    cob:        Optional[str] = Query(None),
    gross:      Optional[str] = Query(None),
    tsi:        Optional[str] = Query(None),
    skip:       int           = Query(0,  ge=0),
    limit:      int           = Query(50, ge=1, le=500),
    db:         Session       = Depends(get_db),
    session_id: str           = Depends(get_session_id),
):
    """Mengambil data Master dengan filter dan pagination serta melengkapi baris dengan data Excel asli."""
    table = _target_table(tipe_data or "")
    is_infopack = table == INFOPACK_TABLE
    if source_results or not _legacy_master_table_usable(db, table):
        return _read_master_data_from_result_tables(
            db,
            is_infopack=is_infopack,
            cedant=cedant or cedant_code,
            search=search,
            skip=skip,
            limit=limit,
            filters={"loss_ref":loss_ref,"cedant_name":cedant_name,"class_code":class_code,"dol":dol,"currency":currency,"outstanding":outstanding,"title":title,"period":period,"cob":cob,"gross":gross},
        )
    table_name = _qualified_master_table(table)

    where, params = [], {}
    if cedant:
        where.append("master_rows.cedant_code = :cedant")
        params["cedant"] = cedant
    if not is_infopack:
        where.append(
            "(NULLIF(TRIM(master_rows.doc_no), '') IS NOT NULL OR master_rows.dol IS NOT NULL "
            "OR master_rows.outstanding IS NOT NULL "
            "OR NULLIF(TRIM(master_rows.currency), '') IS NOT NULL)"
        )
    if search and search.strip():
        params["q"] = f"%{search.strip()}%"
        if is_infopack:
            where.append(
                "(LOWER(COALESCE(master_rows.cedant_code, '')) LIKE LOWER(:q) "
                "OR LOWER(COALESCE(master_rows.class_code, '')) LIKE LOWER(:q) "
                "OR LOWER(COALESCE(master_rows.title, '')) LIKE LOWER(:q) "
                "OR LOWER(COALESCE(master_rows.value, '')) LIKE LOWER(:q) "
                "OR LOWER(COALESCE(master_rows.cob, '')) LIKE LOWER(:q) "
                "OR LOWER(CAST(COALESCE(master_rows.gross, 0) AS TEXT)) LIKE LOWER(:q) "
                "OR LOWER(CAST(COALESCE(master_rows.tsi, 0) AS TEXT)) LIKE LOWER(:q) "
                "OR LOWER(COALESCE(master_rows.sheet_name, '')) LIKE LOWER(:q))"
            )
        else:
            where.append(
                "(LOWER(COALESCE(master_rows.cedant_code, '')) LIKE LOWER(:q) "
                "OR LOWER(COALESCE(master_rows.doc_no, '')) LIKE LOWER(:q) "
                "OR LOWER(COALESCE(master_rows.currency, '')) LIKE LOWER(:q) "
                "OR LOWER(COALESCE(master_rows.sheet_name, '')) LIKE LOWER(:q) "
                "OR LOWER(CAST(COALESCE(master_rows.outstanding, 0) AS TEXT)) LIKE LOWER(:q))"
            )
    filter_columns = (
        {
            "cedant_code": cedant_code,
            "class_code": class_code,
            "title": title,
            "value": value,
            "sheet_name": sheet_name,
            "dol": dol,
            "cob": cob,
            "gross": gross,
            "tsi": tsi,
        }
        if is_infopack
        else {
            "doc_no": loss_ref,
            "cedant_code": cedant_code,
            "dol": dol,
            "currency": currency,
            "outstanding": outstanding,
        }
    )
    for column, value_filter in filter_columns.items():
        if value_filter and value_filter.strip():
            parameter = f"filter_{column}"
            where.append(
                f"LOWER(COALESCE(CAST(master_rows.{column} AS TEXT), '')) "
                f"LIKE LOWER(:{parameter})"
            )
            params[parameter] = f"%{value_filter.strip()}%"
    if is_infopack and period and period.strip():
        where.append(
            "LOWER(CONCAT(COALESCE(CAST(master_rows.month AS TEXT), ''), '/', "
            "COALESCE(CAST(master_rows.year AS TEXT), ''))) LIKE LOWER(:filter_period)"
        )
        params["filter_period"] = f"%{period.strip()}%"
    if cedant_name and cedant_name.strip():
        where.append(
            f"EXISTS (SELECT 1 FROM {webos_table('oscedant_code')} AS cedant_lookup "
            "WHERE cedant_lookup.cedant_code = master_rows.cedant_code "
            "AND LOWER(COALESCE(cedant_lookup.cedant_name, '')) "
            "LIKE LOWER(:filter_cedant_name))"
        )
        params["filter_cedant_name"] = f"%{cedant_name.strip()}%"

    where_sql = (" WHERE " + " AND ".join(where)) if where else ""

    total = db.execute(
        text(f"SELECT COUNT(*) FROM {table_name} AS master_rows{where_sql}"),
        params,
    ).scalar() or 0
    rows  = db.execute(
        text(
            f"SELECT master_rows.*, "
            "COALESCE(NULLIF((SELECT BTRIM(cedant_lookup.cedant_name) "
            f"FROM {webos_table('oscedant_code')} AS cedant_lookup "
            "WHERE cedant_lookup.cedant_code = master_rows.cedant_code "
            "ORDER BY cedant_lookup.cedant_name LIMIT 1), ''), "
            "master_rows.cedant_code) AS cedant_name "
            f"FROM {table_name} AS master_rows{where_sql} "
            "ORDER BY master_rows.id DESC LIMIT :lim OFFSET :off"
        ),
        {**params, "lim": limit, "off": skip},
    ).mappings().all()

    # ── Perkaya hasil dengan nilai sumber yang disusun kembali dari raw cells ──
    raw_lookup: dict[tuple, dict] = {}
    raw_lookup_by_excel_row: dict[tuple, dict] = {}
    scanned_headers: list[str] = []
    seen_hdrs: set[str] = set()

    try:
        # Header ditampilkan dari hasil scan; nilai sumber dibaca dari webos_raw_rows.
        schema_q = db.query(ScannedSchema).filter(
            ScannedSchema.tipe_data == ("Infopack" if is_infopack else "OS Cedant")
        )
        if cedant:
            schema_q = schema_q.filter(ScannedSchema.cedant_code == cedant)
        for sc in schema_q.order_by(ScannedSchema.id.desc()).limit(30).all():
            for h in (json.loads(sc.scanned_headers) if sc.scanned_headers else []):
                if h and h not in seen_hdrs:
                    seen_hdrs.add(h)
                    scanned_headers.append(h)

        raw_lookup, raw_lookup_by_excel_row, raw_headers = (
            _raw_cell_lookups_for_master_rows(
                db,
                rows,
                is_infopack=is_infopack,
            )
        )
        for header in raw_headers:
            if header and header not in seen_hdrs:
                seen_hdrs.add(header)
                scanned_headers.append(header)
    except Exception as e:
        logger.warning("Could not enrich rows from webos_raw_rows: %s", e)

    result_rows = []
    for r in rows:
        dol_val = r.get("dol")
        dol_str = dol_val.strftime("%Y-%m-%d") if hasattr(dol_val, "strftime") else str(dol_val or "")
        cc_val = r.get("cedant_code") or ""
        sh_val = r.get("sheet_name") or ""
        if is_infopack:
            row_index = r.get("row_index")
            pk_val = r.get("title") or (
                str(row_index) if row_index is not None else str(r.get("id"))
            )
            full_cols = (
                raw_lookup_by_excel_row.get((cc_val, int(row_index), sh_val))
                if row_index is not None
                else None
            ) or (
                raw_lookup.get((cc_val, str(pk_val).strip(), sh_val))
                or raw_lookup.get((cc_val, str(pk_val).strip()))
                or {}
            )
            base_row_data = {
                **full_cols,
                "cedant_code": r.get("cedant_code"), "class_code": r.get("class_code"),
                "cedant_name": r.get("cedant_name"),
                "title": r.get("title"), "insured": r.get("title"), "value": r.get("value"),
                "row_index": r.get("row_index"), "month": r.get("month"), "year": r.get("year"),
                "file_name": r.get("file_name"), "sheet": r.get("sheet_name"),
                "upload_batch_id": r.get("upload_batch_id"),
                "dol": dol_str, "cob": r.get("cob"),
                "gross": str(r.get("gross")) if r.get("gross") is not None else "",
                "tsi": str(r.get("tsi")) if r.get("tsi") is not None else "",
                "_cedant": r.get("cedant_code"),
            }
            result_rows.append({
                "id": r.get("id"), "tipe_data": "Infopack",
                "bulan": str(r.get("month") or ""), "tahun": str(r.get("year") or ""),
                "cedant": r.get("cedant_code"),
                "cedant_name": r.get("cedant_name"),
                "primary_key_value": pk_val,
                "upload_batch_id": r.get("upload_batch_id"),
                "source_job_id": None, "sheet_name": r.get("sheet_name"),
                "row_data": base_row_data,
                "full_row_data": full_cols,
                "created_at": None,
            })
        else:
            doc_no = r.get("doc_no")
            outstanding = r.get("outstanding")
            full_cols = (
                raw_lookup.get((cc_val, str(doc_no or "").strip(), sh_val))
                or raw_lookup.get((cc_val, str(doc_no or "").strip()))
                or {}
            )
            base_row_data = {
                **full_cols,
                "doc_no": doc_no, "dol": dol_str,
                "cedant_code": r.get("cedant_code"),
                "cedant_name": r.get("cedant_name"),
                "outstanding": str(outstanding) if outstanding is not None else "",
                "currency": r.get("currency"),
                "month": r.get("month"), "year": r.get("year"),
                "file_name": r.get("file_name"), "sheet": r.get("sheet_name"),
                "upload_batch_id": r.get("upload_batch_id"),
                "_cedant": r.get("cedant_code"),
            }
            result_rows.append({
                "id": r.get("id"), "tipe_data": "OS Cedant",
                "bulan": str(r.get("month") or ""), "tahun": str(r.get("year") or ""),
                "cedant": r.get("cedant_code"),
                "cedant_name": r.get("cedant_name"),
                "primary_key_value": doc_no,
                "upload_batch_id": r.get("upload_batch_id"),
                "source_job_id": None, "sheet_name": r.get("sheet_name"),
                "row_data": base_row_data,
                "full_row_data": full_cols,
                "created_at": None,
            })
    return {
        "total": total,
        "scanned_headers": scanned_headers,
        "rows": result_rows,
    }


# ═══════════════════════════════════════════════════════════
# GET /api/master/jobs
# ═══════════════════════════════════════════════════════════

def _list_batches_as_jobs(
    db: Session,
    *,
    session_id: str,
    tipe_data: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
) -> tuple[int, list[dict]]:
    """Membaca riwayat upload dari webos_upload_batch & webos_upload_table saat upload_jobs tidak tersedia."""
    where = ["ub.uploaded_by = :session_id"]
    params: dict = {"session_id": session_id}
    if tipe_data:
        dataset_type = "INFOPACK" if _target_table(tipe_data) == INFOPACK_TABLE else "OS CEDANT"
        where.append("UPPER(BTRIM(ub.dataset_type)) = :dataset_type")
        params["dataset_type"] = dataset_type

    where_sql = " WHERE " + " AND ".join(where)
    total = db.execute(
        text(f"SELECT COUNT(*) FROM {webos_table('upload_batch')} ub{where_sql}"),
        params,
    ).scalar() or 0
    batches = db.execute(
        text(
            "SELECT ub.batch_id, ub.cedant_code, "
            "COALESCE(NULLIF(BTRIM(c.cedant_name), ''), ub.cedant_code) AS cedant_name, "
            "ub.dataset_type, ub.file_name, ub.reporting_month, ub.reporting_year, "
            "ub.status, ub.error_message, ub.uploaded_at "
            f"FROM {webos_table('upload_batch')} ub "
            f"LEFT JOIN {webos_table('oscedant_code')} c ON c.cedant_code = ub.cedant_code"
            f"{where_sql} "
            "ORDER BY ub.batch_id DESC LIMIT :lim OFFSET :off"
        ),
        {**params, "lim": limit, "off": skip},
    ).mappings().all()

    batch_ids = [int(b["batch_id"]) for b in batches]
    sheets_by_batch: dict[int, list[dict]] = defaultdict(list)
    if batch_ids:
        table_rows = db.execute(
            text(
                "SELECT batch_id, table_id, sheet_name, status, error_message "
                f"FROM {webos_table('upload_table')} "
                "WHERE batch_id = ANY(:batch_ids) "
                "ORDER BY batch_id DESC, sheet_index ASC"
            ),
            {"batch_ids": batch_ids},
        ).mappings().all()
        for row in table_rows:
            sheets_by_batch[int(row["batch_id"])].append(dict(row))

    entries: list[dict] = []
    for b in batches:
        bid = int(b["batch_id"])
        raw_status = str(b.get("status") or "").strip().lower()
        ui_status = (
            "done"
            if raw_status in {"ready", "processed"}
            else ("error" if raw_status == "error" else "processing")
        )
        sheets = sheets_by_batch.get(bid, [])
        pending_sheets = [
            {
                "table_id": int(s["table_id"]),
                "sheet_name": s["sheet_name"],
                "error_message": s.get("error_message"),
            }
            for s in sheets
            if s.get("status") == "needs_review"
        ]
        entries.append(
            {
                "id": bid,
                "bulan": f"{int(b['reporting_month']):02d}" if b.get("reporting_month") else "",
                "tahun": str(b["reporting_year"] or ""),
                "tipe_data": "Infopack" if str(b.get("dataset_type") or "").upper() == "INFOPACK" else "OS Cedant",
                "cedant": b.get("cedant_name") or b.get("cedant_code"),
                "primary_key_col": "",
                "file_name": b.get("file_name"),
                "sheet_name": sheets[0]["sheet_name"] if sheets else None,
                "status": ui_status,
                "total_rows": 0,
                "rows_appended": 0,
                "rows_skipped": 0,
                "error_message": b.get("error_message"),
                "created_at": b["uploaded_at"].isoformat() if b.get("uploaded_at") else None,
                "pending_sheets": pending_sheets,
            }
        )
    return int(total), entries


@router.get("/jobs", summary="Riwayat upload jobs")
def list_upload_jobs(
    skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db), session_id: str = Depends(get_session_id),
):
    """Mengambil riwayat job upload milik sesi dengan pagination."""
    if not _optional_table_exists(db, "osc_upload_jobs", schema="public"):
        total, entries = _list_batches_as_jobs(
            db, session_id=session_id, skip=skip, limit=limit
        )
        return {"total": total, "jobs": entries}
    q     = db.query(UploadJob).filter(UploadJob.session_id == session_id)
    total = q.count()
    jobs  = q.order_by(UploadJob.id.desc()).offset(skip).limit(limit).all()
    return {"total": total, "jobs": [_upload_job_to_dict(j) for j in jobs]}


# ═══════════════════════════════════════════════════════════
# GET /api/master/activity-log/files
# ═══════════════════════════════════════════════════════════

@router.get("/library", include_in_schema=False)
@router.get(
    "/activity-log/files",
    summary="Ambil riwayat file upload untuk Activity Log",
)
def get_activity_log_files(
    tipe_data: Optional[str] = Query(None),
    skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db), session_id: str = Depends(get_session_id),
):
    """Mengambil daftar file upload milik sesi beserta sheet yang masih menunggu review."""
    if not _optional_table_exists(db, "osc_upload_jobs", schema="public"):
        total, entries = _list_batches_as_jobs(
            db, session_id=session_id, tipe_data=tipe_data, skip=skip, limit=limit
        )
        return {"total": total, "files": entries}
    q = db.query(UploadJob).filter(UploadJob.session_id == session_id)
    if tipe_data:
        q = q.filter(UploadJob.tipe_data == tipe_data)
    total = q.count()
    jobs  = q.order_by(UploadJob.id.desc()).offset(skip).limit(limit).all()
    pending_sheets = _library_pending_sheets(
        db, session_id, [job.id for job in jobs]
    )
    return {
        "total": total,
        "files": [
            _library_entry(job, pending_sheets.get(job.id, []))
            for job in jobs
        ],
    }


def _library_pending_sheets(
    db: Session,
    session_id: str,
    job_ids: list[int],
) -> dict[int, list[dict]]:
    """Mengelompokkan sheet berstatus review berdasarkan job upload."""
    if not job_ids:
        return {}
    requested_jobs = set(job_ids)
    rows = db.execute(
        text(
            "SELECT b.batch_id, b.cedant_code, c.cedant_name, b.dataset_type, "
            "b.file_name, b.reporting_month, b.reporting_year, b.uploaded_at, "
            "t.table_id, t.sheet_name, t.error_message "
            f"FROM {webos_table('upload_table')} t "
            f"JOIN {webos_table('upload_batch')} b ON b.batch_id = t.batch_id "
            f"LEFT JOIN {webos_table('oscedant_code')} c ON c.cedant_code = b.cedant_code "
            "WHERE b.uploaded_by = :session_id "
            "AND t.status = 'needs_review' "
            "ORDER BY b.batch_id DESC, t.sheet_index"
        ),
        {"session_id": session_id},
    ).mappings()
    jobs = (
        db.query(UploadJob)
        .filter(
            UploadJob.id.in_(requested_jobs),
            UploadJob.session_id == session_id,
        )
        .all()
    )
    grouped: dict[int, list[dict]] = defaultdict(list)
    for job in jobs:
        job_type = (
            "INFOPACK"
            if _normalize_field_name(job.tipe_data) in {"infopack", "info_pack"}
            else "OS CEDANT"
        )
        candidates = [
            row
            for row in rows
            if str(row.get("file_name") or "").casefold()
            == str(job.file_name or "").casefold()
            and int(row.get("reporting_month") or 0) == int(job.bulan or 0)
            and int(row.get("reporting_year") or 0) == int(job.tahun or 0)
            and str(row.get("dataset_type") or "").strip().upper() == job_type
        ]
        if not candidates:
            continue
        batch_timestamp = min(
            candidates,
            key=lambda row: (
                abs((row["uploaded_at"] - job.created_at).total_seconds())
                if row.get("uploaded_at") is not None and job.created_at is not None
                else float("inf"),
                -int(row["batch_id"]),
            ),
        )["batch_id"]
        for row in candidates:
            if int(row["batch_id"]) != int(batch_timestamp):
                continue
            grouped[int(job.id)].append(
                {
                    "table_id": int(row["table_id"]),
                    "sheet_name": row["sheet_name"],
                    "error_message": row["error_message"],
                }
            )
    return dict(grouped)


# ═══════════════════════════════════════════════════════════
# DELETE /api/master/activity-log/files/{job_id}
# ═══════════════════════════════════════════════════════════

@router.delete("/library/{job_id}", include_in_schema=False)
@router.delete(
    "/activity-log/files/{job_id}",
    summary="Hapus file dari Activity Log",
)
def delete_activity_log_file(
    job_id: int,
    db: Session = Depends(get_db), session_id: str = Depends(get_session_id),
):
    """Menghapus riwayat file beserta data Master dan arsip terkait."""
    if not _optional_table_exists(db, "osc_upload_jobs", schema="public"):
        batch = db.execute(
            text(
                "SELECT batch_id, cedant_code, dataset_type, file_name, "
                "reporting_month, reporting_year "
                f"FROM {webos_table('upload_batch')} "
                "WHERE batch_id = :batch_id AND uploaded_by = :session_id"
            ),
            {"batch_id": job_id, "session_id": session_id},
        ).mappings().first()
        if not batch:
            raise HTTPException(status_code=404, detail="Batch upload tidak ditemukan")

        table_ids = db.execute(
            text(f"SELECT table_id FROM {webos_table('upload_table')} WHERE batch_id = :batch_id"),
            {"batch_id": job_id},
        ).scalars().all()
        for archive_table_id in sorted(int(t) for t in table_ids):
            detach_header_archive(db, archive_table_id)
        deleted = 0
        short_name = db.execute(
            text(
                f"SELECT cedant_short_name FROM {webos_table('oscedant_code')} "
                "WHERE cedant_code = :cedant_code"
            ),
            {"cedant_code": batch["cedant_code"]},
        ).scalar()
        if short_name and table_ids:
            res_table = result_table_name(str(short_name), str(batch["dataset_type"] or "OS CEDANT"))
            if _optional_table_exists(db, res_table, schema=RESULT_SCHEMA):
                preparer = text_identifier_preparer(db)
                deleted = db.execute(
                    text(
                        f"DELETE FROM {preparer.quote_schema(RESULT_SCHEMA)}.{preparer.quote(res_table)} "
                        "WHERE upload_table_id = ANY(:table_ids)"
                    ),
                    {"table_ids": [int(t) for t in table_ids]},
                ).rowcount or 0
        if table_ids:
            db.execute(
                text(
                    f"DELETE FROM {webos_table('raw_rows')} "
                    "WHERE table_id = ANY(:table_ids)"
                ),
                {"table_ids": [int(t) for t in table_ids]},
            )
            db.execute(
                text(f"DELETE FROM {webos_table('header_library')} WHERE table_id = ANY(:table_ids)"),
                {"table_ids": [int(t) for t in table_ids]},
            )
        db.execute(
            text(f"DELETE FROM {webos_table('upload_table')} WHERE batch_id = :batch_id"),
            {"batch_id": job_id},
        )
        db.execute(
            text(f"DELETE FROM {webos_table('upload_batch')} WHERE batch_id = :batch_id"),
            {"batch_id": job_id},
        )
        db.commit()
        return {"message": f"File '{batch['file_name']}' dihapus.", "rows_deleted": deleted}

    job = db.query(UploadJob).filter(UploadJob.id == job_id, UploadJob.session_id == session_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job tidak ditemukan")

    table = _target_table(job.tipe_data or "")
    detected = _detect_file_name(job.file_name or "")
    deleted = 0
    if detected and _legacy_master_table_usable(db, table, schema=MASTER_SCHEMA):
        deleted = db.execute(
            text(
                f"DELETE FROM {_qualified_master_table(table)} "
                "WHERE file_name = :fn AND month = :m AND year = :y"
            ),
            {"fn": detected, "m": job.bulan, "y": job.tahun},
        ).rowcount or 0

    if _legacy_master_table_usable(db, "master_scanned_schemas"):
        db.query(ScannedSchema).filter(ScannedSchema.job_id == job_id).delete(synchronize_session=False)

    batch_rows = db.execute(
        text(
            f"SELECT batch_id, cedant_code, dataset_type FROM {webos_table('upload_batch')} "
            "WHERE uploaded_by = :session_id AND file_name = :file_name "
            "AND reporting_month = :month AND reporting_year = :year"
        ),
        {
            "session_id": session_id,
            "file_name": job.file_name,
            "month": int(job.bulan),
            "year": int(job.tahun),
        },
    ).mappings().all()
    if batch_rows:
        batch_ids = [int(b["batch_id"]) for b in batch_rows]
        table_ids = db.execute(
            text(
                f"SELECT table_id FROM {webos_table('upload_table')} "
                "WHERE batch_id = ANY(:batch_ids)"
            ),
            {"batch_ids": batch_ids},
        ).scalars().all()
        if table_ids:
            int_table_ids = [int(t) for t in table_ids]
            for archive_table_id in sorted(int_table_ids):
                detach_header_archive(db, archive_table_id)
            preparer = text_identifier_preparer(db)
            seen_result_tables: set[str] = set()
            for b in batch_rows:
                short_name = db.execute(
                    text(
                        f"SELECT cedant_short_name FROM {webos_table('oscedant_code')} "
                        "WHERE cedant_code = :code"
                    ),
                    {"code": b["cedant_code"]},
                ).scalar_one_or_none()
                if not short_name:
                    continue
                res_table = (
                    infopack_result_table_name(short_name)
                    if str(b.get("dataset_type") or "").strip().upper() == "INFOPACK"
                    else result_table_name(short_name)
                )
                if res_table in seen_result_tables:
                    continue
                seen_result_tables.add(res_table)
                if _optional_table_exists(db, res_table, schema=RESULT_SCHEMA):
                    quoted_res = f"{preparer.quote_schema(RESULT_SCHEMA)}.{preparer.quote(res_table)}"
                    deleted += db.execute(
                        text(f"DELETE FROM {quoted_res} WHERE upload_table_id = ANY(:table_ids)"),
                        {"table_ids": int_table_ids},
                    ).rowcount or 0
            db.execute(
                text(f"DELETE FROM {webos_table('raw_rows')} WHERE table_id = ANY(:table_ids)"),
                {"table_ids": int_table_ids},
            )
            db.execute(
                text(f"DELETE FROM {webos_table('header_library')} WHERE table_id = ANY(:table_ids)"),
                {"table_ids": int_table_ids},
            )
            db.execute(
                text(f"DELETE FROM {webos_table('upload_table')} WHERE batch_id = ANY(:batch_ids)"),
                {"batch_ids": batch_ids},
            )
        db.execute(
            text(f"DELETE FROM {webos_table('upload_batch')} WHERE batch_id = ANY(:batch_ids)"),
            {"batch_ids": batch_ids},
        )

    db.delete(job)
    db.commit()
    return {"message": f"File '{job.file_name}' dihapus.", "rows_deleted": deleted}


# ═══════════════════════════════════════════════════════════
# GET /api/master/export
# ═══════════════════════════════════════════════════════════

@router.get("/export", summary="Export Master data sebagai Excel")
def export_master_excel(
    session_id: str           = Depends(get_session_id),
    tipe_data:  Optional[str] = Query(None),
    source_results: bool = Query(False),
    cedant:     Optional[str] = Query(None),
    db:         Session       = Depends(get_db),
):
    """Mengekspor data Master terfilter menjadi workbook Excel yang siap diunduh."""
    import openpyxl
    from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    table = _target_table(tipe_data or "")
    is_infopack = table == INFOPACK_TABLE
    cols = _columns_for(table)

    if source_results or not _legacy_master_table_usable(db, table):
        fallback_data = _read_master_data_from_result_tables(
            db,
            is_infopack=is_infopack,
            cedant=cedant,
            search=None,
            skip=0,
            limit=50000,
        )
        rows = [item["row_data"] for item in fallback_data["rows"]]
    else:
        where, params = [], {}
        if cedant:
            where.append("cedant_code = :cedant")
            params["cedant"] = cedant
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""

        rows = db.execute(
            text(
                f"SELECT id, {', '.join(cols)} FROM {_qualified_master_table(table)}"
                f"{where_sql} ORDER BY id ASC"
            ),
            params,
        ).mappings().all()

    if is_infopack:
        META_COLS = [
            "No", "Cedant", "Cedant Name", "Loss Ref", "Class Code", "DOL", "Gross", "Surplus O/S", "QS O/S",
            "Title", "Value", "Row Index", "Month", "Year", "File Name", "Sheet Name",
        ]
        excel_rows = []
        for i, row in enumerate(rows, 1):
            dol_val = row.get("dol")
            excel_rows.append({
                "No": i,
                "Cedant": row.get("cedant_code") or "",
                "Class Code": row.get("class_code") or "",
                "DOL": dol_val.strftime("%d/%m/%Y") if hasattr(dol_val,"strftime") else str(dol_val or ""),
                "Cedant Name": row.get("cedant_name") or "",
                "Loss Ref": row.get("loss_ref") or "",
                "Gross": row.get("gross"),
                "Surplus O/S": row.get("surplus_outstanding"),
                "QS O/S": row.get("qs_outstanding"),
                "Title": row.get("title") or "",
                "Value": row.get("value") or "",
                "Row Index": row.get("row_index") if row.get("row_index") is not None else "",
                "Month": row.get("month") or "",
                "Year": row.get("year") or "",
                "File Name": row.get("file_name") or "",
                "Sheet Name": row.get("sheet_name") or "",
            })
    else:
        META_COLS = ["No", "Cedant", "Cedant Name", "Doc No", "Class Code", "DOL", "Outstanding",
                     "Currency", "Month", "Year", "File Name", "Sheet Name"]
        excel_rows = []
        for i, r in enumerate(rows, 1):
            dol_val = r.get("dol")
            excel_rows.append({
                "No": i, "Cedant": r.get("cedant_code") or "", "Cedant Name": r.get("cedant_name") or "", "Doc No": r.get("doc_no") or "", "Class Code": r.get("class_code") or "",
                "DOL": dol_val.strftime("%d/%m/%Y") if hasattr(dol_val,"strftime") else str(dol_val or ""),
                "Outstanding": r.get("outstanding"), "Currency": r.get("currency") or "",
                "Month": r.get("month") or "", "Year": r.get("year") or "",
                "File Name": r.get("file_name") or "", "Sheet Name": r.get("sheet_name") or "",
            })

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Master Data"

    TEAL = "1E6E6E"; TEAL_LIGHT = "E6F4F4"
    GRAY_BORDER = Side(style="thin", color="D1D5DB")
    THIN_BORDER = Border(left=GRAY_BORDER, right=GRAY_BORDER, top=GRAY_BORDER, bottom=GRAY_BORDER)
    HEADER_FILL = PatternFill("solid", fgColor=TEAL)
    HEADER_FONT = Font(bold=True, color="FFFFFF", size=10)
    HEADER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ALT_FILL = PatternFill("solid", fgColor=TEAL_LIGHT)
    NORMAL_FILL = PatternFill("solid", fgColor="FFFFFF")
    NUM_ALIGN = Alignment(horizontal="right", vertical="center")
    DATA_ALIGN = Alignment(vertical="center")

    ws.merge_cells(f"A1:{get_column_letter(len(META_COLS))}1")
    tc = ws["A1"]
    tc.value = f"Master {tipe_data or 'Data'}" + (f" — {cedant}" if cedant else "")
    tc.font = Font(bold=True, size=13, color=TEAL)
    tc.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    for ci, col in enumerate(META_COLS, 1):
        c = ws.cell(row=2, column=ci, value=col)
        c.fill = HEADER_FILL; c.font = HEADER_FONT
        c.alignment = HEADER_ALIGN; c.border = THIN_BORDER
    ws.row_dimensions[2].height = 22

    NUMERIC_COLS = {"Outstanding", "Value", "Gross", "TSI"}
    CENTER_COLS  = {"No", "Month", "Year", "Row Index"}

    for ri, row_dict in enumerate(excel_rows, 3):
        fill = ALT_FILL if ri % 2 == 0 else NORMAL_FILL
        for ci, col in enumerate(META_COLS, 1):
            val = row_dict.get(col, "")
            cell = ws.cell(row=ri, column=ci, value=val)
            cell.fill = fill; cell.border = THIN_BORDER
            if col in CENTER_COLS:
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif col in NUMERIC_COLS:
                try:
                    num = float(str(val).replace(",", "").replace(" ", ""))
                    cell.value = num; cell.number_format = "#,##0.00"; cell.alignment = NUM_ALIGN
                except (ValueError, TypeError):
                    cell.alignment = DATA_ALIGN
            else:
                cell.alignment = DATA_ALIGN

    COL_WIDTHS = {"No": 6, "Cedant": 28, "Doc No": 30, "DOL": 14, "Outstanding": 18,
                  "Currency": 10, "Month": 8, "Year": 8, "File Name": 32, "Sheet Name": 22,
                  "Class Code": 18, "Title": 36, "Value": 18, "Row Index": 10}
    for ci, col in enumerate(META_COLS, 1):
        ws.column_dimensions[get_column_letter(ci)].width = COL_WIDTHS.get(col, 15)

    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:{get_column_letter(len(META_COLS))}2"

    ws_info = wb.create_sheet("Info")
    ws_info["A1"] = "Export Info"
    ws_info["A1"].font = Font(bold=True, size=12)
    for i, (k, v) in enumerate([
        ("Tipe Data", tipe_data or "Semua"), ("Cedant", cedant or "Semua"),
        ("Total Baris", len(excel_rows)), ("Diekspor", datetime.now().strftime("%d/%m/%Y %H:%M:%S")),
    ], 2):
        ws_info.cell(row=i, column=1, value=k).font = Font(bold=True)
        ws_info.cell(row=i, column=2, value=v)
    ws_info.column_dimensions["A"].width = 18
    ws_info.column_dimensions["B"].width = 30

    buf = BytesIO()
    wb.save(buf); buf.seek(0)

    safe_tipe   = (tipe_data or "all").replace(" ", "_")
    safe_cedant = f"_{cedant.replace(' ', '_')}" if cedant else ""
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="master_{safe_tipe}{safe_cedant}.xlsx"'},
    )


# ═══════════════════════════════════════════════════════════
# Serialization helpers
# ═══════════════════════════════════════════════════════════

def _upload_job_to_dict(j: UploadJob) -> dict:
    """Mengubah model UploadJob menjadi objek respons API."""
    return {
        "id": j.id, "bulan": j.bulan, "tahun": j.tahun, "tipe_data": j.tipe_data,
        "cedant": j.cedant, "primary_key_col": j.primary_key_col,
        "file_name": j.file_name, "sheet_name": j.sheet_name, "status": j.status,
        "total_rows": j.total_rows, "rows_appended": j.rows_appended,
        "rows_skipped": j.rows_skipped, "error_message": j.error_message,
        "created_at": j.created_at.isoformat() if j.created_at else None,
    }


def _library_entry(
    j: UploadJob,
    pending_sheets: Optional[list[dict]] = None,
) -> dict:
    """Membentuk objek respons Library dari job upload dan sheet pending-nya."""
    return {
        "id": j.id, "file_name": j.file_name, "tipe_data": j.tipe_data,
        "cedant": j.cedant, "bulan": j.bulan, "tahun": j.tahun,
        "sheet_name": j.sheet_name, "primary_key_col": j.primary_key_col,
        "status": j.status, "total_rows": j.total_rows or 0,
        "rows_appended": j.rows_appended or 0, "rows_skipped": j.rows_skipped or 0,
        "error_message": j.error_message,
        "created_at": j.created_at.isoformat() if j.created_at else None,
        "pending_sheets": pending_sheets or [],
    }


@router.get("/correction-classes", summary="Kode kelas internal untuk koreksi Master")
def correction_classes(db: Session = Depends(get_db), session_id: str = Depends(get_session_id)):
    rows=db.execute(text(f"SELECT DISTINCT BTRIM(class_code) AS class_code, BTRIM(class_name) AS class_name FROM {webos_table('master_class_code')} WHERE NULLIF(BTRIM(class_code),'') IS NOT NULL ORDER BY class_code")).mappings().all()
    return {"classes":[dict(r) for r in rows]}


def _correct_master_data(payload, db, session_id, apply):
    from ..services.master_corrections import correct
    try:
        result=correct(db,payload,actor=str(session_id),audit_schema=WEBOS_SCHEMA,apply=apply,
            list_tables=_list_webos_result_tables,columns=_result_table_columns,
            mapping=_master_result_field_map,schema=RESULT_SCHEMA,class_table=webos_table('master_class_code'))
        if apply: db.commit()
        return result
    except Exception:
        db.rollback()
        raise


@router.post("/data/correction-preview", summary="Preview koreksi Class Code atau DOL")
def preview_master_correction(payload: dict = Body(...), db: Session = Depends(get_db), session_id: str = Depends(get_session_id)):
    return _correct_master_data(payload,db,session_id,False)


@router.post("/data/correction-apply", summary="Simpan koreksi setelah preview")
def apply_master_correction(payload: dict = Body(...), db: Session = Depends(get_db), session_id: str = Depends(get_session_id)):
    return _correct_master_data(payload,db,session_id,True)
