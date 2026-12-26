# Daytrail API contract (v1)

**Frozen.** From here on only *optional* fields may be added to responses or request bodies. Existing names,
types and meanings do not change. An Android app and Hookmill are written against this file.

Base: `http(s)://<server>:8940`. Everything is under `/api/v1` unless noted. JSON in, JSON out. Errors are
`{"detail": "<human readable message>"}` with a 4xx/5xx status (`401` not signed in, `403` not allowed,
`404`, `409`, `422` invalid body, `429` throttled).

## Conventions

- **Timestamps** in public (user) endpoints are ISO-8601 UTC strings `2026-12-14T09:30:00Z`. In the device
  (scanner) API they are Unix epoch seconds (numbers) because the scanner is dependency-free.
- **`day`** is a local calendar date `YYYY-MM-DD` in the server's `DAYTRAIL_TZ` (default `UTC`). Wherever a
  path takes `{day}` it also accepts `today` and `yesterday`.
- **Paths** of artefacts are as on the computer that has them, with the home folder written `~`
  (`~/Desktop/mosswicket/launch.mp4`).
- **Ids** are integers. `null` means unknown/none; fields documented as "optional" may be absent.
- Item `made_by` and commit `author_kind` / session `agent` use the agent names:
  `you | claude | codex | gemini | agy | opencode` (+ `unknown` for items only).

### Auth

| Token | Prefix | Made by | Use |
|---|---|---|---|
| session | `dts_` | `POST /auth/login` or `/auth/register` | Web app and apps. Sent as `Authorization: Bearer dts_…` or the `dts` cookie. |
| API key `full` | `dtk_` | `POST /keys` | Everything a person can do. |
| API key `read` | `dtk_` | `POST /keys` | `GET` everything (including `/digest`, `/mcp` read tools). No writes. |
| API key `scanner` | `dtk_` | "Add a computer" (`POST /devices`) | Bound to one device. Can use **only** `/api/v1/device/*` (and the public routes). Refused (`403`) everywhere else. |

- Writes (`POST/PUT/PATCH/DELETE`) that authenticate with the **cookie** must send header `X-Daytrail: 1`
  (CSRF guard). Writes with `Authorization: Bearer …` don't need it.
- First account registered is the **owner**; afterwards `POST /auth/register` returns `403` unless the server
  runs with `DAYTRAIL_REGISTRATION=open`.
- Login failures are throttled: 5 wrong attempts per email per 10 min → `429`.
- Passwords: at least 10 characters.
- `read` keys get `403 "This API key is read-only."` on every write. `scanner` keys get `403` on every non-device route and
  `full`/`read` keys get `403` on `/device/*`.

### Thumbnails

`thumb_url` / `strip_url` on items point at `GET /api/v1/items/{id}/thumb` and `/strip` and are **signed,
expiring URLs** (`?v=<n>&exp=<epoch>&sig=<hex>`, valid 7–14 days, stable inside a window so browsers can
cache). They work in `<img>` without any header or cookie. The same routes also accept a normal session
cookie / Bearer key (without `sig`). In `/digest` they are absolute (`http://host:8940/api/v1/items/…`),
built from the request's `Host` header, or from `DAYTRAIL_PUBLIC_URL` when set. Elsewhere they are
root-relative (`/api/v1/items/…`). `thumb` is a JPEG ≤ 320 px; `strip` (videos) is a 4-frame JPEG, 640 px wide.
`404` when the item has none (see `has_thumb`, `has_strip`).

- **Time ranges (0.1.1).** `from`, `to` and `by` work on `/items`, `/entries`, `/sessions`, `/projects`, `/scans`, `/devices` and
  `/search`; `/calendar`, `/digest` and `/activity` take `from` and `to`. The words and rules are in [docs/CHANGES.md](docs/CHANGES.md), and what
  can't be read is a `400`. On the lists that took `from` before (`/items`, `/entries`, `/sessions`, `/calendar`, `/digest`) two things stay as
  they were in 0.1.0:
  - A day, `today` or `yesterday` in `from` alone means *from that day on*. The other words (`last 7 days`, `last month`) give both ends.
  - Without `by`, whole days in `/items`, `/entries` and `/sessions` go by the record's `day`, and a time of day by `made_at`, `at` and
    `started_at`. With `by=created|updated` the range goes by `created_at` or `updated_at`, and `from=yesterday` is yesterday only.
- **`created_at`, `updated_at` (0.1.1)** are on Item (first seen by a scan; last changed by a scan or a person), Entry, Device, Session
  (started, ended), Scan (started, finished) and Project (first seen, last active).

## Objects

### Item
```
id int, device_id int, device string, path string, name string, project string ("" = loose files),
kind  "video|image|app|document|audio|model|3d|archive|data",
subkind string ("" if none)  // image: screenshot|banner|social|poster|icon|photo|image
                             // app: apk aab dmg app ipa exe msi deb rpm appimage   (the extension)
                             // others: the lower-case extension
size int bytes, mtime iso, made_at iso, day "YYYY-MM-DD",
meta object   // see below
has_thumb bool, has_strip bool, thumb_url string|null, strip_url string|null,
made_by "you|claude|codex|gemini|agy|opencode|unknown", made_by_evidence string,
caption string|null, copies int (extra identical files on that device, shown as "+n copies"),
first_scan_id int, last_scan_id int, removed bool, hidden bool, baseline bool
```
`meta` (all keys optional): `width, height` (images, video), `duration` (seconds, float), `fps`, `codec`,
`pages` (pdf), `version` (apps), `bundle_id` (apps: bundle id / Android package), `version_code` (apk),
`camera` (photos), `ext`.
`ItemDetail` = Item + `session` (Session|null, the agent session that wrote it), `first_seen`, `last_seen`
(iso), `copy_paths [string]`.

### Device
```
id int, name string, os "mac|linux|other", roots [string], ignore [string] (extra glob patterns),
read_agent_logs bool, backfill_days int, auto_every_hours number, enabled bool,
scanner_version string|null, last_seen iso|null, online bool (seen in the last 90 s),
last_scan_id int|null, last_scan Scan|null, scan_requested_at iso|null, scanning bool,
key_prefix string, items int, created_at iso
```

The optional `scan_wait_until` (ISO timestamp or null) on Device, each device in `/scan/status`, and `scan.started` bounds the live progress display. An offline request stays queued for the scanner with no live wait.

### Scan
```
id int, device_id int, device string, trigger "button|schedule|cli|first",
started_at iso, finished_at iso|null, status "running|done|failed",
counts {seen, added, changed, removed, bytes_added, commits, sessions} (ints), error string|null, baseline bool
```

### Project
List entry: `{id, name, devices [string], device_ids [int], is_git bool, branch string|null, paths [string], first_seen iso, last_active iso|null, totals {artefacts, commits, sessions, lines_added, lines_removed, files_touched}, sparkline [int] (30 numbers, oldest first, artefacts+commits per day ending today), uncommitted {files,insertions,deletions}|null}`.
`id` is the id of the first row; the same project name on two computers is one entry.

### Session
`{id, device_id, device, agent, session_key, cwd, project string|null, started_at iso, ended_at iso, day, title, prompts int, files_written [string], tokens int|null}`

### Entry (work log)
`{id, day, at iso, title, details string (markdown), project string|null, paths [string], by string ("you" or an agent name)}`

### Commit
`{sha, device_id, project, at iso, day, subject, body, author_kind, files int, insertions int, deletions int}`

### Stats (per day)
```
artefacts int, bytes int, by_kind {kind:int}, by_subkind {"image.banner":int,"app.apk":int,…},
by_made_by {made_by:int} (artefacts), commits int, commits_by {author_kind:int},
lines_added int, lines_removed int, files_touched int, sessions int, sessions_by {agent:int}, projects int
```

## Public

| | |
|---|---|
| `GET /health` | `{"app":"daytrail","version":str,"ok":true}` |
| `GET /scanner.py` (root path, no `/api/v1`) | The scanner: one stdlib-only Python 3.9+ file, `text/x-python`. |
| `GET /auth/state` | `{needs_owner bool, registration_open bool}` |
| `GET /items/{id}/thumb`, `/strip` | JPEG; signed URL **or** auth, see Thumbnails. |

## Accounts (`full`, `read`, session)

- `POST /auth/register` `{email, password, name?}` → `{token, user}`; sets cookie `dts`.
- `POST /auth/login` `{email, password, device?}` → `{token, user}` (`token` is `dts_…`).
- `POST /auth/logout` → `{ok}`. `POST /auth/logout-all` (full) → `{ok}` — signs out every session and key of the account.
- `GET /auth/me` → `{user:{id,email,name,role,created_at}}`. `PATCH /auth/me` `{name}` (full).
- `POST /auth/password` `{current, new}` (full) → `{ok}`; other sessions are signed out.
- `GET /auth/sessions` → `{sessions:[{id,name,created_at,last_used_at,current bool}]}`; `DELETE /auth/sessions/{id}` (full) → `{ok}`.
- `GET /keys?include_scanner=false` → `{keys:[{id,name,scope,prefix,created_at,last_used_at,device_id?,device?}]}`. Default omits per-computer scanner keys; pass `include_scanner=true` to list `scanner` keys alongside `full` and `read`.
- `POST /keys` (full) `{name, scope:"full|read|scanner", device_id? (required for scanner)}` → `{key, token}` — `token` shown once.
- `DELETE /keys/{id}` (full) → `{ok}`.

## Live events

`GET /stream` (any signed-in token except scanner) — Server-Sent Events, `data: <json>` lines, `: ping` every 20 s.
Every event is an object with `type`:

| type | fields |
|---|---|
| `scan.requested` | `device_ids [int]` |
| `scan.started` | `scan_id, device_id, device, trigger` |
| `scan.progress` | `scan_id, device_id, counts {seen,added,changed,removed,bytes_added,commits,sessions}` |
| `scan.finished` | `scan_id, device_id, device, status, counts` |
| `day.updated` | `day` (story/stats of that day changed — refetch it) |
| `device.online` / `device.offline` | `device_id, device` |
| `device.changed` | `device_id` (settings edited, created or deleted) |
| `entry.changed`, `item.changed`, `activity` | `id` where relevant (refetch lists) |
| `changed` | generic "refetch what you show" (after an undo) |

## Scans and computers

- `POST /scans/request` (full) `{device_ids?: [int]}` (omit = every enabled computer) → `{requested:[int], devices:[Device]}`. Sets `scan_requested_at`; waiting scanners are woken at once.
- `GET /scans?device=&limit=` → `{scans:[Scan]}` newest first. `GET /scans/{id}` → `{scan: Scan}`.
- `GET /scan/status` → `{scanning bool, last_scan_at iso|null, devices:[{device_id,name,online,scanning,scan:Scan|null,last_scan:Scan|null,scan_requested_at}]}` — the top-bar button.
- `GET /devices` → `{devices:[Device]}`.
- `POST /devices` (full) `{name, os?:"mac|linux|other", roots?:[string], auto_every_hours?}` → `{device, token}` (`token` = the scanner key, shown once).
- `PATCH /devices/{id}` (full) any of `{name, os, roots, ignore, read_agent_logs, backfill_days, auto_every_hours, enabled}` → `{device}`. Logged in activity, undoable.
- `POST /devices/{id}/scan` (full) → `{device}` (same as `/scans/request` for one). `POST /devices/{id}/key` (full) → `{token}` — replaces the scanner key. `DELETE /devices/{id}` (full) → `{ok}` — removes the computer and everything scanned from it.

## Device API (scanner key only)

Used by `daytrail-scan`. Epoch-seconds timestamps, `~` for home.

- `GET /device/config` → `{device_id, name, roots [string], ignore [string], read_agent_logs bool, backfill_days int, auto_every_hours number, enabled bool}`.
- `GET /device/poll?wait=25&v=<scanner version>` — long-poll, returns when a scan is wanted or after `wait` seconds (max 55). → `{scan bool, trigger "button|schedule|first"|null, auto_every_hours, enabled bool, now epoch}`. A scan is wanted when `scan_requested_at` is set, or (enabled and the last scan started more than `auto_every_hours` ago, or there never was one → `first`). Counts as "seen".
- `POST /device/scans` `{trigger:"button|schedule|cli|first", scanner_version?}` → `{scan_id, baseline bool, config: <as /device/config>}`. Clears `scan_requested_at`. Any scan of this device still `running` is marked `failed` ("superseded").
- `POST /device/scans/{id}/batch` (≤ 300 items, body ≤ 48 MB)
  ```
  {items:[{path, name, project, kind, subkind, size, mtime, made_at, fingerprint, meta{}, thumb? (base64 jpeg), strip? (base64 jpeg),
           made_by, made_by_evidence, session_key?, baseline? bool}],
   removed:[path], 
   projects:[{name, path, is_git, branch?, uncommitted?{files,insertions,deletions}, touched:[epoch]  // mtimes of changed code files
             }],
   commits:[{project, sha, at, subject, body, author_kind, files, insertions, deletions}],
   sessions:[{agent, session_key, cwd, project?, started_at, ended_at, title, prompts, files_written[], tokens?}],
   attributions:[{path, made_by, made_by_evidence}],
   seen? int}
  ```
  → `{ok, counts{…}}`. Items upsert by `(device, path)`; an unchanged fingerprint only touches `last_scan_id`. `baseline:true` items are stored but hidden from days. Idempotent.
- `POST /device/scans/{id}/finish` `{status?:"done|failed", error?, seen?}` → `{ok, scan: Scan}`. Marks touched days stale.

## Days, calendar, changes

- `GET /days/{day}` →
  ```
  {day, weekday, is_today, headline, story (markdown), highlights [string], model string|null ("template" when no AI),
   generated_at iso|null, stale bool,
   stats Stats, previous {day, stats Stats}, average7 {artefacts,bytes,commits,lines_added,lines_removed,files_touched,sessions,projects} (mean of the 7 days before `day`, numbers),
   hourly {made_by: [24 ints]}   // artefacts + commits by hour of the day in DAYTRAIL_TZ
   projects [{id,name,summary,commits int,lines_added,lines_removed,files_touched,artefacts int,devices[string],
              commit_subjects [string] (≤5), thumbs [{id,thumb_url}] (≤4)}],
   artefacts [Item] (newest first, ≤ 300), artefacts_total int, sessions [Session], entries [Entry]}
  ```
  Never `404`: an empty day returns zeros and `headline: "Nothing trailed yet."`.
- `POST /days/{day}/regenerate` (full) → `{ok}`: marks it stale and wakes the writer.
- `GET /calendar?from=&to=&kind=&made_by=` (defaults: the last 365 days) →
  `{from, to, days:[{day, score number, level 0-5, artefacts, commits, sessions}], streak {current, best, last_active_day}, weeks:[{start day (Monday), total, by_kind{kind:int}}] (12 weeks ending at `to`), totals{artefacts,commits,sessions,active_days}}`. Only days with activity are listed.
  `score = Σ artefact weights + commits + 2·sessions` (weights: app 5, video 5, document 2, banner/social/poster 2, other images 1, screenshot 0.5, everything else 1). `level` is 0 for none and 1–5 by 20 % quantile steps of the range's non-zero scores. `kind` limits artefacts to that kind (commits/sessions then drop out); `made_by` limits artefacts, commits (`author_kind`) and sessions (`agent`).
- `GET /changes?scan=last|<id>&device=` →
  ```
  {totals{added,changed,removed}, previous_totals{added,changed,removed},
   devices:[{device_id, device, scan Scan,
             totals{added,changed,removed}, previous_totals{…},
             projects:[{project, added:[ItemBrief], changed:[ItemBrief], removed:[ItemBrief]}] }]}
  ```
  `last` = the most recent finished scan of each computer. `ItemBrief` = Item. Up to 200 items per computer; `totals` are exact. `previous_totals` = the scan before.
- `GET /changes?from=&to=&kinds=&actor=&limit=50&cursor=` (0.1.1) → `{changes:[Change], next_cursor string|null}`: what was done in
  Daytrail itself, newest first, as in [docs/CHANGES.md](docs/CHANGES.md), plus `can_undo` and `undone`. The same path gives this second answer
  **only** when at least one of `from`, `to`, `kinds`, `actor`, `limit`, `cursor` is in the request and neither `scan` nor `device` is; `limit=50` is enough.
  Kinds: `daytrail.entry.created|updated|deleted|restored`, `.item.updated`, `.device.created|updated|deleted`, `.scan.requested`, `.settings.updated`.

## Items, projects, sessions, entries

- `GET /items?kind=&subkind=&device=&project=&made_by=&day=&from=&to=&q=&removed=hide|only|all&baseline=hide|all&limit=60&cursor=` →
  `{items:[Item], next_cursor string|null, total int}`. Newest `made_at` first. `q` searches name, path, caption. Identical fingerprints on one device appear once (`copies`). Defaults: `removed=hide`, `baseline=all`.
- `GET /items/{id}` → `{item: ItemDetail}`. `PATCH /items/{id}` (full) `{hidden?, caption?}` → `{item}` (undoable). `GET /items/facets` → `{kinds{kind:n}, subkinds{"kind.sub":n}, made_by{…}, projects [string], devices [{id,name}]}`.
- `GET /projects?q=&from=&to=&by=` → `{projects:[Project]}` (most recently active first).
- `GET /projects/{id}?days=30` → `{project: Project, days:[{day, summary, commits, lines_added, lines_removed, files_touched, artefacts}] (newest first, active days only), commits:[Commit] (≤ 60, newest first), artefacts:[Item] (≤ 60), sessions:[Session] (≤ 40)}`.
- `GET /sessions?day=&from=&to=&agent=&project=&device=&limit=100` → `{sessions:[Session]}` newest first.
- `GET /agents/summary?days=30` → `{days, agents:{agent:{sessions, prompts, files_written, tokens, commits, artefacts}}, by_day:[{day, claude:n, …}]}`.
- `GET /entries?day=&from=&to=&limit=` → `{entries:[Entry]}`. `POST /entries` (full) `{title, details?, day? (default today), project?, paths?, by? (default "you")}` → `{entry}`. `PATCH /entries/{id}` `{title?,details?,day?,project?,paths?}`. `DELETE /entries/{id}` → `{ok}`. All logged and undoable.
- `GET /search?q=` → `{days:[{day,headline}], projects:[{id,name}], items:[Item] (≤ 8)}` (for ⌘K).

## Digest (for content tools, `read` key is enough)

`GET /digest?from=YYYY-MM-DD&to=YYYY-MM-DD` — `to` defaults to today, `from` to `to` − 6 days; at most 62 days.
```
{schema "daytrail.digest/1", app "daytrail", version, generated_at iso, server string (base URL), tz string,
 from, to, about string, fields {…short field descriptions…},
 days:[{ day, headline, story, highlights [string], model string|null,
   stats {artefacts, by_kind{}, by_subkind{}, by_made_by{}, commits, lines_added, lines_removed, sessions, projects, bytes},
   projects:[{name, summary, commits int, artefacts int, lines_added int, lines_removed int}],
   notable:[{id, name, kind, subkind, project, made_by, meta{}, thumb_url (absolute)|null, caption|null, version|null, duration|null, size}]  // ≤ 20/day: apps, videos, banners/posters, documents, screenshots, others
   commits:[{project, subject, author_kind}] (≤ 40),
   sessions:[{agent, project, title}],
   entries:[{title, details, project, by}] }]}
```
Days without any activity are omitted. Order: oldest first.

## Settings, activity

- `GET /settings` → `{ai_enabled bool, model, vision_model, ollama, ollama_ready bool|null, vision_ready? bool|null, tz, public_url, registration, version}`; `PATCH /settings` (full) `{ai_enabled?, model?, vision_model?}` (returns the same object). `tz` is display-only.
- `GET /activity?limit=60&before=&from=&to=` → `{activity:[{id, at, who, via ("web|api|mcp|cli|daytrail"), action, target, detail{}, can_undo, undone}]}`. `/changes?from=` gives the same lines with a time range, kinds and titles.
- `POST /activity/{id}/undo` (full) → `{ok, undid, target}`.
- Logged actions: `entry.add|update|delete`, `device.update`, `item.hide|caption`, `scan.request`, `undo`.

## MCP

`/mcp` — streamable HTTP (MCP SDK `mcp<2`), stateless, `Authorization: Bearer dtk_…`. `read` keys see the read tools only;
`full` keys also `request_scan` and `log_work`. `scanner` keys are refused (`401`/`403`). Tool results are JSON text.

| tool | args | returns |
|---|---|---|
| `today` | – | the `GET /days/today` payload without `artefacts` thumbnails (artefact list trimmed to 40) |
| `get_day` | `day` | same for any day (`today`/`yesterday`/date) |
| `calendar` | `from?, to?` | `GET /calendar` |
| `changes` | `from?, to?, kinds?, actor?, limit?, cursor?` | `GET /changes?from=…`: edits in Daytrail itself |
| `since_last_scan` | `device?` (name or id) | `GET /changes?scan=last` |
| `list_artifacts` | `kind?, subkind?, day?, from?, to?, project?, made_by?, q?, limit?, by?` | `{items:[Item], next_cursor}` |
| `get_artifact` | `id` | `{item: ItemDetail}` |
| `list_projects` | `from?, to?, by?` | `{projects:[Project]}` |
| `get_project` | `name, days?` | the project detail by name |
| `agent_sessions` | `day?, from?, to?, by?` | `{sessions:[Session]}` |
| `request_scan` | `device?` (name or id; omit = all) | `{requested:[…]}` (full) |
| `scan_status` | – | `GET /scan/status` |
| `log_work` | `title, details?, project?, paths?, agent?` | `{entry}` — shows on the day, `by = agent` or the key's name (full) |
| `digest` | `from?, to?` | `GET /digest` |

Writes made over MCP are in the activity log (`via: "mcp"`, `who` = key name) and can be undone.
