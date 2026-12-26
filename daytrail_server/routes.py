"""REST API under /api/v1 for the web app, phone apps, content tools and scripts."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from .db import Forbidden, NotFound
from .deps import current, need_full
from .trail import Trail

router = APIRouter(prefix="/api/v1")
From = Annotated[str, Query(alias="from")]


def trail(request: Request) -> Trail:
    return request.app.state.trail


def base_url(request: Request) -> str:
    """Absolute links in the digest: DAYTRAIL_PUBLIC_URL, else what the caller used to reach us."""
    pub = request.app.state.settings.public_url
    return pub or str(request.base_url).rstrip("/")


# ---------------------------------------------------------------------------- bodies

class ScanRequest(BaseModel):
    device_ids: list[int] | None = None


class DeviceIn(BaseModel):
    name: str
    os: str = "other"
    roots: list[str] | None = None
    auto_every_hours: float | None = None


class DevicePatch(BaseModel):
    name: str | None = None
    os: str | None = None
    roots: list[str] | None = None
    ignore: list[str] | None = None
    read_agent_logs: bool | None = None
    backfill_days: int | None = None
    auto_every_hours: float | None = None
    enabled: bool | None = None


class ItemPatch(BaseModel):
    hidden: bool | None = None
    caption: str | None = None


class EntryIn(BaseModel):
    title: str
    details: str = ""
    day: str | None = None
    project: str | None = None
    paths: list[str] = Field(default_factory=list)
    by: str | None = None


class EntryPatch(BaseModel):
    title: str | None = None
    details: str | None = None
    day: str | None = None
    project: str | None = None
    paths: list[str] | None = None


class SettingsPatch(BaseModel):
    ai_enabled: bool | None = None
    model: str | None = None
    vision_model: str | None = None


# ---------------------------------------------------------------------------- scans, computers

@router.post("/scans/request")
def scans_request(body: ScanRequest, request: Request) -> dict[str, Any]:
    c = need_full(request)
    t = trail(request)
    got = t.request_scan(c.actor, body.device_ids)
    return {"requested": got, "devices": [t.device_out(t.device_row(i)) for i in got]}


@router.get("/scans")
def scans(request: Request, device: int | None = None, limit: int = 30, start: From = "", to: str = "", by: str = "") -> dict[str, Any]:
    current(request)
    return {"scans": trail(request).scans(device, limit, start, to, by)}


@router.get("/scans/{sid}")
def scan(sid: int, request: Request) -> dict[str, Any]:
    current(request)
    return {"scan": trail(request).scan(sid)}


@router.get("/scan/status")
def scan_status(request: Request) -> dict[str, Any]:
    current(request)
    return trail(request).scan_status()


@router.get("/devices")
def devices(request: Request, start: From = "", to: str = "", by: str = "") -> dict[str, Any]:
    current(request)
    return {"devices": trail(request).devices(start, to, by)}


@router.post("/devices")
def add_device(body: DeviceIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    d, raw = trail(request).create_device(c.actor, c.uid, request.app.state.auth, body.name, body.os, body.roots,
                                          body.auto_every_hours)
    return {"device": d, "token": raw}


@router.patch("/devices/{did}")
def patch_device(did: int, body: DevicePatch, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"device": trail(request).update_device(c.actor, did, **body.model_dump())}


@router.post("/devices/{did}/scan")
def device_scan(did: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    t = trail(request)
    t.request_scan(c.actor, [did])
    return {"device": t.device_out(t.device_row(did))}


@router.post("/devices/{did}/key")
def device_key(did: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"token": trail(request).rotate_key(c.actor, c.uid, request.app.state.auth, did)}


@router.delete("/devices/{did}")
def delete_device(did: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    trail(request).delete_device(c.actor, did)
    return {"ok": True}


# ---------------------------------------------------------------------------- days, calendar, changes

@router.get("/days/{day}")
def day(day: str, request: Request) -> dict[str, Any]:
    current(request)
    return trail(request).day_detail(day)


@router.post("/days/{day}/regenerate")
def regenerate(day: str, request: Request) -> dict[str, Any]:
    need_full(request)
    t = trail(request)
    t.mark_stale(t.resolve_day(day))
    return {"ok": True}


@router.get("/calendar")
def calendar(request: Request, frm: str = "", to: str = "", kind: str = "", made_by: str = "") -> dict[str, Any]:
    current(request)
    q = request.query_params
    return trail(request).calendar(q.get("from", frm), q.get("to", to), kind, made_by)


RANGE = {"from", "to", "kinds", "actor", "limit", "cursor"}


@router.get("/changes")
def changes(request: Request, scan: str = "last", device: str = "", start: From = "", to: str = "", kinds: str = "",
            actor: str = "", limit: int = 50, cursor: str = "") -> dict[str, Any]:
    """Two answers. As it always was, what the last scan (or `scan`) found. With any of from, to, kinds, actor, limit or
    cursor, and without scan and device: what was done in Daytrail itself, see docs/CHANGES.md."""
    current(request)
    asked = set(request.query_params)
    if asked & RANGE and not asked & {"scan", "device"}:
        return trail(request).changelog.list(start, to, kinds, actor, limit, cursor)
    return trail(request).changes(scan, device or None)


# ---------------------------------------------------------------------------- items

@router.get("/items/facets")
def facets(request: Request) -> dict[str, Any]:
    current(request)
    return trail(request).facets()


@router.get("/items")
def items(request: Request, kind: str = "", subkind: str = "", device: str = "", project: str | None = None,
          made_by: str = "", day: str = "", q: str = "", removed: str = "hide", hidden: str = "hide",
          baseline: str = "all", limit: int = 60, cursor: str = "", start: From = "", to: str = "", by: str = "") -> dict[str, Any]:
    current(request)
    return trail(request).list_items(kind, subkind, device or None, project, made_by, day, start, to, q,
                                     removed, hidden, baseline, limit, cursor, by=by)


@router.get("/items/{iid}")
def item(iid: int, request: Request) -> dict[str, Any]:
    current(request)
    return {"item": trail(request).item_detail(iid)}


@router.patch("/items/{iid}")
def patch_item(iid: int, body: ItemPatch, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"item": trail(request).update_item(c.actor, iid, body.hidden, body.caption)}


def _thumb(iid: int, request: Request, strip: bool) -> FileResponse:
    t = trail(request)
    q = request.query_params
    signed = False
    try:
        signed = t.sig_ok(iid, int(q.get("exp", "0")), q.get("sig", ""))
    except ValueError:
        pass
    if not signed:
        current(request)
    path = t.thumb_path(iid, strip)
    if not path.is_file():
        raise HTTPException(404, "No picture for that artefact.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


@router.get("/items/{iid}/thumb")
def thumb(iid: int, request: Request) -> FileResponse:
    return _thumb(iid, request, False)


@router.get("/items/{iid}/strip")
def strip(iid: int, request: Request) -> FileResponse:
    return _thumb(iid, request, True)


# ---------------------------------------------------------------------------- projects, sessions, entries

@router.get("/projects")
def projects(request: Request, q: str = "", start: From = "", to: str = "", by: str = "") -> dict[str, Any]:
    current(request)
    return {"projects": trail(request).projects(q, start, to, by)}


@router.get("/projects/{pid}")
def project(pid: str, request: Request, days: int = 30) -> dict[str, Any]:
    current(request)
    return trail(request).project_detail(pid, days)


@router.get("/sessions")
def sessions(request: Request, day: str = "", agent: str = "", project: str = "", device: str = "",
             limit: int = 100, start: From = "", to: str = "", by: str = "") -> dict[str, Any]:
    current(request)
    return {"sessions": trail(request).sessions(day, start, to, agent, project, device or None, limit, by)}


@router.get("/agents/summary")
def agents_summary(request: Request, days: int = 30) -> dict[str, Any]:
    current(request)
    return trail(request).agents_summary(days)


@router.get("/entries")
def entries(request: Request, day: str = "", limit: int = 200, start: From = "", to: str = "", by: str = "") -> dict[str, Any]:
    current(request)
    return {"entries": trail(request).entries(day or None, start, to, limit, by)}


@router.post("/entries")
def add_entry(body: EntryIn, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"entry": trail(request).add_entry(c.actor, body.title, body.details, body.day, body.project, body.paths, body.by)}


@router.patch("/entries/{eid}")
def patch_entry(eid: int, body: EntryPatch, request: Request) -> dict[str, Any]:
    c = need_full(request)
    return {"entry": trail(request).update_entry(c.actor, eid, **body.model_dump())}


@router.delete("/entries/{eid}")
def delete_entry(eid: int, request: Request) -> dict[str, Any]:
    c = need_full(request)
    trail(request).delete_entry(c.actor, eid)
    return {"ok": True}


@router.get("/search")
def search(request: Request, q: str = "", start: From = "", to: str = "", by: str = "") -> dict[str, Any]:
    current(request)
    return trail(request).search(q, frm=start, to=to, by=by)


@router.get("/digest")
def digest(request: Request, frm: str = "", to: str = "") -> dict[str, Any]:
    current(request)
    p = request.query_params
    return trail(request).digest(p.get("from", frm), p.get("to", to), base_url(request))


# ---------------------------------------------------------------------------- settings, activity, live events

async def _settings_out(request: Request) -> dict[str, Any]:
    t = trail(request)
    s = request.app.state.settings
    cfg = t.cfg()
    ready = None
    vision_ready = None
    if cfg["ai_enabled"]:
        ready = await asyncio.to_thread(request.app.state.writer.ollama.ready, cfg["model"]) if cfg["model"] else False
        if cfg["vision_model"]:
            vision_ready = await asyncio.to_thread(request.app.state.writer.ollama.ready, cfg["vision_model"])
    from . import __version__
    return {**cfg, "ollama": s.ollama, "ollama_ready": ready, "vision_ready": vision_ready,
            "tz": s.tz, "public_url": s.public_url, "registration": s.registration, "version": __version__}


@router.get("/settings")
async def settings(request: Request) -> dict[str, Any]:
    current(request)
    return await _settings_out(request)


@router.patch("/settings")
async def patch_settings(body: SettingsPatch, request: Request) -> dict[str, Any]:
    c = need_full(request)
    trail(request).set_cfg(c.actor, body.ai_enabled, body.model, body.vision_model)
    return await _settings_out(request)


@router.get("/activity")
def activity(request: Request, limit: int = 60, before: int | None = None, start: From = "", to: str = "") -> dict[str, Any]:
    current(request)
    return {"activity": trail(request).activity(limit, before, start, to)}


@router.post("/activity/{aid}/undo")
def undo(aid: int, request: Request) -> dict[str, Any]:
    return trail(request).undo(need_full(request).actor, aid)


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    current(request)
    bus = request.app.state.bus
    q = bus.subscribe()

    async def gen():  # type: ignore[no-untyped-def]
        try:
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    e = await asyncio.wait_for(q.get(), 20)
                    yield f"data: {json.dumps(e)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


__all__ = ["router", "Forbidden", "NotFound"]
