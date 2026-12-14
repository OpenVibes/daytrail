// Shared components: persistent top bar with live SSE scan progress, ⌘K palette,
// artefact gallery tiles (with 4-frame video hover strip), detail drawer, split bar,
// 24-hour stacked strip, and macOS/Linux scanner install one-liners.

import { get, post, patch, live, qs } from "./api.js";
import {
  h, $, $$, icon, ago, bytes, dur, num, toast, fail, copy,
  modal, menu, clear, dayLabel, hhmm, plural, spanDur,
} from "./ui.js";
import {
  state, AGENTS, AGENT_NAME, SUBKIND_NAME, agentKey, agentVar,
} from "./state.js";

export const go = (hash) => {
  if (location.hash === hash) window.dispatchEvent(new HashChangeEvent("hashchange"));
  else location.hash = hash;
};

export const dot = (who) => {
  const k = agentKey(who);
  return h("span.dot." + k, { title: AGENT_NAME[k] || who || "Unknown" });
};

// ---------------------------------------------------------------------------- Top bar & live scan progress

export const NAV = [
  ["today", "Today"],
  ["calendar", "Calendar"],
  ["projects", "Projects"],
  ["library", "Library"],
  ["agents", "Agents"],
  ["computers", "Computers"],
];

export function buildShell() {
  const metaBtn = h("button.scan-meta", {
    type: "button",
    title: "Per-computer scan status",
    onclick: (e) => showScanMenu(e.currentTarget),
  });
  const scanBtn = h("button.btn.primary", {
    type: "button",
    id: "scan-btn",
    onclick: scanAll,
    title: "Ask every computer to scan now (S)",
  }, icon("scan", 15), h("span", "Scan"));

  const acct = h("button.avatar", {
    type: "button",
    title: "Account & settings",
    onclick: (e) => menu(e.currentTarget, [
      { label: "Settings", icon: "gear", href: "#/settings/account" },
      { label: "AI access & keys", icon: "key", href: "#/settings/access" },
      { label: "Local AI (Ollama)", icon: "sparkle", href: "#/settings/ai" },
      { label: "Activity & undo", icon: "history", href: "#/settings/activity" },
      "-",
      { label: "Sign out", icon: "x", run: signOut },
    ], {
      head: h("div",
        h("div", { style: { fontWeight: "620", fontSize: "13.5px" } }, state.me?.name || "Account"),
        h("div.muted.tiny.ellipsis", state.me?.email || "")),
    }),
  }, (state.me?.name || state.me?.email || "?")[0].toUpperCase());

  const top = h("header#top",
    h("a.brand", { href: "#/today", "aria-label": "Daytrail home" },
      h("img", { src: "/app/icon-256.png", alt: "" }),
      h("span", "Daytrail")),
    h("nav.nav", NAV.map(([k, l]) => h("a", { href: "#/" + k, "data-nav": k }, l))),
    h("select.mobile-nav", {
      "aria-label": "Go to section",
      onchange: (e) => go("#/" + e.target.value),
    }, h("option", { value: "", disabled: true }, "Sections"), NAV.map(([k, l]) => h("option", { value: k }, l))),
    h("div.spacer"),
    h("button.search-btn", { type: "button", title: "Jump anywhere (⌘K)", onclick: palette },
      icon("search", 15),
      h("span.label", "Search days, projects, files…"),
      h("span.kbd", "⌘K")),
    h("div.scanbox", metaBtn, scanBtn),
    acct
  );

  const strip = h("div#scan-strip.hidden");
  top._btn = scanBtn;
  top._meta = metaBtn;
  paintScan(top, strip);
  return { top, strip };
}

export function setActiveNav(route) {
  $$("#top .nav a").forEach((a) => a.classList.toggle("on", a.dataset.nav === route));
  const sections = $("#top .mobile-nav");
  if (sections) sections.value = route;
  const av = $("#top .avatar");
  if (av && state.me) av.textContent = (state.me.name || state.me.email || "?")[0].toUpperCase();
}

export async function refreshScan() {
  try {
    const [sc, dv] = await Promise.all([get("/scan/status"), get("/devices")]);
    state.scan = sc;
    state.devices = dv.devices;
  } catch {}
  paintScan();
}

export function applyScanEvent(e) {
  if (!state.scan) return;
  if (e.type === "scan.started") {
    const d = state.scan.devices.find((x) => x.device_id === e.device_id);
    if (d) {
      d.scanning = true;
      d.scan_requested_at = null;
      d.online = true;
      d.scan_wait_until = e.scan_wait_until;
      d.scan = { id: e.scan_id, trigger: e.trigger, status: "running", counts: { seen: 0, added: 0, changed: 0, removed: 0, commits: 0, sessions: 0 } };
      state.scan.scanning = true;
      paintScan();
    }
  } else if (e.type === "scan.progress") {
    const d = state.scan.devices.find((x) => x.device_id === e.device_id);
    if (d) {
      d.scanning = true;
      d.scan = { ...(d.scan || {}), id: e.scan_id, status: "running", counts: e.counts || {} };
      state.scan.scanning = true;
      paintScan();
    }
  }
}

let waitTimer;

export function scanActive(d, now = Date.now()) {
  return d.online && (d.scanning || d.scan_requested_at) && Date.parse(d.scan_wait_until) > now;
}

export function paintScan(bar = $("#top"), strip = $("#scan-strip")) {
  if (!bar) return;
  const st = state.scan;
  const btn = bar._btn || $("#scan-btn", bar);
  const meta = bar._meta || $(".scan-meta", bar);
  if (!st || !btn || !meta) return;

  clearTimeout(waitTimer);
  const now = Date.now();
  const active = st.devices.filter((d) => scanActive(d, now));
  const running = active.filter((d) => d.scanning);
  const asked = active.filter((d) => !d.scanning);
  for (const d of st.devices) {
    const deadline = Date.parse(d.scan_wait_until);
    let note;
    if ((d.scanning || d.scan_requested_at) && deadline <= now) note = "scan timed out";
    else if (d.scan_requested_at && !d.online) note = "offline, will scan when it's back";
    if (!note) continue;
    const key = [d.scan_wait_until || d.scan_requested_at, note].join("/");
    const storageKey = "dt.scanNotice." + d.device_id;
    if (sessionStorage.getItem(storageKey) !== key) {
      toast(d.name + " — " + note);
      sessionStorage.setItem(storageKey, key);
    }
  }
  if (active.length) {
    const next = Math.min(...active.map((d) => Date.parse(d.scan_wait_until)));
    waitTimer = setTimeout(() => paintScan(), next - now);
  }
  const labelSpan = btn.querySelector("span") || btn.lastChild;
  btn.disabled = running.length > 0;
  labelSpan.textContent = running.length ? `Scanning (${running.length})` : "Scan";

  clear(meta);
  if (running.length) {
    const d0 = running[0];
    const c = d0.scan?.counts || {};
    meta.append(
      h("div", h("b", d0.name), running.length > 1 ? ` +${running.length - 1}` : "", " · ", num(c.seen || 0), " seen"),
      h("div.tiny", `+${num(c.added || 0)} new · ${num(c.commits || 0)} commits`)
    );
  } else if (asked.length) {
    meta.append(
      h("div", h("b", asked.map((d) => d.name).join(", "))),
      h("div.tiny", "starting scan…")
    );
  } else if (!st.devices.length) {
    meta.textContent = "no computers yet";
  } else {
    const online = st.devices.filter((d) => d.online).length;
    meta.append(
      h("div", st.last_scan_at ? "last scan " + ago(st.last_scan_at) : "no scan yet"),
      h("div.tiny.faint", `${online}/${st.devices.length} online`)
    );
  }

  if (strip) {
    if (running.length || asked.length) {
      strip.classList.remove("hidden");
      strip.replaceChildren(
        h("span.muted.tiny", { style: { textTransform: "uppercase", letterSpacing: ".06em", fontWeight: "640" } },
          running.length ? "Live scan" : "Scan requested"),
        ...running.map((d) => {
          const c = d.scan?.counts || {};
          return h("div.scan-dev-pill",
            h("span.dot.warn"),
            h("b", d.name),
            h("div.scan-bar-track", h("div.scan-bar-fill")),
            h("span.mono.tiny.text2",
              `${num(c.seen || 0)} seen · +${num(c.added || 0)} new` +
              (c.changed ? ` · ${num(c.changed)} chg` : "") +
              (c.commits ? ` · ${num(c.commits)} commits` : ""))
          );
        }),
        ...asked.map((d) => h("div.scan-dev-pill",
          h("span.dot.on"),
          h("b", d.name),
          h("span.muted.tiny", "waking scanner…")))
      );
    } else {
      strip.classList.add("hidden");
      clear(strip);
    }
  }
}

function showScanMenu(anchor) {
  const devs = state.scan?.devices || [];
  if (!devs.length) {
    go("#/computers");
    return;
  }
  menu(anchor, [
    ...devs.map((d) => ({
      icon: "server",
      label: `${d.name} — ${scanActive(d) && d.scanning ? `scanning (${num(d.scan?.counts?.seen || 0)} seen)` : scanActive(d) ? "requested" : (d.online ? "online" : "offline")}` +
        (d.last_scan?.finished_at ? ` · ${ago(d.last_scan.finished_at)}` : ""),
      run: async () => {
        try {
          await post(`/devices/${d.device_id}/scan`);
          toast(`Asked ${d.name} to scan`);
          await refreshScan();
        } catch (e) { fail(e); }
      },
    })),
    "-",
    { label: "Scan every computer now", icon: "scan", run: scanAll },
    { label: "Manage computers", icon: "laptop", href: "#/computers" },
  ], { head: h("div.tiny.muted", "Click a computer to scan just that one") });
}

export async function scanAll() {
  if (!state.devices.length) {
    toast("Add a computer first to start scanning");
    go("#/computers");
    return;
  }
  try {
    const r = await post("/scans/request", {});
    toast(r.requested?.length ? `Asked ${plural(r.requested.length, "computer")} to scan` : "No enabled computers to scan");
    await refreshScan();
  } catch (e) {
    fail(e);
  }
}

async function signOut() {
  try { await post("/auth/logout"); } catch {}
  live.stop();
  state.me = null;
  go("#/login");
}

// ---------------------------------------------------------------------------- ⌘K Command Palette

export function palette() {
  if ($(".palette-box")) return;
  const input = h("input", { placeholder: "Jump to a day (2026-12-14), project, artefact, or action…", "aria-label": "Command palette" });
  const res = h("div.palette-res");
  let items = [], sel = 0, token = 0;

  const m = modal(
    h("div",
      h("div.palette-top", icon("search", 16), input, h("span.kbd", "ESC")),
      res,
      h("div.palette-foot",
        h("span", "↑↓ navigate"),
        h("span", "↵ open"),
        h("span", "S scan · T today · ←/→ day"))
    ),
    { cls: "palette-box" }
  );

  const run = (it) => {
    m.close();
    if (it.hash) go(it.hash);
    else it.run?.();
  };

  const baseItems = () => [
    { group: "Actions", label: "Scan all computers now", hint: "Shortcut: S", icon: "scan", run: scanAll },
    { group: "Actions", label: "Jump to Today", hint: "Shortcut: T", icon: "calendar", hash: "#/today" },
    { group: "Actions", label: "Jump to Yesterday", hint: "Yesterday's trail", icon: "calendar", hash: "#/today/yesterday" },
    ...NAV.map(([k, l]) => ({ group: "Sections", label: l, hint: "#/" + k, icon: k === "computers" ? "laptop" : k === "agents" ? "agent" : k === "projects" ? "folder" : k === "library" ? "grid" : "calendar", hash: "#/" + k })),
    { group: "Settings", label: "Add or configure a computer", hint: "macOS & Linux one-liners", icon: "terminal", hash: "#/computers" },
    { group: "Settings", label: "API keys & connect Claude Code / Codex (MCP)", hint: "Settings → AI access", icon: "key", hash: "#/settings/access" },
    { group: "Settings", label: "Local AI & vision model (Ollama)", hint: "Settings → AI", icon: "sparkle", hash: "#/settings/ai" },
    { group: "Settings", label: "Activity log & undo", hint: "Settings → Activity", icon: "history", hash: "#/settings/activity" },
    { group: "Settings", label: "Account, password & sessions", hint: "Settings → Account", icon: "user", hash: "#/settings/account" },
  ];

  const draw = () => {
    clear(res);
    let last = "";
    items.forEach((it, i) => {
      if (it.group !== last) {
        res.append(h("div.palette-grp", it.group));
        last = it.group;
      }
      const lead = it.thumb
        ? h("div.p-thumb", h("img", { src: it.thumb, alt: "" }))
        : it.dot
          ? dot(it.dot)
          : h("div.p-thumb", icon(it.icon || "file", 14));
      res.append(
        h("div.palette-it" + (i === sel ? ".sel" : ""), {
          onmousemove: () => { if (sel !== i) { sel = i; draw(); } },
          onclick: () => run(it),
        },
          lead,
          h("span.grow.ellipsis", it.label),
          it.hint ? h("span.muted.tiny.ellipsis", { style: { maxWidth: "240px" } }, it.hint) : null)
      );
    });
    if (!items.length) {
      res.append(h("div.muted.small", { style: { padding: "18px 14px", textAlign: "center" } }, "Nothing matches that query."));
    }
    res.querySelector(".palette-it.sel")?.scrollIntoView({ block: "nearest" });
  };

  const search = async () => {
    const q = input.value.trim();
    const my = ++token;
    if (!q) {
      items = baseItems();
      sel = 0;
      draw();
      return;
    }
    const found = [];
    if (/^\d{4}-\d{2}-\d{2}$/.test(q)) {
      found.push({ group: "Days", label: dayLabel(q), hint: q, icon: "calendar", hash: "#/today/" + q });
    }
    if (/^(today|yesterday)$/i.test(q)) {
      found.push({ group: "Days", label: q[0].toUpperCase() + q.slice(1).toLowerCase(), icon: "calendar", hash: "#/today/" + q.toLowerCase() });
    }
    try {
      const r = await get("/search" + qs({ q }));
      if (my !== token) return;
      for (const d of r.days || []) {
        if (!found.some((f) => f.hash === "#/today/" + d.day)) {
          found.push({ group: "Days", label: dayLabel(d.day), hint: d.headline, icon: "calendar", hash: "#/today/" + d.day });
        }
      }
      for (const p of r.projects || []) {
        found.push({ group: "Projects", label: p.name, hint: "Open project", icon: "folder", hash: "#/projects/" + p.id });
      }
      for (const i of r.items || []) {
        found.push({
          group: "Artefacts",
          label: i.name,
          hint: [i.project || "loose", kindWord(i)].filter(Boolean).join(" · "),
          thumb: i.thumb_url,
          dot: !i.thumb_url ? i.made_by : null,
          icon: i.kind,
          run: () => openItem(i.id),
        });
      }
    } catch {}
    const low = q.toLowerCase();
    for (const b of baseItems()) {
      if ((b.label + " " + (b.hint || "")).toLowerCase().includes(low)) found.push(b);
    }
    items = found;
    sel = 0;
    draw();
  };

  let timer;
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(search, 120); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { sel = Math.min(Math.max(0, items.length - 1), sel + 1); draw(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); draw(); e.preventDefault(); }
    else if (e.key === "Enter" && items[sel]) { e.preventDefault(); run(items[sel]); }
  });

  items = baseItems();
  draw();
  setTimeout(() => input.focus(), 20);
}

// ---------------------------------------------------------------------------- Artefact tiles & gallery

export const kindWord = (i) => {
  if (i.kind === "app") return (i.subkind || "app").toUpperCase();
  if (i.subkind && i.subkind !== i.kind) return SUBKIND_NAME[i.subkind] || i.subkind;
  return i.kind;
};

export function tile(item, delay = 0, { onChanged } = {}) {
  const hasStrip = item.kind === "video" && !!item.strip_url;
  const pic = h("div.pic");

  if (item.thumb_url) {
    pic.append(h("img.main-thumb", { src: item.thumb_url, loading: "lazy", alt: item.name }));
  } else {
    pic.append(
      h("div.kindtile",
        icon(item.kind || "file", 26),
        h("b", item.kind === "app" ? (item.subkind || "APP") : (item.subkind || item.kind)))
    );
  }

  if (hasStrip) {
    // 2x2 storyboard grid slicing the 4x160 horizontal strip cleanly at 0%, 33.333%, 66.667%, 100%
    const grid = h("div.strip-grid",
      [0, 1, 2, 3].map((idx) => h("div.strip-cell", {
        style: {
          backgroundImage: `url("${item.strip_url}")`,
          backgroundPosition: `${(idx / 3) * 100}% center`,
        },
      }, h("span", `${idx + 1}/4`)))
    );
    pic.append(grid, h("span.strip-hint", "4 frames"));
  }

  const m = item.meta || {};
  const badges = h("div.badges", h("span.badge", kindWord(item)));
  if (m.version) badges.append(h("span.badge.accent", "v" + m.version));
  if (m.duration) badges.append(h("span.badge", dur(m.duration)));
  else if (m.pages) badges.append(h("span.badge", `${m.pages}p`));
  else if (m.width && m.height && !item.thumb_url) badges.append(h("span.badge", `${m.width}×${m.height}`));
  badges.append(h("span.badge", bytes(item.size)));
  pic.append(badges);

  const subParts = [item.project || "loose file", item.device || ""].filter(Boolean);
  if (item.copies) subParts.push(`+${item.copies} cop${item.copies === 1 ? "y" : "ies"}`);

  return h("article.tilecard.rise" + (item.removed ? ".gone" : "") + (hasStrip ? ".has-strip" : ""), {
    style: { "--i": Math.min(delay, 20) },
    tabindex: "0",
    onclick: () => openItem(item.id, { onChanged }),
    onkeydown: (e) => { if (e.key === "Enter") openItem(item.id, { onChanged }); },
    title: item.path,
  },
    pic,
    h("div.info",
      h("div.nm", dot(item.made_by), h("span.ellipsis", item.name)),
      h("div.sub.ellipsis", subParts.join(" · ")),
      item.caption ? h("div.cap.ellipsis", item.caption) : null)
  );
}

export function gallery(items, opts = {}) {
  return h("div.gallery", items.map((it, i) => tile(it, i, opts)));
}

// ---------------------------------------------------------------------------- Split bar & 24-hour strip

export function splitBar(countsOrStats) {
  const isStats = countsOrStats && typeof countsOrStats === "object" && ("by_made_by" in countsOrStats || "commits_by" in countsOrStats);
  const wrap = h("div");
  let mode = "all";

  const getMap = () => {
    if (!isStats) return countsOrStats || {};
    if (mode === "files") return countsOrStats.by_made_by || {};
    if (mode === "commits") return countsOrStats.commits_by || {};
    const out = {};
    for (const src of [countsOrStats.by_made_by || {}, countsOrStats.commits_by || {}]) {
      for (const [k, v] of Object.entries(src)) out[k] = (out[k] || 0) + v;
    }
    return out;
  };

  const paint = () => {
    const counts = getMap();
    const entries = AGENTS.filter((a) => counts[a] > 0).map((a) => [a, counts[a]]);
    const total = entries.reduce((s, [, n]) => s + n, 0);

    const toggle = isStats && ((countsOrStats.artefacts || 0) > 0 && (countsOrStats.commits || 0) > 0)
      ? h("div.seg",
        [["all", "All"], ["files", "Files"], ["commits", "Commits"]].map(([k, l]) =>
          h("button" + (mode === k ? ".on" : ""), { type: "button", onclick: () => { mode = k; paint(); } }, l)))
      : null;

    wrap.replaceChildren(
      toggle ? h("div.row-between", { style: { marginBottom: "10px" } }, h("span.muted.small", `${num(total)} total`), toggle) : null,
      h("div.split", total
        ? entries.map(([a, n]) => h("i", {
          style: { width: (n / total * 100).toFixed(2) + "%", background: agentVar(a) },
          title: `${AGENT_NAME[a]}: ${num(n)} (${Math.round(n / total * 100)}%)`,
        }))
        : null),
      h("div.legend", entries.length
        ? entries.map(([a, n]) => h("span.legend-item",
          dot(a),
          h("span", AGENT_NAME[a]),
          h("b.num", num(n)),
          h("span.faint.num", `${Math.round(n / total * 100)}%`)))
        : h("span.muted.small", "No attributed artefacts or commits on this day."))
    );
  };

  paint();
  return wrap;
}

export function hourStrip(hourly = {}) {
  const who = AGENTS.filter((a) => Array.isArray(hourly[a]) && hourly[a].some((n) => n > 0));
  const totals = Array.from({ length: 24 }, (_, i) => who.reduce((s, a) => s + (hourly[a]?.[i] || 0), 0));
  const max = Math.max(1, ...totals);
  const sumAll = totals.reduce((a, b) => a + b, 0);
  const peakIdx = totals.indexOf(Math.max(...totals));

  const defaultText = sumAll
    ? `Peak ${String(peakIdx).padStart(2, "0")}:00 (${num(totals[peakIdx])})`
    : "No timestamped activity";
  const readout = h("div.muted.tiny.num", { style: { minHeight: "16px", marginBottom: "6px", textAlign: "right" } }, defaultText);

  const cols = [];
  for (let i = 0; i < 24; i++) {
    const hh = String(i).padStart(2, "0");
    const parts = who.filter((a) => hourly[a][i] > 0).map((a) => `${AGENT_NAME[a]} ${hourly[a][i]}`);
    const label = totals[i] ? `${hh}:00–${hh}:59 · ${totals[i]} (${parts.join(", ")})` : `${hh}:00 · quiet`;
    const col = h("div.h", {
      title: label,
      onmouseenter: () => { readout.textContent = label; },
      onmouseleave: () => { readout.textContent = defaultText; },
    });
    for (const a of who) {
      const v = hourly[a][i];
      if (v) {
        col.append(h("i", {
          style: { height: Math.max(6, (v / max) * 100).toFixed(1) + "%", background: agentVar(a) },
        }));
      }
    }
    cols.push(col);
  }

  return h("div",
    readout,
    h("div.hours", cols),
    h("div.hours-axis", Array.from({ length: 24 }, (_, i) => h("span", i % 3 === 0 ? String(i).padStart(2, "0") : "")))
  );
}

// ---------------------------------------------------------------------------- Artefact Detail Drawer

export async function openItem(id, { onChanged } = {}) {
  let item;
  try {
    item = (await get("/items/" + id)).item;
  } catch (e) {
    return fail(e);
  }
  $$(".drawer, .drawer-back").forEach((n) => n.remove());
  const close = () => {
    back.remove();
    dr.remove();
    document.removeEventListener("keydown", esc, true);
  };
  const esc = (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      close();
    }
  };
  const back = h("div.drawer-back", { onclick: close });

  const heroMain = h("div.hero-main");
  if (item.thumb_url) {
    heroMain.append(h("img", { src: item.thumb_url, alt: item.name }));
  } else {
    heroMain.append(h("div.kindtile", { style: { padding: "36px" } }, icon(item.kind, 32), h("b", kindWord(item))));
  }
  const hero = h("div.hero",
    heroMain,
    item.strip_url ? h("div.hero-strip",
      h("div.tiny.muted", { style: { marginBottom: "4px" } }, "4-frame preview strip"),
      h("img", { src: item.strip_url, alt: "4-frame strip" })) : null
  );

  const m = item.meta || {};
  const statusPills = [
    item.removed ? h("span.pill.bad", "Removed from disk") : null,
    item.hidden ? h("span.pill.acc", "Hidden") : null,
    item.baseline ? h("span.pill", "Baseline") : null,
    item.copies ? h("span.pill.acc", `+${item.copies} identical cop${item.copies === 1 ? "y" : "ies"}`) : null,
  ].filter(Boolean);

  const rows = [
    ["Kind", `${kindWord(item)}${item.kind !== kindWord(item).toLowerCase() ? ` (${item.kind})` : ""}`],
    m.version ? ["Version", `${m.version}${m.version_code ? ` (code ${m.version_code})` : ""}`] : null,
    m.bundle_id ? ["Package / ID", h("span.mono", m.bundle_id)] : null,
    m.width && m.height ? ["Dimensions", `${m.width} × ${m.height} px`] : null,
    m.duration ? ["Video", [dur(m.duration), m.fps ? `${m.fps} fps` : "", m.codec || ""].filter(Boolean).join(" · ")] : null,
    m.pages ? ["Pages", plural(m.pages, "page")] : null,
    m.camera ? ["Camera", m.camera] : null,
    ["Size", bytes(item.size)],
    ["Computer", h("a", { href: "#/computers", onclick: close }, item.device || `Device #${item.device_id}`)],
    ["Project", item.project
      ? h("a", { href: "#/library" + qs({ project: item.project }), onclick: close }, item.project)
      : h("span.muted", "(loose file in watched folder)")],
    ["Made", h("a", { href: "#/today/" + item.day, onclick: close }, `${dayLabel(item.day)} · ${hhmm(item.made_at)}`)],
    ["Made by", h("div",
      h("div.row", dot(item.made_by), h("b", AGENT_NAME[item.made_by] || item.made_by)),
      item.made_by_evidence ? h("div.muted.tiny", { style: { marginTop: "2px" } }, item.made_by_evidence) : null)],
    item.session ? ["Agent session", h("a.panel", {
      href: "#/agents" + qs({ agent: item.session.agent, day: item.session.day }),
      onclick: close,
      style: { display: "block", padding: "8px 10px", textDecoration: "none", marginTop: "2px" },
    },
      h("div.row", dot(item.session.agent), h("b.small", AGENT_NAME[item.session.agent]), h("span.faint.tiny.num", `${dayLabel(item.session.day, false)} ${hhmm(item.session.started_at)}`)),
      h("div.small.text2", { style: { marginTop: "2px" } }, item.session.title || "(no prompt recorded)"),
      h("div.tiny.muted", { style: { marginTop: "2px" } }, [
        plural(item.session.prompts, "prompt"),
        item.session.files_written?.length ? `${item.session.files_written.length} files written` : "",
        spanDur(item.session.started_at, item.session.ended_at),
      ].filter(Boolean).join(" · "))
    )] : null,
    ["First seen", item.first_seen ? `${ago(item.first_seen)} (${dayLabel(item.first_seen.slice(0, 10), false)})` : "—"],
    ["Last seen", item.last_seen ? ago(item.last_seen) : "—"],
    item.copies && item.copy_paths?.length ? ["Duplicate paths", h("div.col", { style: { gap: "4px" } },
      item.copy_paths.map((p) => h("div.row",
        h("span.mono.tiny.muted.grow", { style: { wordBreak: "break-all" } }, p),
        h("button.icon-btn", { title: "Copy path", onclick: () => copy(p, "Path copied") }, icon("copy", 13))))
    )] : null,
  ].filter(Boolean);

  const cap = h("input.text", { value: item.caption || "", placeholder: "Short description (AI or yours)…" });
  const saveCap = async () => {
    try {
      const r = await patch("/items/" + id, { caption: cap.value });
      item = r.item;
      toast("Caption saved", { action: { label: "Activity", fn: () => { close(); go("#/settings/activity"); } } });
      onChanged?.(item);
    } catch (e) { fail(e); }
  };
  cap.addEventListener("keydown", (e) => { if (e.key === "Enter") saveCap(); });

  const toggleHide = async () => {
    try {
      const nextHidden = !item.hidden;
      const r = await patch("/items/" + id, { hidden: nextHidden });
      item = r.item;
      toast(nextHidden ? "Artefact hidden" : "Artefact restored", {
        action: {
          label: "Undo",
          fn: async () => {
            try {
              const acts = (await get("/activity?limit=5")).activity;
              const hit = acts.find((a) => a.can_undo && a.action === "item.hide");
              if (hit) {
                await post(`/activity/${hit.id}/undo`);
                toast("Undone");
                onChanged?.();
                window.dispatchEvent(new HashChangeEvent("hashchange"));
              }
            } catch (err) { fail(err); }
          },
        },
      });
      close();
      if (onChanged) onChanged(item);
      else window.dispatchEvent(new HashChangeEvent("hashchange"));
    } catch (e) { fail(e); }
  };

  const dr = h("aside.drawer", { role: "dialog", "aria-label": item.name },
    h("div.row",
      dot(item.made_by),
      h("h3.grow.ellipsis", { title: item.name }, item.name),
      h("button.icon-btn", { type: "button", onclick: close, title: "Close (Esc)" }, icon("x", 18))),
    statusPills.length ? h("div.row.wrap", statusPills) : null,
    hero,
    h("div.pathbox",
      h("span.mono", item.path),
      h("button.btn.sm", { type: "button", onclick: () => copy(item.path, "Path copied") }, icon("copy", 13), "Copy")),
    h("dl.kv", rows.flatMap(([k, v]) => [h("dt", k), h("dd", v)])),
    h("div", { style: { borderTop: "1px solid var(--line)", paddingTop: "12px" } },
      h("div.muted.small", { style: { marginBottom: "5px" } }, "Caption"),
      h("div.row", cap, h("button.btn", { type: "button", onclick: saveCap }, "Save"))),
    h("div.row-between", { style: { borderTop: "1px solid var(--line)", paddingTop: "12px" } },
      h("button.btn", { type: "button", onclick: toggleHide },
        icon(item.hidden ? "eye" : "eyeoff", 14),
        item.hidden ? "Unhide artefact" : "Hide from trail"),
      h("a.btn.ghost.sm", { href: "#/today/" + item.day, onclick: close }, "Open day →"))
  );

  document.body.append(back, dr);
  document.addEventListener("keydown", esc, true);
}

// ---------------------------------------------------------------------------- Scanner One-Liners (macOS & Linux)

export function makeInstallLine(key, serverUrl, os = "linux") {
  const srv = (serverUrl || location.origin).trim().replace(/\/+$/, "");
  const bin = "~/.local/bin/daytrail-scan";
  const runner = os === "mac" ? `/usr/bin/python3 ${bin}` : bin;
  return `mkdir -p ~/.local/bin && curl -fsS ${srv}/scanner.py -o ${bin} && chmod +x ${bin} && ${runner} login ${srv} --key ${key} && ${runner} install-service`;
}

export function cmdBlock(text, label = "Copied command") {
  return h("div.cmd",
    h("span", text),
    h("button.btn.sm.copy-btn", { type: "button", onclick: () => copy(text, label) }, icon("copy", 13), "Copy")
  );
}

export function installOneLiners(token = "<your-scanner-key>", { osHint = "mac", title } = {}) {
  let activeOs = osHint === "linux" ? "linux" : "mac";
  let srv = location.origin;
  const wrap = h("div.col", { style: { gap: "10px" } });
  const srvInput = h("input.text.mono", {
    value: srv,
    placeholder: "http://100.64.0.1:8940",
    oninput: (e) => { srv = e.target.value; paintBody(); },
  });
  const body = h("div.col", { style: { gap: "8px" } });

  const paintBody = () => {
    const macLine = makeInstallLine(token, srv, "mac");
    const linuxLine = makeInstallLine(token, srv, "linux");
    body.replaceChildren(
      h("div.row-between.wrap",
        h("div.seg",
          h("button" + (activeOs === "mac" ? ".on" : ""), { type: "button", onclick: () => { activeOs = "mac"; paintBody(); } }, icon("laptop", 14), "macOS (launchd)"),
          h("button" + (activeOs === "linux" ? ".on" : ""), { type: "button", onclick: () => { activeOs = "linux"; paintBody(); } }, icon("server", 14), "Linux (systemd)")),
        h("span.muted.tiny", activeOs === "mac"
          ? "Uses built-in /usr/bin/python3 (3.9+) · ~/Library/LaunchAgents · no sudo"
          : "User unit ~/.config/systemd/user/daytrail-scanner.service · no sudo")
      ),
      cmdBlock(activeOs === "mac" ? macLine : linuxLine, `Copied ${activeOs === "mac" ? "macOS" : "Linux"} install one-liner`)
    );
  };

  paintBody();
  wrap.append(
    title ? h("div.small", { style: { fontWeight: "600" } }, title) : null,
    h("label.field", "Server address reachable from that computer (e.g. Tailscale IP)", srvInput),
    body
  );
  return wrap;
}
