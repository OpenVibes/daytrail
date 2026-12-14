#!/usr/bin/env python3
"""daytrail-scan: the Daytrail scanner. One file, standard library only, Python 3.9 or newer.

    daytrail-scan login <server> --key dtk_...   save the server address and this computer's scanner key
    daytrail-scan once [--trigger cli]           scan now and exit
    daytrail-scan daemon                         wait for "scan now" / the schedule and scan (what the service runs)
    daytrail-scan status                         what is saved, whether the server answers, the last scan
    daytrail-scan install-service                run the daemon at login (systemd user unit or launchd agent, no sudo)
    daytrail-scan uninstall-service

A scan only sends differences: the files whose size or modified time changed since the last scan, the
projects' new git commits, and the coding-agent sessions (Claude Code, Codex, Gemini) that wrote files.
Nothing is uploaded except names, metadata, small thumbnails, commit subjects and session titles.
"""

from __future__ import annotations

import argparse
import base64
import fnmatch
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

VERSION = "0.1.0"
BATCH_ITEMS = 300
BATCH_BYTES = 9 * 1024 * 1024
THUMB_MAX = 60_000

SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "env", "__pycache__", ".gradle", ".dart_tool", "Pods", "DerivedData",
             ".build", "target", ".next", ".nuxt", ".cache", ".pytest_cache", ".mypy_cache", "site-packages", ".idea",
             ".Trash", "Library", "vendor", ".tox", ".terraform", ".expo"}
SKIP_PATTERNS = ["*.egg-info", "*.xcassets"]
SKIP_PAIRS = {("build", "intermediates")}          # parent/name

EXT = {
    "video": "mp4 mov mkv webm m4v avi",
    "image": "png jpg jpeg webp gif heic svg",
    "app": "apk aab dmg app ipa exe msi deb rpm appimage",
    "document": "pdf docx pptx key pages xlsx odt epub",
    "audio": "mp3 wav m4a aac flac ogg",
    "model": "pt pth safetensors onnx gguf ckpt h5 tflite mlmodel",
    "3d": "blend glb gltf obj fbx usdz",
    "archive": "zip tar gz tgz 7z rar",
    "data": "csv parquet jsonl sqlite db",
}
KIND_OF = {}
for _k, _v in EXT.items():
    for _e in _v.split():
        KIND_OF[_e] = _k
DATA_MIN = 100 * 1024
NO_TOUCH_EXT = {"pyc", "pyo", "log", "tmp", "swp", "lock", "ds_store", "map"}

SCREEN_SIZES = {(1920, 1080), (2560, 1440), (3840, 2160), (1366, 768), (1440, 900), (2880, 1800), (2560, 1600), (1512, 982),
                (3024, 1964), (1470, 956), (2940, 1912), (1728, 1117), (3456, 2234), (1280, 800), (1280, 720), (1536, 864),
                (1170, 2532), (1179, 2556), (1290, 2796), (1284, 2778), (1080, 1920), (1080, 2400), (1080, 2340), (750, 1334),
                (1242, 2688), (828, 1792), (1440, 3200), (1440, 3120), (1080, 2160)}
SOCIAL_SIZES = {(1200, 630), (1500, 500), (1600, 900)}

AGENT_LABEL = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini", "agy": "Antigravity", "opencode": "OpenCode"}


def home_dir():
    return os.path.expanduser("~")


def config_path(home=None):
    return os.path.join(home or home_dir(), ".config", "daytrail", "scanner.json")


def state_path(home=None):
    return os.path.join(home or home_dir(), ".local", "state", "daytrail", "state.json")


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


# ---------------------------------------------------------------------------- HTTP

class ApiError(Exception):
    def __init__(self, status, detail):
        Exception.__init__(self, "%s: %s" % (status, detail))
        self.status, self.detail = status, detail


def urllib_transport(method, url, body, headers, timeout):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, {"detail": raw[:200].decode("utf-8", "replace")}


class Api:
    """A tiny client for /api/v1. `transport(method, url, body, headers, timeout) -> (status, json)` is replaceable (tests)."""

    def __init__(self, server, key, transport=None):
        self.server, self.key = server.rstrip("/"), key
        self.transport = transport or urllib_transport

    def call(self, method, path, body=None, timeout=60):
        headers = {"Authorization": "Bearer " + self.key, "Content-Type": "application/json",
                   "User-Agent": "daytrail-scan/" + VERSION}
        status, data = self.transport(method, self.server + "/api/v1" + path, body, headers, timeout)
        if status >= 400:
            raise ApiError(status, data.get("detail", "error") if isinstance(data, dict) else "error")
        return data

    def get(self, path, timeout=60):
        return self.call("GET", path, None, timeout)

    def post(self, path, body, timeout=120):
        last = None
        for attempt in range(4):                      # a flaky network shouldn't lose a scan; batches are idempotent
            try:
                return self.call("POST", path, body, timeout)
            except ApiError as e:
                if e.status < 500:
                    raise
                last = e
            except (urllib.error.URLError, OSError) as e:
                last = e
            time.sleep(1.5 * (attempt + 1))
        raise last


# ---------------------------------------------------------------------------- image / media / app metadata

def png_size(b):
    if b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) >= 24:
        return struct.unpack(">II", b[16:24])
    return None


def gif_size(b):
    if b[:6] in (b"GIF87a", b"GIF89a") and len(b) >= 10:
        return struct.unpack("<HH", b[6:10])
    return None


def webp_size(b):
    if b[:4] != b"RIFF" or b[8:12] != b"WEBP":
        return None
    kind = b[12:16]
    if kind == b"VP8 " and len(b) >= 30:
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if kind == b"VP8L" and len(b) >= 25:
        bits = struct.unpack("<I", b[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8X" and len(b) >= 30:
        return 1 + int.from_bytes(b[24:27], "little"), 1 + int.from_bytes(b[27:30], "little")
    return None


def jpeg_info(f):
    """(width, height, exif_make) from a JPEG file object."""
    f.seek(0)
    if f.read(2) != b"\xff\xd8":
        return None
    make, size = None, None
    while True:
        b = f.read(1)
        if not b:
            break
        if b != b"\xff":
            continue
        m = f.read(1)
        while m == b"\xff":
            m = f.read(1)
        if not m or m in (b"\xd8", b"\x01") or (b"\xd0" <= m <= b"\xd7"):
            continue
        if m == b"\xd9":
            break
        seg = f.read(2)
        if len(seg) < 2:
            break
        n = struct.unpack(">H", seg)[0] - 2
        if m in (b"\xc0", b"\xc1", b"\xc2", b"\xc3", b"\xc5", b"\xc6", b"\xc7", b"\xc9", b"\xca", b"\xcb", b"\xcd", b"\xce", b"\xcf"):
            d = f.read(5)
            if len(d) == 5:
                h, w = struct.unpack(">HH", d[1:5])
                size = (w, h)
            break
        data = f.read(n)
        if m == b"\xe1" and data[:6] == b"Exif\x00\x00" and make is None:
            make = exif_make(data[6:])
    return (size[0], size[1], make) if size else None


def exif_make(t):
    try:
        end = "<" if t[:2] == b"II" else ">"
        off = struct.unpack(end + "I", t[4:8])[0]
        n = struct.unpack(end + "H", t[off:off + 2])[0]
        for i in range(min(n, 60)):
            e = t[off + 2 + i * 12: off + 14 + i * 12]
            tag, typ, cnt, val = struct.unpack(end + "HHII", e)
            if tag == 0x010F:                          # Make
                raw = t[val:val + cnt] if cnt > 4 else e[8:8 + cnt]
                return raw.split(b"\x00")[0].decode("latin-1").strip() or None
    except Exception:  # noqa: BLE001
        return None
    return None


def svg_size(path):
    try:
        with open(path, "rb") as f:
            head = f.read(2048).decode("utf-8", "replace")
        w = re.search(r'\bwidth="([\d.]+)', head)
        h = re.search(r'\bheight="([\d.]+)', head)
        if w and h:
            return int(float(w.group(1))), int(float(h.group(1)))
        vb = re.search(r'viewBox="[\d.\-]+[ ,]+[\d.\-]+[ ,]+([\d.]+)[ ,]+([\d.]+)', head)
        if vb:
            return int(float(vb.group(1))), int(float(vb.group(2)))
    except OSError:
        pass
    return None


def image_info(path, ext):
    """(width, height, camera) parsed from the file header; None parts when unknown."""
    try:
        if ext == "svg":
            s = svg_size(path)
            return (s[0], s[1], None) if s else (None, None, None)
        with open(path, "rb") as f:
            if ext in ("jpg", "jpeg"):
                r = jpeg_info(f)
                return r if r else (None, None, None)
            head = f.read(64)
        s = png_size(head) or gif_size(head) or webp_size(head)
        return (s[0], s[1], None) if s else (None, None, None)
    except OSError:
        return (None, None, None)


SHOT_WORDS = ("screenshot", "screen shot", "shot", "snapshot", "capture")
SHOT_DIRS = {"shots", "screenshots"}


def image_subkind(path, name, w, h, ext, camera):
    low = name.lower()
    folders = [p.lower() for p in path.replace("\\", "/").split("/")[:-1]]
    dims = (w, h) if w and h else None
    if any(x in low for x in SHOT_WORDS) or any(f in SHOT_DIRS for f in folders):
        return "screenshot"
    if dims and dims in SOCIAL_SIZES:
        return "social"
    if dims and (dims in SCREEN_SIZES or (dims[1], dims[0]) in SCREEN_SIZES) and dims not in SOCIAL_SIZES:
        return "screenshot"
    if dims:
        aspect = float(w) / h
        if aspect >= 2.4:
            return "banner"
        if aspect <= 0.8 and h >= 800:
            return "poster"
        if abs(aspect - 1.0) < 0.05 and w <= 1024 and any(x in low or x in "/".join(folders) for x in ("icon", "logo", "favicon")):
            return "icon"
    if camera or ext == "heic":
        return "photo"
    return "image"


def version_from_name(name):
    m = re.search(r"[-_ vV](\d+(?:\.\d+){1,3}(?:[-+][0-9A-Za-z.]+)?)", os.path.splitext(name)[0] + " ")
    return m.group(1).rstrip("-.") if m else None


# --- Android binary manifest (AXML)

def _axml_strings(d, off):
    """The string pool of a binary XML file starting at chunk offset `off`."""
    _t, hdr, _size, count, _styles, flags, s_start, _st = struct.unpack("<HHIIIIII", d[off:off + 28])
    utf8 = bool(flags & 0x100)
    offs = struct.unpack("<%dI" % count, d[off + hdr: off + hdr + 4 * count])
    out = []
    base = off + s_start
    for o in offs:
        p = base + o
        if utf8:
            n = d[p]
            p += 2 if n & 0x80 else 1
            n = d[p]
            if n & 0x80:
                n = ((n & 0x7F) << 8) | d[p + 1]
                p += 2
            else:
                p += 1
            out.append(d[p:p + n].decode("utf-8", "replace"))
        else:
            n = struct.unpack("<H", d[p:p + 2])[0]
            p += 2
            if n & 0x8000:
                n = ((n & 0x7FFF) << 16) | struct.unpack("<H", d[p:p + 2])[0]
                p += 2
            out.append(d[p:p + 2 * n].decode("utf-16-le", "replace"))
    return out


def parse_axml_manifest(d):
    """{package, versionName, versionCode} from a binary AndroidManifest.xml."""
    if len(d) < 8 or struct.unpack("<H", d[:2])[0] != 0x0003:
        return {}
    pos = struct.unpack("<H", d[2:4])[0]
    strings = []
    result = {}
    while pos + 8 <= len(d):
        ctype, hdr, size = struct.unpack("<HHI", d[pos:pos + 8])
        if size < 8:
            break
        if ctype == 0x0001:
            strings = _axml_strings(d, pos)
        elif ctype == 0x0102 and strings:
            body = pos + 16
            _ns, name, _a_start, a_size, a_count = struct.unpack("<IIHHH", d[body:body + 14])
            tag = strings[name] if name < len(strings) else ""
            if tag == "manifest":
                a0 = body + 20
                for i in range(a_count):
                    ns, nm, raw, _vsize, _r0, vtype, data = struct.unpack("<IIIHBBI", d[a0 + i * 20: a0 + i * 20 + 20])
                    key = strings[nm] if nm < len(strings) else ""
                    if key in ("package", "versionName"):
                        if raw != 0xFFFFFFFF and raw < len(strings):
                            result[key] = strings[raw]
                        elif vtype == 0x03 and data < len(strings):
                            result[key] = strings[data]
                    elif key == "versionCode":
                        result[key] = data
                break
        pos += size
    return result


def apk_info(path):
    try:
        with zipfile.ZipFile(path) as z:
            return parse_axml_manifest(z.read("AndroidManifest.xml"))
    except Exception:  # noqa: BLE001
        return {}


def pdf_pages(path, size):
    if size > 24 * 1024 * 1024:
        return None
    try:
        with open(path, "rb") as f:
            data = f.read()
        n = len(re.findall(rb"/Type\s*/Page(?![s\w])", data))
        return n or None
    except OSError:
        return None


# ---------------------------------------------------------------------------- tools: ffprobe, thumbnails

_tool_cache = {}


def find_tool(name):
    if name in _tool_cache:
        return _tool_cache[name]
    p = shutil.which(name)
    if not p:
        for d in (os.path.join(home_dir(), ".local", "bin"), "/opt/homebrew/bin", "/usr/local/bin"):
            c = os.path.join(d, name)
            if os.path.isfile(c) and os.access(c, os.X_OK):
                p = c
                break
    _tool_cache[name] = p
    return p


def run(cmd, timeout=30):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, b""


def probe_video(path):
    ff = find_tool("ffprobe")
    if not ff:
        return {}
    rc, out = run([ff, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], 30)
    if rc != 0:
        return {}
    try:
        j = json.loads(out)
    except ValueError:
        return {}
    meta = {}
    try:
        meta["duration"] = round(float(j.get("format", {}).get("duration")), 2)
    except (TypeError, ValueError):
        pass
    for s in j.get("streams", []):
        if s.get("codec_type") == "video":
            meta["width"], meta["height"], meta["codec"] = s.get("width"), s.get("height"), s.get("codec_name")
            fr = s.get("avg_frame_rate") or s.get("r_frame_rate") or ""
            try:
                a, b = fr.split("/")
                if float(b):
                    meta["fps"] = round(float(a) / float(b), 2)
            except (ValueError, ZeroDivisionError):
                pass
            if "duration" not in meta:
                try:
                    meta["duration"] = round(float(s.get("duration")), 2)
                except (TypeError, ValueError):
                    pass
            break
    return {k: v for k, v in meta.items() if v is not None}


def _read_small(path):
    try:
        with open(path, "rb") as f:
            data = f.read(THUMB_MAX + 1)
        return data if 0 < len(data) <= THUMB_MAX else None
    except OSError:
        return None


def _tmp(suffix):
    fd, p = tempfile.mkstemp(prefix="daytrail-", suffix=suffix)
    os.close(fd)
    return p


def make_thumb(path, kind, ext, duration):
    """A JPEG of at most 320 px and 60 kB, or None."""
    if kind not in ("image", "video", "document"):
        return None
    if kind == "document" and ext != "pdf":
        return None
    mac = sys.platform == "darwin"
    out = _tmp(".jpg")
    try:
        sizes = (320, 240, 160)
        for px in sizes:
            ok = False
            if mac and find_tool("sips") and kind == "image" and ext != "svg":
                ok = run([find_tool("sips"), "-s", "format", "jpeg", "-s", "formatOptions", "60", "-Z", str(px), path,
                          "--out", out], 30)[0] == 0
            elif mac and find_tool("qlmanage") and (kind == "video" or ext == "pdf" or ext == "svg"):
                d = tempfile.mkdtemp(prefix="daytrail-ql-")
                try:
                    run(["qlmanage", "-t", "-s", str(px), "-o", d, path], 30)
                    pngs = [os.path.join(d, x) for x in os.listdir(d)]
                    if pngs and find_tool("sips"):
                        ok = run([find_tool("sips"), "-s", "format", "jpeg", "-s", "formatOptions", "60", "-Z", str(px),
                                  pngs[0], "--out", out], 30)[0] == 0
                finally:
                    shutil.rmtree(d, ignore_errors=True)
            if not ok and ext == "pdf" and find_tool("pdftoppm"):
                base = out[:-4]
                ok = run([find_tool("pdftoppm"), "-jpeg", "-jpegopt", "quality=60", "-scale-to", str(px), "-f", "1", "-l", "1",
                          "-singlefile", path, base], 30)[0] == 0
            elif not ok and find_tool("ffmpeg") and kind in ("image", "video") and ext != "svg":
                cmd = [find_tool("ffmpeg"), "-v", "error", "-y"]
                if kind == "video":
                    cmd += ["-ss", "%.2f" % (duration * 0.2 if duration else (0.0 if duration == 0.0 else 1.0))]
                scale = "scale='min(%d,iw)':'min(%d,ih)':force_original_aspect_ratio=decrease" % (px, px)
                cmd += ["-i", path, "-vf", scale, "-frames:v", "1", "-q:v", str(5 + 4 * sizes.index(px)), out]
                ok = run(cmd, 60)[0] == 0
            if ok:
                data = _read_small(out)
                if data:
                    return data
            if kind == "video" and not ok:
                duration = 0.0                    # a very short clip: take the first frame instead
        return None
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


def make_strip(path, duration):
    """4 frames side by side, each 160 px wide (a 640 px JPEG), for video hover previews."""
    ff = find_tool("ffmpeg")
    if not ff or not duration or duration < 1:
        return None
    out = _tmp(".jpg")
    try:
        cmd = [ff, "-v", "error", "-y"]
        for f in (0.1, 0.35, 0.6, 0.85):
            cmd += ["-ss", "%.2f" % (duration * f), "-i", path]
        cmd += ["-filter_complex", "[0:v]scale=160:-2[a];[1:v]scale=160:-2[b];[2:v]scale=160:-2[c];[3:v]scale=160:-2[d];"
                                   "[a][b][c][d]hstack=inputs=4", "-frames:v", "1", "-q:v", "9", out]
        if run(cmd, 90)[0] != 0:
            return None
        return _read_small(out)
    finally:
        try:
            os.unlink(out)
        except OSError:
            pass


# ---------------------------------------------------------------------------- fingerprints and bundles

def fingerprint(path, size):
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            h.update(f.read(1 << 20))
            if size > (2 << 20):
                f.seek(-(1 << 20), os.SEEK_END)
                h.update(f.read(1 << 20))
            elif size > (1 << 20):
                h.update(f.read(1 << 20))
    except OSError:
        return ""
    return "%d-%s" % (size, h.hexdigest())


def bundle_stat(path):
    """(mtime, plist_path) for a .app bundle, cheaply."""
    plist = os.path.join(path, "Contents", "Info.plist")
    try:
        m = os.stat(path).st_mtime
        try:
            m = max(m, os.stat(plist).st_mtime)
        except OSError:
            pass
        return m, plist
    except OSError:
        return None, plist


def dir_size(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for n in files:
            try:
                total += os.lstat(os.path.join(root, n)).st_size
            except OSError:
                pass
    return total


# ---------------------------------------------------------------------------- git

AGENT_RES = [
    ("claude", re.compile(r"co-authored-by:[^\n]*\bclaude|generated with[^\n]*\bclaude|noreply@anthropic\.com|\bclaude code\b", re.I)),
    ("codex", re.compile(r"co-authored-by:[^\n]*\bcodex|generated with[^\n]*\bcodex|\bcodex\b[^\n]*<[^>]*openai", re.I)),
    ("agy", re.compile(r"co-authored-by:[^\n]*\bantigravity|generated with[^\n]*\bantigravity", re.I)),
    ("gemini", re.compile(r"co-authored-by:[^\n]*\bgemini|generated with[^\n]*\bgemini", re.I)),
    ("opencode", re.compile(r"co-authored-by:[^\n]*\bopencode|generated with[^\n]*\bopencode", re.I)),
]
AUTHOR_NAME_RES = [("claude", "claude"), ("codex", "codex"), ("gemini", "gemini"), ("agy", "antigravity"), ("opencode", "opencode")]


def author_kind(author, message):
    for kind, rx in AGENT_RES:
        if rx.search(message):
            return kind
    low = (author or "").lower()
    for kind, word in AUTHOR_NAME_RES:
        if word in low:
            return kind
    return "you"


def git(repo, *args, **kw):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", repo] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=kw.get("timeout", 40), env=env)
        return r.returncode, r.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def read_head(repo):
    """(branch, sha) straight from .git files; falls back to git when the layout is unusual."""
    gitdir = os.path.join(repo, ".git")
    try:
        if os.path.isdir(gitdir):
            head = open(os.path.join(gitdir, "HEAD")).read().strip()
            if head.startswith("ref:"):
                ref = head[4:].strip()
                branch = ref.replace("refs/heads/", "", 1)
                p = os.path.join(gitdir, ref)
                if os.path.isfile(p):
                    return branch, open(p).read().strip()
                packed = os.path.join(gitdir, "packed-refs")
                if os.path.isfile(packed):
                    for line in open(packed):
                        if line.strip().endswith(" " + ref):
                            return branch, line.split()[0]
                return branch, None                    # a branch with no commits yet
            return "HEAD", head
    except OSError:
        pass
    rc, out = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    branch = out.strip() if rc == 0 else None
    rc, out = git(repo, "rev-parse", "HEAD")
    return branch, (out.strip() if rc == 0 else None)


def git_commits(repo, last_sha, since_ts, limit=200):
    """New commits (newest first, at most `limit`) with their changed files."""
    fmt = "--format=%x1e%H%x1f%at%x1f%an <%ae>%x1f%s%x1f%b%x1f"
    args = ["log", "--numstat", fmt, "-n", str(limit)]
    if last_sha:
        rc, _ = git(repo, "cat-file", "-e", last_sha + "^{commit}")
        args += ["%s..HEAD" % last_sha] if rc == 0 else ["--since=@%d" % int(since_ts)]
    else:
        args += ["--since=@%d" % int(since_ts)]
    rc, out = git(repo, *args, timeout=90)
    commits = []
    if rc != 0:
        return commits
    for chunk in out.split("\x1e"):
        if not chunk.strip():
            continue
        parts = chunk.split("\x1f")
        if len(parts) < 6:
            continue
        sha, at, author, subject, body, rest = parts[0].strip(), parts[1], parts[2], parts[3], parts[4], parts[5]
        files, ins, dele, paths = 0, 0, 0, []
        for line in rest.strip().splitlines():
            cols = line.split("\t")
            if len(cols) == 3:
                files += 1
                if cols[0].isdigit():
                    ins += int(cols[0])
                if cols[1].isdigit():
                    dele += int(cols[1])
                paths.append(cols[2])
        try:
            at = float(at)
        except ValueError:
            continue
        commits.append({"sha": sha, "at": at, "subject": subject.strip()[:300], "body": body.strip()[:2048],
                        "author_kind": author_kind(author, subject + "\n" + body), "files": files, "insertions": ins,
                        "deletions": dele, "_paths": paths})
    return commits


def git_uncommitted(repo):
    rc, out = git(repo, "diff", "HEAD", "--shortstat")
    if rc != 0 or not out.strip():
        return {"files": 0, "insertions": 0, "deletions": 0}
    f = re.search(r"(\d+) files? changed", out)
    i = re.search(r"(\d+) insertions?", out)
    d = re.search(r"(\d+) deletions?", out)
    return {"files": int(f.group(1)) if f else 0, "insertions": int(i.group(1)) if i else 0,
            "deletions": int(d.group(1)) if d else 0}


# ---------------------------------------------------------------------------- agent logs

def parse_ts(v):
    """Epoch seconds from an ISO-8601 string (any fraction, Z or offset) or a number."""
    if isinstance(v, (int, float)):
        return float(v) / (1000.0 if v > 1e11 else 1.0)
    if not isinstance(v, str):
        return None
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)(?:\.(\d+))?\s*(Z|[+-]\d\d:?\d\d)?", v)
    if not m:
        return None
    y, mo, d, h, mi, s = [int(x) for x in m.groups()[:6]]
    frac = float("0." + m.group(7)) if m.group(7) else 0.0
    off = 0
    z = m.group(8)
    if z and z != "Z":
        sign = -1 if z[0] == "-" else 1
        z = z[1:].replace(":", "")
        off = sign * (int(z[:2]) * 3600 + int(z[2:4]) * 60)
    try:
        return datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc).timestamp() - off + frac
    except ValueError:
        return None


def clean_title(text):
    return re.sub(r"\s+", " ", text or "").strip()[:200]


SKIP_PROMPT = ("<command-", "<local-command", "caveat:", "<system-reminder", "[request interrupted", "<environment_context",
               "<user_instructions", "# agents.md", "<instructions>", "<user-prompt-submit-hook")


def real_prompt(text):
    t = (text or "").strip()
    return bool(t) and not t.lower().startswith(SKIP_PROMPT)


def block_text(content):
    """Text of a message content: a string or a list of blocks (tool results are not prompts)."""
    if isinstance(content, str):
        return content
    out = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") in ("text", "input_text") and isinstance(b.get("text"), str):
            out.append(b["text"])
    return "\n".join(out)


class Session(object):
    def __init__(self, agent, key):
        self.agent, self.key, self.cwd = agent, key, ""
        self.start = self.end = None
        self.title, self.prompts, self.tokens = "", 0, 0
        self.writes = []                     # (ts, abs path)
        self.beats = set()                   # 30 s buckets in which the agent was active

    def stamp(self, ts):
        if ts is None:
            return
        self.start = ts if self.start is None else min(self.start, ts)
        self.end = ts if self.end is None else max(self.end, ts)
        self.beats.add(int(ts // 30))

    def resolve(self, p, home):
        if not isinstance(p, str) or not p.strip():
            return None
        p = os.path.expanduser(p.strip()) if p.startswith("~") else p.strip()
        if not os.path.isabs(p):
            if not self.cwd:
                return None
            p = os.path.join(self.cwd, p)
        return os.path.normpath(p)


def parse_claude(path, home):
    s = Session("claude", os.path.splitext(os.path.basename(path))[0])
    usage = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if len(line) > 1_500_000:
                    m = re.search(r'"timestamp"\s*:\s*"([^"]+)"', line[:4000])
                    s.stamp(parse_ts(m.group(1)) if m else None)
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                ts = parse_ts(o.get("timestamp"))
                s.stamp(ts)
                if not s.cwd and isinstance(o.get("cwd"), str):
                    s.cwd = o["cwd"]
                if o.get("sessionId") and s.key != o["sessionId"] and not o.get("isSidechain"):
                    s.key = str(o["sessionId"])
                msg = o.get("message") if isinstance(o.get("message"), dict) else {}
                if o.get("type") == "user" and not o.get("isMeta"):
                    text = block_text(msg.get("content"))
                    if real_prompt(text):
                        s.prompts += 1
                        if not s.title:
                            s.title = clean_title(text)
                elif o.get("type") == "assistant":
                    u = msg.get("usage")
                    if isinstance(u, dict):
                        usage[msg.get("id") or len(usage)] = (u.get("input_tokens") or 0) + (u.get("output_tokens") or 0)
                    for b in msg.get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
                            inp = b.get("input") or {}
                            p = s.resolve(inp.get("file_path") or inp.get("notebook_path"), home)
                            if p and ts is not None:
                                s.writes.append((ts, p))
    except OSError:
        return None
    s.tokens = sum(usage.values()) or None
    return s if s.start is not None else None


PATCH_RE = re.compile(r"\*\*\* (?:Add|Update|Delete) File: (.+)|\*\*\* Move to: (.+)")


def _strings(o, depth=0):
    if depth > 6:
        return
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            for x in _strings(v, depth + 1):
                yield x
    elif isinstance(o, list):
        for v in o:
            for x in _strings(v, depth + 1):
                yield x


def parse_codex(path, home):
    s = Session("codex", os.path.splitext(os.path.basename(path))[0].replace("rollout-", "")[-36:])
    seen_a = seen_b = 0
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if len(line) > 1_500_000:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                ts = parse_ts(o.get("timestamp"))
                s.stamp(ts)
                p = o.get("payload") if isinstance(o.get("payload"), dict) else o
                typ = o.get("type")
                if typ == "session_meta":
                    if p.get("id"):
                        s.key = str(p["id"])
                    if isinstance(p.get("cwd"), str):
                        s.cwd = s.cwd or p["cwd"]
                    s.stamp(parse_ts(p.get("timestamp")))
                elif typ == "turn_context" and not s.cwd and isinstance(p.get("cwd"), str):
                    s.cwd = p["cwd"]
                elif typ == "response_item" and p.get("type") == "message" and p.get("role") == "user":
                    text = block_text(p.get("content"))
                    if real_prompt(text):
                        seen_a += 1
                        if not s.title:
                            s.title = clean_title(text)
                elif typ == "event_msg" and p.get("type") == "user_message":
                    text = p.get("message") or ""
                    if real_prompt(text):
                        seen_b += 1
                        if not s.title:
                            s.title = clean_title(text)
                elif typ == "response_item" and p.get("type") in ("function_call", "custom_tool_call", "local_shell_call"):
                    raw = p.get("arguments") if p.get("arguments") is not None else p.get("input")
                    texts = [raw] if isinstance(raw, str) else []
                    if isinstance(raw, str):
                        try:
                            texts = list(_strings(json.loads(raw)))
                        except ValueError:
                            pass
                    elif raw is not None:
                        texts = list(_strings(raw))
                    for t in texts:
                        for m in PATCH_RE.finditer(t):
                            rp = s.resolve((m.group(1) or m.group(2) or "").strip(), home)
                            if rp and ts is not None:
                                s.writes.append((ts, rp))
                    if isinstance(raw, str):
                        try:
                            j = json.loads(raw)
                            if isinstance(j, dict):
                                for k in ("path", "file_path", "filename"):
                                    rp = s.resolve(j.get(k), home)
                                    if rp and ts is not None:
                                        s.writes.append((ts, rp))
                        except ValueError:
                            pass
    except OSError:
        return None
    s.prompts = max(seen_a, seen_b)
    return s if s.start is not None else None


def parse_gemini(path, home):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            j = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(j, dict):
        return None
    s = Session("gemini", str(j.get("sessionId") or os.path.splitext(os.path.basename(path))[0]))
    s.stamp(parse_ts(j.get("startTime")))
    s.stamp(parse_ts(j.get("lastUpdated")))
    for m in j.get("messages") or []:
        if not isinstance(m, dict):
            continue
        ts = parse_ts(m.get("timestamp"))
        s.stamp(ts)
        if m.get("type") == "user":
            text = block_text(m.get("content")) if not isinstance(m.get("content"), str) else m["content"]
            if real_prompt(text):
                s.prompts += 1
                if not s.title:
                    s.title = clean_title(text)
        for tc in m.get("toolCalls") or []:
            args = tc.get("args") if isinstance(tc, dict) else None
            if isinstance(args, dict):
                for k in ("file_path", "absolute_path", "path"):
                    rp = s.resolve(args.get(k), home)
                    if rp and ts is not None:
                        s.writes.append((ts, rp))
    return s if s.start is not None else None


def list_logs(home, since):
    """(parser, path) for agent log files modified at or after `since`."""
    out = []

    def recent(p):
        try:
            return os.stat(p).st_mtime >= since
        except OSError:
            return False

    base = os.path.join(home, ".claude", "projects")
    if os.path.isdir(base):
        for d in os.listdir(base):
            dd = os.path.join(base, d)
            if os.path.isdir(dd):
                for n in os.listdir(dd):
                    if n.endswith(".jsonl") and recent(os.path.join(dd, n)):
                        out.append((parse_claude, os.path.join(dd, n)))
    base = os.path.join(home, ".codex", "sessions")
    if os.path.isdir(base):
        for root, _dirs, files in os.walk(base):
            for n in files:
                if n.startswith("rollout-") and n.endswith(".jsonl") and recent(os.path.join(root, n)):
                    out.append((parse_codex, os.path.join(root, n)))
    base = os.path.join(home, ".gemini", "tmp")
    if os.path.isdir(base):
        for d in os.listdir(base):
            cd = os.path.join(base, d, "chats")
            if os.path.isdir(cd):
                for n in os.listdir(cd):
                    if n.endswith(".json") and recent(os.path.join(cd, n)):
                        out.append((parse_gemini, os.path.join(cd, n)))
    return out


def read_agent_sessions(home, since):
    sessions = []
    for parser, p in list_logs(home, since):
        try:
            s = parser(p, home)
        except Exception:  # noqa: BLE001
            s = None
        if s:
            sessions.append(s)
    return sessions


# ---------------------------------------------------------------------------- projects

class Projects(object):
    """Maps a file to its project: the top-level folder of a root; a git repo one level deeper is its own project."""

    def __init__(self, roots):
        self.roots = [r.rstrip("/") for r in roots]
        self.cache = {}

    def root_of(self, path):
        for r in self.roots:
            if path == r or path.startswith(r + "/"):
                return r
        return None

    def of(self, path):
        """(name, abs project dir) or ("", root) for loose files; None when outside the roots."""
        r = self.root_of(path)
        if r is None:
            return None
        parts = path[len(r):].strip("/").split("/")
        if len(parts) <= 1:
            return ("", r)
        top = os.path.join(r, parts[0])
        key = (top, parts[1] if len(parts) > 2 else "")
        if key in self.cache:
            return self.cache[key]
        res = (parts[0], top)
        if not os.path.exists(os.path.join(top, ".git")) and len(parts) > 2:
            sub = os.path.join(top, parts[1])
            if os.path.exists(os.path.join(sub, ".git")):
                res = (parts[1], sub)
        self.cache[key] = res
        return res

    def of_dir(self, path):
        """Like of(), for a folder (a session's working directory) rather than a file."""
        return self.of(path.rstrip("/") + "/_")

    @staticmethod
    def is_git(path):
        return os.path.exists(os.path.join(path, ".git"))


# ---------------------------------------------------------------------------- walking

def ignored(name, rel, patterns):
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p) for p in patterns)


def walk(roots, patterns, unreadable):
    """Yield (path, size, mtime, birth, is_bundle) for files and .app bundles. Never follows symlinks."""
    for root in roots:
        stack = [root]
        while stack:
            d = stack.pop()
            try:
                it = os.scandir(d)
            except OSError:
                unreadable.append(d)
                continue
            with it:
                for e in it:
                    try:
                        name = e.name
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if name.endswith(".app"):
                                mt, _plist = bundle_stat(e.path)
                                if mt is not None:
                                    yield e.path, None, mt, None, True
                                continue
                            parent = os.path.basename(d)
                            if name in SKIP_DIRS or (parent, name) in SKIP_PAIRS or any(fnmatch.fnmatch(name, p) for p in SKIP_PATTERNS) \
                                    or (parent == "res" and (name.startswith("mipmap") or name.startswith("drawable"))):
                                continue
                            if patterns and ignored(name, os.path.relpath(e.path, root), patterns):
                                continue
                            stack.append(e.path)
                        elif e.is_file(follow_symlinks=False):
                            if patterns and ignored(name, os.path.relpath(e.path, root), patterns):
                                continue
                            st = e.stat(follow_symlinks=False)
                            yield e.path, st.st_size, st.st_mtime, getattr(st, "st_birthtime", None), False
                    except OSError:
                        continue


def expand_root(r, home):
    r = r.strip()
    if r == "~":
        return home
    if r.startswith("~/"):
        return os.path.normpath(os.path.join(home, r[2:]))
    return os.path.normpath(r)


def kind_of(name, size):
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if name.endswith(".AppImage"):
        ext = "appimage"
    kind = KIND_OF.get(ext)
    if kind == "data" and size < DATA_MIN:
        return None, ext
    return kind, ext


def display(path, home):
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


# ---------------------------------------------------------------------------- one file -> item

def analyse(path, size, mtime, birth, is_bundle, is_new, home, projects, baseline):
    """The item dict for a file, or None when it is not an artefact (tiny image, no kind)."""
    name = os.path.basename(path)
    if is_bundle:
        kind, ext = "app", "app"
    else:
        kind, ext = kind_of(name, size)
        if kind is None:
            return None
    pr = projects.of(path)
    if pr is None:
        return None
    meta = {"ext": ext}
    subkind = ext
    low_path = path.lower()
    if kind == "image":
        if size < 4096 or "/res/mipmap" in low_path or "/res/drawable" in low_path or ".xcassets" in low_path or "/.dart_tool/" in low_path:
            return None
        w, h, camera = image_info(path, ext)
        if w and h and (w < 48 or h < 48):
            return None
        if w and h:
            meta["width"], meta["height"] = w, h
        if camera:
            meta["camera"] = camera
        subkind = image_subkind(path, name, w, h, ext, camera)
    elif kind == "video":
        if not baseline:
            meta.update(probe_video(path))
    elif kind == "app":
        subkind = ext
        if is_bundle:
            try:
                with open(bundle_stat(path)[1], "rb") as f:
                    pl = plistlib.load(f)
                meta["bundle_id"] = pl.get("CFBundleIdentifier")
                meta["version"] = pl.get("CFBundleShortVersionString") or pl.get("CFBundleVersion")
            except Exception:  # noqa: BLE001
                pass
            size = dir_size(path)
        elif ext == "apk":
            info = apk_info(path)
            if info.get("package"):
                meta["bundle_id"] = info["package"]
            if info.get("versionName"):
                meta["version"] = info["versionName"]
            if info.get("versionCode") is not None:
                meta["version_code"] = info["versionCode"]
        if not meta.get("version"):
            v = version_from_name(name)
            if v:
                meta["version"] = v
        meta = {k: v for k, v in meta.items() if v is not None}
    elif kind == "document" and ext == "pdf":
        n = pdf_pages(path, size)
        if n:
            meta["pages"] = n
    birth_ok = birth if (birth and birth > 0) else None
    made_at = birth_ok if (is_new and birth_ok) else mtime
    if is_bundle:
        fp = "%d-bundle-%s-%s" % (size, meta.get("bundle_id", ""), meta.get("version", ""))
    else:
        fp = fingerprint(path, size)
    thumb = strip = None
    if not baseline:
        thumb = make_thumb(path, kind, ext, meta.get("duration"))
        if kind == "video":
            strip = make_strip(path, meta.get("duration"))
    return {
        "path": display(path, home), "name": name, "project": pr[0], "kind": kind, "subkind": subkind, "size": size,
        "mtime": mtime, "made_at": made_at, "fingerprint": fp, "meta": meta,
        "thumb": base64.b64encode(thumb).decode() if thumb else None,
        "strip": base64.b64encode(strip).decode() if strip else None,
        "made_by": "unknown", "made_by_evidence": "", "baseline": baseline, "_abs": path,
    }


# ---------------------------------------------------------------------------- attribution

WINDOW = 600


def attribute(item, sessions_by_path, sessions, committed, use_logs, home):
    """Fill made_by / made_by_evidence / session_key for an item dict."""
    path, mtime = item["_abs"], item["mtime"]
    best = None
    if use_logs:
        for s, ts in sessions_by_path.get(path, []):
            d = abs(ts - mtime)
            if d <= WINDOW and (best is None or d < best[0]):
                best = (d, s, "wrote this file")
        if best is None:
            for s in sessions:
                if s.cwd and (path.startswith(s.cwd.rstrip("/") + "/")):
                    b = int(mtime // 30)
                    near = [x for x in range(b - WINDOW // 30, b + WINDOW // 30 + 1) if x in s.beats]
                    if near:
                        d = min(abs(x * 30 - mtime) for x in near)
                        if best is None or d < best[0]:
                            best = (d, s, "was working in this folder when it was saved")
    if best:
        s = best[1]
        item["made_by"] = s.agent
        item["session_key"] = s.key
        item["made_by_evidence"] = "%s session %s… %s" % (AGENT_LABEL.get(s.agent, s.agent), s.key[:8], best[2])
        return
    c = committed.get(path)
    if c:
        item["made_by"] = c
        item["made_by_evidence"] = ("In a git commit with no agent trailer" if c == "you"
                                    else "In a git commit with a %s trailer" % AGENT_LABEL.get(c, c))


# ---------------------------------------------------------------------------- state, config

def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    if mode:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------- the scan

def run_scan(api, trigger="cli", home=None, logf=log, workers=4):
    """One full scan. Returns the server's scan record. A scan that breaks is reported to the server as failed."""
    home = (home or home_dir()).rstrip("/")
    started = time.time()
    begin = api.post("/device/scans", {"trigger": trigger, "scanner_version": VERSION})
    try:
        return _scan(api, begin, home, started, logf, workers)
    except Exception as e:  # noqa: BLE001
        try:
            api.post("/device/scans/%d/finish" % begin["scan_id"], {"status": "failed", "error": str(e)[:300]}, timeout=20)
        except Exception:  # noqa: BLE001
            pass
        raise


def _scan(api, begin, home, started, logf, workers):
    scan_id, baseline_scan, cfg = begin["scan_id"], begin["baseline"], begin["config"]
    sp = state_path(home)
    state = load_json(sp, {})
    files = state.get("files", {})
    repos = state.get("repos", {})
    backfill = float(cfg.get("backfill_days", 30)) * 86400
    cutoff = started - backfill
    roots = []
    for r in cfg.get("roots") or ["~/Desktop"]:
        p = expand_root(r, home)
        if os.path.isdir(p):
            roots.append(p)
        else:
            logf("skipping %s: not a folder" % r)
    projects = Projects(roots)
    patterns = [p for p in (cfg.get("ignore") or []) if p]
    unreadable = []
    seen_paths = set()
    new_files = []                                   # (path, size, mtime, birth, is_bundle, is_new)
    touched = {}                                     # project dir -> [mtimes]
    total_seen = 0
    for path, size, mtime, birth, is_bundle in walk(roots, patterns, unreadable):
        total_seen += 1
        seen_paths.add(path)
        old = files.get(path)
        if old is not None and old[1] == mtime and (is_bundle or old[0] == size):
            continue
        new_files.append((path, size, mtime, birth, is_bundle, old is None))
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        if ext not in NO_TOUCH_EXT and (not baseline_scan or mtime >= cutoff):
            pr = projects.of(path)
            if pr and pr[0]:
                touched.setdefault(pr[1], []).append(mtime)
    removed = [p for p in files if p not in seen_paths and not any(p.startswith(u + "/") for u in unreadable)
               and any(p.startswith(r + "/") for r in roots) and files[p][3]]
    logf("walked %d files, %d new or changed, %d gone" % (total_seen, len(new_files), len(removed)))

    # coding agents' own logs: what they wrote, and the sessions themselves
    sessions = []
    sessions_by_path = {}
    if cfg.get("read_agent_logs", True):
        since = (cutoff if baseline_scan else float(state.get("last_scan_started", cutoff)) - 3600)
        sessions = read_agent_sessions(home, since)
        for s in sessions:
            for ts, p in s.writes:
                sessions_by_path.setdefault(p, []).append((s, ts))
        logf("read %d agent session(s)" % len(sessions))

    # git: new commits per repository
    commits, committed, project_rows = [], {}, {}
    state_dirty = {}
    pdirs = set(touched)
    for s in sessions:
        pr = projects.of_dir(s.cwd) if s.cwd else None
        if pr and pr[0]:
            pdirs.add(pr[1])
    for path, size, mtime, birth, is_bundle, is_new in new_files:
        pr = projects.of(path)
        if pr and pr[0]:
            pdirs.add(pr[1])
    for r in roots:                                   # every git project at the top (or one below) gets checked cheaply
        try:
            tops = sorted(os.listdir(r))
        except OSError:
            continue
        for t in tops:
            top = os.path.join(r, t)
            if t in SKIP_DIRS or not os.path.isdir(top) or os.path.islink(top):
                continue
            if Projects.is_git(top):
                pdirs.add(top)
            else:
                try:
                    for sub in os.listdir(top):
                        sp2 = os.path.join(top, sub)
                        if sub not in SKIP_DIRS and os.path.isdir(sp2) and not os.path.islink(sp2) and Projects.is_git(sp2):
                            pdirs.add(sp2)
                except OSError:
                    pass
    for pdir in sorted(pdirs):
        pr = projects.of_dir(pdir)
        name = pr[0] if pr else os.path.basename(pdir)
        row = {"name": name, "path": display(pdir, home), "is_git": Projects.is_git(pdir), "touched": [int(m) for m in touched.get(pdir, [])][:5000]}
        if row["is_git"]:
            branch, head = read_head(pdir)
            row["branch"] = branch
            last = repos.get(pdir, {})
            if head and head != last.get("sha"):
                cs = git_commits(pdir, last.get("sha"), cutoff if not last.get("sha") else started - 7 * 86400)
                for c in cs:
                    for rel in c.pop("_paths"):
                        committed[os.path.join(pdir, rel)] = c["author_kind"]
                    c["project"] = name
                    commits.append(c)
                last = {"sha": head}
            if touched.get(pdir) or last.get("dirty") or pdir not in repos:
                unc = git_uncommitted(pdir)
                row["uncommitted"] = unc
                last["dirty"] = bool(unc["files"])
            repos[pdir] = last
        project_rows[pdir] = row
    # agent trailers on a commit also tell us who made an agent-less artefact only when commits are new; fine.

    # analyse new/changed files (fingerprint, metadata, thumbnails) in a small thread pool
    items, skipped = [], []
    to_state = {}

    def work(rec):
        path, size, mtime, birth, is_bundle, is_new = rec
        made = birth if (is_new and birth and birth > 0) else mtime
        is_base = bool(baseline_scan and made < cutoff)
        try:
            return rec, analyse(path, size, mtime, birth, is_bundle, is_new, home, projects, is_base)
        except Exception as e:  # noqa: BLE001
            return rec, ("error", str(e))

    cands = [r for r in new_files if r[4] or kind_of(os.path.basename(r[0]), r[1])[0]]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for rec, it in pool.map(work, cands):
            path, size, mtime, birth, is_bundle, is_new = rec
            if isinstance(it, tuple) or it is None:
                to_state[path] = [size or 0, mtime, "", "", ""]
                continue
            items.append(it)
            to_state[path] = [it["size"], mtime, it["fingerprint"], it["kind"], ""]
    for path, size, mtime, birth, is_bundle, is_new in new_files:
        to_state.setdefault(path, [size or 0, mtime, "", "", ""])

    use_logs = bool(cfg.get("read_agent_logs", True))
    for it in items:
        if it["made_by"] == "unknown":
            attribute(it, sessions_by_path, sessions, committed, use_logs, home)
        it["made_by"] = it["made_by"] if it["made_by"] else "unknown"
        to_state[it["_abs"]][4] = it["made_by"]

    # items we already know as "unknown" that a new commit now explains
    attributions = []
    for path, rec in files.items():
        if len(rec) > 4 and rec[3] and rec[4] == "unknown" and path in committed and path not in to_state:
            c = committed[path]
            attributions.append({"path": display(path, home), "made_by": c,
                                 "made_by_evidence": "In a git commit with no agent trailer" if c == "you"
                                 else "In a git commit with a %s trailer" % AGENT_LABEL.get(c, c)})
            rec[4] = c

    # sessions to send: inside the roots, or writing files there
    out_sessions = []
    for s in sessions:
        pr = projects.of_dir(s.cwd) if s.cwd else None
        inside = [display(p, home) for p in sorted({p for _t, p in s.writes}) if projects.of(p)]
        if pr is None and not inside:
            continue
        pname = pr[0] if pr and pr[0] else None
        if not pname and inside:
            first = projects.of(os.path.expanduser(inside[0]) if inside[0].startswith("~") else inside[0])
            pname = first[0] if first and first[0] else None
        out_sessions.append({"agent": s.agent, "session_key": s.key, "cwd": display(s.cwd, home) if s.cwd else "",
                             "project": pname, "started_at": s.start, "ended_at": s.end, "title": s.title,
                             "prompts": s.prompts, "files_written": inside[:300], "tokens": s.tokens})
        if pname and pr:
            row = project_rows.get(pr[1]) or project_rows.setdefault(pr[1], {"name": pr[0], "path": display(pr[1], home),
                                                                              "is_git": Projects.is_git(pr[1]), "touched": []})

    # send
    seen_sent = [0]

    def send(**part):
        body = {"items": [], "removed": [], "projects": [], "commits": [], "sessions": [], "attributions": [], "seen": total_seen}
        body.update(part)
        api.post("/device/scans/%d/batch" % scan_id, body, timeout=300)

    for it in items:
        it.pop("_abs", None)
    for i in range(0, len(project_rows), 200):
        send(projects=list(project_rows.values())[i:i + 200])
    for i in range(0, len(commits), 300):
        send(commits=commits[i:i + 300])
    for i in range(0, len(out_sessions), 200):
        send(sessions=out_sessions[i:i + 200])
    for i in range(0, len(attributions), 500):
        send(attributions=attributions[i:i + 500])
    batch, size_b = [], 0
    for it in items:
        sz = len(it.get("thumb") or "") + len(it.get("strip") or "") + 600
        if batch and (len(batch) >= BATCH_ITEMS or size_b + sz > BATCH_BYTES):
            send(items=batch)
            batch, size_b = [], 0
        batch.append(it)
        size_b += sz
    if batch:
        send(items=batch)
    removed_disp = [display(p, home) for p in removed]
    for i in range(0, len(removed_disp), 2000):
        send(removed=removed_disp[i:i + 2000])
    res = api.post("/device/scans/%d/finish" % scan_id, {"status": "done", "seen": total_seen})

    # state is saved only after the server has everything
    for p in removed:
        files.pop(p, None)
    files.update(to_state)
    save_json(sp, {"version": 1, "last_scan_started": started, "files": files, "repos": repos})
    logf("scan %d done in %.1fs: %s" % (scan_id, time.time() - started, json.dumps(res["scan"]["counts"])))
    return res["scan"]


def safe_scan(api, trigger, home=None):
    try:
        return run_scan(api, trigger, home)
    except Exception as e:  # noqa: BLE001
        log("scan failed: %s" % e)
        return None


# ---------------------------------------------------------------------------- daemon

def daemon(api, home=None, stop=None, poll_wait=25):
    """Long-poll the server; scan when asked or when the schedule says so. Reconnects with backoff."""
    stop = stop or threading.Event()
    backoff = 2
    log("daytrail-scan %s waiting for scans from %s" % (VERSION, api.server))
    while not stop.is_set():
        try:
            st = api.get("/device/poll?wait=%d&v=%s" % (poll_wait, VERSION), timeout=poll_wait + 20)
            backoff = 2
            if st.get("scan"):
                try:
                    run_scan(api, st.get("trigger") or "schedule", home)
                except ApiError as e:
                    log("scan refused: %s" % e)
                    stop.wait(30)
                except Exception as e:  # noqa: BLE001
                    log("scan failed: %s" % e)
                    stop.wait(30)
        except ApiError as e:
            log("server said %s" % e)
            stop.wait(min(60, backoff))
            backoff = min(60, backoff * 2)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log("can't reach the server (%s); retrying in %ds" % (e, backoff))
            stop.wait(backoff)
            backoff = min(60, backoff * 2)


# ---------------------------------------------------------------------------- service

LAUNCHD_LABEL = "com.openvibes.daytrail.scanner"


def service_paths(home):
    return {
        "systemd": os.path.join(home, ".config", "systemd", "user", "daytrail-scanner.service"),
        "launchd": os.path.join(home, "Library", "LaunchAgents", LAUNCHD_LABEL + ".plist"),
        "log": os.path.join(home, ".local", "state", "daytrail", "scanner.log"),
    }


def install_service(home=None, mac=None, execute=True, script=None):
    """Write the user service for this OS and start it. Returns a list of what was done."""
    home = home or home_dir()
    mac = (sys.platform == "darwin") if mac is None else mac
    script = os.path.abspath(script or sys.argv[0] or __file__)
    paths = service_paths(home)
    done = []
    os.makedirs(os.path.dirname(paths["log"]), exist_ok=True)
    if mac:
        plist = {"Label": LAUNCHD_LABEL, "ProgramArguments": [sys.executable, script, "daemon"], "RunAtLoad": True,
                 "KeepAlive": True, "StandardOutPath": paths["log"], "StandardErrorPath": paths["log"],
                 "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:" + os.path.join(home, ".local", "bin")}}
        os.makedirs(os.path.dirname(paths["launchd"]), exist_ok=True)
        with open(paths["launchd"], "wb") as f:
            plistlib.dump(plist, f)
        done.append("wrote " + paths["launchd"])
        if execute:
            uid = str(os.getuid())
            run(["launchctl", "bootout", "gui/" + uid + "/" + LAUNCHD_LABEL], 20)
            rc, _ = run(["launchctl", "bootstrap", "gui/" + uid, paths["launchd"]], 20)
            if rc != 0:
                rc, _ = run(["launchctl", "load", "-w", paths["launchd"]], 20)
            done.append("started it with launchctl" if rc == 0 else "could not start it; run: launchctl load -w " + paths["launchd"])
    else:
        unit = ("[Unit]\nDescription=Daytrail scanner\nAfter=network-online.target\n\n[Service]\n"
                "ExecStart=%s %s daemon\nRestart=always\nRestartSec=10\nEnvironment=PYTHONUNBUFFERED=1\n\n"
                "[Install]\nWantedBy=default.target\n" % (sys.executable, script))
        os.makedirs(os.path.dirname(paths["systemd"]), exist_ok=True)
        with open(paths["systemd"], "w") as f:
            f.write(unit)
        done.append("wrote " + paths["systemd"])
        if execute:
            run(["systemctl", "--user", "daemon-reload"], 30)
            rc, _ = run(["systemctl", "--user", "enable", "--now", "daytrail-scanner.service"], 30)
            done.append("enabled and started daytrail-scanner.service" if rc == 0 else
                        "could not start it; run: systemctl --user enable --now daytrail-scanner.service")
            rc, _ = run(["loginctl", "enable-linger", os.environ.get("USER", "")], 20) if os.environ.get("USER") else (1, b"")
            if rc == 0:
                done.append("enabled lingering so it keeps running after you log out")
    return done


def uninstall_service(home=None, mac=None, execute=True):
    home = home or home_dir()
    mac = (sys.platform == "darwin") if mac is None else mac
    paths = service_paths(home)
    done = []
    if mac:
        if execute:
            run(["launchctl", "bootout", "gui/%d/%s" % (os.getuid(), LAUNCHD_LABEL)], 20)
        if os.path.exists(paths["launchd"]):
            os.unlink(paths["launchd"])
            done.append("removed " + paths["launchd"])
    else:
        if execute:
            run(["systemctl", "--user", "disable", "--now", "daytrail-scanner.service"], 30)
        if os.path.exists(paths["systemd"]):
            os.unlink(paths["systemd"])
            done.append("removed " + paths["systemd"])
            if execute:
                run(["systemctl", "--user", "daemon-reload"], 30)
    return done or ["nothing to remove"]


# ---------------------------------------------------------------------------- CLI

def load_api(home=None):
    cfg = load_json(config_path(home), None)
    if not cfg or not cfg.get("server") or not cfg.get("key"):
        print("Not set up yet. Run: daytrail-scan login <server> --key dtk_...", file=sys.stderr)
        return None
    return Api(cfg["server"], cfg["key"])


def main(argv=None):
    p = argparse.ArgumentParser(prog="daytrail-scan", description="Daytrail scanner. Every day leaves a trail.")
    sub = p.add_subparsers(dest="cmd")
    lg = sub.add_parser("login", help="save the server address and this computer's scanner key")
    lg.add_argument("server")
    lg.add_argument("--key", required=True)
    o = sub.add_parser("once", help="scan now and exit")
    o.add_argument("--trigger", default="cli", choices=("cli", "button", "schedule", "first"))
    sub.add_parser("daemon", help="wait for scan requests and the schedule")
    sub.add_parser("status", help="show the setup and the last scan")
    sub.add_parser("install-service", help="start the daemon at login (no sudo)")
    sub.add_parser("uninstall-service", help="remove that service")
    a = p.parse_args(argv)
    if not a.cmd:
        p.print_help()
        return 0
    if a.cmd == "login":
        server = a.server if "://" in a.server else "http://" + a.server
        api = Api(server, a.key)
        try:
            cfg = api.get("/device/config")
        except (ApiError, urllib.error.URLError, OSError) as e:
            print("Could not sign in to %s: %s" % (server, e), file=sys.stderr)
            return 1
        save_json(config_path(), {"server": server.rstrip("/"), "key": a.key, "device": cfg.get("name")}, 0o600)
        print("Signed in as the computer '%s' on %s. Saved %s (private)." % (cfg.get("name"), server, config_path()))
        print("Next: daytrail-scan install-service   (or daytrail-scan once)")
        return 0
    if a.cmd == "install-service":
        for line in install_service():
            print(line)
        return 0
    if a.cmd == "uninstall-service":
        for line in uninstall_service():
            print(line)
        return 0
    api = load_api()
    if api is None:
        return 1
    if a.cmd == "status":
        cfg = load_json(config_path(), {})
        st = load_json(state_path(), {})
        print("server:      %s" % cfg.get("server"))
        print("computer:    %s" % cfg.get("device"))
        print("last scan:   %s" % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st["last_scan_started"])) if st.get("last_scan_started") else "never"))
        print("files known: %d" % len(st.get("files", {})))
        try:
            c = api.get("/device/config", timeout=10)
            print("server says: reachable; watching %s every %s h (%s)" % (", ".join(c["roots"]), c["auto_every_hours"],
                                                                         "enabled" if c["enabled"] else "paused"))
        except Exception as e:  # noqa: BLE001
            print("server says: unreachable (%s)" % e)
        return 0
    if a.cmd == "once":
        try:
            run_scan(api, a.trigger)
            return 0
        except Exception as e:  # noqa: BLE001
            print("scan failed: %s" % e, file=sys.stderr)
            return 1
    if a.cmd == "daemon":
        stop = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        daemon(api, stop=stop)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
