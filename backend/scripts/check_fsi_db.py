"""
100% READ-ONLY pre-flight scanner untuk PostgreSQL fsi_db.
Koneksi dibuka dengan readonly=True sehingga secara teknis tidak dapat
mengubah, membuat, atau menghapus data/tabel apa pun di fsi_db.

Jalankan:
    python scripts/check_fsi_db.py
"""
import os
import sys
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")

REQUIRED_TABLES = [
    ("EXTERNAL_SHARED", "public",     "users"),
    ("EXTERNAL_READ",   "clickhouse", "oscln"),
    ("EXTERNAL_READ",   "clickhouse", "treaty"),
    ("CORE_WEBOS",      "public",     "webos_master_oscedant_code"),
    ("CORE_WEBOS",      "public",     "webos_master_class_code"),
    ("CORE_WEBOS",      "public",     "webos_master_field"),
    ("CORE_WEBOS",      "public",     "webos_master_mapping_column_cedant"),
    ("CORE_WEBOS",      "public",     "webos_master_mapping_column_infopack"),
    ("CORE_WEBOS",      "public",     "webos_upload_batch"),
    ("CORE_WEBOS",      "public",     "webos_upload_table"),
    ("CORE_WEBOS",      "public",     "webos_header_library"),
    ("CORE_WEBOS",      "public",     "webos_raw_rows"),
    ("CORE_WEBOS",      "public",     "webos_upload_data_range"),
    ("CORE_WEBOS",      "public",     "webos_data_correction"),
    ("APP_OSC",         "public",     "osc_upload_jobs"),
    ("APP_OSC",         "public",     "osc_comparison_jobs"),
    ("APP_OSC",         "public",     "osc_comparison_results"),
    ("APP_OSC",         "public",     "osc_oscln_snapshots"),
    ("APP_OSC",         "public",     "osc_oscln_rows"),
]

USER_REQUIRED_COLS = [
    "id", "username", "email", "hashed_password", "fullname",
    "role_code", "is_active", "folder_id", "oauth_token_path",
    "created_at", "updated_at", "last_login_at",
]

CRITICAL_COLS = [
    ("public", "webos_upload_batch",   "treaty_type"),
    ("public", "webos_upload_batch",   "storage_path"),
    ("public", "webos_upload_batch",   "file_hash"),
    ("public", "webos_upload_table",   "header_start_row"),
    ("public", "webos_upload_table",   "header_end_row"),
    ("public", "webos_upload_table",   "header_review_required"),
    ("public", "webos_upload_table",   "header_source_table_id"),
    ("public", "webos_header_library", "source_column_index"),
    ("public", "osc_comparison_jobs",  "tipe_data"),
    ("public", "osc_comparison_jobs",  "summary_json"),
]


def connect_readonly(database_name: str):
    host = (os.getenv("FSI_DB_HOST") or os.getenv("DB_HOST") or "localhost").strip()
    port = int((os.getenv("FSI_DB_PORT") or os.getenv("DB_PORT") or "5432").strip())
    user = (os.getenv("FSI_DB_USERNAME") or os.getenv("DB_USERNAME") or "").strip()
    password = os.getenv("FSI_DB_PASSWORD") or os.getenv("DB_PASSWORD") or ""
    conn = psycopg2.connect(
        host=host,
        port=port,
        dbname=database_name,
        user=user,
        password=password,
        connect_timeout=10,
        application_name="OSClaims-Preflight-ReadOnly",
    )
    conn.set_session(readonly=True, autocommit=True)
    return conn


def main():
    target_db = (os.getenv("FSI_DB_DATABASE") or os.getenv("DB_DATABASE") or "fsi_db").strip()
    print(f"=== PRE-FLIGHT READ-ONLY AUDIT: {target_db} ===")
    try:
        conn = connect_readonly(target_db)
    except Exception as exc:
        print(f"[GAGAL KONEKSI] Tidak dapat terhubung ke database '{target_db}': {exc}")
        sys.exit(1)

    with conn, conn.cursor() as cur:
        cur.execute("""
            SELECT
                current_database(),
                current_user,
                has_schema_privilege(current_user, 'public', 'USAGE'),
                has_schema_privilege(current_user, 'public', 'CREATE'),
                EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'clickhouse'),
                CASE WHEN EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'clickhouse')
                     THEN has_schema_privilege(current_user, 'clickhouse', 'USAGE')
                     ELSE FALSE END
        """)
        db_name, db_user, pub_use, pub_create, ch_exists, ch_use = cur.fetchone()
        print(f"[OK] Terhubung ke DB='{db_name}' sebagai user='{db_user}'")
        print(f"     Privileges -> public(USAGE={pub_use}, CREATE={pub_create}), clickhouse(EXISTS={ch_exists}, USAGE={ch_use})\n")

        print("--- 1. STATUS TABEL WAJIB ---")
        missing_webos = []
        missing_osc = []
        missing_ext = []
        for cat, schema, tbl in REQUIRED_TABLES:
            cur.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_schema = %s AND table_name = %s AND table_type = 'BASE TABLE'
                )
            """, (schema, tbl))
            exists = cur.fetchone()[0]
            count_str = "-"
            if exists:
                try:
                    cur.execute(f'SELECT COUNT(*) FROM "{schema}"."{tbl}"')
                    count_str = f"{cur.fetchone()[0]:,} rows"
                except Exception as exc:
                    count_str = f"ERR: {str(exc).splitlines()[0]}"
            status = "EXISTS " if exists else "MISSING"
            print(f"  [{status}] {cat:<15} {schema}.{tbl:<42} ({count_str})")
            if not exists:
                if cat.startswith("EXTERNAL"):
                    missing_ext.append(f"{schema}.{tbl}")
                elif cat == "CORE_WEBOS":
                    missing_webos.append(f"{schema}.{tbl}")
                else:
                    missing_osc.append(f"{schema}.{tbl}")

        print("\n--- 2. VERIFIKASI KOLOM public.users ---")
        cur.execute("""
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'users'
        """)
        user_cols = {r[0] for r in cur.fetchall()}
        missing_user_cols = [c for c in USER_REQUIRED_COLS if c not in user_cols]
        if not missing_user_cols:
            print("  [OK] Semua 12 kolom wajib public.users tersedia.")
        else:
            print(f"  [PERHATIAN] Kolom public.users yang kurang: {', '.join(missing_user_cols)}")

        print("\n--- 3. VERIFIKASI KOLOM TAMBAHAN (webos_* & osc_*) ---")
        for schema, tbl, col in CRITICAL_COLS:
            cur.execute("""
                SELECT data_type, character_maximum_length
                FROM information_schema.columns
                WHERE table_schema = %s AND table_name = %s AND column_name = %s
            """, (schema, tbl, col))
            row = cur.fetchone()
            if row:
                dtype, maxlen = row
                extra = f"{dtype}({maxlen})" if maxlen else dtype
                print(f"  [OK]      {tbl}.{col:<26} -> {extra}")
            else:
                print(f"  [MISSING] {tbl}.{col:<26}")

        print("\n--- 4. TABEL DINAMIS webos_claim_* YANG SUDAH ADA ---")
        cur.execute("""
            SELECT table_schema, table_name
            FROM information_schema.tables
            WHERE table_type = 'BASE TABLE'
              AND (table_name LIKE 'webos\\_claim\\_cedant\\_%' ESCAPE '\\'
                   OR table_name LIKE 'webos\\_claim\\_infopack\\_%' ESCAPE '\\')
            ORDER BY table_schema, table_name
        """)
        dyn_tables = cur.fetchall()
        if not dyn_tables:
            print("  (Belum ada tabel webos_claim_cedant_* / webos_claim_infopack_* di fsi_db)")
        else:
            for s, t in dyn_tables:
                cur.execute(f'SELECT COUNT(*) FROM "{s}"."{t}"')
                cnt = cur.fetchone()[0]
                print(f"  [EXISTS]  {s}.{t} ({cnt:,} rows)")

        print("\n=== RINGKASAN REKOMENDASI ===")
        if missing_ext:
            print(f"  [BLOCKER] Tabel sistem/eksternal hilang: {', '.join(missing_ext)}")
        else:
            print("  [OK] Semua tabel eksternal/shared (users, oscln, treaty) sudah tersedia.")
        if missing_webos or missing_osc:
            print(f"  [PERLU INIT] {len(missing_webos)} tabel CORE_WEBOS dan {len(missing_osc)} tabel APP_OSC belum ada.")
            print("               Jalankan: scripts/sql/02_init_webos_and_osc_fsi_db.sql (100% aman, IF NOT EXISTS).")
        else:
            print("  [OK] Semua tabel CORE_WEBOS dan APP_OSC sudah ada.")


if __name__ == "__main__":
    main()
