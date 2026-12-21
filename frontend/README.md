# OS Claims Hub - Frontend

Aplikasi antarmuka web berbasis React 18, React Router v6, Vite, dan Tailwind CSS untuk modul OS Claims Hub yang terintegrasi dengan Portal Utama.

## 1. Persyaratan Sistem

- Node.js 18 LTS atau 20 LTS
- npm 9+

## 2. Struktur Direktori & Daftar Ignore

Detail lengkap struktur direktori, file wajib build/runtime, serta template `.dockerignore` tersedia di [STRUCTURE.md](STRUCTURE.md).

## 3. Setup Lokal (Development)

1. Masuk ke direktori `frontend`:
   ```powershell
   cd frontend
   ```
2. Install dependensi:
   ```powershell
   npm install
   ```
3. Salin `.env.example` menjadi `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
4. Sesuaikan nilai pada `.env`:
   ```env
   VITE_API_BASE_OS_CLAIMS_URL=http://localhost:8000
   VITE_MODULE_URL=https://your-example.domain.com
   ```
5. Jalankan development server:
   ```powershell
   npm run dev
   ```
   Aplikasi berjalan di `http://localhost:3000`.

## 4. Konfigurasi Variabel Environment (`.env`)

Seluruh variabel environment frontend harus menggunakan prefix `VITE_` dan dibaca saat proses build (`npm run build`). Jangan pernah menyimpan rahasia atau kunci privat di file `.env` frontend karena seluruh nilai `VITE_*` akan masuk ke bundle JavaScript sisi browser.

| Variabel | Wajib | Keterangan |
|---|---|---|
| `VITE_API_BASE_OS_CLAIMS_URL` | Ya | Base URL backend API (contoh lokal: `http://localhost:8000`, production: `https://<backend_domain>` atau kosongkan jika reverse proxy memakai domain yang sama untuk `/api`) |
| `VITE_MODULE_URL` | Opsional | Parent module URL untuk tombol "Back to Portal" dan redirect saat sesi berakhir/logout (contoh: `https://<portal_domain>`) |

## 5. Panduan Deployment Production

### Langkah 1: Konfigurasi `.env` Production
Buat atau perbarui `frontend/.env` di environment build sebelum menjalankan `npm run build`:
```env
VITE_API_BASE_OS_CLAIMS_URL=https://<backend_domain>
VITE_MODULE_URL=https://<portal_domain>
```
Catatan: Jika frontend dan backend dilayani dari satu domain yang sama (misalnya reverse proxy meneruskan `/api` dan `/health` ke backend), set `VITE_API_BASE_OS_CLAIMS_URL` ke origin domain tersebut (atau gunakan proxy path yang konsisten dengan `FRONTEND_ORIGINS` di backend).

### Langkah 2: Build Bundle Statis
```bash
cd frontend
npm ci
npm run build
```
Hasil build produksi akan terbentuk di direktori `frontend/dist/`.

### Langkah 3: Konfigurasi Web Server (Nginx SPA + Reverse Proxy)
Karena aplikasi menggunakan React Router (`BrowserRouter`), web server wajib meneruskan rute non-file ke `index.html`. Contoh konfigurasi Nginx:

```nginx
server {
    listen 443 ssl http2;
    server_name <frontend_domain>;

    root /var/www/os-claims/dist;
    index index.html;

    # SPA fallback untuk React Router
    location / {
        try_files $uri $uri/ /index.html;
    }

    # Proxy API & health check ke backend FastAPI (disarankan same-origin agar HttpOnly cookie aman)
    location /api/ {
        proxy_pass http://127.0.0.1:8000/api/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 55M;
    }

    location /health {
        proxy_pass http://127.0.0.1:8000/health;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```
Catatan penting pada konfigurasi proxy:
- Set `client_max_body_size 55M` (atau lebih besar dari batas 50 MB backend) agar upload file Excel ukuran besar tidak ditolak Nginx dengan HTTP 413.
- Pastikan `FRONTEND_ORIGINS` pada `backend/.env` mencantumkan persis `https://<frontend_domain>` dan `AUTH_COOKIE_SECURE=true`.

### Langkah 4: Integrasi Handoff dari Portal Utama
Portal Utama dapat mengarahkan pengguna langsung ke modul ini dengan URL:
```text
https://<frontend_domain>/?token=<RS256_ACCESS_TOKEN>
```
Alur di sisi frontend:
1. `RootRoute` mendeteksi query `?token=` dan meneruskan ke `/login?token=...`.
2. `LoginPage` segera menghapus parameter `?token=` dari address bar dan history browser (`window.history.replaceState`), lalu menukarkannya melalui `POST /api/auth/session` menjadi HttpOnly cookie.
3. Jika valid, pengguna langsung diarahkan ke `/overview`.

### Langkah 5: Verifikasi Pasca-Deploy
1. Pastikan seluruh halaman (`/login`, `/overview`, `/upload`, `/mapping`, `/master`, `/oscln`, `/registry`, `/guide`) dapat diakses langsung maupun di-refresh tanpa error 404.
2. Uji login akun `ADMIN` (menu **User Management** `/users` tampil dan dapat memuat daftar pengguna) dan akun `USER` (menu **User Management** tersembunyi dan akses langsung ke `/users` diarahkan ke `/overview`).
3. Uji upload file Excel (termasuk file ukuran besar), pencocokan di **OSCLN Reconciliation**, klik **Update Data Matching**, lalu pastikan **Download Excel** dan **Export Master** berjalan normal dengan cookie sesi.

## 6. Perintah NPM yang Tersedia

- `npm run dev`: menjalankan Vite development server (port `3000`)
- `npm run build`: membangun bundle produksi ke folder `dist/`
- `npm run preview`: meninjau hasil build `dist/` secara lokal
- `npm run lint`: menjalankan pemeriksaan ESLint pada direktori `src/`
