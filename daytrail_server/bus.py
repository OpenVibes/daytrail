"""Live events for browsers (Server-Sent Events) and for waiters (the asks page, agents waiting for a reply).

`publish` may be called from any thread. Each subscriber gets its own bounded queue; a slow browser drops
old events instead of holding up the shop.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Callable


class Bus:
    def __init__(self, after: Callable[[Callable[[], Any]], None] | None = None) -> None:
        self.after = after or (lambda fn: fn())     # DB.after: nobody hears of a change before it is saved
        self.loop: asyncio.AbstractEventLoop | None = None
        self.subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self._lock = threading.Lock()
        self.cond: asyncio.Condition | None = None
        self.version = 0

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.cond = asyncio.Condition()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=2000)
        with self._lock:
            self.subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self.subs.discard(q)

    def publish(self, event: dict[str, Any]) -> None:
        if self.loop is not None:
            self.after(lambda: self._send(event))

    def _send(self, event: dict[str, Any]) -> None:
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(event)
        else:
            loop.call_soon_threadsafe(self._deliver, event)

    def _deliver(self, event: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self.subs)
        for q in subs:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(event)
        self.version += 1
        if self.cond is not None:
            asyncio.ensure_future(self._notify())

    async def _notify(self) -> None:
        assert self.cond is not None
        async with self.cond:
            self.cond.notify_all()

    async def wait(self, version: int, timeout: float) -> None:
        """Return when anything is published after `version`, or after `timeout` seconds."""
        if self.cond is None or self.version != version:
            return
        try:
            async with self.cond:
                await asyncio.wait_for(self.cond.wait(), timeout)
        except asyncio.TimeoutError:
            pass
