"""`changes` over MCP and with a time range: what people and agents changed in Daytrail itself, read from the activity
log in the words of docs/CHANGES.md. What was made on the computers is in the days, `list_artifacts` and
`since_last_scan`.
"""

from __future__ import annotations

import time
from typing import Any, Iterable

from . import timewords
from .db import DB, Actor, Invalid, jload

APP = "daytrail"
KEPT_DAYS = 30                                      # how long a removed computer stays known
CHUNK = 300
# action: (kind, summary). An empty one depends on the line: see `_summary`.
EVENTS = {
    "entry.add": ("entry.created", ""), "entry.update": ("entry.updated", ""),
    "entry.delete": ("entry.deleted", "Deleted from the work log"),
    "item.hide": ("item.updated", ""), "item.caption": ("item.updated", ""),
    "device.add": ("device.created", "Added a computer"), "device.update": ("device.updated", ""),
    "device.key": ("device.updated", "Made a new scanner key"),
    "device.delete": ("device.deleted", "Removed the computer and what was scanned from it"),
    "scan.request": ("scan.requested", "Asked to scan now"), "settings.update": ("settings.updated", ""),
}
REVERSED = {"entry.created": "entry.deleted", "entry.deleted": "entry.restored"}      # what undoing it does
TABLES = {"entries": "entry", "items": "item", "devices": "device"}
VIA = {"cli": "system", "daytrail": "system"}


def describe(r: dict[str, Any], undone: dict[str, Any] | None = None) -> dict[str, str]:
    """Kind, object, title and summary of a log line. `undone` is the line an `undo` took back."""
    action, detail = r["action"], jload(r["detail"], {}) or {}
    if action == "undo" and undone:
        was = describe(undone)
        kind = was["kind"].removeprefix(APP + ".")
        back = REVERSED.get(kind, kind.partition(".")[0] + ".updated")
        now = (jload(undone["undo"], {}) or {}).get("fields") or {}          # an undone rename has its old name again
        return {**was, "title": now.get("title") or now.get("name") or was["title"], "kind": f"{APP}.{back}",
                "summary": f"Undid: {was['summary']}"[:200]}
    kind, summary = EVENTS.get(action, (action, ""))
    undo = jload(r["undo"], {}) or {}
    return {"kind": f"{APP}.{kind}", "object": r["object"] or _object(detail, undo), "title": r["title"] or r["target"],
            "summary": " ".join((summary or _summary(action, detail, undo.get("fields") or {})).split())[:200]}


def _object(detail: dict[str, Any], undo: dict[str, Any]) -> str:
    if undo.get("table") in TABLES:
        return f"{TABLES[undo['table']]}:{undo['id']}"
    asked = detail.get("devices") or []
    device = detail.get("device") or (asked[0] if len(asked) == 1 else None)
    return f"device:{device}" if device else ""


def _summary(action: str, detail: dict[str, Any], before: dict[str, Any]) -> str:
    if action == "entry.add":
        return f"In the work log for {detail.get('day') or 'the day'}"
    if action == "item.hide":
        return "Hidden" if detail.get("hidden") else "Shown again"
    if action == "item.caption":
        return "Wrote a caption" if detail.get("caption") else "Took the caption away"
    if action == "settings.update":
        return "Changed the settings"
    was = before.get("title") or before.get("name")
    rest = [str(f).replace("_", " ") for f in before if f not in ("title", "name")]
    said = ([f"renamed, was {was}"] if was else []) + ([f"changed {', '.join(rest)}"] if rest else [])
    text = ", ".join(said)
    return text[:1].upper() + text[1:]


def fetch(kind: str, obj: str, day: str | None = None) -> dict[str, Any] | None:
    """Daytrail's own MCP tool that shows more about an object; none for what is gone."""
    what, _, i = obj.partition(":")
    if not i or kind.endswith(".deleted"):
        return None
    if what == "entry":
        return {"tool": "get_day", "arguments": {"day": day}} if day else None
    return {"item": {"tool": "get_artifact", "arguments": {"id": int(i)}}, "device": {"tool": "scan_status", "arguments": {}}}.get(what)


def actor(who: str, via: str) -> dict[str, str]:
    """Signed in is `me`, an API key an agent."""
    kind = {"api": "agent", "mcp": "agent", "daytrail": "app"}.get(via, "me")
    return {"type": kind, "name": who, "via": VIA.get(via, via)}


def wanted(kinds: str | Iterable[str] | None) -> list[str]:
    names = kinds.split(",") if isinstance(kinds, str) else kinds or []
    clean = [k.strip().lower().removeprefix(APP + ".") for k in names if k and k.strip()]
    return [f"{APP}.{k}" for k in clean if k != APP]


class Changes:
    def __init__(self, db: DB, tz: Any) -> None:
        self.db, self.tz = db, tz

    def list(self, start: str | None = None, end: str | None = None, kinds: str | Iterable[str] | None = None,
             who: str | None = None, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        where, args = timewords.within(start, end, tz=self.tz, created="t")
        if cursor and not str(cursor).isdigit():
            raise Invalid("That cursor isn't one of ours. Start from the first page.")
        where.append("NOT (action='device.delete' AND t<?)")
        args.append(time.time() - KEPT_DAYS * 86400)
        below = int(cursor) if cursor else 1 << 62
        limit, names, who = max(1, min(200, limit)), wanted(kinds), (who or "").strip().lower()
        found: list[dict[str, Any]] = []
        while len(found) <= limit:
            rows = self.db.q(f"SELECT * FROM activity WHERE {' AND '.join(where)} AND id<? ORDER BY id DESC LIMIT ?",
                             (*args, below, CHUNK))
            for r in rows:
                c = self.out(r)
                if names and not any(c["kind"] == k or c["kind"].startswith(k + ".") for k in names):
                    continue
                if who and who not in (c["actor"]["type"], c["actor"]["name"].lower()):
                    continue
                found.append(c)
            if len(rows) < CHUNK:
                break
            below = rows[-1]["id"]
        page = found[:limit]
        return {"changes": page, "next_cursor": str(page[-1]["id"]) if len(found) > limit else None}

    def undone_by(self, r: dict[str, Any]) -> dict[str, Any] | None:
        """The line that the undo in `r` took back."""
        if r["action"] != "undo":
            return None
        return self.db.one("SELECT * FROM activity WHERE id=?", ((jload(r["detail"], {}) or {}).get("activity"),))

    def out(self, r: dict[str, Any]) -> dict[str, Any]:
        return {"id": r["id"], "at": timewords.iso(r["t"], self.tz), **describe(r, self.undone_by(r)),
                "actor": actor(r["who"], r["via"]), "can_undo": bool(r["undo"]) and not r["undone_at"],
                "undone": bool(r["undone_at"])}
