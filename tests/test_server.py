from __future__ import annotations

import base64
import calendar as _cal
import io
import time
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from daytrail_server.app import create_app
from tests.conftest import EMAIL, PASSWORD, key_headers, settings
from tests.helpers import api_for


class _Bare:
    def __init__(self, c):
        self.c = c

    def __enter__(self):
        return self.c

    def __exit__(self, *a):
        return False


def bare(client):
    """Another caller on the same app (no second lifespan, no cookies)."""
    return _Bare(TestClient(client.app))


def post_scan(client, token, items=(), commits=(), sessions=(), projects=(), removed=(), trigger="cli"):
    h = {"Authorization": "Bearer " + token}
    s = client.post("/api/v1/device/scans", json={"trigger": trigger}, headers=h).json()
    r = client.post(f"/api/v1/device/scans/{s['scan_id']}/batch", headers=h, json={
        "items": list(items), "commits": list(commits), "sessions": list(sessions),
        "projects": list(projects), "removed": list(removed)})
    assert r.status_code == 200, r.text
    f = client.post(f"/api/v1/device/scans/{s['scan_id']}/finish", headers=h, json={"status": "done"})
    assert f.status_code == 200, f.text
    return f.json()["scan"]


def item(name, kind="image", sub="banner", at=None, project="Mosswicket", made_by="claude", size=5000, fp=None, meta=None):
    at = at or time.time()
    return {"path": f"~/Desktop/{project}/{name}", "name": name, "project": project, "kind": kind, "subkind": sub,
            "size": size, "mtime": at, "made_at": at, "fingerprint": fp or f"{size}-{name}", "meta": meta or {},
            "made_by": made_by, "made_by_evidence": "test"}


def day_ts(day, hour=12):
    y, m, d = map(int, day.split("-"))
    return _cal.timegm((y, m, d, hour, 0, 0))


# ------------------------------------------------------------------ auth

def test_owner_first_then_registration_closes(app):
    with TestClient(app) as c:
        assert c.get("/api/v1/auth/state").json()["needs_owner"] is True
        assert c.post("/api/v1/auth/register", json={"email": EMAIL, "password": "short"}).status_code == 400
        r = c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD})
        assert r.status_code == 200 and r.json()["token"].startswith("dts_") and r.json()["user"]["role"] == "owner"
        assert c.get("/api/v1/auth/state").json()["needs_owner"] is False
        r = c.post("/api/v1/auth/register", json={"email": "second@example.com", "password": PASSWORD})
        assert r.status_code == 403


def test_registration_open_env(tmp_path):
    with TestClient(create_app(settings(tmp_path, registration="open"))) as c:
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD})
        r = c.post("/api/v1/auth/register", json={"email": "m@example.com", "password": PASSWORD})
        assert r.status_code == 200 and r.json()["user"]["role"] == "member"


def test_csrf_header_needed_for_cookie_writes(client):
    del client.headers["X-Daytrail"]
    r = client.post("/api/v1/entries", json={"title": "x"})
    assert r.status_code == 403 and "X-Daytrail" in r.json()["detail"]
    client.headers["X-Daytrail"] = "1"
    assert client.post("/api/v1/entries", json={"title": "x"}).status_code == 200


def test_bearer_needs_no_csrf_and_login_throttle(client):
    h = key_headers(client)
    with bare(client) as other:
        assert other.post("/api/v1/entries", json={"title": "via key"}, headers=h).status_code == 200
        codes = [other.post("/api/v1/auth/login", json={"email": EMAIL, "password": "wrong-password"}).status_code
                 for _ in range(12)]
        assert codes[0] == 401 and 429 in codes
        assert other.post("/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}).status_code == 429


def test_unauthenticated_and_health(app):
    with TestClient(app) as c:
        assert c.get("/api/v1/health").json()["app"] == "daytrail"
        assert c.get("/api/v1/days/today").status_code == 401
        assert c.post("/api/v1/entries", json={"title": "x"}).status_code in (401, 403)
        assert c.get("/scanner.py").status_code == 200
        assert c.get("/").status_code == 200


def test_read_key_cannot_write_but_can_read(client):
    h = key_headers(client, "read")
    with bare(client) as c:
        assert c.get("/api/v1/digest", headers=h).status_code == 200
        assert c.get("/api/v1/days/today", headers=h).status_code == 200
        for r in (c.post("/api/v1/entries", json={"title": "x"}, headers=h),
                  c.post("/api/v1/scans/request", json={}, headers=h),
                  c.post("/api/v1/keys", json={"name": "k"}, headers=h),
                  c.post("/api/v1/devices", json={"name": "z"}, headers=h)):
            assert r.status_code == 403


def test_scanner_key_only_device_api(client, device):
    dev, token = device
    h = {"Authorization": "Bearer " + token}
    with bare(client) as c:
        assert c.get("/api/v1/device/config", headers=h).status_code == 200
        for path in ("/api/v1/days/today", "/api/v1/digest", "/api/v1/items", "/api/v1/devices", "/api/v1/settings"):
            assert c.get(path, headers=h).status_code == 403, path
        assert c.post("/api/v1/entries", json={"title": "x"}, headers=h).status_code == 403
        assert c.post("/api/v1/scans/request", json={}, headers=h).status_code == 403
        assert c.post("/mcp", headers={**h, "Accept": "application/json, text/event-stream"}, json={}).status_code == 403
    for scope in ("full", "read"):
        assert client.get("/api/v1/device/config", headers=key_headers(client, scope)).status_code == 403
        assert client.post("/api/v1/device/scans", json={}, headers=key_headers(client, scope)).status_code == 403


def test_keys_scopes_and_sign_out_everywhere(client, device):
    dev, token = device
    k = client.post("/api/v1/keys", json={"name": "r", "scope": "read"}).json()
    assert k["token"].startswith("dtk_")
    names = [x["name"] for x in client.get("/api/v1/keys").json()["keys"]]
    assert names == ["r"]                     # scanner keys live with their computer
    assert client.post("/api/v1/auth/logout-all").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401
    with bare(client) as c:
        assert c.get("/api/v1/digest", headers={"Authorization": "Bearer " + k["token"]}).status_code == 401
        assert c.get("/api/v1/device/config", headers={"Authorization": "Bearer " + token}).status_code == 401


# ------------------------------------------------------------------ computers and scans

def test_device_update_and_undo(client, device):
    dev, _ = device
    r = client.patch(f"/api/v1/devices/{dev['id']}", json={"auto_every_hours": 6, "ignore": ["*.tmp"]})
    d = r.json()["device"]
    assert d["auto_every_hours"] == 6 and d["ignore"] == ["*.tmp"]
    act = client.get("/api/v1/activity").json()["activity"][0]
    assert act["can_undo"]
    assert client.post(f"/api/v1/activity/{act['id']}/undo").status_code == 200
    d = client.get("/api/v1/devices").json()["devices"][0]
    assert d["auto_every_hours"] != 6 and d["ignore"] == []
    assert client.post(f"/api/v1/activity/{act['id']}/undo").status_code == 409


def test_scan_request_and_poll(client, device):
    dev, token = device
    api = api_for(client, token)
    p = api.get("/device/poll?wait=0")
    assert p["scan"] is True                              # never scanned yet
    post_scan(client, token)
    assert api.get("/device/poll?wait=0")["scan"] is False
    r = client.post("/api/v1/scans/request", json={}).json()
    assert r["requested"] == [dev["id"]]
    p = api.get("/device/poll?wait=0")
    assert p["scan"] is True and p["trigger"] == "button"
    post_scan(client, token, trigger="button")
    assert api.get("/device/poll?wait=0")["scan"] is False
    client.patch(f"/api/v1/devices/{dev['id']}", json={"enabled": False})
    assert api.get("/device/poll?wait=0")["scan"] is False


def test_scan_wait_excludes_offline_and_preserves_the_request(client, device):
    online, token = device
    api = api_for(client, token)
    api.get("/device/config")
    offline = client.post("/api/v1/devices", json={"name": "Studio Mac"}).json()
    response = client.post("/api/v1/scans/request", json={}).json()
    assert set(response["requested"]) == {online["id"], offline["device"]["id"]}
    ready, queued = response["devices"]
    requested = datetime.fromisoformat(ready["scan_requested_at"])
    deadline = datetime.fromisoformat(ready["scan_wait_until"])
    assert (deadline - requested).total_seconds() == 120
    assert queued["scan_requested_at"] and queued["scan_wait_until"] is None

    sid = api.post("/device/scans", {"trigger": "button"})["scan_id"]
    status = client.get("/api/v1/scan/status").json()["devices"]
    assert status[0]["scanning"] and status[0]["scan_wait_until"] == ready["scan_wait_until"]
    api.post(f"/device/scans/{sid}/finish", {})
    status = client.get("/api/v1/scan/status").json()["devices"]
    assert all(d["scan_wait_until"] is None for d in status)
    assert api_for(client, offline["token"]).get("/device/poll?wait=0")["trigger"] == "button"


def test_presence_goes_offline(client, device):
    dev, token = device
    api_for(client, token).get("/device/config")
    assert client.get("/api/v1/devices").json()["devices"][0]["online"] is True
    client.app.state.db.x("UPDATE devices SET last_seen=?", (time.time() - 600,))
    assert client.get("/api/v1/devices").json()["devices"][0]["online"] is False


def test_batches_are_idempotent_and_quiet_when_unchanged(client, device):
    dev, token = device
    it = item("same.png")
    s1 = post_scan(client, token, items=[it])
    assert s1["counts"]["added"] == 1 and s1["baseline"] is True
    s2 = post_scan(client, token, items=[it])
    assert s2["counts"]["added"] == 0 and s2["counts"]["changed"] == 0
    s3 = post_scan(client, token, items=[{**it, "fingerprint": "5000-other", "size": 6000}])
    assert s3["counts"]["changed"] == 1
    s4 = post_scan(client, token, removed=[it["path"]])
    assert s4["counts"]["removed"] == 1
    assert client.get("/api/v1/items").json()["total"] == 0
    s5 = post_scan(client, token, items=[it])
    assert s5["counts"]["added"] == 1
    assert client.get("/api/v1/items").json()["total"] == 1


def test_bad_batch_is_rejected_cleanly(client, device):
    dev, token = device
    h = {"Authorization": "Bearer " + token}
    s = client.post("/api/v1/device/scans", json={}, headers=h).json()
    bad = client.post(f"/api/v1/device/scans/{s['scan_id']}/batch", headers=h,
                      json={"items": [{"path": "x", "kind": "nope", "mtime": 1}]})
    assert bad.status_code in (400, 422)
    assert client.post("/api/v1/device/scans/99999/batch", headers=h, json={}).status_code == 404


# ------------------------------------------------------------------ days, calendar, changes

def test_day_stats_deltas_and_hourly(client, device):
    dev, token = device
    t = client.app.state.trail
    today = t.today()
    yday = t.shift(today, -1)
    post_scan(client, token, items=[
        item("v.mp4", "video", "mp4", day_ts(today, 9), made_by="claude", meta={"duration": 42}),
        item("a.apk", "app", "apk", day_ts(today, 9), made_by="you", meta={"version": "1.2.0"}),
        item("b1.png", "image", "banner", day_ts(today, 14), made_by="claude"),
        item("b2.png", "image", "screenshot", day_ts(today, 14), made_by="codex"),
        item("old.png", "image", "image", day_ts(yday, 10), made_by="you")],
        commits=[{"project": "Mosswicket", "sha": "a" * 40, "at": day_ts(today, 9), "subject": "One", "author_kind": "claude", "insertions": 10, "deletions": 2, "files": 2},
                 {"project": "Mosswicket", "sha": "b" * 40, "at": day_ts(today, 15), "subject": "Two", "author_kind": "you", "insertions": 5, "deletions": 1, "files": 1}],
        sessions=[{"agent": "claude", "session_key": "s1", "cwd": "~/Desktop/Mosswicket", "project": "Mosswicket",
                   "started_at": day_ts(today, 8), "ended_at": day_ts(today, 10), "title": "Make things", "prompts": 3}],
        projects=[{"name": "Mosswicket", "path": "~/Desktop/Mosswicket", "is_git": True, "branch": "main"}])
    d = client.get(f"/api/v1/days/{today}").json()
    s = d["stats"]
    assert s["artefacts"] == 4 and s["commits"] == 2
    assert s["by_kind"] == {"video": 1, "app": 1, "image": 2}
    assert s["by_made_by"] == {"claude": 2, "you": 1, "codex": 1}
    assert s["sessions"] == 1
    assert d["previous"]["day"] == yday and d["previous"]["stats"]["artefacts"] == 1
    assert d["is_today"] and d["headline"]
    assert client.get("/api/v1/days/yesterday").json()["stats"]["artefacts"] == 1
    assert client.get("/api/v1/days/nonsense").status_code == 400


def test_calendar_scores_and_streak(client, device):
    dev, token = device
    t = client.app.state.trail
    today = t.today()
    days = [t.shift(today, -k) for k in (0, 1, 2, 4)]            # a gap at -3
    items = []
    for i, d in enumerate(days):
        items.append(item(f"v{i}.mp4", "video", "mp4", day_ts(d, 10)))
        items += [item(f"s{i}-{j}.png", "image", "screenshot", day_ts(d, 11), fp=f"{i}-{j}") for j in range(i * 2)]
    post_scan(client, token, items=items)
    c = client.get("/api/v1/calendar").json()
    by = {d["day"]: d for d in c["days"]}
    assert set(by) == set(days)
    assert max(d["level"] for d in c["days"]) >= 3 and min(d["level"] for d in c["days"]) >= 1
    assert by[days[3]]["score"] > by[days[0]]["score"]
    assert c["streak"]["current"] == 3 and c["streak"]["best"] == 3
    assert c["weeks"] and c["weeks"][-1]["start"] <= today


def test_changes_since_last_scan(client, device):
    dev, token = device
    post_scan(client, token, items=[item("a.png"), item("b.png")])
    post_scan(client, token, items=[item("c.png"), {**item("a.png"), "fingerprint": "x", "size": 9999}],
              removed=["~/Desktop/Mosswicket/b.png"])
    c = client.get("/api/v1/changes").json()
    assert c["totals"] == {"added": 1, "changed": 1, "removed": 1}
    assert c["devices"][0]["device"] == "Home Server"
    assert client.get("/api/v1/changes", params={"scan": 99999}).status_code == 404


def test_items_filters_paging_hide_and_undo(client, device):
    dev, token = device
    now = time.time()
    post_scan(client, token, items=[
        item(f"f{i}.png", "image", "banner" if i % 2 else "poster", now - i, made_by="claude" if i < 3 else "you", project="P" + str(i % 2))
        for i in range(7)] + [item("clip.mp4", "video", "mp4", now - 100, made_by="codex")])
    r = client.get("/api/v1/items", params={"limit": 3}).json()
    assert r["total"] == 8 and len(r["items"]) == 3 and r["next_cursor"]
    seen = [i["name"] for i in r["items"]]
    r2 = client.get("/api/v1/items", params={"limit": 3, "cursor": r["next_cursor"]}).json()
    seen += [i["name"] for i in r2["items"]]
    assert seen == ["f0.png", "f1.png", "f2.png", "f3.png", "f4.png", "f5.png"]
    assert client.get("/api/v1/items", params={"kind": "video"}).json()["total"] == 1
    assert client.get("/api/v1/items", params={"made_by": "claude"}).json()["total"] == 3
    assert client.get("/api/v1/items", params={"q": "clip"}).json()["items"][0]["name"] == "clip.mp4"
    assert client.get("/api/v1/items/facets").status_code == 200
    iid = r["items"][0]["id"]
    u = client.patch(f"/api/v1/items/{iid}", json={"hidden": True, "caption": "hello"}).json()["item"]
    assert u["hidden"] is True and u["caption"] == "hello"
    assert client.get("/api/v1/items").json()["total"] == 7
    act = client.get("/api/v1/activity").json()["activity"][0]
    assert client.post(f"/api/v1/activity/{act['id']}/undo").status_code == 200
    assert client.get("/api/v1/items").json()["total"] == 8
    assert client.get("/api/v1/items/99999").status_code == 404


def test_entries_crud_undo_and_day_shows_them(client):
    e = client.post("/api/v1/entries", json={"title": "Shipped it", "project": "Mosswicket"}).json()["entry"]
    assert e["day"] == client.app.state.trail.today()
    assert client.patch(f"/api/v1/entries/{e['id']}", json={"title": "Shipped it again"}).json()["entry"]["title"] == "Shipped it again"
    assert [x["title"] for x in client.get("/api/v1/days/today").json()["entries"]] == ["Shipped it again"]
    assert client.delete(f"/api/v1/entries/{e['id']}").status_code == 200
    assert client.get("/api/v1/entries").json()["entries"] == []
    act = client.get("/api/v1/activity").json()["activity"][0]
    assert act["can_undo"]
    client.post(f"/api/v1/activity/{act['id']}/undo")
    assert len(client.get("/api/v1/entries").json()["entries"]) == 1
    assert client.post("/api/v1/entries", json={"title": "  "}).status_code in (400, 422)


def test_thumbnail_signing(client, device):
    dev, token = device
    buf = io.BytesIO()
    Image.new("RGB", (64, 40), "#335577").save(buf, "JPEG")
    post_scan(client, token, items=[{**item("p.png"), "thumb": base64.b64encode(buf.getvalue()).decode()}])
    got = client.get("/api/v1/items").json()["items"][0]
    assert got["has_thumb"] and "sig=" in got["thumb_url"]
    with bare(client) as anon:
        assert anon.get(got["thumb_url"]).status_code == 200
        assert anon.get(got["thumb_url"].replace("sig=", "sig=0")).status_code == 401
        assert anon.get(got["thumb_url"].split("?")[0]).status_code == 401
    assert client.get(got["thumb_url"].split("?")[0]).status_code == 200


def test_projects_and_detail(client, device):
    dev, token = device
    today = client.app.state.trail.today()
    post_scan(client, token, items=[item("a.png", at=day_ts(today))],
              commits=[{"project": "Mosswicket", "sha": "d" * 40, "at": day_ts(today, 9), "subject": "s", "author_kind": "codex", "insertions": 3, "deletions": 1, "files": 1}],
              projects=[{"name": "Mosswicket", "path": "~/Desktop/Mosswicket", "is_git": True, "branch": "dev"}])
    p = client.get("/api/v1/projects").json()["projects"][0]
    assert p["name"] == "Mosswicket" and p["branch"] == "dev" and len(p["sparkline"]) == 30
    d = client.get(f"/api/v1/projects/{p['id']}").json()
    assert d["commits"][0]["author_kind"] == "codex"
    assert client.get("/api/v1/projects/9999").status_code == 404


def test_agents_summary_and_sessions(client, device):
    dev, token = device
    now = time.time()
    post_scan(client, token, sessions=[
        {"agent": "claude", "session_key": "x1", "cwd": "~/Desktop/P", "project": "P", "started_at": now - 3600, "ended_at": now, "title": "T", "prompts": 4},
        {"agent": "codex", "session_key": "x2", "cwd": "~/Desktop/P", "project": "P", "started_at": now - 7200, "ended_at": now - 3600, "title": "U", "prompts": 2}])
    s = client.get("/api/v1/agents/summary").json()
    assert s["agents"]["claude"]["sessions"] == 1
    assert [x["agent"] for x in client.get("/api/v1/sessions", params={"agent": "codex"}).json()["sessions"]] == ["codex"]


# ------------------------------------------------------------------ story, digest, settings

def test_template_story_without_ai(client, device):
    dev, token = device
    now = time.time()
    post_scan(client, token, items=[item("a.apk", "app", "apk", now, meta={"version": "2.0"}),
                                    item("v.mp4", "video", "mp4", now, meta={"duration": 61})],
              commits=[{"project": "Mosswicket", "sha": f"{i:040d}", "at": now, "subject": "x", "author_kind": "claude"} for i in range(5)])
    client.post("/api/v1/entries", json={"title": "Sent the test build", "by": "codex"})
    client.app.state.writer.process_all()
    d = client.get("/api/v1/days/today").json()
    assert d["stale"] is False and d["model"] == "template"
    assert "5 commits" in d["headline"] and len(d["headline"]) <= 70
    assert d["headline"] not in d["story"] and "Mosswicket" in d["story"]
    assert "Claude Code made" in d["story"] and "Codex logged “Sent the test build”" in d["story"]


def test_work_log_only_day_has_a_distinct_story_in_day_and_digest(client):
    day = "2026-02-03"
    client.post("/api/v1/entries", json={"title": "Selected the launch colors", "day": day, "by": "you"})
    client.app.state.writer.process_all()
    detail = client.get(f"/api/v1/days/{day}").json()
    digest = client.get("/api/v1/digest", params={"from": day, "to": day}).json()["days"][0]
    for result in (detail, digest):
        assert result["headline"] == "1 work-log entry"
        assert result["story"] == "You logged “Selected the launch colors”."
    empty = client.get("/api/v1/days/2026-02-04").json()
    assert empty["headline"] == "Nothing trailed yet." and empty["story"] == ""


def test_code_edits_without_artefacts_or_commits(client, device):
    post_scan(client, device[1], projects=[{"name": "Tidewatch", "path": "~/Desktop/Tidewatch",
                                            "touched": [time.time()]}])
    day = client.get("/api/v1/days/today").json()
    assert day["headline"] == "A day of code edits"
    assert day["story"] == "Tidewatch had edits to 1 code file."
    assert client.get("/api/v1/digest").json()["days"][-1]["headline"] == day["headline"]


def test_writer_uses_ollama_when_available(client, device, monkeypatch):
    dev, token = device
    post_scan(client, token, items=[item("a.png")])
    w = client.app.state.writer
    client.patch("/api/v1/settings", json={"ai_enabled": True})
    monkeypatch.setattr(w.ollama, "ready", lambda m: True)
    prompts = []

    def fake(model, prompt, images=None, json_mode=False):
        prompts.append(prompt)
        if json_mode:
            return '{"headline": "A banner day for Mosswicket", "story": "Mosswicket got a new banner today, and nothing else changed in the project.", "highlights": ["a.png"]}'
        return "A banner landed."
    monkeypatch.setattr(w.ollama, "generate", fake)
    w.process_all()
    d = client.get("/api/v1/days/today").json()
    assert d["headline"] == "A banner day for Mosswicket" and d["model"] != "template"
    assert any("a.png" in p for p in prompts)


@pytest.mark.parametrize("headline, story", [
    ("A" * 71, "The banner received its final colors in the afternoon."),
    ("Banner proofs", "Banner proofs. The banner received its final colors in the afternoon."),
])
def test_writer_falls_back_for_long_or_repeated_headline(client, device, monkeypatch, headline, story):
    import json

    post_scan(client, device[1], items=[item("banner.png")])
    writer = client.app.state.writer
    client.patch("/api/v1/settings", json={"ai_enabled": True})
    monkeypatch.setattr(writer.ollama, "ready", lambda model: True)
    monkeypatch.setattr(writer.ollama, "generate", lambda *a, **kw: json.dumps({"headline": headline, "story": story}))
    writer.process_all()
    day = client.get("/api/v1/days/today").json()
    assert day["model"] == "template" and len(day["headline"]) <= 70
    assert day["headline"] not in day["story"]


def test_digest_shape(client, device):
    dev, token = device
    now = time.time()
    post_scan(client, token, items=[item("hero.png", "image", "banner", now, meta={"width": 3000, "height": 1000}),
                                    item("x.apk", "app", "apk", now, meta={"version": "1.0"}),
                                    item("clip.mp4", "video", "mp4", now, meta={"duration": 30.5})],
              commits=[{"project": "Mosswicket", "sha": "e" * 40, "at": now, "subject": "Do it", "author_kind": "claude"}],
              sessions=[{"agent": "claude", "session_key": "q", "cwd": "~/Desktop/Mosswicket", "project": "Mosswicket", "started_at": now - 60, "ended_at": now, "title": "Do", "prompts": 1}])
    client.post("/api/v1/entries", json={"title": "Wrote it up"})
    h = key_headers(client, "read")
    with bare(client) as c:
        r = c.get("/api/v1/digest", headers=h)
        assert r.status_code == 200
        dg = r.json()
        assert dg["app"] == "daytrail" and dg["days"]
        day = dg["days"][0]
        for k in ("day", "headline", "stats", "notable", "commits", "sessions", "entries"):
            assert k in day, k
        assert [n["kind"] for n in day["notable"]][:2] == ["app", "video"]
        assert day["entries"][0]["title"] == "Wrote it up"
        assert c.get("/api/v1/digest", params={"from": "2020-01-01", "to": "2020-01-03"}, headers=h).json()["days"] == []


def test_settings_roundtrip(client):
    s = client.get("/api/v1/settings").json()
    assert s["ai_enabled"] is False
    s = client.patch("/api/v1/settings", json={"model": "m:1", "vision_model": "v:1"}).json()
    assert s["model"] == "m:1" and s["vision_model"] == "v:1"


def test_timezone_picks_local_day(tmp_path):
    with TestClient(create_app(settings(tmp_path, tz="Pacific/Kiritimati"))) as c:   # UTC+14
        c.post("/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD})
        assert c.app.state.trail.day_of(day_ts("2026-12-13", 20)) == "2026-12-14"
