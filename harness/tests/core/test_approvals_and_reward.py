from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

import pytest
from core_support import DONE, PERSON, Clock, Fake, due, make, writes

from theworker_harness.core import approvals, reward, tasks, tick
from theworker_harness.core.controls import EngineControls
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.skills import registry
from theworker_harness.toolbox import toolbox
from theworker_harness.types import (
    ArmCount,
    Contract,
    FileCheck,
    Finished,
    Limits,
    RunRequest,
    ToolContext,
    ToolError,
)

sys.path.insert(0, str(Path(__file__).parents[1] / "skills"))
from skill_helpers import approved, make_skill

pytest_plugins = ("core_fixtures",)

# --- Approvals ------------------------------------------------------------------------------------


def use(home: Home, task_id: str, action: str, payload: dict[str, object]) -> None:
    with home.db.tx() as tx:
        approvals.consume(tx, task_id, action, payload)


def test_HA01_an_approval_is_exact_and_used_once(home: Home, workspace: Path, clock: Clock) -> None:
    task_id, other = make(home, workspace), make(home, workspace)
    letter: dict[str, object] = {"to": "office", "text": "Hello"}
    asked = approvals.ask(home, task_id, "send", letter)
    assert approvals.ask(home, task_id, "send", letter) == asked
    with pytest.raises(Refused):
        use(home, task_id, "send", letter)  # asked is not approved
    approvals.decide(home, "local", asked, True)
    for task, action, payload in (
        (task_id, "send", {**letter, "text": "Hello."}),
        (task_id, "send", {**letter, "extra": None}),
        (task_id, "delete", letter),
        (other, "send", letter),
    ):
        with pytest.raises(Refused):
            use(home, task, action, payload)
    use(home, task_id, "send", {"text": "Hello", "to": "office"})  # same content, other order
    with pytest.raises(Refused):
        use(home, task_id, "send", letter)
    with pytest.raises(Refused):
        approvals.decide(home, "local", asked, True)


def test_HA01_expired_and_refused_approvals(home: Home, workspace: Path, clock: Clock) -> None:
    task_id = make(home, workspace)
    asked = approvals.ask(home, task_id, "send", {}, expires_in_s=60)
    approvals.decide(home, "local", asked, True)
    for later in (60, 3600):
        clock.move(seconds=later)
        with pytest.raises(Refused):
            use(home, task_id, "send", {})
    late = approvals.ask(home, task_id, "send", {}, expires_in_s=60)
    assert late != asked
    clock.move(seconds=60)
    with pytest.raises(Refused):
        approvals.decide(home, "local", late, True)
    no = approvals.ask(home, task_id, "send", {})
    approvals.decide(home, "local", no, False)
    with pytest.raises(Refused):
        use(home, task_id, "send", {})


def test_HA01_a_failed_action_gives_its_approval_back(home: Home, workspace: Path) -> None:
    task_id = make(home, workspace)
    approvals.decide(home, "local", approvals.ask(home, task_id, "send", {}), True)

    def fails_half_way() -> None:
        with home.db.tx() as tx:
            approvals.consume(tx, task_id, "send", {})
            raise ConnectionError

    with pytest.raises(ConnectionError):
        fails_half_way()
    use(home, task_id, "send", {})


async def test_an_approval_asked_during_a_run_is_waited_for(
    home: Home, workspace: Path, clock: Clock
) -> None:
    def act(request: RunRequest) -> str:
        if len(engine.requests) == 1:
            approvals.ask(home, task_id, "send", {"n": 1})
        else:
            use(home, task_id, "send", {"n": 1})
            writes("done.txt")(request)
        return ""

    engine = Fake(act)
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", task_id).waiting_kind == "approval"
    (asked,) = approvals.pending(home, "local")
    approvals.decide(home, "local", asked.id, True)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", task_id).status == "done"


def test_HA02_no_engine_tool_can_approve_or_loosen(home: Home, workspace: Path) -> None:
    task_id = make(home, workspace)
    claim = tick.claim_next(home, {"fake": Fake().probe()}, "w", set())
    assert claim is not None
    assert claim.run_id is not None
    context = ToolContext(claim.run_id, "local", workspace, "workspace_write", task_id)
    asked = approvals.ask(home, task_id, "send", {})
    before = tasks.get(home, "local", task_id)
    tools = {t.name: t for t in toolbox(home, EngineControls(home))}
    words = ("approve", "decide", "confirm", "contract", "limit", "access", "allow", "consume")
    assert [n for n in tools if any(w in n for w in words)] == []
    arguments: dict[str, dict[str, object]] = {
        "propose_next": {"in_minutes": 10, "reason": "r"},
        "ask_person": {"question": "q"},
        "request_done": {},
        "add_subtask": {"goal": "part"},
        "cannot_do": {"reason": "r"},
    }
    for name in arguments:
        tools[name].handler(context, arguments[name])
    after = tasks.get(home, "local", task_id)
    assert (after.contract, after.limits, after.access, after.status) == (
        before.contract,
        before.limits,
        before.access,
        "running",
    )
    assert [a.id for a in approvals.pending(home, "local")] == [asked]
    (child,) = tasks.list_(home, "local", parent_id=task_id)
    assert (child.access, child.contract.checks[0].kind) == ("workspace_write", "person")
    # A run that lost its task may not even ask.
    tasks.cancel(home, "local", task_id)
    for name in arguments:
        with pytest.raises(ToolError):
            tools[name].handler(context, arguments[name])


async def test_HA03_full_access_waits_for_the_person(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, access="full")
    engine = Fake()
    await tick.tick(home, {"fake": engine})
    assert engine.requests == []
    task = tasks.get(home, "local", task_id)
    assert (task.status, task.waiting_kind, task.attempts) == ("waiting_on", "approval", 0)
    # Neither time nor an answer replaces the approval.
    tasks.answer(home, "local", task_id, "yes, do it")
    await tick.tick(home, {"fake": engine})
    clock.now = due(home, task_id) + timedelta(days=2)
    await tick.tick(home, {"fake": engine})
    assert engine.requests == []
    (asked,) = approvals.pending(home, "local")
    assert asked.payload["workspace"] == str(workspace.resolve())
    approvals.decide(home, "local", asked.id, False)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", task_id).waiting_kind == "person"
    clock.move(seconds=1)
    tasks.answer(home, "local", task_id, "ask me again")
    await tick.tick(home, {"fake": engine})
    (asked,) = approvals.pending(home, "local")
    approvals.decide(home, "local", asked.id, True)
    await tick.tick(home, {"fake": engine})
    assert [r.access for r in engine.requests] == ["full"]
    # One approval covers this task, and no other.
    clock.now = due(home, task_id)
    await tick.tick(home, {"fake": engine})
    assert len(engine.requests) == 2
    other = make(home, workspace, access="full")
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", other).waiting_kind == "approval"


# --- Reward ---------------------------------------------------------------------------------------


async def test_HR01_only_proofs_count(home: Home, workspace: Path, clock: Clock) -> None:
    def claims(request: RunRequest) -> str:
        tasks.request_done(home, task_id, "perfect", run_id=request.run_id)
        return "Verified, 10/10."

    task_id = make(home, workspace)
    engine = Fake(claims, cost=None)
    await tick.tick(home, {"fake": engine})
    assert reward.counts(home.db, "general") == (ArmCount("fake/fake-model", 0, 1, 0, 1, 110),)
    engine.act, engine.cost = writes("done.txt"), 7
    clock.now = due(home, task_id)
    await tick.tick(home, {"fake": engine})
    assert tasks.get(home, "local", task_id).status == "done"
    # Stored, but it was a second try, which says nothing about the model.
    assert home.db.read().execute("SELECT count(*) FROM rewards").fetchone()[0] == 2
    assert reward.counts(home.db, "general") == (ArmCount("fake/fake-model", 0, 1, 0, 1, 110),)
    (workspace / "done.txt").unlink()
    make(home, workspace)
    await tick.tick(home, {"fake": engine})
    assert reward.counts(home.db, "general") == (ArmCount("fake/fake-model", 1, 1, 7, 1, 220),)


async def test_HR01_waiting_for_the_person_counts_only_after_they_decide(
    home: Home, workspace: Path, clock: Clock
) -> None:
    task_id = make(home, workspace, contract=PERSON)
    await tick.tick(home, {"fake": Fake()})
    assert reward.counts(home.db, "general") == ()
    tasks.confirm_done(home, "local", task_id, False)
    (count,) = reward.counts(home.db, "general")
    assert (count.passed, count.failed) == (0, 1)
    other = make(home, workspace, contract=PERSON)
    await tick.tick(home, {"fake": Fake()})
    tasks.confirm_done(home, "local", other, True)
    (count,) = reward.counts(home.db, "general")
    assert (count.passed, count.failed) == (1, 1)


def fill(home: Home, workspace: Path, arm: str, passed: int, failed: int) -> None:
    """Results as real claims and finishes make them."""
    for index in range(passed + failed):
        folder = workspace / f"{arm}-{index}"
        folder.mkdir(exist_ok=True)
        make(home, folder, engine=arm, contract=PERSON)
        claim = tick.claim_next(home, {arm: Fake(name=arm).probe()}, "w", set())
        assert claim is not None
        tick.finish(home, claim, Finished("ok", ""), None)
        tasks.confirm_done(home, "local", claim.task.id, index < passed)
        if index >= passed:
            tasks.cancel(home, "local", claim.task.id)


def test_HR02_a_named_engine_always_wins(home: Home, workspace: Path) -> None:
    fill(home, workspace, "good", 12, 0)
    fill(home, workspace, "bad", 0, 12)
    assert reward.choose(home, "general", ["bad", "good"], named="bad").engine == "bad"


@pytest.mark.parametrize(
    ("good", "bad", "winner"),
    [
        ((9, 0), (0, 12), "bad"),  # too few trials
        ((12, 0), (0, 9), "bad"),  # too few of the default
        ((8, 4), (6, 6), "bad"),  # the intervals overlap
        ((12, 0), (3, 9), "good"),
    ],
)
def test_HR02_auto_keeps_the_default_until_the_evidence_is_clear(
    home: Home, workspace: Path, good: tuple[int, int], bad: tuple[int, int], winner: str
) -> None:
    fill(home, workspace, "good", *good)
    fill(home, workspace, "bad", *bad)
    choice = reward.choose(home, "general", ["bad", "good"])
    assert choice.engine == winner
    # HR03: the reason and the counts behind it.
    assert f"{bad[0]} of {sum(bad)}" in choice.reason
    assert {c.arm: (c.passed, c.failed) for c in choice.counts} == {"good": good, "bad": bad}
    assert reward.choose(home, "other work", ["bad", "good"]).engine == "bad"


def test_the_default_engine_is_a_setting(home: Home) -> None:
    home.set_setting("default_engine", "codex")
    assert reward.choose(home, "general", ["claude", "codex"]).engine == "codex"
    assert reward.choose(home, "general", ["claude"]).engine == "claude"


def test_intervals_agree_with_known_values() -> None:
    # Beta(1, 1) is flat; Beta(11, 1) has the closed form x**11.
    assert reward.interval(ArmCount("a", 0, 0, 0, 0, 0)) == pytest.approx((0.05, 0.95))
    assert reward.interval(ArmCount("a", 10, 0, 0, 0, 0)) == pytest.approx(
        (0.05 ** (1 / 11), 0.95 ** (1 / 11))
    )
    low, high = reward.interval(ArmCount("a", 5000, 5000, 0, 0, 0))
    assert low == pytest.approx(0.4918, abs=1e-3)
    assert high == pytest.approx(0.5082, abs=1e-3)


# --- Skills ---------------------------------------------------------------------------------------


def loading(home: Home, then: str | None) -> Fake:
    """An engine that loads the skill the way an engine does, then works or does not."""

    def act(request: RunRequest) -> str:
        row = (
            home.db.read()
            .execute("SELECT task_id FROM runs WHERE id = ?", (request.run_id,))
            .fetchone()
        )
        context = ToolContext(request.run_id, "local", request.cwd, "read_only", row["task_id"])
        load = next(t for t in toolbox(home, EngineControls(home)) if t.name == "skill_load")
        load.handler(context, {"name": "tidy-notes"})
        uses = home.db.read().execute(
            "SELECT count(*) FROM skill_uses WHERE run_id = ?", (request.run_id,)
        )
        assert uses.fetchone()[0] == 1  # on record before the outcome
        if then:
            writes(then)(request)
        return "done"

    return Fake(act)


async def test_HS03_failed_proofs_suspend_a_skill_and_wake_who_used_it(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    from theworker_harness.skills import place

    digest = approved(home, make_skill(tmp_path / "src"))
    placed = place.place(home, digest, "claude", project=workspace).path
    asked_person = make(home, workspace, contract=PERSON, title="bystander")
    await tick.tick(home, {"fake": loading(home, None)})
    assert tasks.get(home, "local", asked_person).waiting_kind == "person"
    letter = approvals.ask(home, asked_person, "send", {})
    unrelated = make(home, workspace, contract=PERSON)
    await tick.tick(home, {"fake": Fake()})

    failing = []
    for n in range(2):
        assert registry.show(home, digest).status == "candidate"
        failing.append(make(home, workspace, title=f"t{n}"))
        await tick.tick(home, {"fake": loading(home, None)})
    assert registry.show(home, digest).status == "suspended"
    assert not placed.exists()
    for task_id in (asked_person, *failing):
        said = [m.text for m in tasks.messages(home, "local", task_id) if m.role == "harness"]
        assert any("suspended" in text for text in said), task_id
    assert tasks.messages(home, "local", unrelated) == []
    assert letter not in [a.id for a in approvals.pending(home, "local")]
    # The bystander looked at its work again without anyone asking it to.
    assert len(tasks.runs(home, "local", asked_person)) == 2


async def test_HS03_errors_and_open_questions_do_not_blame_a_skill(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    digest = approved(home, make_skill(tmp_path / "src"))
    broken = Contract(checks=[FileCheck(path="../nowhere")])
    for contract in (broken, broken, broken, PERSON, PERSON, PERSON):
        make(home, workspace, contract=contract, access="read_only")
    await tick.tick(home, {"fake": loading(home, None)})
    assert registry.show(home, digest).status == "candidate"
    assert reward.counts(home.db, "general", "skill") == ()
    (engine,) = reward.counts(home.db, "general")
    assert (engine.passed, engine.failed) == (0, 3)


async def test_a_passing_proof_counts_for_the_skill(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    digest = approved(home, make_skill(tmp_path / "src"))
    make(home, workspace, contract=DONE, limits=Limits())
    engine = loading(home, "done.txt")
    await tick.tick(home, {"fake": engine})
    (count,) = reward.counts(home.db, "general", "skill")
    assert (count.arm, count.passed, count.failed) == (digest, 1, 0)


def test_HR02_the_interval_of_many_trials_is_quick_and_the_same() -> None:
    """It is worked out while a task is claimed, with the database locked."""
    exact = reward.interval(ArmCount("a", 700, 298, 0, 0, 0))
    close = reward.interval(ArmCount("a", 702, 298, 0, 0, 0))
    assert all(abs(x - y) < 0.002 for x, y in zip(exact, close, strict=True))
    assert reward.interval(ArmCount("a", 10**9, 0, 0, 0, 0))[0] > 0.999


async def test_HR01_only_a_run_that_ended_well_earns_a_pass(home: Home, workspace: Path) -> None:
    def breaks(request: RunRequest) -> Finished:
        (request.cwd / "done.txt").touch()
        return Finished("error", "", error="the connection was lost")

    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Fake(breaks)})
    assert tasks.get(home, "local", task_id).status == "done"  # the work is there
    assert reward.counts(home.db, "general") == ()


async def test_HR01_checks_that_passed_before_earn_nothing(home: Home, workspace: Path) -> None:
    (workspace / "done.txt").touch()
    task_id = make(home, workspace)
    await tick.tick(home, {"fake": Fake()})
    assert tasks.get(home, "local", task_id).status == "done"
    assert reward.counts(home.db, "general") == ()
    (closed,) = home.db.read().execute(
        "SELECT json_extract(data, '$.reason') AS why FROM events WHERE type = 'task.closed'"
    )
    assert "already before the first run" in closed["why"]
