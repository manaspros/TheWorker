"""The commands that keep running, or that other programs run."""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from .context import load_engines, open_home
from .output import OK, USAGE, CliError, clean, say
from .parse import Commands, add

if TYPE_CHECKING:
    import socket

    from ..home import Home

PORT = 8765


def register(commands: Commands) -> None:
    up = add(commands, "up", "Run due work and serve the web page.", "worker up", "serve:up")
    up.add_argument("--port", type=int, default=PORT)
    up.add_argument("--no-browser", action="store_true")
    up.add_argument(
        "--unless-stopped",
        action="store_true",
        help="for a program that starts this by itself: respect an earlier `worker stop`",
    )
    up.add_argument(
        "--token-from-stdin",
        action="store_true",
        help="for a program that keeps this output in a file: it gives the token of the link as "
        "one line of input, and the link is printed without it",
    )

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
    web.add_argument(
        "--admin",
        metavar="NAME",
        help="hosted only: let this account manage the accounts, instead of the one that does now",
    )

    add(commands, "mcp", "The tools of TheWorker for one run, over MCP.", "worker mcp", "serve:mcp")


def beat(home: Home) -> None:
    """Note that something is running ticks, for `doctor` and the warnings."""
    from ..store.db import now
    from .render import HEARTBEAT

    home.set_setting(HEARTBEAT, now())


def tick(args: argparse.Namespace) -> int:
    import asyncio

    from ..core import tick as core
    from ..core import work
    from ..store.db import now
    from .render import short

    home = open_home(args)
    if why := work.held(home):
        say(f"{now()} {why}")
        return OK
    engines = load_engines(home)
    # Only after the config loads: a tick that cannot run must not look like a heartbeat.
    beat(home)
    ran = asyncio.run(core.tick(home, engines))
    say(f"{now()} ran {len(ran)} task(s){': ' if ran else ''}{', '.join(map(short, ran))}")
    if why := work.held(home):
        say(f"{now()} {why}")
    return OK


def up(args: argparse.Namespace) -> int:
    if args.unless_stopped:
        from ..core import work

        if work.state(home := open_home(args)) == "stopped":
            say(work.held(home) or "")
            return OK
    token = _given_token() if args.token_from_stdin else None
    return _serve(args, hosted=False, ticks=True, browser=not args.no_browser, token=token)


def _given_token() -> str:
    """One line. After it our input is empty, because the programs we start inherit it."""
    token = sys.stdin.readline(300).strip()
    if not re.fullmatch(r"[\w-]{32,200}", token, re.ASCII):
        raise CliError("--token-from-stdin needs a token of 32 or more letters and digits.", USAGE)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    return token


def web(args: argparse.Namespace) -> int:
    if args.invite:
        if not args.hosted:
            raise CliError("Invite codes are for `worker web --hosted`.", USAGE)
        from ..web import auth

        say(auth.create_invite(open_home(args)))
        return OK
    if args.admin:
        return _hand_over(args)
    if not args.hosted and (args.host != "127.0.0.1" or args.allow_host):
        raise CliError("The local page is only for this computer. Use --hosted to share.", USAGE)
    if not args.hosted and args.proxy:
        raise CliError("--proxy is for `worker web --hosted`.", USAGE)
    if not args.hosted and args.public_url:
        raise CliError("--public-url is for `worker web --hosted`.", USAGE)
    if not args.hosted:
        say("This serves the page only. `worker up` also runs due tasks.")
    return _serve(args, hosted=args.hosted, ticks=args.hosted, browser=False)


def _hand_over(args: argparse.Namespace) -> int:
    from ..connect import person
    from ..web import auth

    if not args.hosted:
        raise CliError("Accounts are for `worker web --hosted`.", USAGE)
    if person.an_agent():
        raise CliError("Only you can do this. An agent cannot.")
    try:
        name = auth.make_admin(open_home(args), args.admin)
    except auth.AuthError as error:
        raise CliError(str(error)) from error
    say(clean(f"{name} manages the accounts of this server now, and nobody else does."))
    return OK


def _serve(
    args: argparse.Namespace,
    *,
    hosted: bool,
    ticks: bool,
    browser: bool,
    token: str | None = None,
) -> int:
    from ..web import place

    home = open_home(args)
    host = getattr(args, "host", "127.0.0.1") if hosted else "127.0.0.1"
    try:
        sockets = place.bind(host, args.port)
    except place.PortTaken:
        raise CliError(f"Port {args.port} is in use. Choose another with --port.") from None
    except (OSError, OverflowError) as error:
        raise CliError(f"Cannot listen on {host}, port {args.port}: {error}", USAGE) from error
    try:
        return _serve_on(
            sockets, args, home, host, hosted=hosted, ticks=ticks, browser=browser, token=token
        )
    finally:
        for one in sockets:
            one.close()


def _serve_on(
    sockets: list[socket.socket],
    args: argparse.Namespace,
    home: Home,
    host: str,
    *,
    hosted: bool,
    ticks: bool,
    browser: bool,
    token: str | None,
) -> int:
    import threading

    from ..core import work
    from ..web import app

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
        from ..core import holder

        _begin(home)
        beat(home)
        home.set_setting(holder.SERVER, holder.new_name())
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
            token=token,
            announce=say,
            sockets=sockets,
        )
    finally:
        stop.set()
    if ticks and work.state(home) == "stopped":
        say(f"Stopped. {work.held(home)}")
    return OK


def _begin(home: Home) -> None:
    """The person starts the work, which ends a stop. A pause they end themselves."""
    from ..core import work

    if work.state(home) == "stopped":
        work.go_on(home, home.owner)
        say("Work was stopped. It goes on now.")
    elif why := work.held(home):
        say(why)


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
