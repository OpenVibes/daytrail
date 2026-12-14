// Page lifecycle helpers: cleanup on navigation and debounced SSE subscriptions.
import { live } from "./api.js";

let cleanup = [];

export function leave() {
  for (const fn of cleanup) {
    try { fn(); } catch {}
  }
  cleanup = [];
}

export function onLeave(fn) {
  if (typeof fn === "function") cleanup.push(fn);
}

export function onLive(types, fn, wait = 260) {
  let t;
  const run = (e) => {
    clearTimeout(t);
    t = setTimeout(() => fn(e), wait);
  };
  onLeave(() => clearTimeout(t));
  for (const ty of [].concat(types)) {
    onLeave(live.on(ty, run));
  }
}

export function parseHash() {
  const [path, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const [route = "today", ...rest] = path.split("/").filter(Boolean);
  return { route, rest: rest.map(decodeURIComponent), query: new URLSearchParams(query) };
}
