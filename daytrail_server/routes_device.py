"""The device API: what a scanner (a `scanner` key bound to one computer) is allowed to do."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from .deps import need_scanner

router = APIRouter(prefix="/api/v1/device")


class StartIn(BaseModel):
    trigger: str = "cli"
    scanner_version: str | None = None


class BatchIn(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list, max_length=300)
    removed: list[str] = Field(default_factory=list, max_length=5000)
    projects: list[dict[str, Any]] = Field(default_factory=list, max_length=500)
    commits: list[dict[str, Any]] = Field(default_factory=list, max_length=1000)
    sessions: list[dict[str, Any]] = Field(default_factory=list, max_length=500)
    attributions: list[dict[str, Any]] = Field(default_factory=list, max_length=2000)
    seen: int | None = None


class FinishIn(BaseModel):
    status: str = "done"
    error: str | None = None
    seen: int | None = None


@router.get("/config")
def config(request: Request) -> dict[str, Any]:
    c = need_scanner(request)
    t = request.app.state.trail
    t.touch_device(c.device_id)
    return t.device_config(c.device_id)


@router.get("/poll")
async def poll(request: Request, wait: float = 25, v: str | None = None) -> dict[str, Any]:
    c = need_scanner(request)
    t, bus = request.app.state.trail, request.app.state.bus
    deadline = time.time() + max(0.0, min(55.0, wait))
    while True:
        version = bus.version
        state = await asyncio.to_thread(t.poll_state, c.device_id, v)
        if state["scan"] or time.time() >= deadline or await request.is_disconnected():
            return state
        await bus.wait(version, min(5.0, max(0.1, deadline - time.time())))


@router.post("/scans")
def start(body: StartIn, request: Request) -> dict[str, Any]:
    c = need_scanner(request)
    return request.app.state.trail.start_scan(c.device_id, body.trigger, body.scanner_version)


@router.post("/scans/{sid}/batch")
def batch(sid: int, body: BatchIn, request: Request) -> dict[str, Any]:
    c = need_scanner(request)
    return request.app.state.trail.ingest_batch(c.device_id, sid, body.model_dump())


@router.post("/scans/{sid}/finish")
def finish(sid: int, body: FinishIn, request: Request) -> dict[str, Any]:
    c = need_scanner(request)
    return {"ok": True, "scan": request.app.state.trail.finish_scan(c.device_id, sid, body.status, body.error, body.seen)}
