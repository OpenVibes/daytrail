from __future__ import annotations

import json
import random
import time

import pytest
from fastapi.testclient import TestClient

from daytrail_server import demo
from daytrail_server.app import create_app
from daytrail_server.db import Forbidden
from daytrail_server.mcp_tools import Caller, Tools
from tests.conftest import key_headers, settings
from tests.test_server import item, post_scan


def caller(client, scope="full", name="Claude Code on laptop"):
    user = client.get("/api/v1/auth/me").json()["user"]
    raw, row = client.app.state.auth.issue(user["id"], "key", name, scope)
    return Caller(user, {**row, "kind": "key", "scope": scope, "name": name}, "http://testserver")


def test_mcp_tools_called_directly(client, device):
    dev, token = device
    now = time.time()
    post_scan(client, token,
              items=[item("a.apk", "app", "apk", now, meta={"version": "1.0"}), item("s.png", "image", "screenshot", now)],
              commits=[{"project": "Mosswicket", "sha": "f" * 40, "at": now, "subject": "c", "author_kind": "claude"}],
              sessions=[{"agent": "claude", "session_key": "k", "cwd": "~/Desktop/Mosswicket", "project": "Mosswicket",
                         "started_at": now - 5, "ended_at": now, "title": "Work", "prompts": 1}],
              projects=[{"name": "Mosswicket", "path": "~/Desktop/Mosswicket", "is_git": True}])
    t = Tools(client.app)
    c = caller(client)
    day = t.get_day(c, "today")
    assert day["stats"]["artefacts"] == 2 and len(day["artefacts"]) == 2
    assert t.calendar(c)["streak"]["current"] == 1
    assert t.since_last_scan(c)["totals"]["added"] == 2
    assert t.since_last_scan(c, "Home Server")["devices"][0]["device"] == "Home Server"
    arts = t.list_artifacts(c, kind="app")
    assert [i["name"] for i in arts["items"]] == ["a.apk"]
    assert t.list_artifacts(c, subkind="screenshot", day="today")["total"] == 1
    assert t.get_artifact(c, arts["items"][0]["id"])["item"]["meta"]["version"] == "1.0"
    assert t.list_projects(c)["projects"][0]["name"] == "Mosswicket"
    assert t.get_project(c, "Mosswicket")["commits"][0]["subject"] == "c"
    assert t.agent_sessions(c, "today")["sessions"][0]["title"] == "Work"
    assert t.scan_status(c)["devices"][0]["name"] == "Home Server"
    assert t.digest(c)["days"][0]["day"] == day["day"]
    # writes
    assert t.request_scan(c)["requested"] == [dev["id"]]
    assert t.request_scan(c, "Home Server")["requested"] == [dev["id"]]
    e = t.log_work(c, "Cut the launch film", "Two takes", "Velvetshoal", ["~/Desktop/Velvetshoal/cut.mp4"], "claude")["entry"]
    assert e["by"] == "claude" and e["project"] == "Velvetshoal"
    assert t.log_work(c, "Anonymous work")["entry"]["by"] == "Claude Code on laptop"
    titles = [x["title"] for x in t.get_day(c, "today")["entries"]]
    assert set(titles) == {"Anonymous work", "Cut the launch film"}
    acts = client.get("/api/v1/activity").json()["activity"]
    assert any(a["via"] == "mcp" and a["action"] == "entry.add" for a in acts)
    # read-only callers can read but not write
    r = caller(client, "read", "reader")
    with pytest.raises(Forbidden):
        t.log_work(r, "nope")
    with pytest.raises(Forbidden):
        t.request_scan(r)
    assert t.get_day(r, "today")


def test_mcp_over_http(client):
    full = key_headers(client, "full")
    read = key_headers(client, "read")
    acc = {"Accept": "application/json, text/event-stream"}
    c = TestClient(client.app)          # same app, no second lifespan

    def rpc(h, method, params=None, i=1):
        r = c.post("/mcp", headers={**h, **acc}, json={"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}})
        assert r.status_code == 200, r.text
        body = r.text
        if "data: " in body:
            body = body.split("data: ", 1)[1].split("\n", 1)[0]
        return json.loads(body)["result"]

    tools_full = {t["name"]: t for t in rpc(full, "tools/list")["tools"]}
    tools_read = {t["name"] for t in rpc(read, "tools/list")["tools"]}
    assert set(tools_full) == {"today", "get_day", "calendar", "since_last_scan", "list_artifacts", "get_artifact",
                               "list_projects", "get_project", "agent_sessions", "request_scan", "scan_status",
                               "log_work", "digest", "changes"}
    assert "log_work" not in tools_read and "request_scan" not in tools_read and "digest" in tools_read
    assert "from" in tools_full["digest"]["inputSchema"]["properties"]
    res = rpc(full, "tools/call", {"name": "log_work", "arguments": {"title": "Over HTTP", "agent": "codex"}})
    assert json.loads(res["content"][0]["text"])["entry"]["by"] == "codex"
    res = rpc(read, "tools/call", {"name": "digest", "arguments": {}})
    assert "days" in json.loads(res["content"][0]["text"])
    assert c.post("/mcp", headers=acc, json={}).status_code == 401


def test_demo_builder_makes_a_believable_trail(tmp_path):
    app = create_app(settings(tmp_path, demo=True))
    demo.seed(app)
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"email": demo.EMAIL, "password": demo.PASSWORD}).status_code == 200
        c.headers["X-Daytrail"] = "1"
        devs = c.get("/api/v1/devices").json()["devices"]
        assert sorted(d["name"] for d in devs) == ["Home Server", "Studio Mac"] and all(d["online"] for d in devs)
        projects = c.get("/api/v1/projects").json()["projects"]
        assert {p["name"] for p in projects} == set(demo.PROJECTS) and len(projects) == 6
        cal = c.get("/api/v1/calendar").json()
        assert 25 <= len(cal["days"]) <= demo.DAYS
        d = c.get("/api/v1/days/today").json()
        assert d["headline"] != "Nothing trailed yet."
        items = c.get("/api/v1/items", params={"limit": 200}).json()["items"]
        kinds = {(i["kind"], i["subkind"]) for i in items}
        assert ("app", "apk") in kinds and ("video", "mp4") in kinds
        assert all(i["has_thumb"] for i in items if i["kind"] in ("image", "video"))
        assert c.get("/api/v1/agents/summary").json()["agents"]["claude"]["sessions"] > 0
        assert len(c.get("/api/v1/entries", params={"from": "2020-01-01"}).json()["entries"]) == 3
        before = c.get("/api/v1/items").json()["total"]
        dev = next(d for d in devs if d["name"] == "Studio Mac")
        demo._fake_scan(app.state.trail, demo.Maker(random.Random(1)), random.Random(2), dev, "button")
        assert c.get("/api/v1/items").json()["total"] > before
        assert c.get("/api/v1/scans").json()["scans"][0]["trigger"] == "button"
