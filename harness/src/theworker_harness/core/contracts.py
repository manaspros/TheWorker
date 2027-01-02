"""Done contracts: recording what must stay unchanged, and proving that the work is done.

Everything here fails closed. A check that breaks, times out or cannot run is a failed check.
Protected files are compared before the checks run, and again after the commands ran.

A check proves this run, not the last one: when work is done again, a file that an earlier run
wrote counts only after this one has written it (see renewed.py).

The person's yes is bound to the work they saw: the contract, the workspace's content and the last
run. If any of these changed since, the yes no longer counts and they are asked again.

A command's exit code is not the whole story: code under test can end a test run early, and files
that no contract names can steer it. So a pass shows the end of what the command printed, and new
or changed files known to steer commands need the person's yes (see steering.py).

An HTTP check connects only to addresses it has looked up and judged itself. Private addresses are
refused, unless the contract of the person at this computer names one as the host: `localhost` or
the address. A public-looking name that leads to a private address is always refused.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import re
import shlex
import socket
import sqlite3
import ssl
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

import httpx
import rfc8785
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ..context import clean
from ..engines import memory
from ..engines.process import ChildProcess, clean_env
from ..home import Home
from ..store.db import canonical, new_id, stamp
from ..store.events import emit
from ..types import (
    Check,
    CheckResult,
    CommandCheck,
    Contract,
    FileCheck,
    HttpCheck,
    PersonCheck,
    ReceiptCheck,
)
from . import clock, git, renewed, scripts, steering
from .errors import Refused
from .life import Task, contract_hash, load
from .workspace import CACHES, file_hash, fingerprint, inside

Verdict = Literal["pass", "fail", "needs_person", "tampered"]
CONFIRMED = "person_confirmed"
BEFORE = "checks_before"
STEERED = "steering"  # the kind of a result
_DETAIL = 1_500
_KEPT = 8_000  # enough for a private key, which has many lines
_MAX_FILE = 10_000_000
_MAX_BODY = 1_000_000
_MAX_REDIRECTS = 5
_CONTROL = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|[\x00-\x08\x0b-\x1f\x7f]")


@dataclass(frozen=True)
class Proof:
    id: str
    task_id: str
    run_id: str | None
    contract_hash: str
    results: tuple[CheckResult, ...]
    created_at: datetime

    @property
    def verdict(self) -> Verdict:
        statuses = {r.status for r in self.results}
        if "tampered" in statuses:
            return "tampered"
        if not statuses or statuses & {"fail", "error"}:
            return "fail"
        return "needs_person" if "needs_person" in statuses else "pass"

    @property
    def passed(self) -> bool:
        return self.verdict == "pass"

    @property
    def problems(self) -> tuple[CheckResult, ...]:
        return tuple(r for r in self.results if r.status != "pass")


class LeftOver(CheckResult):
    """A check that would pass, but on a file that an earlier run wrote."""

    why: Literal["left_over"] = "left_over"


def read_result(stored: Mapping[str, Any]) -> CheckResult:
    return LeftOver(**stored) if "why" in stored else CheckResult(**stored)


@dataclass(frozen=True)
class NotChecked:
    """Why what a task shows does not prove its own work: a word for programs, and a sentence."""

    why: Literal["left_over", "passed_before"]
    text: str


def record(
    workspace: Path, checks: Sequence[Check] = (), protected_globs: Sequence[str] = ()
) -> Contract:
    """The contract with the protected files' hashes as they are now."""
    protected = {}
    for pattern in protected_globs:
        try:
            files = _matching(workspace, pattern)
        except (ValueError, OSError, NotImplementedError) as error:
            raise Refused(f"Cannot protect {pattern!r}: {error}.") from error
        if not files:
            raise Refused(f"No file in the workspace matches {pattern!r}, so nothing is protected.")
        protected[pattern] = files
    return Contract(checks=list(checks) or [PersonCheck()], protected=protected)


def matches(workspace: Path, pattern: str) -> bool:
    """Whether a protected pattern still names a file."""
    try:
        return bool(_matching(workspace, pattern))
    except (ValueError, OSError, NotImplementedError):
        return False


def make(
    task: Task, run_id: str | None, results: Sequence[CheckResult], contract: Contract | None = None
) -> Proof:
    return Proof(
        id=new_id("proof"),
        task_id=task.id,
        run_id=run_id,
        contract_hash=contract_hash(contract or task.contract),
        results=tuple(results),
        created_at=clock.now(),
    )


def store(tx: sqlite3.Connection, owner: str, proof: Proof) -> None:
    results = [r.model_dump(mode="json") for r in proof.results]
    tx.execute(
        "INSERT INTO proofs(id, task_id, run_id, contract_hash, passed, results, created_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (
            proof.id,
            proof.task_id,
            proof.run_id,
            proof.contract_hash,
            int(proof.passed),
            canonical(results),
            stamp(proof.created_at),
        ),
    )
    emit(
        tx,
        owner,
        "proof",
        {"id": proof.id, "verdict": proof.verdict, "results": results},
        task_id=proof.task_id,
        run_id=proof.run_id,
    )


async def run_now(workspace: Path, checks: Sequence[Check]) -> list[CheckResult]:
    """Checks of the person at this computer, before there is a task. One result for each."""
    root = await asyncio.to_thread(workspace.resolve, True)
    return [await _run(check, root, True) for check in checks]


def changed(workspace: Path, contract: Contract) -> CheckResult | None:
    """The protected files that are not as the contract has them."""
    return _changed(workspace.resolve(strict=True), contract)


async def prove(home: Home, task: Task, run_id: str | None) -> Proof:
    """Run every check. Whatever goes wrong here is a failed check, never an exception."""
    yes = False
    try:
        # Both are taken before the commands run, because they may write files of their own.
        steered = await asyncio.to_thread(_steered, home, task)
        async with renewed.checking(home, task) as old:
            if steered or old or any(isinstance(c, PersonCheck) for c in task.contract.checks):
                workspace = await asyncio.to_thread(task.workspace.resolve, True)
                state = await asyncio.to_thread(fingerprint, workspace)
                yes = _said_yes(home, task, run_id, state)
            return make(task, run_id, await _results(home, task, yes, steered, old))
    except Exception as error:
        return make(task, run_id, [_broken(error)])


async def trial(home: Home, task: Task) -> list[CheckResult]:
    """What the checks say now, for the engine at work. Proves nothing, and does not tell what the
    person said."""
    try:
        steered = await asyncio.to_thread(_steered, home, task)
        async with renewed.checking(home, task) as old:
            return await _results(home, task, False, steered, old)
    except Exception as error:
        return [_broken(error)]


def _broken(error: Exception) -> CheckResult:
    return CheckResult(kind="contract", status="error", detail=_short(_why(error)))


async def problems_now(home: Home, task: Task) -> list[CheckResult]:
    """The checks that do not pass, as far as the harness can tell alone. For a schedule: whether
    there is work. Raises if one of them could not run."""
    found = await _results(home, task, False, "", {})
    if broken := next((r for r in found if r.status == "error"), None):
        raise ValueError(f"A check could not run. {broken.detail}")
    return [r for r in found if r.status not in ("pass", "needs_person")]


async def look_before(home: Home, task: Task, longest_s: float) -> None:
    """Try the checks before an engine starts, once for each contract. If they pass already, a
    pass after the run does not show that the run did anything."""
    wanted = contract_hash(task.contract)
    if all(isinstance(c, PersonCheck) for c in task.contract.checks):
        return
    if _before(home.db.read(), task.id, wanted) is not None:
        return
    commands = task.owner == home.owner and any(
        isinstance(c, CommandCheck) for c in task.contract.checks
    )
    settings = await asyncio.to_thread(steering.look, task.workspace) if commands else {}
    await asyncio.to_thread(renewed.begin, home, task)
    passed, text = False, "The checks do not pass yet."
    each: list[str] | None = None  # by check
    said: list[str] = []
    try:
        async with asyncio.timeout(longest_s):
            results = await trial(home, task)
        each, said = [r.status for r in results], [r.detail for r in results]
        if all(r.status == "pass" for r in results):
            passed, text = True, "The checks pass already, before any work on the task."
    except TimeoutError:
        text = f"The checks took longer than {longest_s:g} s, so it is not known if they pass."
    if commands:
        await asyncio.to_thread(
            steering.remember_what_the_check_made, home, task.owner, task.id, settings
        )
    places = await asyncio.to_thread(scripts.seen, task.workspace, task.contract, said)
    run = [asdict(place) for place in places] if commands else []
    with home.db.tx() as tx:
        data = {"contract": wanted, "passed": passed, "text": text, "each": each, "runs": run}
        emit(tx, task.owner, BEFORE, data, task_id=task.id)


def passed_before(conn: sqlite3.Connection, task_id: str, contract: str) -> bool:
    """Whether the checks passed before the first run. Then a pass shows that nothing is broken,
    but not that the work was done."""
    row = _before(conn, task_id, contract)
    return row is not None and row["passed"] is True


def not_checked(conn: sqlite3.Connection, task_id: str) -> NotChecked | None:
    """None if the task is proven, or if nothing was checked yet."""
    row = conn.execute(
        "SELECT p.passed, p.contract_hash, p.results, t.status FROM proofs p"
        " JOIN tasks t ON t.id = p.task_id WHERE p.task_id = ? ORDER BY p.rowid DESC LIMIT 1",
        (task_id,),
    ).fetchone()
    if row is None:
        return None
    if not row["passed"]:
        old = [r["detail"] for r in json.loads(row["results"]) if r.get("why") == "left_over"]
        return NotChecked("left_over", old[0]) if old else None
    # With or without its runs its checks pass: before the first, and no run wrote what they name.
    if (
        row["status"] == "done"
        and passed_before(conn, task_id, row["contract_hash"])
        and not renewed.made(conn, task_id)
    ):
        text = "Done, but not checked: its checks passed before this run too, so they do not show"
        return NotChecked("passed_before", f"{text} what it did.")
    return None


def repaired(conn: sqlite3.Connection, proof: Proof) -> bool:
    """Whether the same checks failed the last time they were proven before this."""
    row = conn.execute(
        "SELECT results FROM proofs WHERE task_id = ? AND contract_hash = ? AND id <> ?"
        " ORDER BY rowid DESC LIMIT 1",
        (proof.task_id, proof.contract_hash, proof.id),
    ).fetchone()
    results = json.loads(row["results"]) if row else []
    return any(r["status"] in ("fail", "tampered") for r in results)


def _before(conn: sqlite3.Connection, task_id: str, contract: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT data FROM events WHERE task_id = ?"
        " AND type = ? AND json_extract(data, '$.contract') = ?",
        (task_id, BEFORE, contract),
    ).fetchone()
    return None if row is None else json.loads(row["data"])


async def _results(
    home: Home, task: Task, yes: bool, steered: str, old: Mapping[int, list[str]]
) -> list[CheckResult]:
    """`old`: results of an earlier run, by the number of the check that names them."""
    contract = task.contract
    workspace = await asyncio.to_thread(task.workspace.resolve, True)
    before = await asyncio.to_thread(_changed, workspace, contract)
    if before:
        # One result per check, in order, so that a reader can match them up.
        unrun = "Not run, because protected files changed."
        return [
            *(CheckResult(kind=c.kind, status="error", detail=unrun) for c in contract.checks),
            before,
        ]
    local = task.owner == home.owner
    first = _before(home.db.read(), task.id, contract_hash(contract)) if old else None
    results = []
    for at, check in enumerate(contract.checks):
        if isinstance(check, PersonCheck):
            results.append(_person(yes, check.question))
            continue
        result = await _run(check, workspace, local)
        if at in old and not (isinstance(check, CommandCheck) and _failed_first(first, at)):
            result = of_this_run(check, result, old[at], yes)
        results.append(result)
    if steered:
        results.append(_person(yes, steered).model_copy(update={"kind": STEERED}))
    elif again := await asyncio.to_thread(_steered_by, home, task):
        # One check command may have changed what the next one ran.
        results.append(_person(False, again).model_copy(update={"kind": STEERED}))
    after = await asyncio.to_thread(_changed, workspace, contract)
    return [*results, after] if after else results


def _failed_first(first: Mapping[str, Any] | None, at: int) -> bool:
    """Whether this check is known to have failed before the first run."""
    each = (first or {}).get("each") or []
    return at < len(each) and each[at] in ("fail", "error")


def of_this_run(check: Check, result: CheckResult, old: Sequence[str], yes: bool) -> CheckResult:
    """A pass that rests on files of an earlier run is none. For a command that is only likely, so
    there the person can say that it counts."""
    if result.status != "pass" or not old:
        return result
    why = f"Not checked: {renewed.said(old)}"
    if not isinstance(check, CommandCheck):
        return LeftOver(kind=result.kind, status="fail", detail=_short(why))
    if yes:
        return result.model_copy(update={"detail": _short(f"You confirmed it. {result.detail}")})
    asks = f"{why} The check itself passes. Does the result count?"
    return LeftOver(kind=result.kind, status="needs_person", detail=_short(asks))


async def _run(check: Check, workspace: Path, local: bool) -> CheckResult:
    try:
        match check:
            case CommandCheck():
                if not local:
                    raise ValueError("commands cannot run on a shared server")
                ok, detail = await _command(check, workspace)
            case FileCheck():
                ok, detail = await asyncio.to_thread(_file, check, workspace)
            case HttpCheck():
                async with asyncio.timeout(check.timeout_s):
                    ok, detail = await _http(check, local)
            case ReceiptCheck():
                ok, detail = await asyncio.to_thread(_receipt, check, workspace)
            case _:
                raise ValueError("this check cannot run here")
    except Exception as error:
        return CheckResult(kind=check.kind, status="error", detail=_short(_why(error)))
    return CheckResult(kind=check.kind, status="pass" if ok else "fail", detail=_short(detail))


# --- Protected files ------------------------------------------------------------------------------


def _matching(workspace: Path, pattern: str) -> dict[str, str]:
    return {name: file_hash(path) for name, path in matching(workspace, pattern)}


def matching(workspace: Path, pattern: str) -> Iterator[tuple[str, Path]]:
    """Name and real path of each file. Raises ValueError if anything leads out of the workspace."""
    root = workspace.resolve(strict=True)
    if ".." in Path(pattern).parts or Path(pattern).is_absolute() or Path(pattern).drive:
        raise ValueError("the pattern must stay inside the workspace")
    # A folder, or a pattern ending in **, means every file below it.
    if pattern.endswith("**"):
        pattern += "/*"
    elif (root / pattern).is_dir():
        pattern += "/**/*"
    for path in root.glob(pattern):
        name = path.relative_to(root).as_posix()
        if path.is_dir() and (path.is_symlink() or path.is_junction()):
            raise ValueError(f"{name} is a link to a folder")
        if path.is_file() and not CACHES.intersection(path.relative_to(root).parts[:-1]):
            yield name, inside(root, name)


def _changed(workspace: Path, contract: Contract) -> CheckResult | None:
    changed: set[str] = set()
    for pattern, recorded in contract.protected.items():
        try:
            current = _matching(workspace, pattern)
        except (ValueError, OSError, NotImplementedError) as error:
            changed.add(f"{pattern} ({error})")
            continue
        changed |= {name for name, _ in current.items() ^ recorded.items()}
    if not changed:
        return None
    names = ", ".join(sorted(changed)[:10])
    return CheckResult(
        kind="protected",
        status="tampered",
        detail=_short(f"Protected files were changed, added or removed: {names}"),
    )


# --- The person -----------------------------------------------------------------------------------


def _person(yes: bool, question: str) -> CheckResult:
    if yes:
        return CheckResult(
            kind="person", status="pass", detail=_short(f"You confirmed it: {question}")
        )
    return CheckResult(kind="person", status="needs_person", detail=_short(question))


def _steered(home: Home, task: Task) -> str:
    parents = _parents_files(home, task)
    names = steering.changes(home.db.read(), task.id, task.workspace, task.contract, parents)
    return _steered_by(home, task, names)


def _steered_by(home: Home, task: Task, settings: str = "") -> str:
    """The question about these settings and about the scripts that the checks run."""
    found = [name for name in _changed_scripts(home, task) if name not in settings]
    names = ", ".join([*found, *([settings] if settings else [])])
    if not names:
        return ""
    return (
        f"These files can change what a command check does, and they are not as they were before"
        f" the first run: {names}. Look at them. Does the result count?"
    )


def _changed_scripts(home: Home, task: Task) -> list[str]:
    before = _before(home.db.read(), task.id, contract_hash(task.contract)) or {}
    places = [scripts.Place(**place) for place in before.get("runs", ())]
    changed = scripts.changes(task.workspace, places)
    if not changed:
        return []
    parents = _parents_files(home, task)
    return [f"{n} ({how})" for n, how in changed.items() if not _is(task, n, parents(n))]


def _is(task: Task, name: str, text: str | None) -> bool:
    """Whether the file is as the parent task has it."""
    if not text:
        return False
    try:
        path = inside(task.workspace, name)
        here = path.read_text("utf-8", errors="replace")
    except (OSError, ValueError):
        return False
    return path == task.workspace.resolve() / name and here.splitlines() == text.splitlines()


def _parents_files(home: Home, task: Task) -> Callable[[str], str | None]:
    """The files in the last commit of the parent's repository, for a subtask in a worktree."""
    root = home.path / "worktrees" / task.id
    if task.parent_id is None or not task.workspace.is_relative_to(root):
        return lambda name: None
    try:
        repo = git.find(load(home.db.read(), task.parent_id).workspace)
    except git.Unsafe:
        repo = None
    if repo is None:
        return lambda name: None
    top, inner = repo.top, task.workspace.relative_to(root)

    def text(name: str) -> str:
        code, out, _ = git.run(top, "cat-file", "blob", f"HEAD:{(inner / name).as_posix()}")
        return out if code == 0 else ""

    return text


def _said_yes(home: Home, task: Task, run_id: str | None, state: str) -> bool:
    row = (
        home.db.read()
        .execute(
            "SELECT data FROM events WHERE task_id = ? AND type = ? ORDER BY seq DESC LIMIT 1",
            (task.id, CONFIRMED),
        )
        .fetchone()
    )
    said = json.loads(row["data"]) if row else {}
    return said.get("yes") is True and said.get("seen") == seen(task, run_id, state)


def seen(task: Task, run_id: str | None, workspace_state: str) -> dict[str, str | None]:
    """The exact state of the work that a yes is about."""
    return {
        "contract": contract_hash(task.contract),
        "workspace": workspace_state,
        "run": run_id,
    }


# --- Commands, files, receipts --------------------------------------------------------------------


async def _command(check: CommandCheck, workspace: Path) -> tuple[bool, str]:
    code, tail, _ = await run_program(check.argv, workspace, check.timeout_s)
    shown = shlex.join(check.argv)
    if code == check.expect_exit:
        return True, f"{shown} exited with {code}.\n{tail}".strip()
    return False, f"{shown} exited with {code}, expected {check.expect_exit}.\n{tail}"


async def run_program(
    argv: Sequence[str],
    workspace: Path,
    timeout_s: float,
    env: Mapping[str, str] | None = None,
    plain: Mapping[str, str] | None = None,
) -> tuple[int, str, str]:
    """Without a shell, in the workspace, with none of our keys, and nothing it starts outlives it.
    Returns the exit code, the end of what it printed, and a hash of all it printed to stdout.
    `env`: variables the person named for it. Their values are taken out of what it printed.
    `plain`: variables that hold no secret, so their values stay."""
    program, *rest = argv
    named = env or {}
    values = sorted(
        ((part, name) for name, value in named.items() for part in value.splitlines()),
        key=lambda found: -len(found[0]),
    )

    def hidden(text: str) -> str:
        for part, name in values:
            if len(part) >= 3:
                text = text.replace(part, f"<{name}>")
        return text

    if Path(program).name != program:
        program = str(workspace / program)
    printed = sha256()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as cache:
        # Python then ignores compiled files in the workspace, which need not match their source.
        given = clean_env(extra={"PYTHONPYCACHEPREFIX": cache, "PYTHONDONTWRITEBYTECODE": "1"})
        child = await ChildProcess.start(
            [program, *rest],
            cwd=workspace,
            env=given | dict(named) | dict(plain or {}),
            timeout_s=timeout_s,
        )
        async with child:
            tail = ""
            async for line in child.lines():
                said = hidden(line.text)
                printed.update(f"{said}\n".encode("utf-8", "replace"))
                tail = f"{tail}{clean.text(said)[-_DETAIL:]}\n"[-_KEPT:]
            code = await child.wait()
            # Hidden before it is cut: half a key is not known for one.
            errors = clean.text(hidden(child.stderr_tail))
            tail = f"{clean.text(tail)}{errors}".strip()[-_DETAIL:]
            if child.timed_out:
                shown = shlex.join(argv)
                raise TimeoutError(f"{shown} did not finish in {timeout_s:g} s. {tail}")
            if child.over_memory:
                raise OSError(f"{shlex.join(argv)}: {memory.over(child.limit_mb)} {tail}")
    return code, tail, printed.hexdigest()


def _file(check: FileCheck, workspace: Path) -> tuple[bool, str]:
    path = inside(workspace, check.path)
    if not path.is_file():
        return False, f"{check.path} does not exist."
    if check.contains is None:
        return True, f"{check.path} exists."
    if check.contains in _read(path).decode("utf-8", errors="replace"):
        return True, f"{check.path} contains the expected text."
    return False, f"{check.path} does not contain {check.contains[:200]!r}."


def _receipt(check: ReceiptCheck, workspace: Path) -> tuple[bool, str]:
    path = inside(workspace, check.path)
    if not path.is_file():
        return False, f"{check.path} does not exist."
    receipt = json.loads(_read(path), object_pairs_hook=_no_repeats, parse_constant=_no_constant)
    if not isinstance(receipt, dict) or not isinstance(receipt.get("signature"), str):
        return False, f"{check.path} is not a signed receipt."
    signed = {k: v for k, v in receipt.items() if k != "signature"}
    try:
        Ed25519PublicKey.from_public_bytes(_key_bytes(check.public_key)).verify(
            _key_bytes(receipt["signature"]), rfc8785.dumps(signed)
        )
    except InvalidSignature:
        return False, f"The signature in {check.path} is not by the pinned key."
    wrong = _differences(signed, check.fields)
    return not wrong, wrong or f"{check.path} is signed by the pinned key."


def _read(path: Path) -> bytes:
    with path.open("rb") as file:
        raw = file.read(_MAX_FILE + 1)
    if len(raw) > _MAX_FILE:
        raise ValueError(f"{path.name} is larger than {_MAX_FILE // 1_000_000} MB")
    return raw


def _key_bytes(text: str) -> bytes:
    """Base64, plain or URL-safe, with or without padding."""
    plain = text.strip().rstrip("=").replace("-", "+").replace("_", "/")
    return base64.b64decode(plain + "=" * (-len(plain) % 4), validate=True)


def _no_repeats(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("the JSON has the same key twice")
    return found


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


def _differences(value: Any, expected: Mapping[str, str | int | bool | None]) -> str:
    wrong = []
    for path, want in expected.items():
        try:
            got = value_at(value, path)
        except (KeyError, IndexError, ValueError, TypeError):
            wrong.append(f"{path} is missing")
            continue
        # In Python True == 1. Here they are different answers.
        if type(got) is not type(want) or got != want:
            wrong.append(f"{path} is {json.dumps(got)[:100]}, expected {json.dumps(want)[:100]}")
    return "; ".join(wrong)


def value_at(value: Any, path: str) -> Any:
    if isinstance(value, dict) and path in value:
        return value[path]
    for part in path.split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


# --- HTTP -----------------------------------------------------------------------------------------


async def _http(check: HttpCheck, local: bool) -> tuple[bool, str]:
    status, _, body = await fetch(check.url, local, check.timeout_s, wanted=check.status)
    if status != check.status:
        return False, f"{check.url} answered {status}, expected {check.status}."
    if check.json_equals:
        wrong = _differences(json.loads(body), check.json_equals)
        if wrong:
            return False, f"{check.url}: {wrong}"
    return True, f"{check.url} answered as expected."


async def fetch(
    address: str,
    local: bool,
    timeout_s: float,
    *,
    wanted: int = 200,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, httpx.Headers, bytes]:
    """One GET by the rules at the top of this file. `local`: for the person at this computer.
    Follows redirects at the same address, unless the status is `wanted`."""
    start = httpx.URL(address)
    if start.scheme not in ("http", "https") or not start.host:
        raise ValueError("the address must start with http:// or https://")
    # `trust_env` off: a proxy would make the connection, and our address check would be void.
    async with httpx.AsyncClient(
        verify=ssl.create_default_context(), trust_env=False, timeout=timeout_s
    ) as client:
        url = start
        for _ in range(_MAX_REDIRECTS + 1):
            status, answered, body = await _get(client, url, local, headers or {})
            if status == wanted or not (300 <= status < 400 and "location" in answered):
                return status, answered, body
            following = url.join(answered["location"])
            if (following.scheme, following.host, following.port) != (
                start.scheme,
                start.host,
                start.port,
            ):
                raise ValueError(f"{start.host} sent us to another address, {following.host}")
            url = following
    raise ValueError("too many redirects")


async def _get(
    client: httpx.AsyncClient, url: httpx.URL, local: bool, headers: Mapping[str, str]
) -> tuple[int, httpx.Headers, bytes]:
    port = url.port or (443 if url.scheme == "https" else 80)
    failure: Exception = OSError(f"{url.host} has no address")
    for address in await _addresses(url.host, port, local):
        try:
            async with client.stream(
                "GET",
                url.copy_with(host=address),
                headers={**headers, "Host": url.netloc.decode("ascii")},
                extensions={"sni_hostname": url.raw_host.decode("ascii")},
            ) as response:
                body = b""
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > _MAX_BODY:
                        raise ValueError("the answer is too large")
                return response.status_code, response.headers, body
        except httpx.ConnectError as error:
            failure = error
    raise failure


async def _addresses(host: str, port: int, local: bool) -> list[str]:
    named_private = local and _is_private_name(host)
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(str(entry[4][0]) for entry in found))
    if not named_private and not all(_is_public(a) for a in addresses):
        raise ValueError(
            f"{host} is a private address. If you mean a service on this computer or network, "
            "put localhost or its IP address in the check"
        )
    return addresses


def _is_private_name(host: str) -> bool:
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _is_public(text: str) -> bool:
    address = ipaddress.ip_address(text.split("%")[0])
    if isinstance(address, ipaddress.IPv6Address):
        inner = address.ipv4_mapped or address.sixtofour
        if inner is None and address in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
        if inner is not None:
            address = inner
    return address.is_global and not address.is_multicast


def explain(error: Exception) -> str:
    """For a person: what went wrong, without keys and control characters."""
    return _short(_why(error))


def _why(error: Exception) -> str:
    if isinstance(error, TimeoutError) and not str(error):
        return "It took too long."
    return str(error) or type(error).__name__


def _short(text: str) -> str:
    plain = clean.text(_CONTROL.sub("", text)).encode("utf-8", "replace").decode()
    return plain if len(plain) <= _DETAIL + 300 else f"{plain[:300]}\n...\n{plain[-_DETAIL:]}"
