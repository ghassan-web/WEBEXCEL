# Struktur Direktori & Daftar Ignore - Backend API

Dokumen ini menjelaskan struktur direktori `backend/`, folder yang dipakai saat build/runtime, serta daftar file dan folder yang aman di-ignore untuk `.gitignore`, `.dockerignore`, atau exclude deployment.

## 1. Struktur Direktori

```text
backend/
|-- app/
|   |-- core/             # RS256 JWT, bcrypt, dan helper HttpOnly cookie
|   |-- models/           # Konfigurasi SQLAlchemy (engine, fsi_engine) dan ORM models
|   |-- routers/          # Endpoint FastAPI (/api/auth, /api/master, /api/oscln, /api/compare)
|   |-- services/         # Parser Excel, matching OS Cedant/InfoPack, generator export Excel
|   `-- main.py           # Entry point FastAPI, CORS, middleware anti-CSRF, /health
|-- scripts/
|   `-- sql/              # Skrip SQL audit, inisiasi tabel fsi_db, dan sinkronisasi sequence
|-- alembic/              # Historis migrasi Alembic (opsional, tidak dipakai pada deploy SQL-only)
|-- uploads/              # Penyimpanan file Excel sumber saat runtime (infopack_sources/)
|-- requirements.txt      # Daftar dependensi Python
|-- .env.example          # Template variabel environment (tanpa kredensial)
|-- .gitignore
|-- README.md
`-- STRUCTURE.md
```

## 2. Status Folder & File (Build vs Runtime)

| Path | Status | Keterangan |
|---|---|---|
| `app/` | Wajib (Runtime) | Seluruh source code FastAPI |
| `requirements.txt` | Wajib (Build) | Dependensi Python yang di-install saat build/deploy |
| `uploads/` | Wajib Writable (Runtime) | Dipakai API untuk menyimpan file Excel sumber (`uploads/infopack_sources/`) saat preview/reparse header. Isi file di dalamnya wajib di-ignore di Git dan build image, namun foldernya harus tetap tersedia dan writable (mount volume jika memakai Docker) |
| `scripts/sql/` | Setup Awal DB Saja | Dipakai sekali saat inisiasi tabel di `fsi_db`, tidak dibutuhkan saat API running |
| `alembic/`, `alembic.ini`, `seed_admin.py` | Non-Runtime | Tidak dipakai pada deployment SQL-only |
| `scripts/` (non-SQL) | Non-Runtime | Utilitas CLI manual, tidak dipanggil oleh runtime API |

## 3. Daftar Ignore untuk `.dockerignore` / Deploy Exclude

Gunakan pola berikut pada `backend/.dockerignore` atau konfigurasi exclude deployment backend:

```dockerignore
.git
.vscode
.idea
*.log
.DS_Store
Thumbs.db

# Environment & kredensial
.env
.env.*
*.env
!.env.example
*.pem
*.key
*.pub
*.crt
*.p12
*.pfx
credentials*.json
token*.json
secrets/

# Folder non-runtime
alembic/
alembic.ini
seed_admin.py
scripts/
uploads/*
!uploads/.gitkeep

# Cache & virtual environment Python
**/__pycache__/
**/*.py[cod]
.venv/
venv/
env/
.pytest_cache/
.mypy_cache/
*.db
*.sqlite*
```
