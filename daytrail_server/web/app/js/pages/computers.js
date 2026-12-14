// Computers: device cards with online presence, Scan now, recent scan history, editable settings,
// key rotation, and Add a computer with ready-to-paste macOS (launchd) & Linux (systemd) one-liners.

import { get, post, patch, del } from "../api.js";
import { h, icon, ago, num, toast, fail, confirmBox, plural } from "../ui.js";
import { state } from "../state.js";
import { refreshScan, scanActive, installOneLiners } from "../components.js";
import { onLive } from "../nav.js";

const OS_LABEL = { mac: "macOS", linux: "Linux", other: "Other" };

function addComputerCard(onAdded, { startOpen = false } = {}) {
  const nameIn = h("input.text", { placeholder: "e.g. Studio Mac or Home Server" });
  const osSel = h("select.text", { style: { width: "100%" } },
    h("option", { value: "mac" }, "macOS (LaunchAgent)"),
    h("option", { value: "linux" }, "Linux (systemd --user)"),
    h("option", { value: "other" }, "Other (Python 3.9+)")
  );
  const rootsIn = h("input.text.mono", { value: "~/Desktop", placeholder: "~/Desktop, ~/Projects" });
  const everyIn = h("input.text", { type: "number", min: "0", step: "0.5", value: "3" });
  const resultBox = h("div");
  const previewWrap = h("details", { open: startOpen },
    h("summary.small.muted", { style: { cursor: "pointer", userSelect: "none" } },
      "Preview macOS & Linux install one-liners"),
    h("div", { style: { marginTop: "10px" } },
      installOneLiners("dtk_<generated-on-add>", { osHint: "mac" }))
  );

  const submit = async (e) => {
    e?.preventDefault();
    if (!nameIn.value.trim()) { nameIn.focus(); return; }
    try {
      const roots = rootsIn.value.split(",").map((x) => x.trim()).filter(Boolean);
      const r = await post("/devices", {
        name: nameIn.value.trim(),
        os: osSel.value,
        roots: roots.length ? roots : ["~/Desktop"],
        auto_every_hours: parseFloat(everyIn.value || "3"),
      });
      await refreshScan();
      previewWrap.remove();
      resultBox.replaceChildren(
        h("div.newkey-box",
          h("div.row-between.wrap",
            h("b", `${r.device.name} added — paste on that computer`),
            h("span.pill.acc.mono", `Key: ${r.token.slice(0, 12)}… (shown once)`)),
          h("div.small.text2",
            "Run this single line in a terminal on that computer. It downloads the stdlib-only Python 3.9+ scanner, signs in with this computer's key, and starts the user background service (no sudo)."),
          installOneLiners(r.token, { osHint: r.device.os }),
          h("div.row", { style: { justifyContent: "flex-end", marginTop: "4px" } },
            h("button.btn.primary", { type: "button", onclick: () => onAdded() }, "Done")))
      );
      nameIn.value = "";
    } catch (err) { fail(err); }
  };

  return h("div.panel.dev-card.rise",
    h("div.row-between.wrap",
      h("h2", "Add a computer"),
      h("span.muted.tiny", "Python 3.9+ stdlib only · zero dependencies")),
    h("form.col", { onsubmit: submit, style: { gap: "11px" } },
      h("div.grid.cols-2",
        h("label.field", "Computer name", nameIn),
        h("label.field", "Operating system", osSel)),
      h("div.grid.cols-2",
        h("label.field", "Watched folders (comma separated)", rootsIn),
        h("label.field", "Auto-scan every (hours, 0 = manual only)", everyIn)),
      h("div.row-between.wrap",
        h("span.muted.tiny", "Creates a dedicated `scanner` API key bound only to this computer."),
        h("button.btn.primary", { type: "submit" }, icon("plus", 14), "Add computer"))),
    resultBox,
    previewWrap
  );
}

function deviceCard(d, idx, reload) {
  const nameIn = h("input.text", { value: d.name });
  const osSel = h("select.text", { style: { width: "100%" } },
    ["mac", "linux", "other"].map((o) => h("option", { value: o, selected: d.os === o }, OS_LABEL[o]))
  );
  const rootsIn = h("input.text.mono", { value: (d.roots || ["~/Desktop"]).join(", ") });
  const ignoreIn = h("textarea.text.mono", {
    rows: 2,
    placeholder: "Extra ignore globs, e.g. *.tmp, scratch/*, old-builds",
  }, (d.ignore || []).join("\n"));
  const everyIn = h("input.text", { type: "number", min: "0", step: "0.5", value: d.auto_every_hours });
  const backIn = h("input.text", { type: "number", min: "0", max: "3650", value: d.backfill_days });
  const logsChk = h("input", { type: "checkbox", checked: d.read_agent_logs });
  const enChk = h("input", { type: "checkbox", checked: d.enabled });
  const keyBox = h("div");
  const scansBox = h("div");

  const save = async () => {
    try {
      await patch("/devices/" + d.id, {
        name: nameIn.value.trim(),
        os: osSel.value,
        roots: rootsIn.value.split(",").map((x) => x.trim()).filter(Boolean),
        ignore: ignoreIn.value.split(/[\n,]/).map((x) => x.trim()).filter(Boolean),
        auto_every_hours: parseFloat(everyIn.value || "0"),
        backfill_days: parseInt(backIn.value || "0", 10),
        read_agent_logs: logsChk.checked,
        enabled: enChk.checked,
      });
      toast(`Saved settings for ${nameIn.value.trim() || d.name}`);
      await refreshScan();
      reload();
    } catch (e) { fail(e); }
  };

  const loadRecentScans = async (detailsEl) => {
    if (!detailsEl.open || scansBox.dataset.loaded) return;
    scansBox.dataset.loaded = "1";
    scansBox.replaceChildren(h("div.muted.tiny", "Loading recent scans…"));
    try {
      const { scans } = await get(`/scans?device=${d.id}&limit=6`);
      scansBox.replaceChildren(
        scans.length
          ? h("div.col", { style: { gap: "4px", marginTop: "6px" } }, scans.map((s) =>
            h("div.row.wrap.tiny", { style: { padding: "4px 8px", background: "var(--ground)", borderRadius: "3px", border: "1px solid var(--line)" } },
              h("span.pill." + (s.status === "done" ? "ok" : s.status === "failed" ? "bad" : "acc"), s.status),
              h("span.mono.muted", `#${s.id} · ${s.trigger}`),
              h("span.muted", ago(s.finished_at || s.started_at)),
              h("div.grow"),
              h("span.mono.text2",
                `${num(s.counts.seen)} seen · +${s.counts.added} / ~${s.counts.changed} / −${s.counts.removed}` +
                (s.counts.commits ? ` · ${s.counts.commits} commits` : "") +
                (s.counts.sessions ? ` · ${s.counts.sessions} sessions` : "")),
              s.error ? h("span.bad", s.error) : null)))
          : h("div.muted.tiny", "No scans recorded yet.")
      );
    } catch (e) {
      scansBox.replaceChildren(h("div.bad.tiny", e.message));
    }
  };

  const liveDev = state.scan?.devices?.find((x) => x.device_id === d.id);
  const isScanning = d.scanning || liveDev?.scanning;
  const runCounts = liveDev?.scan?.counts;
  const ls = d.last_scan;

  return h("div.panel.dev-card.rise", { style: { "--i": idx } },
    h("div.dev-head",
      icon(d.os === "mac" ? "laptop" : "server", 19),
      h("span.dev-name", d.name),
      h("span.pill", OS_LABEL[d.os] || d.os),
      h("span.pill." + (d.online ? "ok" : ""),
        h("span.dot." + (d.online ? "on" : "off")),
        d.online ? "online" : (d.last_seen ? `offline · seen ${ago(d.last_seen)}` : "never connected")),
      !d.enabled ? h("span.pill", "paused") : null,
      h("div.grow"),
      h("button.btn.primary", {
        type: "button",
        disabled: isScanning,
        onclick: async () => {
          try {
            await post(`/devices/${d.id}/scan`);
            toast(`Asked ${d.name} to scan`);
            await refreshScan();
            reload();
          } catch (e) { fail(e); }
        },
      }, icon("scan", 14), isScanning
        ? `Scanning (${num(runCounts?.seen || 0)} seen)`
        : scanActive(d) ? "Requested…" : "Scan now")),

    // Summary line + expandable recent scans
    h("div.small.muted",
      ls
        ? `Last scan ${ago(ls.finished_at || ls.started_at)} (${ls.trigger}, ${ls.status}): ${num(ls.counts.seen)} seen, +${ls.counts.added} new, ${ls.counts.changed} changed, ${ls.counts.removed} removed, ${plural(ls.counts.commits, "commit")}, ${plural(ls.counts.sessions, "session")}.`
        : "No completed scan yet.",
      ` · ${num(d.items)} tracked files`,
      d.scanner_version ? ` · scanner v${d.scanner_version}` : "",
      d.key_prefix ? h("span.mono.faint", ` · key ${d.key_prefix}…`) : null),

    h("details", { ontoggle: (e) => loadRecentScans(e.currentTarget) },
      h("summary.tiny.muted", { style: { cursor: "pointer", userSelect: "none" } }, "Recent scan history"),
      scansBox),

    // Editable configuration
    h("div.grid.cols-2", { style: { borderTop: "1px solid var(--line)", paddingTop: "12px" } },
      h("label.field", "Name", nameIn),
      h("label.field", "Operating system", osSel)),
    h("div.grid.cols-2",
      h("label.field", "Watched folders (comma separated)", rootsIn),
      h("label.field", "Extra ignore globs (one per line or comma)", ignoreIn)),
    h("div.grid.cols-2",
      h("label.field", "Auto-scan every (hours, 0 = manual)", everyIn),
      h("label.field", "First-scan backfill window (days)", backIn)),
    h("div.row.wrap", { style: { gap: "20px" } },
      h("label.switch", logsChk, "Read coding-agent session logs (Claude Code, Codex, Gemini)"),
      h("label.switch", enChk, "Scan automatically on schedule")),

    h("div.row.wrap", { style: { borderTop: "1px solid var(--line)", paddingTop: "11px" } },
      h("button.btn", { type: "button", onclick: save }, "Save settings"),
      h("div.grow"),
      h("button.btn.ghost.sm", {
        type: "button",
        onclick: async () => {
          if (!(await confirmBox(
            `Replace scanner key for ${d.name}?`,
            "The current scanner key will stop working immediately. You will get fresh macOS and Linux setup commands with the new key.",
            "Generate new key",
            false
          ))) return;
          try {
            const r = await post(`/devices/${d.id}/key`);
            toast("Generated new scanner key");
            keyBox.replaceChildren(
              h("div.newkey-box",
                h("b.small", `New scanner key for ${d.name} (shown once)`),
                installOneLiners(r.token, { osHint: d.os }))
            );
          } catch (e) { fail(e); }
        },
      }, icon("key", 13), "New scanner key"),
      h("button.btn.ghost.danger.sm", {
        type: "button",
        onclick: async () => {
          if (!(await confirmBox(
            `Remove ${d.name}?`,
            "All artefacts, commits, scans, and sessions recorded from this computer will be removed from Daytrail. Nothing on the computer itself is touched."
          ))) return;
          try {
            await del("/devices/" + d.id);
            toast(`Removed ${d.name}`);
            await refreshScan();
            reload();
          } catch (e) { fail(e); }
        },
      }, icon("trash", 13), "Remove")),
    keyBox
  );
}

export async function page(main) {
  const wrap = h("div.page.narrow");
  main.append(wrap);

  async function load() {
    const { devices } = await get("/devices");
    state.devices = devices;
    wrap.replaceChildren(
      h("div.head",
        h("h1", "Computers"),
        h("span.sub", devices.length
          ? `${plural(devices.length, "computer")} · ${devices.filter((d) => d.online).length} online`
          : "connect your Mac and Linux machines")),
      !devices.length
        ? h("div.empty", { style: { marginBottom: "14px" } },
          h("b", "Start your trail by adding a computer"),
          h("p", "Each computer runs a single dependency-free Python 3.9+ file (`daytrail-scan`) as a user service. It sends only metadata, small thumbnails, git commits, and agent attribution."))
        : null,
      h("div.grid", { style: { gap: "14px" } },
        devices.map((d, i) => deviceCard(d, i, load)),
        addComputerCard(load, { startOpen: !devices.length }))
    );
  }

  await load();
  onLive(["scan.started", "scan.progress", "scan.finished", "device.online", "device.offline", "device.changed"], () => {
    const active = document.activeElement?.tagName;
    if (active && ["INPUT", "TEXTAREA", "SELECT"].includes(active)) return;
    load().catch(() => {});
  }, 500);
}
