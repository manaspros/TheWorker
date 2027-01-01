"""Pass and fail counts per model and skill, and the rule that lets them change a choice.

A count comes only from a stored proof, and each run counts at most once. A proof that waits for
the person counts as nothing: nobody has judged the work yet. Their yes or no then makes a proof
that counts, because the person's check is part of the contract. A tampered proof is a fail: the
engine changed what it must not touch. A check that could not run fails the proof, and so counts
for the engine, which must leave work that can be checked. It says nothing about a skill.

A pass is earned only by a run that ended well and found the checks not passing. If the run broke,
or the checks passed before the first run, the pass counts for nobody. An exception is a run that
repairs what an earlier one broke: that one's failure counts, so the repair does too.

What is stored names the engine. What is read is by engine **and** model, and of each task only the
first try: a second one gets the hard tasks, and whoever did it would look bad or good for that.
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
from . import contracts, models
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
    if _by_script(tx, proof) or _cut_off(tx, proof) or (proof.passed and not _earned(tx, proof)):
        return []
    record(tx, proof, task_class=task.task_class)
    return skills.on_proof(tx, proof.id, task.id, proof.run_id, proof.passed)


def _by_script(conn: sqlite3.Connection, proof: Proof) -> bool:
    """A saved script did the run (core/saved.py): that says nothing about an engine or a model."""
    query = "SELECT 1 FROM runs WHERE id = ? AND engine = 'saved'"
    return conn.execute(query, (proof.run_id,)).fetchone() is not None


def _cut_off(conn: sqlite3.Connection, proof: Proof) -> bool:
    """Whether the last run says nothing about its engine: the harness stopped or died, or the
    provider refused before any answer."""
    return (
        conn.execute(
            f"SELECT 1 FROM runs r WHERE r.id = ? AND {models.CUT_OFF.format(r='r')}",  # noqa: S608
            (proof.run_id,),
        ).fetchone()
        is not None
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
    """Of an engine by model, as `engine/model`, and first tries only."""
    if arm_kind == "engine":
        rows = db.read().execute(
            f"SELECT r.engine, coalesce({models.SAID}, m.asked, r.model) AS model, {_SUMS}"  # noqa: S608
            " FROM rewards w JOIN proofs p ON p.id = w.proof_id JOIN runs r ON r.id = p.run_id"
            " LEFT JOIN run_models m ON m.run_id = r.id"
            " WHERE w.task_class = ? AND w.arm_kind = 'engine' AND coalesce(m.mixed, 0) = 0"
            f" AND {models.FIRST_TRY} GROUP BY 1, 2 ORDER BY 1, 2",
            (task_class,),
        )
        return tuple(_count(models.arm(r["engine"], r["model"]), r) for r in rows)
    rows = db.read().execute(
        f"SELECT arm, {_SUMS} FROM rewards w WHERE task_class = ? AND arm_kind = ?"  # noqa: S608
        " GROUP BY arm ORDER BY arm",
        (task_class, arm_kind),
    )
    return tuple(_count(r["arm"], r) for r in rows)


_SUMS = (
    "sum(w.passed) AS passed, sum(1 - w.passed) AS failed,"
    " coalesce(sum(w.cost_microusd), 0) AS known, sum(w.cost_microusd IS NULL) AS unknown,"
    " sum(w.tokens) AS tokens"
)


def _count(arm: str, r: sqlite3.Row) -> ArmCount:
    return ArmCount(arm, r["passed"], r["failed"], r["known"], r["unknown"], r["tokens"])


def choose(
    home: Home,
    task_class: str,
    candidates: Sequence[str],
    *,
    named: str | None = None,
    model: str | None = None,
) -> Choice:
    """`candidates` are the engines that can run now. `named` is what the person asked for, and
    `model` the one the task names. Each engine is judged by the model it would use now.

    The default is the setting `default_engine` if it can run, else the first candidate. Another
    engine replaces it only when both have at least 10 trials on this kind of task and its whole
    90% interval lies above the default's.
    """
    if named is None and not candidates:
        raise ValueError("no engine can run")
    known = {c.arm: c for c in counts(home.db, task_class)}
    names = [named] if named else list(candidates)
    conn = home.db.read()
    now = [models.arm(n, models.version(conn, models.known(home, n, model))) for n in names]
    arms = tuple(known.get(a) or ArmCount(a, 0, 0, 0, 0, 0) for a in now)
    engine = dict(zip(now, names, strict=True))
    if named:
        return Choice(named, f"You asked for {named}.", arms)
    chosen = home.setting("default_engine")
    default = next((a for a in arms if engine[a.arm] == chosen), arms[0])
    _, bar = interval(default)
    better = [
        a for a in arms if min(_trials(a), _trials(default)) >= MIN_TRIALS and interval(a)[0] > bar
    ]
    if better:
        best = max(better, key=lambda a: (interval(a)[0], -a.known_cost_microusd))
        return Choice(
            engine[best.arm],
            f"{best.arm} passed {_score(best)} on {task_class!r} work, "
            f"clearly better than the default, {default.arm}, with {_score(default)}.",
            arms,
        )
    rest = "; ".join(f"{a.arm} {_score(a)}" for a in arms)
    return Choice(
        engine[default.arm],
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
