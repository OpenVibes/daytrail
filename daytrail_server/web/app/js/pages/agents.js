// Agents: coding-agent totals over 7/30/90 days, daily stacked session strip,
// and filterable session timeline grouped by day.

import { get, qs } from "../api.js";
import { h, icon, num, dayLabel, hhmm, plural, isoDay, shiftDay, spanDur } from "../ui.js";
import { state, AGENTS, AGENT_NAME, agentVar } from "../state.js";
import { dot, go } from "../components.js";
import { onLive } from "../nav.js";

const CODING_AGENTS = AGENTS.filter((a) => a !== "you" && a !== "unknown");

export async function page(main, _rest, query) {
  const wrap = h("div.page");
  main.append(wrap);

  let windowDays = 30;
  const f = {
    agent: query.get("agent") || "",
    project: query.get("project") || "",
    device: "",
    q: "",
  };

  let sum = { days: 30, agents: {}, by_day: [] };
  let sessions = [];

  const cardsWrap = h("div");
  const chartWrap = h("div.section");
  const listWrap = h("div");

  const searchIn = h("input.text", {
    placeholder: "Search session prompts or folders…",
    oninput: () => { f.q = searchIn.value; drawSessions(); },
  });
  const agentSel = h("select.text", {
    "aria-label": "Agent",
    onchange: (e) => { f.agent = e.target.value; drawSessions(); },
  });
  const projSel = h("select.text", {
    "aria-label": "Project",
    onchange: (e) => { f.project = e.target.value; drawSessions(); },
  });
  const devSel = h("select.text", {
    "aria-label": "Computer",
    onchange: (e) => { f.device = e.target.value; drawSessions(); },
  });
  const windowSeg = h("div.seg");

  function paintWindowSeg() {
    windowSeg.replaceChildren(
      [[7, "7d"], [30, "30d"], [90, "90d"]].map(([d, lbl]) =>
        h("button" + (windowDays === d ? ".on" : ""), {
          type: "button",
          onclick: () => { windowDays = d; paintWindowSeg(); load(); },
        }, lbl))
    );
  }

  function drawSummary() {
    const activeAgents = AGENTS.filter((a) => a !== "unknown" && sum.agents[a]);
    cardsWrap.replaceChildren(
      activeAgents.length
        ? h("div.grid.tiles", activeAgents.map((a, i) => {
          const x = sum.agents[a];
          const isYou = a === "you";
          return h("div.panel.tile.rise", {
            style: { "--i": i },
            class: !isYou ? "press" : "",
            onclick: !isYou ? () => { f.agent = f.agent === a ? "" : a; agentSel.value = f.agent; drawSessions(); } : undefined,
          },
            h("div.row-between",
              h("div.row", dot(a), h("b", AGENT_NAME[a])),
              !isYou && f.agent === a ? h("span.pill.acc", "filtered") : null),
            h("div",
              h("div.n", isYou ? num(x.commits) : num(x.sessions)),
              h("div.subline.muted", isYou ? "direct commits" : (x.sessions === 1 ? "agent session" : "agent sessions"))),
            h("div.deltas",
              !isYou ? h("div.delta-row", h("span", "Prompts"), h("span.num.text2", num(x.prompts))) : null,
              !isYou ? h("div.delta-row", h("span", "Files written"), h("span.num.text2", num(x.files_written))) : null,
              h("div.delta-row", h("span", "Commits / artefacts"), h("span.num.text2", `${num(x.commits)} / ${num(x.artefacts)}`)),
              x.tokens ? h("div.delta-row", h("span", "Tokens"), h("span.num.text2", `${num(Math.round(x.tokens / 1000))}k`)) : null)
          );
        }))
        : null
    );

    // Daily stacked session bar strip across windowDays
    const baseToday = state.todayDay || isoDay(new Date());
    const byDayMap = Object.fromEntries((sum.by_day || []).map((r) => [r.day, r]));
    const dayKeys = Array.from({ length: windowDays }, (_, idx) => shiftDay(baseToday, -(windowDays - 1 - idx)));
    const dayTotals = dayKeys.map((dk) => CODING_AGENTS.reduce((s, a) => s + (byDayMap[dk]?.[a] || 0), 0));
    const maxDay = Math.max(1, ...dayTotals);
    const totalAll = dayTotals.reduce((a, b) => a + b, 0);

    if (totalAll > 0) {
      const readout = h("span.muted.tiny.num", `${plural(totalAll, "session")} over ${windowDays} days — click a bar to open that day`);
      chartWrap.classList.remove("hidden");
      chartWrap.replaceChildren(
        h("div.panel.rise",
          h("div.panel-head", h("h2", "Daily sessions"), readout),
          h("div.agent-days-chart", dayKeys.map((dk, idx) => {
            const row = byDayMap[dk] || {};
            const parts = CODING_AGENTS.filter((a) => row[a]).map((a) => `${AGENT_NAME[a]} ${row[a]}`);
            const tip = dayTotals[idx] ? `${dayLabel(dk)} · ${parts.join(", ")}` : `${dayLabel(dk)} · 0 sessions`;
            return h("div.ad-col", {
              title: tip,
              onmouseenter: () => { readout.textContent = tip; },
              onclick: () => go("#/today/" + dk),
            },
              CODING_AGENTS.filter((a) => row[a]).map((a) => h("i", {
                style: {
                  height: Math.max(6, (row[a] / maxDay) * 100).toFixed(1) + "%",
                  background: agentVar(a),
                },
              })));
          })),
          h("div.row-between.tiny.faint.mono", { style: { marginTop: "5px" } },
            h("span", dayLabel(dayKeys[0], false)),
            h("span", dayLabel(dayKeys[Math.floor(dayKeys.length / 2)], false)),
            h("span", dayLabel(dayKeys[dayKeys.length - 1], false))))
      );
    } else {
      chartWrap.classList.add("hidden");
    }
  }

  function drawSessions() {
    const q = f.q.trim().toLowerCase();
    const rows = sessions.filter((s) =>
      (!f.agent || s.agent === f.agent) &&
      (!f.project || (s.project || "").toLowerCase() === f.project.toLowerCase()) &&
      (!f.device || s.device === f.device) &&
      (!q || (s.title || "").toLowerCase().includes(q) || (s.cwd || "").toLowerCase().includes(q) || (s.project || "").toLowerCase().includes(q))
    );

    const byDay = {};
    for (const s of rows) (byDay[s.day] ||= []).push(s);
    const days = Object.keys(byDay).sort().reverse();

    listWrap.replaceChildren(
      days.length
        ? days.map((day, idx) => h("div.section.rise", { style: { "--i": Math.min(idx, 12) } },
          h("div.section-head",
            h("a", { href: "#/today/" + day, style: { textDecoration: "none" } }, h("h2.acc", dayLabel(day))),
            h("span.muted.small", plural(byDay[day].length, "session")),
            h("div.line")),
          h("div.panel.tight",
            h("div.list-rows", byDay[day].map((s) => {
              const dStr = spanDur(s.started_at, s.ended_at);
              return h("div.sess-row",
                dot(s.agent),
                h("div.sess-main",
                  h("div.row.wrap",
                    h("b", AGENT_NAME[s.agent] || s.agent),
                    s.project ? h("a.pill", { href: "#/library" + qs({ project: s.project }) }, s.project) : null,
                    h("span.muted.tiny", s.device),
                    h("div.grow"),
                    h("span.faint.tiny.num", `${hhmm(s.started_at)}–${hhmm(s.ended_at)}${dStr ? ` · ${dStr}` : ""}`)),
                  h("div.text2", s.title || h("span.muted", "(no prompt recorded)")),
                  h("div.row.wrap.tiny.muted",
                    h("span", plural(s.prompts, "prompt")),
                    s.tokens ? h("span", `· ${num(Math.round(s.tokens / 1000))}k tokens`) : null,
                    s.cwd ? h("span.mono.faint.ellipsis", { style: { maxWidth: "340px" } }, `· ${s.cwd}`) : null),
                  s.files_written?.length
                    ? h("details.tiny",
                      h("summary.acc", { style: { cursor: "pointer" } }, `${plural(s.files_written.length, "file")} written in watched roots`),
                      h("div.sess-files", s.files_written.map((fp) => h("div.mono.tiny.text2", fp))))
                    : null)
              );
            })))))
        : h("div.empty", { style: { marginTop: "18px" } },
          h("b", sessions.length ? "No sessions match these filters" : "No coding-agent sessions yet"),
          h("p", sessions.length
            ? "Clear the search or dropdown filters above."
            : "The scanner reads local Claude Code (`~/.claude/projects`), Codex (`~/.codex/sessions`), and Gemini logs on each computer to attribute files and list sessions."),
          sessions.length
            ? h("div.actions", h("button.btn", {
              type: "button",
              onclick: () => { f.agent = f.project = f.device = f.q = ""; searchIn.value = agentSel.value = projSel.value = devSel.value = ""; drawSessions(); },
            }, "Reset filters"))
            : h("div.actions", h("a.btn", { href: "#/computers" }, "Check computer settings")))
    );
  }

  async function load() {
    const baseToday = state.todayDay || (await get("/days/today").then((d) => (state.todayDay = d.day)).catch(() => isoDay(new Date())));
    const from = shiftDay(baseToday, -(windowDays - 1));
    const [sRes, sesRes] = await Promise.all([
      get(`/agents/summary?days=${windowDays}`),
      get("/sessions" + qs({ from, limit: 500 })),
    ]);
    sum = sRes;
    sessions = sesRes.sessions;

    const projects = [...new Set(sessions.map((s) => s.project).filter(Boolean))].sort((a, b) => a.localeCompare(b));
    const devices = [...new Set(sessions.map((s) => s.device).filter(Boolean))].sort();

    agentSel.replaceChildren(
      h("option", { value: "" }, "All agents"),
      CODING_AGENTS.map((a) => h("option", { value: a, selected: f.agent === a }, AGENT_NAME[a]))
    );
    projSel.replaceChildren(
      h("option", { value: "" }, "All projects"),
      projects.map((p) => h("option", { value: p, selected: f.project.toLowerCase() === p.toLowerCase() }, p))
    );
    devSel.replaceChildren(
      h("option", { value: "" }, "All computers"),
      devices.map((d) => h("option", { value: d, selected: f.device === d }, d))
    );

    drawSummary();
    drawSessions();
  }

  paintWindowSeg();
  wrap.append(
    h("div.head",
      h("h1", "Agents"),
      h("span.sub", "who wrote what across your computers"),
      h("div.grow"),
      windowSeg),
    cardsWrap,
    chartWrap,
    h("div.section",
      h("div.toolbar",
        h("div.search-input", h("span.ic", icon("search", 15)), searchIn),
        agentSel,
        projSel,
        devSel)),
    listWrap
  );

  await load();
  onLive(["scan.finished", "changed"], () => load().catch(() => {}), 600);
}
