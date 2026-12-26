"""MCP server at /mcp (streamable HTTP, Bearer dtk_ API key, mcp<2): agents and tools read the trail.

Read keys get the reading tools; full keys also `request_scan` and `log_work`. Scanner keys are refused.
Every write is in the activity log under the key's name and can be undone from the web app.
"""

from __future__ import annotations

import asyncio
import contextvars
import inspect
import typing
import json
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import FastAPI
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import Field
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .db import Actor, Forbidden, TrailError
from .timewords import BadTime
from .trail import Trail

From = Annotated[str, Field(
    alias="from", description="a date, a date-time, or words such as today, yesterday, last 7 days, last 24 hours, last month")]
By = Annotated[str, Field(description="created or updated; leave it out to go by the day")]


def rename_from(fn):  # type: ignore[no-untyped-def]
    """MCP tools take `from`, a Python keyword: the schema says `from` (alias), the function gets `from_`."""
    async def wrapper(**kw):  # type: ignore[no-untyped-def]
        if "from" in kw:
            kw["from_"] = kw.pop("from")
        return await fn(**kw)

    wrapper.__signature__ = inspect.signature(fn, eval_str=True)  # type: ignore[attr-defined]
    wrapper.__annotations__ = {k: v for k, v in typing.get_type_hints(fn, include_extras=True).items()}
    wrapper.__name__, wrapper.__doc__ = fn.__name__, fn.__doc__
    return wrapper


INSTRUCTIONS = """Daytrail is the user's own record of what they made each day on their computers (a Mac and a Linux
server): apps (APK, DMG), videos, banners, screenshots, documents, git commits, and the coding-agent sessions
(Claude Code, Codex, Gemini, OpenCode) that made them. Days are local dates YYYY-MM-DD; `today` and `yesterday` work too.
To see what happened, call `changes` with a time range such as `yesterday` or `last 7 days`. It covers edits in Daytrail
itself (work log, captions, computers, settings); for what was made on the computers use `get_day` or `list_artifacts`.

- Start with `today` or `get_day` for the story, stats, projects and artefacts of a day, `calendar` for a range.
- `since_last_scan` shows what appeared or changed on each computer since its previous scan; `request_scan` asks
  the computers to scan right now, `scan_status` shows progress.
- `list_artifacts` / `get_artifact` search the files (kind video|image|app|document|audio|model|3d|archive|data;
  subkind such as screenshot, banner, apk, dmg); every artefact says who made it (made_by) and why (made_by_evidence).
- `digest(from, to)` is the compact feed for writing posts: per day a headline, story, stats, notable artefacts
  with absolute thumbnail links, commit subjects and sessions.
- When you finish meaningful work for the user, call `log_work` with a short title (what you did, in the past
  tense), optional details, the project and the paths you touched. It shows on that day.
- Only report what the tools return. Artefact paths belong to the computer named in `device`.
"""


@dataclass(frozen=True)
class Caller:
    user: dict[str, Any]
    token: dict[str, Any]
    base: str = ""

    @property
    def scope(self) -> str:
        return self.token["scope"] if self.token["kind"] == "key" else "full"

    @property
    def actor(self) -> Actor:
        return Actor(self.token["name"] or self.user.get("name") or self.user["email"], "mcp")


_caller: contextvars.ContextVar[Caller | None] = contextvars.ContextVar("daytrail_mcp", default=None)


class Tools:
    def __init__(self, app: FastAPI) -> None:
        self.app = app

    @property
    def trail(self) -> Trail:
        return self.app.state.trail

    def _full(self, c: Caller) -> Actor:
        if c.scope != "full":
            raise Forbidden("This API key is read-only.")
        return c.actor

    # ------------------------------------------------------------------ reading

    def get_day(self, c: Caller, day: str = "today") -> dict[str, Any]:
        d = self.trail.day_detail(day, c.base)
        d["artefacts"] = d["artefacts"][:40]
        return d

    def calendar(self, c: Caller, frm: str = "", to: str = "") -> dict[str, Any]:
        return self.trail.calendar(frm, to)

    def since_last_scan(self, c: Caller, device: str = "") -> dict[str, Any]:
        return self.trail.changes("last", device or None, c.base)

    def changes(self, c: Caller, frm: str = "", to: str = "", kinds: Any = None, actor: str = "", limit: int = 50,
                cursor: str = "") -> dict[str, Any]:
        return self.trail.changelog.list(frm, to, kinds, actor, limit, cursor)

    def list_artifacts(self, c: Caller, kind: str = "", subkind: str = "", day: str = "", frm: str = "", to: str = "",
                       project: str = "", made_by: str = "", q: str = "", limit: int = 30, by: str = "") -> dict[str, Any]:
        r = self.trail.list_items(kind, subkind, None, project or None, made_by, day, frm, to, q, limit=limit, base=c.base, by=by)
        return {"items": r["items"], "next_cursor": r["next_cursor"], "total": r["total"]}

    def get_artifact(self, c: Caller, id: int) -> dict[str, Any]:
        return {"item": self.trail.item_detail(id, c.base)}

    def list_projects(self, c: Caller, frm: str = "", to: str = "", by: str = "") -> dict[str, Any]:
        return {"projects": self.trail.projects("", frm, to, by)}

    def get_project(self, c: Caller, name: str, days: int = 30) -> dict[str, Any]:
        return self.trail.project_detail(name, days, c.base)

    def agent_sessions(self, c: Caller, day: str = "today", frm: str = "", to: str = "", by: str = "") -> dict[str, Any]:
        if (frm or to) and day == "today":                  # a range instead of the day that is meant when nothing is said
            day = ""
        return {"sessions": self.trail.sessions(day=day, frm=frm, to=to, by=by)}

    def scan_status(self, c: Caller) -> dict[str, Any]:
        return self.trail.scan_status()

    def digest(self, c: Caller, frm: str = "", to: str = "") -> dict[str, Any]:
        return self.trail.digest(frm, to, c.base)

    # ------------------------------------------------------------------ writing

    def request_scan(self, c: Caller, device: str = "") -> dict[str, Any]:
        a = self._full(c)
        ids = [self.trail.find_device(device)["id"]] if device else None
        return {"requested": self.trail.request_scan(a, ids)}

    def log_work(self, c: Caller, title: str, details: str = "", project: str = "", paths: list[str] | None = None,
                 agent: str = "") -> dict[str, Any]:
        a = self._full(c)
        return {"entry": self.trail.add_entry(a, title, details, None, project or None, paths, (agent or "").strip() or a.who)}


class McpAuth:
    def __init__(self, fastapi_app: FastAPI, scoped: dict[str, ASGIApp]) -> None:
        self.fastapi_app, self.scoped = fastapi_app, scoped

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        h = headers.get("authorization", "")
        got = self.fastapi_app.state.auth.check(h[7:].strip()) if h.lower().startswith("bearer ") else None
        if not got:
            await JSONResponse({"detail": "Send a dtk_ API key as a bearer token."}, status_code=401)(scope, receive, send)
            return
        tok = got[1]
        if tok["kind"] == "key" and tok["scope"] == "scanner":
            await JSONResponse({"detail": "A scanner key can't use MCP."}, status_code=403)(scope, receive, send)
            return
        pub = self.fastapi_app.state.settings.public_url
        host = headers.get("host", "")
        base = pub or (f"{scope.get('scheme', 'http')}://{host}" if host else "")
        caller = Caller(got[0], tok, base)
        target = self.scoped.get(caller.scope, self.scoped["read"])
        reset = _caller.set(caller)
        try:
            await target(dict(scope, path="/", raw_path=b"/", root_path=""), receive, send)
        finally:
            _caller.reset(reset)


def _build(tools: Tools, scope_name: str) -> FastMCP:
    mcp = FastMCP(name="Daytrail", instructions=INSTRUCTIONS, stateless_http=True, streamable_http_path="/",
                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    def caller() -> Caller:
        c = _caller.get()
        if c is None:
            raise ToolError("Not signed in.")
        return c

    async def call(fn, *a, **kw) -> str:  # type: ignore[no-untyped-def]
        try:
            res = await asyncio.to_thread(fn, caller(), *a, **kw)
            return json.dumps(res, ensure_ascii=False, default=str)
        except TrailError as e:
            raise ToolError(e.detail) from e
        except BadTime as e:
            raise ToolError(str(e)) from e

    @mcp.tool(description="Today's page: headline, story, stats vs yesterday, projects with summaries, artefacts, sessions, work log.")
    async def today() -> str:
        return await call(tools.get_day, "today")

    @mcp.tool(description="Any day (YYYY-MM-DD, today or yesterday): headline, story, stats, hourly activity, projects, artefacts, sessions, entries.")
    async def get_day(day: str) -> str:
        return await call(tools.get_day, day)

    @mcp.tool(description="Per-day activity scores (for a heatmap) between two days (default last 365), streaks and 12 weekly bars.")
    @rename_from
    async def calendar(from_: From = "", to: str = "") -> str:
        return await call(tools.calendar, from_, to)

    @mcp.tool(description="What was done in Daytrail itself, newest first: work-log entries, captions, hidden files, computers, "
                          "settings. from/to = a time range (`yesterday` alone is that whole day); kinds = e.g. entry, "
                          "entry.deleted, device; actor = me, agent, app or a name; pass next_cursor back as cursor. "
                          "What was made on the computers is in get_day, list_artifacts and since_last_scan.")
    @rename_from
    async def changes(from_: From = "", to: str = "", kinds: list[str] | str | None = None, actor: str = "", limit: int = 50,
                      cursor: str = "") -> str:
        return await call(tools.changes, from_, to, kinds, actor, limit, cursor)

    @mcp.tool(description="What was added, changed or removed since each computer's previous scan, grouped by project. device = name or id.")
    async def since_last_scan(device: str = "") -> str:
        return await call(tools.since_last_scan, device)

    @mcp.tool(description="Find artefacts (files): kind video|image|app|document|audio|model|3d|archive|data, subkind (screenshot, banner, "
                          "social, poster, icon, photo, apk, dmg, …), day or from/to, project, made_by "
                          "(you|claude|codex|gemini|agy|opencode|unknown), q (name/path/caption). by = created (first seen by a "
                          "scan) or updated instead of the day it was made.")
    @rename_from
    async def list_artifacts(kind: str = "", subkind: str = "", day: str = "", from_: From = "", to: str = "",
                             project: str = "", made_by: str = "", q: str = "", limit: int = 30, by: By = "") -> str:
        return await call(tools.list_artifacts, kind, subkind, day, from_, to, project, made_by, q, limit, by)

    @mcp.tool(description="One artefact in full: metadata, path and computer, who made it and the session that did, copies, first/last seen.")
    async def get_artifact(id: int) -> str:
        return await call(tools.get_artifact, id)

    @mcp.tool(description="All projects with last activity, totals, 30-day sparkline. from/to: first seen in that time, "
                          "with by=updated last active in it.")
    @rename_from
    async def list_projects(from_: From = "", to: str = "", by: By = "") -> str:
        return await call(tools.list_projects, from_, to, by)

    @mcp.tool(description="One project by name: its active days with summaries, recent commits, artefacts and agent sessions.")
    async def get_project(name: str, days: int = 30) -> str:
        return await call(tools.get_project, name, days)

    @mcp.tool(description="Coding-agent sessions (agent, project, title, prompts, files written) of a day, or of a time range.")
    @rename_from
    async def agent_sessions(day: str = "today", from_: From = "", to: str = "", by: By = "") -> str:
        return await call(tools.agent_sessions, day, from_, to, by)

    @mcp.tool(description="Whether each computer is online and scanning, and when it last scanned.")
    async def scan_status() -> str:
        return await call(tools.scan_status)

    @mcp.tool(description="Compact feed for writing posts: per day a headline, story, stats, notable artefacts with absolute "
                          "thumbnail links, commit subjects, sessions and work-log entries. Default: the last 7 days; max 62.")
    @rename_from
    async def digest(from_: From = "", to: str = "") -> str:
        return await call(tools.digest, from_, to)

    if scope_name == "full":
        @mcp.tool(description="Ask computers to scan now (device = name or id; empty = all). Poll scan_status to see progress.")
        async def request_scan(device: str = "") -> str:
            return await call(tools.request_scan, device)

        @mcp.tool(description="Write what you just did on the user's work log (shows on today's page). title = short, past tense; "
                              "details = markdown; project = folder name; paths = files you touched; agent = your name "
                              "(claude, codex, …). Undoable by the user.")
        async def log_work(title: str, details: str = "", project: str = "", paths: list[str] | None = None, agent: str = "") -> str:
            return await call(tools.log_work, title, details, project, paths, agent)

    return mcp


def create_mcp(app: FastAPI) -> tuple[dict[str, FastMCP], ASGIApp]:
    tools = Tools(app)
    servers = {s: _build(tools, s) for s in ("full", "read")}
    return servers, McpAuth(app, {s: m.streamable_http_app() for s, m in servers.items()})
