-- ==============================================================================
-- 03_sync_sequences_after_data_migration.sql
-- Jalankan SETELAH menyalin data (pg_dump --data-only) dari test_db ke fsi_db
-- agar seluruh IDENTITY/SERIAL sequence selaras dengan MAX(id) terbaru dan
-- tidak memicu error duplicate key (UniqueViolation) saat insert baru.
--
-- TIDAK menyentuh public.users, public.ru_*, atau tabel milik modul lain.
-- ==============================================================================

DO $$
DECLARE
    rec RECORD;
    seq_name TEXT;
    max_val BIGINT;
BEGIN
    -- 1. Sinkronkan tabel statis webos_* dan osc_*
    FOR rec IN
        SELECT * FROM (
            VALUES
                ('public', 'webos_master_field',                    'field_id'),
                ('public', 'webos_master_mapping_column_cedant',    'mapping_id'),
                ('public', 'webos_master_mapping_column_infopack',  'mapping_id'),
                ('public', 'webos_upload_batch',                    'batch_id'),
                ('public', 'webos_upload_table',                    'table_id'),
                ('public', 'webos_header_library',                  'header_id'),
                ('public', 'webos_raw_rows',                        'id'),
                ('public', 'webos_data_correction',                 'correction_id'),
                ('public', 'osc_upload_jobs',                       'id'),
                ('public', 'osc_comparison_jobs',                   'id'),
                ('public', 'osc_comparison_results',                'id'),
                ('public', 'osc_oscln_snapshots',                   'id'),
                ('public', 'osc_oscln_rows',                        'id')
        ) AS t(tbl_schema, tbl_name, pk_col)
    LOOP
        IF EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = rec.tbl_schema AND table_name = rec.tbl_name
        ) THEN
            seq_name := pg_get_serial_sequence(format('%I.%I', rec.tbl_schema, rec.tbl_name), rec.pk_col);
            IF seq_name IS NOT NULL THEN
                EXECUTE format('SELECT COALESCE(MAX(%I), 0) FROM %I.%I', rec.pk_col, rec.tbl_schema, rec.tbl_name)
                    INTO max_val;
                IF max_val > 0 THEN
                    PERFORM setval(seq_name::regclass, max_val, true);
                ELSE
                    PERFORM setval(seq_name::regclass, 1, false);
                END IF;
            END IF;
        END IF;
    END LOOP;

    -- 2. Sinkronkan seluruh tabel dinamis hasil per-cedant (public.webos_claim_*)
    FOR rec IN
        SELECT table_schema AS tbl_schema, table_name AS tbl_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_type = 'BASE TABLE'
          AND (
              table_name LIKE 'webos\_claim\_cedant\_%' ESCAPE '\'
              OR table_name LIKE 'webos\_claim\_infopack\_%' ESCAPE '\'
          )
    LOOP
        seq_name := pg_get_serial_sequence(format('%I.%I', rec.tbl_schema, rec.tbl_name), 'id');
        IF seq_name IS NOT NULL THEN
            EXECUTE format('SELECT COALESCE(MAX(id), 0) FROM %I.%I', rec.tbl_schema, rec.tbl_name)
                INTO max_val;
            IF max_val > 0 THEN
                PERFORM setval(seq_name::regclass, max_val, true);
            ELSE
                PERFORM setval(seq_name::regclass, 1, false);
            END IF;
        END IF;
    END LOOP;
END $$;
