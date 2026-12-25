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
    from datetime import datetime

    from ..core.tasks import Task
    from ..home import Home
    from ..types import Contract


def register(commands: Commands) -> None:
    def command(name: str, help_: str, example: str, handler: str) -> argparse.ArgumentParser:
        return add(commands, name, help_, example, f"tasks:{handler}")

    do = command(
        "do",
        "Create a task, run it now and say how it ended.",
        'worker do "make the tests pass" --check "python -m pytest -q" --protect "tests/*" --write',
        "do",
    )
    do.add_argument("goal")
    do.add_argument(
        "--check", action="append", default=[], help="a command that must exit 0 (no shell)"
    )
    do.add_argument(
        "--file-check",
        action="append",
        default=[],
        metavar="PATH[:TEXT]",
        help="a file that must exist, and contain TEXT if given",
    )
    do.add_argument(
        "--protect", action="append", default=[], metavar="GLOB", help="files that must not change"
    )
    do.add_argument("--engine", default="auto", help="see `worker engines` (default: auto)")
    do.add_argument("--model")
    do.add_argument(
        "--http-check",
        action="append",
        default=[],
        metavar="URL[=STATUS]",
        help="an address that must answer with STATUS (default 200)",
    )
    do.add_argument("--receipt", metavar="PATH", help="a file that must carry a signed receipt")
    do.add_argument("--receipt-key", metavar="KEY", help="the signer's Ed25519 public key, base64")
    do.add_argument(
        "--receipt-field",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="a field the signed receipt must have",
    )
    do.add_argument(
        "--write", action="store_true", help="let the engine change files (see what it says)"
    )
    do.add_argument(
        "--at", metavar="WHEN", help="start then, for example 'tomorrow 9am' or 'in 2h'"
    )
    do.add_argument("--every", metavar="WHEN", help="repeat, for example 'weekday 9am' or '2h'")
    do.add_argument("--dir", type=Path, default=Path("."), help="the folder to work in")
    do.add_argument("--max-usd", type=float, help="ask you before spending more than this")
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
    wake.add_argument("--detach", action="store_true", help="leave it to the next tick")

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
    """Split a --check the way this system does, without a shell."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        split = ctypes.windll.shell32.CommandLineToArgvW
        split.restype = ctypes.POINTER(wintypes.LPWSTR)
        count = ctypes.c_int()
        found = split(text, ctypes.byref(count)) if text.strip() else None
        argv = [found[i] for i in range(count.value)] if found else []
        if found:
            ctypes.windll.kernel32.LocalFree(found)
    else:
        import shlex

        try:
            argv = shlex.split(text)
        except ValueError as error:
            raise CliError(f"--check {text!r}: {error}", USAGE) from error
    if not argv:
        raise CliError("--check needs a command.", USAGE)
    if any(a in ("&&", "||", "|", ";", ">", ">>", "<") for a in argv):
        raise CliError(
            "--check runs one command without a shell. Use --check once per command, "
            "or put the steps in a script.",
            USAGE,
        )
    return argv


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
    from . import when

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
        say(f"Understood: {when.describe_rule(rule)}, first on {when.describe(first, tz)}.")
    elif start:
        say(f"Understood: {when.describe(start, tz)}.")
    return start, rule, tz


def do(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks
        from ..types import Limits
        from . import render

        workspace = args.dir.expanduser().resolve()
        if not workspace.is_dir():
            raise CliError(f"{workspace} is not a folder.", USAGE)
        home = open_home(args)
        engines = load_engines(home)
        _check_engine(engines, args.engine)
        if args.max_usd is not None:
            _check_money_limit(home, engines, args.engine)
        start, rule, tz = _schedule(args)
        contract = build_contract(args, workspace)
        limits = None
        if args.max_usd is not None:
            if args.max_usd <= 0:
                raise CliError("--max-usd must be more than 0.", USAGE)
            limits = Limits(max_microusd=round(args.max_usd * 1_000_000))
        task_id = tasks.create(
            home,
            home.owner,
            args.goal,
            workspace,
            engine=args.engine,
            model=args.model,
            access="workspace_write" if args.write else "read_only",
            contract=contract,
            limits=limits,
            start_at=start,
            rule=rule,
            tz=tz,
        )
        task = tasks.get(home, home.owner, task_id)
        say(f"Task {style(render.short(task_id), 'bold')} in {workspace}")
        for words in render.checks_in_words(task.contract):
            say(f"  done when: {words}")
        say_rights(home, engines, args.engine, task.access, task.contract)
        if start or rule or args.detach:
            return render.report(home, task)
        return run_now(home, task_id, engines, watch=args.watch)

    return _guarded(work)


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
    """Run what is due, showing this task's progress, then report."""
    import asyncio

    from ..core import tasks
    from . import render, runner

    try:
        asyncio.run(runner.run(home, engines, task_id, watch=watch))
    except KeyboardInterrupt:
        say()
        say("Stopped. The task is kept and will be tried again.")
        say(f"To drop it: worker cancel {render.short(task_id)}")
        return 130
    return render.report(home, tasks.get(home, home.owner, task_id))


# --- Looking --------------------------------------------------------------------------------------


def as_json(task: Task) -> dict[str, Any]:
    from dataclasses import asdict

    data = asdict(task)
    data["workspace"] = str(task.workspace)
    data["contract"] = task.contract.model_dump(mode="json")
    data["limits"] = task.limits.model_dump(mode="json")
    return data


def tasks_list(args: argparse.Namespace) -> int:
    from ..core import tasks
    from . import render

    home = open_home(args)
    found = tasks.list_(home, home.owner, open_only=args.open)
    if args.json:
        print_json([as_json(t) for t in found])
    elif not found:
        say('No tasks yet. Start one: worker do "goal" --check "command"')
    else:
        rows = [
            [
                render.short(t.id),
                render.status_word(t),
                render.away(t.wake.due_at) if t.wake else "",
                one_line(t.title, 60),
            ]
            for t in found
        ]
        table(rows, ["ID", "STATUS", "NEXT", "TITLE"])
    return OK


def show(args: argparse.Namespace) -> int:
    def work() -> int:
        from dataclasses import asdict

        from ..core import tasks
        from . import render

        home, task = _find(args)
        runs = tasks.runs(home, home.owner, task.id)
        if args.json:
            proofs = tasks.proofs(home, home.owner, task.id)
            print_json(
                as_json(task)
                | {"runs": [asdict(r) for r in runs], "proofs": [_proof(p) for p in proofs]}
            )
            return OK
        say(style(clean(task.title), "bold"))
        say(f"id        {task.id}")
        say(f"status    {render.status_word(task)}")
        say(f"folder    {task.workspace}")
        say(f"engine    {task.engine}{f' ({task.model})' if task.model else ''}")
        say(f"access    {task.access.replace('_', ' ')}")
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
            used = f"{tokens} tokens" if tokens else "tokens unknown"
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
        tasks.answer(home, home.owner, task.id, args.text)
        render.say_continues(home, task.id, "Answer stored.")
        return OK

    return _guarded(work)


def confirm(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import tasks
        from . import render

        home, task = _find(args)
        status = tasks.confirm_done(home, home.owner, task.id, args.yes, args.note)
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

        from ..core import approvals
        from . import render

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
        _check_can_count(home, task, changes)
        if not changes:
            raise CliError("Name a limit: --max-usd, --max-tokens or --max-attempts.", USAGE)
        tasks.raise_limits(home, home.owner, task.id, **changes)
        say("Limits changed.")
        render.report(home, tasks.get(home, home.owner, task.id))
        return OK

    return _guarded(work)
