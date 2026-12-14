// Today (and any day via date arrows): headline + story, stat tiles with deltas vs yesterday & 7-day average,
// who-made-it split bar, 24-hour activity strip stacked by made_by, Since-last-scan panel, project cards,
// artefact gallery with video 4-frame hover strip, agent sessions, and editable work-log entries.

import { get, post, patch, del, qs } from "../api.js";
import {
  h, icon, ago, bytes, num, dayLabel, hhmm, shiftDay, toast, fail, plural, md, spanDur,
} from "../ui.js";
import { state, AGENTS, AGENT_NAME, KINDS, KIND_NAME, KIND_ONE } from "../state.js";
import { dot, gallery, splitBar, hourStrip, openItem, go, scanAll } from "../components.js";
import { onLive } from "../nav.js";

function deltaEl(cur, ref, fmt = num) {
  const diff = (cur ?? 0) - (ref ?? 0);
  if (Math.abs(diff) < 0.05) return h("span.faint.num", "same");
  const up = diff > 0;
  const val = Number.isInteger(ref) ? Math.abs(Math.round(diff)) : Math.abs(Math.round(diff * 10) / 10);
  return h("span.num." + (up ? "up" : "down"), (up ? "+" : "−") + fmt(val));
}

function statTiles(d) {
  const s = d.stats, p = d.previous.stats, a = d.average7;

  const kindSummary = KINDS
    .filter((k) => s.by_kind[k])
    .slice(0, 3)
    .map((k) => plural(s.by_kind[k], KIND_ONE[k]))
    .join(" · ") || "no files saved";

  const topCommitter = Object.entries(s.commits_by || {}).sort((x, y) => y[1] - x[1])[0];
  const commitSub = topCommitter
    ? `${AGENT_NAME[topCommitter[0]] || topCommitter[0]} (${topCommitter[1]})`
    : "across git repos";

  const topSessionAgent = Object.entries(s.sessions_by || {}).sort((x, y) => y[1] - x[1])[0];
  const sessionSub = topSessionAgent
    ? `${AGENT_NAME[topSessionAgent[0]] || topSessionAgent[0]} (${topSessionAgent[1]})`
    : "coding-agent logs";

  const card = (i, label, mainVal, subText, curVal, prevVal, avgVal, fmt = num) =>
    h("div.panel.tile.rise", { style: { "--i": i } },
      h("div",
        h("div.l", label),
        h("div.n", mainVal),
        h("div.subline.ellipsis", subText)),
      h("div.deltas",
        h("div.delta-row", h("span", "vs yesterday"), deltaEl(curVal, prevVal, fmt)),
        h("div.delta-row", h("span", "vs 7-day avg"), deltaEl(curVal, avgVal, fmt)))
    );

  return h("div.grid.tiles-6",
    card(0, "Artefacts", num(s.artefacts), kindSummary, s.artefacts, p.artefacts, a.artefacts),
    card(1, "Commits", num(s.commits), commitSub, s.commits, p.commits, a.commits),
    card(2, "Lines changed",
      h("span", h("span.up", "+" + num(s.lines_added)), " ", h("span.down", "−" + num(s.lines_removed))),
      s.files_touched ? `${plural(s.files_touched, "file")} touched` : "git insertions & deletions",
      s.lines_added, p.lines_added, a.lines_added),
    card(3, "Agent sessions", num(s.sessions), sessionSub, s.sessions, p.sessions, a.sessions),
    card(4, "Active projects", num(s.projects), s.projects ? "folders with activity" : "no folders active", s.projects, p.projects, a.projects),
    card(5, "New data", bytes(s.bytes), s.artefacts ? `${bytes(Math.round(s.bytes / s.artefacts))} avg` : "artefact volume", s.bytes, p.bytes, a.bytes, bytes)
  );
}

function sinceLastPanel(c, onChanged) {
  if (!c || !c.devices?.length) return null;
  const tot = c.totals || { added: 0, changed: 0, removed: 0 };
  const ptot = c.previous_totals || { added: 0, changed: 0, removed: 0 };

  const devBlocks = c.devices.map((dv) => {
    const t = dv.totals, pt = dv.previous_totals;
    const countAll = t.added + t.changed + t.removed;
    const devMeta = state.devices.find((x) => x.id === dv.device_id);

    const groups = h("div.changes-groups",
      dv.projects.map((p) => {
        const rows = [];
        for (const type of ["added", "changed", "removed"]) {
          for (const it of p[type] || []) {
            rows.push(
              h("div.change-row.press", { onclick: () => openItem(it.id, { onChanged }) },
                h("span.change-tag." + (type === "added" ? "ok" : type === "removed" ? "bad" : "acc"), type),
                dot(it.made_by),
                h("span.grow.ellipsis", it.name),
                h("span.mono.tiny.muted", bytes(it.size)))
            );
          }
        }
        return rows.length ? h("div",
          h("div.change-proj-title", p.project || "Loose files in watched root"),
          rows) : null;
      })
    );

    return h("div.since-dev",
      h("div.row.wrap",
        icon(devMeta?.os === "mac" ? "laptop" : "server", 15),
        h("span.dot." + (devMeta?.online ? "on" : "off")),
        h("b", dv.device),
        h("span.muted.small",
          `scanned ${ago(dv.scan?.finished_at || dv.scan?.started_at)} · ${dv.scan?.trigger || "scan"}` +
          (dv.scan?.counts?.seen ? ` · ${num(dv.scan.counts.seen)} files checked` : "")),
        h("div.grow"),
        h("button.btn.ghost.sm", {
          type: "button",
          onclick: async () => {
            try {
              await post(`/devices/${dv.device_id}/scan`);
              toast(`Asked ${dv.device} to scan`);
            } catch (e) { fail(e); }
          },
        }, icon("scan", 13), "Scan")),
      h("div.since-counts",
        h("span", h("b.ok.num", "+" + num(t.added)), " added ", h("span.faint.tiny", `(${num(pt.added)} prev)`)),
        h("span", h("b.acc.num", num(t.changed)), " changed ", h("span.faint.tiny", `(${num(pt.changed)} prev)`)),
        h("span", h("b.bad.num", "−" + num(t.removed)), " removed ", h("span.faint.tiny", `(${num(pt.removed)} prev)`))),
      countAll
        ? h("details", { style: { marginTop: "8px" } },
          h("summary.small.acc", { style: { cursor: "pointer", userSelect: "none" } },
            `Inspect ${plural(countAll, "changed file")}`),
          groups)
        : h("div.muted.tiny", { style: { marginTop: "6px" } }, "No artefact differences in the latest scan.")
    );
  });

  return h("div.panel.rise",
    h("div.panel-head",
      h("div.row",
        h("h2", "Since last scan"),
        h("span.pill", `+${num(tot.added)} / ~${num(tot.changed)} / −${num(tot.removed)}`)),
      h("span.muted.tiny", `Previous scan total: +${num(ptot.added)} / ~${num(ptot.changed)} / −${num(ptot.removed)}`)),
    h("div.grid", { style: { gap: "10px" } }, devBlocks)
  );
}

function projectCard(p, i, onChanged) {
  return h("div.panel.pcard.press.rise", {
    style: { "--i": i },
    onclick: () => go("#/projects/" + p.id),
  },
    h("div.row",
      icon("folder", 16),
      h("span.name.grow.ellipsis", p.name),
      h("span.pill", p.devices.join(", "))),
    p.summary ? h("div.sum", p.summary) : null,
    h("div.meta",
      p.commits ? h("span", plural(p.commits, "commit")) : null,
      p.artefacts ? h("span", plural(p.artefacts, "artefact")) : null,
      (p.lines_added || p.lines_removed)
        ? h("span.num", h("span.up", "+" + num(p.lines_added)), " / ", h("span.down", "−" + num(p.lines_removed)))
        : null,
      p.files_touched ? h("span", `${plural(p.files_touched, "file")} touched`) : null),
    p.thumbs?.length
      ? h("div.thumbs", p.thumbs.map((t) =>
        h("div.tbox", {
          title: "Inspect artefact",
          onclick: (e) => { e.stopPropagation(); openItem(t.id, { onChanged }); },
        }, h("img", { src: t.thumb_url, loading: "lazy", alt: "" }))))
      : null,
    p.commit_subjects?.length
      ? h("div.subjects", p.commit_subjects.slice(0, 3).map((s) => h("div.ellipsis", "· " + s)))
      : null
  );
}

function sessionRow(s) {
  const durStr = spanDur(s.started_at, s.ended_at);
  return h("div.sess-row",
    dot(s.agent),
    h("div.sess-main",
      h("div.row.wrap",
        h("b", AGENT_NAME[s.agent] || s.agent),
        s.project ? h("a.pill", { href: "#/library" + qs({ project: s.project }) }, s.project) : null,
        h("span.muted.tiny", s.device),
        h("div.grow"),
        h("span.faint.tiny.num", `${hhmm(s.started_at)}–${hhmm(s.ended_at)}${durStr ? ` (${durStr})` : ""}`)),
      h("div.text2", s.title || h("span.muted", "(no prompt text)")),
      h("div.row.wrap.tiny.muted",
        h("span", plural(s.prompts, "prompt")),
        s.tokens ? h("span", `· ${num(Math.round(s.tokens / 1000))}k tokens`) : null,
        s.cwd ? h("span.mono.faint.ellipsis", { style: { maxWidth: "280px" } }, `· ${s.cwd}`) : null),
      s.files_written?.length
        ? h("details.tiny",
          h("summary.muted", { style: { cursor: "pointer" } }, `${plural(s.files_written.length, "file")} written`),
          h("div.sess-files", s.files_written.map((fp) => h("div.mono.tiny.text2", fp))))
        : null)
  );
}

function workLogSection(d, reload) {
  const projectNames = [...new Set([
    ...d.projects.map((p) => p.name),
    ...d.entries.map((e) => e.project).filter(Boolean),
  ])];
  const listId = "dt-entry-projects";

  const entryNodes = d.entries.map((e) => {
    const rowWrap = h("div");
    const drawView = () => {
      rowWrap.replaceChildren(
        h("div.entry-row",
          dot(e.by),
          h("div.grow", { style: { minWidth: 0 } },
            h("div.row.wrap",
              h("span.entry-title", e.title),
              e.project ? h("span.pill", e.project) : null,
              h("span.muted.tiny", `by ${AGENT_NAME[e.by] || e.by} · ${hhmm(e.at)}`)),
            e.details ? md(e.details) : null,
            e.paths?.length
              ? h("div.entry-paths", e.paths.map((p) => h("span.pill.mono", p)))
              : null),
          h("div.row", { style: { gap: "2px" } },
            h("button.icon-btn", { type: "button", title: "Edit entry", onclick: drawEdit }, icon("edit", 14)),
            h("button.icon-btn", {
              type: "button",
              title: "Remove entry",
              onclick: async () => {
                try {
                  await del("/entries/" + e.id);
                  toast("Removed work-log entry", {
                    action: {
                      label: "Undo",
                      fn: async () => {
                        const acts = (await get("/activity?limit=5")).activity;
                        const hit = acts.find((a) => a.can_undo && a.action === "entry.delete");
                        if (hit) { await post(`/activity/${hit.id}/undo`); reload(); }
                      },
                    },
                  });
                  reload();
                } catch (err) { fail(err); }
              },
            }, icon("trash", 14)))
        )
      );
    };

    const drawEdit = () => {
      const tIn = h("input.text", { value: e.title, placeholder: "Title" });
      const pIn = h("input.text", { value: e.project || "", placeholder: "Project (optional)", list: listId, style: { maxWidth: "220px" } });
      const dIn = h("textarea.text", { rows: 3, placeholder: "Details (markdown)" }, e.details || "");
      const pathsIn = h("input.text.mono", { value: (e.paths || []).join(", "), placeholder: "Paths touched (comma separated)" });
      rowWrap.replaceChildren(
        h("div.entry-row",
          h("div.col.grow",
            h("div.row.wrap", h("div.grow", tIn), pIn),
            dIn,
            pathsIn,
            h("div.row",
              h("button.btn.primary.sm", {
                type: "button",
                onclick: async () => {
                  try {
                    await patch("/entries/" + e.id, {
                      title: tIn.value,
                      details: dIn.value,
                      project: pIn.value,
                      paths: pathsIn.value.split(",").map((x) => x.trim()).filter(Boolean),
                    });
                    toast("Entry updated");
                    reload();
                  } catch (err) { fail(err); }
                },
              }, "Save"),
              h("button.btn.ghost.sm", { type: "button", onclick: drawView }, "Cancel"))))
      );
      tIn.focus();
    };

    drawView();
    return rowWrap;
  });

  const title = h("input.text", { placeholder: "What did you ship or figure out?" });
  const proj = h("input.text", { placeholder: "Project (optional)", list: listId, style: { maxWidth: "210px" } });
  const details = h("textarea.text", { placeholder: "Notes or markdown details (optional)", rows: 2 });
  const paths = h("input.text.mono", { placeholder: "Touched paths, comma separated (optional, e.g. ~/Desktop/Mosswicket/app.apk)" });
  const extraWrap = h("div.col.hidden", details, paths);
  const toggleExtra = h("button.btn.ghost.sm", {
    type: "button",
    onclick: () => {
      const open = extraWrap.classList.toggle("hidden");
      toggleExtra.textContent = open ? "+ Details & paths" : "Hide details";
    },
  }, "+ Details & paths");

  const submit = async (ev) => {
    ev?.preventDefault();
    if (!title.value.trim()) { title.focus(); return; }
    try {
      await post("/entries", {
        title: title.value.trim(),
        details: details.value,
        day: d.day,
        project: proj.value.trim() || null,
        paths: paths.value.split(",").map((x) => x.trim()).filter(Boolean),
      });
      toast("Added to work log");
      reload();
    } catch (e) { fail(e); }
  };

  return h("div.panel.tight",
    projectNames.length ? h("datalist", { id: listId }, projectNames.map((n) => h("option", { value: n }))) : null,
    d.entries.length
      ? h("div.list-rows", entryNodes)
      : h("div.muted.small", { style: { padding: "14px 16px", borderBottom: "1px solid var(--line)" } },
        "No notes logged on this day yet. Coding agents can write here via MCP (`log_work`), and you can add notes below."),
    h("form.col", { onsubmit: submit, style: { padding: "13px 15px", background: "var(--ground)" } },
      h("div.row.wrap", h("div.grow", title), proj, toggleExtra,
        h("button.btn.primary", { type: "submit" }, icon("plus", 14), "Add entry")),
      extraWrap)
  );
}

export async function page(main, rest) {
  const wrap = h("div.page");
  main.append(wrap);
  const want = rest[0] || "today";
  let first = true;
  let kindFilter = "";
  let makerFilter = "";

  async function load() {
    const d = await get("/days/" + encodeURIComponent(want));
    const real = d.day;
    state.currentDay = real;
    if (d.is_today) state.todayDay = real;
    else if (!state.todayDay) {
      get("/days/today").then((td) => { state.todayDay = td.day; }).catch(() => {});
    }

    const since = d.is_today ? await get("/changes").catch(() => null) : null;
    const scroll = scrollY;

    // Teaching onboarding card when no computers have been added yet
    const onboarding = !state.devices.length
      ? h("div.empty.rise", { style: { marginBottom: "18px" } },
        h("b", "No computers connected yet"),
        h("p", "Daytrail runs a lightweight stdlib-only scanner on each Mac or Linux machine you own to find new apps, videos, images, commits, and agent sessions."),
        h("div.actions",
          h("button.btn.primary", { type: "button", onclick: () => go("#/computers") }, icon("plus", 14), "Add your first computer"),
          h("a.btn", { href: "#/settings/access" }, icon("key", 14), "Connect Claude Code / Codex")))
      : null;

    const isYesterday = state.todayDay && real === shiftDay(state.todayDay, -1);
    const nextDay = shiftDay(real, 1);

    const dayNav = h("div.daybar",
      h("div.daypicker-wrap",
        h("button.icon-btn", {
          type: "button",
          title: "Previous day (←)",
          onclick: () => go("#/today/" + shiftDay(real, -1)),
        }, icon("left", 17)),
        h("div.date-title",
          d.is_today ? `Today · ${dayLabel(real)}` : isYesterday ? `Yesterday · ${dayLabel(real)}` : dayLabel(real)),
        h("button.icon-btn", {
          type: "button",
          title: "Next day (→)",
          disabled: d.is_today,
          onclick: () => go(state.todayDay && nextDay >= state.todayDay ? "#/today" : "#/today/" + nextDay),
        }, icon("right", 17))),
      !d.is_today ? h("button.btn.sm", { type: "button", onclick: () => go("#/today") }, "Jump to Today (T)") : null,
      h("input.date-jump", {
        type: "date",
        value: real,
        max: state.todayDay || undefined,
        title: "Pick a date",
        onchange: (e) => { if (e.target.value) go("#/today/" + e.target.value); },
      }),
      h("div.grow"),
      h("a.btn.ghost.sm", { href: "#/calendar" }, icon("calendar", 14), "Heatmap"),
      h("button.btn.ghost.sm", {
        type: "button",
        title: "Regenerate this day's story and summaries",
        onclick: async () => {
          try {
            await post(`/days/${real}/regenerate`);
            toast("Marked day for story regeneration");
            load();
          } catch (e) { fail(e); }
        },
      }, icon("refresh", 14), "Rewrite story")
    );

    const storyCard = h("div.panel.story-card.rise",
      h("h1", d.headline),
      d.story && d.story !== d.headline ? md(d.story, "story-prose") : null,
      d.highlights?.length ? h("div.hl", d.highlights.map((x) => h("span.hl-chip", x))) : null,
      h("div.story-foot",
        h("span",
          d.stale
            ? "Story queued for refresh…"
            : d.model && d.model !== "template"
              ? `Story written by ${d.model}${d.generated_at ? " · " + ago(d.generated_at) : ""}`
              : "Plain template summary from structured facts"),
        h("a.muted", { href: "#/settings/ai", style: { textDecoration: "none" } }, "AI settings →"))
    );

    const kindsPresent = KINDS.filter((k) => d.stats.by_kind[k]);
    const makersPresent = AGENTS.filter((a) => d.stats.by_made_by[a]);
    const filteredArts = d.artefacts.filter((a) =>
      (!kindFilter || a.kind === kindFilter) &&
      (!makerFilter || a.made_by === makerFilter)
    );

    wrap.replaceChildren(
      dayNav,
      onboarding,
      storyCard,
      h("div.section", statTiles(d)),
      h("div.section.grid.cols-2",
        h("div.panel.rise", h("h2", "Who made it"), splitBar(d.stats)),
        h("div.panel.rise",
          h("div.row-between", { style: { marginBottom: "4px" } },
            h("h2", "24-hour activity"),
            h("span.tiny.faint", "artefacts + commits")),
          hourStrip(d.hourly))),
      since ? h("div.section", sinceLastPanel(since, load)) : null,
      d.projects.length
        ? h("div.section",
          h("div.section-head",
            h("h2", "Projects"),
            h("span.muted.small", plural(d.projects.length, "project")),
            h("div.line"),
            h("a.btn.ghost.sm", { href: "#/projects" }, "All projects →")),
          h("div.grid.projcards", d.projects.map((p, i) => projectCard(p, i, load))))
        : null,
      h("div.section",
        h("div.section-head",
          h("h2", "Artefacts"),
          h("span.muted.small", plural(d.artefacts_total, "file")),
          h("div.line"),
          h("a.btn.ghost.sm", { href: "#/library" + qs({ day: real }) }, "Open in Library →")),
        (kindsPresent.length > 1 || makersPresent.length > 1)
          ? h("div.row.wrap", { style: { marginBottom: "12px", gap: "10px" } },
            kindsPresent.length > 1
              ? h("div.chips",
                [["", "All kinds", d.artefacts_total], ...kindsPresent.map((k) => [k, KIND_NAME[k], d.stats.by_kind[k]])]
                  .map(([k, l, cnt]) => h("button.chip" + (kindFilter === k ? ".on" : ""), {
                    type: "button",
                    onclick: () => { kindFilter = k; load(); },
                  }, l, h("span.cnt", num(cnt)))))
              : null,
            makersPresent.length > 1
              ? h("div.chips",
                makersPresent.map((m) => h("button.chip" + (makerFilter === m ? ".on" : ""), {
                  type: "button",
                  onclick: () => { makerFilter = makerFilter === m ? "" : m; load(); },
                }, dot(m), AGENT_NAME[m], h("span.cnt", num(d.stats.by_made_by[m])))))
              : null)
          : null,
        filteredArts.length
          ? gallery(filteredArts, { onChanged: load })
          : h("div.empty",
            h("b", kindFilter || makerFilter ? "No artefacts match that filter" : "No files trailed on this day"),
            h("p", kindFilter || makerFilter
              ? "Clear the filter chips above to see every file from this day."
              : d.is_today
                ? "New apps, videos, banners, screenshots, and PDFs under your watched folders appear here after the next scan."
                : "No artefacts were saved on this date."),
            h("div.actions",
              (kindFilter || makerFilter)
                ? h("button.btn", { type: "button", onclick: () => { kindFilter = ""; makerFilter = ""; load(); } }, "Reset filters")
                : d.is_today && state.devices.length
                  ? h("button.btn.primary", { type: "button", onclick: scanAll }, icon("scan", 14), "Scan now")
                  : null))
      ),
      h("div.section",
        h("div.section-head",
          h("h2", "Agent sessions"),
          h("span.muted.small", plural(d.sessions.length, "session")),
          h("div.line"),
          h("a.btn.ghost.sm", { href: "#/agents" }, "All sessions →")),
        d.sessions.length
          ? h("div.panel.tight", h("div.list-rows", d.sessions.map(sessionRow)))
          : h("div.empty",
            h("b", "No coding-agent sessions recorded"),
            h("p", "Daytrail reads Claude Code, Codex, and Gemini session logs on each computer when `Read coding-agent logs` is enabled."))
      ),
      h("div.section",
        h("div.section-head",
          h("h2", "Work log"),
          h("span.muted.small", plural(d.entries.length, "entry", "entries")),
          h("div.line")),
        workLogSection(d, load))
    );

    window.scrollTo(0, first ? 0 : scroll);
    first = false;
  }

  await load();
  onLive(["day.updated", "scan.finished", "entry.changed", "item.changed", "changed"], (e) => {
    const activeTag = document.activeElement?.tagName;
    if (activeTag && ["INPUT", "TEXTAREA"].includes(activeTag)) return;
    if (!e.day || e.day === state.currentDay || want === "today") {
      load().catch(() => {});
    }
  }, 450);
}
