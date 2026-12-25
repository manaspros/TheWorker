"""The commands that keep running, or that other programs run."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from .context import load_engines, open_home
from .output import OK, USAGE, CliError, say
from .parse import Commands, add

if TYPE_CHECKING:
    from ..home import Home

PORT = 8765


def register(commands: Commands) -> None:
    up = add(commands, "up", "Run due work and serve the web page.", "worker up", "serve:up")
    up.add_argument("--port", type=int, default=PORT)
    up.add_argument("--no-browser", action="store_true")

    add(commands, "tick", "Run what is due, once (for the OS timer).", "worker tick", "serve:tick")

    web = add(commands, "web", "Serve the web page only.", "worker web --port 9000", "serve:web")
    web.add_argument("--port", type=int, default=PORT)
    web.add_argument(
        "--hosted", action="store_true", help="logins, no commands or local CLIs; runs due work"
    )
    web.add_argument("--host", default="127.0.0.1", help="hosted only: the address to listen on")
    web.add_argument(
        "--allow-host", action="append", default=[], help="hosted only: your public host name"
    )
    web.add_argument(
        "--public-url",
        metavar="URL",
        help="hosted only: the https address people reach it at, needed to sign in to connections",
    )
    web.add_argument(
        "--proxy",
        action="append",
        default=[],
        metavar="ADDRESS",
        help="hosted only, repeatable: needed when your reverse proxy is on another machine. "
        "Without it, everyone behind that proxy shares one limit on failed sign-ins. "
        "A proxy on this machine is trusted already.",
    )
    web.add_argument("--invite", action="store_true", help="hosted only: print one signup code")

    add(commands, "mcp", "The harness tools for one run, over MCP.", "worker mcp", "serve:mcp")


def beat(home: Home) -> None:
    """Note that something is running ticks, for `doctor` and the warnings."""
    from ..store.db import now
    from .render import HEARTBEAT

    home.set_setting(HEARTBEAT, now())


def tick(args: argparse.Namespace) -> int:
    import asyncio

    from ..core import tick as core
    from ..store.db import now
    from .render import short

    home = open_home(args)
    engines = load_engines(home)
    # Only after the config loads: a tick that cannot run must not look like a heartbeat.
    beat(home)
    ran = asyncio.run(core.tick(home, engines))
    say(f"{now()} ran {len(ran)} task(s){': ' if ran else ''}{', '.join(map(short, ran))}")
    return OK


def up(args: argparse.Namespace) -> int:
    return _serve(args, hosted=False, ticks=True, browser=not args.no_browser)


def web(args: argparse.Namespace) -> int:
    if args.invite:
        if not args.hosted:
            raise CliError("Invite codes are for `worker web --hosted`.", USAGE)
        from ..web import auth

        say(auth.create_invite(open_home(args)))
        return OK
    if not args.hosted and (args.host != "127.0.0.1" or args.allow_host):
        raise CliError("The local page is only for this computer. Use --hosted to share.", USAGE)
    if not args.hosted and args.proxy:
        raise CliError("--proxy is for `worker web --hosted`.", USAGE)
    if not args.hosted and args.public_url:
        raise CliError("--public-url is for `worker web --hosted`.", USAGE)
    if not args.hosted:
        say("This serves the page only. `worker up` also runs due tasks.")
    return _serve(args, hosted=args.hosted, ticks=args.hosted, browser=False)


def _serve(args: argparse.Namespace, *, hosted: bool, ticks: bool, browser: bool) -> int:
    import socket
    import threading

    from ..web import app

    home = open_home(args)
    host = getattr(args, "host", "127.0.0.1") if hosted else "127.0.0.1"
    with socket.socket() as probe:
        # A connection, not a bind: Windows lets two programs bind one port in some cases.
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            raise CliError(f"Port {args.port} is in use. Choose another with --port.")
    engines = load_engines(home)
    if hosted:
        from ..engines import registry

        engines = registry.load(home, hosted=True)
    else:
        home.set_setting("web_port", str(args.port))
    stop = threading.Event()

    def heartbeat() -> None:
        while not stop.wait(60):
            beat(home)

    if ticks:
        beat(home)
        threading.Thread(target=heartbeat, daemon=True).start()
    public = getattr(args, "public_url", None)
    allowed = list(getattr(args, "allow_host", []))
    if hosted:
        if public:
            public = _public(public)
            allowed.append(urlsplit(public).netloc)
        _say_limits(home, public)
    say("Ctrl+C stops.")
    try:
        app.serve(
            home,
            engines,
            hosted=hosted,
            port=args.port,
            host=host,
            allowed_hosts=allowed,
            public_url=public,
            default_workspace=None if hosted else Path.cwd(),
            ticks=ticks,
            proxies=getattr(args, "proxy", []),
            open_browser=browser,
            announce=say,
        )
    finally:
        stop.set()
    return OK


def _public(address: str) -> str:
    parts = urlsplit(address.strip())
    if parts.scheme != "https" or not parts.netloc or parts.path.strip("/") or parts.query:
        raise CliError("--public-url is the server's https address without a path.", USAGE)
    return f"https://{parts.netloc}"


def _say_limits(home: Home, public: str | None) -> None:
    """What will not work here, before anybody finds out."""
    say("Hosted: no commands, jobs, Claude Code or Codex run on this server.")
    if public:
        say(f"People sign in to connections at {public}.")
        return
    rows = home.db.read().execute(
        "SELECT DISTINCT name FROM connections WHERE auth = 'oauth' AND status <> 'removed'"
    )
    names = ", ".join(r["name"] for r in rows.fetchall())
    which = f" Not usable until then: {names}." if names else ""
    say(
        "No --public-url, so nobody can sign in to a connection that needs a browser sign-in."
        f"{which} Connections with a key, or without sign-in, work."
    )


def mcp(args: argparse.Namespace) -> int:
    from .. import mcp_server
    from ..core.controls import EngineControls

    home = open_home(args)
    return mcp_server.serve(home, EngineControls(home))
