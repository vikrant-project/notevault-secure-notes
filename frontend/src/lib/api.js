// Single fetch wrapper for NoteVault.
// - Reads base URL from REACT_APP_BACKEND_URL (falls back to same-origin).
// - Attaches Bearer token from localStorage under `notevault_token`.
// - On 401, clears the token and hard-redirects to /login.

const TOKEN_KEY = "notevault_token";

const rawBase = process.env.REACT_APP_BACKEND_URL || "";
const BASE_URL = rawBase.replace(/\/+$/, "");

export const API_BASE = `${BASE_URL}/api`;

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* ignore */
  }
}

export function clearToken() {
  setToken(null);
}

function formatErrorDetail(detail) {
  if (detail == null) return "Something went wrong. Please try again.";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((e) => (e && typeof e.msg === "string" ? e.msg : JSON.stringify(e)))
      .filter(Boolean)
      .join(" ");
  }
  if (detail && typeof detail.msg === "string") return detail.msg;
  return String(detail);
}

export class ApiError extends Error {
  constructor(status, message, payload) {
    super(message);
    this.status = status;
    this.payload = payload;
    this.code = payload?.code || null;
  }
}

export async function apiFetch(path, { method = "GET", body, auth = true, headers = {}, query } = {}) {
  let url = `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
  if (query && typeof query === "object") {
    const qs = new URLSearchParams();
    Object.entries(query).forEach(([k, v]) => {
      if (v !== undefined && v !== null) qs.append(k, String(v));
    });
    const s = qs.toString();
    if (s) url += `?${s}`;
  }

  const finalHeaders = { Accept: "application/json", ...headers };
  if (body !== undefined) finalHeaders["Content-Type"] = "application/json";
  if (auth) {
    const t = getToken();
    if (t) finalHeaders.Authorization = `Bearer ${t}`;
  }

  let res;
  try {
    res = await fetch(url, {
      method,
      headers: finalHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    throw new ApiError(0, "Network error. Check your connection.", { cause: err.message });
  }

  const isJson = res.headers.get("content-type")?.includes("application/json");
  const payload = isJson ? await res.json().catch(() => null) : null;

  if (res.status === 401 && auth) {
    clearToken();
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.replace("/login");
    }
    throw new ApiError(401, formatErrorDetail(payload?.detail) || "Not authenticated", payload);
  }

  if (res.status === 204) return null;

  if (!res.ok) {
    throw new ApiError(res.status, formatErrorDetail(payload?.detail), payload);
  }
  return payload;
}

export const api = {
  register: (data) => apiFetch("/auth/register", { method: "POST", body: data, auth: false }),
  login: (data) => apiFetch("/auth/login", { method: "POST", body: data, auth: false }),
  logout: () => apiFetch("/auth/logout", { method: "POST" }),
  logoutAll: () => apiFetch("/auth/logout_all", { method: "POST" }),
  me: () => apiFetch("/auth/me"),
  health: () => apiFetch("/health", { auth: false }),

  folders: {
    list: () => apiFetch("/folders"),
    create: (data) => apiFetch("/folders", { method: "POST", body: data }),
    update: (id, data) => apiFetch(`/folders/${id}`, { method: "PATCH", body: data }),
    remove: (id) => apiFetch(`/folders/${id}`, { method: "DELETE" }),
    restore: (id) => apiFetch(`/folders/${id}/restore`, { method: "POST" }),
  },

  notes: {
    list: (folderId) =>
      apiFetch("/notes", { query: { folder_id: folderId || undefined } }),
    get: (id) => apiFetch(`/notes/${id}`),
    create: (data) => apiFetch("/notes", { method: "POST", body: data }),
    update: (id, data) => apiFetch(`/notes/${id}`, { method: "PATCH", body: data }),
    remove: (id) => apiFetch(`/notes/${id}`, { method: "DELETE" }),
    restore: (id) => apiFetch(`/notes/${id}/restore`, { method: "POST" }),
    permanentDelete: (id) => apiFetch(`/notes/${id}/permanent`, { method: "DELETE" }),
  },

  trash: {
    list: () => apiFetch("/trash"),
    empty: () => apiFetch("/trash/empty", { method: "POST" }),
  },

  tags: {
    list: () => apiFetch("/tags"),
  },

  search: ({ q, tags, folder_id, include_deleted, limit } = {}) => {
    const query = {};
    if (q !== undefined && q !== null && q !== "") query.q = q;
    if (Array.isArray(tags) && tags.length) query.tags = tags.join(",");
    if (folder_id) query.folder_id = folder_id;
    if (include_deleted) query.include_deleted = true;
    if (limit) query.limit = limit;
    return apiFetch("/search", { query });
  },

  shares: {
    listForNote: (noteId) => apiFetch(`/notes/${noteId}/shares`),
    create: (noteId, expires_in) =>
      apiFetch(`/notes/${noteId}/shares`, { method: "POST", body: { expires_in } }),
    revoke: (shareId) => apiFetch(`/shares/${shareId}`, { method: "DELETE" }),
    publicRead: (token) =>
      apiFetch(`/public/shares/${encodeURIComponent(token)}`, { auth: false }),
  },
};
