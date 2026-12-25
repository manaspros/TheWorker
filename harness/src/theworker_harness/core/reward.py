"""Pass and fail counts per engine and skill, and the rule that lets them change a choice.

A count comes only from a stored proof, and each run counts at most once. A proof that waits for
the person counts as nothing: nobody has judged the work yet. Their yes or no then makes a proof
that counts, because the person's check is part of the contract. A tampered proof is a fail: the
engine changed what it must not touch. A check that could not run fails the proof, and so counts
for the engine, which must leave work that can be checked. It says nothing about a skill.

A pass is earned only by a run that ended well and found the checks not passing. If the run broke,
or the checks passed before the first run, the pass counts for nobody. An exception is a run that
repairs what an earlier one broke: that one's failure counts, so the repair does too.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Sequence
from typing import Literal

from ..home import Home
from ..skills import registry as skills
from ..store.db import Db, stamp
from ..types import ArmCount, Choice
from . import contracts
from .contracts import Proof
from .life import Task

ArmKind = Literal["engine", "skill", "search"]
MIN_TRIALS = 10
_TAIL = 0.05  # each side of a 90% interval
_TAIL_SIDE = 1.645  # the same for a normal curve, which a Beta of many trials is close to
_MANY = 1_000


def settle(tx: sqlite3.Connection, task: Task, proof: Proof) -> list[str]:
    """Store a proof with everything that follows from it. Returns the skills it suspended."""
    contracts.store(tx, task.owner, proof)
    if _cut_off(tx, proof) or (proof.passed and not _earned(tx, proof)):
        return []
    record(tx, proof, task_class=task.task_class)
    return skills.on_proof(tx, proof.id, task.id, proof.run_id, proof.passed)


def _cut_off(conn: sqlite3.Connection, proof: Proof) -> bool:
    """Whether the last run says nothing about its engine: the harness stopped or died, or the
    provider refused before any answer."""
    run = conn.execute(
        "SELECT status, cost_microusd = 0 AND coalesce(json_extract(usage, '$.output_tokens'), 0)"
        " = 0 AS free FROM runs WHERE id = ?",
        (proof.run_id,),
    ).fetchone()
    return run is not None and (
        run["status"] in ("lost", "cancelled") or (run["status"] == "error" and run["free"] == 1)
    )


def _earned(conn: sqlite3.Connection, proof: Proof) -> bool:
    if proof.run_id is None:
        return True  # `record` leaves it out
    run = conn.execute("SELECT status FROM runs WHERE id = ?", (proof.run_id,)).fetchone()
    if run["status"] != "ok":
        return False
    before = contracts.passed_before(conn, proof.task_id, proof.contract_hash)
    return not before or contracts.repaired(conn, proof)


def record(conn: sqlite3.Connection, proof: Proof, *, task_class: str) -> None:
    """Call it after the proof and the run's result are stored, in the same transaction."""
    if proof.run_id is None or proof.verdict == "needs_person":
        return
    counted = conn.execute(
        "SELECT 1 FROM rewards w JOIN proofs p ON p.id = w.proof_id WHERE p.run_id = ?",
        (proof.run_id,),
    ).fetchone()
    if counted:
        return
    run = conn.execute("SELECT * FROM runs WHERE id = ?", (proof.run_id,)).fetchone()
    tokens = conn.execute(
        "SELECT coalesce(json_extract(?, '$.input_tokens'), 0)"
        " + coalesce(json_extract(?, '$.output_tokens'), 0)",
        (run["usage"], run["usage"]),
    ).fetchone()[0]
    arms = [("engine", run["engine"])]
    if proof.passed or any(r.status in ("fail", "tampered") for r in proof.results):
        used = conn.execute("SELECT digest FROM skill_uses WHERE run_id = ?", (proof.run_id,))
        arms += [("skill", r["digest"]) for r in used]
    conn.executemany(
        "INSERT INTO rewards(proof_id, task_class, arm_kind, arm, passed, cost_microusd,"
        " tokens, at) VALUES (?,?,?,?,?,?,?,?)",
        [
            (
                proof.id,
                task_class,
                kind,
                arm,
                int(proof.passed),
                run["cost_microusd"],
                tokens,
                stamp(proof.created_at),
            )
            for kind, arm in arms
        ],
    )


def counts(db: Db, task_class: str, arm_kind: ArmKind = "engine") -> tuple[ArmCount, ...]:
    rows = db.read().execute(
        "SELECT arm, sum(passed) AS passed, sum(1 - passed) AS failed,"
        " coalesce(sum(cost_microusd), 0) AS known, sum(cost_microusd IS NULL) AS unknown,"
        " sum(tokens) AS tokens FROM rewards WHERE task_class = ? AND arm_kind = ?"
        " GROUP BY arm ORDER BY arm",
        (task_class, arm_kind),
    )
    return tuple(
        ArmCount(r["arm"], r["passed"], r["failed"], r["known"], r["unknown"], r["tokens"])
        for r in rows
    )


def choose(
    home: Home, task_class: str, candidates: Sequence[str], *, named: str | None = None
) -> Choice:
    """`candidates` are the engines that can run now. `named` is what the person asked for.

    The default is the setting `default_engine` if it can run, else the first candidate. Another
    engine replaces it only when both have at least 10 trials on this kind of task and its whole
    90% interval lies above the default's.
    """
    if named is None and not candidates:
        raise ValueError("no engine can run")
    known = {c.arm: c for c in counts(home.db, task_class)}
    names = [named] if named else list(candidates)
    arms = tuple(known.get(n) or ArmCount(n, 0, 0, 0, 0, 0) for n in names)
    if named:
        return Choice(named, f"You asked for {named}.", arms)
    chosen = home.setting("default_engine")
    default = next((a for a in arms if a.arm == chosen), arms[0])
    _, bar = interval(default)
    better = [
        a for a in arms if min(_trials(a), _trials(default)) >= MIN_TRIALS and interval(a)[0] > bar
    ]
    if better:
        best = max(better, key=lambda a: (interval(a)[0], -a.known_cost_microusd))
        return Choice(
            best.arm,
            f"{best.arm} passed {_score(best)} on {task_class!r} work, "
            f"clearly better than the default, {default.arm}, with {_score(default)}.",
            arms,
        )
    rest = "; ".join(f"{a.arm} {_score(a)}" for a in arms)
    return Choice(
        default.arm,
        f"{default.arm} is the default, and no other engine is clearly better on "
        f"{task_class!r} work yet (passed: {rest}).",
        arms,
    )


def interval(arm: ArmCount) -> tuple[float, float]:
    """The middle 90% of Beta(passed + 1, failed + 1)."""
    a, b = arm.passed + 1, arm.failed + 1
    if a + b > _MANY:  # the exact sum grows with every run, and this is worked out in a claim
        middle = a / (a + b)
        side = _TAIL_SIDE * math.sqrt(middle * (1 - middle) / (a + b + 1))
        return max(0.0, middle - side), min(1.0, middle + side)
    return _beta_quantile(a, b, _TAIL), _beta_quantile(a, b, 1 - _TAIL)


def _beta_quantile(a: int, b: int, q: float) -> float:
    low, high = 0.0, 1.0
    for _ in range(50):
        middle = (low + high) / 2
        if _beta_cdf(a, b, middle) < q:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _beta_cdf(a: int, b: int, x: float) -> float:
    """For whole numbers this is a binomial tail: P(at least a successes in a + b - 1)."""
    if x <= 0 or x >= 1:
        return float(x >= 1)
    n = a + b - 1
    top, log_x, log_rest = math.lgamma(n + 1), math.log(x), math.log1p(-x)
    return math.fsum(
        math.exp(top - math.lgamma(j + 1) - math.lgamma(n - j + 1) + j * log_x + (n - j) * log_rest)
        for j in range(a, n + 1)
    )


def _trials(arm: ArmCount) -> int:
    return arm.passed + arm.failed


def _score(arm: ArmCount) -> str:
    return f"{arm.passed} of {_trials(arm)}"
