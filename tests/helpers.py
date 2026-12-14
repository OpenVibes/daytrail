"""Builders for the scanner tests: real file headers, a real binary AndroidManifest, git repos, agent transcripts."""

from __future__ import annotations

import io
import json
import os
import struct
import subprocess
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from daytrail_server import scanner


def make_png(path: Path, w=640, h=400, color="#3366cc") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    im = Image.new("RGB", (w, h), color)
    # some texture so the file is above the 4 kB minimum
    px = im.load()
    for x in range(0, w, 3):
        for y in range(0, h, 7):
            px[x, y] = ((x * 7) % 255, (y * 5) % 255, (x + y) % 255)
    im.save(buf, "PNG")
    path.write_bytes(buf.getvalue())


def make_jpeg(path: Path, w=800, h=600, make=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (w, h), "#aa8855")
    px = im.load()
    for x in range(0, w, 2):
        for y in range(0, h, 5):
            px[x, y] = ((x * 3) % 255, (y * 9) % 255, (x * y) % 255)
    if make:
        ex = Image.Exif()
        ex[0x010F] = make
        im.save(path, "JPEG", exif=ex)
    else:
        im.save(path, "JPEG")


def _pool(strings: list[str]) -> bytes:
    data, offs = b"", []
    for s in strings:
        offs.append(len(data))
        raw = s.encode("utf-16-le")
        data += struct.pack("<H", len(s)) + raw + b"\x00\x00"
    while len(data) % 4:
        data += b"\x00"
    start = 28 + 4 * len(strings)
    size = start + len(data)
    return (struct.pack("<HHIIIIII", 0x0001, 28, size, len(strings), 0, 0, start, 0)
            + b"".join(struct.pack("<I", o) for o in offs) + data)


def binary_manifest(package: str, version_name: str, version_code: int) -> bytes:
    """A real Android binary XML: <manifest package=… versionName=… versionCode=…/>."""
    strings = ["manifest", "package", "versionName", "versionCode", package, version_name]
    NONE = 0xFFFFFFFF
    attrs = [
        (NONE, 1, 4, 0x03, 4),                 # package: string
        (NONE, 2, 5, 0x03, 5),                 # versionName: string
        (NONE, 3, NONE, 0x10, version_code),   # versionCode: int
    ]
    body = b"".join(struct.pack("<IIIHBBI", ns, nm, raw, 8, 0, typ, data) for ns, nm, raw, typ, data in attrs)
    start = struct.pack("<HHIII", 0x0102, 16, 16 + 20 + len(body), 1, NONE) + \
        struct.pack("<IIHHHHHH", NONE, 0, 0x14, 0x14, len(attrs), 0, 0, 0) + body
    end = struct.pack("<HHIII", 0x0103, 16, 24, 1, NONE) + struct.pack("<II", NONE, 0)
    chunks = _pool(strings) + start + end
    return struct.pack("<HHI", 0x0003, 8, 8 + len(chunks)) + chunks


def make_apk(path: Path, package="com.example.mosswicket", name="1.4.2", code=42) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AndroidManifest.xml", binary_manifest(package, name, code))
        z.writestr("classes.dex", os.urandom(6000))


def make_app_bundle(path: Path, bundle_id="com.example.inkthistle", version="2.0.1") -> None:
    import plistlib

    (path / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
    (path / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": bundle_id, "CFBundleShortVersionString": version, "CFBundleName": path.stem}))
    (path / "Contents" / "MacOS" / path.stem).write_bytes(os.urandom(5000))


def make_pdf(path: Path, pages=3) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = b"%PDF-1.4\n1 0 obj << /Type /Pages /Count " + str(pages).encode() + b" >> endobj\n"
    for i in range(pages):
        body += str(i + 2).encode() + b" 0 obj << /Type /Page /Parent 1 0 R >> endobj\n"
    path.write_bytes(body + b"%%EOF\n")


def git(repo: Path, *args: str, env: dict | None = None) -> None:
    e = dict(os.environ, GIT_AUTHOR_NAME="Example", GIT_AUTHOR_EMAIL="you@example.com", GIT_COMMITTER_NAME="Example",
             GIT_COMMITTER_EMAIL="you@example.com", **(env or {}))
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=e)


def make_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "main.py").write_text("print('hello')\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Start the thing")
    (repo / "main.py").write_text("print('hello')\nprint('world')\n")
    (repo / "util.py").write_text("x = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Add util\n\nCo-Authored-By: Claude <claude@example.com>")


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def claude_transcript(home: Path, cwd: Path, wrote: list[Path], at: float, title="Make a poster for Mosswicket") -> Path:
    d = home / ".claude" / "projects" / "-tmp-project"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "3f2a9c1e-1111-2222-3333-444455556666.jsonl"
    lines = [
        {"type": "user", "timestamp": iso(at - 120), "cwd": str(cwd), "sessionId": "3f2a9c1e-1111-2222-3333-444455556666",
         "message": {"role": "user", "content": title}},
        {"type": "assistant", "timestamp": iso(at - 60), "cwd": str(cwd), "message": {
            "id": "m1", "role": "assistant", "usage": {"input_tokens": 100, "output_tokens": 50},
            "content": [{"type": "text", "text": "On it."}] + [
                {"type": "tool_use", "name": "Write", "input": {"file_path": str(w), "content": "x"}} for w in wrote]}},
        {"type": "user", "timestamp": iso(at - 30), "cwd": str(cwd), "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "ok"}]}},
    ]
    p.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return p


def shim(client):
    """The scanner's HTTP transport, but into a TestClient."""
    def transport(method, url, body, headers, timeout):
        path = url.split("://", 1)[1].split("/", 1)[1]
        h = {k: v for k, v in headers.items() if k.lower() != "content-type"}
        r = client.request(method, "/" + path, json=body, headers=h)
        try:
            return r.status_code, r.json()
        except ValueError:
            return r.status_code, {"detail": r.text}
    return transport


def api_for(client, token: str):
    return scanner.Api("http://testserver", token, shim(client))


def set_mtime(path: Path, ts: float) -> None:
    os.utime(path, (ts, ts))


NOW = time.time
