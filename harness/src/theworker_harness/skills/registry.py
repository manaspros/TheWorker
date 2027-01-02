"""Which skills this machine holds, which may be used, and what proofs say about them.

The person approves exact bytes. Proofs, and nothing a publisher says, move a skill between
candidate, supported and suspended.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import uuid
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..connect.person import is_a_run, tell
from ..home import LOCAL_OWNER, Home
from ..store.db import canonical, now, stamp
from ..types import SkillStatus, ToolContext
from . import package as packages
from .package import Package, ScanFinding
from .package import SkillError as SkillError  # callers catch it from here

# Supported: passing proofs on this many separate tasks. One pass can be luck and two can be one
# kind of job done twice; three is the smallest number that is more than that. It is a label for
# what happened here, not a measurement that the skill caused it, so the counts are always shown.
SUPPORT_TASKS = 3
# Suspension looks at the most recent tasks, so that old failures age out and one failure never
# suspends: SUSPEND_FAILING of the last RECENT_TASKS end in failure, or two do and none passed yet.
RECENT_TASKS = 5
SUSPEND_FAILING = 3

STARTERS = ("done-contract", "plan-next-check-in", "review-a-diff", "search-then-store")

_USABLE = ("candidate", "supported")
_GENESIS = "0" * 64
_DIGEST = re.compile(r"[0-9a-f]{8,64}")


@dataclass(frozen=True)
class Counts:
    passed: int = 0  # separate tasks whose latest proof with this skill passed
    failed: int = 0  # and failed
    recent_failed: int = 0

    def __str__(self) -> str:
        return f"{self.passed} tasks passed, {self.failed} failed"


@dataclass(frozen=True)
class Skill:
    digest: str
    name: str
    version: str
    description: str
    origin: str
    publisher: str | None
    status: SkillStatus
    status_reason: str | None
    approved: bool
    active: bool
    scripts_allowed: bool
    expires_at: str | None
    findings: tuple[ScanFinding, ...]
    counts: Counts
    claims: Mapping[str, Any] | None  # what the publisher says about it; never used here

    @property
    def scan_summary(self) -> str:
        return packages.summary(list(self.findings))


@dataclass(frozen=True)
class Rollback:
    active: Skill
    suspended: list[str]  # core wakes the open tasks that used these


class LogBroken(SkillError):
    pass


# --- Stored files ---------------------------------------------------------------------------------


def root(home: Home) -> Path:
    return home.path / "skills"


def stored(home: Home, digest: str) -> Package:
    """The stored bytes, hashed again now. Anything that changed them makes this fail."""
    try:
        found = packages.read(root(home) / digest)
    except SkillError as error:
        raise SkillError(f"the stored files of {digest[:12]} changed. Add the skill again.") from (
            error
        )
    if found.digest != digest:
        raise SkillError(
            f"the stored files of {found.name} changed after it was added. Add the skill again "
            "from a copy you trust, and approve what you add."
        )
    return found


def intact(home: Home, digest: str) -> bool:
    try:
        stored(home, digest)
    except SkillError:
        return False
    return True


def _write_files(home: Home, package: Package) -> None:
    target = root(home) / package.digest
    if intact(home, package.digest):
        return
    staging = root(home) / f".tmp-{uuid.uuid4().hex}"
    for path, data in package.files.items():
        file = staging / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    if os.path.lexists(target):
        shutil.rmtree(target)
    os.replace(staging, target)


def _claims(home: Home, digest: str) -> Mapping[str, Any] | None:
    try:
        found = json.loads((root(home) / f"{digest}.json").read_text("utf-8"))["claims"]
    except (OSError, ValueError, KeyError):
        return None
    return found if isinstance(found, dict) else None


# --- Log ------------------------------------------------------------------------------------------


def _log(
    conn: sqlite3.Connection, digest: str, action: str, *, by: str = "person", **more: Any
) -> None:
    last = conn.execute("SELECT hash FROM skill_log ORDER BY seq DESC LIMIT 1").fetchone()
    previous = last["hash"] if last else _GENESIS
    entry = canonical({"at": now(), "digest": digest, "action": action, "by": by, **more})
    conn.execute(
        "INSERT INTO skill_log(prev_hash, entry, hash) VALUES (?,?,?)",
        (previous, entry, hashlib.sha256((previous + entry).encode()).hexdigest()),
    )


def verify_log(home: Home) -> int:
    """The number of entries. Raises LogBroken when one was edited, removed or reordered.

    A cut off tail cannot be seen from the chain alone.
    """
    previous, count = _GENESIS, 0
    for row in home.db.read().execute("SELECT * FROM skill_log ORDER BY seq"):
        expected = hashlib.sha256((previous + row["entry"]).encode()).hexdigest()
        if row["prev_hash"] != previous or row["hash"] != expected:
            raise LogBroken(f"the skill log was altered at entry {row['seq']}.")
        previous, count = row["hash"], count + 1
    return count


def history(home: Home, digest: str) -> list[dict[str, Any]]:
    rows = home.db.read().execute("SELECT entry FROM skill_log ORDER BY seq")
    return [e for e in (json.loads(r["entry"]) for r in rows) if e["digest"] == digest]


def _set_status(
    conn: sqlite3.Connection, digest: str, status: SkillStatus, reason: str | None, by: str
) -> None:
    before = conn.execute("SELECT status FROM skills WHERE digest = ?", (digest,)).fetchone()
    conn.execute(
        "UPDATE skills SET status = ?, status_reason = ? WHERE digest = ?",
        (status, reason, digest),
    )
    _log(conn, digest, "status", by=by, before=before["status"], after=status, reason=reason)


# --- Add ------------------------------------------------------------------------------------------


def add(home: Home, folder: Path, *, origin: str = "local") -> str:
    """Store a skill folder and return its digest. It can be used only after `approve`."""
    return add_package(home, packages.read(folder, named_folder=True), origin=origin)


def add_starters(home: Home) -> list[str]:
    """The skills that ship with the harness, as drafts for the person to read and approve."""
    need_person()
    here = Path(__file__).resolve().parents[1]
    folder = here / "starter_skills"  # in a wheel
    if not folder.is_dir():
        folder = here.parents[1] / "skills"  # in a checkout
    return [add(home, folder / name) for name in STARTERS]


def add_package(
    home: Home,
    package: Package,
    *,
    origin: str,
    publisher: str | None = None,
    signature: str | None = None,
    claims: Mapping[str, Any] | None = None,
) -> str:
    """Anything that did not come from the person's own folder starts as a candidate."""
    _write_files(home, package)
    findings = canonical([asdict(f) for f in packages.scan(package)])
    status = "draft" if origin == "local" else "candidate"
    with home.db.tx() as conn:
        known = conn.execute(
            "SELECT publisher FROM skills WHERE digest = ?", (package.digest,)
        ).fetchone()
        if claims is not None:
            (root(home) / f"{package.digest}.json").write_text(
                canonical({"claims": dict(claims)}), "utf-8"
            )
        if known is not None:
            if known["publisher"] is None and publisher is not None:
                conn.execute(
                    "UPDATE skills SET publisher = ?, signature = ? WHERE digest = ?",
                    (publisher, signature, package.digest),
                )
                _log(conn, package.digest, "publisher", publisher=publisher)
            return package.digest
        version = _free_version(conn, package)
        conn.execute(
            "INSERT INTO skills(digest, name, version, description, origin, publisher, signature,"
            " status, scan, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                package.digest,
                package.name,
                version,
                package.description,
                origin,
                publisher,
                signature,
                status,
                findings,
                now(),
            ),
        )
        _log(conn, package.digest, "added", name=package.name, version=version, after=status)
    return package.digest


def _free_version(conn: sqlite3.Connection, package: Package) -> str:
    rows = conn.execute("SELECT version FROM skills WHERE name = ?", (package.name,))
    taken = {r["version"] for r in rows}
    if package.version is None:
        number = len(taken) + 1
        while str(number) in taken:
            number += 1
        return str(number)
    if package.version not in taken:
        return package.version
    return f"{package.version}+{package.digest[:8]}"


# --- Read -----------------------------------------------------------------------------------------


def resolve(home: Home, ref: str, *, by_name: bool = True) -> str:
    """A digest, the start of one (8 characters or more), or with `by_name` a skill's name."""
    conn = home.db.read()
    if _DIGEST.fullmatch(ref):
        cursor = conn.execute("SELECT digest FROM skills WHERE digest LIKE ?", (ref + "%",))
        found = [r["digest"] for r in cursor]
        if len(found) == 1:
            return str(found[0])
    if by_name:
        row = conn.execute("SELECT digest FROM skill_active WHERE name = ?", (ref,)).fetchone()
        if row:
            return str(row["digest"])
        rows = conn.execute("SELECT digest FROM skills WHERE name = ?", (ref,)).fetchall()
        if len(rows) == 1:
            return str(rows[0]["digest"])
    raise SkillError(f"no single skill matches {ref!r}. List the skills and give the digest.")


def show(home: Home, ref: str) -> Skill:
    return _skill(home, home.db.read(), resolve(home, ref))


def list_(home: Home) -> list[Skill]:
    conn = home.db.read()
    rows = conn.execute("SELECT digest FROM skills ORDER BY name, rowid").fetchall()
    return [_skill(home, conn, r["digest"]) for r in rows]


def _skill(home: Home, conn: sqlite3.Connection, digest: str) -> Skill:
    row = conn.execute(
        "SELECT s.*, a.digest IS NOT NULL AS active FROM skills s"
        " LEFT JOIN skill_active a ON a.digest = s.digest WHERE s.digest = ?",
        (digest,),
    ).fetchone()
    return Skill(
        digest=digest,
        name=row["name"],
        version=row["version"],
        description=row["description"],
        origin=row["origin"],
        publisher=row["publisher"],
        status=row["status"],
        status_reason=row["status_reason"],
        approved=row["approved_at"] is not None,
        active=bool(row["active"]),
        scripts_allowed=bool(row["scripts_allowed"]),
        expires_at=row["expires_at"],
        findings=tuple(ScanFinding(**f) for f in json.loads(row["scan"])),
        counts=counts(conn, digest),
        claims=_claims(home, digest),
    )


def unusable(skill: Skill) -> str | None:
    """Why the person's records do not allow this skill to run, or None. Bytes are checked apart."""
    if skill.status not in _USABLE:
        return f"it is {skill.status}" + (
            f" ({skill.status_reason})" if skill.status_reason else ""
        )
    if not skill.approved:
        return "the person has not approved these bytes"
    if skill.expires_at is not None and skill.expires_at <= now():
        return "it has expired"
    return None


def search(
    home: Home,
    query: str,
    *,
    usable_only: bool = False,
    among: Collection[str] | None = None,
    limit: int = 10,
) -> list[Skill]:
    """Words of the query found in the name (worth 3) or the description, best evidence first.
    `among` are the digests that somebody has, instead of those of the whole installation."""
    words = set(re.findall(r"\w+", query.casefold()))
    ranked: list[tuple[int, int, int, str, Skill]] = []
    for skill in list_(home):
        if skill.status in ("revoked", "expired"):
            continue
        had = skill.active if among is None else skill.digest in among
        if usable_only and (unusable(skill) or not had):
            continue
        name = set(re.findall(r"\w+", skill.name.casefold()))
        text = set(re.findall(r"\w+", skill.description.casefold()))
        score = sum(3 * (w in name) + (w in text) for w in words)
        if score or not words:
            supported = skill.status == "supported"
            ranked.append((-score, -supported, -skill.counts.passed, skill.name, skill))
    return [r[-1] for r in sorted(ranked, key=lambda r: r[:4])][:limit]


# --- The person's decisions -----------------------------------------------------------------------


def need_person() -> None:
    """What a skill says is followed by every later run, so no run may let one in."""
    if is_a_run():
        raise SkillError("A process of a run cannot do this. Only a person approves a skill.")


def approve(home: Home, digest: str, *, activate: bool = True) -> Skill:
    """Approve these exact bytes and make this the version in use. With `activate` False only one
    bot will have it, see `for_bots`."""
    need_person()
    digest = resolve(home, digest, by_name=False)
    package = stored(home, digest)
    with home.db.tx() as conn:
        status = _status(conn, digest)
        if status not in ("draft", *_USABLE):
            raise SkillError(f"{package.name} is {status}. It cannot be approved as it is.")
        conn.execute("UPDATE skills SET approved_at = ? WHERE digest = ?", (now(), digest))
        _log(conn, digest, "approved")
        if status == "draft":
            _set_status(conn, digest, "candidate", "approved", "person")
        if activate:
            _activate(conn, package.name, digest)
            text = (
                f"The skill {package.name} ({digest[:8]}) was approved. All work here can use it."
            )
            tell(conn, (), "skill", text)
    return show(home, digest)


def allow_scripts(home: Home, digest: str, allow: bool = True) -> Skill:
    """Scripts are not confined: an agent that runs one runs it as the person."""
    if allow:
        need_person()
    digest = resolve(home, digest, by_name=False)
    name = stored(home, digest).name
    with home.db.tx() as conn:
        conn.execute("UPDATE skills SET scripts_allowed = ? WHERE digest = ?", (allow, digest))
        _log(conn, digest, "scripts", allowed=allow)
        if allow:
            text = (
                f"The scripts of the skill {name} ({digest[:8]}) may run now (--allow-scripts)."
                " They can do everything you can do."
            )
            tell(conn, (), "skill", text)
    if not allow:
        withdraw_placed(home, [digest])
    return show(home, digest)


def set_active(home: Home, ref: str) -> Skill:
    digest = resolve(home, ref)
    skill = show(home, digest)
    if problem := unusable(skill):
        raise SkillError(f"{skill.name} {skill.version} cannot be made active: {problem}.")
    stored(home, digest)
    with home.db.tx() as conn:
        _activate(conn, skill.name, digest)
    return show(home, digest)


def _activate(conn: sqlite3.Connection, name: str, digest: str) -> None:
    row = conn.execute("SELECT digest FROM skill_active WHERE name = ?", (name,)).fetchone()
    if row and row["digest"] == digest:
        return
    conn.execute(
        "INSERT INTO skill_active(name, digest) VALUES (?,?)"
        " ON CONFLICT(name) DO UPDATE SET digest = excluded.digest",
        (name, digest),
    )
    _log(conn, digest, "active", name=name, before=row["digest"] if row else None)


def _order(version: str, rowid: int) -> tuple[list[int], int]:
    return [int(n) for n in re.findall(r"\d+", version.split("+")[0])], rowid


def rollback(home: Home, name: str) -> Rollback:
    """Go to the newest earlier version that may still run, and suspend the one left behind."""
    conn = home.db.read()
    leaving = resolve(home, name)
    rows = conn.execute(
        "SELECT rowid, digest, name, version FROM skills WHERE name ="
        " (SELECT name FROM skills WHERE digest = ?)",
        (leaving,),
    ).fetchall()
    order = {r["digest"]: _order(r["version"], r["rowid"]) for r in rows}
    earlier = sorted((d for d in order if order[d] < order[leaving]), key=order.__getitem__)
    target = next(
        (d for d in reversed(earlier) if not unusable(_skill(home, conn, d)) and intact(home, d)),
        None,
    )
    if target is None:
        raise SkillError(
            f"{rows[0]['name']} has no earlier version that may run. Suspend it instead."
        )
    suspended: list[str] = []
    with home.db.tx() as tx:
        _activate(tx, rows[0]["name"], target)
        if _status(tx, leaving) in ("draft", *_USABLE):
            _set_status(tx, leaving, "suspended", "left by rollback", "person")
            suspended.append(leaving)
    withdraw_placed(home, [leaving])
    return Rollback(show(home, target), suspended)


def suspend(home: Home, ref: str, reason: str) -> list[str]:
    """Returns the digests now suspended, so that core can wake the tasks that used them."""
    digest = resolve(home, ref)
    with home.db.tx() as conn:
        if _status(conn, digest) not in ("draft", *_USABLE):
            return []
        _set_status(conn, digest, "suspended", reason, "person")
    withdraw_placed(home, [digest])
    return [digest]


def restore(home: Home, digest: str, reason: str) -> Skill:
    """The person's decision to bring a suspended skill back. Its counts start again."""
    need_person()
    digest = resolve(home, digest, by_name=False)
    stored(home, digest)
    with home.db.tx() as conn:
        if _status(conn, digest) != "suspended":
            raise SkillError("only a suspended skill can be restored.")
        _log(conn, digest, "restored", reason=reason)
        approved = conn.execute(
            "SELECT approved_at FROM skills WHERE digest = ?", (digest,)
        ).fetchone()["approved_at"]
        _set_status(conn, digest, "candidate" if approved else "draft", reason, "person")
    return show(home, digest)


def revoke(home: Home, ref: str, reason: str) -> list[str]:
    """Final. Returns the digests that stopped being usable."""
    digest = resolve(home, ref)
    with home.db.tx() as conn:
        done = revoke_in(conn, digest, reason, "person")
    withdraw_placed(home, done)
    return done


def revoke_in(conn: sqlite3.Connection, digest: str, reason: str, by: str) -> list[str]:
    row = conn.execute("SELECT status FROM skills WHERE digest = ?", (digest,)).fetchone()
    if row is None or row["status"] == "revoked":
        return []
    _set_status(conn, digest, "revoked", reason, by)
    return [digest]


def set_expiry(home: Home, ref: str, when: datetime | None) -> Skill:
    need_person()
    digest = resolve(home, ref)
    at = None if when is None else stamp(when)
    with home.db.tx() as conn:
        conn.execute("UPDATE skills SET expires_at = ? WHERE digest = ?", (at, digest))
        _log(conn, digest, "expiry", at_time=at)
    return show(home, digest)


def discard(conn: sqlite3.Connection, digest: str) -> bool:
    """Take a skill out that nothing needs any more. The log keeps that it was here. The files are
    deleted by the caller, after its transaction (`delete_files`)."""
    if conn.execute("SELECT 1 FROM skills WHERE digest = ?", (digest,)).fetchone() is None:
        return False
    conn.execute("DELETE FROM skill_active WHERE digest = ?", (digest,))
    conn.execute("DELETE FROM skill_uses WHERE digest = ?", (digest,))
    conn.execute("DELETE FROM bot_skills WHERE digest = ?", (digest,))
    conn.execute("DELETE FROM skill_left_out WHERE digest = ?", (digest,))
    conn.execute("DELETE FROM skills WHERE digest = ?", (digest,))
    _log(conn, digest, "discarded", by="harness")
    return True


def delete_files(home: Home, digest: str) -> None:
    withdraw_placed(home, [digest])
    shutil.rmtree(root(home) / digest, ignore_errors=True)
    (root(home) / f"{digest}.json").unlink(missing_ok=True)


def expire_due(home: Home) -> list[str]:
    """Mark skills whose date has passed. Loading refuses them even before this runs."""
    with home.db.tx() as conn:
        rows = conn.execute(
            "SELECT digest FROM skills WHERE expires_at <= ? AND status IN"
            " ('draft','candidate','supported','suspended')",
            (now(),),
        ).fetchall()
        due = [str(r["digest"]) for r in rows]
        for digest in due:
            _set_status(conn, digest, "expired", "its date passed", "harness")
    withdraw_placed(home, due)
    return due


def _status(conn: sqlite3.Connection, digest: str) -> SkillStatus:
    row = conn.execute("SELECT status FROM skills WHERE digest = ?", (digest,)).fetchone()
    status: SkillStatus = row["status"]
    return status


def withdraw_placed(home: Home, digests: Iterable[str]) -> None:
    from . import place  # place reads this module, so the import waits until here

    for digest in digests:
        place.withdraw(home, digest)


def left_out_for(conn: sqlite3.Connection, engine: str, model: str | None) -> set[str]:
    """The versions that the person agreed not to offer to this model, after a measurement."""
    label = f"{engine}:{model}" if model else engine
    rows = conn.execute("SELECT digest FROM skill_left_out WHERE model = ?", (label,))
    return {r["digest"] for r in rows}


# --- Uses -----------------------------------------------------------------------------------------


def record_use(home: Home, context: ToolContext, digest: str) -> None:
    """Put the use on record while the outcome is still unknown. Chats have no proofs to count."""
    if context.task_id is None:
        return
    with home.db.tx() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO skill_uses(run_id, task_id, digest) VALUES (?,?,?)",
            (context.run_id, context.task_id, digest),
        )


# --- Evidence -------------------------------------------------------------------------------------


def counts(conn: sqlite3.Connection, digest: str, owner: str | None = None) -> Counts:
    """Derived from proofs each time, never stored.

    A task counts once, by its latest proof made after it loaded the skill. Subtasks count as
    their top task, so that splitting work cannot raise the numbers. A proof that failed only
    because a check could not run, or waits for the person, says nothing about the skill. Nor does
    a pass the run did not earn (it broke, or the checks passed before the work): it has no reward.
    With `owner`, only that person's tasks are counted.
    """
    name = conn.execute("SELECT name FROM skills WHERE digest = ?", (digest,)).fetchone()
    if name is None:
        return Counts()
    since = conn.execute(
        "SELECT COALESCE(MAX(json_extract(entry, '$.at')), '') AS at FROM skill_log"
        " WHERE json_extract(entry, '$.digest') = ? AND json_extract(entry, '$.action') = ?",
        (digest, "restored"),
    ).fetchone()["at"]
    outcomes: dict[str, tuple[str, bool]] = {}
    uses = conn.execute(
        "SELECT u.task_id, MIN(r.started_at) AS started FROM skill_uses u"
        " JOIN runs r ON r.id = u.run_id JOIN tasks t ON t.id = u.task_id"
        " WHERE u.digest = ? AND (? IS NULL OR t.owner = ?) GROUP BY u.task_id",
        (digest, owner, owner),
    ).fetchall()
    for use in uses:
        proofs = conn.execute(
            # A run that loaded another version of this skill instead is that version's proof.
            "SELECT p.passed, p.results, p.created_at FROM proofs p"
            " WHERE p.task_id = ? AND p.created_at >= ?"
            " AND (p.passed = 0 OR p.run_id IS NULL OR EXISTS (SELECT 1 FROM rewards w"
            "   JOIN proofs q ON q.id = w.proof_id WHERE q.run_id = p.run_id AND w.passed = 1))"
            " AND (EXISTS (SELECT 1 FROM skill_uses m WHERE m.run_id = p.run_id AND m.digest = ?)"
            "   OR NOT EXISTS (SELECT 1 FROM skill_uses o JOIN skills s ON s.digest = o.digest"
            "     WHERE o.run_id = p.run_id AND s.name = ?))"
            " ORDER BY p.created_at DESC, p.rowid DESC",
            (use["task_id"], max(use["started"], since), digest, name["name"]),
        )
        for proof in proofs:
            passed = bool(proof["passed"])
            if passed or _blames(proof["results"]):
                top = _top_task(conn, use["task_id"])
                latest = (proof["created_at"], passed)
                outcomes[top] = max(outcomes.get(top, latest), latest)
                break
    ordered = [passed for _, passed in sorted(outcomes.values())]
    return Counts(
        passed=ordered.count(True),
        failed=ordered.count(False),
        recent_failed=ordered[-RECENT_TASKS:].count(False),
    )


def _blames(results: str) -> bool:
    return any(r["status"] in ("fail", "tampered") for r in json.loads(results))


def _top_task(conn: sqlite3.Connection, task_id: str) -> str:
    seen = {task_id}
    while True:
        row = conn.execute("SELECT parent_id FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None or row["parent_id"] is None or row["parent_id"] in seen:
            return task_id
        task_id = row["parent_id"]
        seen.add(task_id)


def on_proof(
    conn: sqlite3.Connection, proof_id: str, task_id: str, run_id: str | None, passed: bool
) -> list[str]:
    """Core calls this in the transaction that stored the proof.

    Returns the digests this proof suspended. After the transaction, core wakes the open tasks
    that used them and calls `place.withdraw` for each.
    """
    proof = conn.execute(
        "SELECT passed FROM proofs WHERE id = ? AND task_id = ? AND run_id IS ?",
        (proof_id, task_id, run_id),
    ).fetchone()
    if proof is None or bool(proof["passed"]) != passed:
        raise ValueError("on_proof needs the proof that was just stored")
    # Skills are shared by the installation. A hosted person's tasks are kept as evidence, but
    # only the tasks of the person at this computer change a status.
    owner = conn.execute("SELECT owner FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if owner is None or owner["owner"] != LOCAL_OWNER:
        return []
    suspended: list[str] = []
    rows = conn.execute(
        "SELECT DISTINCT u.digest, s.status FROM skill_uses u JOIN skills s ON s.digest = u.digest"
        " WHERE u.task_id = ? AND s.status IN ('candidate','supported')",
        (task_id,),
    ).fetchall()
    for row in rows:
        digest, current = row["digest"], row["status"]
        seen = counts(conn, digest, LOCAL_OWNER)
        if seen.recent_failed >= SUSPEND_FAILING or (seen.recent_failed >= 2 and not seen.passed):
            reason = f"{seen.recent_failed} recent tasks failed with it ({seen} in all)"
            _set_status(conn, digest, "suspended", reason, "harness")
            suspended.append(digest)
            continue
        earned = seen.passed >= SUPPORT_TASKS and not seen.recent_failed
        status: SkillStatus = "supported" if earned else "candidate"
        if status != current:
            _set_status(conn, digest, status, str(seen), "harness")
    return suspended
