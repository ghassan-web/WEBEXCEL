# OS Claims Hub - Backend API

Layanan backend FastAPI untuk aplikasi OS Claims Hub (ingest workbook Excel OS Cedant & InfoPack, manajemen Mapping Rules, Master Data & koreksi data, OSCLN Reconciliation, serta autentikasi RS256 dan RBAC).

## 1. Persyaratan Sistem

- Python 3.11 atau lebih baru (teruji hingga Python 3.13)
- PostgreSQL 14+
- Akses jaringan ke server database PostgreSQL target (`fsi_db`)

## 2. Struktur Direktori & Daftar Ignore

Detail lengkap struktur direktori, status folder build/runtime (termasuk catatan `uploads/`), serta template `.dockerignore` tersedia di [STRUCTURE.md](STRUCTURE.md).

## 3. Setup Lokal (Development)

1. Masuk ke direktori `backend` dan aktifkan virtual environment:
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. Install dependensi:
   ```powershell
   pip install -r requirements.txt
   ```
3. Salin `.env.example` menjadi `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
4. Isi variabel pada `.env` (format per-variabel):
   - Database utama: `DB_HOST`, `DB_PORT`, `DB_DATABASE`, `DB_SCHEMA=public`, `RESULT_SCHEMA=public`, `DB_USERNAME`, `DB_PASSWORD`.
   - Jika development memakai database terpisah (`test_db` + `fsi_db`), aktifkan `FSI_DB_DATABASE=fsi_db`. Host, port, username, dan password otomatis mengikuti `DB_*`.
   - Autentikasi: isi `PRIVATE_KEY`, `PUBLIC_KEY`, dan `REFRESH_PRIVATE_KEY` (format PEM 1 baris dengan `\n` di dalam tanda kutip) yang sama dengan Portal Utama.
5. Jalankan server development:
   ```powershell
   uvicorn app.main:app --reload --port 8000
   ```
   - Health check: `http://localhost:8000/health`
   - Swagger UI: `http://localhost:8000/docs`

## 4. Konfigurasi Variabel Environment (`.env`)

| Variabel | Wajib | Keterangan |
|---|---|---|
| `DB_HOST`, `DB_PORT`, `DB_DATABASE` | Ya | Alamat server, port (default `5432`), dan nama database utama |
| `DB_USERNAME`, `DB_PASSWORD` | Ya | Kredensial user PostgreSQL |
| `DB_SCHEMA`, `RESULT_SCHEMA` | Ya | Schema tabel `webos_*` dan tabel hasil `webos_claim_*` (default `public`) |
| `FSI_DB_DATABASE` | Opsional | Hanya diisi saat development dual-DB. Hapus atau beri `#` saat deploy single-DB di `fsi_db` |
| `FSI_DB_SCHEMA`, `FSI_OSCLN_TABLE` | Ya | Lokasi tabel OSCLN internal read-only (default `clickhouse` dan `oscln`) |
| `FSI_TREATY_SCHEMA`, `FSI_TREATY_TABLE` | Ya | Lokasi tabel treaty read-only untuk InfoPack (default `clickhouse` dan `treaty`) |
| `FSI_TREATY_CODE_COLUMN`, `FSI_TREATY_SHARE_COLUMN` | Ya | Nama kolom kode dan share treaty (default `trt_code`, `trt_snd_shr`) |
| `EXCEL_PASSWORD` | Opsional | Password default jika file Excel terenkripsi |
| `PRIVATE_KEY`, `PUBLIC_KEY`, `REFRESH_PRIVATE_KEY` | Ya | Pasangan kunci RSA 2048-bit (harus identik dengan Portal Utama agar handoff `?token=` valid) |
| `ACCESS_TOKEN_EXPIRATION`, `REFRESH_TOKEN_EXPIRATION` | Ya | Masa berlaku token dalam detik (default `18000` dan `86400`) |
| `AUTH_COOKIE_SECURE` | Ya | `false` untuk HTTP lokal, wajib `true` pada HTTPS production |
| `AUTH_COOKIE_SAMESITE` | Ya | Default `lax` (gunakan `none` hanya jika frontend dan backend beda site di atas HTTPS) |
| `FRONTEND_ORIGINS` | Ya | Daftar origin frontend yang diizinkan untuk CORS & anti-CSRF, dipisahkan koma |

Catatan: Jangan pernah meng-commit file `.env`, kunci `.pem`/`.key`, atau file kredensial lainnya ke repository.

## 5. Panduan Deployment Production (Single-DB `fsi_db`, SQL-Only)

Deployment production menggunakan **single-DB `fsi_db`** dan **skrip SQL idempoten** (tidak perlu menjalankan Alembic).

### Langkah 1: Audit Read-Only di `fsi_db`
Jalankan skrip audit berikut pada database `fsi_db` (hanya `SELECT`, tidak mengubah data/struktur):
```sql
-- backend/scripts/sql/01_preflight_audit_fsi_db.sql
```
Pastikan:
- `public.users` (12 kolom standar Portal Utama), `clickhouse.oscln`, dan `clickhouse.treaty` berstatus `EXISTS`.
- User database memiliki izin `USAGE, CREATE` pada schema `public` serta `USAGE, SELECT` pada schema `clickhouse`.

### Langkah 2: Inisiasi Tabel Aplikasi di `fsi_db`
Jalankan skrip inisiasi idempoten berikut pada `fsi_db`:
```sql
-- backend/scripts/sql/02_init_webos_and_osc_fsi_db.sql
```
Karakteristik keamanan skrip ini:
- Hanya memakai `CREATE TABLE IF NOT EXISTS`, `ADD COLUMN IF NOT EXISTS`, dan `CREATE INDEX IF NOT EXISTS`.
- Tidak pernah menyentuh `public.users`, `public.ru_*`, `public.alembic_version`, `clickhouse.oscln`, maupun `clickhouse.treaty`.
- Tidak mengandung perintah `DROP` atau `TRUNCATE`.
- Membuat 11 tabel core `public.webos_*`, seed standar `public.webos_master_field`, dan 5 tabel aplikasi `public.osc_*`.

### Langkah 3: Migrasi Data dari `test_db` (Opsional)
Jika data master dan hasil upload dari `test_db` ikut dipindahkan ke `fsi_db`:
1. Export data tabel master dan upload dari `test_db` (urutan sesuai relasi foreign key) menggunakan `pg_dump --data-only --column-inserts --on-conflict-do-nothing`.
2. Export tabel dinamis `public.webos_claim_*` dengan `pg_dump --no-owner --no-privileges -t "public.webos_claim_*"`.
3. Restore ke `fsi_db`, lalu wajib jalankan skrip sinkronisasi sequence:
   ```sql
   -- backend/scripts/sql/03_sync_sequences_after_data_migration.sql
   ```

### Langkah 4: Konfigurasi `.env` Production (Single-DB)
Siapkan `backend/.env` di server dengan pola berikut:
```env
DB_HOST=<db_host>
DB_PORT=5432
DB_DATABASE=fsi_db
DB_SCHEMA=public
RESULT_SCHEMA=public
DB_USERNAME=<db_user>
DB_PASSWORD=<db_password>

# Biarkan FSI_DB_DATABASE tidak diset agar backend hanya membuka 1 connection pool
FSI_DB_SCHEMA=clickhouse
FSI_OSCLN_TABLE=oscln
FSI_TREATY_SCHEMA=clickhouse
FSI_TREATY_TABLE=treaty
FSI_TREATY_CODE_COLUMN=trt_code
FSI_TREATY_SHARE_COLUMN=trt_snd_shr

PRIVATE_KEY="<rsa_private_key_pem>"
PUBLIC_KEY="<rsa_public_key_pem>"
REFRESH_PRIVATE_KEY="<rsa_refresh_private_key_pem>"
ACCESS_TOKEN_EXPIRATION=18000
REFRESH_TOKEN_EXPIRATION=86400

AUTH_COOKIE_SECURE=true
AUTH_COOKIE_SAMESITE=lax
FRONTEND_ORIGINS="https://<frontend_domain>"
```

### Langkah 5: Persiapan Direktori & Menjalankan Server
1. Pastikan direktori `backend/uploads/infopack_sources` dapat ditulis (writable) oleh user service yang menjalankan aplikasi.
2. Jalankan Uvicorn di balik reverse proxy (Nginx/IIS) dengan HTTPS aktif:
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2 --proxy-headers
   ```
   Untuk Linux server, disarankan membungkus perintah tersebut ke dalam `systemd` service agar otomatis restart saat terjadi kendala.

### Langkah 6: Verifikasi Pasca-Deploy
1. Akses `GET /health` dan pastikan respons mengembalikan HTTP 200 dengan `"status": "healthy"`, `"database": "connected"`, dan `"fsi_database": "connected"`.
2. Uji login manual (`POST /api/auth/login`) serta handoff token Portal Utama (`POST /api/auth/session`).
3. Uji `GET /api/master/mappings`, `GET /api/oscln/sources`, `POST /api/oscln/matching/preview`, `POST /api/oscln/matching/save`, dan `GET /api/compare/jobs/{job_id}/download`.

## 6. Ringkasan Endpoint Utama

- **Health**: `GET /`, `GET /health`
- **Auth & RBAC (`/api/auth`)**: `POST /login`, `POST /session`, `POST /logout`, `POST /refresh`, `GET /profile`, `PUT /profile`, `GET /me`, serta endpoint khusus `ADMIN` (`GET /list`, `POST /register`, `PUT /{user_id}`)
- **Master & Upload (`/api/master`)**: `GET/POST/DELETE /mappings`, `POST /inspect`, `POST /prepare`, `GET/POST /tables/{table_id}/*`, `GET /data`, `GET /correction-classes`, `POST /data/correction-preview`, `POST /data/correction-apply`, `GET /jobs`, `GET/DELETE /activity-log/files`, `GET /activity-log/headers`, `GET /export`
- **OSCLN Reconciliation (`/api/oscln`)**: `GET /sources`, `GET /matching/fields`, `POST /matching/preview`, `POST /matching/save`, `GET /matching/history`
- **Compare & Download (`/api/compare`)**: `POST /sheets`, `POST /upload`, `GET /jobs`, `GET /jobs/{job_id}`, `GET /jobs/{job_id}/results`, `GET /jobs/{job_id}/download`
