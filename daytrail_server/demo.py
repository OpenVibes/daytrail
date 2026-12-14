"""A throwaway Daytrail with made-up computers, projects and 45 days of history, for screenshots and layout checks.

Everything here is invented: project names, versions, commit messages, session titles. Thumbnails are drawn with
Pillow (a coloured frame with a title). It goes through the real ingest path, so the data behaves like scanned data.
Sign in with demo@example.com / demo-password-1. DAYTRAIL_DEMO_TICK (seconds, default 20, 0 = off) adds a small scan now
and then; the "Scan" button also works (it makes the computers "scan" a few new things).
"""

from __future__ import annotations

import asyncio
import base64
import io
import os
import random
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

EMAIL, PASSWORD = "demo@example.com", "demo-password-1"
DAYS = 45

PROJECTS = {
    "Mosswicket": {"color": "#D9896A", "device": "Studio Mac", "kind": "app", "agent": "claude",
                "commits": ["Add retry with backoff to the probe", "Fix crash when the host list is empty", "Dark theme for the status screen",
                            "Cache DNS answers for 30 seconds", "Bump Compose and fix the lint warnings", "Add a widget for the home screen"],
                "sessions": ["Add a home-screen widget showing the slowest host", "Fix the crash on empty host lists", "Write release notes for 1.4"]},
    "Velvetshoal": {"color": "#8FB3FF", "device": "Studio Mac", "kind": "video", "agent": "codex",
                 "commits": ["Script the 30 s launch cut", "Add captions export", "Tighten the intro by two seconds", "Render presets for 9:16 and 16:9"],
                 "sessions": ["Cut a 30 second launch film from the screen recordings", "Add burned-in captions to the render script"]},
    "Lanternly": {"color": "#7FD1C7", "device": "Studio Mac", "kind": "image", "agent": "gemini",
                  "commits": ["New hero section", "Pricing table copy", "Fix the mobile nav", "Open Graph image generator"],
                  "sessions": ["Design the launch banner set", "Generate Open Graph images for every page"]},
    "Inkthistle": {"color": "#B9A3E8", "device": "Studio Mac", "kind": "app", "agent": "claude",
                  "commits": ["Markdown preview in the sidebar", "Fix autosave race", "Add the update feed", "Export to PDF"],
                  "sessions": ["Add markdown preview", "Track down the autosave race condition"]},
    "Tidewatch": {"color": "#C9C27A", "device": "Home Server", "kind": "data", "agent": "opencode",
                  "commits": ["Ingest the harbour tide tables", "Add a /forecast endpoint", "Nightly export to parquet", "Handle missing stations"],
                  "sessions": ["Import tide tables and add a forecast endpoint", "Nightly parquet export"]},
    "Brightloom": {"color": "#E3C08D", "device": "Home Server", "kind": "document", "agent": "claude",
                   "commits": ["Draft the handbook chapter on onboarding", "Style the printable posters", "Add the pricing one-pager"],
                   "sessions": ["Draft the handbook and print posters", "Build the one-pager PDF"]},
}
AGENTS = ["you", "claude", "codex", "gemini", "agy", "opencode"]


def _font(size: int):  # type: ignore[no-untyped-def]
    from PIL import ImageFont

    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def draw(title: str, sub: str, color: str, w: int = 320, h: int = 200, seed: int = 0) -> bytes:
    """A flat coloured frame with a title: a stand-in for a real thumbnail."""
    from PIL import Image, ImageDraw

    rnd = random.Random(seed)
    im = Image.new("RGB", (w, h), "#1E1C19")
    d = ImageDraw.Draw(im)
    c = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
    d.rectangle((0, 0, w, h), fill=tuple(int(x * 0.32) for x in c))
    for _ in range(3):
        x, y = rnd.randint(0, w), rnd.randint(0, h)
        r = rnd.randint(h // 6, h // 2)
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(int(x_ * rnd.uniform(0.45, 0.7)) for x_ in c))
    d.rectangle((14, h - 14 - h // 4, w - 14, h - 14), fill="#0F0E0C")
    d.text((24, h - 8 - h // 4 - 4), title[:26], fill="#EDE8E0", font=_font(max(11, h // 12)))
    d.text((24, h - 16 - h // 12), sub[:34], fill="#9A938A", font=_font(max(9, h // 18)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=62)
    return buf.getvalue()


def strip(title: str, color: str, seed: int) -> bytes:
    from PIL import Image

    frames = [Image.open(io.BytesIO(draw(title, f"frame {i + 1}", color, 160, 90, seed + i))) for i in range(4)]
    out = Image.new("RGB", (640, 90))
    for i, f in enumerate(frames):
        out.paste(f, (i * 160, 0))
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=60)
    return buf.getvalue()


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


class Maker:
    """Builds the payloads a scanner would send, for one device."""

    def __init__(self, rnd: random.Random):
        self.rnd = rnd
        self.counter = 0
        self.versions = {"Mosswicket": [1, 3, 0], "Inkthistle": [2, 0, 0]}

    def version(self, name: str) -> str:
        v = self.versions[name]
        v[2] += 1
        if v[2] > 4:
            v[1], v[2] = v[1] + 1, 0
        return ".".join(map(str, v))

    def item(self, project: str, name: str, kind: str, subkind: str, ts: float, size: int, meta: dict, made_by: str,
             evidence: str, thumb: bytes | None = None, strip_: bytes | None = None, session: str | None = None) -> dict[str, Any]:
        self.counter += 1
        return {"path": f"~/Desktop/{project}/{name}", "name": name, "project": project, "kind": kind, "subkind": subkind,
                "size": size, "mtime": ts, "made_at": ts, "fingerprint": f"{size}-{self.counter:040d}", "meta": meta,
                "thumb": b64(thumb) if thumb else None, "strip": b64(strip_) if strip_ else None, "made_by": made_by,
                "made_by_evidence": evidence, "session_key": session, "baseline": False}

    def day_payload(self, project: str, spec: dict[str, Any], day_start: float, device: str) -> dict[str, Any]:
        rnd = self.rnd
        color = spec["color"]
        agent = spec["agent"] if rnd.random() < 0.7 else rnd.choice(["you", "claude", "codex"])
        sess_key = f"{agent[:2]}{rnd.randrange(16 ** 8):08x}-demo"

        def when() -> float:
            return day_start + rnd.choice([9, 10, 11, 13, 14, 15, 16, 17, 19, 21, 22, 23]) * 3600 + rnd.randrange(3000)

        out: dict[str, list] = {"items": [], "commits": [], "sessions": []}
        t0 = when()
        label = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini", "opencode": "OpenCode", "you": "You"}[agent]
        ev = f"{label} session {sess_key[:8]}… wrote this file" if agent != "you" else ""
        who = agent if agent != "you" else "you"
        kind = spec["kind"]
        n = 0
        if kind == "app" and rnd.random() < 0.55:
            v = self.version(project)
            if project == "Mosswicket":
                out["items"].append(self.item(project, f"mosswicket-{v}.apk", "app", "apk", t0, rnd.randint(9, 14) * 1_000_000,
                                              {"bundle_id": "com.example.mosswicket", "version": v, "version_code": int(v.replace(".", "")) },
                                              who, ev, session=sess_key if agent != "you" else None))
            else:
                out["items"].append(self.item(project, f"Inkthistle-{v}.dmg", "app", "dmg", t0, rnd.randint(40, 70) * 1_000_000,
                                              {"version": v}, who, ev, session=sess_key if agent != "you" else None))
            n += 1
        if kind == "video" or (kind == "app" and rnd.random() < 0.3):
            for i in range(rnd.randint(1, 2) if kind == "video" else 1):
                dur = rnd.choice([12.5, 30.0, 42.0, 58.5, 75.0])
                cut = rnd.choice(["launch-cut", "teaser", "walkthrough", "ad-9x16", "demo-reel"])
                title = f"{project} {cut}"
                nm = f"{cut}-v{rnd.randint(1, 9)}.mp4"
                out["items"].append(self.item(project, f"renders/{nm}".split("/")[-1], "video", "mp4", t0 + i * 600, rnd.randint(8, 90) * 1_000_000,
                                              {"width": 1920, "height": 1080, "duration": dur, "fps": 30, "codec": "h264"},
                                              who, ev, draw(title, f"{int(dur)} s · 1920×1080", color, seed=rnd.randrange(999)),
                                              strip(title, color, rnd.randrange(999)), sess_key if agent != "you" else None))
                n += 1
        if kind in ("image", "document") or rnd.random() < 0.25:
            for sub, (w, h), label_ in rnd.sample([("banner", (3000, 1000), "banner"), ("social", (1200, 630), "og-image"),
                                                   ("screenshot", (1920, 1080), "screenshot"), ("poster", (1200, 1800), "poster")],
                                                  k=rnd.randint(1, 3)):
                nm = f"{label_}-{rnd.randint(1, 99)}.png"
                out["items"].append(self.item(project, nm, "image", sub, t0 + rnd.randrange(3000), rnd.randint(80, 900) * 1000,
                                              {"width": w, "height": h}, who, ev, draw(f"{project} {sub}", f"{w}×{h}", color, int(320), int(320 * h / w) if h < w else 320, rnd.randrange(999)) if True else None,
                                              None, sess_key if agent != "you" else None))
                n += 1
        if kind in ("document", "data") or rnd.random() < 0.15:
            if kind == "data":
                out["items"].append(self.item(project, f"tides-{rnd.randint(1, 30)}.parquet", "data", "parquet", t0, rnd.randint(2, 40) * 1_000_000,
                                              {"ext": "parquet"}, who, ev, session=sess_key if agent != "you" else None))
            else:
                out["items"].append(self.item(project, f"{project.lower()}-handbook-{rnd.randint(1, 9)}.pdf", "document", "pdf", t0,
                                              rnd.randint(200, 900) * 1000, {"pages": rnd.randint(4, 40)}, who, ev,
                                              draw(f"{project} handbook", "PDF", color, 240, 320, rnd.randrange(999)), None,
                                              sess_key if agent != "you" else None))
            n += 1
        for _ in range(rnd.randint(1, 6) if rnd.random() < 0.8 else 0):
            ts = when()
            ck = rnd.choices(AGENTS, weights=[35, 38, 15, 5, 2, 5])[0]
            out["commits"].append({"project": project, "sha": f"{rnd.getrandbits(160):040x}", "at": ts,
                                   "subject": rnd.choice(spec["commits"]), "body": "", "author_kind": ck,
                                   "files": rnd.randint(1, 12), "insertions": rnd.randint(4, 260), "deletions": rnd.randint(0, 120)})
        if agent != "you" and rnd.random() < 0.8:
            start = t0 - rnd.randint(600, 3000)
            out["sessions"].append({"agent": agent, "session_key": sess_key, "cwd": f"~/Desktop/{project}", "project": project,
                                    "started_at": start, "ended_at": t0 + rnd.randint(300, 2400), "title": rnd.choice(spec["sessions"]),
                                    "prompts": rnd.randint(2, 18), "files_written": [i["path"] for i in out["items"]][:6],
                                    "tokens": rnd.randint(20, 400) * 1000})
        out["projects"] = [{"name": project, "path": f"~/Desktop/{project}", "is_git": True, "branch": "main",
                            "touched": [int(t0 + rnd.randrange(3000)) for _ in range(rnd.randint(2, 30))]}]
        return out


def _scan(trail: Any, device_id: int, payloads: list[dict[str, Any]], at: float, trigger: str = "schedule") -> None:
    start = trail.start_scan(device_id, trigger, "demo")
    sid = start["scan_id"]
    merged: dict[str, list] = {"items": [], "commits": [], "sessions": [], "projects": []}
    for p in payloads:
        for k in merged:
            merged[k] += p.get(k, [])
    trail.ingest_batch(device_id, sid, {**merged, "seen": 1200 + len(merged["items"])})
    trail.finish_scan(device_id, sid, "done", None, 1200 + len(merged["items"]))
    trail.db.x("UPDATE scans SET started_at=?, finished_at=? WHERE id=?", (at, at + 14, sid))
    trail.db.x("UPDATE changes SET at=? WHERE scan_id=?", (at + 5, sid))


def seed(app: Any) -> None:
    trail, auth, db = app.state.trail, app.state.auth, app.state.db
    user = auth.register(EMAIL, PASSWORD, "Demo")
    from .db import Actor

    actor = Actor("Demo", "web")
    rnd = random.Random(20261214)
    devs: dict[str, int] = {}
    for name, os_ in (("Studio Mac", "mac"), ("Home Server", "linux")):
        d, _raw = trail.create_device(actor, user["id"], auth, name, os_)
        devs[name] = d["id"]
    app.state.demo_devices = set(devs.values())
    maker = Maker(rnd)
    now = time.time()
    today0 = now - (now % 86400)
    for back in range(DAYS - 1, -1, -1):
        day_start = today0 - back * 86400
        weekend = time.gmtime(day_start).tm_wday >= 5
        by_dev: dict[str, list] = {n: [] for n in devs}
        names = list(PROJECTS)
        if weekend and rnd.random() < 0.55:
            continue
        for pn in rnd.sample(names, k=rnd.randint(1, 2) if weekend else rnd.randint(2, 4)):
            spec = PROJECTS[pn]
            by_dev[spec["device"]].append(maker.day_payload(pn, spec, day_start, spec["device"]))
        for dn, payloads in by_dev.items():
            if not payloads:
                continue
            at = min(day_start + 86300, now - 60) if back == 0 else day_start + 86000
            # a day's items are in the future of "now" on day 0: keep them in the past
            if back == 0:
                for p in payloads:
                    for it in p["items"]:
                        it["made_at"] = it["mtime"] = min(it["made_at"], now - rnd.randint(60, 7200))
                    for project in p["projects"]:
                        project["touched"] = [min(t, int(now)) for t in project["touched"]]
                    for c in p["commits"]:
                        c["at"] = min(c["at"], now - rnd.randint(60, 7200))
                    for s in p["sessions"]:
                        s["ended_at"] = min(s["ended_at"], now - 30)
                        s["started_at"] = min(s["started_at"], s["ended_at"] - 60)
            _scan(trail, devs[dn], payloads, at, "first" if back == DAYS - 1 else "schedule")
    # a few work-log entries
    for who, title, details, project, back in (
            ("claude", "Shipped Mosswicket 1.4 to the test track", "Release notes written, widget enabled behind a flag.", "Mosswicket", 1),
            ("you", "Chose the launch date for Velvetshoal", "Thursday. Teaser first, full film after.", "Velvetshoal", 2),
            ("codex", "Moved Tidewatch exports to parquet", "Nightly job now writes one file per station.", "Tidewatch", 0)):
        e = trail.add_entry(actor, title, details, trail.day_of(now - back * 86400), project, [], who)
        db.x("UPDATE entries SET at=? WHERE id=?", (now - back * 86400 - 3600, e["id"]))
    trail.db.x("UPDATE devices SET last_seen=?", (now,))
    trail.writer = app.state.writer
    app.state.writer.process_all()
    for did in devs.values():
        trail.touch_device(did, "demo")


async def tick(app: Any) -> None:  # type: ignore[no-untyped-def]
    """Keeps the demo alive: the computers look online, "Scan" works, and now and then something new lands."""
    trail = app.state.trail
    every = float(os.environ.get("DAYTRAIL_DEMO_TICK", "20"))
    rnd = random.Random(7)
    maker = Maker(random.Random(99))
    last_fake = time.time()
    while True:
        await asyncio.sleep(1)
        now = time.time()
        for d in trail.db.q("SELECT id, name, scan_requested_at FROM devices WHERE enabled=1"):
            if d["id"] not in app.state.demo_devices:
                continue
            if int(now) % 15 == 0 or d["scan_requested_at"]:
                await asyncio.to_thread(trail.touch_device, d["id"], "demo")
            wanted = bool(d["scan_requested_at"])
            if wanted or (every > 0 and now - last_fake >= every and rnd.random() < 0.5):
                if not wanted:
                    last_fake = now
                await asyncio.to_thread(_fake_scan, trail, maker, rnd, d, "button" if wanted else "schedule")


def _fake_scan(trail: Any, maker: Maker, rnd: random.Random, device: dict[str, Any], trigger: str) -> None:
    names = [p for p, s in PROJECTS.items() if s["device"] == device["name"]]
    if not names:
        return
    pn = rnd.choice(names)
    spec = PROJECTS[pn]
    p = maker.day_payload(pn, spec, time.time() - 3 * 3600, device["name"])
    now = time.time()
    for it in p["items"]:
        it["made_at"] = it["mtime"] = now - rnd.randint(30, 900)
    for project in p["projects"]:
        project["touched"] = [int(now) for _ in project["touched"]]
    for c in p["commits"]:
        c["at"] = now - rnd.randint(30, 900)
    for s in p["sessions"]:
        s["started_at"], s["ended_at"] = now - 1500, now - 20
    p["items"], p["commits"] = p["items"][:3], p["commits"][:3]
    for it in p["items"]:                      # fresh names, so a demo scan shows "added", not "changed"
        stem, dot, ext = it["name"].rpartition(".")
        it["name"] = f"{stem}-{int(now) % 100000}{dot}{ext}"
        it["path"] = it["path"].rsplit("/", 1)[0] + "/" + it["name"]
    start = trail.start_scan(device["id"], trigger, "demo")
    sid = start["scan_id"]
    trail.ingest_batch(device["id"], sid, {"projects": p["projects"], "seen": 540})
    time.sleep(0.35)
    trail.ingest_batch(device["id"], sid, {"items": p["items"], "commits": p["commits"], "sessions": p["sessions"], "seen": 1300})
    time.sleep(0.45)
    trail.finish_scan(device["id"], sid, "done", None, 1300)


def run_demo(host: str, port: int) -> int:
    import uvicorn

    from .app import create_app
    from .config import Settings

    tmp = Path(tempfile.mkdtemp(prefix="daytrail-demo-"))
    try:
        st = Settings(data=tmp, bind=host, port=port, demo=True, ai=os.environ.get("DAYTRAIL_AI", "off").lower() in ("1", "on", "true"),
                      tz=os.environ.get("DAYTRAIL_TZ", "UTC"))
        app = create_app(st)
        seed(app)
        print(f"Daytrail demo on http://{host}:{port}/app/  ({EMAIL} / {PASSWORD})", flush=True)
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0
