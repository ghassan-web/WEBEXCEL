/**
 * API service — wraps all calls to the FastAPI backend.
 *
 * Authentication:
 *   Browser sessions use HttpOnly RS256 cookies (`indore_access`, `indore_refresh`).
 *   Every fetch uses `credentials: "include"` and XHR uses `withCredentials = true`.
 *   On 401, automatically attempts one cookie refresh via POST /api/auth/refresh.
 */
import { redirectToModule } from "../utils/moduleNavigation";

const BASE_URL = (
  import.meta.env.VITE_API_BASE_RU_CLAIMS_URL?.trim() ||
  import.meta.env.VITE_API_URL?.trim() ||
<<<<<<< Updated upstream
  "http://127.0.0.1:8000";
=======
  "http://localhost:8000"
).replace(/\/+$/, "");
>>>>>>> Stashed changes

let refreshPromise = null;

async function refreshSessionCookie() {
  if (!refreshPromise) {
    refreshPromise = fetch(`${BASE_URL}/api/auth/refresh`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    })
      .then((res) => {
        if (!res.ok) throw new Error(`Refresh failed (${res.status})`);
        return res;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

async function handleResponse(res) {
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    let code = null;
    try {
      const data = await res.json();
      if (data?.detail && typeof data.detail === "object") {
        msg = data.detail.message || data.detail.detail || msg;
        code = data.detail.code || null;
      } else {
        msg = data.detail || data.message || msg;
        code = data.code || null;
      }
    } catch (_) {}
    const err = new Error(msg);
    err.status = res.status;
    if (code) err.code = code;
    throw err;
  }
  return res.json();
}

async function apiFetch(path, options = {}, { skipAuthRefresh = false } = {}) {
  const url = path.startsWith("http") ? path : `${BASE_URL}${path}`;
  const reqOpts = {
    credentials: "include",
    ...options,
    headers: {
      ...(options.headers || {}),
    },
  };

  let res = await fetch(url, reqOpts);

  if (
    res.status === 401 &&
    !skipAuthRefresh &&
    !path.includes("/api/auth/login") &&
    !path.includes("/api/auth/session") &&
    !path.includes("/api/auth/logout") &&
    !path.includes("/api/auth/refresh")
  ) {
    try {
      await refreshSessionCookie();
      res = await fetch(url, reqOpts);
    } catch (_) {
      if (!["/", "/login"].includes(window.location.pathname)) {
        redirectToModule();
      }
    }
  }

  return handleResponse(res);
}

function xhrUpload(url, formData, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.withCredentials = true;

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.round((e.loaded / e.total) * 100));
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText));
        } catch {
          resolve({});
        }
      } else {
        let msg = `HTTP ${xhr.status}`;
        let code = null;
        try {
          const data = JSON.parse(xhr.responseText);
          if (data?.detail && typeof data.detail === "object") {
            msg = data.detail.message || data.detail.detail || msg;
            code = data.detail.code || null;
          } else {
            msg = data.detail || data.message || msg;
            code = data.code || null;
          }
        } catch (_) {}
        const err = new Error(msg);
        err.status = xhr.status;
        if (code) err.code = code;
        reject(err);
      }
    };

    xhr.onerror = () => reject(new Error("Koneksi gagal. Pastikan backend berjalan."));
    xhr.send(formData);
  });
}

// ─── Health & Auth / RBAC endpoints ──────────────────────────────────────────

export async function checkBackendHealth() {
  try {
    const res = await fetch(`${BASE_URL}/health`, { credentials: "include" });
    if (!res.ok) return { online: false };
    const data = await res.json();
    return { online: true, data };
  } catch {
    return { online: false };
  }
}

export async function loginUser(usernameOrEmail, password) {
  return apiFetch(
    "/api/auth/login",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username_or_email: usernameOrEmail,
        password,
      }),
    },
    { skipAuthRefresh: true }
  );
}

export async function startExternalSession(token) {
  return apiFetch(
    "/api/auth/session",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    },
    { skipAuthRefresh: true }
  );
}

export async function logoutUser() {
  return apiFetch("/api/auth/logout", { method: "POST" }, { skipAuthRefresh: true });
}

export async function getAuthProfile() {
  return apiFetch("/api/auth/profile");
}

export async function listUsers() {
  return apiFetch("/api/auth/list");
}

export async function registerUser(payload) {
  return apiFetch("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function updateUser(userId, payload) {
  return apiFetch(`/api/auth/${userId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

// ─── Compare endpoints ────────────────────────────────────────────────────────

export async function uploadAndCompare(formData, onProgress) {
  return xhrUpload(`${BASE_URL}/api/compare/upload`, formData, onProgress);
}

export async function getSheetNames(file) {
  const fd = new FormData();
  fd.append("file", file);
  return apiFetch("/api/compare/sheets", { method: "POST", body: fd });
}

export async function listJobs(skip = 0, limit = 20) {
  return apiFetch(`/api/compare/jobs?skip=${skip}&limit=${limit}`);
}

export async function getJob(jobId) {
  return apiFetch(`/api/compare/jobs/${jobId}`);
}

export async function getResults(jobId, { diffType, skip = 0, limit = 50 } = {}) {
  const params = new URLSearchParams({ skip, limit });
  if (diffType) params.append("diff_type", diffType);
  return apiFetch(`/api/compare/jobs/${jobId}/results?${params}`);
}

export function downloadReport(jobId) {
  window.location.href = `${BASE_URL}/api/compare/jobs/${jobId}/download`;
}

// ─── Master endpoints ─────────────────────────────────────────────────────────

export async function getColumnMappings() {
  return apiFetch("/api/master/mappings");
}

export async function addColumnMappingVersion(payload) {
  return apiFetch("/api/master/mappings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function inspectMasterFile(formData) {
  return apiFetch("/api/master/inspect", { method: "POST", body: formData });
}

export async function uploadToMaster(formData, onProgress) {
  return xhrUpload(`${BASE_URL}/api/master/upload`, formData, onProgress);
}

export async function prepareMasterUpload(formData, onProgress) {
  return xhrUpload(`${BASE_URL}/api/master/prepare`, formData, onProgress);
}

export async function getMasterUploadTableMapping(tableId) {
  return apiFetch(`/api/master/tables/${tableId}/mapping`);
}

export async function confirmMasterUploadMapping(tableId, mapping) {
  return apiFetch(`/api/master/tables/${tableId}/confirm`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mapping }),
  });
}

<<<<<<< Updated upstream
export async function getInfopackHeaderPreview(tableId) {
  const res = await fetch(`${BASE_URL}/api/master/tables/${tableId}/header-preview`, { headers: sessionHeaders() });
  return handleResponse(res);
}

export async function reparseInfopackHeader(tableId, formData) {
  const res = await fetch(`${BASE_URL}/api/master/tables/${tableId}/header-preview`, {
    method: "POST", headers: sessionHeaders(), body: formData,
  });
  return handleResponse(res);
}

/** POST /api/master/tables/:tableId/skip — mark an unused sheet as skipped. */
=======
>>>>>>> Stashed changes
export async function skipMasterUploadSheet(tableId) {
  return apiFetch(`/api/master/tables/${tableId}/skip`, { method: "POST" });
}

export async function getScannedHeaders(tipeData, cedant) {
  const params = new URLSearchParams();
  if (tipeData) params.append("tipe_data", tipeData);
  if (cedant) params.append("cedant", cedant);
  return apiFetch(`/api/master/headers?${params}`);
}

export async function getMasterData(
  tipeData,
<<<<<<< Updated upstream
  { cedant, search, filters = {}, skip = 0, limit = 50 } = {},
) {
  const params = new URLSearchParams({ skip, limit });
  if (tipeData) params.append("tipe_data", tipeData);
  if (cedant)   params.append("cedant", cedant);
  if (search)   params.append("search", search);
  for (const [field, value] of Object.entries(filters)) {
    if (value) params.append(field, value);
  }
  const res = await fetch(
    `${BASE_URL}/api/master/data?${params}`,
    { headers: sessionHeaders() },
  );
  return handleResponse(res);
}

/** GET /api/master/jobs */
export async function listUploadJobs(skip = 0, limit = 20) {
  const res = await fetch(
    `${BASE_URL}/api/master/jobs?skip=${skip}&limit=${limit}`,
    { headers: sessionHeaders() },
  );
  return handleResponse(res);
}

/** Ambil riwayat file Activity Log melalui route kompatibilitas backend. */
export async function getActivityLogFiles(tipeData, { skip = 0, limit = 50 } = {}) {
  const params = new URLSearchParams({ skip, limit });
  if (tipeData) params.append("tipe_data", tipeData);
  const res = await fetch(
    `${BASE_URL}/api/master/library?${params}`,
    { headers: sessionHeaders() },
  );
  return handleResponse(res);
}

/** Ambil header Activity Log, termasuk header berulang per file/sheet. */
export async function getActivityLogHeaders(
  tipeData,
  { cedant, search, skip = 0, limit = 50 } = {},
=======
  { cedant, search, filters = {}, skip = 0, limit = 50 } = {}
>>>>>>> Stashed changes
) {
  const params = new URLSearchParams({ skip, limit });
  if (tipeData) params.append("tipe_data", tipeData);
  if (cedant) params.append("cedant", cedant);
  if (search) params.append("search", search);
  for (const [field, value] of Object.entries(filters)) {
    if (value) params.append(field, value);
  }
  return apiFetch(`/api/master/data?${params}`);
}

export async function listUploadJobs(skip = 0, limit = 20) {
  return apiFetch(`/api/master/jobs?skip=${skip}&limit=${limit}`);
}

export async function getLibrary(tipeData, { skip = 0, limit = 50 } = {}) {
  const params = new URLSearchParams({ skip, limit });
  if (tipeData) params.append("tipe_data", tipeData);
  return apiFetch(`/api/master/library?${params}`);
}

export async function getHeaderLibrary(
  tipeData,
  { cedant, search, skip = 0, limit = 50 } = {}
) {
  const params = new URLSearchParams({ skip, limit });
  if (tipeData) params.append("tipe_data", tipeData);
  if (cedant) params.append("cedant", cedant);
  if (search) params.append("search", search);
  return apiFetch(`/api/master/header-library?${params}`);
}

<<<<<<< Updated upstream
/** Hapus file upload dari riwayat Activity Log. */
export async function deleteActivityLogFile(jobId) {
  const res = await fetch(
    `${BASE_URL}/api/master/library/${jobId}`,
    { method: "DELETE", headers: sessionHeaders() },
  );
  return handleResponse(res);
}

/**
 * GET /api/master/export  (browser nav → query param)
 * Downloads as .xlsx
 */
=======
export async function deleteLibraryEntry(jobId) {
  return apiFetch(`/api/master/library/${jobId}`, { method: "DELETE" });
}

export async function deleteLibraryEntries(jobIds) {
  return apiFetch("/api/master/library", {
    method: "DELETE",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ job_ids: jobIds }),
  });
}

>>>>>>> Stashed changes
export function exportMasterCsv(tipeData, cedant) {
  const params = new URLSearchParams();
  if (tipeData) params.append("tipe_data", tipeData);
  if (cedant) params.append("cedant", cedant);
  const qs = params.toString();
  window.location.href = `${BASE_URL}/api/master/export${qs ? `?${qs}` : ""}`;
}

// ─── OSCLN endpoints ──────────────────────────────────────────────────────────

export async function listOsclnSnapshots(skip = 0, limit = 20) {
  return apiFetch(`/api/oscln/snapshots?skip=${skip}&limit=${limit}`);
}

export async function uploadOsclnCsv(formData, onProgress) {
  return xhrUpload(`${BASE_URL}/api/oscln/upload`, formData, onProgress);
}

export async function runReconciliation({ snapshotId, tipeData, primaryKeyCol, cedant }) {
  const fd = new FormData();
  fd.append("snapshot_id", snapshotId);
  fd.append("tipe_data", tipeData);
  fd.append("primary_key_col", primaryKeyCol);
  if (cedant) fd.append("cedant", cedant);
  return apiFetch("/api/oscln/reconcile", { method: "POST", body: fd });
}

export async function deleteOsclnSnapshot(snapshotId) {
  return apiFetch(`/api/oscln/snapshots/${snapshotId}`, { method: "DELETE" });
}

// ─── OSCLN Customize Matching (fsi_db.clickhouse.oscln <-> hasil_rekonsiliasi) ─

export async function getOsclnSources() {
  return apiFetch("/api/oscln/sources");
}

export async function previewCustomMatching(payload) {
  return apiFetch("/api/oscln/matching/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function saveCustomMatching(payload) {
  return apiFetch("/api/oscln/matching/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function listCustomMatchingHistory(pov = "", limit = 50) {
  const params = new URLSearchParams({ limit });
  if (pov) params.append("pov", pov);
  return apiFetch(`/api/oscln/matching/history?${params}`);
}

export async function getOsCedantMatchingFields(tableName) {
  const params = new URLSearchParams({ result_table: tableName });
  const res = await fetch(`${BASE_URL}/api/oscln/matching/fields?${params}`, { headers: sessionHeaders() });
  return handleResponse(res);
}
