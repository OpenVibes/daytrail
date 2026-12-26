"""Times, `changes` and alerts (docs/CHANGES.md), and that nothing an older client reads has changed.

data/ holds a made-up trail saved by the last release, and what that release answered for it.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from daytrail_server.app import create_app
from daytrail_server.db import SYSTEM
from daytrail_server.mcp_tools import Caller, Tools
from daytrail_server.notify import Notifier
from tests.conftest import key_headers, settings
from tests.test_server import item, post_scan

DATA = Path(__file__).parent / "data"
TIMES = {"created_at", "updated_at"}


@pytest.fixture(scope="module")
def was():
    return json.loads((DATA / "daytrail-0.1.0-answers.json").read_text())


class Old:
    """The trail of the last release, opened by this one, at the moment its answers were written down."""

    def __init__(self, tmp):
        (tmp / "data").mkdir(parents=True)
        self.file = tmp / "data" / "daytrail.sqlite"
        shutil.copy(DATA / "daytrail-0.1.0.db", self.file)
        self.app = create_app(settings(tmp))
        self.http = TestClient(self.app)
        token = self.app.state.auth.issue(1, "key", "reader", "read")[0]
        self.head = {"Authorization": f"Bearer {token}"}

    def ask(self, path):
        return self.http.get("/api/v1" + path, headers=self.head)

    def get(self, path):
        r = self.ask(path)
        assert r.status_code == 200, (path, r.text)
        return r.json()


@pytest.fixture
def old(tmp_path, was, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: was["now"])
    return Old(tmp_path)


def added(was, now, where=""):
    """Everything old must still be there and equal; gives the names of the fields that came along."""
    if isinstance(was, dict):
        assert isinstance(now, dict) and set(was) <= set(now), where
        return (set(now) - set(was)).union(*(added(was[k], now[k], f"{where}.{k}") for k in was))
    if isinstance(was, list):
        assert isinstance(now, list) and len(was) == len(now), where
        return set().union(*(added(a, b, f"{where}[{i}]") for i, (a, b) in enumerate(zip(was, now))))
    assert was == now, where
    return set()


# ---------------------------------------------------------------- older clients, older databases

def test_every_old_answer_is_still_there(old, was):
    for path, before in was["rest"].items():
        now = old.get(path)
        if path.startswith("/digest"):
            assert now.pop("version") and before.pop("version")
        assert added(before, now, path) <= TIMES, path
    same = [p for p in was["rest"] if p.startswith(("/calendar", "/activity", "/items/facets", "/agents"))]
    assert len(same) == 7 and all(old.get(p) == was["rest"][p] for p in same)
    tools, reader = Tools(old.app), Caller({"id": 1, "name": "Sam"}, {"name": "reader", "scope": "read", "kind": "key"}, "http://my-server")
    for name, args, before in was["mcp"]:
        now = json.loads(json.dumps(getattr(tools, name)(reader, *args), default=str))
        if name == "digest":
            assert now.pop("version") and before.pop("version")
        assert added(before, now, name) <= TIMES
    for scope, before in was["tools"].items():
        now = {t.name: set(t.inputSchema["properties"]) for t in asyncio.run(old.app.state.mcp[scope].list_tools())}
        assert set(now) - set(before) == {"changes"}
        assert all(set(args) <= now[name] <= set(args) | {"from", "to", "by"} for name, args in before.items())


def test_the_old_changes_answer_needs_no_new_words(old, was):
    """`GET /changes` was there before, for what a scan found. The web app reads it."""
    for path in ("/changes", "/changes?scan=3", f"/changes?device={was['ids']['box']}"):
        assert added(was["rest"][path], old.get(path), path) <= TIMES
    assert added(was["rest"]["/changes?scan=3"], old.get("/changes?scan=3&limit=5&from=today")) <= TIMES
    assert set(old.get("/changes?limit=5")) == {"changes", "next_cursor"}


def test_an_old_database_keeps_every_row(old, tmp_path):
    before, after = sqlite3.connect(DATA / "daytrail-0.1.0.db"), sqlite3.connect(old.file)
    for _ in range(2):                                     # opening it again changes nothing
        for (table,) in before.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            columns = ", ".join(f'"{r[1]}"' for r in before.execute(f"PRAGMA table_info({table})"))
            ours = "WHERE name!='reader'" if table == "tokens" else ""
            rows = f"SELECT {columns} FROM {table} {ours}"
            if table != "sqlite_sequence":
                assert before.execute(rows).fetchall() == after.execute(rows).fetchall(), table
        create_app(settings(tmp_path))
    assert after.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert after.execute("SELECT version FROM schema_version").fetchall() == [(2,)]


def test_changes_reads_the_old_log(old):
    rows = old.get("/changes?limit=200")["changes"]
    by = {r["id"]: r for r in rows}
    assert [r["id"] for r in rows] == list(range(22, 0, -1))
    assert by[5] == {"id": 5, "at": "2026-12-02T07:40:00+00:00", "kind": "daytrail.entry.created", "object": "entry:2",
                     "title": "Built the harbour map", "summary": "In the work log for 2026-11-30", "can_undo": True,
                     "undone": False, "actor": {"type": "agent", "name": "Desk agent", "via": "api"}}

    def said(i):
        return by[i]["kind"].removeprefix("daytrail."), by[i]["object"], by[i]["title"], by[i]["summary"]
    assert said(1) == ("device.created", "device:1", "Studio Mac", "Added a computer")
    assert said(3) == ("scan.requested", "", "Studio Mac, Home Server", "Asked to scan now")
    assert said(7) == ("entry.updated", "entry:1", "Painted the shed", "Renamed, was Painted the shed, changed details")
    assert said(8)[0] == "entry.deleted" and said(9)[3] == "Changed day"
    assert said(10) == ("item.updated", "item:3", "launch.mp4", "Wrote a caption")
    assert said(11)[3] == "Hidden" and by[11]["undone"]
    assert said(12) == ("item.updated", "item:4", "app.apk", "Undid: Hidden")
    assert said(13) == ("device.updated", "device:1", "Studio Mac", "Renamed, was Studio Mac, changed auto every hours")
    assert said(17) == ("device.deleted", "", "Spare", "Removed the computer and what was scanned from it")
    assert said(19)[:2] == ("entry.deleted", "entry:4") and said(22)[:2] == ("entry.restored", "entry:5")
    assert all(r["kind"].count(".") == 2 and r["title"] and r["summary"] for r in rows)


# ---------------------------------------------------------------- ranges

def test_ranges_on_every_list(old, was):
    ids = was["ids"]
    i = ids["items"]

    def got(path, key="items", field="id"):
        return sorted(x[field] for x in old.get(path)[key])

    # As before, a day in `from` alone means from that day on; new words and `by` follow docs/CHANGES.md.
    assert got("/items?from=2026-12-01") == got("/items?from=yesterday") == sorted([i["banner.png"], i["app.apk"], i["server.log.csv"]])
    assert got("/items?from=last 2 days") == got("/items?from=2026-12-01") and got("/items?from=last month") == [i["launch.mp4"]]
    assert got("/items?from=2026-12-01T05:30&to=2026-12-01T06:30") == [i["server.log.csv"]]
    assert got("/items?by=updated&from=today") == sorted([i["banner.png"], i["app.apk"], i["launch.mp4"]])
    assert i["app.apk"] in got("/items?by=created&from=yesterday") and got("/items?by=created&from=today") == []
    assert got("/entries?from=yesterday", "entries") == got("/entries?from=2026-12-01&to=2026-12-02", "entries") == ids["entries"][:2] + [ids["entries"][4]]
    assert got("/entries?by=created&from=yesterday", "entries") == [] and len(got("/entries?by=updated&from=today", "entries")) == 3
    assert got("/entries?from=2026-12-02T07:35&to=2026-12-02T07:45", "entries") == [ids["entries"][1]]
    assert got("/sessions?from=last month", "sessions", "session_key") == ["a1"]
    assert got("/sessions?by=updated&from=yesterday", "sessions", "session_key") == ["a2", "b1"]
    assert got("/scans?from=yesterday", "scans") == [1, 2, 3, 4] and len(got("/scans?by=updated&from=today", "scans")) == 1
    assert got("/devices?by=updated&from=today", "devices") == [ids["mac"]] and len(got("/devices?from=yesterday", "devices")) == 2
    assert got("/projects?from=yesterday", "projects", "name") == ["Harbour", "Mosswicket", "Tidebook"]
    assert got("/projects?by=updated&from=today", "projects", "name") == ["Mosswicket"] and got("/projects?from=today", "projects") == []
    assert got("/activity?to=2026-12-01", "activity") == [1, 2, 3]
    cal = old.get("/calendar?from=last month")
    assert (cal["from"], cal["to"]) == ("2026-11-01", "2026-11-30")
    dig = old.get("/digest?from=last 3 days")
    assert (dig["from"], dig["to"]) == ("2026-11-30", "2026-12-02")
    found = old.get("/search?q=launch&from=today")
    assert found["items"] == [] and old.get("/search?q=launch&from=last month")["items"][0]["id"] == i["launch.mp4"]
    assert [d["day"] for d in old.get("/search?q=2026&to=2026-11-29")["days"]] == ["2026-11-28"]
    for path in ("/items", "/entries", "/sessions", "/scans", "/devices", "/projects", "/activity", "/changes", "/calendar", "/digest", "/search"):
        r = old.ask(f"{path}?from=someday")
        assert r.status_code == 400 and "last 7 days" in r.json()["detail"], path
    for path in ("/items", "/entries", "/sessions", "/scans", "/devices", "/projects", "/search"):
        assert old.ask(f"{path}?by=price").status_code == 400, path


def test_filters_and_pages(old):
    def ids(query):
        return [c["id"] for c in old.get("/changes?" + query)["changes"]]
    assert ids("kinds=entry.deleted") == [21, 19, 8] == ids("kinds=daytrail.entry.deleted")
    assert ids("kinds=device,settings.updated") == [17, 16, 15, 14, 13, 2, 1] and ids("kinds=ent") == []
    assert ids("actor=desk%20agent") == [19, 11, 9, 5] == ids("actor=agent") and ids("actor=agent&limit=2") == [19, 11]
    assert ids("from=yesterday") == [3, 2, 1] and ids("from=2026-12-02T07:30&to=2026-12-02T07:40") == [5, 4]
    seen, cursor = [], ""
    while cursor is not None:
        page = old.get(f"/changes?actor=me&limit=7&cursor={cursor}")
        seen, cursor = seen + [c["id"] for c in page["changes"]], page["next_cursor"]
    assert seen == ids("actor=me&limit=200") and len(seen) == 18
    assert old.ask("/changes?cursor=nope").status_code == 400


# ---------------------------------------------------------------- new changes

def test_new_lines_and_times(client):
    long = "Wrote a very long line for the work log, one that goes on for more than the eighty letters the log keeps"
    bot = key_headers(client, name="Desk agent")
    e = client.post("/api/v1/entries", json={"title": long}).json()["entry"]
    assert e["created_at"] == e["updated_at"] == e["at"]
    client.app.state.db.x("UPDATE entries SET at=at-60, updated_at=updated_at-60")
    del client.cookies["dts"]
    e2 = client.patch(f"/api/v1/entries/{e['id']}", json={"title": "Short"}, headers=bot).json()["entry"]
    assert e2["updated_at"] > e2["created_at"]
    top = client.get("/api/v1/changes?limit=1", headers=bot).json()["changes"][0]
    assert (top["title"], top["object"], top["actor"]) == ("Short", f"entry:{e['id']}", {"type": "agent", "name": "Desk agent", "via": "api"})
    client.post(f"/api/v1/activity/{top['id']}/undo", headers=bot)
    rows = client.get("/api/v1/changes?from=today", headers=bot).json()["changes"]
    assert [(r["kind"], r["title"]) for r in rows] == [
        ("daytrail.entry.updated", long), ("daytrail.entry.updated", "Short"), ("daytrail.entry.created", long)]
    assert client.get("/api/v1/activity?limit=1", headers=bot).json()["activity"][0]["target"] == long[:80]


def test_what_a_scan_changes_moves_updated_at(client, device):
    dev, token = device
    post_scan(client, token)
    post_scan(client, token, items=[item("a.png"), item("b.png")])
    db = client.app.state.db
    db.x("UPDATE items SET created_at=1000, updated_at=1000")
    db.x("UPDATE changes SET at=1000")
    post_scan(client, token, items=[item("a.png", size=6000), item("b.png")], removed=[])
    assert [i["name"] for i in client.get("/api/v1/items?by=updated&from=today").json()["items"]] == ["a.png"]
    post_scan(client, token, removed=["~/Desktop/Mosswicket/b.png"])
    assert len(client.get("/api/v1/items?by=updated&from=today&removed=all").json()["items"]) == 2
    assert client.get("/api/v1/changes?limit=9").json()["changes"][0]["kind"] == "daytrail.device.created"       # scans aren't edits


def test_a_removed_computer_stays_known_for_30_days(client, device):
    dev, _ = device
    assert client.delete(f"/api/v1/devices/{dev['id']}").status_code == 200
    top = client.get("/api/v1/changes?kinds=device.deleted").json()["changes"]
    assert [(r["object"], r["title"], r["actor"]["type"]) for r in top] == [(f"device:{dev['id']}", "Home Server", "me")]
    client.app.state.db.x("UPDATE activity SET t=t-31*86400")
    assert [r["kind"] for r in client.get("/api/v1/changes?limit=50").json()["changes"]] == ["daytrail.device.created"]


def test_who_may_read_changes(client, device):
    read, bare = key_headers(client, "read"), TestClient(client.app)
    assert bare.get("/api/v1/changes?from=today", headers=read).json()["changes"]
    assert bare.get("/api/v1/changes?from=today", headers={"Authorization": f"Bearer {device[1]}"}).status_code == 403
    assert bare.get("/api/v1/changes?from=today").status_code == 401


def test_today_follows_the_apps_zone(tmp_path):
    app = create_app(settings(tmp_path, tz="Asia/Kolkata"))
    app.state.trail.add_entry(SYSTEM, "Late", "", None, None, None, "you")
    app.state.db.x("UPDATE activity SET t=1796151600")      # 1 December, 19:00 UTC
    log = app.state.trail.changelog
    assert log.list("2026-12-01", "2026-12-01")["changes"] == []
    assert log.list("2026-12-02")["changes"][0]["at"] == "2026-12-02T00:30:00+05:30"


def test_over_mcp_the_argument_is_called_from(client):
    client.post("/api/v1/entries", json={"title": "Sorted the shed"})
    full, read, bare = key_headers(client, "full", "Desk agent"), key_headers(client, "read"), TestClient(client.app)

    def rpc(head, method, params):
        text = bare.post("/mcp", headers={**head, "Accept": "application/json, text/event-stream"},
                         json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).text
        return json.loads(text.split("data: ", 1)[1] if "data: " in text else text)["result"]

    def call(name, _head=read, **args):
        r = rpc(_head, "tools/call", {"name": name, "arguments": args})
        return r if r.get("isError") else json.loads(r["content"][0]["text"])
    schema = {t["name"]: t["inputSchema"]["properties"] for t in rpc(read, "tools/list", {})["tools"]}
    assert not any("from_" in p for p in schema.values())
    assert all({"from", "to"} <= set(schema[n]) for n in ("changes", "list_artifacts", "list_projects", "agent_sessions", "calendar", "digest"))
    assert [c["title"] for c in call("changes", **{"from": "today", "kinds": ["entry"]})["changes"]] == ["Sorted the shed"]
    assert call("changes", kinds="entry.deleted")["changes"] == [] == call("changes", **{"from": "yesterday"})["changes"]
    assert "last 7 days" in call("changes", **{"from": "whenever"})["content"][0]["text"]
    call("log_work", full, title="Oiled the gate")
    assert call("changes", limit=1)["changes"][0]["actor"] == {"type": "agent", "name": "Desk agent", "via": "mcp"}
    assert call("agent_sessions", **{"from": "last 7 days"}) == {"sessions": []}
    said = rpc(read, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    assert "call `changes` with a time range such as `yesterday` or `last 7 days`." in said["instructions"]


# ---------------------------------------------------------------- alerts

class Pingdesk:
    def __init__(self):
        self.got = got = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                alerts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["alerts"]
                got.extend(alerts)
                body = json.dumps({"accepted": [{"key": a["key"], "id": 1, "folded": False} for a in alerts], "rejected": []}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def test_alerts(client):
    desk, trail = Pingdesk(), client.app.state.trail
    trail.notifier = Notifier("daytrail", trail.db.path, desk.url, "k")
    did = client.post("/api/v1/devices", json={"name": "Spare"}).json()["device"]["id"]
    client.post(f"/api/v1/devices/{did}/scan")
    e = client.post("/api/v1/entries", json={"title": "Sorted the shed", "day": "2026-12-01"}).json()["entry"]
    client.delete(f"/api/v1/entries/{e['id']}")
    client.post(f"/api/v1/activity/{client.get('/api/v1/activity?limit=1').json()['activity'][0]['id']}/undo")
    client.delete(f"/api/v1/devices/{did}")
    assert trail.notifier.flush_once()["sent"] == 5
    desk.server.shutdown()
    assert [a["kind"].removeprefix("daytrail.") for a in desk.got] == [
        "device.created", "entry.created", "entry.deleted", "entry.restored", "device.deleted"]
    assert {a["needs"] for a in desk.got} == {"info"} and desk.got[1]["summary"] == "Sorted the shed: In the work log for 2026-12-01"
    assert desk.got[3]["fetch"] == {"tool": "get_day", "arguments": {"day": "2026-12-01"}} and not desk.got[4].get("fetch")


def test_no_alert_without_settings_or_without_the_change(client):
    trail, db, heard = client.app.state.trail, client.app.state.db, []
    e = client.post("/api/v1/entries", json={"title": "Kept"}).json()["entry"]
    did = client.post("/api/v1/devices", json={"name": "Spare"}).json()["device"]["id"]
    assert db.val("SELECT COUNT(*) FROM notify_outbox") == 0
    trail.notifier = Notifier("daytrail", db.path, "http://127.0.0.1:9", "k")
    cfg = trail.cfg()
    lines, trail.bus._send = db.val("SELECT COUNT(*) FROM activity"), heard.append
    db.x("CREATE TRIGGER broken BEFORE INSERT ON notify_outbox BEGIN SELECT RAISE(ABORT, 'full'); END")
    for fails in (lambda: trail.add_entry(SYSTEM, "Lost", "", None, None, None, "you"), lambda: trail.delete_entry(SYSTEM, e["id"]),
                  lambda: trail.update_entry(SYSTEM, e["id"], title="Lost"), lambda: trail.delete_device(SYSTEM, did),
                  lambda: trail.update_device(SYSTEM, did, name="Lost"), lambda: trail.undo(SYSTEM, 1),
                  lambda: trail.set_cfg(SYSTEM, not cfg["ai_enabled"], None, None)):
        with pytest.raises(sqlite3.Error):
            fails()
    assert db.val("SELECT COUNT(*) FROM activity") == lines and heard == []
    assert [x["title"] for x in trail.entries()] == ["Kept"] and [d["name"] for d in trail.devices()] == ["Spare"]
    assert trail.cfg() == cfg and not db.val("SELECT undone_at FROM activity WHERE id=1")


def test_nobody_hears_of_a_change_before_it_is_saved(client):
    trail, db, heard = client.app.state.trail, client.app.state.db, []
    trail.bus._send = heard.append
    with db.tx():
        trail.add_entry(SYSTEM, "Saved", "", None, None, None, "you")
        assert heard == []
    assert [e["action"] for e in heard if e["type"] == "activity"] == ["entry.add"]
    heard.clear()
    with pytest.raises(RuntimeError):
        with db.tx():
            trail.add_entry(SYSTEM, "Lost", "", None, None, None, "you")
            raise RuntimeError
    assert heard == [] and [e["title"] for e in trail.entries()] == ["Saved"]
