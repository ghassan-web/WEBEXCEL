-- Additive schema support only. The InfoPack backend also adds missing columns on use.
ALTER TABLE public.webos_upload_table
    ADD COLUMN IF NOT EXISTS header_start_row INTEGER,
    ADD COLUMN IF NOT EXISTS header_end_row INTEGER,
    ADD COLUMN IF NOT EXISTS header_review_required BOOLEAN DEFAULT FALSE;
