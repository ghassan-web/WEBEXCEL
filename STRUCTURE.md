# Struktur Direktori & Daftar Ignore (OS Claims Hub)

Dokumen ini menjelaskan fungsi setiap folder pada repository, mana saja yang dibutuhkan saat build/runtime aplikasi, serta daftar folder/file yang aman di-ignore untuk `.gitignore`, `.dockerignore`, maupun exclude deployment.

## 1. Struktur Repository

```text
IndonesiareOSC/
|-- backend/
|   |-- app/
|   |   |-- core/             # RS256 JWT, bcrypt, HttpOnly cookie helpers
|   |   |-- models/           # Konfigurasi SQLAlchemy (engine, fsi_engine) & ORM models
|   |   |-- routers/          # Endpoint FastAPI (/api/auth, /api/master, /api/oscln, /api/compare)
|   |   |-- services/         # Parser Excel, matching OS Cedant/InfoPack, export laporan
|   |   `-- main.py           # Entry point FastAPI, CORS, anti-CSRF, /health
|   |-- scripts/
|   |   `-- sql/              # Skrip SQL audit, inisiasi tabel fsi_db, & sync sequence
|   |-- alembic/              # Historis migrasi Alembic (opsional, tidak dipakai pada deploy SQL-only)
|   |-- uploads/              # Penyimpanan file Excel sumber saat runtime (infopack_sources/)
|   |-- requirements.txt      # Daftar dependensi Python backend
|   |-- .env.example          # Template variabel environment backend (tanpa kredensial)
|   |-- .gitignore
|   `-- README.md             # Panduan setup & deployment backend
|-- frontend/
|   |-- src/
|   |   |-- assets/           # Logo dan aset gambar statis
|   |   |-- components/       # Komponen UI, layout, route guard, tabel matching, ringkasan
|   |   |-- context/          # AuthContext (session cookie, RBAC)
|   |   |-- hooks/            # Custom hooks (useColumnMappings)
|   |   |-- pages/            # Halaman utama aplikasi
|   |   |-- services/         # api.js (fetch & XHR dengan cookie + auto-refresh 401)
|   |   |-- utils/            # Helper navigasi portal, review sheet, ringkasan matching
|   |   `-- App.jsx           # Routing SPA React Router
|   |-- index.html
|   |-- package.json
|   |-- vite.config.js
|   |-- tailwind.config.js
|   |-- postcss.config.js
|   |-- .env.example          # Template variabel environment frontend
|   |-- .gitignore
|   `-- README.md             # Panduan setup & deployment frontend
|-- docs/                     # Dokumentasi arsitektur & status proyek
|-- .gitignore
|-- README.md
`-- STRUCTURE.md
```

## 2. Folder yang Dipakai saat Build & Runtime

### Backend API (`backend/`)
| Path | Status | Keterangan |
|---|---|---|
| `backend/app/` | Wajib (Runtime) | Seluruh source code API FastAPI |
| `backend/requirements.txt` | Wajib (Build) | Dependensi Python yang di-install ke environment server |
| `backend/uploads/` | Wajib Writable (Runtime) | Dipakai API untuk menyimpan file Excel sumber (`uploads/infopack_sources/`) saat preview/reparse header. **Isi filenya harus di-ignore** di Git/image build, namun foldernya harus tetap tersedia dan writable (mount volume jika memakai Docker) |
| `backend/scripts/sql/` | Setup Awal DB Saja | Dipakai sekali oleh DBA/engineer saat inisiasi tabel di `fsi_db`, tidak dibutuhkan saat API berjalan |

### Frontend (`frontend/`)
| Path | Status | Keterangan |
|---|---|---|
| `frontend/src/`, `frontend/index.html`, `frontend/package*.json`, `frontend/vite.config.js`, `frontend/tailwind.config.js`, `frontend/postcss.config.js` | Wajib (Build) | Dibutuhkan saat menjalankan `npm ci && npm run build` |
| `frontend/dist/` | Wajib (Runtime) | Hasil build statis yang disajikan oleh web server (Nginx/IIS) |

## 3. Folder & File yang Aman Di-Ignore / Exclude Deploy

Folder dan file berikut **tidak dibutuhkan saat aplikasi berjalan** dan aman (atau wajib) dimasukkan ke `.gitignore`, `.dockerignore`, atau daftar exclude deployment:

| Path / Pola | Alasan Di-Ignore |
|---|---|
| `example/` | Referensi `example-backend` & `example-frontend`, tidak dipakai aplikasi |
| `docs/`, `artifacts/` | Dokumentasi dan output sementara, tidak dipakai saat runtime |
| `backend/alembic/`, `backend/alembic.ini`, `backend/seed_admin.py` | Tidak dibutuhkan saat deploy menggunakan skrip SQL (`scripts/sql/`) |
| `backend/scripts/` | Skrip DBA/provisioning manual, tidak dipanggil oleh FastAPI runtime |
| `backend/uploads/*` (kecuali `.gitkeep`) | File Excel upload pengguna saat runtime; jangan masuk Git atau build image |
| `.env`, `.env.*`, `*.env` (kecuali `.env.example`) | File konfigurasi & kredensial environment |
| `*.pem`, `*.key`, `*.crt`, `*.p12`, `*.pfx`, `credentials*.json`, `secrets/` | Kunci kriptografi dan file rahasia |
| `__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `.pytest_cache/` | Cache dan virtual environment Python |
| `frontend/node_modules/`, `frontend/.vite/` | Dependensi dan cache lokal Node/Vite |
| `.git/`, `.vscode/`, `.idea/`, `*.log`, `.DS_Store`, `Thumbs.db` | Metadata Git, editor, log, dan file sistem OS |

## 4. Contoh Daftar `.dockerignore` / Deploy Exclude

Jika membuat `.dockerignore` di root repository (atau di folder `backend/`), pola berikut dapat langsung digunakan:

```dockerignore
.git
.vscode
.idea
*.log
.DS_Store
Thumbs.db

# Secrets & environment
.env
.env.*
*.env
!.env.example
*.pem
*.key
*.crt
credentials*.json
secrets/

# Folder non-runtime
example/
docs/
artifacts/
backend/alembic/
backend/alembic.ini
backend/seed_admin.py
backend/scripts/
backend/uploads/*
!backend/uploads/.gitkeep

# Cache & dependencies lokal
**/__pycache__/
**/*.py[cod]
backend/.venv/
backend/venv/
frontend/node_modules/
frontend/.vite/
```
