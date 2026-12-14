"""The trail: devices, entries, settings, the activity log with undo, thumbnail signing.

Scan ingest lives in ingest.py and the read side (days, calendar, items, digest) in views.py; `Trail` is
the one object the routes and MCP tools talk to.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .bus import Bus
from .config import Settings
from .db import (DB, Actor, Conflict, Invalid, NotFound, SYSTEM, TrailError, iso, jdump, jload)
from .ingest import IngestMixin, ONLINE_SECONDS, SCAN_WAIT_SECONDS
from .views import ViewsMixin

AGENTS = ("you", "claude", "codex", "gemini", "agy", "opencode")
OS_NAMES = ("mac", "linux", "other")
DEVICE_FIELDS = ("name", "os", "roots", "ignore", "read_agent_logs", "backfill_days", "auto_every_hours", "enabled")
THUMB_WINDOW = 7 * 86400


class Trail(IngestMixin, ViewsMixin):
    def __init__(self, db: DB, settings: Settings, bus: Bus):
        self.db, self.settings, self.bus = db, settings, bus
        self.data = settings.data
        self.thumbs = settings.data / "thumbs"
        self.thumbs.mkdir(parents=True, exist_ok=True)
        try:
            self.tz = ZoneInfo(settings.tz)
        except Exception:  # noqa: BLE001
            self.tz = ZoneInfo("UTC")
        secret = db.meta("secret")
        if not secret:
            secret = secrets.token_hex(32)
            db.set_meta("secret", secret)
        self._secret = secret.encode()
        self._online: set[int] = set()
        self.on_stale = lambda: None        # set by the day writer: wake up, there is work

    # ------------------------------------------------------------------ time

    def day_of(self, ts: float) -> str:
        return datetime.fromtimestamp(ts, self.tz).strftime("%Y-%m-%d")

    def today(self) -> str:
        return self.day_of(time.time())

    def resolve_day(self, day: str) -> str:
        d = (day or "").strip().lower()
        if d in ("", "today"):
            return self.today()
        if d == "yesterday":
            return self.shift(self.today(), -1)
        try:
            datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            raise Invalid("Days look like 2026-12-14 (or today / yesterday).") from None
        return d

    @staticmethod
    def shift(day: str, n: int) -> str:
        return (datetime.strptime(day, "%Y-%m-%d") + timedelta(days=n)).strftime("%Y-%m-%d")

    def hour_of(self, ts: float) -> int:
        return datetime.fromtimestamp(ts, self.tz).hour

    # ------------------------------------------------------------------ thumbnails

    def sign(self, item_id: int, exp: int) -> str:
        return hmac.new(self._secret, f"thumb:{item_id}:{exp}".encode(), hashlib.sha256).hexdigest()[:32]

    def sig_ok(self, item_id: int, exp: int, sig: str) -> bool:
        return exp > time.time() and hmac.compare_digest(self.sign(item_id, exp), sig or "")

    def thumb_url(self, item: dict[str, Any], strip: bool = False, base: str = "") -> str | None:
        if not item["has_strip" if strip else "has_thumb"]:
            return None
        exp = (int(time.time() // THUMB_WINDOW) + 2) * THUMB_WINDOW          # stable inside a week: cacheable
        v = item.get("last_scan_id") or 0
        return (f"{base}/api/v1/items/{item['id']}/{'strip' if strip else 'thumb'}"
                f"?v={v}&exp={exp}&sig={self.sign(item['id'], exp)}")

    def thumb_path(self, item_id: int, strip: bool = False) -> Path:
        return self.thumbs / f"{int(item_id)}{'.strip' if strip else ''}.jpg"

    # ------------------------------------------------------------------ settings

    def cfg(self) -> dict[str, Any]:
        s, o = self.settings, self.db.meta("settings", {}) or {}
        return {"ai_enabled": bool(o.get("ai_enabled", s.ai)), "model": o.get("model") or s.model,
                "vision_model": o.get("vision_model", s.vision_model) or ""}

    def set_cfg(self, a: Actor, ai_enabled: bool | None, model: str | None, vision_model: str | None) -> dict[str, Any]:
        o = dict(self.db.meta("settings", {}) or {})
        if ai_enabled is not None:
            o["ai_enabled"] = bool(ai_enabled)
        if model is not None:
            o["model"] = model.strip()[:80]
        if vision_model is not None:
            o["vision_model"] = vision_model.strip()[:80]
        self.db.set_meta("settings", o)
        self.log(a, "settings.update", "settings", {k: v for k, v in o.items()})
        self.db.x("UPDATE days SET stale=1 WHERE day=?", (self.today(),))
        self.on_stale()
        return self.cfg()

    # ------------------------------------------------------------------ activity log, undo

    def log(self, a: Actor, action: str, target: str, detail: dict[str, Any] | None = None,
            undo: dict[str, Any] | None = None) -> int:
        aid = self.db.x("INSERT INTO activity(t,who,via,action,target,detail,undo) VALUES(?,?,?,?,?,?,?)",
                        (time.time(), a.who[:80], a.via, action, target[:200], jdump(detail or {}),
                         jdump(undo) if undo else None)).lastrowid
        self.bus.publish({"type": "activity", "id": aid, "action": action})
        return aid

    def activity(self, limit: int = 60, before: int | None = None) -> list[dict[str, Any]]:
        rows = self.db.q("SELECT * FROM activity WHERE (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?",
                         (before, before, max(1, min(200, limit))))
        return [{"id": r["id"], "at": iso(r["t"]), "who": r["who"], "via": r["via"], "action": r["action"],
                 "target": r["target"], "detail": jload(r["detail"], {}),
                 "can_undo": bool(r["undo"]) and not r["undone_at"], "undone": bool(r["undone_at"])} for r in rows]

    _UNDO_FIELDS = {"entries": {"day", "title", "details", "project", "paths", "deleted_at"},
                    "devices": set(DEVICE_FIELDS),
                    "items": {"hidden", "caption"}}

    def undo(self, a: Actor, activity_id: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM activity WHERE id=?", (activity_id,))
        if not r:
            raise NotFound("No such change.")
        if r["undone_at"]:
            raise Conflict("That change was already undone.")
        u = jload(r["undo"])
        if not u:
            raise Invalid("That change can't be undone.")
        touched_days: list[str] = []
        with self.db.tx():
            if u["op"] == "set":
                table, fields = u["table"], u["fields"]
                if table not in self._UNDO_FIELDS or not set(fields) <= self._UNDO_FIELDS[table]:
                    raise Invalid("That change can't be undone.")
                cols = ", ".join(f"{k}=?" for k in fields)
                if table == "entries":
                    row = self.db.one("SELECT day FROM entries WHERE id=?", (u["id"],))
                    touched_days += [row["day"]] if row else []
                    if "day" in fields:
                        touched_days.append(fields["day"])
                if table == "items":
                    row = self.db.one("SELECT day FROM items WHERE id=?", (u["id"],))
                    touched_days += [row["day"]] if row else []
                self.db.x(f"UPDATE {table} SET {cols} WHERE id=?", (*fields.values(), u["id"]))
            else:
                raise Invalid("That change can't be undone.")
            self.db.x("UPDATE activity SET undone_at=? WHERE id=?", (time.time(), activity_id))
        self.log(a, "undo", r["target"], {"undid": r["action"], "activity": activity_id})
        for d in set(touched_days):
            self.mark_stale(d)
        self.bus.publish({"type": "changed"})
        return {"ok": True, "undid": r["action"], "target": r["target"]}

    # ------------------------------------------------------------------ devices

    def device_row(self, device_id: int) -> dict[str, Any]:
        d = self.db.one("SELECT * FROM devices WHERE id=?", (device_id,))
        if not d:
            raise NotFound("No such computer.")
        return d

    def find_device(self, ref: Any) -> dict[str, Any]:
        """By id or by name (case-insensitive)."""
        if isinstance(ref, int) or (isinstance(ref, str) and ref.strip().isdigit()):
            return self.device_row(int(ref))
        d = self.db.one("SELECT * FROM devices WHERE lower(name)=lower(?)", (str(ref).strip(),))
        if not d:
            raise NotFound(f"No computer called {ref}.")
        return d

    def device_out(self, d: dict[str, Any]) -> dict[str, Any]:
        last = self.scan_out(self.db.one("SELECT * FROM scans WHERE id=?", (d["last_scan_id"],))) if d["last_scan_id"] else None
        running = self.db.val("SELECT 1 FROM scans WHERE device_id=? AND status='running'", (d["id"],))
        key = self.db.one("SELECT prefix FROM tokens WHERE device_id=? AND scope='scanner' ORDER BY id DESC", (d["id"],))
        return {
            "id": d["id"], "name": d["name"], "os": d["os"], "roots": jload(d["roots"], ["~/Desktop"]),
            "ignore": jload(d["ignore"], []), "read_agent_logs": bool(d["read_agent_logs"]),
            "backfill_days": d["backfill_days"], "auto_every_hours": d["auto_every_hours"], "enabled": bool(d["enabled"]),
            "scanner_version": d["scanner_version"], "last_seen": iso(d["last_seen"]),
            "online": bool(d["last_seen"] and time.time() - d["last_seen"] < ONLINE_SECONDS),
            "last_scan_id": d["last_scan_id"], "last_scan": last, "scan_requested_at": iso(d["scan_requested_at"]),
            "scan_wait_until": iso(d["scan_wait_until"]) if running or d["scan_requested_at"] else None,
            "scanning": bool(running), "key_prefix": key["prefix"] if key else "",
            "items": self.db.val("SELECT COUNT(*) FROM items WHERE device_id=? AND removed_at IS NULL", (d["id"],), 0),
            "created_at": iso(d["created_at"]),
        }

    def devices(self) -> list[dict[str, Any]]:
        return [self.device_out(d) for d in self.db.q("SELECT * FROM devices ORDER BY id")]

    @staticmethod
    def _roots(v: Any) -> list[str]:
        roots = [str(x).strip() for x in (v or []) if str(x).strip()]
        if not roots:
            raise Invalid("A computer needs at least one folder to watch (for example ~/Desktop).")
        return roots[:20]

    def create_device(self, a: Actor, user_id: int, auth: Any, name: str, os_: str = "other",
                      roots: list[str] | None = None, auto_every_hours: float | None = None) -> tuple[dict[str, Any], str]:
        name = (name or "").strip()[:60]
        if not name:
            raise Invalid("Give the computer a name.")
        if os_ not in OS_NAMES:
            raise Invalid("os must be mac, linux or other.")
        if self.db.val("SELECT 1 FROM devices WHERE lower(name)=lower(?)", (name,)):
            raise Conflict("A computer with that name exists.")
        with self.db.tx():
            did = self.db.x("INSERT INTO devices(name,os,roots,auto_every_hours,created_at) VALUES(?,?,?,?,?)",
                            (name, os_, jdump(self._roots(roots or ["~/Desktop"])),
                             3 if auto_every_hours is None else max(0.0, float(auto_every_hours)), time.time())).lastrowid
            raw, _ = auth.issue(user_id, "key", f"Scanner: {name}", "scanner", did)
        self.log(a, "device.add", name, {"device": did})
        self.bus.publish({"type": "device.changed", "device_id": did})
        return self.device_out(self.device_row(did)), raw

    def update_device(self, a: Actor, device_id: int, **kw: Any) -> dict[str, Any]:
        d = self.device_row(device_id)
        new: dict[str, Any] = {}
        for k, v in kw.items():
            if v is None or k not in DEVICE_FIELDS:
                continue
            if k == "name":
                v = str(v).strip()[:60]
                if not v:
                    raise Invalid("Give the computer a name.")
                if self.db.val("SELECT 1 FROM devices WHERE lower(name)=lower(?) AND id<>?", (v, device_id)):
                    raise Conflict("A computer with that name exists.")
            elif k == "os":
                if v not in OS_NAMES:
                    raise Invalid("os must be mac, linux or other.")
            elif k == "roots":
                v = jdump(self._roots(v))
            elif k == "ignore":
                v = jdump([str(x).strip()[:200] for x in v if str(x).strip()][:100])
            elif k in ("read_agent_logs", "enabled"):
                v = 1 if v else 0
            elif k == "backfill_days":
                v = max(0, min(3650, int(v)))
            elif k == "auto_every_hours":
                v = max(0.0, min(24 * 30.0, float(v)))
            new[k] = v
        new = {k: v for k, v in new.items() if d[k] != v}
        if new:
            self.db.x(f"UPDATE devices SET {', '.join(k + '=?' for k in new)} WHERE id=?", (*new.values(), device_id))
            self.log(a, "device.update", d["name"], {k: jload(v, v) if k in ("roots", "ignore") else v for k, v in new.items()},
                     {"op": "set", "table": "devices", "id": device_id, "fields": {k: d[k] for k in new}})
            self.bus.publish({"type": "device.changed", "device_id": device_id})
        return self.device_out(self.device_row(device_id))

    def delete_device(self, a: Actor, device_id: int) -> None:
        d = self.device_row(device_id)
        for t in self.db.q("SELECT id FROM items WHERE device_id=?", (device_id,)):
            for strip in (False, True):
                self.thumb_path(t["id"], strip).unlink(missing_ok=True)
        days = [r["day"] for r in self.db.q("SELECT DISTINCT day FROM items WHERE device_id=?", (device_id,))]
        with self.db.tx():
            self.db.x("DELETE FROM devices WHERE id=?", (device_id,))
        for day in days:
            self.mark_stale(day)
        self._online.discard(device_id)
        self.log(a, "device.delete", d["name"], {})
        self.bus.publish({"type": "device.changed", "device_id": device_id})

    def rotate_key(self, a: Actor, user_id: int, auth: Any, device_id: int) -> str:
        d = self.device_row(device_id)
        with self.db.tx():
            self.db.x("DELETE FROM tokens WHERE device_id=? AND scope='scanner'", (device_id,))
            raw, _ = auth.issue(user_id, "key", f"Scanner: {d['name']}", "scanner", device_id)
        self.log(a, "device.key", d["name"], {})
        return raw

    def request_scan(self, a: Actor, ids: list[int] | None = None) -> list[int]:
        if ids:
            rows = [self.device_row(i) for i in ids]
        else:
            rows = self.db.q("SELECT * FROM devices WHERE enabled=1")
        got = []
        now = time.time()
        for d in rows:
            self.db.x("UPDATE devices SET scan_requested_at=?, scan_wait_until=CASE WHEN last_seen>? THEN ? END "
                      "WHERE id=?", (now, now - ONLINE_SECONDS, now + SCAN_WAIT_SECONDS, d["id"]))
            got.append(d["id"])
        if got:
            self.log(a, "scan.request", ", ".join(d["name"] for d in rows), {"devices": got})
            self.bus.publish({"type": "scan.requested", "device_ids": got})
        return got

    # ------------------------------------------------------------------ presence

    def touch_device(self, device_id: int, version: str | None = None) -> None:
        now = time.time()
        self.db.x("UPDATE devices SET last_seen=?, scanner_version=COALESCE(?, scanner_version) WHERE id=?",
                  (now, (version or None) and version[:40], device_id))
        if device_id not in self._online:
            self._online.add(device_id)
            d = self.db.one("SELECT name FROM devices WHERE id=?", (device_id,))
            self.bus.publish({"type": "device.online", "device_id": device_id, "device": d["name"] if d else ""})

    def check_presence(self) -> None:
        """Called every few seconds: devices not seen for 90 s go offline."""
        cutoff = time.time() - ONLINE_SECONDS
        for d in self.db.q("SELECT id, name, last_seen FROM devices"):
            if d["id"] in self._online and (d["last_seen"] or 0) < cutoff:
                self._online.discard(d["id"])
                self.bus.publish({"type": "device.offline", "device_id": d["id"], "device": d["name"]})

    # ------------------------------------------------------------------ entries (work log)

    def entry_out(self, e: dict[str, Any]) -> dict[str, Any]:
        return {"id": e["id"], "day": e["day"], "at": iso(e["at"]), "title": e["title"], "details": e["details"],
                "project": e["project"], "paths": jload(e["paths"], []), "by": e["by"]}

    def entries(self, day: str | None = None, frm: str | None = None, to: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        where, args = ["deleted_at IS NULL"], []
        if day:
            where.append("day=?")
            args.append(self.resolve_day(day))
        if frm:
            where.append("day>=?")
            args.append(self.resolve_day(frm))
        if to:
            where.append("day<=?")
            args.append(self.resolve_day(to))
        rows = self.db.q(f"SELECT * FROM entries WHERE {' AND '.join(where)} ORDER BY at DESC, id DESC LIMIT ?",
                         (*args, max(1, min(500, limit))))
        return [self.entry_out(r) for r in rows]

    def add_entry(self, a: Actor, title: str, details: str = "", day: str | None = None, project: str | None = None,
                  paths: list[str] | None = None, by: str | None = None) -> dict[str, Any]:
        title = (title or "").strip()
        if not title:
            raise Invalid("Write a title for the entry.")
        d = self.resolve_day(day or "today")
        by = ((by or "").strip() or ("you" if a.via == "web" else a.who))[:60]
        eid = self.db.x("INSERT INTO entries(day,at,title,details,project,paths,by) VALUES(?,?,?,?,?,?,?)",
                        (d, time.time(), title[:200], (details or "")[:8000], (project or "").strip()[:80] or None,
                         jdump([str(p)[:400] for p in (paths or [])][:50]), by)).lastrowid
        self.log(a, "entry.add", title[:80], {"day": d, "by": by},
                 {"op": "set", "table": "entries", "id": eid, "fields": {"deleted_at": time.time()}})
        self.mark_stale(d)
        self.bus.publish({"type": "entry.changed", "id": eid, "day": d})
        return self.entry_out(self.db.one("SELECT * FROM entries WHERE id=?", (eid,)))  # type: ignore[arg-type]

    def update_entry(self, a: Actor, eid: int, **kw: Any) -> dict[str, Any]:
        e = self.db.one("SELECT * FROM entries WHERE id=? AND deleted_at IS NULL", (eid,))
        if not e:
            raise NotFound("No such entry.")
        new: dict[str, Any] = {}
        for k in ("title", "details", "day", "project", "paths"):
            v = kw.get(k)
            if v is None:
                continue
            if k == "title":
                v = v.strip()[:200]
                if not v:
                    raise Invalid("Write a title for the entry.")
            elif k == "details":
                v = v[:8000]
            elif k == "day":
                v = self.resolve_day(v)
            elif k == "project":
                v = v.strip()[:80] or None
            elif k == "paths":
                v = jdump([str(p)[:400] for p in v][:50])
            if e[k] != v:
                new[k] = v
        if new:
            self.db.x(f"UPDATE entries SET {', '.join(k + '=?' for k in new)} WHERE id=?", (*new.values(), eid))
            self.log(a, "entry.update", e["title"][:80], {k: v for k, v in new.items() if k != "details"},
                     {"op": "set", "table": "entries", "id": eid, "fields": {k: e[k] for k in new}})
            for d in {e["day"], new.get("day", e["day"])}:
                self.mark_stale(d)
            self.bus.publish({"type": "entry.changed", "id": eid, "day": new.get("day", e["day"])})
        return self.entry_out(self.db.one("SELECT * FROM entries WHERE id=?", (eid,)))  # type: ignore[arg-type]

    def delete_entry(self, a: Actor, eid: int) -> None:
        e = self.db.one("SELECT * FROM entries WHERE id=? AND deleted_at IS NULL", (eid,))
        if not e:
            raise NotFound("No such entry.")
        self.db.x("UPDATE entries SET deleted_at=? WHERE id=?", (time.time(), eid))
        self.log(a, "entry.delete", e["title"][:80], {"day": e["day"]},
                 {"op": "set", "table": "entries", "id": eid, "fields": {"deleted_at": None}})
        self.mark_stale(e["day"])
        self.bus.publish({"type": "entry.changed", "id": eid, "day": e["day"]})

    # ------------------------------------------------------------------ days: staleness

    def mark_stale(self, day: str) -> None:
        self.db.x("INSERT INTO days(day, stale) VALUES(?,1) ON CONFLICT(day) DO UPDATE SET stale=1", (day,))
        self.db.x("UPDATE project_days SET summary_stale=1 WHERE day=?", (day,))
        self.on_stale()

    # ------------------------------------------------------------------ items: edits

    def update_item(self, a: Actor, item_id: int, hidden: bool | None = None, caption: str | None = None,
                    base: str = "") -> dict[str, Any]:
        it = self.db.one("SELECT * FROM items WHERE id=?", (item_id,))
        if not it:
            raise NotFound("No such artefact.")
        new: dict[str, Any] = {}
        if hidden is not None and int(hidden) != it["hidden"]:
            new["hidden"] = int(hidden)
        if caption is not None:
            c = caption.strip()[:300] or None
            if c != it["caption"]:
                new["caption"] = c
        if new:
            self.db.x(f"UPDATE items SET {', '.join(k + '=?' for k in new)} WHERE id=?", (*new.values(), item_id))
            action = "item.hide" if "hidden" in new else "item.caption"
            self.log(a, action, it["name"], {k: v for k, v in new.items()},
                     {"op": "set", "table": "items", "id": item_id, "fields": {k: it[k] for k in new}})
            self.mark_stale(it["day"])
            self.bus.publish({"type": "item.changed", "id": item_id})
        return self.item_detail(item_id, base)


__all__ = ["Trail", "AGENTS", "SYSTEM", "TrailError"]
