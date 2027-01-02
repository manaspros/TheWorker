"""Create tasks, run them, and answer what they ask."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .context import load_engines, open_home
from .output import NEEDS_YOU, OK, USAGE, CliError, clean, one_line, print_json, say, style, table
from .parse import Commands, add

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Callable
    from datetime import datetime

    from ..core.tasks import Task
    from ..home import Home
    from ..types import Contract, Limits


def work_options(parser: argparse.ArgumentParser) -> None:
    """What `do` and `schedule add` both take."""
    parser.add_argument("goal")
    parser.add_argument(
        "--check", action="append", default=[], help="a command that must exit 0 (no shell)"
    )
    parser.add_argument(
        "--file-check",
        action="append",
        default=[],
        metavar="PATH[:TEXT]",
        help="a file that must exist, and contain TEXT if given",
    )
    parser.add_argument(
        "--protect", action="append", default=[], metavar="GLOB", help="files that must not change"
    )
    parser.add_argument("--engine", default="auto", help="see `worker engines` (default: auto)")
    parser.add_argument("--model")
    parser.add_argument(
        "--class",
        dest="task_class",
        metavar="NAME",
        help="the kind of work, such as code: results are counted by it (default: general)",
    )
    parser.add_argument("--bot", help="give it to a bot, with that bot's connections")
    parser.add_argument(
        "--http-check",
        action="append",
        default=[],
        metavar="URL[=STATUS]",
        help="an address that must answer with STATUS (default 200)",
    )
    parser.add_argument("--receipt", metavar="PATH", help="a file that must carry a signed receipt")
    parser.add_argument(
        "--receipt-key", metavar="KEY", help="the signer's Ed25519 public key, base64"
    )
    parser.add_argument(
        "--receipt-field",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="a field the signed receipt must have",
    )
    parser.add_argument(
        "--write", action="store_true", help="let the engine change files (see what it says)"
    )
    parser.add_argument("--dir", type=Path, default=Path("."), help="the folder to work in")
    parser.add_argument("--max-usd", type=float, help="ask you before spending more than this")
    parser.add_argument(
        "--input",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="a value for {NAME} in the goal; the same goal before the values is the same job",
    )
    job = parser.add_argument_group("a job: commands, and no model")
    job.add_argument(
        "--run", action="append", metavar="CMD", help="run this (no shell); repeat for more"
    )
    job.add_argument("--env", action="append", metavar="NAME", help="pass this variable to it")
    job.add_argument(
        "--tell", choices=("always", "change", "failure"), help="when to notify you (failure)"
    )
    job.add_argument(
        "--if-it-fails", choices=("tell", "agent"), help="agent: an engine looks into it (tell)"
    )
    job.add_argument("--timeout", metavar="TIME", help="for each command, as 90s or 10m (5m)")


def register(commands: Commands) -> None:
    def command(name: str, help_: str, example: str, handler: str) -> argparse.ArgumentParser:
        return add(commands, name, help_, example, f"tasks:{handler}")

    do = command(
        "do",
        "Create a task, run it now and say how it ended.",
        'worker do "make the tests pass" --check "python -m pytest -q" --protect "tests/*" --write',
        "do",
    )
    work_options(do)
    do.add_argument(
        "--draft",
        action="store_true",
        help="let the engine propose the checks; nothing of it runs before your yes",
    )
    do.add_argument(
        "--at", metavar="WHEN", help="start then, for example 'tomorrow 9am' or 'in 2h'"
    )
    do.add_argument("--every", metavar="WHEN", help="repeat, for example 'weekday 9am' or '2h'")
    how = do.add_mutually_exclusive_group()
    how.add_argument(
        "--watch",
        action="store_true",
        help="stay through later attempts until done or it needs you",
    )
    how.add_argument("--detach", action="store_true", help="create it and return at once")

    listing = command("tasks", "List tasks.", "worker tasks --open", "tasks_list")
    listing.add_argument("--open", action="store_true", help="only unfinished ones")
    listing.add_argument("--json", action="store_true")

    for name, help_, example, handler in (
        ("show", "One task: goal, checks, runs, what happens next.", "worker show 3f9a", "show"),
        ("cancel", "Stop a task for good.", "worker cancel 3f9a", "cancel"),
        ("why", "Which engine a task gets, with the counts behind it.", "worker why 3f9a", "why"),
    ):
        one = command(name, help_, example, handler)
        one.add_argument("id", help="a task id or any unique start of one")
        if name == "show":
            one.add_argument("--json", action="store_true")

    log = command("log", "What happened to a task.", "worker log 3f9a --follow", "log")
    log.add_argument("id")
    log.add_argument("--follow", action="store_true", help="keep printing until the task stops")
    log.add_argument("--json", action="store_true")

    answer = command(
        "answer", "Reply to a task that asked you.", 'worker answer 3f9a "use v2"', "answer"
    )
    answer.add_argument("id")
    answer.add_argument("text")

    confirm = command(
        "confirm",
        "Say whether work that only you can judge is done.",
        'worker confirm 3f9a --no --note "the totals are wrong"',
        "confirm",
    )
    confirm.add_argument("id")
    verdict = confirm.add_mutually_exclusive_group(required=True)
    verdict.add_argument("--yes", action="store_true")
    verdict.add_argument("--no", action="store_true")
    confirm.add_argument("--note", default="")

    for name, help_ in (("approve", "Allow"), ("deny", "Refuse")):
        decide = command(
            name, f"{help_} an action a task asked for.", f"worker {name} 3f9a", "decide"
        )
        decide.add_argument("id", help="a task or approval id")

    wake = command("wake", "Continue a task now instead of waiting.", "worker wake 3f9a", "wake")
    wake.add_argument("id")
    wake.add_argument("--detach", action="store_true", help="do not run it here; it runs by itself")

    accept = command(
        "accept",
        "Accept changes to a task's protected files.",
        "worker accept 3f9a",
        "accept",
    )
    accept.add_argument("id")
    accept.add_argument("--yes", action="store_true", help="do not ask; accept what is listed")

    limits = command(
        "limits",
        "Raise or remove the limits of a task.",
        "worker limits 3f9a --max-usd none",
        "limits",
    )
    limits.add_argument("id")
    limits.add_argument("--max-usd", type=_or_none(float), default=argparse.SUPPRESS)
    limits.add_argument("--max-tokens", type=_or_none(int), default=argparse.SUPPRESS)
    limits.add_argument("--max-attempts", type=int)
    limits.add_argument("--day-tokens", type=_or_none(int), default=argparse.SUPPRESS)
    limits.add_argument("--day-usd", type=_or_none(float), default=argparse.SUPPRESS)

    coming = command("next", "The coming wake-ups, in time order.", "worker next", "upcoming")
    coming.add_argument("--json", action="store_true")


def _or_none(number: Any) -> Any:
    def read(text: str) -> Any:
        return None if text.lower() == "none" else number(text)

    read.__name__ = "number or 'none'"
    return read


# --- Finding a task by the start of its id --------------------------------------------------------


def match(wanted: str, ids: list[str], what: str) -> str:
    """The one id that starts with `wanted`, with or without its `tsk_` style prefix."""
    if wanted in ids:
        return wanted
    found = [
        i
        for i in ids
        if wanted and (i.startswith(wanted) or i.rpartition("_")[2].startswith(wanted))
    ]
    if len(found) == 1:
        return found[0]
    if found:
        raise CliError(f"'{wanted}' matches {len(found)} {what}s. Type more of the id.", USAGE)
    raise CliError(f"No {what} starts with '{wanted}'. `worker {what}s` lists them.")


def resolve(home: Home, wanted: str) -> str:
    rows = home.db.read().execute("SELECT id FROM tasks WHERE owner = ?", (home.owner,))
    return match(wanted, [r["id"] for r in rows], "task")


def _find(args: argparse.Namespace) -> tuple[Home, Task]:
    from ..core import tasks

    home = open_home(args)
    return home, tasks.get(home, home.owner, resolve(home, args.id))


def _guarded(work: Any) -> int:
    from ..core.errors import CoreError

    try:
        return int(work())
    except CoreError as error:
        raise CliError(str(error)) from error


# --- do -------------------------------------------------------------------------------------------


def _json_ready(value: Any) -> Any:
    import json

    return json.loads(json.dumps(value, default=str))


def split_command(text: str) -> list[str]:
    from ..core import commands

    try:
        return commands.split_command(text)
    except ValueError as error:
        raise CliError(str(error), USAGE) from error


def _http_check(text: str) -> Any:
    import re

    from ..types import HttpCheck

    found = re.fullmatch(r"(.*)=(\d{3})", text)
    url, status = text, 200
    # In "?page=200" the number is the query's value; a status there is "?page=2=200".
    if found and ("?" not in found[1] or "=" in re.split(r"[?&]", found[1])[-1]):
        url, status = found[1], int(found[2])
    if not url.startswith(("http://", "https://")):
        raise CliError(f"--http-check {text!r}: start the address with http:// or https://", USAGE)
    return HttpCheck(url=url, status=status)


def _receipt_check(args: argparse.Namespace) -> Any:
    import base64

    from ..types import ReceiptCheck

    path = getattr(args, "receipt", None)
    key = getattr(args, "receipt_key", None)
    wanted = getattr(args, "receipt_field", [])
    if not path and not key and not wanted:
        return None
    if not path or not key:
        raise CliError("A receipt check needs both --receipt PATH and --receipt-key KEY.", USAGE)
    plain = key.strip().rstrip("=").replace("-", "+").replace("_", "/")
    try:
        size = len(base64.b64decode(plain + "=" * (-len(plain) % 4), validate=True))
    except ValueError:
        size = 0
    if size != 32:
        raise CliError("--receipt-key is not an Ed25519 public key (32 bytes, base64).", USAGE)
    fields: dict[str, str | bool | int | None] = {}
    for text in wanted:
        name, separator, value = text.partition("=")
        if not name or not separator:
            raise CliError(f"--receipt-field {text!r}: write it as name=value.", USAGE)
        fields[name] = _field_value(value)
    return ReceiptCheck(path=path.replace("\\", "/"), public_key=key.strip(), fields=fields)


def _field_value(text: str) -> str | bool | int | None:
    """true, false, null and whole numbers are JSON; write "123" in quotes to mean text."""
    import json

    try:
        value = json.loads(text)
    except ValueError:
        return text
    return value if value is None or isinstance(value, str | bool | int) else text


def build_contract(args: argparse.Namespace, workspace: Path) -> Contract | None:
    import shutil

    from ..core import contracts
    from ..types import CommandCheck, FileCheck

    checks: list[Any] = []
    for text in args.check:
        argv = split_command(text)
        if not shutil.which(argv[0]) and not (workspace / argv[0]).exists():
            say(style(f"Note: '{argv[0]}' is not on PATH. The check fails until it is.", "yellow"))
        checks.append(CommandCheck(argv=argv))
    for text in args.file_check:
        path, separator, contains = text.partition(":")
        if not path or (len(path) == 1 and separator):
            raise CliError(f"--file-check {text!r}: give a path inside the folder.", USAGE)
        checks.append(FileCheck(path=path.replace("\\", "/"), contains=contains or None))
    checks += [_http_check(text) for text in getattr(args, "http_check", [])]
    if receipt := _receipt_check(args):
        checks.append(receipt)
    if not checks and not args.protect:
        return None
    return contracts.record(workspace, checks, args.protect)


def _schedule(args: argparse.Namespace) -> tuple[datetime | None, str | None, str]:
    """(start, rule, zone), echoing exactly what was understood."""
    from datetime import UTC, datetime, timedelta

    if not args.at and not args.every:
        return None, None, "UTC"
    from ..core import when

    tz = when.local_zone()
    now = datetime.now(UTC)
    start = when.parse_at(args.at, tz, now) if args.at else None
    rule = when.parse_every(args.every) if args.every else None
    if rule:
        from ..core import schedule

        after = start - timedelta(minutes=1) if start else now
        first = schedule.next_occurrence(rule, tz, after)
        if first is None:
            raise CliError("That schedule never happens.", USAGE)
        start = first
        say(f"Understood: {when.describe_rule(rule)}.")
    elif start:
        say(f"Understood: {when.describe(start, tz)}.")
    return start, rule, tz


def _limits(args: argparse.Namespace) -> Limits | None:
    from ..types import Limits

    changes: dict[str, int] = {}
    for flag, field, scale in (
        ("max_usd", "max_microusd", 1_000_000),
        ("day_usd", "day_microusd", 1_000_000),
        ("day_tokens", "day_tokens", 1),
    ):
        value = getattr(args, flag, None)
        if value is None:
            continue
        if value <= 0:
            raise CliError(f"--{flag.replace('_', '-')} must be more than 0.", USAGE)
        changes[field] = round(value * scale)
    return Limits.model_validate(changes) if changes else None


def _full_every(args: argparse.Namespace) -> dict[str, Any]:
    return {"full_every": None} if getattr(args, "only_on_change", False) else {}


def by_program() -> bool:
    """Whether an agent or a script started this command, and not the person. The record says so."""
    from ..connect import person

    return person.is_a_run() or not person.at_a_terminal()


def _who_gave_it() -> Callable[[sqlite3.Connection, str], None] | None:
    from ..context import records

    return records.by_program if by_program() else None


def do(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks, watches
        from ..core.errors import CoreError
        from . import render, schedule

        workspace = args.dir.expanduser().resolve()
        if not workspace.is_dir():
            raise CliError(f"{workspace} is not a folder.", USAGE)
        draft = getattr(args, "draft", False)  # `schedule add` has none
        if draft:
            from . import drafting

            drafting.refuse_first(args)
        home = open_home(args)
        engines = load_engines(home)
        if args.run:
            if args.input:
                raise CliError("--input does not go with --run.", USAGE)
            return _do_job(args, home, engines, workspace)
        if given := [n for n in ("env", "tell", "if_it_fails", "timeout") if getattr(args, n)]:
            raise CliError(f"--{given[0].replace('_', '-')} goes with --run.", USAGE)
        bot = _bot(home, args.bot)
        engine = bot.engine if bot and args.engine == "auto" else args.engine
        _check_engine(engines, engine)
        if args.max_usd is not None or getattr(args, "day_usd", None) is not None:
            _check_money_limit(home, engines, engine)
        look = schedule.look_from(args)
        if args.every:
            schedule._warn_first(home)
        start, rule, tz = _schedule(args)
        contract = build_contract(args, workspace)
        limits = _limits(args)
        goal, also = _inputs(args)
        if draft:
            contract = drafting.contract(home, engines, args, workspace, goal, engine, bot)
            if contract is None:
                return NEEDS_YOU
        task_id = tasks.create(
            home,
            home.owner,
            goal,
            workspace,
            engine=args.engine,
            model=args.model,
            task_class="general" if args.task_class is None else args.task_class,
            bot_id=bot.id if bot else None,
            access="workspace_write" if args.write else "read_only",
            contract=contract,
            limits=limits,
            start_at=start,
            rule=rule,
            tz=tz,
            also=also,
        )
        if look:
            try:
                watches.set_watch(home, home.owner, task_id, look, **_full_every(args))
            except CoreError:
                tasks.cancel(home, home.owner, task_id, "What it should watch was refused.")
                raise
        task = tasks.get(home, home.owner, task_id)
        word = "Schedule" if rule else "Task"
        say(f"{word} {style(render.short(task_id), 'bold')} in {workspace}")
        if args.task_class is not None:
            say(f"  kind of work: {task.task_class}")
        for words in render.checks_in_words(task.contract):
            say(f"  done when: {words}")
        say_rights(home, engines, engine, task.access, task.contract)
        if bot:
            say_connections(home, engines, engine, bot.name)
        if start or rule or args.detach:
            return render.report(home, task, warn=not rule)
        return run_now(home, task_id, engines, watch=args.watch)

    return _guarded(work)


def _inputs(args: argparse.Namespace) -> tuple[str, Any]:
    """The goal with its values, and what stores the goal as it was before them."""
    given = _who_gave_it()
    if not args.input:
        return args.goal, given
    from ..core import saved

    values = input_values(args.input)
    goal = saved.fill(args.goal, values)

    def also(conn: sqlite3.Connection, task_id: str) -> None:
        if given:
            given(conn, task_id)
        saved.note_inputs(conn, _owner(conn, task_id), task_id, args.goal, values)

    return goal, also


def _owner(conn: sqlite3.Connection, task_id: str) -> str:
    return str(conn.execute("SELECT owner FROM tasks WHERE id = ?", (task_id,)).fetchone()[0])


def input_values(given: list[str]) -> dict[str, str]:
    values = {}
    for item in given:
        name, equals, value = item.partition("=")
        if not equals:
            raise CliError(f"--input is NAME=VALUE, not {item!r}.", USAGE)
        values[name] = value
    return values


def _seconds(text: str | None) -> float:
    if text is None:
        return 300.0
    import re

    found = re.fullmatch(r"(\d+)\s*([smh]?)", text.strip().lower())
    seconds = int(found[1]) * {"": 1, "s": 1, "m": 60, "h": 3600}[found[2]] if found else 0
    if not 1 <= seconds <= 3600:
        raise CliError("--timeout is from 1s to 1h, for example 90s or 10m.", USAGE)
    return float(seconds)


def _do_job(args: argparse.Namespace, home: Home, engines: dict[str, Any], workspace: Path) -> int:
    import os
    import shlex

    from ..core import jobs, watches
    from ..core.errors import CoreError
    from . import render, schedule

    agent = args.if_it_fails == "agent"
    for flag, given in (
        ("--model", args.model),
        ("--bot", args.bot),
        ("--class", args.task_class),
        ("--engine", args.engine != "auto" and not agent),
        ("--write", args.write and not agent),
        ("--unless-checks-pass", getattr(args, "unless_checks_pass", False)),
    ):
        if given:
            raise CliError(f"{flag} does not go with --run: a job uses no engine.", USAGE)
    if agent:
        _check_engine(engines, args.engine)
    look = schedule.look_from(args)
    # `--skill` gives the command as a list, so that no quoting has to carry it.
    commands = getattr(args, "commands", None) or [split_command(text) for text in args.run]
    env = list(dict.fromkeys(args.env or []))
    if bad := next((name for name in env if "=" in name), None):
        raise CliError(f"--env takes a name only: --env {bad.partition('=')[0]}", USAGE)
    checked = build_contract(args, workspace)
    extra = [c for c in checked.checks if c.kind != "person"] if checked else []
    if args.every:
        schedule._warn_first(home)
    start, rule, tz = _schedule(args)
    done = jobs.contract(
        workspace,
        commands,
        timeout_s=_seconds(args.timeout),
        extra=extra,
        protect=args.protect,
    )
    stored = jobs.settings(
        len(commands),
        env=env,
        tell=args.tell or "failure",
        on_fail=args.if_it_fails or "tell",
        write=args.write,
        engine=args.engine,
    )
    task_id = jobs.create(
        home,
        home.owner,
        args.goal,
        workspace,
        done,
        stored,
        limits=_limits(args),
        start_at=start,
        rule=rule,
        tz=tz,
        also=_who_gave_it(),
    )
    if rule and getattr(args, "replaces", None):
        from ..core import replaced

        replaced.note(home, task_id, args.replaces)
    if look:
        try:
            watches.set_watch(home, home.owner, task_id, look, **_full_every(args))
        except CoreError:
            from ..core import tasks

            tasks.cancel(home, home.owner, task_id, "What it should watch was refused.")
            raise
    word = "Schedule" if rule else "Task"
    say(f"{word} {style(render.short(task_id), 'bold')} in {workspace}")
    say("  A job: no engine and no model.")
    for argv in commands:
        say(f"  runs: {clean(shlex.join(argv))}")
    for words in render.checks_in_words(done.model_copy(update={"checks": extra})) if extra else []:
        say(f"  also done when: {words}")
    if env:
        say(f"  gets: {', '.join(env)}. Read when it runs, never stored or shown.")
        if missing := [name for name in env if name not in os.environ]:
            say(style(f"  Not set here now: {', '.join(missing)}.", "yellow"))
    names = jobs.scripts(workspace, commands)
    if names:
        say(
            f"  It runs only while {', '.join(names)} stays as it is now, or you accept the change."
        )
    else:
        say("  It names no script in this folder, so a change of one is not noticed.")
    say("  Write it to bear being run again: a job that is cut off runs once more.")
    task = _task_of(home, task_id)
    if start or rule or args.detach:
        return render.report(home, task, warn=not rule)
    return run_now(home, task_id, engines, watch=args.watch)


def _task_of(home: Home, task_id: str) -> Task:
    from ..core import tasks

    return tasks.get(home, home.owner, task_id)


def _check_engine(engines: dict[str, Any], wanted: str) -> None:
    if wanted == "auto":
        if not any(e.probe().available for e in engines.values()):
            raise CliError("No engine can run here. `worker engines` says why.")
        return
    if wanted not in engines:
        raise CliError(
            f"There is no engine '{wanted}'. Choose from: auto, {', '.join(engines)}.", USAGE
        )
    found = engines[wanted].probe()
    if not found.available:
        raise CliError(f"The engine '{wanted}' cannot run: {found.detail}")


def _bot(home: Home, wanted: str | None) -> Any:
    if wanted is None:
        return None
    from .bots import find_bot

    return find_bot(home, wanted)


def say_connections(home: Home, engines: dict[str, Any], wanted: str, bot: str) -> None:
    """Which bot works, and a warning when the engine cannot use its connections."""
    name = _would_work(home, engines, wanted)
    say(f"  bot: {clean(bot)}")
    if name is not None and not engines[name].probe().tools:
        say(style(f"  The engine '{name}' cannot use the bot's connections.", "yellow"))


def _would_work(home: Home, engines: dict[str, Any], wanted: str) -> str | None:
    """The engine that will work. With auto, the one that would be picked now."""
    from ..core import reward

    if wanted != "auto":
        return wanted
    ready = [name for name, e in engines.items() if e.probe().available]
    return reward.choose(home, "general", ready).engine if ready else None


def _check_can_count(home: Home, task: Task, changes: dict[str, object]) -> None:
    from . import rights

    wanted = [n for n in ("max_tokens", "max_microusd") if changes.get(n) is not None]
    engine = load_engines(home).get(task.engine) if wanted else None
    if engine is None:
        return
    if stuck := rights.cannot_measure(engine) & set(wanted):
        option = "--max-tokens" if "max_tokens" in stuck else "--max-usd"
        raise CliError(
            f"The engine '{task.engine}' does not report what {option} counts, so the task would "
            f"stop again. Use `{option} none` instead.",
            USAGE,
        )


def _check_money_limit(home: Home, engines: dict[str, Any], wanted: str) -> None:
    from . import rights

    name = _would_work(home, engines, wanted)
    if name is None or "max_microusd" not in rights.cannot_measure(engines[name]):
        return
    others = [
        n
        for n, e in engines.items()
        if e.probe().available and "max_microusd" not in rights.cannot_measure(e)
    ]
    instead = f", or choose with --engine one that does ({', '.join(others)})" if others else ""
    raise CliError(
        f"The engine '{name}' does not report what a run costs, so --max-usd cannot be kept. "
        f"Leave out --max-usd{instead}.",
        USAGE,
    )


def say_rights(
    home: Home, engines: dict[str, Any], wanted: str, access: Any, contract: Contract | None
) -> None:
    """What the engine that will work can do. With auto, the one that would be picked now."""
    from . import rights

    if wanted == "auto":
        picked = _would_work(home, engines, wanted)
        if picked is None:
            return
        wanted = picked
        say(f"  engine: {wanted} (auto)")
    said, *warning = rights.describe(wanted, engines[wanted], access, contract)
    say(f"  {said}")
    for line in warning:
        say(style(f"  {line}", "yellow"))


def run_now(home: Home, task_id: str, engines: dict[str, Any], *, watch: bool = False) -> int:
    """Run what is due, showing this task's progress, then report. What a bot needs from the
    person at the terminal is asked on the way, and the task goes on after it."""
    import asyncio

    from ..core import tasks
    from . import render, runner

    try:
        while True:
            asyncio.run(runner.run(home, engines, task_id, watch=watch))
            if not _did_what_it_needs(home, task_id):
                break
    except KeyboardInterrupt:
        say()
        say("Stopped. The task is kept and will be tried again.")
        say(f"To drop it: worker cancel {render.short(task_id)}")
        return 130
    return render.report(home, tasks.get(home, home.owner, task_id))


def _did_what_it_needs(home: Home, task_id: str) -> bool:
    from ..connect import broker
    from .signin import guarded, handle, interactive

    task = tasks_get(home, task_id)
    if task.waiting_kind != "connection" or not interactive():
        return False
    card = next((c for c in broker.cards(home, home.owner) if c.task_id == task_id), None)
    if card is None:
        return False
    say()
    return bool(guarded(lambda: int(handle(home, card.id))))


def tasks_get(home: Home, task_id: str) -> Task:
    from ..core import tasks

    return tasks.get(home, home.owner, task_id)


# --- Looking --------------------------------------------------------------------------------------


def as_json(task: Task) -> dict[str, Any]:
    from dataclasses import asdict

    data = asdict(task)
    data["workspace"] = str(task.workspace)
    data["contract"] = task.contract.model_dump(mode="json")
    data["limits"] = task.limits.model_dump(mode="json")
    return data


def tasks_list(args: argparse.Namespace) -> int:
    from ..core import schedules, tasks
    from . import render

    home = open_home(args)
    found = tasks.list_(home, home.owner, open_only=args.open)
    if args.json:
        print_json([as_json(t) for t in found])
    elif not found:
        say('No tasks yet. Start one: worker do "goal" --check "command"')
    else:
        replaced = schedules.not_judged_ids(home, home.owner)
        rows = [
            [
                render.short(t.id),
                render.status_word(t, replaced),
                render.away(t.wake.due_at) if t.wake else "",
                one_line(t.title, 60),
            ]
            for t in found
        ]
        table(rows, ["ID", "STATUS", "NEXT", "TITLE"])
    return OK


def _unreported(run: Any) -> bool:
    """The engine gave no count of tokens, so its zeros are not a measurement."""
    zero = not run.usage.input_tokens + run.usage.output_tokens
    return not run.usage.known or (zero and run.cost_microusd is None)


def show(args: argparse.Namespace) -> int:
    def work() -> int:
        from dataclasses import asdict

        from ..core import schedules, tasks
        from . import render

        home, task = _find(args)
        runs = tasks.runs(home, home.owner, task.id)
        if args.json:
            proofs = tasks.proofs(home, home.owner, task.id)
            stored = []
            for run in runs:
                data = asdict(run)
                if _unreported(run):
                    data["usage"] |= dict.fromkeys(
                        ("input_tokens", "cached_tokens", "output_tokens")
                    )
                stored.append(data)
            print_json(as_json(task) | {"runs": stored, "proofs": [_proof(p) for p in proofs]})
            return OK
        say(style(clean(task.title), "bold"))
        say(f"id        {task.id}")
        replaced = schedules.not_judged_ids(home, home.owner)
        say(f"status    {render.status_word(task, replaced)}")
        say(f"folder    {task.workspace}")
        say(f"engine    {task.engine}{f' ({task.model})' if task.model else ''}")
        say(f"access    {task.access.replace('_', ' ')}")
        say(f"kind      {task.task_class}")
        say(f"attempts  {task.attempts} of {task.limits.max_attempts}")
        if task.goal != task.title:
            say(f"goal      {clean(task.goal)}")
        for words in render.checks_in_words(task.contract):
            say(f"done when {words}")
        for run in runs[-5:]:
            cost = "cost unknown"
            if run.cost_microusd is not None:
                cost = f"${run.cost_microusd / 1_000_000:.4f}"
            tokens = run.usage.input_tokens + run.usage.output_tokens
            used = "tokens not reported" if _unreported(run) else f"{tokens} tokens"
            say(
                f"run       {render.clock(run.started_at)}  {run.engine} {run.status}, "
                f"{used}, {cost}"
            )
        render.report(home, task, full=True)
        return OK

    return _guarded(work)


def _proof(proof: Any) -> dict[str, Any]:
    from dataclasses import asdict

    data = asdict(proof)
    data["results"] = [r.model_dump() for r in proof.results]
    return data


def log(args: argparse.Namespace) -> int:
    def work() -> int:
        from . import runner

        home, task = _find(args)
        try:
            runner.print_log(home, task.id, follow=args.follow, as_json=args.json)
        except KeyboardInterrupt:
            return 130
        return OK

    return _guarded(work)


def upcoming(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from ..core import tasks
    from . import render

    home = open_home(args)
    found = tasks.list_(home, home.owner, open_only=True, limit=1000)
    waiting = sorted((t for t in found if t.wake), key=lambda t: t.wake.due_at)  # type: ignore[union-attr]
    if args.json:
        print_json(
            [
                {"task_id": t.id, "title": t.title, "status": t.status}
                | _json_ready(asdict(t.wake))  # type: ignore[arg-type]
                for t in waiting
            ]
        )
        return OK
    if not waiting:
        say("Nothing is waiting.")
        return OK
    for task in waiting:
        assert task.wake is not None  # noqa: S101
        say(f"{render.clock(task.wake.due_at)}  ({render.away(task.wake.due_at)})")
        say(f"  {render.short(task.id)}  {one_line(task.title, 70)}")
        say(f"  {one_line(task.wake.reason, 90)}")
    warning = render.nothing_will_wake_it(home)
    if warning:
        say(style(warning, "yellow"))
    return OK


def why(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import reward
        from . import render

        home, task = _find(args)
        engines = load_engines(home)
        available = [name for name, e in engines.items() if e.probe().available]
        if not available and task.engine == "auto":
            raise CliError("No engine can run here. `worker engines` says why.")
        named = None if task.engine == "auto" else task.engine
        choice = reward.choose(home, task.task_class, available, named=named)
        say(f"{render.short(task.id)} (kind of work: {task.task_class}): {choice.engine}")
        say(clean(choice.reason))
        if any(c.passed or c.failed for c in choice.counts):
            table(
                [
                    [
                        c.arm,
                        str(c.passed),
                        str(c.failed),
                        str(c.tokens) if c.tokens else "unknown",
                        "unknown"
                        if c.unknown_cost_runs and not c.known_cost_microusd
                        else f"${c.known_cost_microusd / 1_000_000:.4f}",
                        str(c.unknown_cost_runs),
                    ]
                    for c in choice.counts
                ],
                ["ENGINE", "PASSED", "FAILED", "TOKENS", "KNOWN COST", "RUNS OF UNKNOWN COST"],
            )
        else:
            say("No proofs counted yet for this kind of work.")
        return OK

    return _guarded(work)


# --- What the person does -------------------------------------------------------------------------


def answer(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks
        from . import render

        home, task = _find(args)
        tasks.answer(home, home.owner, task.id, args.text, by_program=by_program())
        render.say_continues(home, task.id, "Answer stored.")
        return OK

    return _guarded(work)


def confirm(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks
        from . import render

        home, task = _find(args)
        status = tasks.confirm_done(
            home, home.owner, task.id, args.yes, args.note, by_program=by_program()
        )
        after = tasks.get(home, home.owner, task.id)
        if status == "done":
            return render.report(home, after)
        if args.yes:
            say("Noted. The other checks run next, and they decide.")
            return run_now(home, task.id, load_engines(home))
        say("Noted: not done. Your note goes to the next attempt.")
        render.report(home, after)
        return OK

    return _guarded(work)


def decide(args: argparse.Namespace) -> int:
    def work() -> int:
        import json

        from ..core import approvals, schedules, tasks
        from . import render, schedule

        home = open_home(args)
        waiting = approvals.pending(home, home.owner)
        by_id = [
            a
            for a in waiting
            if a.id.startswith(args.id) or a.id.rpartition("_")[2].startswith(args.id)
        ]
        if not by_id:
            task_id = resolve(home, args.id)
            by_id = [a for a in waiting if a.task_id == task_id]
        if not by_id:
            raise CliError("That task is not asking for approval.")
        if len(by_id) > 1:
            listed = ", ".join(f"{a.id} ({a.action})" for a in by_id)
            raise CliError(f"More than one approval matches: {listed}. Name one.", USAGE)
        asked = by_id[0]
        yes = args.command == "approve"
        say(f"{'Allowing' if yes else 'Refusing'}: {asked.action}")
        if asked.action in schedules.ACTIONS:
            for line in schedules.describe_proposal(asked.action, asked.payload):
                say(clean(line))
            approvals.decide(home, home.owner, asked.id, yes)
            say()
            schedule.say_state(home, tasks.get(home, home.owner, asked.task_id))
            return OK
        say(clean(json.dumps(asked.payload, indent=2, default=str)))
        approvals.decide(home, home.owner, asked.id, yes)
        render.say_continues(home, asked.task_id, "Done.")
        return OK

    return _guarded(work)


def wake(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks
        from . import render

        home, task = _find(args)
        engines = load_engines(home)
        tasks.wake_now(home, home.owner, task.id)
        if args.detach:
            render.say_continues(home, task.id, "Woken.")
            return render.exit_code(tasks.get(home, home.owner, task.id))
        return run_now(home, task.id, engines)

    return _guarded(work)


def cancel(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks
        from . import render

        home, task = _find(args)
        tasks.cancel(home, home.owner, task.id)
        say(f"Cancelled {render.short(task.id)}.")
        return OK

    return _guarded(work)


def accept(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks

        home, task = _find(args)
        contract, changed = tasks.protected_changes(task)
        if not changed:
            say("No protected file differs from what was recorded, so there is nothing to accept.")
            return OK
        say("Protected files that differ from what was recorded (contents as short hashes):")
        for name, before, now in changed:
            word = "added" if before is None else "removed" if now is None else "changed"
            hashes = " -> ".join(h.removeprefix("sha256:")[:12] for h in (before, now) if h)
            say(f"  {word:8} {clean(name)}  {hashes}")
        if not args.yes:
            if not sys.stdin.isatty():
                raise CliError(
                    "Nothing was accepted. Read the files, then run this in a terminal, "
                    "or add --yes.",
                    USAGE,
                )
            if input("Accept these files as they are now? [y/N] ").strip().lower() != "y":
                say("Nothing was accepted.")
                return NEEDS_YOU
        tasks.accept_protected(home, home.owner, task.id, contract)
        say("Accepted. The checks run against these files now.")
        return run_now(home, task.id, load_engines(home))

    return _guarded(work)


def limits(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks
        from . import render

        home, task = _find(args)
        changes: dict[str, object] = {}
        if hasattr(args, "max_usd"):
            usd = args.max_usd
            changes["max_microusd"] = None if usd is None else round(usd * 1_000_000)
        if hasattr(args, "max_tokens"):
            changes["max_tokens"] = args.max_tokens
        if args.max_attempts is not None:
            changes["max_attempts"] = args.max_attempts
        if hasattr(args, "day_tokens"):
            changes["day_tokens"] = args.day_tokens
        if hasattr(args, "day_usd"):
            usd = args.day_usd
            changes["day_microusd"] = None if usd is None else round(usd * 1_000_000)
        _check_can_count(home, task, changes)
        if not changes:
            raise CliError(
                "Name a limit: --max-usd, --max-tokens, --max-attempts, --day-tokens or --day-usd.",
                USAGE,
            )
        tasks.raise_limits(home, home.owner, task.id, **changes)
        say("Limits changed.")
        render.report(home, tasks.get(home, home.owner, task.id))
        return OK

    return _guarded(work)
