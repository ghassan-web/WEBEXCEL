-- Optional one-time migration for the public schema used in the current setup.
-- The application uses its configured WEBOS_SCHEMA and runs equivalent DDL when needed.
-- Existing uploads keep NULL and continue owning their existing header rows.
BEGIN;
ALTER TABLE public.webos_upload_table
ADD COLUMN IF NOT EXISTS header_source_table_id BIGINT
REFERENCES public.webos_upload_table(table_id) ON DELETE RESTRICT;
COMMIT;
