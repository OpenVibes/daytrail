// Settings:
//  - Account  : profile name, password change, active browser sessions, sign out everywhere
//  - AI access: API keys (full / read / scanner), Claude Code & Codex MCP helper, Digest helper
//  - AI       : local Ollama on/off, story model, vision caption model, readiness status, server info
//  - Activity : full audit log with Undo and pagination

import { get, post, patch, del, qs } from "../api.js";
import { h, icon, ago, toast, fail, copy, confirmBox, dayLabel } from "../ui.js";
import { state } from "../state.js";
import { setActiveNav, cmdBlock, go } from "../components.js";
import { onLive } from "../nav.js";

const ACTIONS = {
  "entry.add": "added work-log entry",
  "entry.update": "edited work-log entry",
  "entry.delete": "removed work-log entry",
  "device.add": "added computer",
  "device.update": "updated computer settings for",
  "device.delete": "removed computer",
  "device.key": "rotated scanner key for",
  "item.hide": "changed visibility of",
  "item.caption": "updated caption on",
  "scan.request": "requested scan on",
  "settings.update": "updated AI settings",
  undo: "undid change on",
};

const MCP_TOOLS = [
  "today", "get_day", "calendar", "since_last_scan", "list_artifacts", "get_artifact",
  "list_projects", "get_project", "agent_sessions", "scan_status", "digest",
  "request_scan (full)", "log_work (full)",
];

export async function page(main, rest) {
  const tab = ["account", "access", "ai", "activity"].includes(rest[0]) ? rest[0] : "account";
  const wrap = h("div.page.narrow");
  main.append(wrap);
  const body = h("div");

  wrap.append(
    h("div.head", h("h1", "Settings"), h("span.sub", state.me?.email || "")),
    h("div.tabs",
      [["account", "Account"], ["access", "AI access"], ["ai", "AI"], ["activity", "Activity"]].map(([k, l]) =>
        h("a" + (tab === k ? ".on" : ""), { href: "#/settings/" + k }, l))),
    body
  );

  if (tab === "access") return accessTab(body);
  if (tab === "ai") return aiTab(body);
  if (tab === "activity") return activityTab(body);
  return accountTab(body);
}

// ---------------------------------------------------------------------------- Account

async function accountTab(body) {
  const nameIn = h("input.text", { value: state.me?.name || "" });
  const curPw = h("input.text", { type: "password", autocomplete: "current-password", placeholder: "Current password" });
  const newPw = h("input.text", { type: "password", autocomplete: "new-password", placeholder: "At least 10 characters" });
  const { sessions } = await get("/auth/sessions");
  const sessWrap = h("div");

  const drawSessions = (list) => {
    sessWrap.replaceChildren(
      list.map((s) =>
        h("div.keyrow",
          icon("laptop", 15),
          h("div.grow",
            h("div.row.wrap",
              h("b", s.name || "Browser"),
              s.current ? h("span.pill.acc", "current session") : null),
            h("div.muted.tiny", `Signed in ${ago(s.created_at)} · last active ${ago(s.last_used_at)}`)),
          s.current
            ? null
            : h("button.btn.ghost.sm", {
              type: "button",
              onclick: async () => {
                try {
                  await del("/auth/sessions/" + s.id);
                  toast("Session signed out");
                  drawSessions(list.filter((x) => x.id !== s.id));
                } catch (e) { fail(e); }
              },
            }, "Sign out")))
    );
  };
  drawSessions(sessions);

  body.append(
    h("div.grid", { style: { gap: "14px" } },
      h("div.panel.col", { style: { gap: "12px" } },
        h("h2", "Profile"),
        h("div.row.wrap",
          h("span.text2", state.me.email),
          h("span.pill.acc", state.me.role),
          state.me.created_at ? h("span.muted.tiny", `joined ${dayLabel(state.me.created_at.slice(0, 10), false)}`) : null),
        h("label.field", "Display name", nameIn),
        h("div",
          h("button.btn.primary", {
            type: "button",
            onclick: async () => {
              try {
                const r = await patch("/auth/me", { name: nameIn.value });
                state.me = r.user;
                setActiveNav("");
                toast("Saved name");
              } catch (e) { fail(e); }
            },
          }, "Save name"))),

      h("form.panel.col", {
        style: { gap: "12px" },
        onsubmit: async (e) => {
          e.preventDefault();
          try {
            await post("/auth/password", { current: curPw.value, new: newPw.value });
            curPw.value = newPw.value = "";
            toast("Password updated. Other browser sessions were signed out.");
          } catch (err) { fail(err); }
        },
      },
        h("h2", "Change password"),
        h("div.grid.cols-2",
          h("label.field", "Current password", curPw),
          h("label.field", "New password (10+ characters)", newPw)),
        h("div", h("button.btn", { type: "submit" }, "Update password"))),

      h("div.panel.col", { style: { gap: "10px" } },
        h("h2", "Active sessions"),
        sessWrap,
        h("div.row-between.wrap", { style: { borderTop: "1px solid var(--line)", paddingTop: "12px", marginTop: "4px" } },
          h("span.muted.tiny", "Signs out every browser, app, MCP agent, and scanner key on this account."),
          h("button.btn.danger.sm", {
            type: "button",
            onclick: async () => {
              if (!(await confirmBox(
                "Sign out everywhere?",
                "Every browser session and every API key (including MCP and computer scanner keys) will be revoked immediately.",
                "Sign out everywhere"
              ))) return;
              try {
                await post("/auth/logout-all");
                state.me = null;
                go("#/login");
              } catch (e) { fail(e); }
            },
          }, "Sign out everywhere"))))
  );
}

// ---------------------------------------------------------------------------- AI access (Keys full/read/scanner + MCP + Digest)

async function accessTab(body) {
  const origin = location.origin;
  let freshToken = null;
  let freshScope = "full";

  const [{ keys: initialKeys }, { devices }] = await Promise.all([
    get("/keys?include_scanner=true"),
    get("/devices"),
  ]);
  state.devices = devices;
  let keys = initialKeys;

  const nameIn = h("input.text", { placeholder: "Key label, e.g. Claude Code or Studio Mac" });
  const scopeSel = h("select.text",
    h("option", { value: "full" }, "Full access (read + log_work + scan)"),
    h("option", { value: "read" }, "Read only (digest & MCP read tools)"),
    h("option", { value: "scanner" }, "Scanner (bound to one computer)")
  );
  const devSel = h("select.text.hidden",
    devices.length
      ? devices.map((d) => h("option", { value: String(d.id) }, `Computer: ${d.name}`))
      : [h("option", { value: "" }, "Add a computer first")]
  );
  scopeSel.addEventListener("change", () => {
    devSel.classList.toggle("hidden", scopeSel.value !== "scanner");
  });

  const freshWrap = h("div");
  const keysList = h("div");
  const helpersWrap = h("div.col", { style: { gap: "14px" } });

  const scopeBadge = (k) => {
    if (k.scope === "full") return h("span.pill.acc", "full");
    if (k.scope === "read") return h("span.pill.ok", "read");
    const devName = k.device || devices.find((d) => d.id === k.device_id)?.name || (k.device_id ? `#${k.device_id}` : "");
    return h("span.pill", `scanner${devName ? " · " + devName : ""}`);
  };

  function drawKeys() {
    keysList.replaceChildren(
      keys.length
        ? keys.map((k) =>
          h("div.keyrow",
            icon("key", 15),
            h("div.grow",
              h("div.row.wrap",
                h("b", k.name),
                scopeBadge(k),
                h("span.mono.tiny.muted", `${k.prefix}…`)),
              h("div.tiny.faint",
                `Created ${ago(k.created_at)} · ${k.last_used_at ? "last used " + ago(k.last_used_at) : "never used"}`)),
            h("button.btn.ghost.danger.sm", {
              type: "button",
              onclick: async () => {
                if (!(await confirmBox("Delete API key?", `Anything authenticating with “${k.name}” (${k.prefix}…) will stop working.`))) return;
                try {
                  await del("/keys/" + k.id);
                  keys = keys.filter((x) => x.id !== k.id);
                  toast("Key deleted");
                  drawKeys();
                } catch (e) { fail(e); }
              },
            }, icon("trash", 13), "Delete")))
        : h("div.muted.small", { style: { padding: "8px 0" } }, "No API keys yet. Create one below.")
    );
  }

  function drawHelpers() {
    const mcpSample = freshToken && freshScope !== "scanner" ? freshToken : "dtk_<your-key>";
    const digestSample = freshToken && freshScope !== "scanner" ? freshToken : "dtk_<your-read-key>";

    helpersWrap.replaceChildren(
      h("div.panel.col", { style: { gap: "11px" } },
        h("div.row-between.wrap",
          h("h2", "Connect Claude Code / Codex (MCP)"),
          h("span.mono.tiny.muted", `${origin}/mcp`)),
        h("div.small.muted",
          "Daytrail speaks streamable-HTTP MCP at `/mcp` using a `dtk_` key. Agents with a `full` key can also call `log_work` when they finish a task and `request_scan`; `read` keys get the 11 read-only tools."),
        h("div",
          h("b.small", "Claude Code"),
          h("div.tiny.muted", { style: { marginBottom: "4px" } }, "Run once in your terminal:"),
          cmdBlock(`claude mcp add --transport http daytrail ${origin}/mcp --header "Authorization: Bearer ${mcpSample}"`, "Copied Claude Code command")),
        h("div",
          h("b.small", "Codex"),
          h("div.tiny.muted", { style: { marginBottom: "4px" } }, "Add to `~/.codex/config.toml` and export `DAYTRAIL_KEY`:"),
          cmdBlock(`[mcp_servers.daytrail]\nurl = "${origin}/mcp"\nbearer_token_env_var = "DAYTRAIL_KEY"\n\n# In your shell profile:\nexport DAYTRAIL_KEY="${mcpSample}"`, "Copied Codex config")),
        h("div",
          h("b.small", "Generic MCP JSON (Gemini / Antigravity / OpenCode / Cursor)"),
          cmdBlock(JSON.stringify({
            mcpServers: {
              daytrail: {
                type: "http",
                url: `${origin}/mcp`,
                headers: { Authorization: `Bearer ${mcpSample}` },
              },
            },
          }, null, 2), "Copied MCP JSON")),
        h("div.row.wrap", { style: { gap: "5px", paddingTop: "2px" } },
          MCP_TOOLS.map((t) => h("span.pill.mono", t)))),

      h("div.panel.col", { style: { gap: "9px" } },
        h("div.row-between.wrap",
          h("h2", "Digest feed for content tools"),
          h("span.pill.ok", "read key works")),
        h("div.small.muted",
          "`GET /api/v1/digest` returns a self-describing JSON summary of up to 62 days (stories, stats, projects, notable apps/videos/banners with signed `thumb_url` links, commit subjects, sessions, and work log) for content tools."),
        cmdBlock(`curl -fsS -H "Authorization: Bearer ${digestSample}" "${origin}/api/v1/digest"`))
    );
  }

  const createKey = async (e) => {
    e?.preventDefault();
    const sc = scopeSel.value;
    if (sc === "scanner" && !devSel.value) {
      toast("Add a computer first before creating a scanner key", true);
      return;
    }
    try {
      const payload = {
        name: nameIn.value.trim() || (sc === "read" ? "Read-only key" : sc === "scanner" ? "Scanner key" : "Agent key"),
        scope: sc,
      };
      if (sc === "scanner") payload.device_id = parseInt(devSel.value, 10);
      const r = await post("/keys", payload);
      freshToken = r.token;
      freshScope = sc;
      nameIn.value = "";
      freshWrap.replaceChildren(
        h("div.newkey-box",
          h("div.row-between.wrap",
            h("b.small", `New ${sc} key created — copy it now (shown only once)`),
            h("button.btn.sm", { type: "button", onclick: () => copy(r.token, "API key copied") }, icon("copy", 13), "Copy key")),
          h("div.mono.small", { style: { wordBreak: "break-all", color: "var(--text)" } }, r.token))
      );
      keys = (await get("/keys?include_scanner=true")).keys;
      drawKeys();
      drawHelpers();
    } catch (err) { fail(err); }
  };

  drawKeys();
  drawHelpers();

  body.append(
    h("div.grid", { style: { gap: "14px" } },
      h("div.panel.col", { style: { gap: "12px" } },
        h("div.row-between.wrap",
          h("h2", "API keys"),
          h("span.tiny.muted", "Scopes: full · read · scanner")),
        freshWrap,
        keysList,
        h("form.col", { onsubmit: createKey, style: { borderTop: "1px solid var(--line)", paddingTop: "12px", gap: "9px" } },
          h("div.small.muted", "Create a new key"),
          h("div.row.wrap",
            h("div.grow", { style: { minWidth: "180px" } }, nameIn),
            scopeSel,
            devSel,
            h("button.btn.primary", { type: "submit" }, icon("plus", 14), "Create key")))),
      helpersWrap)
  );
}

// ---------------------------------------------------------------------------- AI (Ollama & Vision)

async function aiTab(body) {
  let s = await get("/settings");
  const wrap = h("div.grid", { style: { gap: "14px" } });
  body.append(wrap);

  function draw() {
    const onChk = h("input", { type: "checkbox", checked: s.ai_enabled });
    const modelIn = h("input.text.mono", { value: s.model || "", placeholder: "qwen2.5:7b" });
    const visionIn = h("input.text.mono", { value: s.vision_model || "", placeholder: "empty = off (e.g. qwen3.5:9b)" });

    const save = async (e) => {
      e?.preventDefault();
      try {
        s = await patch("/settings", {
          ai_enabled: onChk.checked,
          model: modelIn.value.trim(),
          vision_model: visionIn.value.trim(),
        });
        toast("Saved AI settings");
        draw();
      } catch (err) { fail(err); }
    };

    wrap.replaceChildren(
      h("form.panel.col", { onsubmit: save, style: { gap: "13px" } },
        h("div.row-between.wrap",
          h("h2", "Local AI (Ollama)"),
          h("span.mono.tiny.muted", s.ollama)),
        h("div.small.muted",
          "Daytrail asks your own Ollama instance to write each day's headline, 80–150 word story, and per-project summaries strictly from that day's structured facts. When AI is off or Ollama is unreachable, Daytrail writes a clean deterministic template summary instead."),
        h("label.switch", onChk, "Enable local Ollama stories & summaries"),
        h("div.grid.cols-2",
          h("label.field", "Story & project summary model", modelIn),
          h("label.field", "Vision model for image/video captions (optional)", visionIn)),

        s.ai_enabled
          ? h("div.row.wrap", { style: { gap: "8px" } },
            h("span.pill." + (s.ollama_ready ? "ok" : "bad"),
              h("span.dot." + (s.ollama_ready ? "on" : "off")),
              s.ollama_ready ? `Story model ready (${s.model})` : `Ollama unreachable or missing ${s.model}`),
            s.vision_model
              ? h("span.pill." + (s.vision_ready ? "ok" : "bad"),
                h("span.dot." + (s.vision_ready ? "on" : "off")),
                s.vision_ready ? `Vision model ready (${s.vision_model})` : `Vision model missing (${s.vision_model})`)
              : h("span.pill", "Vision captions off"))
          : h("div", h("span.pill", "AI disabled — using plain template summaries")),

        h("div.row",
          h("button.btn.primary", { type: "submit" }, "Save AI settings"),
          h("button.btn.ghost.sm", {
            type: "button",
            onclick: async () => { s = await get("/settings"); draw(); toast("Checked Ollama status"); },
          }, icon("refresh", 14), "Re-check Ollama"))),

      h("div.panel.col", { style: { gap: "8px" } },
        h("h2", "Server environment"),
        h("dl.kv",
          h("dt", "Time zone"), h("dd", h("span.mono", s.tz), h("span.muted.tiny", "  (set via DAYTRAIL_TZ)")),
          h("dt", "Ollama URL"), h("dd.mono", s.ollama),
          h("dt", "Public URL"), h("dd.mono", s.public_url || "(from request Host header)"),
          h("dt", "Registration"), h("dd", s.registration),
          h("dt", "Version"), h("dd.mono", "Daytrail " + (s.version || "0.1.0"))))
    );
  }

  draw();
}

// ---------------------------------------------------------------------------- Activity & Undo

async function activityTab(body) {
  const listWrap = h("div.panel.tight");
  const moreWrap = h("div", { style: { textAlign: "center", marginTop: "14px" } });
  body.append(listWrap, moreWrap);

  let rows = [];
  let hasMore = false;

  function detailNote(a) {
    const d = a.detail || {};
    if (a.action === "undo" && d.undid) return `(${d.undid})`;
    if (a.action === "item.caption" && d.caption) return `“${d.caption}”`;
    if (a.action === "item.hide") return d.hidden ? "(hidden)" : "(unhidden)";
    if (a.action === "device.update") return Object.keys(d).length ? `(${Object.keys(d).join(", ")})` : "";
    return "";
  }

  function draw() {
    listWrap.replaceChildren(
      rows.length
        ? rows.map((a) =>
          h("div.act-row" + (a.undone ? ".undone" : ""),
            h("span.via-tag", a.via),
            h("div.grow", { style: { minWidth: 0 } },
              h("span",
                h("b", a.who), " ",
                h("span.muted", ACTIONS[a.action] || a.action), " ",
                a.target ? h("b", a.target) : null,
                detailNote(a) ? h("span.muted.small", " " + detailNote(a)) : null)),
            h("span.faint.tiny.num", { style: { whiteSpace: "nowrap" } }, ago(a.at)),
            a.can_undo
              ? h("button.btn.ghost.sm", {
                type: "button",
                onclick: async () => {
                  try {
                    await post(`/activity/${a.id}/undo`);
                    toast(`Undid ${a.action}`);
                    await load(true);
                  } catch (e) { fail(e); }
                },
              }, icon("undo", 13), "Undo")
              : a.undone
                ? h("span.faint.tiny", { style: { width: "60px", textAlign: "right" } }, "undone")
                : h("span", { style: { width: "60px" } })))
        : h("div.empty", { style: { border: "0" } },
          h("b", "No activity logged yet"),
          h("p", "Edits to work-log entries, computer settings, artefact captions/visibility, and MCP writes appear here and can be undone."))
    );

    moreWrap.replaceChildren(
      hasMore
        ? h("button.btn", { type: "button", onclick: () => load(false).catch(fail) }, "Load older activity")
        : null
    );
  }

  async function load(reset = true) {
    const before = !reset && rows.length ? rows[rows.length - 1].id : undefined;
    const r = await get("/activity" + qs({ limit: 60, before }));
    rows = reset ? r.activity : rows.concat(r.activity);
    hasMore = r.activity.length === 60;
    draw();
  }

  await load(true);
  onLive(["activity", "changed"], () => load(true).catch(() => {}), 400);
}
