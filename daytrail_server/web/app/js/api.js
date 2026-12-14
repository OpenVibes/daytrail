// REST client and the live event stream. The web app signs in with the dts cookie, so writes carry X-Daytrail: 1.

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail);
    this.status = status;
  }
}

export async function api(path, { method = "GET", body } = {}) {
  const headers = { "X-Daytrail": "1" };
  let payload;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const r = await fetch("/api/v1" + path, { method, headers, body: payload, credentials: "same-origin" });
  if (r.status === 401 && !path.startsWith("/auth/")) {
    if (!location.hash.startsWith("#/login")) location.hash = "#/login";
    throw new ApiError(401, "Please sign in.");
  }
  if (!r.ok) {
    let detail = r.statusText || "Request failed.";
    try {
      const j = await r.json();
      detail = typeof j.detail === "string" ? j.detail : (j.detail?.[0]?.msg || detail);
    } catch {}
    throw new ApiError(r.status, detail);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}

export const get = (p) => api(p);
export const post = (p, body = {}) => api(p, { method: "POST", body });
export const patch = (p, body) => api(p, { method: "PATCH", body });
export const del = (p) => api(p, { method: "DELETE" });

export const qs = (o) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(o || {})) {
    if (v !== undefined && v !== null && v !== "") p.set(k, v);
  }
  const s = p.toString();
  return s ? "?" + s : "";
};

// ---- live events: one EventSource for the whole app, handlers by type ("*" gets everything)
const handlers = new Map();
let es = null;
let hadOpen = false;

function fire(e) {
  for (const key of [e.type, "*"]) {
    for (const fn of handlers.get(key) || []) {
      try { fn(e); } catch (err) { console.error(err); }
    }
  }
}

export const live = {
  on(type, fn) {
    if (!handlers.has(type)) handlers.set(type, new Set());
    handlers.get(type).add(fn);
    return () => handlers.get(type)?.delete(fn);
  },
  start() {
    if (es) return;
    es = new EventSource("/api/v1/stream");
    es.onmessage = (m) => {
      try { fire(JSON.parse(m.data)); } catch {}
    };
    es.onopen = () => {
      hadOpen = true;
      fire({ type: "connected" });
    };
    es.onerror = () => {
      if (hadOpen) fire({ type: "disconnected" });
    };
  },
  stop() {
    es?.close();
    es = null;
    hadOpen = false;
  },
};
