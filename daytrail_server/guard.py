"""Turns bad write requests away before their bodies are read: sign-in, the CSRF header for cookie
writes (`X-Daytrail: 1`), read-only keys, scanner keys outside /device/*, and body size caps."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .deps import CSRF_HEADER, COOKIE, DEVICE_PREFIX

MB = 1 << 20
OPEN = ("/api/v1/auth/login", "/api/v1/auth/register")
WRITES = ("POST", "PUT", "PATCH", "DELETE")


class Guard:
    def __init__(self, app: ASGIApp, fastapi_app) -> None:  # type: ignore[no-untyped-def]
        self.app, self.fastapi_app = app, fastapi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in WRITES and scope["path"].startswith("/api/v1/"):
            no = self.refuse(Request(scope))
            if no:
                await no(scope, receive, send)
                return
        await self.app(scope, receive, send)

    @staticmethod
    def cap(path: str) -> int:
        if path.startswith(DEVICE_PREFIX) and path.endswith("/batch"):
            return 48 * MB
        return 2 * MB

    def refuse(self, r: Request) -> JSONResponse | None:
        def say(status: int, detail: str) -> JSONResponse:
            return JSONResponse({"detail": detail}, status_code=status, headers={"Connection": "close"})

        path = r.url.path
        h = r.headers.get("authorization", "")
        bearer = h[7:].strip() if h.lower().startswith("bearer ") else None
        if path not in OPEN:
            got = self.fastapi_app.state.auth.check(bearer or r.cookies.get(COOKIE))
            if not got:
                return say(401, "Sign in first.")
            if bearer is None and r.headers.get(CSRF_HEADER) != "1":
                return say(403, "Missing the X-Daytrail: 1 header.")
            tok = got[1]
            scope = tok["scope"] if tok["kind"] == "key" else "full"
            if scope == "scanner" and not path.startswith(DEVICE_PREFIX):
                return say(403, "A scanner key can only be used by the scanner (/api/v1/device/*).")
            if scope != "scanner" and path.startswith(DEVICE_PREFIX):
                return say(403, "Use a scanner key (made by Add a computer) for the device API.")
            if scope == "read":
                return say(403, "This API key is read-only.")
        cap = self.cap(path)
        length = r.headers.get("content-length")
        if length is None and r.headers.get("transfer-encoding"):
            return say(411, "Send a Content-Length.")
        if length is not None and (not length.isdigit() or int(length) > cap):
            return say(413, f"That's larger than {max(1, cap // MB)} MB.")
        return None
