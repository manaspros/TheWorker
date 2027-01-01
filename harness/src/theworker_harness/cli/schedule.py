"""`worker schedule`: work that comes back. See docs/SCHEDULER.md.

The rules live in core/schedules.py, which the tool `schedule` and the page use too.
"""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING, Any

from .context import load_engines, open_home
from .output import (
    NEEDS_YOU,
    OK,
    USAGE,
    WILL_CONTINUE,
    CliError,
    clean,
    one_line,
    print_json,
    say,
    style,
)
from .parse import Commands, add
from .tasks import _find, _guarded, work_options

if TYPE_CHECKING:
    from datetime import datetime

    from ..core.schedules import Schedule
    from ..core.tasks import Task
    from ..core.watches import Watch
    from ..home import Home
    from ..types import Look


def register(commands: Commands) -> None:
    top = add(
        commands,
        "schedule",
        "Work that comes back: add, list, pause, edit and see what happened.",
        'worker schedule add "sort the inbox folder" --every "weekday 9am" --write',
        "schedule:list_",
    )
    actions: Any = top.add_subparsers(metavar="ACTION", parser_class=type(top))

    def action(name: str, help_: str, example: str, handler: str) -> argparse.ArgumentParser:
        return add(actions, name, help_, example, f"schedule:{handler}")

    action(
        "suggest",
        "Agent schedules that keep doing the same thing, and the job for each.",
        "worker schedule suggest",
        "suggest",
    )
    listing = action(
        "list", "Next time, last result, tokens and what is wrong.", "worker schedule", "list_"
    )
    listing.add_argument("--json", action="store_true")
    new = action(
        "add",
        "Make a schedule.",
        'worker schedule add "say what changed" --every 30m --if-changed prices.html',
        "new",
    )
    work_options(new)
    new.add_argument(
        "--skill", metavar="NAME", help="a job without a model: run this approved skill's command"
    )
    new.add_argument(
        "--replaces", metavar="ID", help="pause this schedule once the new one is made"
    )
    new.add_argument("--every", required=True, metavar="WHEN", help="for example 'weekday 9am'")
    new.add_argument("--at", metavar="WHEN", help="not before then")
    new.add_argument("--day-tokens", type=int, help="all runs of one day together use at most this")
    new.add_argument("--day-usd", type=float, help="all runs of one day together cost at most this")
    watch_options(new)

    for name, help_, example, handler in (
        ("show", "The rule, the next five times and the last results.", "show 3f9a", "show"),
        ("history", "Every time it was due, and what came of it.", "history 3f9a", "history"),
        ("edit", "Change when it runs or what it watches.", "edit 3f9a --every 2h", "edit"),
        ("pause", "Start nothing for now.", 'pause 3f9a --until "monday 9am"', "pause"),
        ("resume", "Go on after a pause.", "resume 3f9a", "resume"),
        ("run", "Run it once now. The plan stays.", "run 3f9a", "run_"),
        ("remove", "Never start it again. The history stays.", "remove 3f9a", "remove"),
    ):
        one = action(name, help_, f"worker schedule {example}", handler)
        one.add_argument("id", help="a schedule id or any unique start of one")
        if name == "edit":
            one.add_argument("--every", metavar="WHEN")
            watch_options(one)
            job_edit_options(one)
        if name in ("show", "history"):
            one.add_argument("--json", action="store_true")
        if name == "pause":
            one.add_argument("--until", metavar="WHEN", help="go on by itself then")
        if name == "run":
            one.add_argument("--detach", action="store_true", help="leave it to the next tick")

    preview_ = action(
        "preview",
        "What words about time mean, with the next exact times.",
        'worker schedule preview "last friday 5pm"',
        "preview",
    )
    preview_.add_argument("words")


def job_edit_options(parser: argparse.ArgumentParser) -> None:
    job = parser.add_argument_group("a job: you are shown what will run before it changes")
    job.add_argument("--run", action="append", metavar="CMD", help="the commands, all of them")
    env = job.add_mutually_exclusive_group()
    env.add_argument("--env", action="append", metavar="NAME", help="all the variables it gets")
    env.add_argument("--no-env", action="store_true", help="it gets no variable")
    job.add_argument("--tell", choices=("always", "change", "failure"))
    job.add_argument("--if-it-fails", choices=("tell", "agent"))
    job.add_argument("--timeout", metavar="TIME", help="for each command, as 90s or 10m")
    job.add_argument("--protect", action="append", default=[], metavar="GLOB")
    job.add_argument("--yes", action="store_true", help="do not ask; it is as you want it")


def watch_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--only-on-change",
        action="store_true",
        help="with a watch: no safety check once a day, only a change starts it",
    )
    what = parser.add_mutually_exclusive_group()
    what.add_argument(
        "--if-changed",
        action="append",
        metavar="FILES|ADDRESS",
        help="start only when these files, or what this address answers, changed",
    )
    what.add_argument(
        "--if-output-changed", metavar="CMD", help="start only when this command prints other text"
    )
    what.add_argument(
        "--unless-checks-pass", action="store_true", help="start only when the checks do not pass"
    )


def look_from(args: argparse.Namespace) -> Look | None:
    changed = getattr(args, "if_changed", None)
    command = getattr(args, "if_output_changed", None)
    if not changed and not command and not getattr(args, "unless_checks_pass", False):
        return None
    from ..types import ChecksLook, CommandLook, FilesLook, HttpLook
    from .tasks import split_command

    if command:
        return CommandLook(argv=split_command(command))
    if not changed:
        return ChecksLook()
    addresses = [c for c in changed if c.startswith(("http://", "https://"))]
    if not addresses:
        return FilesLook(patterns=[c.replace("\\", "/") for c in changed])
    if len(changed) > 1:
        raise CliError("--if-changed takes files, or one address. Not both, or more.", USAGE)
    return HttpLook(url=addresses[0])


def new(args: argparse.Namespace) -> int:
    """The same code as `worker do --every`."""
    from . import tasks

    if args.only_on_change and look_from(args) is None:
        raise CliError("--only-on-change goes with --if-changed or another watch.", USAGE)
    args.detach, args.watch = True, False
    replaced = (
        _find(argparse.Namespace(**{**vars(args), "id": args.replaces}))[1]
        if args.replaces
        else None
    )
    args.replaces = replaced.id if replaced else None
    if args.skill and (code := _guarded(lambda: _as_job(args))) != OK:
        return code
    code = tasks.do(args)
    if code not in (OK, WILL_CONTINUE):
        return code
    if replaced:
        from ..core import schedules

        home = open_home(args)
        schedules.pause(home, home.owner, replaced.id)
        say(
            f"Paused {schedules.short(replaced.id)}, not removed. `worker schedule resume` brings"
            " it back."
        )
    return OK


def _as_job(args: argparse.Namespace) -> int:
    """`--skill` is `--run` with the command that runs the skill's stored bytes."""
    import shlex

    from ..core import piece, saved
    from ..skills import registry
    from .tasks import input_values

    if args.run:
        raise CliError("--skill and --run do not go together.", USAGE)
    home = open_home(args)
    digest = registry.resolve(home, args.skill, by_name=True)
    skill = registry.show(home, digest)
    manifest = piece.read(registry.stored(home, digest))
    if registry.unusable(skill) or not skill.scripts_allowed or manifest is None:
        raise CliError(
            f"{skill.name} is not a skill with a command that you approved with its scripts.", USAGE
        )
    values = input_values(args.input)
    if sorted(values) != sorted(manifest.inputs):
        wanted = ", ".join(manifest.inputs) or "none"
        raise CliError(f"The inputs of {skill.name} are: {wanted}.", USAGE)
    args.goal = saved.fill(args.goal, values)
    command = [sys.executable, "-m", "theworker_harness.cli", "--home", str(home.path)]
    command += ["skills", "run", digest]
    for name, value in values.items():
        command += ["--input", f"{name}={value}"]
    args.commands = [command]
    args.run = [shlex.join(command)]  # only says that it is a job
    args.env = [*(args.env or []), *manifest.env]
    args.input = []
    return OK


def suggest(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import suggest as core

        home = open_home(args)
        found = core.find(home, home.owner)
        if not found:
            say(
                f"Nothing to suggest. It takes {core.RUNS} proven runs of an agent schedule that"
                " did the same."
            )
        for one in found:
            _say_suggestion(one)
        return OK

    return _guarded(work)


def _say_suggestion(found: Any) -> None:
    from ..core import schedules
    from ..core import suggest as core
    from .render import tokens_words

    name = schedules.short(found.task_id)
    used = tokens_words(found.tokens, found.unreported)
    say(f"{name}  {one_line(found.title, 60)}: the last {core.RUNS} proven runs used {used}.")
    if found.commands:
        say("  They ran the same commands. A job would do it with no model:")
        say(f"  {clean(core.command_line(found))}")
    else:
        say(f"  No job suggested: {clean(found.why_not)}.")


# --- Words ----------------------------------------------------------------------------------------


def say_times(times: list[datetime] | tuple[datetime, ...], tz: str, head: str = "Next") -> None:
    from ..core import when
    from . import render

    for number, at in enumerate(times):
        label = f"{head}: " if number == 0 else " " * (len(head) + 2)
        say(f"{label}{when.describe(at, tz)}, {render.away(at)}.")


def say_watch(watch: Watch) -> None:
    if watch.look.kind == "checks":
        when_, change = "its checks do not pass", "a failing check"
    else:
        when_, change = "that changed", "a change"
    say(f"At each of these times it looks at {watch.text}, and starts only if {when_}.")
    if watch.full_every is None:
        say(f"Only {change} starts it.")
    else:
        say(
            f"As a safety check it also starts once a day without {change}. `--only-on-change`"
            " switches that off."
        )


def say_state(home: Home, task: Task, count: int = 3) -> None:
    """Where a schedule stands: what runs it, and the next exact times."""
    from datetime import timedelta

    from ..core import schedules, when

    found = schedules.get(home, task.owner, task.id)
    words = f"{when.describe_rule(found.rule)} ({found.tz})"
    if found.state == "on":
        say(f"Scheduled {words}.")
        if found.watch:
            say_watch(found.watch)
        say_times(found.next[:count], found.tz)
    elif found.state == "paused":
        say(style(task.wake.reason if task.wake else "Paused.", "yellow"))
        say(f"Its rule: {words}.")
        until = task.wake.due_at if task.wake and "until" in task.wake.reason else None
        after = until - timedelta(microseconds=1) if until else None
        times = schedules.upcoming(found.rule, found.tz, count, after)
        say_times(times, found.tz, "Next when it goes on")
    elif found.state == "proposed":
        _say_proposals(home, task)
    else:
        say("It will not run again.")


def _say_proposals(home: Home, task: Task) -> None:
    from ..core import approvals, schedules

    name = schedules.short(task.id)
    for asked in approvals.pending(home, task.owner):
        if asked.task_id == task.id and asked.action in schedules.ACTIONS:
            for line in schedules.describe_proposal(asked.action, asked.payload):
                say(clean(line))
    say(f"  Allow:  worker approve {name}")
    say(f"  Refuse: worker deny {name}")


def _warn_first(home: Home, what: str = "this schedule will not run") -> None:
    from . import render

    if warning := render.nothing_will_wake_it(home):
        say(style(warning.replace("this will not continue by itself", what), "yellow"))


def _used(tokens: int | None, unreported: int, microusd: int | None, unpriced: int) -> str:
    from .render import tokens_words

    text = tokens_words(tokens, unreported)
    if not microusd:
        return text
    text = f"{text}, ${microusd / 1_000_000:.2f}"
    if unpriced:
        text += f" and {unpriced} run{'' if unpriced == 1 else 's'} of unknown cost"
    return text


# --- Commands -------------------------------------------------------------------------------------


def _schedule(args: argparse.Namespace) -> tuple[Home, Schedule]:
    from ..core import schedules

    home, task = _find(args)
    return home, schedules.get(home, home.owner, task.id)


def list_(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import schedules, when

        home = open_home(args)
        found = schedules.list_(home, home.owner)
        if getattr(args, "json", False):
            print_json([as_json(s) for s in found])
            return OK
        _warn_first(home, "no schedule runs")
        if not found:
            say('No schedules yet. Make one: worker schedule add "goal" --every "weekday 9am"')
            return OK
        for s in found:
            name = schedules.short(s.task.id)
            say(f"{style(name, 'bold')}  {one_line(s.task.title, 60)}")
            state = "" if s.state == "on" else f"  [{s.state}]"
            say(f"  {s.kind}, {when.describe_rule(s.rule)}{state}")
            if s.next:
                say_times(s.next[:1], s.tz, "  next")
            if s.last:
                at = when.describe(s.last.at, s.tz)
                say(f"  last: {at}: {one_line(s.last.text, 100)}")
                if s.last.result:
                    say(f"  it said: {one_line(s.last.result, 100)}")
            else:
                say(f"  last: it has not run yet ({s.tz})")
            _say_judgement(s)
            used = _used(s.tokens_7d, s.unreported_7d, s.microusd_7d, s.unpriced_7d)
            say(f"  in 7 days: {used}")
            for problem in s.wrong:
                say(style(f"  ! {clean(problem)}", "yellow"))
        _hint(home)
        return OK

    return _guarded(work)


def _hint(home: Home) -> None:
    from ..core import suggest as core

    for one in core.find(home, home.owner):
        if one.commands and core.first_time(home, one.task_id):
            say()
            _say_suggestion(one)


def _say_judgement(s: Schedule) -> None:
    from ..core import schedules

    if s.awaiting:
        name = schedules.short(s.awaiting)
        say(
            f"  Its newest result waits for you: `worker confirm {name} --yes` or `--no`. The next"
            " run replaces it if you do not answer."
        )
    if s.not_judged:
        many = "1 older result was" if s.not_judged == 1 else f"{s.not_judged} older results were"
        say(f"  {many} not judged. `worker schedule history {schedules.short(s.task.id)}`")


def as_json(found: Schedule) -> dict[str, Any]:
    from dataclasses import asdict

    from .tasks import as_json as task_json

    watch = None
    if found.watch:
        full = found.watch.full_every
        watch = {
            "look": found.watch.look.model_dump(),
            "full_every_s": int(full.total_seconds()) if full else None,
            "problem": found.watch.problem,
        }
    return {
        "id": found.task.id,
        "title": found.task.title,
        "rule": found.rule,
        "tz": found.tz,
        "state": found.state,
        "kind": found.kind,
        "next": [t.isoformat() for t in found.next],
        "watch": watch,
        "last": asdict(found.last) if found.last else None,
        "tokens_7d": found.tokens_7d,
        "microusd_7d": found.microusd_7d,
        "unreported_7d": found.unreported_7d,
        "unpriced_7d": found.unpriced_7d,
        "awaiting": found.awaiting,
        "not_judged": found.not_judged,
        "change": found.change,
        "wrong": list(found.wrong),
        "task": task_json(found.task),
    }


def show(args: argparse.Namespace) -> int:
    def work() -> int:
        from dataclasses import asdict

        from ..core import schedules, when
        from . import render

        home, s = _schedule(args)
        task = s.task
        if args.json:
            runs = schedules.history(home, home.owner, task.id)
            print_json(as_json(s) | {"runs": [asdict(e) for e in runs if e.kind == "run"]})
            return OK
        say(style(clean(task.title), "bold"))
        say(f"id        {task.id}")
        say(f"folder    {task.workspace}")
        contract = task.contract
        if s.kind == "job":
            contract = _say_job(home, task)
        else:
            say(f"kind      {s.kind}")
            say(f"engine    {task.engine}{f' ({task.model})' if task.model else ''}")
            say(f"access    {task.access.replace('_', ' ')}")
        if task.goal != task.title:
            say(f"goal      {clean(task.goal)}")
        if contract.__dict__["checks"]:
            for words in render.checks_in_words(contract):
                say(f"done when {words}")
        if task.limits.day_tokens:
            say(f"a day     at most {task.limits.day_tokens:,} tokens")
        if task.limits.day_microusd:
            say(f"a day     at most ${task.limits.day_microusd / 1_000_000:.2f}")
        say()
        if task.open:
            say_state(home, task, 5)
        else:
            say(f"{when.describe_rule(s.rule)} ({s.tz}). It ended and will not run again.")
        runs = [e for e in schedules.history(home, home.owner, task.id) if e.kind == "run"]
        if runs:
            say()
            say("Last results, newest first:")
        for entry in runs[:5]:
            _say_entry(entry, s.tz)
            if entry is runs[0] and entry.result:
                say("  It said:")
                for line in clean(entry.result).strip().splitlines()[:20]:
                    say(f"    {line}")
        _say_judgement(s)
        for problem in s.wrong:
            say(style(f"! {clean(problem)}", "yellow"))
        return OK

    return _guarded(work)


def _say_job(home: Home, task: Task) -> Any:
    """What a job runs. Returns its contract without the commands, which are the further checks."""
    import shlex

    from ..core import jobs

    job = jobs.of(home.db.read(), task)
    assert job is not None  # noqa: S101
    say("kind      job: no engine and no model")
    for step in job.steps:
        say(f"runs      {clean(shlex.join(step.argv))}  (at most {step.timeout_s:g} s)")
    if job.env:
        say(f"gets      {', '.join(job.env)}")
    say(f"tells you {job.tell}; if it fails: {job.on_fail}")
    return task.contract.model_copy(update={"checks": task.contract.checks[len(job.steps) :]})


def _say_entry(entry: Any, tz: str) -> None:
    from ..core import schedules, when

    say(f"{when.describe(entry.at, tz)}")
    text = clean(entry.text)
    if entry.kind == "run" and entry.occurrence_id:
        used = _used(entry.tokens, entry.unreported, entry.microusd, entry.unpriced)
        text = f"{text} {used}. `worker show {schedules.short(entry.occurrence_id)}`"
    say(f"  {text}")


def history(args: argparse.Namespace) -> int:
    def work() -> int:
        from dataclasses import asdict

        from ..core import schedules

        home, s = _schedule(args)
        entries = schedules.history(home, home.owner, s.task.id)
        if args.json:
            print_json([asdict(e) for e in entries])
            return OK
        if not entries:
            say("It has not been due yet.")
            if s.next:
                say_times(s.next[:1], s.tz)
        for entry in entries:
            _say_entry(entry, s.tz)
        return OK

    return _guarded(work)


def edit(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import jobs, schedules, when

        home, task = _find(args)
        rule = when.parse_every(args.every) if args.every else None
        look = look_from(args)
        planned = _plan_job(args, home, task)
        if planned:
            _say_change(planned)
            if not args.yes and not _agreed():
                return NEEDS_YOU
            jobs.change(home, home.owner, planned)
        if rule or look or args.only_on_change or not planned:
            schedules.edit(
                home,
                home.owner,
                task.id,
                rule=rule,
                look=look,
                only_on_change=args.only_on_change,
            )
        say("Changed, from the next time on. The history stays.")
        _warn_first(home)
        now = tasks_of(home, task.id)
        if now.repeats:
            say_state(home, now)
        return OK

    return _guarded(work)


def tasks_of(home: Home, task_id: str) -> Task:
    from ..core import tasks

    return tasks.get(home, home.owner, task_id)


def _plan_job(args: argparse.Namespace, home: Home, task: Task) -> Any:
    """The job as these options would make it, or None if they are not about a job."""
    given = (args.run, args.env, args.no_env, args.tell, args.if_it_fails, args.timeout)
    if not any(given) and not args.protect:
        return None
    from ..core import jobs
    from .tasks import _seconds, split_command

    return jobs.plan(
        home,
        home.owner,
        task.id,
        commands=[split_command(c) for c in args.run] if args.run else None,
        env=[] if args.no_env else args.env,
        tell=args.tell,
        on_fail=args.if_it_fails,
        timeout_s=_seconds(args.timeout) if args.timeout else None,
        protect=args.protect,
    )


def _say_change(planned: Any) -> None:
    import shlex

    job = planned.job
    say("It would run, without a shell and with no model:")
    for step in job.steps:
        say(f"  {clean(shlex.join(step.argv))}  (at most {step.timeout_s:g} s)")
    say(f"  gets: {', '.join(job.env) or 'no variable'}")
    say(f"  tells you {job.tell}; if it fails: {job.on_fail}")
    for script in planned.scripts:
        note = " (changed since you last accepted it)" if script.changed else ""
        say(f"{script.name}{note} says:")
        for line in clean(script.text).splitlines():
            say(f"  | {line}")


def _agreed() -> bool:
    if not sys.stdin.isatty():
        say("Nothing was changed. Read the above, then run this in a terminal, or add --yes.")
        return False
    if input("Change it to this? [y/N] ").strip().lower() == "y":
        return True
    say("Nothing was changed.")
    return False


def pause(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import schedules, when

        home, s = _schedule(args)
        until = when.parse_at(args.until, s.tz) if args.until else None
        schedules.pause(home, home.owner, s.task.id, until)
        say_state(home, schedules.get(home, home.owner, s.task.id).task)
        return OK

    return _guarded(work)


def resume(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import schedules

        home, task = _find(args)
        schedules.resume(home, home.owner, task.id)
        say("It goes on.")
        _warn_first(home)
        say_state(home, schedules.get(home, home.owner, task.id).task)
        return OK

    return _guarded(work)


def run_(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import schedules
        from .tasks import run_now

        home, task = _find(args)
        engines = load_engines(home)
        run_id = schedules.run_once(home, home.owner, task.id)
        say(f"Running it once now, as {schedules.short(run_id)}. The plan stays:")
        say_state(home, schedules.get(home, home.owner, task.id).task)
        if args.detach:
            return OK
        return run_now(home, run_id, engines)

    return _guarded(work)


def remove(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import schedules

        home, task = _find(args)
        schedules.remove(home, home.owner, task.id)
        say("Removed. It will not run again, so it has no next time. `history` still works.")
        return OK

    return _guarded(work)


def preview(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import clock, schedules, when
        from ..core.schedule import anchored

        tz = when.local_zone()
        now = clock.now()
        try:
            rule = when.parse_every(args.words)
        except when.WhenError as repeating:
            try:
                at = when.parse_at(args.words, tz, now)
            except when.WhenError as once:
                raise CliError(f"As a repeat: {repeating}\nAs one time: {once}", USAGE) from None
            say("One time, not a repeat (for `--at`):")
            say(f"  {when.describe(at, tz)}")
            return OK
        words = when.describe_rule(rule)
        say(f"{words[0].upper()}{words[1:]} ({tz}). The next five times:")
        for at in schedules.upcoming(anchored(rule, tz, now), tz, 5, now):
            say(f"  {when.describe(at, tz)}")
        return OK

    return _guarded(work)
