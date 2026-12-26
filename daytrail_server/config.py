"""Settings from environment variables. Generic defaults; personal values live only in the server's .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _on(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "on", "true", "yes")


@dataclass
class Settings:
    data: Path = Path("/data")                      # SQLite + thumbs/
    bind: str = "0.0.0.0"
    port: int = 8940
    registration: str = "closed"
    session_days: int = 30
    tz: str = "UTC"                                 # which local day an artefact belongs to
    ai: bool = True                                 # stories and summaries through Ollama
    ollama: str = "http://127.0.0.1:11434"
    model: str = "qwen2.5:7b"
    vision_model: str = ""                          # empty = no captions
    public_url: str = ""                            # absolute links in /digest; empty = from the request's Host
    notify_url: str = ""                            # alerts to Pingdesk; off unless both are set
    notify_key: str = ""
    demo: bool = False
    run_background: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data=Path(os.environ.get("DAYTRAIL_DATA", "/data")),
            bind=os.environ.get("DAYTRAIL_BIND", "0.0.0.0"),
            port=int(os.environ.get("DAYTRAIL_PORT", "8940")),
            registration=os.environ.get("DAYTRAIL_REGISTRATION", "closed").strip().lower(),
            session_days=int(os.environ.get("DAYTRAIL_SESSION_DAYS", "30")),
            tz=os.environ.get("DAYTRAIL_TZ", "UTC").strip() or "UTC",
            ai=_on("DAYTRAIL_AI", "on"),
            ollama=os.environ.get("DAYTRAIL_OLLAMA", "http://127.0.0.1:11434").rstrip("/"),
            model=os.environ.get("DAYTRAIL_MODEL", "qwen2.5:7b"),
            vision_model=os.environ.get("DAYTRAIL_VISION_MODEL", "").strip(),
            public_url=os.environ.get("DAYTRAIL_PUBLIC_URL", "").strip().rstrip("/"),
            notify_url=os.environ.get("NOTIFY_URL", "").strip(),
            notify_key=os.environ.get("NOTIFY_KEY", "").strip(),
            demo=_on("DAYTRAIL_DEMO", "off"),
        )
