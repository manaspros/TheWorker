"""Set up and check this computer: autostart, calendar, engines, doctor."""

from __future__ import annotations

import argparse
import shutil
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from .context import load_engines, open_home
from .output import ERROR, OK, CliError, clean, one_line, print_json, say, style, table
from .parse import Commands, add

if TYPE_CHECKING:
    from ..home import Home


def register(commands: Commands) -> None:
    auto = add(
        commands,
        "autostart",
        "Let the operating system continue waiting tasks.",
        "worker autostart on",
        "system:autostart",
    )
    auto.add_argument("state", choices=["on", "off", "status"])

    calendar = add(
        commands,
        "calendar",
        "See the coming wake-ups in your calendar app.",
        "worker calendar --export wakes.ics",
        "system:calendar",
    )
    calendar.add_argument("--url", action="store_true", help="print only the secret link")
    calendar.add_argument("--export", type=Path, metavar="FILE", help="write the feed to a file")
    calendar.add_argument(
        "--rotate", action="store_true", help="make a new link; the old one stops working"
    )

    engines = add(
        commands, "engines", "Which engines can run here.", "worker engines", "system:engines"
    )
    engines.add_argument("--json", action="store_true")

    doctor = add(commands, "doctor", "Check this setup.", "worker doctor", "system:doctor")
    doctor.add_argument("--json", action="store_true")


def autostart(args: argparse.Namespace) -> int:
    from .. import autostart as auto
    from . import render

    home = open_home(args)
    job = auto.job_for(home.path)
    module = auto.current()
    try:
        if args.state == "on":
            name = module.on(job)
            say(f"On: '{name}' runs `worker tick` at login and every minute.")
            say(f"Data folder: {job.home}")
            say(f"Output: {job.log}")
            say(auto.LIMITS)
            say(
                "Scheduled runs see your account's environment variables, "
                "not ones set in a single terminal."
            )
        elif args.state == "off":
            removed = module.off(job)
            say("Off." if removed else "It was not on. Nothing changed.")
        else:
            found = module.status(job)
            say(f"{'on' if found.installed else 'off'}: {found.detail} ({found.name})")
            last = home.setting(render.HEARTBEAT)
            if last:
                moment = datetime.fromisoformat(last)
                seconds = int((datetime.now(UTC) - moment).total_seconds())
                say(f"Last tick: {render.clock(moment)}, {seconds}s ago.")
            else:
                say("Last tick: never.")
            if found.installed:
                say(auto.LIMITS)
    except auto.AutostartError as error:
        raise CliError(str(error)) from error
    return OK


def calendar(args: argparse.Namespace) -> int:
    from .. import ics

    home = open_home(args)
    if args.export:
        try:
            args.export.write_bytes(ics.feed(home, home.owner))
        except OSError as error:
            raise CliError(f"Cannot write {args.export}: {error}") from error
        say(f"Wrote {args.export.resolve()}. It is a copy: export again after changes.")
        return OK
    token = ics.rotate(home, home.owner) if args.rotate else ics.secret(home, home.owner)
    port = home.setting("web_port", "8765")
    url = f"http://127.0.0.1:{port}/calendar/{token}.ics"
    say(url)
    if not args.url:
        say()
        say("Subscribe to this link in a calendar app on this computer, while `worker up` runs.")
        say("Calendar services on the web (Google, Outlook.com) cannot reach this computer;")
        say("for those use `worker calendar --export FILE` and import the file.")
        say("Anyone with the link can read your task titles. `--rotate` replaces it.")
    return OK


def engines(args: argparse.Namespace) -> int:
    from . import rights

    loaded = load_engines(open_home(args))
    found = [e.probe() for e in loaded.values()]
    if args.json:
        print_json([asdict(c) for c in found])
        return OK
    table(
        [
            [
                c.name,
                "ready" if c.available else "no",
                one_line(c.version or "", 30),
                clean(c.detail),
            ]
            for c in found
        ],
        ["ENGINE", "STATE", "VERSION", "DETAIL"],
    )
    if any(e.probe().available and rights.runs_as_you(e) for e in loaded.values()):
        say()
        say(style(rights.ENGINES_WARNING, "yellow"))
    return OK


@dataclass(frozen=True)
class Finding:
    check: str
    result: str  # ok, warn or fail
    detail: str
    todo: str = ""


def doctor(args: argparse.Namespace) -> int:
    home = open_home(args)
    found = list(_checks(home))
    if args.json:
        print_json([asdict(f) for f in found])
    else:
        colours = {"ok": "green", "warn": "yellow", "fail": "red"}
        for item in found:
            say(f"{style(item.result.ljust(4), colours[item.result])}  {item.check}: {item.detail}")
            if item.todo:
                say(f"      {item.todo}")
    return ERROR if any(f.result == "fail" for f in found) else OK


def _checks(home: Home) -> Iterator[Finding]:
    yield _folder(home)
    row = home.db.read().execute("PRAGMA quick_check").fetchone()
    mode = home.db.read().execute("PRAGMA journal_mode").fetchone()[0]
    yield Finding(
        "database",
        "ok" if row[0] == "ok" else "fail",
        f"quick check: {row[0]}; journal mode {mode}",
        "" if row[0] == "ok" else f"Copy {home.db.path} somewhere safe before anything else.",
    )
    yield _time_zone()
    yield from _engine_checks(home)
    yield from _timer(home)
    yield _skill_log(home)
    if shutil.which("git"):
        yield Finding("git", "ok", "found")
    else:
        yield Finding(
            "git", "warn", "not found", "Install git to let subtasks work in separate copies."
        )


def _folder(home: Home) -> Finding:
    text = str(home.path)
    synced = any(word in text for word in ("OneDrive", "Dropbox", "iCloud", "Google Drive"))
    if synced or text.startswith("\\\\"):
        return Finding(
            "data folder",
            "warn",
            f"{text} looks synced or on a network",
            "Sync tools can corrupt the database. Set WORKER_HOME to a local folder.",
        )
    return Finding("data folder", "ok", text)


def _time_zone() -> Finding:
    from . import when

    try:
        return Finding("time zone", "ok", when.local_zone())
    except when.WhenError as error:
        return Finding("time zone", "fail", "unknown", str(error))


def _engine_checks(home: Home) -> Iterator[Finding]:
    try:
        found = [e.probe() for e in load_engines(home).values()]
    except CliError as error:
        yield Finding("config", "fail", str(error), "Fix the file, then run doctor again.")
        return
    ready = [c.name for c in found if c.available]
    if ready:
        yield Finding("engines", "ok", f"ready: {', '.join(ready)}")
    else:
        yield Finding(
            "engines",
            "fail",
            "none can run",
            "Install Claude Code or Codex, or name a model in config.toml. `worker engines`.",
        )
    for capability in found:
        if not capability.available:
            yield Finding(f"engine {capability.name}", "warn", clean(capability.detail))


def _timer(home: Home) -> Iterator[Finding]:
    from .. import autostart as auto
    from . import render

    try:
        status = auto.current().status(auto.job_for(home.path))
    except auto.AutostartError as error:
        status = auto.Status(False, "", str(error))
    last = home.setting(render.HEARTBEAT)
    age = (datetime.now(UTC) - datetime.fromisoformat(last)) if last else None
    fresh = age is not None and age < timedelta(seconds=render.HEARTBEAT_STALE_S)
    if status.installed:
        yield Finding("autostart", "ok", status.detail)
    else:
        yield Finding(
            "autostart", "warn", status.detail, "`worker autostart on` continues waiting tasks."
        )
    if fresh:
        yield Finding("last tick", "ok", f"{int(age.total_seconds())}s ago")  # type: ignore[union-attr]
    else:
        yield Finding(
            "last tick",
            "fail" if status.installed else "warn",
            "never" if age is None else f"{int(age.total_seconds() // 60)} minutes ago",
            f"Look in {home.path / 'tick.log'}."
            if status.installed
            else "Nothing is running ticks.",
        )
    overdue = (
        home.db.read()
        .execute(
            "SELECT count(*) FROM wakes w JOIN tasks t ON t.next_wake_id = w.id"
            " WHERE w.status = 'pending' AND w.due_at < ?",
            (_stamp_ago(minutes=5),),
        )
        .fetchone()[0]
    )
    if overdue:
        yield Finding(
            "overdue work", "warn", f"{overdue} task(s) are past due", "Run `worker tick`."
        )


def _stamp_ago(*, minutes: int) -> str:
    from ..store.db import stamp

    return stamp(datetime.now(UTC) - timedelta(minutes=minutes))


def _skill_log(home: Home) -> Finding:
    from ..skills import registry
    from ..skills.package import SkillError

    try:
        entries = registry.verify_log(home)
    except SkillError as error:
        return Finding("skill log", "fail", str(error), "Do not trust skill approvals until fixed.")
    return Finding("skill log", "ok", f"{entries} entries, unbroken")
