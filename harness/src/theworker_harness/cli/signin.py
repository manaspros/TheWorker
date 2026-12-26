"""`worker signin`, `signins` and `calls`: what a person is asked to do for a connection.

No secret is ever an argument or printed: keys and client secrets come from a hidden prompt.
"""

from __future__ import annotations

import argparse
import getpass
import sys
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .context import load_engines, open_home
from .output import (
    NEEDS_YOU,
    OK,
    USAGE,
    CliError,
    clean,
    one_line,
    print_json,
    say,
    style,
    table,
)
from .parse import Commands, add

if TYPE_CHECKING:
    from ..connect.model import Card, Done, OtherAccount
    from ..home import Home

WAIT_S = 600.0


def register(commands: Commands) -> None:
    signin = add(
        commands,
        "signin",
        "Sign in to a connection, or do what one of its requests asks.",
        "worker signin helper/linear",
        "signin:signin",
    )
    signin.add_argument("what", help="a connection (NAME or BOT/NAME) or a request id")

    signins = add(
        commands, "signins", "Who is signed in where.", "worker signins", "signin:signins"
    )
    signins.set_defaults(json=False)
    sub = signins.add_subparsers(dest="action", metavar="ACTION")
    listing = add(
        sub, "list", "Your sign-ins and your bots'.", "worker signins list", "signin:signins"
    )
    listing.add_argument("--json", action="store_true")
    remove = add(
        sub, "remove", "Sign out, and delete it.", "worker signins remove 3f9a", "signin:sign_out"
    )
    remove.add_argument("id")

    calls = add(
        commands,
        "calls",
        "What bots did with connections, and what waits for you.",
        "worker calls",
        "signin:record",
    )
    calls.set_defaults(json=False, bot=None)
    sub = calls.add_subparsers(dest="action", metavar="ACTION")
    listed = add(
        sub, "list", "The record of calls.", "worker calls list --bot helper", "signin:record"
    )
    listed.add_argument("--bot")
    listed.add_argument("--json", action="store_true")
    for name, help_ in (("approve", "Run this call."), ("deny", "Do not run this call.")):
        decide = add(sub, name, help_, f"worker calls {name} 3f9a", "signin:decide")
        decide.add_argument("id")


def guarded(work: Callable[[], int]) -> int:
    from ..connect.model import ConnectError

    try:
        return work()
    except ConnectError as error:
        raise CliError(str(error)) from error


def interactive() -> bool:
    """Whether someone can be asked. Windows calls its null device a terminal too."""
    if not sys.stdin.isatty():
        return False
    if sys.platform == "win32" and sys.stdin is sys.__stdin__:
        import ctypes

        kernel = ctypes.windll.kernel32
        return bool(kernel.GetConsoleMode(kernel.GetStdHandle(-10), ctypes.byref(ctypes.c_ulong())))
    return True


def yes(question: str, *, default: bool = False) -> bool:
    try:
        reply = input(f"{question} {'[Y/n]' if default else '[y/N]'} ").strip().lower()
    except EOFError:
        return False
    return default if not reply else reply in ("y", "yes")


def hidden(prompt: str) -> str:
    if not interactive():
        raise CliError("This needs a terminal: a key is typed at a hidden prompt.", USAGE)
    return getpass.getpass(prompt)


def base_url() -> str:
    """Where the browser returns to: the address `worker up` uses, which an app is registered at."""
    from .serve import PORT

    return f"http://127.0.0.1:{PORT}"


# --- One request ----------------------------------------------------------------------------------


def describe(card: Card) -> None:
    """Which bot, which service, whose account and what will run."""
    say(style(f"The bot '{clean(card.bot)}' needs you for {clean(card.connection)}.", "bold"))
    say(f"  service: {clean(card.server)}")
    if card.issuer and card.issuer != card.server:
        say(f"  you sign in at: {clean(card.issuer)}")
    account = f" ({clean(card.account)})" if card.account else ""
    say(f"  account: {card.account_words}{account}")
    if card.tool:
        say(f"  will run: {clean(card.tool)} {clean(card.arguments or '')}")
        if card.hidden:
            say("  Part of it looks like a key and is not shown.")
    if card.asked_by:
        say(f"  asked by: {clean(card.asked_by)}")
    say(f"  {clean(card.why)}")
    for line in (getattr(card, "program", None) or "").splitlines():
        say(f"  | {clean(line)}")


def command_for(card: Card) -> str:
    """What to type for this request."""
    if card.kind == "approve":
        return f"worker calls approve {card.id}   (or: worker calls deny {card.id})"
    return f"worker signin {card.id}"


def handle(home: Home, card_id: str) -> bool:
    """Show the request and do what it asks. True when it is done, False when it was left."""
    from ..connect import broker, signin

    card = signin.card(home, home.owner, card_id)
    done: Done | None = None
    describe(card)
    if not interactive():
        say(f"Run this in a terminal: {command_for(card)}")
        return False
    if card.kind == "approve":
        allowed = yes("Run exactly this?")
        broker.decide(home, home.owner, card.id, allowed, card.sign_in_id)
        say("Approved. It runs now." if allowed else "Refused. It will not run.")
        return True
    if card.kind == "allow":
        if not yes("You are signed in there already. Let this bot use that sign-in?"):
            return False
        done = signin.allow(home, home.owner, card.id, card.sign_in_id)
    elif card.kind == "key":
        key = hidden("Key (hidden, empty to leave it): ")
        if not key.strip():
            return False
        done = signin.give_key(home, home.owner, card.id, key)
    else:
        if not yes("Open the browser to sign in?", default=True):
            return False
        done = _in_browser(home, card.id)
    if done and done.other and not _use_other(home, done.other):
        return False
    say(style("Signed in.", "green"))
    _read_tools(home, card.connection_id)
    return True


def _use_other(home: Home, other: OtherAccount) -> bool:
    """The browser signed in another account than the one in use. Nothing has changed yet."""
    from ..connect import signin

    say(style("That is another account than the one in use. Nothing has changed yet.", "yellow"))
    say(f"  in use now: {clean(other.before or 'an account with no name')}")
    say(f"  signed in:  {clean(other.now or 'an account with no name')}")
    switch = yes("Use the new account from now on?")
    signin.confirm(home, home.owner, other.id, switch)
    if not switch:
        say("Nothing changed. The account that was in use stays.")
    return switch


def _read_tools(home: Home, connection_id: str) -> None:
    """An admin's first sign-in is when the tool list can be read."""
    import asyncio

    from ..connect import connections
    from ..connect.model import ConnectError

    try:
        if connections.tools(home, home.owner, connection_id):
            return
        asyncio.run(connections.refresh_tools(home, home.owner, connection_id))
        found = connections.tools(home, home.owner, connection_id)
    except ConnectError:
        return  # not an admin, or the server is away: `connections tools --refresh` says why
    print_tools(found)


def print_tools(found: list[Any]) -> None:
    if not found:
        say("No tools read yet.")
        return
    rows = [
        [clean(t.tool), t.policy, "yes" if t.read_only else "no", one_line(t.description, 60)]
        for t in found
    ]
    table(rows, ["TOOL", "POLICY", "SAYS READ ONLY", "DESCRIPTION"])
    say("'Read only' and the description are the service's own claims.")


def _in_browser(home: Home, card_id: str) -> Done | None:
    """None when the page of `worker up` took the sign-in, and asked what it had to ask."""
    import asyncio
    import secrets
    import webbrowser
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs, urlsplit

    from ..connect import signin

    came_back: list[str] = []

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            ours = parts.path.startswith("/oauth/") and "state" in parse_qs(parts.query)
            if ours:
                came_back.append(self.path)
            self.send_response(200 if ours else 404)
            self.send_header("content-type", "text/plain; charset=utf-8")
            self.end_headers()
            if ours:
                self.wfile.write(b"Go back to your terminal. You can close this tab.")

        def log_message(self, format: str, *args: object) -> None:
            pass  # the address holds the sign-in code

    base = base_url()
    port = int(base.rsplit(":", 1)[1])
    try:
        server = HTTPServer(("127.0.0.1", port), Callback)
    except OSError:
        _on_the_page(home, card_id, f"{base}/connect/{card_id}")
        return None
    with server:
        server.timeout = 1
        session = secrets.token_urlsafe(32)
        url = asyncio.run(
            signin.start(home, home.owner, card_id, session_id=session, base_url=base)
        )
        say("If the browser does not open, open this address yourself:")
        say(f"  {url}")
        webbrowser.open(url)
        say("Waiting for you to finish in the browser. Ctrl+C leaves it.")
        deadline = time.monotonic() + WAIT_S
        while not came_back:
            if time.monotonic() > deadline:
                raise CliError("The browser did not come back in time. Run the command again.")
            server.handle_request()
    return asyncio.run(signin.finish(home, home.owner, base + came_back[0], session_id=session))


def _on_the_page(home: Home, card_id: str, address: str) -> None:
    """Something listens on the port already, which is `worker up` as a rule. Its page signs in."""
    import webbrowser

    from ..connect import signin
    from ..connect.model import ConnectError

    say("The sign-in page of `worker up` is in use. Sign in there:")
    say(f"  {address}")
    webbrowser.open(address)
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        try:
            signin.card(home, home.owner, card_id)
        except ConnectError:
            return  # nothing waits any more
        time.sleep(1)
    raise CliError("Nobody signed in on the page in time. Run the command again.")


# --- The commands ---------------------------------------------------------------------------------


def signin(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import broker
        from ..connect import signin as core
        from .bots import find_connection

        home = open_home(args)
        waiting = broker.cards(home, home.owner)
        card_id = next((c.id for c in waiting if c.id.startswith(args.what)), None)
        if card_id is None and args.what.startswith(("ask_", "call_")):
            card_id = args.what
        if card_id is None:
            connection = find_connection(home, args.what)
            card_id = next(
                (c.id for c in waiting if c.connection_id == connection.id),
                None,
            ) or core.ask(home, home.owner, connection.id)
        task_id = core.card(home, home.owner, card_id).task_id
        if not handle(home, card_id):
            return NEEDS_YOU
        if task_id is None:
            return OK
        from .tasks import run_now

        say("The task that waited goes on.")
        return run_now(home, task_id, load_engines(home))

    return guarded(work)


def signins(args: argparse.Namespace) -> int:
    def work() -> int:
        from dataclasses import asdict

        from ..connect import signin as core
        from . import render

        home = open_home(args)
        found = core.mine(home, home.owner)
        if args.json:
            print_json([asdict(s) for s in found])
        elif not found:
            say("Nobody is signed in anywhere.")
        else:
            rows = [
                [
                    render.short(s.id),
                    "the bot's" if s.shared else "yours",
                    clean(s.account or "not named"),
                    clean(s.url),
                    clean(", ".join(s.used_by)),
                ]
                for s in found
            ]
            table(rows, ["ID", "WHOSE", "ACCOUNT", "SERVICE", "USED BY"])
        return OK

    return guarded(work)


def sign_out(args: argparse.Namespace) -> int:
    import asyncio

    def work() -> int:
        from ..connect import signin as core
        from .tasks import match

        home = open_home(args)
        found = match(args.id, [s.id for s in core.mine(home, home.owner)], "signin")
        core.sign_out(home, home.owner, found)
        asyncio.run(core.revoke_ended(home))
        say("Signed out. It is deleted here, and revoked at the service if the service allows it.")
        return OK

    return guarded(work)


def record(args: argparse.Namespace) -> int:
    def work() -> int:
        from dataclasses import asdict

        from ..connect import bots, broker
        from . import render
        from .bots import find_bot

        home = open_home(args)
        chosen = [find_bot(home, args.bot)] if args.bot else bots.list_(home, home.owner)
        found = [r for b in chosen for r in broker.record(home, home.owner, b.id)]
        found.sort(key=lambda r: r.at, reverse=True)
        waiting = broker.cards(home, home.owner)
        if args.json:
            print_json([asdict(r) for r in found])
            return OK
        for card in waiting:
            verb = "calls approve" if card.kind == "approve" else "signin"
            say(f"Waiting for you: {clean(card.why)}  `worker {verb} {card.id}`")
        if not found:
            say("No calls yet.")
            return OK
        rows = [
            [
                render.short(r.id),
                render.clock(r.at),
                clean(f"{r.bot}/{r.connection}"),
                clean(r.tool),
                r.status,
                clean(r.actor_name),
                one_line(r.arguments, 50),
            ]
            for r in found
        ]
        table(rows, ["ID", "WHEN", "CONNECTION", "TOOL", "STATUS", "FOR", "ARGUMENTS"])
        return OK

    return guarded(work)


def decide(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..connect import broker
        from . import render
        from .tasks import match

        home = open_home(args)
        waiting = [c for c in broker.cards(home, home.owner) if c.kind == "approve"]
        card_id = match(args.id, [c.id for c in waiting], "call")
        card = next(c for c in waiting if c.id == card_id)
        describe(card)
        allowed = args.action == "approve"
        broker.decide(home, home.owner, card_id, allowed, card.sign_in_id)
        say("Approved. It runs once, as shown." if allowed else "Refused. It will not run.")
        if card.task_id:
            render.say_continues(home, card.task_id, "The task goes on with that.")
        return OK

    return guarded(work)
