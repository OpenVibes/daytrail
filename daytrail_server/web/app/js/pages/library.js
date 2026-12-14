// Library: every artefact across computers, filterable by kind, subkind, maker, computer, project,
// date, and status; switchable between Grid (with 4-frame video hover strip) and List view; detail drawer.

import { get, qs } from "../api.js";
import { h, icon, bytes, dur, dayLabel, num, fail, hhmm, debounce, plural } from "../ui.js";
import { AGENTS, AGENT_NAME, KINDS, KIND_NAME, SUBKIND_NAME } from "../state.js";
import { dot, gallery, openItem, kindWord } from "../components.js";
import { onLive } from "../nav.js";

export async function page(main, _rest, query) {
  const wrap = h("div.page");
  main.append(wrap);

  const f = {
    q: query.get("q") || "",
    kind: query.get("kind") || "",
    subkind: query.get("subkind") || "",
    made_by: query.get("made_by") || "",
    device: query.get("device") || "",
    project: query.get("project") ?? "__all__", // "__all__" = any, "" = loose files
    day: query.get("day") || "",
    status: "active", // active | nobaseline | removed | hidden | all
  };
  let view = localStorage.getItem("dt.view") || "grid";
  let facets = await get("/items/facets");
  let cursor = null, loaded = [], total = 0;

  const countEl = h("span.sub");
  const results = h("div");
  const moreWrap = h("div", { style: { textAlign: "center", marginTop: "18px" } });
  const activeChips = h("div.chips", { style: { marginBottom: "12px" } });

  function buildParams(cur) {
    const p = {
      q: f.q.trim(),
      kind: f.kind,
      subkind: f.subkind,
      made_by: f.made_by,
      device: f.device,
      day: f.day,
      limit: 60,
      cursor: cur || "",
      removed: f.status === "removed" ? "only" : f.status === "all" ? "all" : "hide",
      hidden: f.status === "hidden" ? "only" : "hide",
      baseline: f.status === "nobaseline" ? "hide" : "all",
    };
    if (f.project !== "__all__") p.project = f.project;
    return p;
  }

  async function fetchPage(reset) {
    if (reset) { cursor = null; loaded = []; }
    let url = "/items" + qs(buildParams(cursor));
    // Special case: loose files require empty project="" query param
    if (f.project === "") {
      url += (url.includes("?") ? "&" : "?") + "project=";
    }
    const r = await get(url);
    loaded = reset ? r.items : loaded.concat(r.items);
    cursor = r.next_cursor;
    total = r.total;
    draw();
  }

  function hasActiveFilter() {
    return !!(f.q.trim() || f.kind || f.subkind || f.made_by || f.device || f.project !== "__all__" || f.day || f.status !== "active");
  }

  function resetFilters() {
    f.q = ""; searchIn.value = "";
    f.kind = ""; kindSel.value = "";
    f.subkind = ""; rebuildSubkinds();
    f.made_by = ""; makerSel.value = "";
    f.device = ""; devSel.value = "";
    f.project = "__all__"; projSel.value = "__all__";
    f.day = "";
    f.status = "active"; statusSel.value = "active";
    fetchPage(true).catch(fail);
  }

  function drawChips() {
    const chips = [];
    if (f.day) {
      chips.push(h("button.chip.on", {
        type: "button",
        onclick: () => { f.day = ""; fetchPage(true).catch(fail); },
      }, icon("calendar", 13), dayLabel(f.day, false), " ✕"));
    }
    if (hasActiveFilter()) {
      chips.push(h("button.btn.ghost.sm", { type: "button", onclick: resetFilters }, "Reset filters"));
    }
    activeChips.replaceChildren(chips);
    activeChips.classList.toggle("hidden", !chips.length);
  }

  function drawList(items) {
    return h("div.panel.tight",
      h("div.table-wrap",
        h("table.table",
          h("thead",
            h("tr",
              h("th", { style: { width: "64px" } }, ""),
              h("th", "Artefact"),
              h("th", "Type"),
              h("th.hide-sm", "Project"),
              h("th", "Made by"),
              h("th.hide-sm", "When"),
              h("th.r", "Size"))),
          h("tbody", items.map((i) =>
            h("tr.press", { onclick: () => openItem(i.id, { onChanged: () => fetchPage(true).catch(() => {}) }) },
              h("td",
                h("div.lib-thumb-sm",
                  i.thumb_url ? h("img", { src: i.thumb_url, loading: "lazy", alt: "" }) : icon(i.kind, 16))),
              h("td",
                h("div.row", { style: { gap: "6px" } },
                  h("b.ellipsis", { style: { maxWidth: "310px" } }, i.name),
                  i.copies ? h("span.pill.acc", `+${i.copies}`) : null,
                  i.removed ? h("span.pill.bad", "removed") : null,
                  i.hidden ? h("span.pill", "hidden") : null),
                h("div.mono.tiny.muted.ellipsis", { style: { maxWidth: "340px" } },
                  i.caption ? `${i.caption} · ${i.path}` : i.path)),
              h("td.small",
                h("span.pill", kindWord(i)),
                i.meta?.version ? h("span.acc.mono.tiny", " v" + i.meta.version) : null,
                i.meta?.duration ? h("span.muted.mono.tiny", " " + dur(i.meta.duration)) : null),
              h("td.small.hide-sm", i.project || h("span.muted", "loose")),
              h("td.small", h("div.row", { style: { gap: "6px" } }, dot(i.made_by), AGENT_NAME[i.made_by] || i.made_by)),
              h("td.muted.small.num.hide-sm", `${dayLabel(i.day, false)} ${hhmm(i.made_at)}`),
              h("td.r.num.small", bytes(i.size)))
          ))))
    );
  }

  function draw() {
    countEl.textContent = plural(total, "artefact");
    drawChips();
    results.replaceChildren(
      loaded.length
        ? (view === "grid"
          ? gallery(loaded, { onChanged: () => fetchPage(true).catch(() => {}) })
          : drawList(loaded))
        : h("div.empty",
          h("b", hasActiveFilter() ? "No artefacts match these filters" : "Your library is empty"),
          h("p", hasActiveFilter()
            ? "Broaden your search or reset the active filters."
            : "Artefacts discovered on your computers (apps, videos, images, PDFs, models, datasets) appear here."),
          hasActiveFilter()
            ? h("div.actions", h("button.btn", { type: "button", onclick: resetFilters }, "Reset filters"))
            : null)
    );
    moreWrap.replaceChildren(
      cursor
        ? h("button.btn", {
          type: "button",
          onclick: () => fetchPage(false).catch(fail),
        }, `Show more (${num(Math.max(0, total - loaded.length))} remaining)`)
        : null
    );
  }

  const searchIn = h("input.text", {
    placeholder: "Search names, paths, captions…",
    value: f.q,
    oninput: debounce(() => { f.q = searchIn.value; fetchPage(true).catch(fail); }, 220),
  });

  const kindSel = h("select.text", {
    "aria-label": "Kind",
    onchange: (e) => {
      f.kind = e.target.value;
      f.subkind = "";
      rebuildSubkinds();
      fetchPage(true).catch(fail);
    },
  },
    h("option", { value: "" }, "All kinds"),
    KINDS.filter((k) => facets.kinds[k] || f.kind === k).map((k) =>
      h("option", { value: k, selected: f.kind === k }, `${KIND_NAME[k]} (${num(facets.kinds[k] || 0)})`))
  );

  const subSel = h("select.text", {
    "aria-label": "Subtype",
    onchange: (e) => { f.subkind = e.target.value; fetchPage(true).catch(fail); },
  });

  function rebuildSubkinds() {
    const entries = Object.entries(facets.subkinds || {})
      .filter(([key]) => !f.kind || key.startsWith(f.kind + "."))
      .sort((a, b) => b[1] - a[1]);
    subSel.replaceChildren(
      h("option", { value: "" }, "All subtypes"),
      entries.map(([key, cnt]) => {
        const sub = key.split(".")[1];
        const lbl = SUBKIND_NAME[sub] || sub;
        return h("option", { value: sub, selected: f.subkind === sub }, `${lbl} (${num(cnt)})`);
      })
    );
  }
  rebuildSubkinds();

  const makerSel = h("select.text", {
    "aria-label": "Maker",
    onchange: (e) => { f.made_by = e.target.value; fetchPage(true).catch(fail); },
  },
    h("option", { value: "" }, "Any maker"),
    AGENTS.filter((a) => facets.made_by[a] || f.made_by === a).map((a) =>
      h("option", { value: a, selected: f.made_by === a }, `${AGENT_NAME[a]} (${num(facets.made_by[a] || 0)})`))
  );

  const devSel = h("select.text", {
    "aria-label": "Computer",
    onchange: (e) => { f.device = e.target.value; fetchPage(true).catch(fail); },
  },
    h("option", { value: "" }, "Any computer"),
    (facets.devices || []).map((d) =>
      h("option", { value: String(d.id), selected: f.device === String(d.id) }, d.name))
  );

  const projSel = h("select.text", {
    "aria-label": "Project",
    onchange: (e) => { f.project = e.target.value; fetchPage(true).catch(fail); },
  },
    h("option", { value: "__all__", selected: f.project === "__all__" }, "Any project"),
    h("option", { value: "", selected: f.project === "" }, "(Loose files)"),
    (facets.projects || []).map((p) =>
      h("option", { value: p, selected: f.project.toLowerCase() === p.toLowerCase() }, p))
  );

  const statusSel = h("select.text", {
    "aria-label": "Visibility",
    onchange: (e) => { f.status = e.target.value; fetchPage(true).catch(fail); },
  },
    h("option", { value: "active" }, "On disk (incl. baseline)"),
    h("option", { value: "nobaseline" }, "Trailed days only"),
    h("option", { value: "removed" }, "Removed files"),
    h("option", { value: "hidden" }, "Hidden files")
  );

  const viewToggle = h("div.seg");
  const paintViewToggle = () => {
    viewToggle.replaceChildren(
      [["grid", "grid", "Grid"], ["list", "list", "List"]].map(([v, ic, lbl]) =>
        h("button" + (view === v ? ".on" : ""), {
          type: "button",
          onclick: () => {
            view = v;
            localStorage.setItem("dt.view", v);
            paintViewToggle();
            draw();
          },
        }, icon(ic, 14), lbl))
    );
  };
  paintViewToggle();

  wrap.append(
    h("div.head",
      h("h1", "Library"),
      countEl,
      h("div.grow"),
      viewToggle),
    h("div.toolbar",
      h("div.search-input", h("span.ic", icon("search", 15)), searchIn),
      kindSel,
      subSel,
      makerSel,
      devSel,
      projSel,
      statusSel),
    activeChips,
    results,
    moreWrap
  );

  await fetchPage(true);
  onLive(["scan.finished", "item.changed", "changed"], async () => {
    facets = await get("/items/facets").catch(() => facets);
    rebuildSubkinds();
    fetchPage(true).catch(() => {});
  }, 500);
}
