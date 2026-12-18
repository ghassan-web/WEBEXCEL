-- ==============================================================================
-- 01_preflight_audit_fsi_db.sql
-- 100% READ-ONLY AUDIT SCRIPT untuk PostgreSQL fsi_db
--
-- Tujuan:
--   Jalankan script ini TERLEBIH DAHULU di fsi_db sebelum mengeksekusi DDL apa pun.
--   Script ini HANYA menjalankan SELECT untuk memeriksa:
--     1. Keberadaan & kelengkapan kolom tabel existing (public.users, clickhouse.oscln, clickhouse.treaty)
--     2. Status tabel OS Claims (11 tabel public.webos_* dan 6 tabel public.osc_*)
--     3. Kelengkapan kolom tambahan pada tabel webos_* & osc_* yang sudah ada
--     4. Daftar tabel dinamis hasil per-cedant (public.webos_claim_cedant_* / webos_claim_infopack_*)
--     5. Hak akses (privileges) user database aktif pada schema public & clickhouse
-- ==============================================================================

-- 1. Info sesi & hak akses dasar user aktif
SELECT
    current_database() AS active_database,
    current_user AS active_user,
    has_schema_privilege(current_user, 'public', 'USAGE') AS public_usage,
    has_schema_privilege(current_user, 'public', 'CREATE') AS public_create,
    EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'clickhouse') AS clickhouse_schema_exists,
    CASE
        WHEN EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = 'clickhouse')
        THEN has_schema_privilege(current_user, 'clickhouse', 'USAGE')
        ELSE FALSE
    END AS clickhouse_usage;

-- 2. Audit status keberadaan seluruh tabel wajib (External/Shared, Core webos_*, App osc_*)
WITH required_tables(category, table_schema, table_name, action_if_missing) AS (
    VALUES
        -- External / Shared (JANGAN DIBIKIN ULANG)
        ('EXTERNAL_SHARED', 'public',     'users',                                  'DO NOT RECREATE - Harus sudah ada dari Portal Utama'),
        ('EXTERNAL_READ',   'clickhouse', 'oscln',                                  'DO NOT RECREATE - Harus sudah ada di clickhouse'),
        ('EXTERNAL_READ',   'clickhouse', 'treaty',                                 'DO NOT RECREATE - Harus sudah ada di clickhouse (untuk InfoPack)'),
        -- Core OS Claims Metadata / Staging / Archive (11 tabel)
        ('CORE_WEBOS',      'public',     'webos_master_oscedant_code',             'CREATE via 02_init_webos_and_osc_fsi_db.sql + migrate data dari test_db'),
        ('CORE_WEBOS',      'public',     'webos_master_class_code',                'CREATE via 02_init_webos_and_osc_fsi_db.sql + migrate data dari test_db'),
        ('CORE_WEBOS',      'public',     'webos_master_field',                     'CREATE via 02_init_webos_and_osc_fsi_db.sql (auto-seed default)'),
        ('CORE_WEBOS',      'public',     'webos_master_mapping_column_cedant',     'CREATE via 02_init_webos_and_osc_fsi_db.sql + migrate data dari test_db'),
        ('CORE_WEBOS',      'public',     'webos_master_mapping_column_infopack',   'CREATE via 02_init_webos_and_osc_fsi_db.sql + migrate data dari test_db'),
        ('CORE_WEBOS',      'public',     'webos_upload_batch',                     'CREATE via 02_init_webos_and_osc_fsi_db.sql'),
        ('CORE_WEBOS',      'public',     'webos_upload_table',                     'CREATE via 02_init_webos_and_osc_fsi_db.sql'),
        ('CORE_WEBOS',      'public',     'webos_header_library',                   'CREATE via 02_init_webos_and_osc_fsi_db.sql'),
        ('CORE_WEBOS',      'public',     'webos_raw_rows',                         'CREATE via 02_init_webos_and_osc_fsi_db.sql'),
        ('CORE_WEBOS',      'public',     'webos_upload_data_range',                'CREATE via 02_init_webos_and_osc_fsi_db.sql'),
        ('CORE_WEBOS',      'public',     'webos_data_correction',                  'CREATE via 02_init_webos_and_osc_fsi_db.sql'),
        -- OS Claims Alembic App Tables (5 tabel + version table)
        ('APP_OSC',         'public',     'osc_alembic_version',                    'CREATE via alembic upgrade head'),
        ('APP_OSC',         'public',     'osc_upload_jobs',                        'CREATE via alembic upgrade head / 02_init'),
        ('APP_OSC',         'public',     'osc_comparison_jobs',                    'CREATE via alembic upgrade head / 02_init'),
        ('APP_OSC',         'public',     'osc_comparison_results',                 'CREATE via alembic upgrade head / 02_init'),
        ('APP_OSC',         'public',     'osc_oscln_snapshots',                    'CREATE via alembic upgrade head / 02_init'),
        ('APP_OSC',         'public',     'osc_oscln_rows',                         'CREATE via alembic upgrade head / 02_init')
)
SELECT
    r.category,
    r.table_schema,
    r.table_name,
    CASE WHEN t.table_name IS NOT NULL THEN 'EXISTS' ELSE 'MISSING' END AS status,
    CASE WHEN t.table_name IS NOT NULL THEN 'OK (tidak perlu dibuat ulang)' ELSE r.action_if_missing END AS recommendation
FROM required_tables r
LEFT JOIN information_schema.tables t
    ON t.table_schema = r.table_schema
   AND t.table_name = r.table_name
   AND t.table_type = 'BASE TABLE'
ORDER BY
    CASE r.category
        WHEN 'EXTERNAL_SHARED' THEN 1
        WHEN 'EXTERNAL_READ' THEN 2
        WHEN 'CORE_WEBOS' THEN 3
        ELSE 4
    END,
    r.table_name;

-- 3. Verifikasi 12 kolom wajib pada public.users (shared dengan Portal Utama)
WITH expected_user_cols(column_name) AS (
    VALUES
        ('id'), ('username'), ('email'), ('hashed_password'),
        ('fullname'), ('role_code'), ('is_active'), ('folder_id'),
        ('oauth_token_path'), ('created_at'), ('updated_at'), ('last_login_at')
)
SELECT
    e.column_name,
    CASE WHEN c.column_name IS NOT NULL THEN 'OK' ELSE 'MISSING' END AS status,
    c.data_type
FROM expected_user_cols e
LEFT JOIN information_schema.columns c
    ON c.table_schema = 'public'
   AND c.table_name = 'users'
   AND c.column_name = e.column_name
ORDER BY e.column_name;

-- 4. Verifikasi kolom penting pada clickhouse.oscln dan clickhouse.treaty
SELECT
    table_schema,
    table_name,
    column_name,
    data_type
FROM information_schema.columns
WHERE (table_schema = 'clickhouse' AND table_name = 'oscln'
       AND lower(column_name) IN (
           'cedant', 'cedant_code', 'broker', 'broker_code',
           'loss_ref', 'class', 'class_code', 'cob', 'loss_date', 'dol',
           'insured', 'currency', 'net', 'ourloss', 'os_rate',
           'os_year', 'os_month', 'tty5', 'os_doc', 'refcode', 'ref_code'
       ))
   OR (table_schema = 'clickhouse' AND table_name = 'treaty'
       AND lower(column_name) IN (
           'trt_code', 'trt_snd_shr', 'trt_name', 'trt_sname', 'trt_lname',
           'trt_desc', 'trt_description', 'trt_type', 'trt_subtype'
       ))
ORDER BY table_name, column_name;

-- 5. Audit kolom tambahan & ukuran kolom pada tabel webos_* dan osc_* yang mungkin sudah ada
WITH critical_columns(table_schema, table_name, column_name, expected_note) AS (
    VALUES
        ('public', 'webos_upload_batch',   'treaty_type',            'TEXT'),
        ('public', 'webos_upload_batch',   'storage_path',           'TEXT'),
        ('public', 'webos_upload_batch',   'file_hash',              'VARCHAR(64)'),
        ('public', 'webos_upload_table',   'header_start_row',       'INTEGER'),
        ('public', 'webos_upload_table',   'header_end_row',         'INTEGER'),
        ('public', 'webos_upload_table',   'header_review_required', 'BOOLEAN'),
        ('public', 'webos_upload_table',   'header_source_table_id', 'BIGINT FK'),
        ('public', 'webos_header_library', 'source_column_index',    'INTEGER NOT NULL'),
        ('public', 'osc_comparison_jobs',  'tipe_data',              'VARCHAR(255) - wajib >= 100 utk InfoPack'),
        ('public', 'osc_comparison_jobs',  'summary_json',           'TEXT (nullable)')
)
SELECT
    cc.table_name,
    cc.column_name,
    CASE WHEN c.column_name IS NOT NULL THEN 'EXISTS' ELSE 'MISSING' END AS status,
    c.data_type,
    c.character_maximum_length,
    cc.expected_note
FROM critical_columns cc
LEFT JOIN information_schema.columns c
    ON c.table_schema = cc.table_schema
   AND c.table_name = cc.table_name
   AND c.column_name = cc.column_name
ORDER BY cc.table_name, cc.column_name;

-- 6. Daftar tabel dinamis hasil per-cedant yang sudah ada di fsi_db (semua schema)
SELECT
    table_schema,
    table_name
FROM information_schema.tables
WHERE table_type = 'BASE TABLE'
  AND (
      table_name LIKE 'webos\_claim\_cedant\_%' ESCAPE '\'
      OR table_name LIKE 'webos\_claim\_infopack\_%' ESCAPE '\'
  )
ORDER BY table_schema, table_name;
