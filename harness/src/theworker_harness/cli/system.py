"""Set up and check this computer: autostart, calendar, engines, doctor."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from .context import load_engines, open_home
from .output import ERROR, OK, CliError, clean, one_line, print_json, say, style, table
from .parse import Commands, add

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..home import Home


def _or_none(number: Callable[[str], float]) -> Callable[[str], float | None]:
    def read(text: str) -> float | None:
        return None if text.lower() == "none" else number(text)

    read.__name__ = "number or 'none'"
    return read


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

    caps = add(
        commands,
        "caps",
        "Set or remove what all work together may use in one day.",
        "worker caps --day-tokens 2000000 --day-usd 5",
        "system:caps",
    )
    caps.add_argument("--day-tokens", type=_or_none(int), default=argparse.SUPPRESS)
    caps.add_argument("--day-usd", type=_or_none(float), default=argparse.SUPPRESS)
    caps.add_argument(
        "--reserve",
        type=int,
        metavar="PERCENT",
        help="the part kept for what you start yourself",
    )
    caps.add_argument("--off", action="store_true", help="remove both caps")

    retry = add(
        commands,
        "retry",
        "Try a paused engine now instead of at its next time.",
        "worker retry claude",
        "system:retry",
    )
    retry.add_argument("engine", help="as `worker doctor` names it")

    status = add(
        commands,
        "status",
        "Whether work goes on, what runs and what comes next.",
        "worker status",
        "system:status",
    )
    status.add_argument("--json", action="store_true")
    add(
        commands,
        "pause",
        "Finish what runs and start nothing new.",
        "worker pause",
        "system:pause",
    )
    add(commands, "resume", "Go on after a pause or a stop.", "worker resume", "system:resume")
    add(
        commands,
        "stop",
        "End what runs, and start nothing until you say so.",
        "worker stop",
        "system:stop",
    )
    awake = add(
        commands,
        "awake",
        "Keep this computer from falling asleep while there is work.",
        "worker awake on",
        "system:awake",
    )
    awake.add_argument("state", choices=["on", "off"])

    doctor = add(commands, "doctor", "Check this setup.", "worker doctor", "system:doctor")
    doctor.add_argument("--json", action="store_true")


_STOPPING_S = 20.0


def _money(microusd: int) -> str:
    return f"${microusd / 1_000_000:,.2f}"


def _cap_words(home: Home) -> str:
    from ..core import caps

    found = caps.get(home)
    parts = [f"{found.tokens:,} tokens"] if found.tokens else []
    if found.microusd:
        parts.append(_money(found.microusd))
    if not parts:
        return "No cap for a day. Set one: worker caps --day-tokens N (or --day-usd N)."
    return (
        f"Cap for a day: {' and '.join(parts)}, {found.reserve_percent}% of it kept for what you"
        " start yourself. `worker caps` changes it."
    )


def say_use(home: Home) -> None:
    """The last seven days, the cap, and the engines that are paused."""
    from ..core import caps, pauses
    from . import render

    days = [d for d in caps.days(home, 7) if d.use.runs or d.use.questions]
    say("Use in the last 7 days:")
    if not days:
        say("  no runs")
    else:
        rows = []
        for d in days:
            notes = []
            if d.use.questions:
                notes.append(f"with {d.use.questions} question(s) about agents")
            if d.use.unmeasured:
                notes.append(f"{d.use.unmeasured} did not report tokens")
            cost = "unknown"
            if d.use.microusd or not d.use.unpriced:
                cost = _money(d.use.microusd)
                if d.use.unpriced:
                    notes.append(f"{d.use.unpriced} of unknown cost")
            tokens = f"{d.use.tokens:,}"
            if d.use.unmeasured and not d.use.tokens:
                tokens = "not reported"
            row = [f"{d.day:%a %d %b}", str(d.use.runs), tokens, cost, ", ".join(notes)]
            rows.append(row)
        table(rows, ["DAY", "RUNS", "TOKENS", "COST", ""])
    say(_cap_words(home))
    for paused in pauses.current(home):
        say(style(f"Paused: {paused.text}", "yellow"))
        say(f"  It said: {one_line(paused.detail, 200)}")
        say(f"  Next try: {render.clock(paused.probe_at)}. Now: worker retry {paused.name}")


def caps(args: argparse.Namespace) -> int:
    from ..core import caps as core
    from ..core.errors import CoreError

    home = open_home(args)
    before = core.get(home)
    tokens, microusd = before.tokens, before.microusd
    if hasattr(args, "day_tokens"):
        tokens = args.day_tokens
    if hasattr(args, "day_usd"):
        microusd = None if args.day_usd is None else round(args.day_usd * 1_000_000)
    if args.off:
        tokens, microusd = None, None
    reserve = before.reserve_percent if args.reserve is None else args.reserve
    if (tokens, microusd, reserve) != (before.tokens, before.microusd, before.reserve_percent):
        try:
            core.set_caps(
                home, home.owner, tokens=tokens, microusd=microusd, reserve_percent=reserve
            )
        except CoreError as error:
            raise CliError(str(error)) from error
        say("Changed. Work that a cap held is looked at again now.")
    say_use(home)
    return OK


def retry(args: argparse.Namespace) -> int:
    from ..core import pauses
    from ..core.errors import CoreError

    home = open_home(args)
    try:
        pauses.try_now(home, home.owner, args.engine)
    except CoreError as error:
        raise CliError(str(error)) from error
    say(
        f"One task tries {args.engine} again within a minute, if `worker up` or"
        " `worker autostart on` is on. `worker tick` does it now."
    )
    return OK


def autostart(args: argparse.Namespace) -> int:
    from .. import autostart as auto
    from . import render

    home = open_home(args)
    job = auto.job_for(home.path)
    module = auto.current()
    try:
        if args.state == "on":
            name = module.on(job)
            say(f"On: '{name}' starts due work at login and every minute.")
            say(f"Data folder: {job.home}")
            say(f"Output: {job.log}")
            say(auto.LIMITS)
            say(
                "Scheduled runs see your account's environment variables, "
                "not ones set in a single terminal."
            )
            say()
            say_use(home)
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
                say(f"Last looked for due work: {render.clock(moment)}, {seconds}s ago.")
            else:
                say("Last looked for due work: never.")
            if found.installed:
                say(auto.LIMITS)
    except auto.AutostartError as error:
        raise CliError(str(error)) from error
    return OK


def status(args: argparse.Namespace) -> int:
    from ..core import pictures, undo, work
    from ..store.db import stamp
    from . import render

    home = open_home(args)
    for said in undo.recover(home):
        say(style(said, "yellow"))
    found, awake = work.status(home), work.may_stay_awake(home)
    if args.json:
        since, due = found.since, found.next_due
        print_json(
            {
                "state": found.state,
                "since": stamp(since) if since else None,
                "running": found.running,
                "next_due": stamp(due) if due else None,
                "starts_due_work": render.nothing_will_wake_it(home) is None,
                "awake": awake,
                "pictures_bytes": pictures.size(home),
            }
        )
        return OK
    if found.since is None:
        say("Work goes on.")
    else:
        say(style(f"{found.state.capitalize()} since {render.clock(found.since)}.", "yellow"))
        say(work.held(home) or "")
    say(f"Running now: {found.running}")
    say(f"Next: {render.away(found.next_due) if found.next_due else 'nothing is planned'}")
    say(f"Keeps this computer awake for work: {'on' if awake else 'off'}")
    say(_pictures(home))
    if found.state != "stopped" and (warning := render.nothing_will_wake_it(home)):
        say(style(warning, "yellow"))
    return OK


def _pictures(home: Home) -> str:
    from ..core import pictures

    limits = pictures.settings(home)
    kept = f"{pictures.size(home) / 1024**2:.1f} MB"
    if not limits.enabled:
        return f"Pictures for undo: off; {kept} kept from before"
    return f"Pictures for undo: {kept}, kept {limits.days:g} days, at most {limits.max_gb:g} GB"


def pause(args: argparse.Namespace) -> int:
    from ..core import work

    home = open_home(args)
    work.pause(home, home.owner)
    running = work.status(home).running
    say("Paused. Nothing new starts, also after a restart, until `worker resume`.")
    if running:
        say(f"{running} still running. They are finished first.")
    return OK


def resume(args: argparse.Namespace) -> int:
    from ..core import work
    from . import render

    home = open_home(args)
    if work.state(home) == "on":
        say("Work goes on already.")
    else:
        work.go_on(home, home.owner)
        say("Work goes on.")
    if warning := render.nothing_will_wake_it(home):
        say(style(warning, "yellow"))
    return OK


def stop(args: argparse.Namespace) -> int:
    """Waits until the runs have ended, so that it is true when it says so."""
    import time

    from ..core import work

    home = open_home(args)
    work.stop(home, home.owner)
    deadline = time.monotonic() + _STOPPING_S
    while (running := work.status(home).running) and time.monotonic() < deadline:
        time.sleep(0.2)
    if running:
        say(f"{running} still running. If the program that ran them is gone, that is only a note.")
    say("Stopped. What was interrupted is tried again after `worker up` or `worker resume`.")
    return OK


def awake(args: argparse.Namespace) -> int:
    from ..core import work

    home = open_home(args)
    work.stay_awake(home, home.owner, args.state == "on")
    if args.state == "off":
        say("Off. This computer sleeps as its settings say.")
        return OK
    say(
        "On. While `worker up` runs, this computer does not fall asleep by itself when something"
        " runs or is due within 15 minutes."
    )
    say("The screen may go off. Closing the lid, choosing Sleep and an empty battery still win.")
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
        say(
            "Anyone with the link reads your task titles and whether schedules worked, but not"
            " their output. `--rotate` replaces it."
        )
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
        say()
        say_use(home)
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
    yield from _use_and_pauses(home)
    yield from _memory(home)
    yield Finding("undo", "ok", _pictures(home))
    yield _skill_log(home)
    if shutil.which("git"):
        yield Finding("git", "ok", "found")
    else:
        yield Finding(
            "git", "warn", "not found", "Install git to let subtasks work in separate copies."
        )


def _use_and_pauses(home: Home) -> Iterator[Finding]:
    from ..core import caps, pauses
    from . import render

    days = [d.use for d in caps.days(home, 7)]
    used = render.tokens_words(sum(d.tokens for d in days), sum(d.unmeasured for d in days))
    yield Finding("use", "ok", f"{sum(d.runs for d in days)} runs in 7 days: {used}")
    for paused in pauses.current(home):
        yield Finding(
            f"paused {paused.name}",
            "warn",
            f"{paused.text} It said: {one_line(paused.detail, 200)}",
            f"Next try {render.clock(paused.probe_at)}. Now: `worker retry {paused.name}`.",
        )


def _memory(home: Home) -> Iterator[Finding]:
    """The limit, and what is used now by each process of ours that works on something."""
    from ..core import holder
    from ..engines import memory

    limit = memory.in_words(memory.limit_mb())
    yield Finding("memory limit", "ok", f"{limit} for one run with all that it starts")
    rows = home.db.read().execute(
        "SELECT DISTINCT lease_owner AS name FROM tasks WHERE status = 'running'"
    )
    names = {r["name"] for r in rows} | {home.setting(holder.SERVER) or ""}
    try:
        for pid in sorted({pid for name in names if (pid := holder.pid_of(name))}):
            yield Finding("memory", "ok", _sizes(pid))
    except (OSError, subprocess.SubprocessError) as error:
        yield Finding("memory", "warn", f"what is used now cannot be read: {error}")


def _sizes(pid: int) -> str:
    from ..engines import memory

    parts = [f"TheWorker {memory.in_words(memory.of_process(pid) // 2**20)} (process {pid})"]
    for name, mb in sorted(memory.trees(pid), key=lambda t: -t[1]):
        parts.append(f"{clean(name)} with all it started {memory.in_words(mb)}")
    return "; ".join(parts)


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
    from ..core import when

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
    from ..core import work
    from . import render

    if why := work.held(home):
        yield Finding("work", "warn", why)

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
        yield Finding("last look for due work", "ok", f"{int(age.total_seconds())}s ago")  # type: ignore[union-attr]
    else:
        yield Finding(
            "last look for due work",
            "fail" if status.installed else "warn",
            "never" if age is None else f"{int(age.total_seconds() // 60)} minutes ago",
            f"Look in {home.path / 'tick.log'}."
            if status.installed
            else "Nothing on this computer starts due work.",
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
