# Struktur Direktori & Daftar Ignore - Frontend

Dokumen ini menjelaskan struktur direktori `frontend/`, folder yang dipakai saat build dan runtime, serta daftar file dan folder yang aman di-ignore untuk `.gitignore`, `.dockerignore`, atau exclude deployment.

## 1. Struktur Direktori

```text
frontend/
|-- src/
|   |-- assets/           # Logo dan aset gambar statis
|   |-- components/
|   |   |-- common/       # ProtectedRoute, AdminRoute, ModuleRedirect, IndoreLoader
|   |   |-- layout/       # MainLayout (topbar, user menu) dan Sidebar
|   |   `-- ui/           # Komponen UI dasar (Button, Card, Modal, Table, Input, Select, Badge)
|   |-- context/          # AuthContext (sesi HttpOnly cookie, health check, RBAC)
|   |-- hooks/            # Custom hooks (useColumnMappings)
|   |-- pages/            # LoginPage, OverviewPage, ComparePage, MappingRulesPage, MasterPage, OSCLNPage, ActivityLogPage, UserManagementPage, UserGuidePage
|   |-- services/         # api.js (fetch & XHR dengan credentials: "include" + auto-refresh 401)
|   |-- utils/            # Helper navigasi portal, review sheet, ringkasan rekonsiliasi
|   |-- App.jsx           # Definisi routing SPA React Router
|   |-- main.jsx          # Entry point React
|   `-- index.css         # Token desain dan konfigurasi Tailwind CSS
|-- index.html
|-- package.json
|-- package-lock.json
|-- vite.config.js
|-- tailwind.config.js
|-- postcss.config.js
|-- .env.example          # Template variabel environment frontend
|-- .gitignore
|-- README.md
`-- STRUCTURE.md
```

## 2. Status Folder & File (Build vs Runtime)

| Path | Status | Keterangan |
|---|---|---|
| `src/`, `index.html`, `package.json`, `package-lock.json`, `vite.config.js`, `tailwind.config.js`, `postcss.config.js` | Wajib (Build) | Dibutuhkan saat menjalankan `npm ci && npm run build` |
| `dist/` | Wajib (Runtime) | Hasil build statis yang disajikan oleh web server (Nginx/IIS); di-ignore di Git dan dibentuk saat proses build |
| `node_modules/`, `.vite/` | Lokal / Build Only | Dependensi lokal dan cache dev Vite, tidak perlu masuk Git atau artifact deploy |

## 3. Daftar Ignore untuk `.dockerignore` / Deploy Exclude

Gunakan pola berikut pada `frontend/.dockerignore` atau konfigurasi exclude build frontend:

```dockerignore
.git
.vscode
.idea
*.log
npm-debug.log*
.DS_Store
Thumbs.db

# Environment lokal & file sensitif
.env
.env.*
*.env
*.local
!.env.example
*.pem
*.key
*.crt
credentials*.json
secrets/

# Dependencies & output build lokal
node_modules/
dist/
dist-ssr/
build/
.vite/
.cache/
coverage/
```
