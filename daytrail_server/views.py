"""The read side: items, days, calendar, changes, projects, sessions, agents, digest, search."""

from __future__ import annotations

import base64
import time
from datetime import datetime, timedelta
from typing import Any

from . import timewords
from .db import Invalid, NotFound, iso, jload
from .story import template_story

LIVE = "i.removed_at IS NULL AND i.hidden=0"
AGENTS = ("you", "claude", "codex", "gemini", "agy", "opencode")
NUM_STATS = ("artefacts", "bytes", "commits", "lines_added", "lines_removed", "files_touched", "sessions", "projects")


def _same(scope: str) -> str:
    s = "j.device_id=i.device_id AND j.fingerprint=i.fingerprint AND j.removed_at IS NULL AND j.hidden=0"
    return s + (" AND j.day=i.day AND j.baseline=0" if scope == "day" else "")


def dedup_sql(scope: str) -> str:
    return f"(i.fingerprint='' OR NOT EXISTS(SELECT 1 FROM items j WHERE {_same(scope)} AND j.id<i.id))"


def copies_sql(scope: str) -> str:
    return f"(CASE WHEN i.fingerprint='' THEN 0 ELSE (SELECT COUNT(*) FROM items j WHERE {_same(scope)} AND j.id<>i.id) END)"


def weight(kind: str, subkind: str) -> float:
    if kind in ("app", "video"):
        return 5
    if kind == "document":
        return 2
    if kind == "image":
        return {"banner": 2, "social": 2, "poster": 2, "screenshot": 0.5}.get(subkind, 1)
    return 1


def empty_stats() -> dict[str, Any]:
    return {"artefacts": 0, "bytes": 0, "by_kind": {}, "by_subkind": {}, "by_made_by": {}, "commits": 0, "commits_by": {},
            "lines_added": 0, "lines_removed": 0, "files_touched": 0, "sessions": 0, "sessions_by": {}, "projects": 0}


class ViewsMixin:
    # ------------------------------------------------------------------ items

    def item_out(self, r: dict[str, Any], base: str = "") -> dict[str, Any]:
        return {
            "id": r["id"], "device_id": r["device_id"], "device": r.get("device_name", ""), "path": r["path"],
            "name": r["name"], "project": r["project"], "kind": r["kind"], "subkind": r["subkind"], "size": r["size"],
            "mtime": iso(r["mtime"]), "made_at": iso(r["made_at"]), "day": r["day"], "meta": jload(r["meta"], {}),
            "has_thumb": bool(r["has_thumb"]), "has_strip": bool(r["has_strip"]),
            "thumb_url": self.thumb_url(r, False, base), "strip_url": self.thumb_url(r, True, base),
            "made_by": r["made_by"], "made_by_evidence": r["made_by_evidence"], "caption": r["caption"],
            "copies": r.get("copies", 0), "first_scan_id": r["first_scan_id"], "last_scan_id": r["last_scan_id"],
            "removed": r["removed_at"] is not None, "hidden": bool(r["hidden"]), "baseline": bool(r["baseline"]),
            "created_at": iso(r["created_at"]), "updated_at": iso(r["updated_at"] or r["created_at"]),
        }

    def _device_id(self, ref: Any) -> int:
        return self.find_device(ref)["id"]

    def list_items(self, kind: str = "", subkind: str = "", device: Any = None, project: str | None = None,
                   made_by: str = "", day: str = "", frm: str = "", to: str = "", q: str = "", removed: str = "hide",
                   hidden: str = "hide", baseline: str = "all", limit: int = 60, cursor: str = "",
                   base: str = "", by: str = "") -> dict[str, Any]:
        """Without `by` a range goes by the day something was made; `created` is when a scan first saw the file."""
        where, args = self.within(frm, to, by, "i.day", "i.created_at" if by else "i.made_at",
                                  "COALESCE(i.updated_at, i.created_at)")
        dayed = bool(day or frm or to) and not by
        scope = "day" if dayed else "all"
        if kind:
            where.append("i.kind=?")
            args.append(kind)
        if subkind:
            where.append("i.subkind=?")
            args.append(subkind)
        if device not in (None, ""):
            where.append("i.device_id=?")
            args.append(self._device_id(device))
        if project is not None:
            where.append("lower(i.project)=lower(?)")
            args.append(project)
        if made_by:
            where.append("i.made_by=?")
            args.append(made_by)
        if day:
            where.append("i.day=?")
            args.append(self.resolve_day(day))
        if q.strip():
            like = "%" + q.strip().replace("%", r"\%").replace("_", r"\_") + "%"
            where.append("(i.name LIKE ? ESCAPE '\\' OR i.path LIKE ? ESCAPE '\\' OR COALESCE(i.caption,'') LIKE ? ESCAPE '\\')")
            args += [like, like, like]
        if removed == "hide":
            where.append("i.removed_at IS NULL")
        elif removed == "only":
            where.append("i.removed_at IS NOT NULL")
        if hidden == "hide":
            where.append("i.hidden=0")
        elif hidden == "only":
            where.append("i.hidden=1")
        if baseline == "hide" or dayed:
            where.append("i.baseline=0")
        where.append(dedup_sql(scope))
        sql_where = " AND ".join(where)
        total = self.db.val(f"SELECT COUNT(*) FROM items i WHERE {sql_where}", args, 0)
        cur_sql, cur_args = "", []
        if cursor:
            try:
                made, iid = base64.urlsafe_b64decode(cursor.encode()).decode().split(":")
                cur_sql, cur_args = " AND (i.made_at<? OR (i.made_at=? AND i.id<?))", [float(made), float(made), int(iid)]
            except (ValueError, UnicodeError):
                raise Invalid("That page cursor isn't valid.") from None
        limit = max(1, min(300, limit))
        rows = self.db.q(
            f"SELECT i.*, d.name AS device_name, {copies_sql(scope)} AS copies FROM items i JOIN devices d ON d.id=i.device_id "
            f"WHERE {sql_where}{cur_sql} ORDER BY i.made_at DESC, i.id DESC LIMIT ?", (*args, *cur_args, limit + 1))
        more = len(rows) > limit
        rows = rows[:limit]
        nxt = base64.urlsafe_b64encode(f"{rows[-1]['made_at']!r}:{rows[-1]['id']}".encode()).decode() if more and rows else None
        return {"items": [self.item_out(r, base) for r in rows], "next_cursor": nxt, "total": total}

    def item_detail(self, item_id: int, base: str = "") -> dict[str, Any]:
        r = self.db.one(f"SELECT i.*, d.name AS device_name, {copies_sql('all')} AS copies FROM items i "
                        "JOIN devices d ON d.id=i.device_id WHERE i.id=?", (item_id,))
        if not r:
            raise NotFound("No such artefact.")
        out = self.item_out(r, base)
        ses = None
        if r["session_key"]:
            s = self.db.one(f"{self._SESSION_SQL} WHERE s.device_id=? AND s.session_key=?", (r["device_id"], r["session_key"]))
            ses = self.session_out(s) if s else None
        out["session"] = ses
        first = self.db.val("SELECT started_at FROM scans WHERE id=?", (r["first_scan_id"],))
        last = self.db.val("SELECT COALESCE(finished_at, started_at) FROM scans WHERE id=?", (r["last_scan_id"],))
        out["first_seen"], out["last_seen"] = iso(first or r["created_at"]), iso(last)
        out["copy_paths"] = [x["path"] for x in self.db.q(
            "SELECT path FROM items i WHERE device_id=? AND fingerprint=? AND fingerprint!='' AND id<>? AND removed_at IS NULL "
            "LIMIT 20", (r["device_id"], r["fingerprint"], item_id))]
        return out

    def facets(self) -> dict[str, Any]:
        rows = self.db.q(f"SELECT kind, subkind, made_by, project, COUNT(*) n FROM items i WHERE {LIVE} AND {dedup_sql('all')} "
                         "GROUP BY kind, subkind, made_by, project")
        kinds: dict[str, int] = {}
        subs: dict[str, int] = {}
        mb: dict[str, int] = {}
        projects: set[str] = set()
        for r in rows:
            kinds[r["kind"]] = kinds.get(r["kind"], 0) + r["n"]
            if r["subkind"]:
                k = f"{r['kind']}.{r['subkind']}"
                subs[k] = subs.get(k, 0) + r["n"]
            mb[r["made_by"]] = mb.get(r["made_by"], 0) + r["n"]
            if r["project"]:
                projects.add(r["project"])
        return {"kinds": kinds, "subkinds": subs, "made_by": mb, "projects": sorted(projects, key=str.lower),
                "devices": [{"id": d["id"], "name": d["name"]} for d in self.db.q("SELECT id, name FROM devices ORDER BY id")]}

    # ------------------------------------------------------------------ sessions

    _SESSION_SQL = ("SELECT s.*, d.name AS device_name, p.name AS project_name FROM sessions s "
                    "JOIN devices d ON d.id=s.device_id LEFT JOIN projects p ON p.id=s.project_id")

    def session_out(self, s: dict[str, Any]) -> dict[str, Any]:
        return {"id": s["id"], "device_id": s["device_id"], "device": s["device_name"], "agent": s["agent"],
                "session_key": s["session_key"], "cwd": s["cwd"], "project": s["project_name"],
                "started_at": iso(s["started_at"]), "ended_at": iso(s["ended_at"]), "day": s["day"], "title": s["title"],
                "prompts": s["prompts"], "files_written": jload(s["files_written"], []), "tokens": s["tokens"],
                "created_at": iso(s["started_at"]), "updated_at": iso(s["ended_at"])}

    def sessions(self, day: str = "", frm: str = "", to: str = "", agent: str = "", project: str = "", device: Any = None,
                 limit: int = 100, by: str = "") -> list[dict[str, Any]]:
        where, args = self.within(frm, to, by, "s.day", "s.started_at", "s.ended_at")
        if day:
            where.append("s.day=?")
            args.append(self.resolve_day(day))
        if agent:
            where.append("s.agent=?")
            args.append(agent)
        if project:
            where.append("lower(p.name)=lower(?)")
            args.append(project)
        if device not in (None, ""):
            where.append("s.device_id=?")
            args.append(self._device_id(device))
        sql = self._SESSION_SQL + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY s.started_at DESC LIMIT ?"
        return [self.session_out(r) for r in self.db.q(sql, (*args, max(1, min(500, limit))))]

    def agents_summary(self, days: int = 30) -> dict[str, Any]:
        days = max(1, min(366, days))
        frm = self.shift(self.today(), -(days - 1))
        agents: dict[str, dict[str, int]] = {}

        def row(a: str) -> dict[str, int]:
            return agents.setdefault(a, {"sessions": 0, "prompts": 0, "files_written": 0, "tokens": 0, "commits": 0, "artefacts": 0})

        by_day: dict[str, dict[str, Any]] = {}
        for s in self.db.q("SELECT agent, day, prompts, files_written, tokens FROM sessions WHERE day>=?", (frm,)):
            r = row(s["agent"])
            r["sessions"] += 1
            r["prompts"] += s["prompts"]
            r["files_written"] += len(jload(s["files_written"], []))
            r["tokens"] += s["tokens"] or 0
            bd = by_day.setdefault(s["day"], {"day": s["day"]})
            bd[s["agent"]] = bd.get(s["agent"], 0) + 1
        for c in self.db.q("SELECT author_kind a, COUNT(*) n FROM commits WHERE day>=? GROUP BY author_kind", (frm,)):
            row(c["a"])["commits"] += c["n"]
        for c in self.db.q(f"SELECT made_by a, COUNT(*) n FROM items i WHERE day>=? AND {LIVE} AND i.baseline=0 "
                           f"AND {dedup_sql('day')} GROUP BY made_by", (frm,)):
            row(c["a"])["artefacts"] += c["n"]
        return {"days": days, "agents": agents, "by_day": [by_day[d] for d in sorted(by_day)]}

    # ------------------------------------------------------------------ stats

    def stats_many(self, days: list[str]) -> dict[str, dict[str, Any]]:
        out = {d: empty_stats() for d in days}
        if not days:
            return out
        ph = ",".join("?" * len(days))
        names: dict[str, set[str]] = {d: set() for d in days}
        for r in self.db.q(
                f"SELECT i.day, i.kind, i.subkind, i.made_by, i.project, COUNT(*) n, SUM(i.size) b FROM items i "
                f"WHERE i.day IN ({ph}) AND {LIVE} AND i.baseline=0 AND {dedup_sql('day')} "
                "GROUP BY i.day, i.kind, i.subkind, i.made_by, i.project", days):
            s = out[r["day"]]
            s["artefacts"] += r["n"]
            s["bytes"] += r["b"] or 0
            s["by_kind"][r["kind"]] = s["by_kind"].get(r["kind"], 0) + r["n"]
            if r["subkind"]:
                k = f"{r['kind']}.{r['subkind']}"
                s["by_subkind"][k] = s["by_subkind"].get(k, 0) + r["n"]
            s["by_made_by"][r["made_by"]] = s["by_made_by"].get(r["made_by"], 0) + r["n"]
            if r["project"]:
                names[r["day"]].add(r["project"].lower())
        for r in self.db.q(f"SELECT c.day, c.author_kind a, p.name, COUNT(*) n, SUM(c.insertions) ins, SUM(c.deletions) del "
                           f"FROM commits c LEFT JOIN projects p ON p.id=c.project_id WHERE c.day IN ({ph}) "
                           "GROUP BY c.day, c.author_kind, p.name", days):
            s = out[r["day"]]
            s["commits"] += r["n"]
            s["commits_by"][r["a"]] = s["commits_by"].get(r["a"], 0) + r["n"]
            s["lines_added"] += r["ins"] or 0
            s["lines_removed"] += r["del"] or 0
            if r["name"]:
                names[r["day"]].add(r["name"].lower())
        for r in self.db.q(f"SELECT s.day, s.agent, p.name, COUNT(*) n FROM sessions s LEFT JOIN projects p ON p.id=s.project_id "
                           f"WHERE s.day IN ({ph}) GROUP BY s.day, s.agent, p.name", days):
            s = out[r["day"]]
            s["sessions"] += r["n"]
            s["sessions_by"][r["agent"]] = s["sessions_by"].get(r["agent"], 0) + r["n"]
            if r["name"]:
                names[r["day"]].add(r["name"].lower())
        for r in self.db.q(f"SELECT pd.day, p.name, SUM(pd.files_touched) n FROM project_days pd JOIN projects p ON p.id=pd.project_id "
                           f"WHERE pd.day IN ({ph}) GROUP BY pd.day, p.name", days):
            out[r["day"]]["files_touched"] += r["n"] or 0
            if r["n"]:
                names[r["day"]].add(r["name"].lower())
        for d, n in names.items():
            out[d]["projects"] = len(n)
        return out

    def stats(self, day: str) -> dict[str, Any]:
        return self.stats_many([day])[day]

    # ------------------------------------------------------------------ day

    def _day_projects(self, day: str, base: str) -> list[dict[str, Any]]:
        rows = self.db.q(
            "SELECT pd.*, p.name, p.id AS pid, p.device_id, d.name AS device FROM project_days pd JOIN projects p ON p.id=pd.project_id "
            "JOIN devices d ON d.id=p.device_id WHERE pd.day=? AND (pd.commits>0 OR pd.artefacts>0 OR pd.files_touched>0)", (day,))
        grouped: dict[str, dict[str, Any]] = {}
        for r in rows:
            g = grouped.setdefault(r["name"].lower(), {"id": r["pid"], "name": r["name"], "summary": "", "commits": 0, "lines_added": 0,
                                                       "lines_removed": 0, "files_touched": 0, "artefacts": 0, "devices": [],
                                                       "_pids": []})
            g["summary"] = g["summary"] or r["summary"]
            for k in ("commits", "lines_added", "lines_removed", "files_touched", "artefacts"):
                g[k] += r[k]
            if r["device"] not in g["devices"]:
                g["devices"].append(r["device"])
            g["_pids"].append(r["pid"])
        out = []
        for g in grouped.values():
            pids = g.pop("_pids")
            ph = ",".join("?" * len(pids))
            g["commit_subjects"] = [c["subject"] for c in self.db.q(
                f"SELECT subject FROM commits WHERE project_id IN ({ph}) AND day=? ORDER BY at DESC LIMIT 5", (*pids, day))]
            g["thumbs"] = [{"id": t["id"], "thumb_url": self.thumb_url(t, False, base)} for t in self.db.q(
                f"SELECT i.id, i.has_thumb, i.has_strip, i.last_scan_id FROM items i JOIN projects p ON p.device_id=i.device_id AND "
                f"p.name=i.project WHERE p.id IN ({ph}) AND i.day=? AND i.has_thumb=1 AND {LIVE} AND i.baseline=0 "
                f"AND {dedup_sql('day')} ORDER BY i.made_at DESC LIMIT 4", (*pids, day))]
            out.append(g)
        out.sort(key=lambda g: -(g["commits"] * 2 + g["artefacts"] * 3 + min(g["files_touched"], 20)))
        return out

    def hourly(self, day: str) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}

        def put(who: str, ts: float) -> None:
            out.setdefault(who, [0] * 24)[self.hour_of(ts)] += 1

        for r in self.db.q(f"SELECT made_at, made_by FROM items i WHERE i.day=? AND {LIVE} AND i.baseline=0 AND {dedup_sql('day')}", (day,)):
            put(r["made_by"], r["made_at"])
        for r in self.db.q("SELECT at, author_kind FROM commits WHERE day=?", (day,)):
            put(r["author_kind"], r["at"])
        return out

    def day_facts(self, day: str, base: str = "") -> dict[str, Any]:
        """Everything the story (template or model) may say about a day. Nothing else is allowed in a story."""
        st = self.stats(day)
        projects = self._day_projects(day, base)
        notable = self.notable(day, 12, base)
        return {"day": day, "stats": st, "projects": projects, "notable": notable,
                "sessions": [{"agent": s["agent"], "project": s["project"], "title": s["title"]} for s in self.sessions(day=day, limit=30)],
                "entries": [{"title": e["title"], "by": e["by"]} for e in self.entries(day=day, limit=20)]}

    def day_detail(self, day: str, base: str = "") -> dict[str, Any]:
        day = self.resolve_day(day)
        st = self.stats(day)
        prev_day = self.shift(day, -1)
        window = [self.shift(day, -k) for k in range(1, 8)]
        many = self.stats_many(window)
        prev = many[prev_day]
        avg = {k: round(sum(many[w][k] for w in window) / 7, 2) for k in NUM_STATS}
        row = self.db.one("SELECT * FROM days WHERE day=?", (day,)) or {}
        projects = self._day_projects(day, base)
        if row.get("story"):
            headline, story, highlights = row["headline"], row["story"], jload(row["highlights"], [])
            model, generated = row.get("model"), row.get("generated_at")
        else:
            facts = {"day": day, "stats": st, "projects": projects, "notable": self.notable(day, 6, base),
                     "sessions": self.sessions(day=day, limit=30), "entries": self.entries(day=day, limit=10)}
            headline, story, highlights = template_story(facts)
            model, generated = "template", None
        arts = self.list_items(day=day, limit=300, base=base)
        d = datetime.strptime(day, "%Y-%m-%d")
        return {
            "day": day, "weekday": d.strftime("%A"), "is_today": day == self.today(), "headline": headline, "story": story,
            "highlights": highlights, "model": model, "generated_at": iso(generated), "stale": bool(row.get("stale", 1)) if row else True,
            "stats": st, "previous": {"day": prev_day, "stats": prev}, "average7": avg, "hourly": self.hourly(day),
            "projects": projects, "artefacts": arts["items"], "artefacts_total": arts["total"],
            "sessions": self.sessions(day=day, limit=100), "entries": self.entries(day=day),
        }

    def notable(self, day: str, limit: int, base: str) -> list[dict[str, Any]]:
        rows = self.db.q(
            f"SELECT i.*, d.name AS device_name, 0 AS copies FROM items i JOIN devices d ON d.id=i.device_id WHERE i.day=? AND {LIVE} "
            f"AND i.baseline=0 AND {dedup_sql('day')}", (day,))

        def rank(r: dict[str, Any]) -> tuple:
            k, s = r["kind"], r["subkind"]
            tier = 0 if k == "app" else 1 if k == "video" else 2 if (k == "image" and s in ("banner", "social", "poster")) else \
                3 if k == "document" else 4 if (k == "image" and s == "screenshot") else 5
            return (tier, -r["made_at"])

        out = []
        for r in sorted(rows, key=rank)[:limit]:
            it = self.item_out(r, base)
            meta = it["meta"]
            out.append({"id": it["id"], "name": it["name"], "kind": it["kind"], "subkind": it["subkind"], "project": it["project"],
                        "made_by": it["made_by"], "meta": meta, "thumb_url": it["thumb_url"], "caption": it["caption"],
                        "version": meta.get("version"), "duration": meta.get("duration"), "size": it["size"]})
        return out

    # ------------------------------------------------------------------ calendar

    def calendar(self, frm: str = "", to: str = "", kind: str = "", made_by: str = "") -> dict[str, Any]:
        frm, to = self.day_ends(frm, to)
        to_d = self.resolve_day(to or "today")
        frm_d = self.resolve_day(frm) if frm else self.shift(to_d, -364)
        if frm_d > to_d:
            raise Invalid("from is after to.")
        if (datetime.strptime(to_d, "%Y-%m-%d") - datetime.strptime(frm_d, "%Y-%m-%d")).days > 800:
            raise Invalid("Ask for at most about two years at a time.")
        where, args = ["i.day>=?", "i.day<=?", LIVE, "i.baseline=0", dedup_sql("day")], [frm_d, to_d]
        if kind:
            where.append("i.kind=?")
            args.append(kind)
        if made_by:
            where.append("i.made_by=?")
            args.append(made_by)
        days: dict[str, dict[str, Any]] = {}

        def slot(d: str) -> dict[str, Any]:
            return days.setdefault(d, {"day": d, "score": 0.0, "level": 0, "artefacts": 0, "commits": 0, "sessions": 0})

        for r in self.db.q(f"SELECT i.day, i.kind, i.subkind, COUNT(*) n FROM items i WHERE {' AND '.join(where)} "
                           "GROUP BY i.day, i.kind, i.subkind", args):
            s = slot(r["day"])
            s["artefacts"] += r["n"]
            s["score"] += r["n"] * weight(r["kind"], r["subkind"])
        if not kind:
            cw, ca = "day>=? AND day<=?", [frm_d, to_d]
            if made_by:
                cw += " AND author_kind=?"
                ca.append(made_by)
            for r in self.db.q(f"SELECT day, COUNT(*) n FROM commits WHERE {cw} GROUP BY day", ca):
                s = slot(r["day"])
                s["commits"] += r["n"]
                s["score"] += r["n"]
            sw, sa = "day>=? AND day<=?", [frm_d, to_d]
            if made_by:
                sw += " AND agent=?"
                sa.append(made_by)
            for r in self.db.q(f"SELECT day, COUNT(*) n FROM sessions WHERE {sw} GROUP BY day", sa):
                s = slot(r["day"])
                s["sessions"] += r["n"]
                s["score"] += 2 * r["n"]
        scores = sorted(s["score"] for s in days.values() if s["score"] > 0)
        for s in days.values():
            s["score"] = round(s["score"], 1)
            if s["score"] > 0 and scores:
                rank = sum(1 for x in scores if x <= s["score"]) / len(scores)
                s["level"] = max(1, min(5, int(-(-rank * 5 // 1))))
        # weekly bars: artefacts by kind, 12 Mondays ending at `to`
        end = datetime.strptime(to_d, "%Y-%m-%d")
        last_monday = end - timedelta(days=end.weekday())
        starts = [(last_monday - timedelta(weeks=k)).strftime("%Y-%m-%d") for k in range(11, -1, -1)]
        wk = {s: {"start": s, "total": 0, "by_kind": {}} for s in starts}
        ww, wa = ["i.day>=?", "i.day<=?", LIVE, "i.baseline=0", dedup_sql("day")], [starts[0], to_d]
        if kind:
            ww.append("i.kind=?")
            wa.append(kind)
        if made_by:
            ww.append("i.made_by=?")
            wa.append(made_by)
        for r in self.db.q(f"SELECT i.day, i.kind, COUNT(*) n FROM items i WHERE {' AND '.join(ww)} GROUP BY i.day, i.kind", wa):
            d = datetime.strptime(r["day"], "%Y-%m-%d")
            key = (d - timedelta(days=d.weekday())).strftime("%Y-%m-%d")
            if key in wk:
                wk[key]["total"] += r["n"]
                wk[key]["by_kind"][r["kind"]] = wk[key]["by_kind"].get(r["kind"], 0) + r["n"]
        active = [d for d, s in days.items() if s["score"] > 0]
        return {"from": frm_d, "to": to_d, "days": [days[d] for d in sorted(active)], "streak": self.streak(),
                "weeks": [wk[s] for s in starts],
                "totals": {"artefacts": sum(s["artefacts"] for s in days.values()), "commits": sum(s["commits"] for s in days.values()),
                           "sessions": sum(s["sessions"] for s in days.values()), "active_days": len(active)}}

    def streak(self) -> dict[str, Any]:
        rows = self.db.q(f"SELECT day FROM items i WHERE {LIVE} AND i.baseline=0 UNION SELECT day FROM commits "
                         "UNION SELECT day FROM sessions ORDER BY day")
        have = [r["day"] for r in rows]
        s = set(have)
        best = run = 0
        prev = None
        for d in have:
            run = run + 1 if prev and self.shift(prev, 1) == d else 1
            best = max(best, run)
            prev = d
        t = self.today()
        cur, d = 0, t if t in s else self.shift(t, -1)
        while d in s:
            cur += 1
            d = self.shift(d, -1)
        return {"current": cur, "best": best, "last_active_day": have[-1] if have else None}

    # ------------------------------------------------------------------ changes

    def changes(self, scan: str = "last", device: Any = None, base: str = "") -> dict[str, Any]:
        scans: list[dict[str, Any]] = []
        if scan in ("", "last"):
            devs = [self._device_id(device)] if device not in (None, "") else [d["id"] for d in self.db.q("SELECT id FROM devices ORDER BY id")]
            for did in devs:
                s = self.db.one("SELECT * FROM scans WHERE device_id=? AND status='done' ORDER BY id DESC LIMIT 1", (did,))
                if s:
                    scans.append(s)
        else:
            try:
                s = self.db.one("SELECT * FROM scans WHERE id=?", (int(scan),))
            except ValueError:
                raise Invalid("scan must be last or a scan id.") from None
            if not s:
                raise NotFound("No such scan.")
            scans.append(s)

        def totals(sid: int | None) -> dict[str, int]:
            t = {"added": 0, "changed": 0, "removed": 0}
            if sid:
                for r in self.db.q("SELECT type, COUNT(*) n FROM changes WHERE scan_id=? GROUP BY type", (sid,)):
                    t[r["type"]] = r["n"]
            return t

        out, tot, ptot = [], {"added": 0, "changed": 0, "removed": 0}, {"added": 0, "changed": 0, "removed": 0}
        for s in scans:
            prev = self.db.one("SELECT id FROM scans WHERE device_id=? AND id<? AND status='done' ORDER BY id DESC LIMIT 1",
                               (s["device_id"], s["id"]))
            t, pt = totals(s["id"]), totals(prev["id"] if prev else None)
            rows = self.db.q(
                "SELECT c.type AS ctype, i.*, d.name AS device_name, 0 AS copies FROM changes c JOIN items i ON i.id=c.item_id "
                "JOIN devices d ON d.id=i.device_id WHERE c.scan_id=? ORDER BY i.made_at DESC LIMIT 200", (s["id"],))
            projects: dict[str, dict[str, Any]] = {}
            for r in rows:
                p = projects.setdefault(r["project"], {"project": r["project"], "added": [], "changed": [], "removed": []})
                p[r["ctype"]].append(self.item_out(r, base))
            dev = self.db.one("SELECT name FROM devices WHERE id=?", (s["device_id"],))
            out.append({"device_id": s["device_id"], "device": dev["name"] if dev else "", "scan": self.scan_out(s),
                        "totals": t, "previous_totals": pt,
                        "projects": sorted(projects.values(), key=lambda p: -(len(p["added"]) + len(p["changed"]) + len(p["removed"])))})
            for k in tot:
                tot[k] += t[k]
                ptot[k] += pt[k]
        return {"totals": tot, "previous_totals": ptot, "devices": out}

    # ------------------------------------------------------------------ projects

    def _project_rows(self) -> dict[str, list[dict[str, Any]]]:
        g: dict[str, list[dict[str, Any]]] = {}
        for r in self.db.q("SELECT p.*, d.name AS device_name FROM projects p JOIN devices d ON d.id=p.device_id ORDER BY p.id"):
            g.setdefault(r["name"].lower(), []).append(r)
        return g

    def _project_out(self, rows: list[dict[str, Any]], tot: dict[str, Any], spark: list[int]) -> dict[str, Any]:
        first = rows[0]
        git = [r for r in rows if r["is_git"]]
        unc = next((jload(r["uncommitted"]) for r in rows if r["uncommitted"]), None)
        last = max((r["last_active"] or 0 for r in rows), default=0)
        return {"id": first["id"], "name": first["name"], "devices": sorted({r["device_name"] for r in rows}),
                "device_ids": [r["device_id"] for r in rows], "is_git": bool(git), "branch": git[0]["branch"] if git else None,
                "paths": [r["path"] for r in rows if r["path"]], "first_seen": iso(min(r["first_seen"] for r in rows)),
                "last_active": iso(last) if last else None, "totals": tot, "sparkline": spark, "uncommitted": unc,
                "created_at": iso(min(r["first_seen"] for r in rows)), "updated_at": iso(last or min(r["first_seen"] for r in rows))}

    def _project_totals(self) -> dict[str, dict[str, Any]]:
        t: dict[str, dict[str, Any]] = {}

        def slot(n: str) -> dict[str, Any]:
            return t.setdefault(n.lower(), {"artefacts": 0, "commits": 0, "sessions": 0, "lines_added": 0, "lines_removed": 0,
                                            "files_touched": 0})

        for r in self.db.q(f"SELECT i.project, COUNT(*) n FROM items i WHERE i.project!='' AND {LIVE} AND {dedup_sql('all')} GROUP BY i.project"):
            slot(r["project"])["artefacts"] += r["n"]
        for r in self.db.q("SELECT p.name, SUM(pd.commits) c, SUM(pd.lines_added) a, SUM(pd.lines_removed) d, SUM(pd.files_touched) f "
                           "FROM project_days pd JOIN projects p ON p.id=pd.project_id GROUP BY p.name"):
            s = slot(r["name"])
            s["commits"], s["lines_added"], s["lines_removed"], s["files_touched"] = r["c"] or 0, r["a"] or 0, r["d"] or 0, r["f"] or 0
        for r in self.db.q("SELECT p.name, COUNT(*) n FROM sessions s JOIN projects p ON p.id=s.project_id GROUP BY p.name"):
            slot(r["name"])["sessions"] += r["n"]
        return t

    def _sparklines(self) -> dict[str, list[int]]:
        today = self.today()
        start = self.shift(today, -29)
        out: dict[str, list[int]] = {}
        for r in self.db.q("SELECT p.name, pd.day, SUM(pd.artefacts + pd.commits) n FROM project_days pd JOIN projects p ON p.id=pd.project_id "
                           "WHERE pd.day>=? GROUP BY p.name, pd.day", (start,)):
            arr = out.setdefault(r["name"].lower(), [0] * 30)
            idx = (datetime.strptime(r["day"], "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")).days
            if 0 <= idx < 30:
                arr[idx] += r["n"] or 0
        return out

    def projects(self, q: str = "", frm: str = "", to: str = "", by: str = "") -> list[dict[str, Any]]:
        """`created` is when a scan first saw the project, `updated` when something last happened in it."""
        conditions, _ = timewords.within(frm, to, by, self.tz)               # says so when a word can't be read
        a, b = timewords.span(frm, to, self.tz)
        groups, tot, spark = self._project_rows(), self._project_totals(), self._sparklines()
        out = []
        for key, rows in groups.items():
            if q and q.lower() not in key:
                continue
            if conditions:
                at = min(r["first_seen"] for r in rows)
                if by.strip().lower() == "updated":
                    at = max((r["last_active"] or 0 for r in rows), default=0) or at
                if (a is not None and at < a) or (b is not None and at >= b):
                    continue
            out.append(self._project_out(rows, tot.get(key) or {"artefacts": 0, "commits": 0, "sessions": 0, "lines_added": 0,
                                                              "lines_removed": 0, "files_touched": 0}, spark.get(key) or [0] * 30))
        out.sort(key=lambda p: p["last_active"] or "", reverse=True)
        return out

    def project_detail(self, ref: Any, days: int = 30, base: str = "") -> dict[str, Any]:
        groups = self._project_rows()
        rows = None
        if isinstance(ref, int) or str(ref).isdigit():
            for g in groups.values():
                if any(r["id"] == int(ref) for r in g):
                    rows = g
        else:
            rows = groups.get(str(ref).strip().lower())
        if not rows:
            raise NotFound("No such project.")
        key = rows[0]["name"].lower()
        pids = [r["id"] for r in rows]
        ph = ",".join("?" * len(pids))
        p = self._project_out(rows, self._project_totals().get(key) or {"artefacts": 0, "commits": 0, "sessions": 0, "lines_added": 0,
                                                                         "lines_removed": 0, "files_touched": 0},
                              self._sparklines().get(key) or [0] * 30)
        frm = self.shift(self.today(), -(max(1, min(3650, days)) - 1))
        dmap: dict[str, dict[str, Any]] = {}
        for r in self.db.q(f"SELECT * FROM project_days WHERE project_id IN ({ph}) AND day>=? ORDER BY day DESC", (*pids, frm)):
            d = dmap.setdefault(r["day"], {"day": r["day"], "summary": "", "commits": 0, "lines_added": 0, "lines_removed": 0,
                                           "files_touched": 0, "artefacts": 0})
            d["summary"] = d["summary"] or r["summary"]
            for k in ("commits", "lines_added", "lines_removed", "files_touched", "artefacts"):
                d[k] += r[k]
        pdays = [d for d in sorted(dmap.values(), key=lambda x: x["day"], reverse=True)
                 if d["commits"] or d["artefacts"] or d["files_touched"]]
        commits = [{"sha": c["sha"], "device_id": c["device_id"], "project": p["name"], "at": iso(c["at"]), "day": c["day"],
                    "subject": c["subject"], "body": c["body"], "author_kind": c["author_kind"], "files": c["files"],
                    "insertions": c["insertions"], "deletions": c["deletions"]}
                   for c in self.db.q(f"SELECT * FROM commits WHERE project_id IN ({ph}) ORDER BY at DESC LIMIT 60", pids)]
        arts = self.list_items(project=p["name"], limit=60, base=base)["items"]
        sess = [self.session_out(s) for s in self.db.q(
            f"{self._SESSION_SQL} WHERE s.project_id IN ({ph}) ORDER BY s.started_at DESC LIMIT 40", pids)]
        return {"project": p, "days": pdays, "commits": commits, "artefacts": arts, "sessions": sess}

    # ------------------------------------------------------------------ search, digest

    def search(self, q: str, base: str = "", frm: str = "", to: str = "", by: str = "") -> dict[str, Any]:
        """With a range: days in it, and the projects and files that `/projects` and `/items` give for it."""
        q = (q or "").strip()
        a, b = self.day_ends(frm, to)
        first, last = self.resolve_day(a) if a else "", self.resolve_day(b) if b else "9999"
        timewords.within(frm, to, by, self.tz)
        if not q:
            return {"days": [], "projects": [], "items": []}
        like = "%" + q.replace("%", r"\%").replace("_", r"\_") + "%"
        days = self.db.q("SELECT day, headline FROM days WHERE day>=? AND day<=? AND (headline LIKE ? ESCAPE '\\' OR story LIKE ? ESCAPE '\\' OR day LIKE ? ESCAPE '\\') "
                         "AND story!='' ORDER BY day DESC LIMIT 6", (first, last, like, like, like))
        if len(days) < 6:
            seen = {d["day"] for d in days}
            for r in self.db.q(
                f"SELECT DISTINCT day FROM (SELECT day FROM items i WHERE {LIVE} AND i.baseline=0 AND day LIKE ? ESCAPE '\\' "
                "UNION SELECT day FROM commits WHERE day LIKE ? ESCAPE '\\' "
                "UNION SELECT day FROM sessions WHERE day LIKE ? ESCAPE '\\' "
                "UNION SELECT day FROM entries WHERE deleted_at IS NULL AND (day LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\')) "
                "WHERE day>=? AND day<=? ORDER BY day DESC LIMIT 6",
                (like, like, like, like, like, first, last),
            ):
                if r["day"] not in seen and len(days) < 6:
                    hl = template_story(self.day_facts(r["day"], base))[0]
                    days.append({"day": r["day"], "headline": hl})
                    seen.add(r["day"])
        projects = [{"id": p["id"], "name": p["name"]} for p in self.projects(q, frm, to, by)[:6]]
        items = self.list_items(q=q, frm=frm, to=to, limit=8, base=base, by=by)["items"]
        return {"days": days, "projects": projects, "items": items}

    DIGEST_ABOUT = ("Daytrail's digest: what was made on each day on the owner's computers, written for content tools. "
                    "Stories are generated only from the facts in the same day.")
    DIGEST_FIELDS = {
        "days[].story": "short markdown story of the day", "days[].highlights": "one-line highlights",
        "days[].stats.by_kind": "artefact counts per kind (video, image, app, document, …)",
        "days[].stats.by_subkind": "artefact counts per kind.subkind (image.banner, app.apk, …)",
        "days[].stats.by_made_by": "artefact counts per maker (you, claude, codex, gemini, agy, opencode, unknown)",
        "days[].notable[]": "the artefacts worth posting about; thumb_url is an absolute, signed link that needs no login",
        "days[].notable[].version": "app version, when known", "days[].notable[].duration": "video length in seconds, when known",
    }

    def digest(self, frm: str = "", to: str = "", base: str = "") -> dict[str, Any]:
        frm, to = self.day_ends(frm, to)
        to_d = self.resolve_day(to or "today")
        frm_d = self.resolve_day(frm) if frm else self.shift(to_d, -6)
        n = (datetime.strptime(to_d, "%Y-%m-%d") - datetime.strptime(frm_d, "%Y-%m-%d")).days + 1
        if n < 1:
            raise Invalid("from is after to.")
        if n > 62:
            raise Invalid("Ask for at most 62 days at a time.")
        days = [self.shift(frm_d, k) for k in range(n)]
        stats = self.stats_many(days)
        rows = {r["day"]: r for r in self.db.q("SELECT * FROM days WHERE day>=? AND day<=?", (frm_d, to_d))}
        logged_days = {r["day"] for r in self.db.q(
            "SELECT DISTINCT day FROM entries WHERE day BETWEEN ? AND ? AND deleted_at IS NULL", (frm_d, to_d))}
        out = []
        for d in days:
            st = stats[d]
            if not (st["artefacts"] or st["commits"] or st["sessions"] or st["files_touched"] or d in logged_days):
                continue
            projects = self._day_projects(d, base)
            facts = {"day": d, "stats": st, "projects": projects, "notable": self.notable(d, 6, base),
                     "sessions": self.sessions(day=d, limit=30), "entries": self.entries(day=d, limit=10)}
            r = rows.get(d)
            if r and r["story"]:
                headline, story, hl, model = r["headline"], r["story"], jload(r["highlights"], []), r["model"]
            else:
                headline, story, hl = template_story(facts)
                model = "template"
            out.append({
                "day": d, "headline": headline, "story": story, "highlights": hl, "model": model,
                "stats": {k: st[k] for k in ("artefacts", "bytes", "by_kind", "by_subkind", "by_made_by", "commits", "lines_added",
                                             "lines_removed", "sessions", "projects")},
                "projects": [{"name": p["name"], "summary": p["summary"], "commits": p["commits"], "artefacts": p["artefacts"],
                              "lines_added": p["lines_added"], "lines_removed": p["lines_removed"]} for p in projects],
                "notable": self.notable(d, 20, base),
                "commits": [{"project": c["name"] or "", "subject": c["subject"], "author_kind": c["author_kind"]} for c in self.db.q(
                    "SELECT c.subject, c.author_kind, p.name FROM commits c LEFT JOIN projects p ON p.id=c.project_id WHERE c.day=? "
                    "ORDER BY c.at DESC LIMIT 40", (d,))],
                "sessions": [{"agent": s["agent"], "project": s["project"], "title": s["title"]} for s in self.sessions(day=d, limit=30)],
                "entries": [{"title": e["title"], "details": e["details"], "project": e["project"], "by": e["by"]}
                            for e in self.entries(day=d, limit=30)],
            })
        return {"schema": "daytrail.digest/1", "app": "daytrail", "version": self.version, "generated_at": iso(time.time()),
                "server": base, "tz": self.settings.tz, "from": frm_d, "to": to_d, "about": self.DIGEST_ABOUT,
                "fields": self.DIGEST_FIELDS, "days": out}

    @property
    def version(self) -> str:
        from . import __version__
        return __version__
