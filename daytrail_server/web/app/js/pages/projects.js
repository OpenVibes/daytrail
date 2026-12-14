// Projects: overview table with 30-day sparklines, search & sort;
// Project detail page with range selector, active days, summaries, artefacts, commits, and agent sessions.

import { get, qs } from "../api.js";
import { h, icon, ago, num, spark, dayLabel, hhmm, plural, copy, spanDur } from "../ui.js";
import { dot, gallery, go } from "../components.js";
import { AGENTS, AGENT_NAME } from "../state.js";
import { onLive } from "../nav.js";

export async function page(main, rest) {
  const wrap = h("div.page");
  main.append(wrap);
  if (rest[0]) return detail(wrap, rest[0]);

  let projects = [];
  let sortBy = "recent";
  const qIn = h("input.text", { placeholder: "Filter projects by name or device…" });
  const sortSel = h("select.text", {
    "aria-label": "Sort projects",
    onchange: (e) => { sortBy = e.target.value; draw(); },
  },
    h("option", { value: "recent" }, "Sort: Last active"),
    h("option", { value: "artefacts" }, "Sort: Most artefacts"),
    h("option", { value: "commits" }, "Sort: Most commits"),
    h("option", { value: "name" }, "Sort: Name (A–Z)")
  );

  const summaryWrap = h("div");
  const body = h("div");

  function draw() {
    const f = qIn.value.trim().toLowerCase();
    const list = projects
      .filter((p) => !f || p.name.toLowerCase().includes(f) || p.devices.some((d) => d.toLowerCase().includes(f)))
      .slice()
      .sort((a, b) => {
        if (sortBy === "artefacts") return (b.totals.artefacts - a.totals.artefacts) || (b.totals.commits - a.totals.commits);
        if (sortBy === "commits") return (b.totals.commits - a.totals.commits) || (b.totals.artefacts - a.totals.artefacts);
        if (sortBy === "name") return a.name.localeCompare(b.name);
        return (b.last_active || "").localeCompare(a.last_active || "");
      });

    const totArts = projects.reduce((s, p) => s + p.totals.artefacts, 0);
    const totCommits = projects.reduce((s, p) => s + p.totals.commits, 0);
    const gitCount = projects.filter((p) => p.is_git).length;

    summaryWrap.replaceChildren(
      projects.length
        ? h("div.grid.tiles", { style: { marginBottom: "18px" } },
          h("div.panel.tile", h("div.l", "Projects"), h("div.n", num(projects.length)), h("div.subline.muted", `${num(gitCount)} git repositories`)),
          h("div.panel.tile", h("div.l", "Total artefacts"), h("div.n", num(totArts)), h("div.subline.muted", "across watched folders")),
          h("div.panel.tile", h("div.l", "Tracked commits"), h("div.n", num(totCommits)), h("div.subline.muted", "git history trailed")),
          h("div.panel.tile", h("div.l", "Agent sessions"), h("div.n", num(projects.reduce((s, p) => s + p.totals.sessions, 0))), h("div.subline.muted", "linked to project folders")))
        : null
    );

    body.replaceChildren(
      list.length
        ? h("div.panel.tight",
          h("div.table-wrap",
            h("table.table.project-list",
              h("thead",
                h("tr",
                  h("th", "Project"),
                  h("th", "Last 30 days"),
                  h("th", "Last active"),
                  h("th.r", "Artefacts"),
                  h("th.r", "Commits"),
                  h("th.r.hide-sm", "Lines"),
                  h("th.r.hide-sm", "Sessions"))),
              h("tbody", list.map((p, i) =>
                h("tr.press.rise", { style: { "--i": Math.min(i, 16) }, onclick: () => go("#/projects/" + p.id) },
                  h("td",
                    h("div.row",
                      icon("folder", 15),
                      h("b", p.name),
                      p.is_git && p.branch ? h("span.pill.mono", p.branch) : null,
                      p.uncommitted?.files ? h("span.pill.acc", `${p.uncommitted.files} dirty`) : null),
                    h("div.muted.tiny", { style: { marginTop: "2px" } },
                      [p.devices.join(", "), p.paths?.[0] || ""].filter(Boolean).join(" · ")),
                    h("div.project-mobile-stats.muted.tiny",
                      [plural(p.totals.artefacts, "artefact"), plural(p.totals.commits, "commit"), ago(p.last_active)].join(" · "))),
                  h("td", spark(p.sparkline, 118, 26)),
                  h("td.muted.small", p.last_active ? ago(p.last_active) : "—"),
                  h("td.r.num", num(p.totals.artefacts)),
                  h("td.r.num", num(p.totals.commits)),
                  h("td.r.num.small.hide-sm",
                    (p.totals.lines_added || p.totals.lines_removed)
                      ? h("span", h("span.up", "+" + num(p.totals.lines_added)), " ", h("span.down", "−" + num(p.totals.lines_removed)))
                      : h("span.faint", "—")),
                  h("td.r.num.hide-sm", num(p.totals.sessions)))
              )))))
        : projects.length
          ? h("div.empty", h("b", "No projects match"), h("p", "Try a shorter search term."))
          : h("div.empty",
            h("b", "No projects trailed yet"),
            h("p", "Every top-level folder inside your watched roots (and nested git repos one level down) becomes a project automatically on the first scan."),
            h("div.actions", h("a.btn.primary", { href: "#/computers" }, "Set up a computer")))
    );
  }

  qIn.addEventListener("input", draw);
  wrap.append(
    h("div.head",
      h("h1", "Projects"),
      h("div.grow"),
      h("div.search-input", h("span.ic", icon("search", 15)), qIn),
      sortSel),
    summaryWrap,
    body
  );

  async function reload() {
    projects = (await get("/projects")).projects;
    draw();
  }
  await reload();
  onLive(["scan.finished", "day.updated", "changed"], () => reload().catch(() => {}), 600);
}

// ---------------------------------------------------------------------------- Project Detail

async function detail(wrap, id) {
  let daysWindow = 30;
  let commitAuthor = "";

  async function load() {
    const d = await get(`/projects/${encodeURIComponent(id)}` + qs({ days: daysWindow }));
    const p = d.project;
    const commitsFiltered = commitAuthor ? d.commits.filter((c) => c.author_kind === commitAuthor) : d.commits;
    const commitAuthors = AGENTS.filter((a) => d.commits.some((c) => c.author_kind === a));

    wrap.replaceChildren(
      h("div.crumbs",
        h("a", { href: "#/projects" }, "← All projects"),
        h("span", "/"),
        h("span.text2", p.name)),
      h("div.head",
        h("div.grow",
          h("div.row.wrap",
            h("h1", p.name),
            p.is_git && p.branch ? h("span.pill.mono", icon("branch", 12), p.branch) : null,
            p.devices.map((dv) => h("span.pill", dv)),
            p.uncommitted?.files
              ? h("span.pill.acc", `${plural(p.uncommitted.files, "uncommitted file")} (+${p.uncommitted.insertions}/−${p.uncommitted.deletions})`)
              : null),
          p.paths?.length
            ? h("div.row.wrap", { style: { marginTop: "6px", gap: "6px" } },
              p.paths.map((pt) => h("button.chip.mono", {
                type: "button",
                title: "Copy project path",
                onclick: () => copy(pt, "Project path copied"),
              }, pt, icon("copy", 12))))
            : null),
        spark(p.sparkline, 190, 38)),

      h("div.grid.tiles",
        h("div.panel.tile", h("div.l", "Artefacts"), h("div.n", num(p.totals.artefacts)), h("div.subline.muted", "saved in project")),
        h("div.panel.tile", h("div.l", "Commits"), h("div.n", num(p.totals.commits)), h("div.subline.muted", p.is_git ? `branch ${p.branch || "HEAD"}` : "not a git repo")),
        h("div.panel.tile", h("div.l", "Code delta"),
          h("div.n", h("span.up", "+" + num(p.totals.lines_added)), " ", h("span.down", "−" + num(p.totals.lines_removed))),
          h("div.subline.muted", `${plural(p.totals.files_touched, "file")} touched`)),
        h("div.panel.tile", h("div.l", "Agent sessions"), h("div.n", num(p.totals.sessions)),
          h("div.subline.muted", p.last_active ? `Last active ${ago(p.last_active)}` : "First seen " + ago(p.first_seen)))
      ),

      // Active days
      h("div.section",
        h("div.section-head",
          h("h2", "Active days"),
          h("span.muted.small", plural(d.days.length, "day")),
          h("div.line"),
          h("div.seg",
            [[30, "30d"], [90, "90d"], [365, "1y"]].map(([n, lbl]) =>
              h("button" + (daysWindow === n ? ".on" : ""), {
                type: "button",
                onclick: () => { daysWindow = n; load(); },
              }, lbl)))),
        d.days.length
          ? h("div.panel.tight",
            h("div.list-rows", d.days.map((x) =>
              h("div.sess-row.press", { onclick: () => go("#/today/" + x.day) },
                h("b.num", { style: { width: "108px", flex: "none" } }, dayLabel(x.day, false)),
                h("div.grow",
                  x.summary ? h("div.text2", x.summary) : null,
                  h("div.muted.tiny", [
                    x.commits ? plural(x.commits, "commit") : "",
                    x.artefacts ? plural(x.artefacts, "artefact") : "",
                    x.files_touched ? `${plural(x.files_touched, "file")} touched` : "",
                  ].filter(Boolean).join(" · "))),
                (x.lines_added || x.lines_removed)
                  ? h("span.small.num", h("span.up", "+" + num(x.lines_added)), " ", h("span.down", "−" + num(x.lines_removed)))
                  : null))))
          : h("div.empty", h("b", `No activity in the last ${daysWindow} days`), h("p", "Switch to a wider window above if this is an older project."))
      ),

      // Artefacts
      d.artefacts.length
        ? h("div.section",
          h("div.section-head",
            h("h2", "Artefacts"),
            h("span.muted.small", plural(d.artefacts.length, "file")),
            h("div.line"),
            h("a.btn.ghost.sm", { href: "#/library" + qs({ project: p.name }) }, "Filter in Library →")),
          gallery(d.artefacts, { onChanged: load }))
        : null,

      // Commits
      d.commits.length
        ? h("div.section",
          h("div.section-head",
            h("h2", "Recent commits"),
            h("span.muted.small", plural(commitsFiltered.length, "commit")),
            h("div.line"),
            commitAuthors.length > 1
              ? h("div.chips",
                h("button.chip" + (!commitAuthor ? ".on" : ""), { type: "button", onclick: () => { commitAuthor = ""; load(); } }, "All"),
                ...commitAuthors.map((a) => h("button.chip" + (commitAuthor === a ? ".on" : ""), {
                  type: "button",
                  onclick: () => { commitAuthor = commitAuthor === a ? "" : a; load(); },
                }, dot(a), AGENT_NAME[a])))
              : null),
          h("div.panel.tight",
            h("div.list-rows", commitsFiltered.slice(0, 40).map((c) =>
              h("div.sess-row",
                dot(c.author_kind),
                h("div.sess-main",
                  h("div.row.wrap",
                    h("span.grow", { style: { fontWeight: "560" } }, c.subject),
                    h("span.mono.tiny.faint", c.sha.slice(0, 7)),
                    h("a.tiny.muted", { href: "#/today/" + c.day }, `${dayLabel(c.day, false)} ${hhmm(c.at)}`),
                    h("span.tiny.num",
                      c.files ? h("span.muted", `${c.files}f · `) : null,
                      h("span.up", "+" + num(c.insertions)), " ",
                      h("span.down", "−" + num(c.deletions)))),
                  c.body ? h("details.tiny.muted", h("summary", { style: { cursor: "pointer" } }, "Commit body"), h("pre.mono", { style: { margin: "4px 0 0", whiteSpace: "pre-wrap" } }, c.body)) : null))))))
        : null,

      // Agent sessions
      d.sessions.length
        ? h("div.section",
          h("div.section-head",
            h("h2", "Agent sessions"),
            h("span.muted.small", plural(d.sessions.length, "session")),
            h("div.line"),
            h("a.btn.ghost.sm", { href: "#/agents" + qs({ project: p.name }) }, "View in Agents →")),
          h("div.panel.tight",
            h("div.list-rows", d.sessions.slice(0, 25).map((s) =>
              h("div.sess-row",
                dot(s.agent),
                h("div.sess-main",
                  h("div.row.wrap",
                    h("b", AGENT_NAME[s.agent] || s.agent),
                    h("span.muted.tiny", s.device),
                    h("div.grow"),
                    h("a.tiny.faint.num", { href: "#/today/" + s.day }, `${dayLabel(s.day, false)} · ${spanDur(s.started_at, s.ended_at)}`)),
                  h("div.text2", s.title || "(no prompt)"),
                  h("div.tiny.muted", [
                    plural(s.prompts, "prompt"),
                    s.files_written?.length ? `${s.files_written.length} files written` : "",
                    s.tokens ? `${num(Math.round(s.tokens / 1000))}k tokens` : "",
                  ].filter(Boolean).join(" · "))))))))
        : null
    );
  }

  await load();
  onLive(["scan.finished", "day.updated", "item.changed", "changed"], () => load().catch(() => {}), 600);
}
