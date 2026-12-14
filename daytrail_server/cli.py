"""`daytrail` CLI: serve, create-key, reset-password, add-device, demo."""

from __future__ import annotations

import argparse
import secrets
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="daytrail", description="Daytrail server and tools. Every day leaves a trail.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the server")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    k = sub.add_parser("create-key", help="create an API key for an account and print it once")
    k.add_argument("--email", required=True)
    k.add_argument("--name", default="CLI")
    k.add_argument("--scope", choices=("full", "read"), default="full")
    rp = sub.add_parser("reset-password", help="set a new random password for an account and print it")
    rp.add_argument("--email", required=True)
    ad = sub.add_parser("add-device", help="add a computer and print its scanner key and the install line")
    ad.add_argument("--name", required=True)
    ad.add_argument("--os", choices=("mac", "linux", "other"), default="linux")
    ad.add_argument("--root", action="append", help="folder to watch (repeatable, default ~/Desktop)")
    ad.add_argument("--email", help="account that owns the key (default: the owner)")
    ad.add_argument("--server", default="http://my-server:8940", help="address the computer will use to reach this server")
    d = sub.add_parser("demo", help="a throwaway server with made-up computers, projects and 45 days of history")
    d.add_argument("--port", type=int, default=8941)
    d.add_argument("--host", default="127.0.0.1")
    a = p.parse_args(argv)

    from .config import Settings

    if a.cmd == "serve":
        import uvicorn

        from .app import create_app

        st = Settings.from_env()
        uvicorn.run(create_app(st), host=a.host or st.bind, port=a.port or st.port, proxy_headers=False,
                    timeout_keep_alive=60)
        return 0
    if a.cmd == "demo":
        from .demo import run_demo

        return run_demo(a.host, a.port)

    from .auth import Auth
    from .bus import Bus
    from .db import DB, Actor
    from .trail import Trail

    st = Settings.from_env()
    st.data.mkdir(parents=True, exist_ok=True)
    db = DB(st.data / "daytrail.sqlite")
    auth = Auth(db)
    if a.cmd == "add-device":
        user = auth.find_user(a.email) if a.email else db.one("SELECT * FROM users WHERE role='owner' ORDER BY id")
        if not user:
            print("There is no account yet. Open the web app and create the owner account first.", file=sys.stderr)
            return 2
        trail = Trail(db, st, Bus())
        dev, raw = trail.create_device(Actor("CLI", "cli"), user["id"], auth, a.name, a.os, a.root or None)
        srv = a.server.rstrip("/")
        print(f"Added {dev['name']} (id {dev['id']}). Scanner key (shown once): {raw}\n\nOn that computer run:\n"
              f"  mkdir -p ~/.local/bin && curl -fsS {srv}/scanner.py -o ~/.local/bin/daytrail-scan && "
              f"chmod +x ~/.local/bin/daytrail-scan && ~/.local/bin/daytrail-scan login {srv} --key {raw} && "
              f"~/.local/bin/daytrail-scan install-service")
        return 0
    user = auth.find_user(a.email)
    if not user:
        print(f"No account with the email {a.email}.", file=sys.stderr)
        return 2
    if a.cmd == "create-key":
        raw, _ = auth.issue(user["id"], "key", a.name, a.scope)
        print(raw)
        return 0
    if a.cmd == "reset-password":
        new = secrets.token_urlsafe(14)
        auth.set_password(user["id"], new)
        print(f"New password for {user['email']}: {new}\nOther sessions were signed out. Change it after signing in.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
