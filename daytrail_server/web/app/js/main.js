// App shell, hash router, sign-in / owner setup, live SSE wiring, and keyboard shortcuts.

import { get, post, live, ApiError } from "./api.js";
import { h, $, $$, clear, toast, num, isoDay, shiftDay } from "./ui.js";
import { state } from "./state.js";
import { leave, parseHash } from "./nav.js";
import {
  buildShell, setActiveNav, refreshScan, applyScanEvent, scanAll, palette, go,
} from "./components.js";

const root = $("#app");
let currentRoute = "today";

const PAGES = {
  today: () => import("./pages/today.js"),
  calendar: () => import("./pages/calendar.js"),
  projects: () => import("./pages/projects.js"),
  library: () => import("./pages/library.js"),
  agents: () => import("./pages/agents.js"),
  computers: () => import("./pages/computers.js"),
  settings: () => import("./pages/settings.js"),
};

function ensureShell() {
  if ($("#main", root)) return $("#main", root);
  clear(root);
  const { top, strip } = buildShell();
  const main = h("main#main");
  root.append(top, strip, main);
  return main;
}

async function render() {
  leave();
  $$(".menu, .drawer, .drawer-back, .modal-back").forEach((el) => el.remove());
  const { route, rest, query } = parseHash();
  if (route === "login") return authPage();

  if (!state.me) {
    try {
      state.me = (await get("/auth/me")).user;
    } catch {
      return authPage();
    }
    live.start();
    await refreshScan();
  }

  const main = ensureShell();
  const navKey = route === "settings" ? "" : (PAGES[route] ? route : "today");
  setActiveNav(navKey);
  clear(main);

  const loader = PAGES[route] || PAGES.today;
  currentRoute = PAGES[route] ? route : "today";
  try {
    const mod = await loader();
    await mod.page(main, rest, query);
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return;
    main.append(
      h("div.page",
        h("div.empty",
          h("b", "That page could not load"),
          h("p", e.message || String(e)),
          h("div.actions", h("a.btn", { href: "#/today" }, "Back to Today"))))
    );
    console.error(e);
  }
}

// ---------------------------------------------------------------------------- Sign in / Owner setup

async function authPage() {
  leave();
  clear(root);
  live.stop();
  state.me = null;

  let st = { needs_owner: false, registration_open: false };
  try { st = await get("/auth/state"); } catch {}
  let registering = !!st.needs_owner;

  const box = h("div.auth-card");
  const drawForm = () => {
    const email = h("input.text", {
      type: "email",
      placeholder: "you@example.com",
      autocomplete: "email",
      required: true,
    });
    const name = h("input.text", {
      placeholder: "Your name (optional)",
      autocomplete: "name",
    });
    const pw = h("input.text", {
      type: "password",
      placeholder: "At least 10 characters",
      autocomplete: registering ? "new-password" : "current-password",
      required: true,
    });
    const err = h("div.err");
    const submitBtn = h("button.btn.primary.big", {
      type: "submit",
      style: { width: "100%", justifyContent: "center" },
    }, registering ? (st.needs_owner ? "Create owner account" : "Create account") : "Sign in");

    const submit = async (e) => {
      e.preventDefault();
      err.textContent = "";
      submitBtn.disabled = true;
      try {
        const body = registering
          ? { email: email.value.trim(), password: pw.value, name: name.value.trim() }
          : { email: email.value.trim(), password: pw.value, device: "Browser" };
        const r = await post(registering ? "/auth/register" : "/auth/login", body);
        state.me = r.user;
        live.start();
        await refreshScan();
        go("#/today");
      } catch (x) {
        err.textContent = x.message || "Could not sign in.";
      } finally {
        submitBtn.disabled = false;
      }
    };

    box.replaceChildren(
      h("div.auth-logo",
        h("img", { src: "/app/icon-256.png", alt: "Daytrail" }),
        h("div",
          h("h1", st.needs_owner ? "Set up Daytrail" : "Daytrail"),
          h("div.muted.small", "Every day leaves a trail."))),
      h("form.panel.col", { onsubmit: submit, style: { gap: "12px", padding: "20px" } },
        h("div.muted.small", st.needs_owner
          ? "Create the first account. It becomes the owner and sign-up then closes."
          : registering
            ? "Create an account on this Daytrail server."
            : "Sign in to see what you and your coding agents built."),
        registering ? h("label.field", "Name", name) : null,
        h("label.field", "Email", email),
        h("label.field", "Password", pw),
        err,
        submitBtn,
        !st.needs_owner && st.registration_open
          ? h("button.btn.ghost.sm", {
            type: "button",
            onclick: () => { registering = !registering; drawForm(); },
          }, registering ? "Already have an account? Sign in" : "Need an account? Register")
          : null)
    );
    setTimeout(() => (registering && st.needs_owner ? name : email).focus(), 20);
  };

  root.append(h("div.auth-wrap", box));
  drawForm();
}

// ---------------------------------------------------------------------------- Global Keyboard Shortcuts
// ⌘K / Ctrl+K / / : Jump palette
// S               : Scan all computers
// T               : Today
// ← / →           : Previous / Next day (on Today view)

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (state.me) palette();
    return;
  }
  const tag = (e.target?.tagName || "").toLowerCase();
  if (e.metaKey || e.ctrlKey || e.altKey || ["input", "textarea", "select"].includes(tag) || e.target?.isContentEditable) {
    return;
  }
  if (!state.me || $(".modal-back") || $(".drawer")) return;

  const k = e.key.toLowerCase();
  if (k === "s") {
    e.preventDefault();
    scanAll();
  } else if (k === "t") {
    e.preventDefault();
    go("#/today");
  } else if (k === "/") {
    e.preventDefault();
    palette();
  } else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && currentRoute === "today") {
    const base = state.currentDay || state.todayDay || isoDay(new Date());
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      go("#/today/" + shiftDay(base, -1));
    } else if (!state.todayDay || base < state.todayDay) {
      e.preventDefault();
      const nxt = shiftDay(base, 1);
      go(nxt === state.todayDay ? "#/today" : "#/today/" + nxt);
    }
  }
});

// ---------------------------------------------------------------------------- Live SSE Listeners

let refreshTimer;
const queueRefresh = (ms = 220) => {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refreshScan, ms);
};

for (const ty of ["scan.requested", "scan.started", "scan.progress"]) {
  live.on(ty, (e) => {
    applyScanEvent(e);
    if (ty !== "scan.progress") queueRefresh(150);
  });
}

for (const ty of ["connected", "scan.finished", "device.online", "device.offline", "device.changed"]) {
  live.on(ty, () => queueRefresh(120));
}

live.on("scan.finished", (e) => {
  const c = e.counts || {};
  const parts = [`${num(c.added || 0)} new`];
  if (c.changed) parts.push(`${num(c.changed)} changed`);
  if (c.commits) parts.push(`${num(c.commits)} commits`);
  toast(`${e.device || "Computer"} finished scan: ${parts.join(", ")}`);
});

window.addEventListener("hashchange", render);
if (!location.hash || location.hash === "#" || location.hash === "#/") {
  history.replaceState(null, "", "#/today");
}
render();
