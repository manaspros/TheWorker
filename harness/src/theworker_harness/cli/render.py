"""How tasks, checks, times and events read to a person."""

from __future__ import annotations

import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from ..core import when
from .output import (
    ERROR,
    NEEDS_YOU,
    OK,
    WILL_CONTINUE,
    clean,
    one_line,
    say,
    style,
)

if TYPE_CHECKING:
    from ..core.tasks import Task
    from ..home import Home
    from ..types import Contract

HEARTBEAT = "last_tick"
_ON_YOU = ("person", "approval", "budget", "connection")
HEARTBEAT_STALE_S = 180
_MARK = {
    "pass": "green",
    "fail": "red",
    "error": "red",
    "tampered": "red",
    "needs_person": "yellow",
}


def short(identifier: str) -> str:
    prefix, _, rest = identifier.rpartition("_")
    return f"{prefix}_{rest[:8]}" if prefix else rest[:8]


def zone() -> str:
    """This computer's zone, or UTC when it cannot be told (times are still exact)."""
    try:
        return when.local_zone()
    except when.WhenError:
        return "UTC"


def tokens_words(tokens: int | None, unreported: int) -> str:
    """Tokens of some runs. What a run did not report is unknown, never nothing."""
    if unreported and not tokens:
        return "tokens not reported"
    text = f"{tokens:,} tokens" if tokens else "no tokens"
    if not unreported:
        return text
    theirs = (
        "run that did not report its own" if unreported == 1 else "runs that did not report theirs"
    )
    return f"{text}, and {unreported} {theirs}"


def clock(moment: datetime) -> str:
    return when.describe(moment, zone())


def away(moment: datetime) -> str:
    seconds = int((moment - datetime.now(UTC)).total_seconds())
    if seconds <= 0:
        return "due now"
    if seconds < 90:
        return f"in {seconds}s"
    if seconds < 90 * 60:
        return f"in {round(seconds / 60)} min"
    if seconds < 36 * 3600:
        return f"in {round(seconds / 3600)} h"
    return f"in {round(seconds / 86400)} days"


def status_word(task: Task, not_judged: frozenset[str] = frozenset()) -> str:
    if task.id in not_judged:
        return "not judged"
    if task.status == "waiting_on" and task.repeats:
        return "proposed" if task.waiting_kind == "approval" else "paused"
    if task.status == "waiting_on":
        if task.waiting_kind in _ON_YOU:
            return "waiting on you"
        return f"waiting on {task.waiting_kind}"
    if task.status == "waiting_wake":
        return "scheduled" if task.repeats else "will continue"
    return "working" if task.status == "running" else task.status


def checks_in_words(contract: Contract) -> list[str]:
    words = []
    for check in contract.checks:
        if check.kind == "command":
            argv = ["python" if a == sys.executable else a for a in check.argv]
            words.append(f"command `{' '.join(argv)}` exits {check.expect_exit}")
        elif check.kind == "file":
            extra = f" and contains {check.contains!r}" if check.contains else ""
            words.append(f"file {check.path} exists{extra}")
        elif check.kind == "http":
            words.append(f"GET {check.url} returns {check.status}")
        elif check.kind == "receipt":
            words.append(f"{check.path} carries a valid signed receipt")
        else:
            words.append(f"you say yes to: {check.question}")
    if contract.protected:
        files = sum(len(found) for found in contract.protected.values())
        words.append(f"{files} protected file(s) unchanged ({', '.join(contract.protected)})")
    return [clean(w) for w in words]


def say_checks(results: Any, *, full: bool = False) -> None:
    for result in results:
        status, detail = _field(result, "status"), _field(result, "detail")
        # The harness's own interpreter has a long path that only hides the command.
        shown = clean(detail).replace(sys.executable, "python").replace("'python'", "python")
        lines = shown.strip().splitlines() or [""]
        say(f"  {style(status.ljust(5), _MARK.get(status, 'dim'))} {lines[0]}")
        rest = lines[1:]
        if not full and len(rest) > 8:
            # The end matters as much as the start: that is where warnings and totals are.
            rest = [*rest[:3], f"... {len(rest) - 7} more lines: `worker show`", *rest[-4:]]
        for line in rest:
            say(f"        {line}")


def _field(result: Any, name: str) -> str:
    return str(result[name] if isinstance(result, Mapping) else getattr(result, name))


def nothing_will_wake_it(home: Home) -> str | None:
    """A warning when no timer or server starts due work, so waiting work would sit still."""
    last = home.setting(HEARTBEAT)
    if last:
        age = (datetime.now(UTC) - datetime.fromisoformat(last)).total_seconds()
        if age < HEARTBEAT_STALE_S:
            return None
    from .. import autostart

    try:
        if autostart.current().status(autostart.job_for(home.path)).installed:
            return None
    except autostart.AutostartError:
        pass
    return (
        "Nothing on this computer starts due work yet, so this will not continue by itself.\n"
        "Run `worker autostart on` once, or keep `worker up` open."
    )


def exit_code(task: Task) -> int:
    if task.status == "done":
        return OK
    if task.status in ("failed", "cancelled", "expired"):
        return ERROR
    if task.status == "waiting_on" and task.waiting_kind in _ON_YOU:
        return NEEDS_YOU
    return WILL_CONTINUE


def say_continues(home: Home, task_id: str, done: str) -> None:
    """After the person did something: what now, in a line."""
    name = short(task_id)
    if warning := nothing_will_wake_it(home):
        say(f"{done} To go on now: `worker wake {name}`.")
        say(style(warning, "yellow"))
    else:
        say(f"{done} It goes on within a minute, or now with `worker wake {name}`.")


def report(home: Home, task: Task, *, full: bool = False, warn: bool = True) -> int:
    """Say plainly where a task stands: proven done, what happens next, or what it needs."""
    from ..core import claims, contracts, schedules, tasks

    proofs = tasks.proofs(home, task.owner, task.id)
    results = proofs[-1].results if proofs else ()
    name = short(task.id)
    say()
    if task.status == "done":
        if unproven := contracts.not_checked(home.db.read(), task.id):
            say(unproven.text)
        else:
            say(style("Proven done.", "green") + " These checks passed:")
        say_checks(results, full=full)
    elif task.status == "cancelled" and task.id in schedules.not_judged_ids(home, task.owner):
        say(
            "Not judged: a newer run of its schedule replaced it, so it is neither proven nor"
            f" failed. `worker log {name}` shows its result."
        )
    elif task.status in ("failed", "cancelled", "expired"):
        say(style(f"This task is {task.status}.", "red") + f" `worker log {name}` shows why.")
    elif task.status == "running":
        say(f"Another worker process is on it now. `worker log {name} --follow` shows it.")
    elif task.wake and not task.attempts and task.wake.kind == "start" and not task.repeats:
        say(f"It starts {clock(task.wake.due_at)}, {away(task.wake.due_at)}.")
    elif task.repeats and task.wake:
        from .schedule import say_state

        say_state(home, task)
    elif exit_code(task) == NEEDS_YOU:
        say(style("Not done. It is waiting on you:", "yellow") + f" {clean(task.waiting_on or '')}")
        if results:
            say_checks(results, full=full)
        _say_how_to_reply(home, task, any(r.status == "needs_person" for r in results))
        if task.wake:
            say(f"If you do nothing, it reminds you {clock(task.wake.due_at)}.")
    else:
        say(style("Not done yet.", "yellow"))
        if results:
            say_checks(results, full=full)
        if task.status == "waiting_on":
            say(clean(task.waiting_on or ""))
        if task.wake:
            say(f"It continues by itself: {clock(task.wake.due_at)}, {away(task.wake.due_at)}.")
            if task.status == "waiting_wake":
                say(f"Why then: {clean(task.wake.reason)}")
    if found := claims.lines(claims.last(home.db.read(), task.id)):
        say("Its report, against the log:")
        for line in found:
            say(f"  {clean(line)}")
    if warn and task.status in ("waiting_wake", "waiting_on"):
        warning = nothing_will_wake_it(home)
        if warning:
            say(style(warning, "yellow"))
    return exit_code(task)


def _say_how_to_reply(home: Home, task: Task, needs_yes: bool) -> None:
    from ..core import approvals

    name = short(task.id)
    said = task.waiting_on or ""
    if task.waiting_kind in ("person", "budget") and "`worker " in said:
        if "worker cancel" not in said:
            say(f"  Stop it: worker cancel {name}")
    elif task.waiting_kind == "connection":
        _say_what_the_bot_needs(home, task)
    elif task.waiting_kind == "approval":
        for asked in approvals.pending(home, task.owner):
            if asked.task_id == task.id:
                say(f"  It asks to: {asked.action} {one_line(str(asked.payload), 200)}")
        say(f"  Allow:  worker approve {name}")
        say(f"  Refuse: worker deny {name}")
    elif task.waiting_kind == "budget":
        say(f"  Raise the limit: worker limits {name} --max-usd AMOUNT  (or --max-tokens N)")
        say(f"  Stop it:         worker cancel {name}")
    elif needs_yes:
        say(f"  It is done:     worker confirm {name} --yes")
        say(f'  It is not done: worker confirm {name} --no --note "what is missing"')
    else:
        say(f'  Reply:   worker answer {name} "your answer"')
        say(f"  Stop it: worker cancel {name}")


def _say_what_the_bot_needs(home: Home, task: Task) -> None:
    from ..connect import broker
    from .signin import command_for, describe

    cards = [c for c in broker.cards(home, task.owner) if c.task_id == task.id]
    for card in cards:
        describe(card)
        say(f"  Do it:   {command_for(card)}")
    if not cards:
        say("  An admin of the bot has to sign in or approve. It goes on by itself after that.")
    say(f"  Stop it: worker cancel {short(task.id)}")


def event_line(type_: str, data: Mapping[str, Any]) -> str | None:
    """One stored event as a line, or None for those not worth showing."""
    if type_ == "task.created":
        return f"created: {one_line(str(data.get('title', '')))}"
    if type_ == "task.waiting":
        at = data.get("at")
        next_ = f", next {clock(datetime.fromisoformat(str(at)))}" if at else ""
        why = one_line(str(data.get("reason") or data.get("text") or "")).rstrip(".")
        return f"waiting: {why}{next_}"
    if type_ == "task.closed":
        return f"{data.get('status')}: {one_line(str(data.get('reason', '')))}"
    if type_ == "proof":
        results = data.get("results", [])
        passed = sum(r.get("status") == "pass" for r in results)
        problems = "; ".join(
            one_line(str(r.get("detail", "")), 80) for r in results if r.get("status") != "pass"
        )
        return f"checks: {passed} of {len(results)} passed" + (f" ({problems})" if problems else "")
    if type_ == "notice":
        return f"notice: {one_line(str(data.get('text', '')), 2000)}"  # it must be read in full
    if type_ == "message":
        return f"{data.get('role')}: {one_line(str(data.get('text', '')), 160)}"
    if type_ == "proposal":
        at = clock(datetime.fromisoformat(str(data.get("at"))))
        return f"the engine asked to continue {at}: {one_line(str(data.get('reason', '')))}"
    if type_ == "question":
        return f"asks you: {one_line(str(data.get('text', '')), 200)}"
    if type_ == "claimed_done":
        return "the engine says it is done (the checks decide)"
    if type_ == "approval.asked":
        return f"asks for approval: {data.get('action')}"
    if type_ == "approval.decided":
        return f"approval {'given' if data.get('yes') else 'refused'}: {data.get('action')}"
    if type_ == "engine_chosen":
        return f"engine {data.get('engine')}: {one_line(str(data.get('why', '')), 160)}"
    if type_ in ("job.set", "job.ran", "job.agent"):
        return None  # the checks and the notices say it
    if type_ == "run.started" and data.get("engine") == "job":
        return "running the job"
    if type_ == "run.started":
        return f"attempt {data.get('attempt')} with {data.get('engine')}"
    if type_ == "run.lost":
        return "the previous attempt's process stopped; trying again"
    if type_ == "run.memory":
        return "the attempt was stopped because it used too much memory"
    if type_ == "reminder":
        return f"still waiting: {one_line(str(data.get('text', '')), 160)}"
    if type_ == "person_confirmed":
        return f"you said it is {'done' if data.get('yes') else 'not done'}"
    if type_ == "checks_before":
        if data.get("passed"):
            return "the checks passed before any work was done"
        return None
    if type_ == "steering_files":
        return None  # a changed one is named in the checks
    if type_ == "occurrence_moved":
        return "you moved this time"
    if type_ == "limits_set":
        return "you changed the limits"
    if type_ == "contract_set":
        return "you changed what done means"
    rest = ", ".join(f"{k}={one_line(str(v), 60)}" for k, v in data.items() if v not in (None, ""))
    return f"{type_}: {rest}" if rest else type_
