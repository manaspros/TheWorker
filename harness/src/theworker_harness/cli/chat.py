"""`worker` with no command: talk to an engine in this folder, one line at a time."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from .context import load_engines, open_home
from .output import NEEDS_YOU, OK, CliError, clean, complain, one_line, say, style
from .parse import Commands, add

if TYPE_CHECKING:
    from ..home import Home
    from ..types import Access, Engine

HELP = """/task [goal]    turn this into a task that keeps going until checks pass
/tasks          unfinished tasks
/engine [name]  show or change the engine (a new chat starts)
/quit           leave
Ctrl+C stops a reply. It does not leave."""


def register(commands: Commands) -> None:
    parser = add(
        commands, "chat", "Talk to an engine in this folder.", "worker chat --write", "chat:chat"
    )
    parser.add_argument("--engine", default="auto")
    parser.add_argument("--model")
    parser.add_argument("--bot", help="talk to a bot, which can use its connections")
    parser.add_argument("--write", action="store_true", help="let the engine change files")


class Session:
    def __init__(
        self,
        home: Home,
        engines: dict[str, Engine],
        workspace: Path,
        engine: str,
        model: str | None,
        access: Access,
    ) -> None:
        self.home = home
        self.engines = engines
        self.workspace = workspace
        self.engine = engine
        self.model = model
        self.access: Access = access
        self.chat_id: str | None = None
        self.bot_id: str | None = None
        self.bot_name = ""


def chat(args: argparse.Namespace) -> int:
    home = open_home(args)
    session = Session(
        home,
        load_engines(home),
        Path.cwd(),
        args.engine,
        args.model,
        "workspace_write" if args.write else "read_only",
    )
    if args.bot:
        from .bots import find_bot

        bot = find_bot(home, args.bot)
        session.bot_id, session.bot_name = bot.id, bot.name
        if session.engine == "auto":
            session.engine = bot.engine
    if session.engine != "auto" and session.engine not in session.engines:
        raise CliError(f"There is no engine '{session.engine}'. See `worker engines`.", 2)
    if not any(e.probe().available for e in session.engines.values()):
        raise CliError(
            "No engine can run here. `worker engines` says why, `worker demo` needs none."
        )
    interactive = sys.stdin.isatty()
    if interactive:
        say(f"worker in {session.workspace}. /help lists commands.")
    _rights(session)
    if session.bot_id:
        from .tasks import say_connections

        say_connections(home, session.engines, session.engine, session.bot_name)
    while True:
        try:
            line = input(style("> ", "cyan") if interactive else "").strip()
        except KeyboardInterrupt:
            say("\n(/quit leaves)")
            continue
        except EOFError:
            # On Windows Ctrl+C can arrive as EOF, with the interrupt right behind it.
            try:
                time.sleep(0.1)
            except KeyboardInterrupt:
                say("\n(/quit leaves)")
                continue
            return NEEDS_YOU if _cards(session) else OK
        if not line:
            continue
        if line.startswith("/"):
            if not _slash(session, line):
                return OK
            continue
        _reply(session, line)


def _rights(session: Session) -> None:
    from .tasks import say_rights

    say_rights(session.home, session.engines, session.engine, session.access, None)


def _slash(session: Session, line: str) -> bool:
    """Run one slash command. False means leave."""
    name, _, rest = line.partition(" ")
    rest = rest.strip()
    if name in ("/quit", "/exit"):
        return False
    try:
        if name == "/help":
            say(HELP)
        elif name == "/tasks":
            _open_tasks(session)
        elif name == "/engine":
            _engine(session, rest)
        elif name == "/task":
            _task(session, rest)
        else:
            say(f"There is no {name}.\n{HELP}")
    except CliError as error:
        complain(str(error))
    except KeyboardInterrupt:
        say("\nLeft it.")
    except EOFError:
        return False
    return True


def _open_tasks(session: Session) -> None:
    from ..core import tasks
    from . import render

    found = tasks.list_(session.home, session.home.owner, open_only=True)
    if not found:
        say("No unfinished tasks.")
    for task in found:
        say(f"{render.short(task.id)}  {render.status_word(task)}  {one_line(task.title, 60)}")


def _engine(session: Session, name: str) -> None:
    if not name:
        for found in session.engines.values():
            seen = found.probe()
            state = "ready" if seen.available else f"not available: {seen.detail}"
            say(f"{'*' if seen.name == session.engine else ' '} {seen.name}  {state}")
        say(f"Using: {session.engine}")
        return
    if name != "auto":
        if name not in session.engines:
            raise CliError(f"There is no engine '{name}'.")
        seen = session.engines[name].probe()
        if not seen.available:
            raise CliError(f"'{name}' cannot run: {seen.detail}")
    session.engine, session.chat_id, session.model = name, None, None
    say(f"Now using {name}. This starts a new chat.")
    _rights(session)


def _task(session: Session, goal: str) -> None:
    from ..core import chat as chats
    from ..core import tasks
    from ..core.errors import CoreError
    from . import render
    from .tasks import build_contract, by_program, run_now, say_rights

    goal = goal or input("What should be true when it is done? ").strip()
    if not goal:
        say("No task made.")
        return
    command = input("A command that proves it (Enter: you decide): ").strip()
    access = session.access
    if access == "read_only" and input("May it change files here? [y/N] ").strip().lower() == "y":
        access = "workspace_write"
    contract = build_contract(
        argparse.Namespace(check=[command] if command else [], file_check=[], protect=[]),
        session.workspace,
    )
    try:
        if session.chat_id is None:
            session.chat_id = chats.create_chat(
                session.home,
                session.home.owner,
                session.workspace,
                engine=session.engine,
                model=session.model,
                bot_id=session.bot_id,
            )
        task_id = chats.to_task(
            session.home,
            session.home.owner,
            session.chat_id,
            goal,
            access=access,
            contract=contract,
            by_program=by_program(),
        )
        task = tasks.get(session.home, session.home.owner, task_id)
    except CoreError as error:
        raise CliError(str(error)) from error
    say(f"Task {render.short(task_id)}")
    for words in render.checks_in_words(task.contract):
        say(f"  done when: {words}")
    say_rights(session.home, session.engines, session.engine, task.access, task.contract)
    run_now(session.home, task_id, session.engines)


def _reply(session: Session, text: str | None) -> None:
    """Send `text`, or with None let the chat go on after a call that waited."""
    import asyncio

    from ..core import chat as chats
    from ..core import work
    from ..core.errors import CoreError
    from .tasks import by_program

    async def stream() -> None:
        assert session.chat_id is not None  # noqa: S101
        who = (session.home, session.engines, session.home.owner, session.chat_id)
        printer = Printer()
        events = (
            chats.go_on(*who)
            if text is None
            else chats.send(*who, text, access=session.access, by_program=by_program())
        )
        try:
            async for event in events:
                printer.show(event)
        finally:
            printer.end()

    try:
        if session.chat_id is None:
            session.chat_id = chats.create_chat(
                session.home,
                session.home.owner,
                session.workspace,
                title=one_line(text or "New chat", 60),
                engine=session.engine,
                model=session.model,
                bot_id=session.bot_id,
            )
        asyncio.run(stream())
    except KeyboardInterrupt:
        say(style("\nReply stopped.", "yellow"))
    except CoreError as error:
        complain(str(error))
    if text is not None and work.state(session.home) == "stopped":
        say(style(work.held(session.home) or "", "yellow"))
    if text is not None:
        _serve_bot(session)


def _cards(session: Session) -> list[str]:
    """The requests of this chat that wait for the person."""
    if session.bot_id is None or session.chat_id is None:
        return []
    from ..connect import broker

    found = broker.cards(session.home, session.home.owner)
    return [c.id for c in found if c.chat_id == session.chat_id]


def _serve_bot(session: Session) -> None:
    """Ask for what the bot's calls wait for, make them, and let the reply go on."""
    import asyncio

    from ..connect import broker
    from ..connect.model import ConnectError
    from ..core import clock, halt, links, work
    from .signin import handle

    while waiting := _cards(session):
        assert session.chat_id is not None  # noqa: S101
        try:
            say()
            if not handle(session.home, waiting[0]):
                return
            if not work.held(session.home):
                step = broker.step(session.home, clock.now())
                asyncio.run(halt.until_stopped(session.home, step))
                asyncio.run(links.programs_go_on(session.home))
            if why := work.held(session.home):
                say(f"Your answer is kept. {why}")
                return
        except (ConnectError, CliError) as error:
            complain(str(error))
            return
        except (KeyboardInterrupt, EOFError):
            say("\nLeft it. The request still waits: `worker calls`")
            return
        conn = session.home.db.read()
        if broker.fresh(conn, session.chat_id) and not broker.open_calls(conn, session.chat_id):
            _reply(session, None)


_BOOKKEEPING = ("usage", "usage_estimated", "usage_includes_earlier_runs", "unknown_event")


class Printer:
    """Engine events as a readable stream."""

    def __init__(self) -> None:
        self.mid_line = False
        self.said = False

    def end(self) -> None:
        if self.mid_line:
            say()
            self.mid_line = False

    def line(self, text: str, colour: str = "dim") -> None:
        self.end()
        say(style(text, colour))

    def show(self, event: object) -> None:
        from ..types import Finished, Note, TextDelta, ToolFinished, ToolStarted

        if isinstance(event, TextDelta):
            text = clean(event.text)
            if text:
                sys.stdout.write(text)
                sys.stdout.flush()
                self.mid_line = not text.endswith("\n")
                self.said = True
        elif isinstance(event, ToolStarted):
            detail = ", ".join(f"{k}={one_line(str(v), 50)}" for k, v in event.input.items())
            self.line(f"  [{event.name}] {one_line(detail, 90)}".rstrip())
        elif isinstance(event, ToolFinished):
            if not event.ok:
                self.line(f"  failed: {one_line(event.output, 90)}", "red")
        elif isinstance(event, Note) and event.kind == "cut":
            removed = int(event.data.get("tokens_removed", 0))
            self.line(
                f"  (made room: about {removed:,} tokens of old searches left the conversation)"
            )
        elif isinstance(event, Note) and event.kind in _BOOKKEEPING:
            return
        elif isinstance(event, Note) and event.kind == "access_not_enforced":
            asked = "read only" if event.data.get("asked") == "read_only" else "this folder"
            self.line(f"  (This engine cannot be limited to {asked}. It can do what you can.)")
        elif isinstance(event, Note) and event.kind == "features_not_switched_off":
            self.line(
                "  (Your Codex apps, plugins and hooks could not be switched off for this run.)"
            )
        elif isinstance(event, Note):
            detail = ", ".join(f"{k}={one_line(str(v), 40)}" for k, v in event.data.items())
            self.line(f"  ({event.kind}: {detail})")
        elif isinstance(event, Finished):
            if event.text and not self.said:
                self.line(clean(event.text), "bold")
            if event.status != "ok":
                self.line(f"The engine stopped: {clean(event.error or event.status)}", "red")
            self.end()
