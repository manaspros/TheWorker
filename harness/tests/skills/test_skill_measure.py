"""Does a skill help? (docs/SKILLS.md)"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any

import pytest
from measure_kit import Tools, engines, photo, proven, python, skill, told, writes_when

from theworker_harness.core import forget, tasks, usage
from theworker_harness.home import Home
from theworker_harness.skills import copies as scratch_copies
from theworker_harness.skills import measure, registry, verdict
from theworker_harness.skills.package import SkillError
from theworker_harness.store.locks import held
from theworker_harness.types import Contract, FileCheck, PersonCheck


def copies(home: Home) -> list[Path]:
    return list(Path(tempfile.gettempdir()).glob(scratch_copies.prefix(home) + "*"))


def test_HS15_the_word_follows_the_written_rule() -> None:
    assert verdict.verdict([(True, False)] * 5) == "too few to say"
    assert verdict.verdict([(True, False)] * 6) == "helps"
    assert verdict.verdict([(False, True)] * 6) == "hurts"
    assert verdict.verdict([(True, True)] * 20) == "no difference seen"
    assert verdict.verdict([(True, False)] * 5 + [(False, True)] * 2) == "no difference seen"
    # With no effect it is wrong in fewer than 1 in 10 of 40 pairs of coin tosses.
    import random

    draw = random.Random(3)
    wrong = sum(
        verdict.verdict([(draw.random() < 0.5, draw.random() < 0.5) for _ in range(40)])
        in ("helps", "hurts")
        for _ in range(2000)
    )
    assert wrong < 200


def test_HS14_a_skill_that_is_needed_helps_and_the_folder_is_not_touched(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    subprocess.run(["git", "init", "-q", str(workspace)], check=True)
    (workspace / "keep.txt").write_bytes(b"one\r\ntwo\n")
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engine = Tools(writes_when(told))
    engines(monkeypatch, engine)
    before = photo(workspace)

    made = measure.plan(home, "tidy-notes", [task], times=6)
    assert (made.runs, made.models, made.tasks[0].start) == (12, ("fake",), "picture")
    assert made.limit >= made.estimate > 0
    assert engine.requests == [], "a plan uses no model"
    measure.start(home, made)

    found = measure.result(home, digest)
    assert found is not None
    (model,) = found.models
    assert (found.state, found.done, model.pairs, model.word) == ("done", 12, 6, "helps")
    assert (model.with_skill.proven, model.without.proven) == (6, 0)
    assert model.with_skill.tokens == model.without.tokens == 110
    assert photo(workspace) == before
    assert copies(home) == []
    assert all(r.cwd != workspace for r in engine.requests)
    # The runs count as use, under their own purpose.
    rows: Any = usage.report(home, home.owner, by="purpose")["rows"]
    assert {r["name"]: r["runs"] for r in rows}[usage.MEASURING] == 12
    # They say nothing to the records of the skill, and another version starts without them.
    assert registry.show(home, digest).counts.passed == 0
    assert measure.result(home, "0" * 64) is None


def test_HS14_loss_is_shown_and_a_model_is_left_out_only_on_a_yes(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(lambda request: not told(request))))
    with pytest.raises(SkillError, match="hurts"):
        measure.leave_out(home, digest, "fake")
    measure.start(home, measure.plan(home, digest, [task], times=6))
    found = measure.result(home, digest)
    assert found is not None
    assert found.models[0].word == "hurts"
    assert registry.show(home, digest).status == "candidate", "code does not suspend it"
    assert measure.left_out(home) == []
    measure.leave_out(home, digest, "fake")
    assert measure.left_out(home) == [(digest, "fake")]
    measure.leave_out(home, digest, "fake", leave=False)
    assert measure.left_out(home) == []


def test_HS14_the_limit_stops_it(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engine = Tools(writes_when(told))
    engines(monkeypatch, engine)
    measure.start(home, measure.plan(home, digest, [task], times=6, limit=250))
    found = measure.result(home, digest)
    assert found is not None
    assert (found.state, found.done, len(engine.requests)) == ("stopped", 3, 3)
    assert "limit" in found.why
    assert copies(home) == []


def test_HS14_an_engine_that_breaks_leaves_no_copy_and_the_state_says_so(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(told), available=False))
    with pytest.raises(SkillError, match="cannot run"):
        measure.start(home, measure.plan(home, digest, [task]))
    found = measure.result(home, digest)
    assert found is not None
    assert (found.state, found.done) == ("failed", 0)
    assert copies(home) == []


def test_HS14_tasks_that_cannot_prove_anything_are_refused(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools())

    def folder(name: str) -> Path:
        (tmp_path / name).mkdir()
        return tmp_path / name

    # Its checks pass in the copy before any run.
    passing = proven(home, folder("a"), contract=Contract(checks=[python("")]))
    with pytest.raises(SkillError, match="pass already"):
        measure.plan(home, digest, [passing])
    named = folder("c")
    with pytest.raises(SkillError, match="names the folder"):
        measure.plan(home, digest, [proven(home, named, goal=f"Write {named / 'done.txt'}")])
    done = Contract(checks=[FileCheck(path="done.txt")])
    unproven = tasks.create(home, home.owner, "x", folder("d"), contract=done)
    with pytest.raises(SkillError, match="never proven"):
        measure.plan(home, digest, [unproven])
    full = proven(home, folder("e"))
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET access = 'full' WHERE id = ?", (full,))
    with pytest.raises(SkillError, match="full access"):
        measure.plan(home, digest, [full])
    asked = tasks.create(
        home, home.owner, "x", folder("f"), contract=Contract(checks=[PersonCheck()])
    )
    with pytest.raises(SkillError, match="decide alone"):
        measure.plan(home, digest, [asked])
    assert copies(home) == []


def test_HS18_a_process_of_a_run_cannot_measure_or_leave_out(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(told)))
    made = measure.plan(home, digest, [task])
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    for act in (
        lambda: measure.plan(home, digest, [task]),
        lambda: measure.start(home, made),
        lambda: measure.leave_out(home, digest, "fake"),
    ):
        with pytest.raises(SkillError, match="process of a run"):
            act()


def test_HS14_forgetting_the_task_takes_its_runs(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(told)))
    measure.start(home, measure.plan(home, digest, [task], times=1))
    assert home.db.read().execute("SELECT count(*) FROM skill_trials").fetchone()[0] == 2
    forget.forget(home, "task", task)
    assert home.db.read().execute("SELECT count(*) FROM skill_trials").fetchone()[0] == 0


def test_HS14_a_second_process_cannot_start_one_meanwhile(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(told)))
    made = measure.plan(home, "tidy-notes", [task], times=1)
    with held(home.path / "locks" / "skill-measure", 0):
        with pytest.raises(SkillError, match="running already"):
            measure.start(home, made)
        assert measure.running(home)


def test_HS14_a_skill_withdrawn_after_the_plan_is_not_measured(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engine = Tools(writes_when(told))
    engines(monkeypatch, engine)
    made = measure.plan(home, "tidy-notes", [task], times=1)
    registry.revoke(home, digest, "bad")
    with pytest.raises(SkillError, match="cannot be measured"):
        measure.start(home, made)
    assert engine.requests == []


def test_HS14_one_that_was_cut_off_is_said_to_be_stopped(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    digest = skill(home, tmp_path)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO skill_measures(id, owner, digest, state, planned, limit_tokens, made_at)"
            " VALUES ('m1',?,?,'running',4,100,'2027-01-01T00:00:00.000000Z')",
            (home.owner, digest),
        )
    found = measure.result(home, digest)
    assert found is not None
    assert (found.state, found.why) == ("stopped", "It was cut off.")
