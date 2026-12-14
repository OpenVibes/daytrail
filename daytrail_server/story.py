"""The story of a day: a plain template that always works, and a local model (Ollama) that writes it better.

The model only ever sees the day's structured facts and is told not to add anything else. When Ollama is off or
unreachable the template is used, so a day is never blank. Image captions (optional) use a vision model through
the same Ollama.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from contextlib import suppress
from typing import Any

import httpx

from .db import jdump, jload

AGENT_NAMES = {"you": "You", "claude": "Claude Code", "codex": "Codex", "gemini": "Gemini", "agy": "Antigravity",
               "opencode": "OpenCode", "unknown": "Unknown"}
SUB = {"apk": ("APK", "APKs"), "aab": ("AAB", "AABs"), "dmg": ("DMG", "DMGs"), "app": ("Mac app", "Mac apps"),
       "ipa": ("IPA", "IPAs"), "exe": ("Windows app", "Windows apps"), "msi": ("MSI installer", "MSI installers"),
       "deb": ("DEB package", "DEB packages"), "rpm": ("RPM package", "RPM packages"),
       "appimage": ("AppImage", "AppImages"), "screenshot": ("screenshot", "screenshots"), "banner": ("banner", "banners"),
       "social": ("social image", "social images"), "poster": ("poster", "posters"), "icon": ("icon", "icons"),
       "photo": ("photo", "photos"), "image": ("image", "images")}
KIND = {"video": ("video", "videos"), "image": ("image", "images"), "document": ("document", "documents"),
        "audio": ("audio file", "audio files"), "model": ("model file", "model files"), "3d": ("3D file", "3D files"),
        "archive": ("archive", "archives"), "data": ("data file", "data files"), "app": ("app", "apps")}


def _list(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _mmss(sec: Any) -> str:
    try:
        s = int(float(sec))
    except (TypeError, ValueError):
        return ""
    return f"{s // 60}:{s % 60:02d}"


def _phrases(stats: dict[str, Any]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    subs = stats.get("by_subkind", {})
    done: dict[str, int] = {}
    for key, n in subs.items():
        kind, _, sub = key.partition(".")
        if kind in ("app", "image") and sub in SUB:
            out.append((n, SUB[sub][0] if n == 1 else SUB[sub][1]))
            done[kind] = done.get(kind, 0) + n
    for kind, n in stats.get("by_kind", {}).items():
        rest = n - done.get(kind, 0)
        if rest > 0 and kind in KIND:
            out.append((rest, KIND[kind][0] if rest == 1 else KIND[kind][1]))
    out.sort(key=lambda x: -x[0])
    return out


def template_story(facts: dict[str, Any]) -> tuple[str, str, list[str]]:
    st = facts["stats"]
    sessions, entries = facts.get("sessions", []), facts.get("entries", [])
    if not (st["artefacts"] or st["commits"] or st["sessions"] or st["files_touched"] or entries):
        return "Nothing trailed yet.", "", []
    parts = [f"{n} {label}" for n, label in _phrases(st)[:2]]
    if st["commits"]:
        parts.append(f"{st['commits']} commit{'s' if st['commits'] != 1 else ''}")
    if not parts:
        if st["sessions"]:
            parts.append(f"{st['sessions']} agent session{'s' if st['sessions'] != 1 else ''}")
        elif st["files_touched"]:
            parts.append("Code edits across the workspace" if st["projects"] > 1 else "A day of code edits")
        else:
            parts.append(f"{len(entries)} work-log {'entry' if len(entries) == 1 else 'entries'}")
    headline = _list(parts)
    if len(parts) == 3 and len(headline) > 32:
        headline = _list([parts[0], parts[-1]])
    if len(headline) > 70:
        headline = parts[-1]

    story = []
    examples = {}
    for item in facts.get("notable", []):
        examples.setdefault(item["project"], item)
    projects = {p["name"]: p for p in facts.get("projects", [])}
    for name in list(dict.fromkeys([*projects, *examples]))[:4]:
        project = projects.get(name, {})
        item = examples.get(name)
        lines = []
        prefix = f"In {name}, " if name else ""
        if item:
            who = AGENT_NAMES.get(item["made_by"])
            detail = (f"{who} made {item['name']}" if who and item["made_by"] != "unknown"
                      else f"the scan found {item['name']}")
            if prefix and who == "You":
                detail = "you" + detail[3:]
            line = prefix + detail
            lines.append(line[:1].upper() + line[1:] + ".")
        subjects = project.get("commit_subjects", [])
        if subjects:
            lead = "The commit log includes" if item else f"The {name} commit log includes"
            lines.append(f'{lead} “{subjects[0]}”.')
        elif not item and project.get("files_touched"):
            n = project["files_touched"]
            lines.append(f"{name} had edits to {n} code file{'s' if n != 1 else ''}.")
        if lines:
            story.append(" ".join(lines))
    if sessions:
        session = sessions[0]
        agent = AGENT_NAMES.get(session["agent"], session["agent"])
        where = f" in {session['project']}" if session.get("project") else ""
        title = session.get("title")
        story.append(f'{agent} worked{where} on “{title}”.' if title else f"{agent} recorded a session{where}.")
    for entry in entries[:3]:
        who = AGENT_NAMES.get(entry["by"], entry["by"])
        story.append(f'{who} logged “{entry["title"]}”.')
    highlights = []
    for n in (facts.get("notable") or [])[:4]:
        label = n["name"]
        if n.get("version"):
            label += f" {n['version']}"
        if n.get("duration"):
            label += f" ({_mmss(n['duration'])})"
        highlights.append(label)
    return headline, "\n\n".join(story), highlights


# ---------------------------------------------------------------------------- Ollama

STORY_PROMPT = """You write a short daily log of what one person built on their computers, from the facts below.
Facts (JSON): {facts}

Reply with JSON only: {{"headline": "<one line, at most 70 characters>", "story": "<80 to 150 words of plain prose, no lists, no markdown headings>", "highlights": ["<up to 4 short items, such as an app with its version or a video with its length>"]}}
Rules: use only the facts. The headline sums up the day. The story adds project details, who made what and work-log notes. Do not repeat or paraphrase the headline in the story. Do not invent names, numbers, features or results. Name projects exactly as given. Say which agent made something only when the facts say so (made_by, commits_by, sessions). If little happened, say little."""

PROJECT_PROMPT = """Project "{name}", {day}. Facts (JSON): {facts}
Write ONE sentence (at most 35 words) saying what happened in this project that day. Use only these facts; do not invent anything. Reply with the sentence only."""

CAPTION_PROMPT = "Describe this picture in at most 14 words. Plain words, no guessing about names or brands you cannot read."


def _compact(facts: dict[str, Any]) -> dict[str, Any]:
    st = facts["stats"]
    return {
        "day": facts["day"],
        "counts": {k: st[k] for k in ("artefacts", "commits", "lines_added", "lines_removed", "sessions", "files_touched")},
        "artefacts_by_kind": st["by_subkind"] | {k: v for k, v in st["by_kind"].items() if not any(s.startswith(k + ".") for s in st["by_subkind"])},
        "made_by": st["by_made_by"], "commits_by": st["commits_by"], "sessions_by": st["sessions_by"],
        "projects": [{"name": p["name"], "commits": p["commits"], "artefacts": p["artefacts"], "summary": p.get("summary", ""),
                      "commit_subjects": p.get("commit_subjects", [])[:4]} for p in facts["projects"][:6]],
        "notable": [{"name": n["name"], "kind": n["kind"], "subkind": n["subkind"], "project": n["project"], "made_by": n["made_by"],
                     "version": n.get("version"), "duration_seconds": n.get("duration"), "caption": n.get("caption")}
                    for n in facts["notable"][:8]],
        "sessions": [{"agent": s["agent"], "project": s["project"], "title": (s["title"] or "")[:100]} for s in facts["sessions"][:8]],
        "work_log": [{"by": e["by"], "title": e["title"]} for e in facts["entries"][:6]],
    }


class Ollama:
    def __init__(self, base: str, timeout: float = 150):
        self.base, self.timeout = base, timeout

    def ready(self, model: str) -> bool:
        try:
            r = httpx.get(f"{self.base}/api/tags", timeout=2.5)
            names = [m.get("name", "") for m in r.json().get("models", [])]
            return any(n == model or (":" not in model and n.split(":")[0] == model) for n in names)
        except Exception:  # noqa: BLE001
            return False

    def generate(self, model: str, prompt: str, images: list[bytes] | None = None, json_mode: bool = False) -> str:
        body: dict[str, Any] = {"model": model, "prompt": prompt, "stream": False, "keep_alive": "1m", "think": False,
                                "options": {"temperature": 0.3, "num_ctx": 8192}}
        if json_mode:
            body["format"] = "json"
        if images:
            body["images"] = [base64.b64encode(i).decode() for i in images]
        r = httpx.post(f"{self.base}/api/generate", json=body, timeout=self.timeout)
        r.raise_for_status()
        return (r.json().get("response") or "").strip()


def _clean(text: str, limit: int) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().strip('"'))[:limit]


class DayWriter:
    """The one background lane: stale days get their project summaries, captions, headline and story."""

    def __init__(self, trail: Any, ollama: Ollama | None = None):
        self.trail = trail
        self.ollama = ollama or Ollama(trail.settings.ollama)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.event: asyncio.Event | None = None
        trail.on_stale = self.wake

    def wake(self) -> None:
        if self.loop and self.event and not self.loop.is_closed():
            with suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.event.set)

    async def run(self) -> None:
        self.loop, self.event = asyncio.get_running_loop(), asyncio.Event()
        while True:
            try:
                n = await asyncio.to_thread(self.process_pending, 3)
            except Exception:  # noqa: BLE001
                n = 0
            if n:
                continue
            self.event.clear()
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self.event.wait(), 600)

    def pending(self, limit: int) -> list[str]:
        t = self.trail
        cfg = t.cfg()
        rows = t.db.q("SELECT day FROM days WHERE stale=1 ORDER BY day DESC LIMIT ?", (limit,))
        days = [r["day"] for r in rows]
        if cfg["ai_enabled"] and len(days) < limit:
            # a day that got the plain template while Ollama was away is retried every 10 minutes for a week
            recent = t.shift(t.today(), -7)
            days += [r["day"] for r in t.db.q(
                "SELECT day FROM days WHERE stale=0 AND model='template' AND day>=? AND headline!='Nothing trailed yet.' "
                "AND generated_at<? ORDER BY day DESC LIMIT ?", (recent, time.time() - 600, limit - len(days)))]
        return days

    def process_pending(self, limit: int = 3) -> int:
        days = self.pending(limit)
        for d in days:
            self.write_day(d)
        return len(days)

    def process_all(self, max_days: int = 400) -> int:
        """Synchronous: regenerate every stale day (tests, CLI)."""
        total = 0
        while total < max_days:
            n = self.process_pending(20)
            if not n:
                break
            total += n
        return total

    def write_day(self, day: str) -> None:
        t = self.trail
        cfg = t.cfg()
        use_ai = cfg["ai_enabled"] and bool(cfg["model"]) and self.ollama.ready(cfg["model"])
        use_vision = cfg["ai_enabled"] and bool(cfg["vision_model"]) and self.ollama.ready(cfg["vision_model"])
        # mark fresh first: a scan that lands while we write marks it stale again and we come back
        t.db.x("UPDATE days SET stale=0 WHERE day=?", (day,))
        if use_vision:
            self._captions(day, cfg["vision_model"])
        facts = t.day_facts(day)
        if use_ai:
            self._project_summaries(day, facts, cfg["model"])
            facts = t.day_facts(day)
        headline, story, highlights, model = None, None, None, "template"
        if use_ai and (facts["stats"]["artefacts"] or facts["stats"]["commits"] or facts["stats"]["sessions"] or facts["stats"]["files_touched"] or facts["entries"]):
            try:
                out = jload(self.ollama.generate(cfg["model"], STORY_PROMPT.format(facts=jdump(_compact(facts))), json_mode=True), {})
                h, s = _clean(out.get("headline", ""), 71), _clean(out.get("story", ""), 1400)
                if 0 < len(h) <= 70 and len(s) > 40 and h.casefold().rstrip(".!?") not in s.casefold():
                    hl = [_clean(x, 80) for x in out.get("highlights", []) if isinstance(x, str) and x.strip()][:4]
                    headline, story, highlights, model = h, s, hl, cfg["model"]
            except Exception:  # noqa: BLE001
                pass
        if headline is None:
            headline, story, highlights = template_story(facts)
        t.db.x("INSERT INTO days(day,headline,story,highlights,stats,model,generated_at,stale) VALUES(?,?,?,?,?,?,?,0) "
               "ON CONFLICT(day) DO UPDATE SET headline=excluded.headline, story=excluded.story, highlights=excluded.highlights, "
               "stats=excluded.stats, model=excluded.model, generated_at=excluded.generated_at",
               (day, headline, story, jdump(highlights), jdump(facts["stats"]), model, time.time()))
        t.bus.publish({"type": "day.updated", "day": day})

    def _project_summaries(self, day: str, facts: dict[str, Any], model: str) -> None:
        t = self.trail
        for p in facts["projects"]:
            if p["summary"] and not t.db.val("SELECT 1 FROM project_days pd JOIN projects pr ON pr.id=pd.project_id "
                                             "WHERE pr.name=? AND pd.day=? AND pd.summary_stale=1", (p["name"], day)):
                continue
            if not (p["commits"] or p["artefacts"] >= 2):
                continue
            small = {"commits": p["commits"], "commit_subjects": p["commit_subjects"], "artefacts": p["artefacts"],
                     "lines_added": p["lines_added"], "lines_removed": p["lines_removed"], "files_touched": p["files_touched"],
                     "artefact_names": [a["name"] for a in t.list_items(day=day, project=p["name"], limit=6)["items"]]}
            try:
                text = _clean(self.ollama.generate(model, PROJECT_PROMPT.format(name=p["name"], day=day, facts=jdump(small))), 300)
            except Exception:  # noqa: BLE001
                return
            if text:
                t.db.x("UPDATE project_days SET summary=?, summary_stale=0 WHERE day=? AND project_id IN "
                       "(SELECT id FROM projects WHERE name=?)", (text, day, p["name"]))

    def _captions(self, day: str, vision_model: str) -> None:
        t = self.trail
        for it in t.db.q("SELECT id FROM items WHERE day=? AND caption IS NULL AND has_thumb=1 AND kind IN ('image','video') "
                         "AND removed_at IS NULL AND baseline=0 ORDER BY made_at DESC LIMIT 8", (day,)):
            try:
                img = t.thumb_path(it["id"]).read_bytes()
                cap = _clean(self.ollama.generate(vision_model, CAPTION_PROMPT, images=[img]), 140)
            except Exception:  # noqa: BLE001
                return
            if cap:
                t.db.x("UPDATE items SET caption=? WHERE id=?", (cap, it["id"]))
                t.bus.publish({"type": "item.changed", "id": it["id"]})
