# OS Claims Hub (Indonesia Re)

Aplikasi web terintegrasi Portal Utama untuk mengelola ingest & mapping file Excel **OS Claim Cedant** dan **InfoPack**, konsolidasi **Master Data** (dengan fitur koreksi massal), serta **OSCLN Reconciliation** langsung terhadap data internal (`clickhouse.oscln` & `clickhouse.treaty`).

## Dokumentasi & Panduan

- **Backend**: [backend/README.md](backend/README.md) | Struktur & Ignore: [backend/STRUCTURE.md](backend/STRUCTURE.md)
- **Frontend**: [frontend/README.md](frontend/README.md) | Struktur & Ignore: [frontend/STRUCTURE.md](frontend/STRUCTURE.md)
- **Arsitektur & Status**: [docs/CURRENT_STATUS.md](docs/CURRENT_STATUS.md)
- **Skrip SQL `fsi_db`**:
  - `backend/scripts/sql/01_preflight_audit_fsi_db.sql` (read-only audit)
  - `backend/scripts/sql/02_init_webos_and_osc_fsi_db.sql` (idempoten `IF NOT EXISTS`)
  - `backend/scripts/sql/03_sync_sequences_after_data_migration.sql` (sinkronisasi sequence)

## Teknologi

- **Frontend**: React 18, React Router v6, Vite, Tailwind CSS, Heroicons
- **Backend**: FastAPI, SQLAlchemy 2, PyJWT (RS256), bcrypt, pandas, openpyxl
- **Database**: PostgreSQL (`fsi_db` single-DB di production; mendukung dual-DB `test_db` + `fsi_db` di development)

## Menjalankan Secara Lokal

### 1. Backend
1. Masuk ke folder `backend` dan install dependensi:
   ```powershell
   cd backend
   pip install -r requirements.txt
   ```
2. Salin `backend/.env.example` menjadi `backend/.env`, lalu isi kredensial PostgreSQL per-variabel (`DB_HOST`, `DB_PORT`, `DB_DATABASE`, `DB_SCHEMA`, `RESULT_SCHEMA`, `DB_USERNAME`, `DB_PASSWORD`) serta kunci RSA (`PRIVATE_KEY`, `PUBLIC_KEY`, `REFRESH_PRIVATE_KEY`) dari Portal Utama.
3. Jalankan server FastAPI:
   ```powershell
   uvicorn app.main:app --reload --port 8000
   ```
   Dokumentasi API tersedia di `http://localhost:8000/docs` dan health check di `http://localhost:8000/health`.

### 2. Frontend
1. Masuk ke folder `frontend` dan install dependensi:
   ```powershell
   cd frontend
   npm install
   ```
2. Salin `frontend/.env.example` menjadi `frontend/.env` dan sesuaikan `VITE_API_BASE_RU_CLAIMS_URL` serta `VITE_MODULE_URL`.
3. Jalankan dev server:
   ```powershell
   npm run dev
   ```
   Frontend berjalan di `http://localhost:3000`.

## Ringkasan Deploy ke `fsi_db` (SQL-Only, Tanpa Alembic)

1. Jalankan `backend/scripts/sql/01_preflight_audit_fsi_db.sql` di `fsi_db` (read-only) untuk mengecek tabel yang sudah ada vs kurang.
2. Jalankan `backend/scripts/sql/02_init_webos_and_osc_fsi_db.sql` di `fsi_db` untuk membuat tabel `public.webos_*` dan `public.osc_*` yang belum ada (aman, tidak menyentuh `public.users`, `public.ru_*`, maupun `clickhouse.*`).
3. Jika menyalin data master/upload dari `test_db`, jalankan `backend/scripts/sql/03_sync_sequences_after_data_migration.sql` setelah restore.
4. Pada `backend/.env` production: isi blok `DB_*` ke `fsi_db`, hapus/comment `FSI_DB_DATABASE`, set `AUTH_COOKIE_SECURE=true`, dan isi `FRONTEND_ORIGINS` dengan origin HTTPS production.
5. Build frontend (`npm run build`) dan jalankan backend (`uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2`).

## Navigasi Utama

- **Overview (`/overview`)**: ringkasan aktivitas upload & matching terbaru.
- **Upload Data (`/upload`)**: upload multi-sheet OS Cedant & InfoPack, preview header/data, auto-mapping, dan review per sheet.
- **Mapping Rules (`/mapping`)**: manajemen versi aturan pemetaan kolom per cedant & dataset.
- **Master Data (`/master`)**: eksplorasi tabel hasil per cedant, filter, koreksi data massal/per-baris, dan export Excel.
- **OSCLN Reconciliation (`/oscln`)**: pencocokan 4 POV (OS Cedant & InfoPack) terhadap `clickhouse.oscln` & `clickhouse.treaty`, basis `Net`/`Our Loss`/`Keduanya`, simpan hasil (**Update Data Matching**), riwayat per POV, dan download laporan Excel 4 sheet.
- **Activity Log (`/registry`)**: riwayat file upload, arsip header, lanjutkan review sheet tertunda, dan hapus file.
- **User Management (`/users`, khusus `ADMIN`)**: manajemen pengguna & RBAC (`ADMIN`/`USER`) terhubung ke `public.users`.
- **User Guide (`/guide`)**: panduan operasional alur kerja aplikasi.
