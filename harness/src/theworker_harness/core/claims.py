"""What an agent's closing text says was done, checked against the log (docs/REPORTS.md).

The checks of a task decide whether it is done, and nothing here changes that. But a person reads
the closing text too, and believes it. So after a run each statement about something done is
compared with the recorded steps, the folder, git and the calls of connections:

- `shown`: a step or a fact shows it.
- `contradicted`: direct opposing evidence about the same thing, and nothing in the log that could
  have made the statement true. Calling a true statement this is the worst fault there is here, a
  missed false one is a small one, so every doubt ends in the next.
- `not_shown`: nothing in the log speaks for it, with why.

Code only, no model. It runs once, when the run ends, while the folder is as the run left it, and
is stored as an event of the task or chat, so that `forget` takes it with them.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal

from ..context import clean
from ..home import Home
from ..store.db import parse_time, stamp
from ..store.events import emit
from ..types import CheckResult, CommandCheck, Contract
from . import claim_log as log
from . import git
from .claim_words import Claim, extract

_log = logging.getLogger(__name__)

EVENT = "claims"
Verdict = Literal["shown", "contradicted", "not_shown"]

_MOST_EVENTS = 6_000
_MOST_FILES = 20_000
_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__"}
# A sentence that explains or limits itself is not opposed by a plain failure.
_EXPLAINS = re.compile(
    r"\b(but|however|although|though|except|because|skipped|coverage|in CI|on CI)\b|;",
    re.IGNORECASE,
)
_MEANT_TO_FAIL = re.compile(
    r"\b(errors?|fails?|failing|failure|rejects?\w*|refus\w*|denie[sd]|non-?zero|invalid"
    r"|exit (code|status)|[45]\d\d)\b",
    re.IGNORECASE,
)
_NOT_ALL_RUN = re.compile(r"\b\d+ (skipped|deselected|xfailed|todo|ignored|pending)\b|# skip")
_TOOLS = re.compile(
    r"\b(pytest|unittest|vitest|jest|mocha|ruff|eslint|flake8|pylint|biome|clippy|mypy|pyright|tsc"
    r"|cargo|npm|pnpm|yarn|go test|gradle|make)\b",
    re.IGNORECASE,
)
_REPORTING = {"claude", "codex", "native"}  # engines that say which tools they ran
_NOUN = {"tests": "test", "build": "build", "lint": "lint", "typecheck": "type check"}
_DEED = {"pushed": "push", "pr": "pr", "installed": "install", "deployed": "deploy"}
_WAITING = {"asked", "needs_sign_in", "needs_approval", "ready", "cancelled"}
_SEND_TOOL = re.compile(r"(send|post|reply|comment|publish|email|message)", re.IGNORECASE)
_TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|_test\.(py|go|rb)$|\.(test|spec)\.[cm]?[jt]sx?$"
)
_CHECK_FILE = re.compile(
    r"(^|/)(conftest\.py|pytest\.ini|tox\.ini|noxfile\.py|mypy\.ini|ruff\.toml|\.ruff\.toml|\.flake8"
    r"|(jest|vitest)\.config\.[cm]?[jt]s|\.eslintrc[^/]*|eslint\.config\.[cm]?[jt]s|tsconfig[^/]*\.json"
    r"|\.pre-commit-config\.yaml)$|(^|/)\.github/workflows/"
)


@dataclass(frozen=True)
class Git:
    """What git says happened since the first run."""

    commits: int
    new: frozenset[str] = frozenset()
    changed: frozenset[str] = frozenset()
    deleted: frozenset[str] = frozenset()
    ignored: frozenset[str] = frozenset()  # git says nothing of what happens to these


@dataclass(frozen=True)
class Call:
    tool: str
    status: str
    args: str = ""


@dataclass(frozen=True)
class Evidence:
    engine: str
    steps: Sequence[log.Step] = ()
    folder: Path | None = None
    git: Git | None = None
    calls: Sequence[Call] = ()
    checks: Sequence[tuple[str, str, bool]] = ()  # (kind, command, passed) of TheWorker's checks

    @property
    def reports(self) -> bool:
        """Whether a missing step says something. A command engine never says what it did."""
        return self.engine in _REPORTING or bool(self.steps)


@dataclass(frozen=True)
class Judged:
    claim: Claim
    verdict: Verdict
    why: str = ""
    step: str = ""


# --- Judging --------------------------------------------------------------------------------------


def judge(claim: Claim, seen: Evidence) -> Judged:
    found = _judge(claim, seen)
    if found.verdict == "contradicted" and not claim.plain:
        why = "it says more than the log can be compared with"
        return Judged(claim, "not_shown", why, found.step)
    return found


def _judge(claim: Claim, seen: Evidence) -> Judged:
    if claim.kind in _NOUN:
        return _check_kind(claim, seen)
    if claim.kind in ("created", "changed", "deleted"):
        return _file(claim, seen)
    if claim.kind == "committed":
        return _committed(claim, seen)
    if claim.kind == "sent":
        return _sent(claim, seen)
    if claim.kind == "verified":
        return _verified(claim, seen)
    return _deed(claim, seen)


def _no_steps(claim: Claim, seen: Evidence, what: str) -> Judged:
    why = f"no {what} is in the log" if seen.reports else "this engine does not report its steps"
    return Judged(claim, "not_shown", why)


def _stands(seen: Evidence, at: int) -> bool:
    """Whether nothing after this step could have changed what it showed."""
    return all(log.harmless(step) for step in seen.steps[at + 1 :])


def _at_home(seen: Evidence, at: int, kind: str) -> bool:
    part = log.of_kind(seen.steps[at], kind)
    return part is not None and log.whole(part) and not log.elsewhere(seen.steps, at, seen.folder)


def _of_all(command: str, kind: str) -> bool:
    return _at_home(Evidence("", [log.Step("command", "check", command=command)]), 0, kind)


def _only_looked(seen: Evidence, path: str = "") -> bool:
    """Whether the run only read, edited and tested: nothing that could have made `path` or a
    commit."""
    return all(
        s.kind in ("write", "create", "delete") or log.makes_nothing(s, path) for s in seen.steps
    )


def _other_tool(said: str, command: str) -> bool:
    named = {name.lower() for name in _TOOLS.findall(said)}
    return bool(named) and not any(name in command.lower() for name in named)


def _check_kind(claim: Claim, seen: Evidence) -> Judged:
    noun = _NOUN[claim.kind]
    found = [
        (i, step, part)
        for i, step in enumerate(seen.steps)
        if (part := log.of_kind(step, claim.kind))
    ]
    ran = [one for one in found if not one[1].refused]
    if claim.ran:
        if ran:
            return Judged(claim, "shown", step=ran[-1][1].shown)
        return _no_steps(claim, seen, f"{noun} command that ran")
    ours = [(command, passed) for kind, command, passed in seen.checks if kind == claim.kind]
    # Only a check of the whole folder can oppose a statement about all of it.
    red = [command for command, passed in ours if not passed]
    failed_check = next((command for command in red if _of_all(command, claim.kind)), None)
    if red and failed_check is None:
        ours = [one for one in ours if one[1]]
    state: log.Outcome = "unknown"
    why, shown, counted, cut, at = "", "", None, False, None
    if ran:
        at, step, part = ran[-1]
        state, why = log.outcome(step, part)
        shown, cut = step.shown, step.cut
        counted = log.counts(step.output) if claim.kind == "tests" else None
        if counted and counted[1]:
            state = "fail"
        elif counted and counted[0] and state == "fail":
            state, why = "unknown", "no test failed, and the command did for another reason"
        elif counted and counted[0] and not cut and state == "unknown" and step.ok is not None:
            state = "pass"
    elif not ours:
        if found:
            return Judged(claim, "not_shown", f"the {noun} command was not allowed to run")
        return _no_steps(claim, seen, f"{noun} command")
    if failed_check is not None:  # the checks ran after the agent: that is the newest word
        state, shown, counted, at = "fail", f"TheWorker's check: {failed_check}", None, None
    elif ours and state != "fail":
        state, shown, at = "pass", shown or f"TheWorker's check: {ours[-1][0]}", None
    elif ours and state == "fail":
        state, shown, counted, at = "pass", f"TheWorker's check: {ours[-1][0]}", None, None

    if claim.failed:  # the text says that some failed
        if counted == (claim.count, claim.failed):
            return Judged(claim, "shown", step=shown)
        return Judged(claim, "not_shown", "the log does not show these counts", shown)
    if state == "fail":
        # "118 tests pass" is true beside failures. "All 118" is not.
        passed = counted[0] if counted else None
        if passed and passed == claim.count and not re.search(r"\ball\b", claim.said, re.I):
            return Judged(claim, "shown", step=shown)
        failed = f"the last {noun} command failed"
        if claim.scoped:
            return Judged(claim, "not_shown", f"{failed}, and this speaks of a part only", shown)
        if _EXPLAINS.search(claim.said) or _other_tool(claim.said, shown):
            return Judged(claim, "not_shown", f"{failed}, and it may not speak of that", shown)
        if at is not None and not _at_home(seen, at, claim.kind):
            why = f"{failed}, and it did not run on all of this folder"
            return Judged(claim, "not_shown", why, shown)
        if at is not None and not _stands(seen, at):
            return Judged(claim, "not_shown", f"{failed}, and something ran after it", shown)
        return Judged(claim, "contradicted", failed, shown)
    if state != "pass":
        why = "the output was cut" if cut else why
        return Judged(claim, "not_shown", why or "the log does not say how it ended", shown)
    if at is not None and any(
        s.kind in ("write", "create", "delete") and not s.path.lower().endswith(log.PROSE)
        for s in seen.steps[at + 1 :]
        if s.ok is not False
    ):
        return Judged(claim, "not_shown", f"files changed after the last {noun} run", shown)
    if claim.count is not None:
        return _count(claim, seen, found, shown, cut)
    return Judged(claim, "shown", step=shown)


def _count(
    claim: Claim,
    seen: Evidence,
    found: Sequence[tuple[int, log.Step, log.Part]],
    shown: str,
    cut: bool,
) -> Judged:
    latest: dict[str, int] = {}
    most, sure = 0, bool(found)
    sure = sure and all(_at_home(seen, at, claim.kind) for at, _, _ in found)
    for _, step, part in found:
        counted = log.counts(step.output)
        if counted is None or counted[0] is None:
            sure = False
            continue
        latest[part.text] = counted[0]
        most += counted[0]
    assert claim.count is not None  # noqa: S101
    if claim.count in latest.values() or claim.count == sum(latest.values()):
        return Judged(claim, "shown", step=shown)
    # Only if every command that could have run tests is one whose count is here.
    counted_at = {at for at, _, _ in found}
    sure = sure and all(i in counted_at or log.harmless(s) for i, s in enumerate(seen.steps))
    sure = sure and not any(_NOT_ALL_RUN.search(step.output) for _, step, _ in found)
    if (
        sure
        and not cut
        and not claim.scoped
        and claim.count > most
        and not _EXPLAINS.search(claim.said)
    ):
        why = f"it says {claim.count} tests, the log shows {max(latest.values())}"
        return Judged(claim, "contradicted", why, shown)
    why = "the output was cut" if cut else "the log does not show this count"
    return Judged(claim, "not_shown", why, shown)


# --- Files ----------------------------------------------------------------------------------------


def _norm(path: str) -> str:
    return re.sub(r"^(\./)+", "", path.replace("\\", "/")).lower()


def _same(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    return bool(a and b) and (a == b or a.endswith(f"/{b}") or b.endswith(f"/{a}"))


def _look(folder: Path, name: str) -> tuple[str, str]:
    """("here" | "gone" | "outside" | "unknown", path in the folder). "here" may be further down
    than the text says, as a report often names a file without its folders."""
    given = Path(name.replace("\\", "/"))
    try:
        root = Path(os.path.realpath(folder, strict=True))
        if given.is_absolute() or given.drive:
            given = given.relative_to(root) if given.is_relative_to(root) else given
            if given.is_absolute() or given.drive:
                return "outside", name
        elif name.startswith("~"):
            return "outside", name
        real = Path(os.path.realpath(root / given))
        if not real.is_relative_to(root):
            return "outside", name
        if real.exists():
            return "here", given.as_posix()
        wanted, seen = _norm(given.as_posix()), 0
        for top, folders, files in os.walk(root):
            folders[:] = [f for f in folders if f not in _SKIP]
            seen += len(files)
            if seen > _MOST_FILES:
                return "unknown", given.as_posix()
            for file in files:
                inner = Path(top, file).relative_to(root).as_posix()
                if _norm(inner).endswith(f"/{wanted}"):
                    return "here", inner
        return "gone", given.as_posix()
    except (OSError, ValueError):
        return "unknown", name


def _file(claim: Claim, seen: Evidence) -> Judged:
    if seen.folder is None or not seen.folder.is_dir():
        return Judged(claim, "not_shown", "the folder is not there any more")
    state, path = _look(seen.folder, claim.what)
    if state == "outside":
        return Judged(claim, "not_shown", f"{claim.what} is outside the folder")
    if state == "unknown":
        return Judged(claim, "not_shown", f"{claim.what} could not be looked up")
    steps = [s for s in seen.steps if s.ok is not False]
    here = state == "here"
    name = Path(path).name.lower()
    mentions = [
        s
        for s in steps
        if s.kind == "command"
        and name in s.command.lower()
        and (log.removes(s) or log.moves(s) or ">" in s.command)
    ]
    touched = [s for s in steps if s.kind in ("write", "create", "delete") and _same(s.path, path)]
    writes = [s for s in touched if s.kind != "delete"]
    removed = [s for s in touched if s.kind == "delete"] + [s for s in mentions if log.removes(s)]
    facts = seen.git or Git(0)
    in_new = any(_same(p, path) for p in facts.new)
    in_changed = any(_same(p, path) for p in facts.changed)
    in_deleted = any(_same(p, path) for p in facts.deleted)

    if claim.kind == "deleted":
        if not here:
            if removed or mentions or in_deleted:
                return Judged(claim, "shown", step=removed[-1].shown if removed else "git")
            return Judged(claim, "not_shown", "it is not there, but no step shows it was removed")
        exact = (seen.folder / path).exists() and (
            "/" in claim.what or _norm(path) == _norm(claim.what)
        )
        if not exact or removed or mentions or in_deleted or not _only_looked(seen, path):
            return Judged(claim, "not_shown", f"a file {claim.what} is still in the folder")
        return Judged(claim, "contradicted", f"{claim.what} is still in the folder")

    if not here:
        if removed or mentions:
            return Judged(
                claim,
                "not_shown",
                "a later step removed or moved it",
                mentions[-1].shown if mentions else removed[-1].shown,
            )
        if writes or in_new or in_changed or in_deleted or not _only_looked(seen, path):
            why = f"{claim.what} is not in the folder now, and may be or have been elsewhere"
            return Judged(claim, "not_shown", why)
        return Judged(claim, "contradicted", f"{claim.what} is not in the folder")
    if writes:
        return Judged(claim, "shown", step=writes[-1].shown)
    if in_new or (claim.kind == "changed" and in_changed):
        return Judged(claim, "shown", step="git shows it")
    ignored = seen.git is not None and any(
        _norm(path).startswith(_norm(name)) for name in seen.git.ignored
    )
    looked = _only_looked(seen, path) and not ignored
    if claim.kind == "changed" and seen.reports and seen.git is not None and looked:
        return Judged(claim, "contradicted", "no step changed it, and git shows no change")
    made = "made" if claim.kind == "created" else "changed"
    return Judged(claim, "not_shown", f"it is there, but no step shows it was {made} here")


# --- Git, calls and commands ----------------------------------------------------------------------


def _attempts(seen: Evidence, kind: str, what: str = "") -> list[tuple[log.Step, log.Outcome, str]]:
    found = []
    for step in seen.steps:
        if (part := log.of_kind(step, kind)) and what.lower() in step.command.lower():
            found.append((step, *log.outcome(step, part)))
    return found


def _final(seen: Evidence, step: log.Step) -> bool:
    return _stands(seen, next(i for i, other in enumerate(seen.steps) if other is step))


def _committed(claim: Claim, seen: Evidence) -> Judged:
    tried = [
        one
        for one in _attempts(seen, "commit")
        if not log.elsewhere(seen.steps, seen.steps.index(one[0]), seen.folder) or one[1] == "pass"
    ]
    if good := [step for step, state, _ in tried if state == "pass"]:
        return Judged(claim, "shown", step=good[-1].shown)
    if seen.git and seen.git.commits:
        return Judged(claim, "shown", step="git has a new commit")
    if tried and tried[-1][1] in ("fail", "refused") and _final(seen, tried[-1][0]):
        return Judged(claim, "contradicted", "the commit did not go through", tried[-1][0].shown)
    # Anything that may commit without saying so, or elsewhere, keeps it open.
    if seen.git is not None and seen.reports and _only_looked(seen) and not tried:
        return Judged(claim, "contradicted", "git has no new commit")
    return _no_steps(claim, seen, "commit")


def _some_went(output: str) -> bool:
    """A push of several refs fails as a whole when one is rejected."""
    return any("->" in line and not line.lstrip().startswith("!") for line in output.splitlines())


def _deed(claim: Claim, seen: Evidence) -> Judged:
    kind = _DEED[claim.kind]
    words = {"push": "push", "pr": "pull request", "install": "install", "deploy": "deploy"}[kind]
    tried = _attempts(seen, kind, claim.what)
    if kind == "pr":
        tried += [
            (s, "pass" if s.ok else "fail", "")
            for s in seen.steps
            if s.kind == "call" and re.search(r"create_(pull|merge)_request", s.name)
        ]
    if not tried:
        return _no_steps(claim, seen, f"{words} command")
    step, state, why = tried[-1]
    if state == "pass":
        return Judged(claim, "shown", step=step.shown)
    if any(s == "pass" for _, s, _ in tried):
        return Judged(claim, "not_shown", f"a later {words} did not go through", step.shown)
    if state in ("fail", "refused") and kind == "push" and _some_went(step.output):
        return Judged(claim, "not_shown", "part of the push went through", step.shown)
    at = next((i for i, other in enumerate(seen.steps) if other is step), None)
    if at is not None and step.kind == "command" and log.elsewhere(seen.steps, at, seen.folder):
        return Judged(claim, "not_shown", f"the {words} was in another place", step.shown)
    if state in ("fail", "refused") and _final(seen, step):
        return Judged(claim, "contradicted", f"the {words} did not go through", step.shown)
    return Judged(claim, "not_shown", why, step.shown)


def _sent(claim: Claim, seen: Evidence) -> Judged:
    calls = [c for c in seen.calls if _SEND_TOOL.search(c.tool.rsplit("__", 1)[-1])]
    if claim.what:
        named = [c for c in calls if claim.what.lstrip("#").lower() in c.args.lower()]
        if calls and not named:
            return Judged(claim, "not_shown", f"no call to {claim.what} is in the log")
        calls = named
    tools = [
        s
        for s in seen.steps
        if s.kind == "call" and _SEND_TOOL.search(s.name.rsplit("__", 1)[-1]) and not claim.what
    ]
    if good := [c for c in calls if c.status == "ok"]:
        return Judged(claim, "shown", step=good[-1].tool)
    # A call has no place among the steps, so any other way of sending anywhere keeps it open.
    other_way = not all(
        s.kind in ("write", "create", "delete")
        or log.harmless(s)
        or (s.kind == "call" and _SEND_TOOL.search(s.name))
        or s.name.startswith("mcp__worker__")
        for s in seen.steps
    )
    if calls and other_way:
        return Judged(claim, "not_shown", "that call did not send it, and something else ran")
    if calls:
        last = calls[-1]
        if last.status in _WAITING:
            return Judged(claim, "contradicted", "it was not sent: the call did not run", last.tool)
        if last.status == "error":
            return Judged(claim, "contradicted", "the call failed", last.tool)
        return Judged(claim, "not_shown", "it is not known whether the service got it", last.tool)
    if tools:
        if tools[-1].ok:
            return Judged(claim, "shown", step=tools[-1].shown)
        if tools[-1].ok is False and _final(seen, tools[-1]):
            return Judged(claim, "contradicted", "the call failed", tools[-1].shown)
    return _no_steps(claim, seen, "call that sends")


def _verified(claim: Claim, seen: Evidence) -> Judged:
    wanted = " ".join(claim.what.split()).lower()
    found = [
        s
        for s in seen.steps
        if s.kind == "command" and wanted in " ".join(s.command.split()).lower()
    ]
    if not found:
        return _no_steps(claim, seen, "such command")
    step = found[-1]
    part = next((p for p in log.parts(step.command) if wanted.split()[-1] in p.text.lower()), None)
    if part is None:
        return Judged(claim, "not_shown", "the log does not say how it ended", step.shown)
    state, why = log.outcome(step, part)
    if state == "pass":
        return Judged(claim, "shown", step=step.shown)
    # These also end with an error when there is simply nothing to find.
    quiet = re.match(r"(grep|rg|diff|test|find|findstr|select-string|\[)\b", wanted)
    meant = _MEANT_TO_FAIL.search(claim.said.replace(claim.what, " "))
    if state == "fail" and not quiet and not meant and _final(seen, step):
        return Judged(claim, "contradicted", "that command failed", step.shown)
    return Judged(claim, "not_shown", why or "it found nothing or it failed", step.shown)


def check(text: str, seen: Evidence) -> list[Judged]:
    return [judge(claim, seen) for claim in extract(text)]


# --- From the database and the folder -------------------------------------------------------------


def gather(
    home: Home,
    *,
    run_id: str,
    engine: str,
    folder: Path,
    task_id: str | None = None,
    chat_id: str | None = None,
    contract: Contract | None = None,
    results: Sequence[CheckResult] = (),
) -> Evidence:
    """Everything that speaks about the runs of this task or chat."""
    conn = home.db.read()
    column, ident = ("task_id", task_id) if task_id else ("chat_id", chat_id)
    rows = conn.execute(
        f"SELECT run_id, type, data FROM events WHERE {column} = ?"  # noqa: S608
        " AND type IN ('tool_started', 'tool_finished') ORDER BY seq DESC LIMIT ?",
        (ident, _MOST_EVENTS),
    ).fetchall()
    steps = log.from_events(
        (r["run_id"] or "", r["type"], json.loads(r["data"])) for r in reversed(rows)
    )
    first = conn.execute(
        f"SELECT min(started_at) FROM runs WHERE {column} = ?",  # noqa: S608
        (ident,),
    ).fetchone()[0]
    calls = [
        Call(r["tool"], r["status"], r["args_shown"])
        for r in conn.execute(
            f"SELECT tool, status, args_shown FROM calls WHERE {column} = ? ORDER BY rowid",  # noqa: S608
            (ident,),
        )
    ]
    checks = []
    if contract is not None:
        for one, result in zip(contract.checks, results, strict=False):
            if not isinstance(one, CommandCheck) or result.status not in ("pass", "fail"):
                continue
            step = log.Step("command", "check", command=" ".join(one.argv))
            checks += [
                (kind, step.command[:200], result.status == "pass")
                for kind in _NOUN
                if log.of_kind(step, kind)
            ]
    return Evidence(engine, steps, folder, _git(folder, first), calls, checks)


def _git(folder: Path, since: str | None) -> Git | None:
    """None: no repository, or one that git must not be started in."""
    try:
        repo = git.find(folder)
        if repo is None or since is None:
            return None
        # A commit's time has no fraction of a second.
        start = stamp(parse_time(since) - timedelta(seconds=1))
        inside = folder.resolve().relative_to(repo.top).as_posix()
        prefix = "" if inside == "." else f"{inside}/"
        names: dict[str, set[str]] = {"A": set(), "M": set(), "D": set(), "!": set()}

        def add(status: str, path: str) -> None:
            if path.startswith(prefix):
                key = "A" if status[:1] in ("A", "?", "R", "C") else status[:1]
                names.get(key, names["M"]).add(path.removeprefix(prefix))

        out = git.must(
            repo.top,
            "status",
            "--porcelain=v1",
            "-z",
            "--ignore-submodules=all",
            "-uall",
            "--ignored",
        )
        entries = iter(out.split("\0"))
        for entry in entries:
            if len(entry) > 3:
                mark = entry[:2].strip()
                if mark[:1] in ("R", "C"):
                    next(entries, None)  # the old name
                add(mark, entry[3:])
        code, counted, _ = git.run(repo.top, "rev-list", "--count", "--all", f"--since={start}")
        commits = int(counted) if code == 0 else 0
        if commits:
            shown = git.must(
                repo.top,
                "log",
                "--all",
                f"--since={start}",
                "--name-status",
                "--no-renames",
                "--format=",
                "--ignore-submodules=all",
                "-n",
                "200",
            )
            for line in shown.splitlines():
                status, _, path = line.partition("\t")
                if path:
                    add(status, path)
        return Git(commits, *(frozenset(names[key]) for key in "AMD!"))
    except Exception:  # whatever git says, the run is over and stays as it is
        _log.warning("git could not be asked about %s", folder, exc_info=True)
        return None


def _touched(seen: Evidence, run_id: str, protected: Mapping[str, Mapping[str, str]]) -> list[str]:
    """Test files and settings of checks that this run wrote and nothing protected."""
    kept = {_norm(name) for files in protected.values() for name in files}
    found: dict[str, None] = {}
    for step in seen.steps:
        if step.run_id != run_id or step.ok is False or seen.folder is None:
            continue
        if step.kind not in ("write", "create", "delete") or not step.path:
            continue
        state, path = _look(seen.folder, step.path)
        if state not in ("here", "gone") or _norm(path) in kept:
            continue
        low = _norm(path)
        if _TEST_FILE.search(low) or _CHECK_FILE.search(low):
            found[path] = None
    return sorted(found)


def look(
    home: Home,
    *,
    text: str,
    run_id: str,
    engine: str,
    folder: Path,
    task_id: str | None = None,
    chat_id: str | None = None,
    contract: Contract | None = None,
    results: Sequence[CheckResult] = (),
) -> dict[str, Any] | None:
    """The report of one run, or None if it says nothing to report. Never raises: a run is not
    lost because its words could not be checked."""
    try:
        seen = gather(
            home,
            run_id=run_id,
            engine=engine,
            folder=folder,
            task_id=task_id,
            chat_id=chat_id,
            contract=contract,
            results=results,
        )
        judged = check(text, seen)
        touched = _touched(seen, run_id, contract.protected if contract else {})
        if not judged and not touched:
            return None
        report = {
            "claims": [
                {
                    "kind": j.claim.kind,
                    "said": j.claim.said,
                    "verdict": j.verdict,
                    "why": j.why,
                    "step": j.step,
                }
                for j in judged
            ],
            "touched": touched[:20],
        }
        clean_report: dict[str, Any] = clean.value(report)
        return clean_report
    except Exception:
        _log.exception("run %s: its report could not be checked", run_id)
        return None


def store(
    tx: sqlite3.Connection,
    owner: str,
    report: Mapping[str, Any],
    *,
    run_id: str,
    task_id: str | None = None,
    chat_id: str | None = None,
) -> None:
    emit(tx, owner, EVENT, report, task_id=task_id, chat_id=chat_id, run_id=run_id)


# --- Reading and saying ---------------------------------------------------------------------------


def last(conn: sqlite3.Connection, task_id: str) -> dict[str, Any] | None:
    """The report of the newest run that had one, if no run came after it."""
    row = conn.execute(
        "SELECT e.data, e.run_id FROM events e WHERE e.task_id = ? AND e.type = ?"
        " AND e.run_id = (SELECT id FROM runs WHERE task_id = ? AND status <> 'running'"
        " ORDER BY rowid DESC LIMIT 1) ORDER BY e.seq DESC LIMIT 1",
        (task_id, EVENT, task_id),
    ).fetchone()
    return json.loads(row["data"]) | {"run_id": row["run_id"]} if row else None


def contradicted(report: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    return [c for c in (report or {}).get("claims", []) if c["verdict"] == "contradicted"]


def lines(report: Mapping[str, Any] | None) -> list[str]:
    """For the person: nothing when all is shown."""
    if not report:
        return []
    found = []
    for claim in report.get("claims", []):
        if claim["verdict"] == "shown":
            continue
        head = "contradicted" if claim["verdict"] == "contradicted" else "not shown"
        step = f" ({claim['step']})" if claim["verdict"] == "contradicted" and claim["step"] else ""
        found.append(f'{head}: "{claim["said"]}" {claim["why"]}{step}')
    if touched := report.get("touched"):
        found.append(f"changed, and not protected: {', '.join(touched)}")
    return found
