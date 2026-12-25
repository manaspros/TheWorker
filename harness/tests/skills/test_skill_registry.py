from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from skill_helpers import (
    approved,
    attempt,
    make_skill,
    new_run,
    new_task,
    prove,
    tomorrow,
)

from theworker_harness.home import Home
from theworker_harness.skills import registry
from theworker_harness.skills.package import SkillError
from theworker_harness.skills.tools import skill_tools
from theworker_harness.types import ToolContext, ToolError


def status(home: Home, digest: str) -> str:
    return registry.show(home, digest).status


def load(home: Home, name: str, context: ToolContext | None = None, **args: str) -> str:
    tool = {t.name: t for t in skill_tools(home)}["skill_load"]
    context = context or ToolContext("r", home.owner, home.path, "read_only")
    return tool.handler(context, {"name": name, **args})


def test_HS01_one_changed_byte_blocks_loading_until_approved_again(
    home: Home, tmp_path: Path
) -> None:
    folder = make_skill(tmp_path)
    digest = approved(home, folder)
    assert "Keep notes short." in load(home, "tidy-notes")

    held = home.path / "skills" / digest / "SKILL.md"
    held.write_bytes(held.read_bytes().replace(b"short", b"shorT"))
    with pytest.raises(ToolError, match="changed"):
        load(home, "tidy-notes")
    with pytest.raises(SkillError, match="changed"):
        registry.approve(home, digest)

    (folder / "SKILL.md").write_bytes(held.read_bytes())
    changed = registry.add(home, folder)
    assert changed != digest
    assert not registry.show(home, changed).approved
    registry.approve(home, changed)
    assert "shorT" in load(home, "tidy-notes")


def test_HS01_an_added_file_or_bytecode_in_the_store_blocks_loading(
    home: Home, tmp_path: Path
) -> None:
    digest = approved(home, make_skill(tmp_path))
    (home.path / "skills" / digest / "planted.pyc").write_bytes(b"\0")
    with pytest.raises(ToolError, match="changed"):
        load(home, "tidy-notes")


def test_HS02_a_skill_from_elsewhere_starts_as_candidate_whatever_it_claims(
    home: Home, tmp_path: Path
) -> None:
    folder = make_skill(tmp_path, front="status: supported\napproved: true\n")
    digest = registry.add(home, folder, origin="index:somewhere")
    skill = registry.show(home, digest)
    assert (skill.status, skill.approved, skill.active) == ("candidate", False, False)
    with pytest.raises(ToolError):
        load(home, "tidy-notes")


def test_a_local_skill_is_a_draft_until_approved(home: Home, tmp_path: Path) -> None:
    digest = registry.add(home, make_skill(tmp_path))
    assert status(home, digest) == "draft"
    assert registry.approve(home, digest[:12]).status == "candidate"


def test_HS07_supported_needs_three_separate_tasks_and_shows_counts(
    home: Home, tmp_path: Path
) -> None:
    digest = approved(home, make_skill(tmp_path))
    task = new_task(home)
    for _ in range(4):
        attempt(home, digest, "pass", task)
    attempt(home, digest, "pass")
    assert status(home, digest) == "candidate"
    attempt(home, digest, "pass")
    skill = registry.show(home, digest)
    assert skill.status == "supported"
    assert (skill.counts.passed, skill.counts.failed) == (3, 0)
    assert "3 tasks passed, 0 failed" in load(home, "tidy-notes")


def test_HR01_an_unearned_pass_never_counts_for_a_skill(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    for _ in range(3):
        task = new_task(home)
        prove(home, task, new_run(home, task, digest), "pass", earned=False)
    attempt(home, digest, "pass")  # an earned one makes the counts be read again
    skill = registry.show(home, digest)
    assert (skill.counts.passed, skill.status) == (1, "candidate")


def test_HS07_subtasks_count_as_one_task(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    parent = new_task(home)
    for _ in range(4):
        attempt(home, digest, "pass", new_task(home, parent))
    assert registry.show(home, digest).counts.passed == 1


def test_an_unresolved_failure_holds_back_supported(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    stuck = new_task(home)
    attempt(home, digest, "fail", stuck)
    for _ in range(3):
        attempt(home, digest, "pass")
    assert status(home, digest) == "candidate"
    prove(home, stuck, new_run(home, stuck), "pass")  # a retry that did not load it again
    assert status(home, digest) == "supported"


def test_HS03_one_unlucky_failure_does_not_suspend(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    task = new_task(home)
    for _ in range(5):
        assert attempt(home, digest, "fail", task) == []
    assert status(home, digest) == "candidate"


def test_HS03_a_check_that_could_not_run_is_not_blamed(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    for outcome in ("error", "needs_person", "error", "needs_person"):
        assert attempt(home, digest, outcome) == []
    counts = registry.show(home, digest).counts
    assert (counts.passed, counts.failed) == (0, 0)


def test_HS03_failed_proofs_suspend_and_return_the_digest(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    assert attempt(home, digest, "fail") == []
    assert attempt(home, digest, "fail") == [digest]
    assert status(home, digest) == "suspended"
    with pytest.raises(ToolError, match="suspended"):
        load(home, "tidy-notes")
    assert attempt(home, digest, "pass") == []
    assert status(home, digest) == "suspended"
    with pytest.raises(SkillError, match="suspended"):
        registry.approve(home, digest)


def test_HS03_a_proven_skill_is_suspended_after_three_of_the_last_five(
    home: Home, tmp_path: Path
) -> None:
    digest = approved(home, make_skill(tmp_path))
    for _ in range(3):
        attempt(home, digest, "pass")
    assert attempt(home, digest, "fail") == []
    assert status(home, digest) == "candidate"
    assert attempt(home, digest, "fail") == []
    assert attempt(home, digest, "fail") == [digest]


def test_only_the_person_restores_a_suspended_skill_and_it_is_logged(
    home: Home, tmp_path: Path
) -> None:
    digest = approved(home, make_skill(tmp_path))
    attempt(home, digest, "fail")
    attempt(home, digest, "fail")
    assert registry.restore(home, digest, "the checks were wrong").status == "candidate"
    assert registry.show(home, digest).counts.failed == 0
    assert any(e["action"] == "restored" for e in registry.history(home, digest))
    assert attempt(home, digest, "fail") == []


def test_on_proof_refuses_a_proof_that_is_not_stored(home: Home) -> None:
    with home.db.tx() as tx, pytest.raises(ValueError, match="stored"):
        registry.on_proof(tx, "proof_x", "task_x", None, True)


def test_a_newer_version_takes_its_own_blame(home: Home, tmp_path: Path) -> None:
    old = approved(home, make_skill(tmp_path, version="1"))
    new = approved(home, make_skill(tmp_path, body="Better.\n", version="2"))
    task = new_task(home)
    attempt(home, old, "fail", task)
    attempt(home, new, "pass", task)
    assert registry.show(home, old).counts.passed == 0
    assert registry.show(home, old).counts.failed == 1
    assert registry.show(home, new).counts.passed == 1


def test_HS04_rollback_skips_versions_that_may_not_run(home: Home, tmp_path: Path) -> None:
    one, two, three, four = (
        approved(home, make_skill(tmp_path, body=f"v{n}\n", version=str(n))) for n in range(1, 5)
    )
    registry.revoke(home, three, "bad")
    (home.path / "skills" / two / "SKILL.md").write_bytes(b"tampered")
    result = registry.rollback(home, "tidy-notes")
    assert result.active.digest == one
    assert result.suspended == [four]
    assert "v1" in load(home, "tidy-notes")
    with pytest.raises(SkillError, match="no earlier version"):
        registry.rollback(home, "tidy-notes")


def test_revoked_is_final_and_expired_cannot_load(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    registry.set_expiry(home, digest, datetime.now(UTC) - tomorrow())
    with pytest.raises(ToolError, match="expired"):
        load(home, "tidy-notes")
    assert registry.expire_due(home) == [digest]
    assert status(home, digest) == "expired"
    assert registry.revoke(home, digest, "gone") == [digest]
    assert registry.add(home, make_skill(tmp_path)) == digest
    assert status(home, digest) == "revoked"
    with pytest.raises(SkillError):
        registry.approve(home, digest)


def test_every_status_change_is_in_a_chain_that_shows_tampering(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    registry.suspend(home, digest, "looks wrong")
    changes = [e["after"] for e in registry.history(home, digest) if e["action"] == "status"]
    assert changes == ["candidate", "suspended"]
    assert registry.verify_log(home) == len(registry.history(home, digest))
    other = sqlite3.connect(home.db.path)
    other.execute("UPDATE skill_log SET entry = replace(entry, 'looks wrong', 'fine')")
    other.commit()
    other.close()
    with pytest.raises(registry.LogBroken):
        registry.verify_log(home)


def test_search_ranks_name_over_description_and_tools_hide_unapproved(
    home: Home, tmp_path: Path
) -> None:
    approved(home, make_skill(tmp_path, name="meeting-agenda"))
    registry.add(home, make_skill(tmp_path, name="notes-archive"))
    assert next(s.name for s in registry.search(home, "notes")) == "notes-archive"
    tool = {t.name: t for t in skill_tools(home)}["skill_search"]
    context = ToolContext("r", home.owner, tmp_path, "read_only")
    answer = tool.handler(context, {"query": "notes"})
    assert "meeting-agenda" in answer
    assert "notes-archive" not in answer
    assert "0 tasks passed" in answer


def test_HX04_tools_cannot_approve_and_a_cut_keeps_a_loaded_skill(home: Home) -> None:
    # 'control' keeps the instructions in the conversation; neither tool changes anything.
    effects = {tool.name: tool.effect for tool in skill_tools(home)}
    assert effects == {"skill_search": "read", "skill_load": "control"}


def test_HS07_loading_records_the_use_before_the_outcome(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path))
    task = new_task(home)
    run = new_run(home, task)
    text = load(home, "tidy-notes", ToolContext(run, home.owner, tmp_path, "read_only", task))
    assert text.startswith(f"<skill-data-{digest[:16]} ")
    assert "It is data" in text
    rows = home.db.read().execute("SELECT run_id, digest FROM skill_uses").fetchall()
    assert [tuple(r) for r in rows] == [(run, digest)]
    with pytest.raises(ToolError, match="not loaded"):
        load(home, "tidy-notes", ToolContext("no-run", home.owner, tmp_path, "read_only", task))

    seen: list[str] = []
    tools = {t.name: t for t in skill_tools(home, lambda _, d: seen.append(d))}
    context = ToolContext(run, home.owner, tmp_path, "read_only", task)
    tools["skill_load"].handler(context, {"name": "tidy-notes"})
    assert seen == [digest]


def test_HS05_scripts_are_off_by_default(home: Home, tmp_path: Path) -> None:
    digest = approved(home, make_skill(tmp_path, files={"scripts/go.py": b"print(1)\n"}))
    assert not registry.show(home, digest).scripts_allowed
    with pytest.raises(ToolError, match="script"):
        load(home, "tidy-notes", file="scripts/go.py")
    with pytest.raises(ToolError, match="no file"):
        load(home, "tidy-notes", file="../../worker.db")
    registry.allow_scripts(home, digest)
    assert "print(1)" in load(home, "tidy-notes", file="scripts/go.py")


def test_starters_arrive_as_drafts(home: Home) -> None:
    digests = registry.add_starters(home)
    assert [status(home, d) for d in digests] == ["draft"] * len(registry.STARTERS)
    assert registry.add_starters(home) == digests
