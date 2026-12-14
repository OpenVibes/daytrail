// Calendar: full-year activity heatmap in 5 sand steps, filterable by kind and maker,
// current & best streaks, and a 12-week stacked bar chart of artefacts by kind (sand palette only).

import { get, qs } from "../api.js";
import { h, num, dayLabel, isoDay, plural } from "../ui.js";
import { AGENTS, AGENT_NAME, KINDS, KIND_NAME } from "../state.js";
import { dot, go } from "../components.js";
import { onLive } from "../nav.js";

// Strictly sand & warm-neutral steps (no rainbow category bars)
const SAND_SHADES = [
  "#E3C08D",
  "rgba(227, 192, 141, .76)",
  "rgba(227, 192, 141, .56)",
  "rgba(227, 192, 141, .40)",
  "rgba(227, 192, 141, .26)",
  "#5B554D",
  "#3F3B35",
];

export async function page(main) {
  const wrap = h("div.page");
  main.append(wrap);
  const f = { kind: "", made_by: "" };

  async function load() {
    const c = await get("/calendar" + qs({ kind: f.kind, made_by: f.made_by }));
    const by = Object.fromEntries(c.days.map((d) => [d.day, d]));

    const end = new Date(c.to + "T12:00:00");
    const fromDate = new Date(c.from + "T00:00:00");
    const start = new Date(c.from + "T12:00:00");
    start.setDate(start.getDate() - ((start.getDay() + 6) % 7)); // Align to Monday

    const cell = 13, gap = 3, left = 30;
    const weeksCount = Math.ceil(((end - start) / 86400000 + 1) / 7);
    const W = left + weeksCount * (cell + gap) + 4;
    const H = 20 + 7 * (cell + gap);
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", String(W));
    svg.setAttribute("height", String(H));

    const addText = (x, y, txt) => {
      const e = document.createElementNS(ns, "text");
      e.setAttribute("x", String(x));
      e.setAttribute("y", String(y));
      e.setAttribute("fill", "#6B655D");
      e.setAttribute("font-size", "10");
      e.textContent = txt;
      svg.append(e);
    };

    ["Mon", "Wed", "Fri"].forEach((t, i) => addText(0, 19 + (i * 2) * (cell + gap) + 10, t));

    const defaultReadout = c.days.length
      ? `${dayLabel(c.from, false)} – ${dayLabel(c.to)}: ${plural(c.totals.active_days, "active day")}`
      : "Hover a square to inspect a day; click to open its trail.";
    const readout = h("span.muted.small.num", defaultReadout);

    let lastMonth = -1;
    for (let w = 0; w < weeksCount; w++) {
      for (let dow = 0; dow < 7; dow++) {
        const d = new Date(start);
        d.setDate(start.getDate() + w * 7 + dow);
        if (d > end || d < fromDate) continue;
        const key = isoDay(d);
        const info = by[key];
        if (dow === 0 && d.getMonth() !== lastMonth && d.getDate() <= 7) {
          addText(left + w * (cell + gap), 11, d.toLocaleDateString("en-GB", { month: "short" }));
          lastMonth = d.getMonth();
        }
        const rect = document.createElementNS(ns, "rect");
        rect.setAttribute("x", String(left + w * (cell + gap)));
        rect.setAttribute("y", String(18 + dow * (cell + gap)));
        rect.setAttribute("width", String(cell));
        rect.setAttribute("height", String(cell));
        rect.setAttribute("rx", "2");
        rect.setAttribute("class", "cell lv" + (info ? info.level : 0));

        const summary = info
          ? `${dayLabel(key)} · ${plural(info.artefacts, "artefact")}, ${plural(info.commits, "commit")}, ${plural(info.sessions, "session")} (score ${info.score})`
          : `${dayLabel(key)} · no activity`;
        const tip = document.createElementNS(ns, "title");
        tip.textContent = summary;
        rect.append(tip);
        rect.addEventListener("mouseenter", () => { readout.textContent = summary; });
        rect.addEventListener("mouseleave", () => { readout.textContent = defaultReadout; });
        rect.addEventListener("click", () => go("#/today/" + key));
        svg.append(rect);
      }
    }

    const heat = h("div.heat", svg);
    requestAnimationFrame(() => { heat.scrollLeft = heat.scrollWidth; });

    // 12-week bar chart
    const maxWeek = Math.max(1, ...c.weeks.map((w) => w.total));
    const kindsInRange = [...new Set(c.weeks.flatMap((w) => Object.keys(w.by_kind)))]
      .sort((a, b) => KINDS.indexOf(a) - KINDS.indexOf(b));
    const shade = (k) => SAND_SHADES[Math.min(Math.max(0, kindsInRange.indexOf(k)), SAND_SHADES.length - 1)];
    const kindTotals12 = Object.fromEntries(
      kindsInRange.map((k) => [k, c.weeks.reduce((s, w) => s + (w.by_kind[k] || 0), 0)])
    );

    const hasFilters = !!(f.kind || f.made_by);

    wrap.replaceChildren(
      h("div.head",
        h("h1", "Calendar"),
        h("span.sub", "365 days of artefacts, commits, and agent sessions"),
        h("div.grow"),
        hasFilters ? h("button.btn.ghost.sm", {
          type: "button",
          onclick: () => { f.kind = ""; f.made_by = ""; load(); },
        }, "Reset filters") : null),

      // Filter bar: Maker chips + Kind selector
      h("div.row.wrap", { style: { marginBottom: "16px", gap: "10px" } },
        h("div.chips",
          h("button.chip" + (!f.made_by ? ".on" : ""), {
            type: "button",
            onclick: () => { f.made_by = ""; load(); },
          }, "Everyone"),
          ...AGENTS.filter((a) => a !== "unknown").map((a) =>
            h("button.chip" + (f.made_by === a ? ".on" : ""), {
              type: "button",
              onclick: () => { f.made_by = f.made_by === a ? "" : a; load(); },
            }, dot(a), AGENT_NAME[a]))
        ),
        h("div.grow"),
        h("select.text", {
          "aria-label": "Filter by artefact kind",
          onchange: (e) => { f.kind = e.target.value; load(); },
        },
          h("option", { value: "" }, "All kinds (+ commits & sessions)"),
          KINDS.map((k) => h("option", { value: k, selected: f.kind === k }, `${KIND_NAME[k]} only`)))
      ),

      // Streak & totals tiles
      h("div.grid.tiles",
        h("div.panel.tile.rise", { style: { "--i": 0 } },
          h("div.l", "Current streak"),
          h("div.n", plural(c.streak.current, "day")),
          h("div.subline.muted", c.streak.last_active_day ? `Last active ${dayLabel(c.streak.last_active_day, false)}` : "No active days yet")),
        h("div.panel.tile.rise", { style: { "--i": 1 } },
          h("div.l", "Best streak"),
          h("div.n", plural(c.streak.best, "day")),
          h("div.subline.muted", "Consecutive days with a trail")),
        h("div.panel.tile.rise", { style: { "--i": 2 } },
          h("div.l", "Active days"),
          h("div.n", num(c.totals.active_days)),
          h("div.subline.muted", `${Math.round((c.totals.active_days / 365) * 100)}% of the last year`)),
        h("div.panel.tile.rise", { style: { "--i": 3 } },
          h("div.l", f.kind ? KIND_NAME[f.kind] : "Artefacts"),
          h("div.n", num(c.totals.artefacts)),
          h("div.subline.muted", f.kind
            ? `Filtered to ${KIND_NAME[f.kind].toLowerCase()}`
            : `${plural(c.totals.commits, "commit")} · ${plural(c.totals.sessions, "session")}`))
      ),

      // Year heatmap panel
      h("div.section",
        h("div.panel.rise",
          h("div.panel-head",
            h("h2", "Year heatmap"),
            readout),
          heat,
          h("div.row-between.wrap.tiny.muted", { style: { marginTop: "8px" } },
            h("span", "Click any cell to open that day"),
            h("div.row", { style: { gap: "5px" } },
              "Less",
              [0, 1, 2, 3, 4, 5].map((lv) => h("span.swatch", {
                style: {
                  background: lv
                    ? ["", "rgba(227,192,141,.20)", "rgba(227,192,141,.38)", "rgba(227,192,141,.58)", "rgba(227,192,141,.80)", "#E3C08D"][lv]
                    : "#1E1C19",
                },
              })),
              "More")))
      ),

      // 12-week bar chart
      h("div.section",
        h("div.section-head",
          h("h2", "Last 12 weeks"),
          h("span.muted.small", "artefacts per week by kind"),
          h("div.line")),
        h("div.panel.rise",
          kindsInRange.length
            ? [
              h("div.weeks", c.weeks.map((w) => {
                const breakdown = kindsInRange
                  .filter((k) => w.by_kind[k])
                  .map((k) => `${KIND_NAME[k]}: ${w.by_kind[k]}`)
                  .join(", ");
                return h("div.w", {
                  title: `Week of ${dayLabel(w.start, false)}: ${plural(w.total, "artefact")}${breakdown ? ` (${breakdown})` : ""}`,
                },
                  w.total ? h("div.w-tot", num(w.total)) : null,
                  kindsInRange.filter((k) => w.by_kind[k]).map((k) => h("i", {
                    style: {
                      height: Math.max(3, (w.by_kind[k] / maxWeek) * 132).toFixed(1) + "px",
                      background: shade(k),
                    },
                  })));
              })),
              h("div.weeks-axis", c.weeks.map((w) => h("span", dayLabel(w.start, false).replace(" ", "\u00a0")))),
              h("div.legend", kindsInRange.map((k) => h("span.legend-item",
                h("span.swatch", { style: { background: shade(k) } }),
                h("span", KIND_NAME[k]),
                h("b.num", num(kindTotals12[k]))))),
            ]
            : h("div.muted.small", { style: { padding: "16px 0", textAlign: "center" } }, "No artefacts in the last 12 weeks for this filter."))
      )
    );
  }

  await load();
  onLive(["scan.finished", "day.updated", "item.changed", "changed"], () => load().catch(() => {}), 600);
}
