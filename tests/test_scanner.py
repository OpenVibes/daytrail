from __future__ import annotations

import io
import json
import shutil
import time

import pytest
from PIL import Image

from daytrail_server import scanner
from tests.helpers import (api_for, binary_manifest, claude_transcript, make_apk, make_app_bundle, make_jpeg, make_pdf,
                           make_png, make_repo, set_mtime)


def build_home(tmp_path):
    home = tmp_path / "home"
    desk = home / "Desktop"
    repo = desk / "mosswicket"
    make_repo(repo)
    make_png(repo / "poster.png", 900, 1400)                  # poster
    make_png(repo / "shots" / "home.png", 800, 500)           # screenshot (folder name)
    make_png(repo / "hero.png", 1500, 500)                    # social
    make_png(repo / "wide.png", 2000, 500)                    # banner
    make_png(repo / "logo-icon.png", 512, 512)                # icon
    make_jpeg(desk / "mosswicket" / "camera.jpg", make="Canon")  # photo
    make_apk(repo / "mosswicket-1.4.2.apk")
    make_app_bundle(desk / "Inkthistle.app")
    make_pdf(desk / "notes.pdf", pages=3)
    (desk / "node_modules" / "x").mkdir(parents=True)
    make_png(desk / "node_modules" / "x" / "skipme.png", 900, 900)
    make_png(repo / "tiny.png", 20, 20)
    claude_transcript(home, repo, [repo / "poster.png"], time.time())
    return home, desk, repo


def run(client, token, home, trigger="cli"):
    return scanner.run_scan(api_for(client, token), trigger, str(home), logf=lambda *_: None)


def test_scanner_end_to_end(client, device, tmp_path):
    dev, token = device
    home, desk, repo = build_home(tmp_path)
    scan = run(client, token, home)
    assert scan["status"] == "done" and scan["baseline"] is True
    items = client.get("/api/v1/items", params={"limit": 100}).json()["items"]
    by = {i["name"]: i for i in items}
    assert "skipme.png" not in by and "tiny.png" not in by
    assert by["poster.png"]["subkind"] == "poster"
    assert by["home.png"]["subkind"] == "screenshot"
    assert by["hero.png"]["subkind"] == "social"
    assert by["wide.png"]["subkind"] == "banner"
    assert by["logo-icon.png"]["subkind"] == "icon"
    assert by["camera.jpg"]["subkind"] == "photo" and by["camera.jpg"]["meta"]["camera"] == "Canon"
    assert by["poster.png"]["meta"]["width"] == 900 and by["poster.png"]["meta"]["height"] == 1400
    apk = by["mosswicket-1.4.2.apk"]
    assert apk["kind"] == "app" and apk["subkind"] == "apk"
    assert apk["meta"]["bundle_id"] == "com.example.mosswicket" and apk["meta"]["version"] == "1.4.2" and apk["meta"]["version_code"] == 42
    app = by["Inkthistle.app"]
    assert app["kind"] == "app" and app["meta"]["bundle_id"] == "com.example.inkthistle" and app["meta"]["version"] == "2.0.1"
    assert by["notes.pdf"]["meta"]["pages"] == 3
    assert by["notes.pdf"]["project"] == "" and by["poster.png"]["project"] == "mosswicket"
    assert by["poster.png"]["path"] == "~/Desktop/mosswicket/poster.png"
    # who made it: the Claude transcript wrote the poster; nothing explains the others
    assert by["poster.png"]["made_by"] == "claude" and "session 3f2a9c1e" in by["poster.png"]["made_by_evidence"]
    assert by["hero.png"]["made_by"] == "claude"            # same project, session active within 10 minutes (folder rule)
    assert by["notes.pdf"]["made_by"] == "unknown"
    detail = client.get(f"/api/v1/items/{by['poster.png']['id']}").json()["item"]
    assert detail["session"]["agent"] == "claude" and detail["session"]["title"].startswith("Make a poster")
    # thumbnails (Linux: ffmpeg) when the tool exists
    if shutil.which("ffmpeg") or scanner.find_tool("ffmpeg"):
        assert by["poster.png"]["has_thumb"] is True
        r = client.get(by["poster.png"]["thumb_url"], headers={"Authorization": ""})  # signed URL needs no auth
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and len(r.content) <= 60_000
        with Image.open(io.BytesIO(r.content)) as thumb:
            assert max(thumb.size) <= 320
    # commits, project, session
    proj = client.get("/api/v1/projects").json()["projects"]
    p = next(x for x in proj if x["name"] == "mosswicket")
    assert p["is_git"] and p["branch"] == "main" and p["totals"]["commits"] == 2
    pd = client.get(f"/api/v1/projects/{p['id']}").json()
    kinds = {c["subject"]: c["author_kind"] for c in pd["commits"]}
    assert kinds == {"Start the thing": "you", "Add util": "claude"}
    ses = client.get("/api/v1/sessions").json()["sessions"]
    assert len(ses) == 1 and ses[0]["agent"] == "claude" and ses[0]["project"] == "mosswicket" and ses[0]["tokens"] == 150
    assert ses[0]["prompts"] == 1 and "~/Desktop/mosswicket/poster.png" in ses[0]["files_written"]
    # the day
    day = client.get("/api/v1/days/today").json()
    assert day["stats"]["commits"] == 2 and day["stats"]["by_made_by"]["claude"] >= 2
    assert day["stats"]["by_subkind"]["app.apk"] == 1


def test_second_scan_sends_only_differences(client, device, tmp_path):
    dev, token = device
    home, desk, repo = build_home(tmp_path)
    run(client, token, home)
    again = run(client, token, home)
    assert again["baseline"] is False
    assert again["counts"]["added"] == 0 and again["counts"]["changed"] == 0 and again["counts"]["removed"] == 0
    assert again["counts"]["commits"] == 0 and again["counts"]["seen"] > 5
    # edit, add and delete
    make_png(repo / "poster.png", 900, 1400, color="#cc3333")
    set_mtime(repo / "poster.png", time.time() + 5)
    make_png(repo / "new-banner.png", 3000, 600)
    (repo / "wide.png").unlink()
    (repo / "main.py").write_text("print('changed')\n")
    third = run(client, token, home)
    assert third["counts"]["added"] == 1 and third["counts"]["changed"] == 1 and third["counts"]["removed"] == 1
    ch = client.get("/api/v1/changes").json()
    dev_ch = ch["devices"][0]
    assert ch["totals"] == {"added": 1, "changed": 1, "removed": 1}
    assert ch["previous_totals"]["added"] == 0                       # the scan before found nothing new
    pr = next(p for p in dev_ch["projects"] if p["project"] == "mosswicket")
    assert [i["name"] for i in pr["added"]] == ["new-banner.png"]
    assert [i["name"] for i in pr["changed"]] == ["poster.png"]
    assert [i["name"] for i in pr["removed"]] == ["wide.png"]
    names = {i["name"] for i in client.get("/api/v1/items", params={"limit": 100}).json()["items"]}
    assert "wide.png" not in names and "new-banner.png" in names


def test_first_scan_backfill_window(client, device, tmp_path):
    dev, token = device
    home = tmp_path / "home"
    desk = home / "Desktop"
    make_png(desk / "fresh.png", 900, 700)
    old = desk / "old.png"
    make_png(old, 900, 700, color="#00ff00")
    set_mtime(old, time.time() - 90 * 86400)
    run(client, token, home)
    by = {i["name"]: i for i in client.get("/api/v1/items", params={"limit": 50}).json()["items"]}
    assert by["old.png"]["baseline"] is True and by["fresh.png"]["baseline"] is False
    today = client.get("/api/v1/days/today").json()
    assert [a["name"] for a in today["artefacts"]] == ["fresh.png"]
    old_day = client.get(f"/api/v1/days/{by['old.png']['day']}").json()
    assert old_day["artefacts"] == []                                 # baseline files are hidden from days
    # but they count in the library, and their day is not in the calendar
    cal = client.get("/api/v1/calendar").json()
    assert by["old.png"]["day"] not in [d["day"] for d in cal["days"]]


def test_duplicates_show_once(client, device, tmp_path):
    dev, token = device
    home = tmp_path / "home"
    make_png(home / "Desktop" / "a" / "logo.png", 900, 700)
    shutil.copy(home / "Desktop" / "a" / "logo.png", home / "Desktop" / "a" / "logo copy.png")
    run(client, token, home)
    items = client.get("/api/v1/items").json()
    assert items["total"] == 1 and items["items"][0]["copies"] == 1


def test_ignore_globs_and_agent_logs_off(client, device, tmp_path):
    dev, token = device
    home, desk, repo = build_home(tmp_path)
    client.patch(f"/api/v1/devices/{dev['id']}", json={"ignore": ["shots"], "read_agent_logs": False})
    run(client, token, home)
    names = {i["name"] for i in client.get("/api/v1/items", params={"limit": 100}).json()["items"]}
    assert "home.png" not in names and "poster.png" in names
    assert client.get("/api/v1/sessions").json()["sessions"] == []
    poster = next(i for i in client.get("/api/v1/items", params={"limit": 100}).json()["items"] if i["name"] == "poster.png")
    assert poster["made_by"] in ("unknown", "claude")   # without logs only the commit can speak: poster isn't committed
    assert poster["made_by"] == "unknown"


def test_axml_parser_roundtrip():
    got = scanner.parse_axml_manifest(binary_manifest("org.example.app", "3.1.4-beta", 314))
    assert got == {"package": "org.example.app", "versionName": "3.1.4-beta", "versionCode": 314}
    assert scanner.parse_axml_manifest(b"not xml") == {}


def test_image_headers_and_subkinds(tmp_path):
    make_png(tmp_path / "a.png", 321, 123)
    assert scanner.image_info(str(tmp_path / "a.png"), "png")[:2] == (321, 123)
    make_jpeg(tmp_path / "b.jpg", 400, 300, make="Apple")
    assert scanner.image_info(str(tmp_path / "b.jpg"), "jpg") == (400, 300, "Apple")
    from PIL import Image
    Image.new("RGB", (64, 32)).save(tmp_path / "c.gif")
    assert scanner.image_info(str(tmp_path / "c.gif"), "gif")[:2] == (64, 32)
    Image.new("RGB", (70, 50)).save(tmp_path / "d.webp")
    assert scanner.image_info(str(tmp_path / "d.webp"), "webp")[:2] == (70, 50)
    sk = scanner.image_subkind
    assert sk("/x/Screenshot 2026.png", "Screenshot 2026.png", 800, 600, "png", None) == "screenshot"
    assert sk("/x/a.png", "a.png", 1920, 1080, "png", None) == "screenshot"
    assert sk("/x/a.png", "a.png", 1200, 630, "png", None) == "social"
    assert sk("/x/a.png", "a.png", 3000, 1000, "png", None) == "banner"
    assert sk("/x/a.png", "a.png", 800, 1200, "png", None) == "poster"
    assert sk("/x/brand/logo.png", "logo.png", 512, 512, "png", None) == "icon"
    assert sk("/x/a.jpg", "a.jpg", 4000, 3000, "jpg", "Canon") == "photo"
    assert sk("/x/a.png", "a.png", 700, 600, "png", None) == "image"


def test_git_author_kinds():
    k = scanner.author_kind
    assert k("Sam <s@x>", "fix\n\nCo-Authored-By: Claude <noreply@anthropic.com>") == "claude"
    assert k("Sam <s@x>", "x\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)") == "claude"
    assert k("Sam <s@x>", "x\n\nCo-authored-by: Codex <codex@openai.com>") == "codex"
    assert k("gemini-bot <g@x>", "x") == "gemini"
    assert k("Sam <s@x>", "plain") == "you"


def test_service_files_written_without_running(tmp_path):
    home = tmp_path / "h"
    done = scanner.install_service(str(home), mac=False, execute=False, script="/opt/daytrail-scan")
    unit = (home / ".config/systemd/user/daytrail-scanner.service").read_text()
    assert "Restart=always" in unit and "daemon" in unit and "ExecStart" in unit and done
    scanner.install_service(str(home), mac=True, execute=False, script="/opt/daytrail-scan")
    import plistlib
    pl = plistlib.loads((home / "Library/LaunchAgents/com.openvibes.daytrail.scanner.plist").read_bytes())
    assert pl["Label"] == "com.openvibes.daytrail.scanner" and pl["KeepAlive"] is True and pl["ProgramArguments"][-1] == "daemon"
    assert scanner.uninstall_service(str(home), mac=False, execute=False)[0].startswith("removed")


def test_login_saves_private_config(client, device, tmp_path, monkeypatch):
    dev, token = device
    monkeypatch.setenv("HOME", str(tmp_path / "hh"))
    monkeypatch.setattr(scanner, "urllib_transport", __import__("tests.helpers", fromlist=["shim"]).shim(client))
    monkeypatch.setattr(scanner.Api, "__init__", lambda self, server, key, transport=None: (
        setattr(self, "server", server.rstrip("/")), setattr(self, "key", key),
        setattr(self, "transport", scanner.urllib_transport)) and None)
    assert scanner.main(["login", "http://testserver", "--key", token]) == 0
    cfg = tmp_path / "hh/.config/daytrail/scanner.json"
    assert oct(cfg.stat().st_mode & 0o777) == "0o600" and json.loads(cfg.read_text())["key"] == token
