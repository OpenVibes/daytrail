// Small DOM kit: h() builder, stroke icons, toasts, modals, menus, safe markdown, formatting, sparklines.

export function h(tag, attrs, ...kids) {
  const [head, ...cls] = tag.split(".");
  const [name, id] = head.split("#");
  const el = document.createElement(name || "div");
  if (id) el.id = id;
  if (cls.length) el.className = cls.join(" ");
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
    kids.unshift(attrs);
    attrs = null;
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "class") el.className += (el.className ? " " : "") + v;
    else if (k === "style" && typeof v === "object") {
      for (const [sk, sv] of Object.entries(v)) {
        if (sk.startsWith("--")) el.style.setProperty(sk, sv);
        else el.style[sk] = sv;
      }
    } else if (k === "html") el.innerHTML = v;
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  add(el, kids);
  return el;
}

function add(el, kids) {
  for (const k of kids) {
    if (k === null || k === undefined || k === false) continue;
    if (Array.isArray(k)) add(el, k);
    else el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
}

for (const proto of [Element.prototype, DocumentFragment.prototype]) {
  for (const m of ["append", "prepend", "replaceChildren"]) {
    const orig = proto[m];
    proto[m] = function (...kids) {
      return orig.apply(this, kids.flat(2).filter((k) => k !== null && k !== undefined && k !== false));
    };
  }
}

export const $ = (s, root = document) => root.querySelector(s);
export const $$ = (s, root = document) => [...root.querySelectorAll(s)];
export const clear = (el) => { while (el && el.firstChild) el.firstChild.remove(); return el; };

// ---- stroke icons (24x24 grid)
const P = {
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4-4"/>',
  left: '<path d="M15 5l-7 7 7 7"/>',
  right: '<path d="M9 5l7 7-7 7"/>',
  down: '<path d="M6 9l6 6 6-6"/>',
  scan: '<path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3M4 12h16"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.7M20 4v4h-4"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16zM14 6l4 4"/>',
  grid: '<rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/><rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/>',
  list: '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
  laptop: '<rect x="4" y="5" width="16" height="11" rx="1.5"/><path d="M2 19h20"/>',
  server: '<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>',
  undo: '<path d="M9 7L4 12l5 5M4 12h11a5 5 0 0 1 0 10h-3"/>',
  eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  eyeoff: '<path d="M17.9 17.9A10.9 10.9 0 0 1 12 19c-6 0-10-7-10-7a18.4 18.4 0 0 1 5.1-5.9M9.9 4.2A10.4 10.4 0 0 1 12 4c6 0 10 7 10 7a18.5 18.5 0 0 1-2.2 3.2M3 3l18 18"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  history: '<path d="M3 12a9 9 0 1 0 3-6.7M3 4v4h4M12 7v5l3 2"/>',
  terminal: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/>',
  branch: '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="8" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M6 8.5v7M18 10.5c0 4-12 2-12 5"/>',
  folder: '<path d="M3 6h6l2 2h10v11H3z"/>',
  file: '<path d="M6 3h8l4 4v14H6zM14 3v4h4"/>',
  video: '<rect x="3" y="5" width="13" height="14" rx="2"/><path d="M16 10l5-3v10l-5-3z"/>',
  image: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="M21 16l-5-5-9 8"/>',
  app: '<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M9 12h6M12 9v6"/>',
  document: '<path d="M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h4"/>',
  audio: '<path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
  model: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12v9M12 12L4 7.5"/>',
  "3d": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 3v9m8 4.5L12 12l-8 4.5"/>',
  archive: '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8M10 12h4"/>',
  data: '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
  agent: '<rect x="5" y="8" width="14" height="11" rx="2.5"/><path d="M12 4v4M9 13h.01M15 13h.01M9.5 16.5h5"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
  sparkle: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6"/>',
  ext: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 20c1.5-4 14.5-4 16 0"/>',
};

export function icon(name, size = 16) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.innerHTML = P[name] || P.file;
  return svg;
}

// ---- toasts, modals, menus
export function toast(msg, opts = false) {
  const bad = typeof opts === "boolean" ? opts : !!opts?.bad;
  const action = typeof opts === "object" ? opts?.action : null;
  const ms = (typeof opts === "object" && opts?.ms) || (bad ? 5800 : 3400);
  const t = h("div.toast" + (bad ? ".bad" : ""),
    h("span.grow", msg),
    action ? h("button.btn.sm", { type: "button", onclick: () => { t.remove(); action.fn(); } }, action.label) : null);
  $("#toasts")?.append(t);
  setTimeout(() => t.remove(), ms);
}

export const fail = (e) => toast(e?.message || String(e), true);

export async function copy(text, label = "Copied to clipboard") {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const t = h("textarea", { value: text, style: { position: "fixed", opacity: "0" } });
    document.body.append(t);
    t.select();
    document.execCommand("copy");
    t.remove();
  }
  toast(label);
}

export function modal(content, { onClose, cls = "", wide = false } = {}) {
  const back = h("div.modal-back");
  const box = h("div.modal" + (wide ? ".wide" : "") + (cls ? "." + cls : ""), { role: "dialog", "aria-modal": "true" }, content);
  back.append(box);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    back.remove();
    document.removeEventListener("keydown", key, true);
    onClose?.();
  };
  const key = (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      close();
    }
  };
  back.addEventListener("mousedown", (e) => { if (e.target === back) close(); });
  document.addEventListener("keydown", key, true);
  document.body.append(back);
  return { close, box };
}

export function confirmBox(title, text, okLabel = "Delete", danger = true) {
  return new Promise((res) => {
    let settled = false;
    const finish = (val) => { if (!settled) { settled = true; res(val); } };
    const m = modal(
      h("div.modal-in",
        h("h3", title),
        h("p.muted", text),
        h("div.modal-foot",
          h("button.btn", { type: "button", onclick: () => { finish(false); m.close(); } }, "Cancel"),
          h("button.btn" + (danger ? ".danger" : ".primary"), { type: "button", onclick: () => { finish(true); m.close(); } }, okLabel))),
      { onClose: () => finish(false) }
    );
  });
}

export function menu(anchor, items, { head } = {}) {
  $$(".menu").forEach((m) => m.remove());
  const m = h("div.menu", { role: "menu" },
    head ? h("div.menu-head", head) : null,
    items.map((it) => {
      if (it === "-") return h("hr");
      const ic = it.icon ? icon(it.icon, 15) : null;
      if (it.href) {
        return h("a", { href: it.href, onclick: () => m.remove() }, ic, h("span.grow", it.label));
      }
      return h("button", { type: "button", onclick: () => { m.remove(); it.run?.(); } }, ic, h("span.grow", it.label));
    })
  );
  document.body.append(m);
  const r = anchor.getBoundingClientRect();
  const mw = m.offsetWidth, mh = m.offsetHeight;
  const left = Math.max(8, Math.min(r.right - mw, innerWidth - mw - 8));
  const top = r.bottom + mh + 8 > innerHeight ? Math.max(8, r.top - mh - 6) : r.bottom + 6;
  m.style.left = left + "px";
  m.style.top = top + "px";
  const off = (e) => {
    if (!m.contains(e.target) && !anchor.contains(e.target)) {
      m.remove();
      document.removeEventListener("mousedown", off, true);
    }
  };
  setTimeout(() => document.addEventListener("mousedown", off, true));
  return m;
}

// ---- Safe DOM markdown renderer (paragraphs, bullet lists, **bold**, *italic*, `code`)
function inlineMd(line) {
  const out = [];
  const rx = /(\*\*([^*]+)\*\*|`([^`]+)`|\*([^*]+)\*)/g;
  let last = 0, m;
  while ((m = rx.exec(line)) !== null) {
    if (m.index > last) out.push(line.slice(last, m.index));
    if (m[2] !== undefined) out.push(h("b", m[2]));
    else if (m[3] !== undefined) out.push(h("code", m[3]));
    else if (m[4] !== undefined) out.push(h("em", m[4]));
    last = rx.lastIndex;
  }
  if (last < line.length) out.push(line.slice(last));
  return out;
}

export function md(text, cls = "md-body") {
  if (!text) return null;
  const blocks = String(text).trim().split(/\n{2,}/);
  const nodes = blocks.map((blk) => {
    const lines = blk.split("\n");
    if (lines.every((l) => /^\s*[-*]\s+/.test(l))) {
      return h("ul", lines.map((l) => h("li", inlineMd(l.replace(/^\s*[-*]\s+/, "")))));
    }
    const p = h("p");
    lines.forEach((l, i) => {
      if (i) p.append(h("br"));
      p.append(inlineMd(l));
    });
    return p;
  });
  return h("div." + cls, nodes);
}

// ---- formatting
export function ago(iso) {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 45) return "just now";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  const d = Math.round(s / 86400);
  return d === 1 ? "yesterday" : d + " days ago";
}

export function bytes(n) {
  if (n == null || isNaN(n)) return "0 B";
  let v = Math.abs(n);
  const u = ["B", "kB", "MB", "GB", "TB"];
  let i = 0;
  while (v >= 1000 && i < u.length - 1) { v /= 1000; i++; }
  return (i > 1 ? v.toFixed(1) : Math.round(v)) + " " + u[i];
}

export function dur(sec) {
  if (sec == null || isNaN(sec)) return "";
  const s = Math.max(0, Math.round(sec)), m = Math.floor(s / 60);
  return m >= 60
    ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`
    : `${m}:${String(s % 60).padStart(2, "0")}`;
}

export function spanDur(startIso, endIso) {
  if (!startIso || !endIso) return "";
  const sec = Math.max(0, Math.round((new Date(endIso) - new Date(startIso)) / 1000));
  if (sec < 60) return sec + "s";
  const m = Math.round(sec / 60);
  return m < 60 ? m + "m" : `${Math.floor(m / 60)}h ${m % 60}m`;
}

export const num = (n) => (n ?? 0).toLocaleString("en-US");

export function dayLabel(day, long = true) {
  if (!day) return "";
  const d = new Date(day + "T12:00:00");
  return d.toLocaleDateString("en-GB", long
    ? { weekday: "short", day: "numeric", month: "short", year: "numeric" }
    : { day: "numeric", month: "short" });
}

export function hhmm(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

export const isoDay = (d) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export function shiftDay(day, n) {
  const d = new Date(day + "T12:00:00");
  d.setDate(d.getDate() + n);
  return isoDay(d);
}

export const plural = (n, one, many) => `${num(n)} ${n === 1 ? one : many || one + "s"}`;

export function debounce(fn, ms = 200) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

// ---- 30-day flat sand SVG sparkline (no gradients)
export function spark(values = [], w = 116, h_ = 28) {
  const vals = values.length ? values : [0, 0];
  const max = Math.max(1, ...vals);
  const n = vals.length;
  const x = (i) => (n <= 1 ? w - 3 : (i / (n - 1)) * (w - 6) + 3);
  const y = (v) => h_ - 3 - (v / max) * (h_ - 7);
  const pts = vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const lastX = x(n - 1).toFixed(1);
  const lastY = y(vals[n - 1]).toFixed(1);
  const area = `${x(0).toFixed(1)},${h_ - 2} ${pts} ${lastX},${h_ - 2}`;
  const hasAny = vals.some((v) => v > 0);
  const s = h("span.spark", { title: `Last ${n} days: ${num(vals.reduce((a, b) => a + b, 0))} total` });
  s.innerHTML = `<svg width="${w}" height="${h_}" viewBox="0 0 ${w} ${h_}">` +
    (hasAny ? `<polygon points="${area}" fill="rgba(227,192,141,0.12)"/>` : "") +
    `<polyline points="${pts}" fill="none" stroke="${hasAny ? "#E3C08D" : "#3A362F"}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"/>` +
    (hasAny ? `<circle cx="${lastX}" cy="${lastY}" r="2.2" fill="#E3C08D"/>` : "") +
    `</svg>`;
  return s;
}
