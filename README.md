<p align="center">
  <img src="site/assets/icon.svg" width="96" height="96" alt="Daytrail icon: four squares rising like heatmap cells, ending in a sand-coloured dot">
</p>

<h1 align="center">Daytrail</h1>

<p align="center">
  <b>Every day leaves a trail.</b><br>
  A self-hosted record of what got made each day on your computers, by you and by your coding agents: apps, films, banners, screenshots, documents and commits, with a short story of the day.<br>
  One Docker container on your own server, one small scanner per computer. No cloud, no telemetry, no open ports.
</p>

<p align="center">
  <a href="https://daytrail.servewell.site/"><b>Website</b></a> ·
  <a href="https://github.com/OpenVibes/daytrail/releases/latest">Download</a> ·
  <a href="https://github.com/OpenVibes/daytrail/releases/latest/download/Daytrail_demo.mp4">Watch the film</a> ·
  <a href="#run-it">Run it</a> ·
  <a href="#add-a-computer">Add a computer</a> ·
  <a href="#give-it-to-your-agents">MCP</a>
</p>

<p align="center">
  <img src="site/assets/shots/today.webp" width="900" alt="The Today page: a one-line headline, a short story per project, stat tiles against yesterday and the 7-day average, the who-made-it bar and a 24-hour activity chart.">
</p>

You build all day, and these days your agents build with you. By evening there are new APKs in three `dist/` folders, a launch film you rendered twice, banners, screenshots, and forty commits across five repos, half of them written by Claude Code or Codex while you were doing something else. It's hard to say what actually happened today.

Daytrail answers that. A small scanner on each computer finds what's new or changed since its last scan, works out who made each thing from the agents' own session logs, and sends the metadata (never the files) to your server. The server keeps it, a local model writes the day up in a few lines, and the web and Android apps show it: today against yesterday, a heatmap of the year, projects, a library of everything made, and agent sessions. A **Scan** button asks every computer to report in at once.

## What it does

**Scanning**
- **One button, every computer.** Each scanner long-polls the server, so Scan on the web or the phone reaches all of them in about a second. They also scan on their own every 3 hours (per computer, adjustable).
- **Only the difference.** A scanner remembers what it saw. Unchanged files are only `stat`'ed; new or changed ones get a fingerprint (size plus a hash of the first and last MB). 50,000 unchanged files rescan in 0.25 s (measured on a laptop with 24 threads).
- **Knows what things are.** Videos (duration, size, fps and codec via `ffprobe`), images (screenshot, banner, social card, poster, icon, photo, by size and name), apps (APK package and version from the manifest, `.app` bundle id and version, DMG/IPA/EXE/DEB/AppImage), documents, models, 3D files, archives and data. Source files aren't listed one by one; each project gets its changed files, line counts and new commits instead.
- **A first scan that isn't empty.** It fills the last 30 days from file dates, so the calendar has a history on day one.

**Who made it**
- **From the agents' own logs.** Claude Code transcripts (`~/.claude/projects`) and Codex rollouts (`~/.codex/sessions`) name the files each session wrote. A file written by a session within 10 minutes of its modification time belongs to that agent.
- **From commits.** `Co-Authored-By:` and "Generated with" trailers mark agent commits; the rest are yours.
- **Sessions too.** Each agent session shows its project, its first prompt as a title, how many prompts and which files it wrote. Turn log reading off per computer if you'd rather not.

**Seeing it**
- **Today.** A one-line headline and a short story, stat tiles against yesterday and your 7-day average, a who-made-it bar, a 24-hour activity strip, "since last scan", project cards, a gallery with a 4-frame strip on video hover, agent sessions and a work log.
- **Calendar.** A year heatmap in five shades of sand, streaks, filters by kind and maker, and 12 weeks of artefacts by kind.
- **Projects, Library, Agents, Computers.** Sparklines per project, a searchable grid of everything made with its metadata and the session that made it, totals per agent, and each computer's folders, schedule and ignore rules.
- **⌘K** jumps to any day, project or file; `S` scans, `←` `→` move between days, `T` goes to today.

**Local AI**
- **A story of each day** written by a model on your server through Ollama (`qwen2.5:7b` by default), from structured facts only. No model reachable? A plain template summary instead.
- **Optional captions** for images and video frames with a vision model (`qwen3.5:9b` works).

<table>
  <tr>
    <td><img src="site/assets/shots/calendar.webp" alt="The Calendar page: streaks, a year heatmap and a 12-week bar chart of artefacts by kind."></td>
    <td><img src="site/assets/shots/library.webp" alt="The Library page: a grid of videos, images, apps and documents with kind, size and who-made-it badges."></td>
  </tr>
  <tr>
    <td align="center"><sub>Calendar</sub></td>
    <td align="center"><sub>Library</sub></td>
  </tr>
  <tr>
    <td><img src="site/assets/shots/agents.webp" alt="The Agents page: coding-agent sessions by day with project, title and files written."></td>
    <td><img src="site/assets/shots/computers.webp" alt="The Computers page: each computer's status, last scan, folders and a Scan now button."></td>
  </tr>
  <tr>
    <td align="center"><sub>Agents</sub></td>
    <td align="center"><sub>Computers</sub></td>
  </tr>
</table>

<sub>Screenshots show Daytrail's built-in demo: made-up projects, computers and files.</sub>

## Run it

You need Docker with Compose v2 on the machine that will be the server.

```sh
git clone https://github.com/OpenVibes/daytrail
```

```sh
cd daytrail/server && docker compose up -d --build
```

Open `http://<server>:8940` and create the first account. It becomes the owner, and registration closes after it. Data lives in the `data` volume.

No Docker? `pip install . && DAYTRAIL_DATA=./data daytrail serve` (Python 3.11+).

Just looking? `pip install . && daytrail demo --port 8941`, then sign in as `demo@example.com` / `demo-password-1`. It's a throwaway server with 45 days of made-up history.

## Add a computer

In the web app open **Computers → Add a computer**. It prints a scanner key (shown once) and these lines with your server and key filled in:

```sh
mkdir -p ~/.local/bin && curl -fsS http://<server>:8940/scanner.py -o ~/.local/bin/daytrail-scan && chmod +x ~/.local/bin/daytrail-scan
```

```sh
~/.local/bin/daytrail-scan login http://<server>:8940 --key dtk_...
```

```sh
~/.local/bin/daytrail-scan install-service
```

The scanner is one Python 3.9+ file with no dependencies. `install-service` writes a systemd user unit on Linux or a launchd agent on macOS; it never needs sudo. `daytrail-scan once` scans now, `daemon` stays running and answers the Scan button, `status` shows what it knows. Thumbnails use `sips`/`qlmanage` on macOS and `ffmpeg`/`pdftoppm` on Linux when they're there.

Each computer scans `~/Desktop` by default. Change its folders, schedule, ignore globs and agent-log reading on its card.

## Settings

Set in `server/.env` (see `server/.env.example`):

| Variable | Default | What it does |
|---|---|---|
| `DAYTRAIL_DATA` | `/data` | Database and thumbnails |
| `DAYTRAIL_PORT` / `DAYTRAIL_BIND` | `8940` / `0.0.0.0` | Where it listens |
| `DAYTRAIL_REGISTRATION` | `closed` | `open` lets others register after the owner |
| `DAYTRAIL_TZ` | `UTC` | Which local day a file belongs to and what `today` means, e.g. `Europe/Berlin` |
| `NOTIFY_URL`, `NOTIFY_KEY` | empty | Where alerts about changes go, and the key for it; empty = off |
| `DAYTRAIL_AI` | `on` | Day stories and project summaries through Ollama |
| `DAYTRAIL_OLLAMA` | `http://127.0.0.1:11434` | Ollama address |
| `DAYTRAIL_MODEL` | `qwen2.5:7b` | Model for stories |
| `DAYTRAIL_VISION_MODEL` | empty | e.g. `qwen3.5:9b` to caption images and video frames |
| `DAYTRAIL_PUBLIC_URL` | empty | Absolute links in the digest; empty uses the request's address |
| `DAYTRAIL_SESSION_DAYS` | `30` | How long a sign-in lasts |

On the server: `daytrail create-key --email you@example.com [--scope full|read]` prints an API key; `daytrail reset-password --email you@example.com` sets a new password.

## Give it to your agents

Daytrail speaks MCP (streamable HTTP) at `/mcp` with a `dtk_` key. **Settings → AI access** creates a key and shows the lines to copy:

```sh
claude mcp add --transport http daytrail http://<server>:8940/mcp --header "Authorization: Bearer dtk_..."
```

Tools: `today`, `get_day`, `calendar`, `since_last_scan`, `list_artifacts`, `get_artifact`, `list_projects`, `get_project`, `agent_sessions`, `request_scan`, `scan_status`, `log_work`, `digest`, `changes`. A read-only key gets only the looking tools. `log_work` lets an agent write what it did onto the day.

Other tools can read `GET /api/v1/digest?from=&to=` with a read-only key: per day the headline, story, projects, notable artefacts with thumbnail links, commits and sessions. The full API is in [CONTRACT.md](CONTRACT.md).

## What happened, and alerts

Lists and searches take a time range, in the API and over MCP: `from`, `to` (a day, a time, or words such as `last 7 days` and `last month`) and `by=created|updated`. `changes` (`GET /api/v1/changes?from=yesterday`) tells what you and your agents did in Daytrail itself in that range: work-log entries, captions, hidden files, computers, settings. What was made on your computers is on the days themselves and in `since_last_scan`. A computer you removed stays listed there for 30 days. The rules are in [docs/CHANGES.md](docs/CHANGES.md), and [CONTRACT.md](CONTRACT.md) says where Daytrail's older `from` and `/changes` differ.

With `NOTIFY_URL` and `NOTIFY_KEY` set, Daytrail posts an alert for each of those changes to that address (`POST /api/v1/alerts`); without them it sends nothing. None of them needs an agent, all are for information: `daytrail.entry.created`, `.updated`, `.deleted`, `.restored`, `item.updated`, `device.created`, `.updated`, `.deleted` and `settings.updated`. Scans send none.

## How it works

```
 Mac ─ daytrail-scan ─┐                         ┌─ web app  (/app/)
                      │  metadata + thumbnails  │
 PC  ─ daytrail-scan ─┼────────────────────────▶│  Daytrail server ─┼─ Android app
                      │   long-poll for Scan    │  FastAPI + SQLite │
 any ─ daytrail-scan ─┘◀────────────────────────│  Ollama (stories) └─ MCP + digest API
```

1. Each scanner walks its folders, compares them with what it saw last time, and reads agent session logs for files written since then.
2. It sends added, changed and removed items, project activity, commits and sessions in batches of 300.
3. The server stores them, marks the touched days stale, and a background lane rewrites those days' stories one at a time.

## Security and privacy

- **Your files never leave the computer.** A scanner sends names, paths, sizes, dates, media details, commit subjects, agent session titles and thumbnails of at most 320 px.
- **Plain HTTP.** Daytrail has no TLS of its own. Keep it on Tailscale or WireGuard and closed to the internet and the LAN.
- **Accounts.** Passwords are hashed with scrypt; sessions and keys are stored only as hashes. Keys are full, read-only or scanner (a scanner key can use only the device API, for its own computer). Sign out everywhere voids them all.
- **No telemetry**, no outside requests except to your own Ollama.

## Apps

| Platform | What it is |
|---|---|
| Web | The full app at `/app/`, served by the server |
| Android | Today, Calendar, Library, Agents, Projects and Computers, a Scan button, a daily summary notification. `Daytrail-android.apk` on the [latest release](https://github.com/OpenVibes/daytrail/releases/latest) |
| Any computer | `daytrail-scan`, one file, macOS and Linux |

## Development

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[test]' && .venv/bin/python -m pytest -q
```

The web app is plain ES modules with no build step.

The Android app needs JDK 21 and the Android SDK (platform 35). `android/build.sh test|debug|release` runs the unit tests or writes `android/dist/Daytrail-<version>.apk`; a release build needs your own key in `android/keystore/` (see `app/build.gradle.kts`). With `daytrail demo --port 8942` running, `DAYTRAIL_TEST_DEMO=1 ./build.sh test` also runs the app's client against the demo. Debug builds open any screen from the command line:

```sh
adb shell am start -n com.openvibes.daytrail/.MainActivity \
  --es test_server http://10.0.2.2:8942 --es test_email demo@example.com \
  --es test_password demo-password-1 --es test_open today
```

`test_open` also takes `day:<YYYY-MM-DD>`, `calendar`, `library`, `item:<id>`, `agents`, `projects`, `project:<id>`, `computers`, `settings` and `scan`.

```
daytrail_server/   FastAPI app, scanner.py, story writer, MCP tools, demo
daytrail_server/web/app/   web app      web/landing/   small landing page
android/           Kotlin + Jetpack Compose app
server/            Dockerfile, docker-compose.yml, deploy.sh
site/              the website
tests/             pytest
```

## License

MIT, OpenVibes. Claude Code, Codex, Gemini, Antigravity and OpenCode belong to their owners; Daytrail isn't affiliated with them.
