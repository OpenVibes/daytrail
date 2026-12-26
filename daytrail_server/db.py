"""SQLite storage: one file in the data volume, WAL mode, a connection per thread, a schema version row.

Thumbnails are files beside it (`thumbs/<id>.jpg`, `thumbs/<id>.strip.jpg`).
Timestamps are REAL Unix seconds; `day` columns are local `YYYY-MM-DD` strings in DAYTRAIL_TZ.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from .notify import init_outbox

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  password TEXT,
  role TEXT NOT NULL DEFAULT 'member',            -- owner | member
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS devices(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  os TEXT NOT NULL DEFAULT 'other',               -- mac | linux | other
  roots TEXT NOT NULL DEFAULT '["~/Desktop"]',
  ignore TEXT NOT NULL DEFAULT '[]',              -- extra glob patterns
  read_agent_logs INTEGER NOT NULL DEFAULT 1,
  backfill_days INTEGER NOT NULL DEFAULT 30,
  scanner_version TEXT,
  last_seen REAL,
  last_scan_id INTEGER,
  scan_requested_at REAL,
  scan_wait_until REAL,
  auto_every_hours REAL NOT NULL DEFAULT 3,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                             -- session | key
  name TEXT NOT NULL DEFAULT '',
  prefix TEXT NOT NULL,
  hash TEXT UNIQUE NOT NULL,
  scope TEXT NOT NULL DEFAULT 'full',             -- full | read | scanner
  device_id INTEGER REFERENCES devices(id) ON DELETE CASCADE,
  created_at REAL NOT NULL, last_used_at REAL, expires_at REAL
);

CREATE TABLE IF NOT EXISTS scans(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  trigger TEXT NOT NULL DEFAULT 'schedule',
  started_at REAL NOT NULL,
  finished_at REAL,
  status TEXT NOT NULL DEFAULT 'running',         -- running | done | failed
  counts TEXT NOT NULL DEFAULT '{}',
  error TEXT,
  baseline INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS scans_device ON scans(device_id, id);

CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  name TEXT NOT NULL,
  project TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  subkind TEXT NOT NULL DEFAULT '',
  size INTEGER NOT NULL DEFAULT 0,
  mtime REAL NOT NULL,
  made_at REAL NOT NULL,
  day TEXT NOT NULL,
  fingerprint TEXT NOT NULL DEFAULT '',
  meta TEXT NOT NULL DEFAULT '{}',
  has_thumb INTEGER NOT NULL DEFAULT 0,
  has_strip INTEGER NOT NULL DEFAULT 0,
  made_by TEXT NOT NULL DEFAULT 'unknown',
  made_by_evidence TEXT NOT NULL DEFAULT '',
  session_key TEXT,
  caption TEXT,
  first_scan_id INTEGER,
  last_scan_id INTEGER,
  removed_at REAL,
  hidden INTEGER NOT NULL DEFAULT 0,
  baseline INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  UNIQUE(device_id, path)
);
CREATE INDEX IF NOT EXISTS items_day ON items(day);
CREATE INDEX IF NOT EXISTS items_made ON items(made_at);
CREATE INDEX IF NOT EXISTS items_fp ON items(device_id, fingerprint);
CREATE INDEX IF NOT EXISTS items_project ON items(project);

CREATE TABLE IF NOT EXISTS changes(
  scan_id INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
  item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  type TEXT NOT NULL,                             -- added | changed | removed
  at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS changes_scan ON changes(scan_id);
CREATE INDEX IF NOT EXISTS changes_item ON changes(item_id);

CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  path TEXT NOT NULL,
  is_git INTEGER NOT NULL DEFAULT 0,
  branch TEXT,
  uncommitted TEXT,
  first_seen REAL NOT NULL,
  last_active REAL,
  summary TEXT NOT NULL DEFAULT '',
  UNIQUE(device_id, name)
);

CREATE TABLE IF NOT EXISTS project_days(
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  day TEXT NOT NULL,
  files_touched INTEGER NOT NULL DEFAULT 0,
  lines_added INTEGER NOT NULL DEFAULT 0,
  lines_removed INTEGER NOT NULL DEFAULT 0,
  commits INTEGER NOT NULL DEFAULT 0,
  artefacts INTEGER NOT NULL DEFAULT 0,
  summary TEXT NOT NULL DEFAULT '',
  summary_stale INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY(project_id, day)
);
CREATE INDEX IF NOT EXISTS project_days_day ON project_days(day);

CREATE TABLE IF NOT EXISTS commits(
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
  sha TEXT NOT NULL,
  at REAL NOT NULL,
  day TEXT NOT NULL,
  subject TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  author_kind TEXT NOT NULL DEFAULT 'you',
  files INTEGER NOT NULL DEFAULT 0,
  insertions INTEGER NOT NULL DEFAULT 0,
  deletions INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(device_id, sha)
);
CREATE INDEX IF NOT EXISTS commits_day ON commits(day);
CREATE INDEX IF NOT EXISTS commits_project ON commits(project_id, day);

CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  agent TEXT NOT NULL,
  session_key TEXT NOT NULL,
  cwd TEXT NOT NULL DEFAULT '',
  project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
  started_at REAL NOT NULL,
  ended_at REAL NOT NULL,
  day TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  prompts INTEGER NOT NULL DEFAULT 0,
  files_written TEXT NOT NULL DEFAULT '[]',
  tokens INTEGER,
  UNIQUE(device_id, agent, session_key)
);
CREATE INDEX IF NOT EXISTS sessions_day ON sessions(day);

CREATE TABLE IF NOT EXISTS entries(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  day TEXT NOT NULL,
  at REAL NOT NULL,
  title TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '',
  project TEXT,
  paths TEXT NOT NULL DEFAULT '[]',
  by TEXT NOT NULL DEFAULT 'you',
  deleted_at REAL
);
CREATE INDEX IF NOT EXISTS entries_day ON entries(day);

CREATE TABLE IF NOT EXISTS days(
  day TEXT PRIMARY KEY,
  headline TEXT NOT NULL DEFAULT '',
  story TEXT NOT NULL DEFAULT '',
  highlights TEXT NOT NULL DEFAULT '[]',
  stats TEXT NOT NULL DEFAULT '{}',
  model TEXT,
  generated_at REAL,
  stale INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  t REAL NOT NULL,
  who TEXT NOT NULL,
  via TEXT NOT NULL,                              -- web | api | mcp | cli | daytrail
  action TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '{}',
  undo TEXT,                                      -- JSON recipe, null when it can't be undone
  undone_at REAL
);
"""

# Columns that came after 0.1.0: (table, column, type). They may be null, so an older version can still open the file.
ADDED = [("items", "updated_at", "REAL"), ("entries", "updated_at", "REAL"), ("devices", "updated_at", "REAL"),
         ("activity", "object", "TEXT"), ("activity", "title", "TEXT")]


class TrailError(Exception):
    status = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class Invalid(TrailError):
    status = 400


class Unauthorized(TrailError):
    status = 401


class Forbidden(TrailError):
    status = 403


class NotFound(TrailError):
    status = 404


class Conflict(TrailError):
    status = 409


class TooMany(TrailError):
    status = 429


@dataclass(frozen=True)
class Actor:
    """Who made a change: a person's name or an API key's name, and how (web, api, mcp, cli, daytrail)."""

    who: str
    via: str


SYSTEM = Actor("Daytrail", "daytrail")


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def jload(v: Any, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def jdump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._local = threading.local()
        c = sqlite3.connect(self.path, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        init_outbox(c)
        c.execute("BEGIN IMMEDIATE")
        version = c.execute("SELECT version FROM schema_version").fetchone()
        if version is None:
            c.execute("INSERT INTO schema_version(version) VALUES(?)", (SCHEMA_VERSION,))
        elif version[0] == 1:
            c.execute("ALTER TABLE devices ADD COLUMN scan_wait_until REAL")
            c.execute("UPDATE devices SET scan_wait_until=scan_requested_at+120 "
                      "WHERE last_seen>scan_requested_at-90")
            c.execute("UPDATE devices SET scan_wait_until=(SELECT MAX(started_at)+120 FROM scans "
                      "WHERE device_id=devices.id AND status='running') WHERE scan_requested_at IS NULL")
            c.execute("UPDATE days SET stale=1 WHERE model='template' OR LENGTH(headline)>70")
            c.execute("UPDATE schema_version SET version=?", (SCHEMA_VERSION,))
        for table, column, kind in ADDED:
            if column not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        # What scans changed before the column was there, or while an older version ran.
        c.execute("UPDATE items SET updated_at=s.at FROM (SELECT item_id, MAX(at) AS at FROM changes GROUP BY item_id) s "
                  "WHERE s.item_id=items.id AND s.at>COALESCE(items.updated_at, items.created_at)")
        for table in ("items", "entries", "devices"):                       # and what the log says was edited
            c.execute(f"UPDATE {table} SET updated_at=s.at FROM (SELECT json_extract(undo, '$.id') AS id, "
                      "MAX(max(t, COALESCE(undone_at, 0))) AS at FROM activity WHERE action!='entry.add' AND undo IS NOT NULL "
                      f"AND json_extract(undo, '$.table')=? GROUP BY 1) s WHERE s.id={table}.id "
                      f"AND s.at>COALESCE({table}.updated_at, 0)", (table,))
        c.commit()
        c.close()

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.c, self._local.after = c, []
        return c

    def after(self, fn: Callable[[], Any]) -> None:
        """Run `fn` once the open transaction is saved (never, if it fails); at once when there is none."""
        if self.conn().in_transaction:
            self._local.after.append(fn)
        else:
            fn()

    def q(self, sql: str, args: tuple | list | dict = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn().execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple | list | dict = ()) -> dict[str, Any] | None:
        r = self.conn().execute(sql, args).fetchone()
        return dict(r) if r else None

    def val(self, sql: str, args: tuple | list | dict = (), default: Any = None) -> Any:
        r = self.conn().execute(sql, args).fetchone()
        return r[0] if r and r[0] is not None else default

    def x(self, sql: str, args: tuple | list | dict = ()) -> sqlite3.Cursor:
        return self.conn().execute(sql, args)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.conn()
        if c.in_transaction:
            yield c
            return
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            self._local.after = []
            c.execute("ROLLBACK")
            raise
        done, self._local.after = self._local.after, []
        for fn in done:
            fn()

    def meta(self, key: str, default: Any = None) -> Any:
        return jload(self.val("SELECT value FROM meta WHERE key=?", (key,)), default)

    def set_meta(self, key: str, value: Any) -> None:
        self.x("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, jdump(value)))
