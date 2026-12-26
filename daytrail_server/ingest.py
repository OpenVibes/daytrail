"""Scan ingest: what the scanners post becomes items, changes, projects, commits and sessions."""

from __future__ import annotations

import base64
import binascii
import time
from typing import Any

from . import timewords
from .db import Actor, Conflict, Forbidden, Invalid, NotFound, iso, jdump, jload

KINDS = ("video", "image", "app", "document", "audio", "model", "3d", "archive", "data")
MADE_BY = ("you", "claude", "codex", "gemini", "agy", "opencode", "unknown")
AUTHORS = ("you", "claude", "codex", "gemini", "agy", "opencode")
TRIGGERS = ("button", "schedule", "cli", "first")
COUNT_KEYS = ("seen", "added", "changed", "removed", "bytes_added", "commits", "sessions")
ONLINE_SECONDS = 90
SCAN_WAIT_SECONDS = 120
MAX_THUMB = 120_000


def _b64(v: Any) -> bytes | None:
    if not v or not isinstance(v, str):
        return None
    try:
        raw = base64.b64decode(v, validate=False)
    except (binascii.Error, ValueError):
        return None
    return raw if raw[:2] == b"\xff\xd8" and len(raw) <= MAX_THUMB else None


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


class IngestMixin:
    # ------------------------------------------------------------------ scans

    def scan_out(self, s: dict[str, Any] | None) -> dict[str, Any] | None:
        if not s:
            return None
        counts = {k: 0 for k in COUNT_KEYS} | {k: v for k, v in (jload(s["counts"], {}) or {}).items() if k in COUNT_KEYS}
        dev = self.db.one("SELECT name FROM devices WHERE id=?", (s["device_id"],))
        return {"id": s["id"], "device_id": s["device_id"], "device": dev["name"] if dev else "",
                "trigger": s["trigger"], "started_at": iso(s["started_at"]), "finished_at": iso(s["finished_at"]),
                "status": s["status"], "counts": counts, "error": s["error"], "baseline": bool(s["baseline"]),
                "created_at": iso(s["started_at"]), "updated_at": iso(s["finished_at"] or s["started_at"])}

    def scans(self, device: int | None = None, limit: int = 30, frm: str = "", to: str = "", by: str = "") -> list[dict[str, Any]]:
        where, args = timewords.within(frm, to, by, self.tz, "started_at", "COALESCE(finished_at, started_at)")
        rows = self.db.q(f"SELECT * FROM scans WHERE {' AND '.join(['(? IS NULL OR device_id=?)', *where])} ORDER BY id DESC LIMIT ?",
                         (device, device, *args, max(1, min(200, limit))))
        return [self.scan_out(r) for r in rows]  # type: ignore[misc]

    def scan(self, scan_id: int) -> dict[str, Any]:
        s = self.db.one("SELECT * FROM scans WHERE id=?", (scan_id,))
        if not s:
            raise NotFound("No such scan.")
        return self.scan_out(s)  # type: ignore[return-value]

    def scan_status(self) -> dict[str, Any]:
        devs = []
        for d in self.db.q("SELECT * FROM devices ORDER BY id"):
            run = self.db.one("SELECT * FROM scans WHERE device_id=? AND status='running' ORDER BY id DESC", (d["id"],))
            devs.append({"device_id": d["id"], "name": d["name"], "enabled": bool(d["enabled"]),
                         "online": bool(d["last_seen"] and time.time() - d["last_seen"] < ONLINE_SECONDS),
                         "scanning": bool(run), "scan": self.scan_out(run),
                         "last_scan": self.scan_out(self.db.one("SELECT * FROM scans WHERE id=?", (d["last_scan_id"],)))
                         if d["last_scan_id"] else None,
                         "scan_wait_until": iso(d["scan_wait_until"]) if run or d["scan_requested_at"] else None,
                         "scan_requested_at": iso(d["scan_requested_at"])})
        last = self.db.val("SELECT MAX(finished_at) FROM scans WHERE status='done'")
        return {"scanning": any(x["scanning"] for x in devs), "last_scan_at": iso(last), "devices": devs}

    def device_config(self, device_id: int) -> dict[str, Any]:
        d = self.device_row(device_id)
        return {"device_id": d["id"], "name": d["name"], "roots": jload(d["roots"], ["~/Desktop"]),
                "ignore": jload(d["ignore"], []), "read_agent_logs": bool(d["read_agent_logs"]),
                "backfill_days": d["backfill_days"], "auto_every_hours": d["auto_every_hours"],
                "enabled": bool(d["enabled"])}

    def poll_state(self, device_id: int, version: str | None = None) -> dict[str, Any]:
        """What a long-polling scanner is told right now. Also counts as 'seen'."""
        self.touch_device(device_id, version)
        d = self.device_row(device_id)
        now = time.time()
        last_start = self.db.val("SELECT MAX(started_at) FROM scans WHERE device_id=?", (device_id,))
        trigger = None
        if d["scan_requested_at"]:
            trigger = "button"
        elif d["enabled"]:
            if last_start is None:
                trigger = "first"
            elif d["auto_every_hours"] > 0 and now - last_start >= d["auto_every_hours"] * 3600:
                trigger = "schedule"
        return {"scan": trigger is not None, "trigger": trigger, "auto_every_hours": d["auto_every_hours"],
                "enabled": bool(d["enabled"]), "now": now}

    def start_scan(self, device_id: int, trigger: str, version: str | None = None) -> dict[str, Any]:
        self.touch_device(device_id, version)
        if trigger not in TRIGGERS:
            trigger = "cli"
        with self.db.tx():
            self.db.x("UPDATE scans SET status='failed', finished_at=?, error='superseded by a newer scan' "
                      "WHERE device_id=? AND status='running'", (time.time(), device_id))
            baseline = not self.db.val("SELECT 1 FROM scans WHERE device_id=? AND status='done'", (device_id,))
            sid = self.db.x("INSERT INTO scans(device_id,trigger,started_at,counts,baseline) VALUES(?,?,?,?,?)",
                            (device_id, "first" if baseline and trigger == "schedule" else trigger, time.time(),
                             jdump({k: 0 for k in COUNT_KEYS}), int(baseline))).lastrowid
            deadline = time.time() + SCAN_WAIT_SECONDS
            self.db.x("UPDATE devices SET scan_wait_until=CASE WHEN scan_requested_at IS NOT NULL "
                      "THEN COALESCE(scan_wait_until, ?) ELSE ? END, scan_requested_at=NULL WHERE id=?",
                      (deadline, deadline, device_id))
        d = self.device_row(device_id)
        self.bus.publish({"type": "scan.started", "scan_id": sid, "device_id": device_id, "device": d["name"],
                          "trigger": trigger, "scan_wait_until": iso(d["scan_wait_until"])})
        return {"scan_id": sid, "baseline": baseline, "config": self.device_config(device_id)}

    def _scan_for(self, device_id: int, scan_id: int) -> dict[str, Any]:
        s = self.db.one("SELECT * FROM scans WHERE id=? AND device_id=?", (scan_id, device_id))
        if not s:
            raise NotFound("No such scan for this computer.")
        return s

    # ------------------------------------------------------------------ batches

    def ingest_batch(self, device_id: int, scan_id: int, body: dict[str, Any]) -> dict[str, Any]:
        s = self._scan_for(device_id, scan_id)
        if s["status"] != "running":
            raise Conflict("That scan has already finished.")
        self.touch_device(device_id)
        raw = jload(s["counts"], {}) or {}
        counts = {k: int(raw.get(k, 0)) for k in COUNT_KEYS}
        days: set[str] = set(raw.get("_days", []))
        pd: set[tuple[int, str]] = set()
        tick = time.time()

        with self.db.tx():
            for p in body.get("projects") or []:
                self._upsert_project(device_id, p, pd, days)
            for it in body.get("items") or []:
                try:
                    self._upsert_item(device_id, scan_id, it, counts, days, pd, tick)
                except (KeyError, TypeError, ValueError) as e:
                    raise Invalid(f"Bad item {str(it.get('path', '?'))[:80]}: {e}") from None
            for path in body.get("removed") or []:
                self._remove_item(device_id, scan_id, str(path), counts, days, pd, tick)
            for c in body.get("commits") or []:
                self._upsert_commit(device_id, c, counts, days, pd)
            for ses in body.get("sessions") or []:
                self._upsert_session(device_id, ses, counts, days)
            for at in body.get("attributions") or []:
                self._attribute(device_id, at, days)
            for pid, day in pd:
                self._recompute_project_day(pid, day)
            if body.get("seen") is not None:
                counts["seen"] = max(counts["seen"], int(_num(body["seen"])))
            self.db.x("UPDATE scans SET counts=? WHERE id=?", (jdump(counts | {"_days": sorted(days)}), scan_id))
        self.bus.publish({"type": "scan.progress", "scan_id": scan_id, "device_id": device_id, "counts": counts})
        return {"ok": True, "counts": counts}

    def _project_id(self, device_id: int, name: str, path: str = "") -> int | None:
        name = (name or "").strip()
        if not name:
            return None
        r = self.db.one("SELECT id FROM projects WHERE device_id=? AND name=?", (device_id, name))
        if r:
            return r["id"]
        return self.db.x("INSERT INTO projects(device_id,name,path,first_seen) VALUES(?,?,?,?)",
                         (device_id, name[:120], path[:400], time.time())).lastrowid

    def _bump_active(self, pid: int | None, ts: float) -> None:
        if pid:
            self.db.x("UPDATE projects SET last_active=MAX(COALESCE(last_active,0), ?) WHERE id=?", (ts, pid))

    def _upsert_project(self, device_id: int, p: dict[str, Any], pd: set, days: set) -> None:
        name = str(p.get("name") or "").strip()
        if not name:
            return
        pid = self._project_id(device_id, name, str(p.get("path") or ""))
        unc = p.get("uncommitted")
        self.db.x("UPDATE projects SET path=?, is_git=?, branch=?, uncommitted=? WHERE id=?",
                  (str(p.get("path") or "")[:400], int(bool(p.get("is_git"))), (p.get("branch") or None) and str(p["branch"])[:120],
                   jdump({k: int(_num((unc or {}).get(k))) for k in ("files", "insertions", "deletions")}) if unc else None, pid))
        per_day: dict[str, int] = {}
        for t in (p.get("touched") or [])[:5000]:
            t = _num(t)
            if t > 0:
                per_day[self.day_of(t)] = per_day.get(self.day_of(t), 0) + 1
                self._bump_active(pid, t)
        for day, n in per_day.items():
            self.db.x("INSERT INTO project_days(project_id,day,files_touched) VALUES(?,?,?) "
                      "ON CONFLICT(project_id,day) DO UPDATE SET files_touched=files_touched+?, summary_stale=1",
                      (pid, day, n, n))
            pd.add((pid, day))  # type: ignore[arg-type]
            days.add(day)

    def _write_thumb(self, item_id: int, data: bytes | None, strip: bool) -> bool:
        if data is None:
            return False
        self.thumb_path(item_id, strip).write_bytes(data)
        return True

    def _upsert_item(self, device_id: int, scan_id: int, it: dict[str, Any], counts: dict, days: set, pd: set,
                     tick: float) -> None:
        path = str(it["path"])[:1000]
        kind = it["kind"]
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}")
        made_by = it.get("made_by") if it.get("made_by") in MADE_BY else "unknown"
        mtime, made_at = _num(it["mtime"]), _num(it.get("made_at") or it["mtime"])
        day = self.day_of(made_at)
        size = int(_num(it.get("size")))
        fp = str(it.get("fingerprint") or "")[:80]
        meta = jdump(it.get("meta") or {})
        thumb, strip = _b64(it.get("thumb")), _b64(it.get("strip"))
        baseline = int(bool(it.get("baseline")))
        project = str(it.get("project") or "")[:120]
        pid = self._project_id(device_id, project)
        row = self.db.one("SELECT * FROM items WHERE device_id=? AND path=?", (device_id, path))
        ev = str(it.get("made_by_evidence") or "")[:300]
        if row is None:
            iid = self.db.x(
                "INSERT INTO items(device_id,path,name,project,kind,subkind,size,mtime,made_at,day,fingerprint,meta,"
                "made_by,made_by_evidence,session_key,first_scan_id,last_scan_id,baseline,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (device_id, path, str(it.get("name") or path.rsplit("/", 1)[-1])[:300], project, kind,
                 str(it.get("subkind") or "")[:40], size, mtime, made_at, day, fp, meta, made_by, ev,
                 it.get("session_key"), scan_id, scan_id, baseline, tick)).lastrowid
            self._after_thumbs(iid, thumb, strip)
            if not baseline:
                self.db.x("INSERT INTO changes(scan_id,item_id,type,at) VALUES(?,?,?,?)", (scan_id, iid, "added", tick))
                counts["added"] += 1
                counts["bytes_added"] += size
                days.add(day)
            if pid and not baseline:
                pd.add((pid, day))
                self._bump_active(pid, made_at)
            return
        iid = row["id"]
        reappeared = row["removed_at"] is not None
        differs = reappeared or row["fingerprint"] != fp or row["size"] != size
        if not differs:
            self.db.x("UPDATE items SET last_scan_id=?, mtime=? WHERE id=?", (scan_id, mtime, iid))
            if thumb and not row["has_thumb"]:
                self._after_thumbs(iid, thumb, strip)
            return
        # changed (or came back): the artefact now belongs to the day it was last written
        if row["day"] != day:
            days.add(row["day"])
            if row["project"]:
                p_old = self._project_id(device_id, row["project"])
                pd.add((p_old, row["day"]))  # type: ignore[arg-type]
        self.db.x(
            "UPDATE items SET name=?, project=?, kind=?, subkind=?, size=?, mtime=?, made_at=?, day=?, fingerprint=?, meta=?, "
            "made_by=?, made_by_evidence=?, session_key=?, last_scan_id=?, removed_at=NULL, baseline=?, updated_at=? WHERE id=?",
            (str(it.get("name") or row["name"])[:300], project, kind, str(it.get("subkind") or "")[:40], size, mtime,
             made_at, day, fp, meta, made_by, ev, it.get("session_key"), scan_id, baseline, tick, iid))
        self._after_thumbs(iid, thumb, strip, replace=True)
        if not baseline:
            kind_change = "added" if reappeared else "changed"
            self.db.x("INSERT INTO changes(scan_id,item_id,type,at) VALUES(?,?,?,?)", (scan_id, iid, kind_change, tick))
            counts[kind_change] += 1
            if kind_change == "added":
                counts["bytes_added"] += size
            days.add(day)
            if pid:
                pd.add((pid, day))
                self._bump_active(pid, made_at)

    def _after_thumbs(self, iid: int, thumb: bytes | None, strip: bool | bytes | None, replace: bool = False) -> None:
        has_t = self._write_thumb(iid, thumb, False)
        has_s = self._write_thumb(iid, strip if isinstance(strip, bytes) else None, True)
        if replace:
            if not has_t:
                self.thumb_path(iid).unlink(missing_ok=True)
            if not has_s:
                self.thumb_path(iid, True).unlink(missing_ok=True)
            self.db.x("UPDATE items SET has_thumb=?, has_strip=?, caption=NULL WHERE id=?", (int(has_t), int(has_s), iid))
        elif has_t or has_s:
            self.db.x("UPDATE items SET has_thumb=?, has_strip=? WHERE id=?", (int(has_t), int(has_s), iid))

    def _remove_item(self, device_id: int, scan_id: int, path: str, counts: dict, days: set, pd: set, tick: float) -> None:
        row = self.db.one("SELECT * FROM items WHERE device_id=? AND path=? AND removed_at IS NULL", (device_id, path))
        if not row:
            return
        self.db.x("UPDATE items SET removed_at=?, last_scan_id=?, updated_at=? WHERE id=?", (tick, scan_id, tick, row["id"]))
        if not row["baseline"]:
            self.db.x("INSERT INTO changes(scan_id,item_id,type,at) VALUES(?,?,?,?)", (scan_id, row["id"], "removed", tick))
            counts["removed"] += 1
            days.add(row["day"])
            pid = self._project_id(device_id, row["project"]) if row["project"] else None
            if pid:
                pd.add((pid, row["day"]))

    def _upsert_commit(self, device_id: int, c: dict[str, Any], counts: dict, days: set, pd: set) -> None:
        sha = str(c.get("sha") or "")[:64]
        if not sha:
            return
        at = _num(c.get("at"), time.time())
        day = self.day_of(at)
        kind = c.get("author_kind") if c.get("author_kind") in AUTHORS else "you"
        pid = self._project_id(device_id, str(c.get("project") or ""))
        cur = self.db.x(
            "INSERT OR IGNORE INTO commits(device_id,project_id,sha,at,day,subject,body,author_kind,files,insertions,deletions) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (device_id, pid, sha, at, day, str(c.get("subject") or "")[:300], str(c.get("body") or "")[:2048], kind,
             int(_num(c.get("files"))), int(_num(c.get("insertions"))), int(_num(c.get("deletions")))))
        if cur.rowcount:
            counts["commits"] += 1
            days.add(day)
            if pid:
                pd.add((pid, day))
                self._bump_active(pid, at)

    def _upsert_session(self, device_id: int, s: dict[str, Any], counts: dict, days: set) -> None:
        agent = s.get("agent")
        key = str(s.get("session_key") or "")[:120]
        if agent not in AUTHORS or agent == "you" or not key:
            return
        started = _num(s.get("started_at"), time.time())
        ended = max(started, _num(s.get("ended_at"), started))
        day = self.day_of(started)
        pid = self._project_id(device_id, str(s.get("project") or ""))
        files = [str(p)[:500] for p in (s.get("files_written") or [])][:300]
        tokens = s.get("tokens")
        existed = self.db.val("SELECT 1 FROM sessions WHERE device_id=? AND agent=? AND session_key=?", (device_id, agent, key))
        self.db.x(
            "INSERT INTO sessions(device_id,agent,session_key,cwd,project_id,started_at,ended_at,day,title,prompts,files_written,tokens) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(device_id,agent,session_key) DO UPDATE SET cwd=excluded.cwd, "
            "project_id=excluded.project_id, started_at=excluded.started_at, ended_at=excluded.ended_at, day=excluded.day, "
            "title=excluded.title, prompts=excluded.prompts, files_written=excluded.files_written, tokens=excluded.tokens",
            (device_id, agent, key, str(s.get("cwd") or "")[:500], pid, started, ended, day,
             str(s.get("title") or "")[:200], int(_num(s.get("prompts"))), jdump(files),
             int(_num(tokens)) if tokens is not None else None))
        if not existed:
            counts["sessions"] += 1
        days.add(day)
        self._bump_active(pid, ended)

    def _attribute(self, device_id: int, a: dict[str, Any], days: set) -> None:
        path, by = str(a.get("path") or ""), a.get("made_by")
        if by not in MADE_BY:
            return
        row = self.db.one("SELECT id, day FROM items WHERE device_id=? AND path=?", (device_id, path))
        if row:
            self.db.x("UPDATE items SET made_by=?, made_by_evidence=? WHERE id=?",
                      (by, str(a.get("made_by_evidence") or "")[:300], row["id"]))
            days.add(row["day"])

    def _recompute_project_day(self, pid: int, day: str) -> None:
        cm = self.db.one("SELECT COUNT(*) n, COALESCE(SUM(insertions),0) a, COALESCE(SUM(deletions),0) d "
                         "FROM commits WHERE project_id=? AND day=?", (pid, day)) or {}
        p = self.db.one("SELECT name, device_id FROM projects WHERE id=?", (pid,))
        arts = self.db.val(
            "SELECT COUNT(*) FROM items i WHERE i.device_id=? AND i.project=? AND i.day=? AND i.removed_at IS NULL "
            "AND i.hidden=0 AND i.baseline=0", (p["device_id"], p["name"], day), 0) if p else 0
        self.db.x("INSERT INTO project_days(project_id,day,commits,lines_added,lines_removed,artefacts,summary_stale) "
                  "VALUES(?,?,?,?,?,?,1) ON CONFLICT(project_id,day) DO UPDATE SET commits=excluded.commits, "
                  "lines_added=excluded.lines_added, lines_removed=excluded.lines_removed, artefacts=excluded.artefacts, "
                  "summary_stale=1", (pid, day, cm.get("n", 0), cm.get("a", 0), cm.get("d", 0), arts))

    # ------------------------------------------------------------------ finish

    def finish_scan(self, device_id: int, scan_id: int, status: str = "done", error: str | None = None,
                    seen: int | None = None) -> dict[str, Any]:
        s = self._scan_for(device_id, scan_id)
        raw = jload(s["counts"], {}) or {}
        counts = {k: int(raw.get(k, 0)) for k in COUNT_KEYS}
        if seen is not None:
            counts["seen"] = int(seen)
        days = [d for d in raw.get("_days", [])]
        status = "failed" if status == "failed" else "done"
        now = time.time()
        with self.db.tx():
            self.db.x("UPDATE scans SET status=?, finished_at=?, counts=?, error=? WHERE id=?",
                      (status, now, jdump(counts), (error or None) and str(error)[:500], scan_id))
            self.touch_device(device_id)
            if status == "done":
                self.db.x("UPDATE devices SET last_scan_id=? WHERE id=?", (scan_id, device_id))
        for day in days:
            self.mark_stale(day)
        d = self.device_row(device_id)
        self.bus.publish({"type": "scan.finished", "scan_id": scan_id, "device_id": device_id, "device": d["name"],
                          "status": status, "counts": counts})
        for day in days:
            self.bus.publish({"type": "day.updated", "day": day})
        return self.scan(scan_id)
