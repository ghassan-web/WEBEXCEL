# Status Arsitektur & Dokumentasi OS Claims Hub

**Diperbarui:** Desember 2026
**Target Database Production:** PostgreSQL Single-DB `fsi_db` (mendukung Dual-DB `test_db` + `fsi_db` untuk development)

---

## 1. Ringkasan Aplikasi

**OS Claims Hub** adalah modul web terintegrasi Portal Utama Indonesia Re untuk:
1. Ingest & pemetaan workbook Excel **OS Claim Cedant** dan **InfoPack** (multi-sheet, dukungan file ber-password, preview header & rentang data).
2. Pengelolaan versi **Mapping Rules** per cedant & dataset.
3. Konsolidasi & koreksi **Master Data** (beserta audit trail koreksi dan export Excel).
4. **OSCLN Reconciliation**: pencocokan langsung terhadap `clickhouse.oscln` dan `clickhouse.treaty` untuk 4 POV (`Internal -> OS Cedant`, `OS Cedant -> Internal`, `Internal -> InfoPack`, `InfoPack -> Internal`) dengan basis `Net`, `Our Loss`, atau `Keduanya`, penyimpanan hasil (**Update Data Matching**), riwayat per POV, dan unduhan laporan Excel 4 sheet.
5. Autentikasi **RS256 JWT + HttpOnly Cookie**, handoff token Portal Utama (`/?token=...`), dan **RBAC (`ADMIN` / `USER`)** berbasis `public.users`.

---

## 2. Autentikasi, Keamanan & RBAC

- **Mekanisme Sesi**: Cookie HttpOnly `indore_access` (path `/api`) dan `indore_refresh` (path `/api/auth`) bertanda tangan **RS256**, kompatibel penuh dengan Portal Utama Indonesia Re.
- **Alur Masuk**:
  - Login kredensial langsung (`POST /api/auth/login`) menggunakan username/email + password (`bcrypt`).
  - Token handoff Portal Utama (`/?token=...` -> `POST /api/auth/session`), dengan penghapusan otomatis query `?token=` dari address bar.
  - Refresh otomatis saat `401` (`POST /api/auth/refresh`).
- **Proteksi Keamanan**:
  - Anti-CSRF middleware `protect_cookie_requests` di `backend/app/main.py` memvalidasi header `Origin` terhadap `FRONTEND_ORIGINS` untuk seluruh request mutasi (`POST`/`PUT`/`PATCH`/`DELETE`).
  - Header keamanan (`X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`).
  - RBAC: endpoint `/api/auth/list`, `/api/auth/register`, dan `PUT /api/auth/{user_id}` dibatasi khusus role `ADMIN` (`require_admin`); menu **User Management** (`/users`) dilindungi `AdminRoute`.

---

## 3. Arsitektur Database (`fsi_db`)

### A. Tabel Existing / Shared di `fsi_db` (Tidak Dibuat Ulang)
- `public.users`: shared dengan Portal Utama (12 kolom ORM standar).
- `clickhouse.oscln`: sumber OSCLN internal (read-only).
- `clickhouse.treaty`: sumber share & tipe treaty untuk InfoPack matching (read-only).
- `public.ru_*` & `public.alembic_version`: milik modul `indonesiareETL` (tidak pernah disentuh).

### B. Tabel Core OS Claims (`public.webos_*`, 11 Tabel)
1. `public.webos_master_oscedant_code`: master kode, nama, dan short name cedant.
2. `public.webos_master_class_code`: master Class of Business (COB).
3. `public.webos_master_field`: katalog field target `OS CEDANT` dan `INFOPACK`.
4. `public.webos_master_mapping_column_cedant`: riwayat versi mapping kolom OS Cedant.
5. `public.webos_master_mapping_column_infopack`: riwayat versi mapping kolom InfoPack.
6. `public.webos_upload_batch`: metadata batch upload per file & periode (`treaty_type`, `storage_path`, `file_hash`).
7. `public.webos_upload_table`: status & batas header per sheet (`header_start_row`, `header_end_row`, `header_review_required`, `header_source_table_id`).
8. `public.webos_header_library`: arsip header asli (`source_column_index`) dan index kanonis (`column_index`), unique pada `(table_id, source_column_index)`.
9. `public.webos_raw_rows`: arsip nilai sel mentah per sheet.
10. `public.webos_upload_data_range`: rentang baris data terpilih per sheet.
11. `public.webos_data_correction`: audit log koreksi data Master.

### C. Tabel App Jobs & Matching (`public.osc_*`, 5 Tabel)
1. `public.osc_upload_jobs`: log riwayat upload untuk Overview & Activity Log.
2. `public.osc_comparison_jobs`: metadata job komparasi & hasil **Update Data Matching** (`tipe_data VARCHAR(255)`, `summary_json TEXT`).
3. `public.osc_comparison_results`: detail baris hasil matching/komparasi.
4. `public.osc_oscln_snapshots` & `public.osc_oscln_rows`: tabel kompatibilitas snapshot CSV OSCLN.

### D. Tabel Dinamis Per-Cedant (`public.webos_claim_*`)
- `public.webos_claim_cedant_<slug>` dan `public.webos_claim_infopack_<slug>` dibuat otomatis saat konfirmasi upload sheet dengan constraint unik `(upload_table_id, excel_row_number)`.

---

## 4. Ringkasan Endpoint Backend

| Prefix | Endpoint Utama |
|---|---|
| `/health`, `/` | Health check koneksi database utama & `fsi_db` |
| `/api/auth` | `POST /login`, `/session`, `/logout`, `/refresh`; `GET/PUT /profile`; `GET /me`; Admin: `GET /list`, `POST /register`, `PUT /{user_id}` |
| `/api/master` | `GET/POST /mappings`, `DELETE /mappings/{version}`, `POST /inspect`, `POST /prepare`, `GET /tables/{id}/mapping`, `POST /tables/{id}/confirm`, `POST /tables/{id}/skip`, `GET/POST /tables/{id}/header-preview`, `GET /data`, `GET /correction-classes`, `POST /data/correction-preview`, `POST /data/correction-apply`, `GET /jobs`, `GET/DELETE /activity-log/files`, `GET /activity-log/headers`, `GET /export` |
| `/api/oscln` | `GET /sources`, `GET /matching/fields`, `POST /matching/preview`, `POST /matching/save`, `GET /matching/history`, plus endpoint snapshot CSV legacy |
| `/api/compare` | `POST /sheets`, `POST /upload`, `GET /jobs`, `GET /jobs/{id}`, `GET /jobs/{id}/results`, `GET /jobs/{id}/download` (Excel 4 sheet untuk OSCLN Matching) |

---

## 5. Provisioning Database & Konfigurasi Single-DB `fsi_db`

Deploy ke `fsi_db` menggunakan **skrip SQL idempoten (tanpa perlu menjalankan Alembic)**:
1. `backend/scripts/sql/01_preflight_audit_fsi_db.sql`: audit read-only keberadaan tabel & kolom.
2. `backend/scripts/sql/02_init_webos_and_osc_fsi_db.sql`: inisiasi seluruh tabel `public.webos_*` dan `public.osc_*` secara aman (`IF NOT EXISTS`).
3. `backend/scripts/sql/03_sync_sequences_after_data_migration.sql`: sinkronisasi sequence ID setelah menyalin data dari `test_db`.

Konfigurasi `backend/.env` menggunakan format per-variabel (`DB_HOST`, `DB_PORT`, `DB_DATABASE`, `DB_SCHEMA`, `RESULT_SCHEMA`, `DB_USERNAME`, `DB_PASSWORD`). Untuk mode Single-DB `fsi_db`, cukup arahkan `DB_DATABASE=fsi_db` dan hapus/comment `FSI_DB_DATABASE` agar backend menggunakan 1 connection pool terpadu.
