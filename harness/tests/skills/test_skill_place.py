from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from skill_helpers import approved, make_skill

from theworker_harness.home import Home
from theworker_harness.skills import place, registry
from theworker_harness.skills.package import SkillError


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "project"
    path.mkdir()
    return path


@pytest.mark.parametrize(("target", "folder"), [("claude", ".claude"), ("codex", ".agents")])
def test_HS06_place_and_remove_cleanly(
    home: Home, tmp_path: Path, project: Path, target: place.Target, folder: str
) -> None:
    approved(home, make_skill(tmp_path, files={"references/a.md": b"a\n"}))
    placed = place.place(home, "tidy-notes", target, project=project)
    assert placed.path == project.resolve() / folder / "skills" / "tidy-notes"
    assert (placed.path / "SKILL.md").read_bytes() == (
        tmp_path / "tidy-notes" / "SKILL.md"
    ).read_bytes()
    result = place.remove(home, "tidy-notes", target, project=project)
    assert len(result.removed) == 2
    assert result.kept == []
    assert list(project.iterdir()) == []
    assert place.placed(home) == {}


def test_HS06_the_user_folder_is_used_only_when_named(home: Home, tmp_path: Path) -> None:
    approved(home, make_skill(tmp_path))
    person = tmp_path / "person"
    person.mkdir()
    with pytest.raises(SkillError):
        place.place(home, "tidy-notes", "claude")
    placed = place.place(home, "tidy-notes", "claude", user_folder=person)
    assert placed.path.is_relative_to(person.resolve())


def test_HS06_what_the_person_changed_or_made_stays(
    home: Home, tmp_path: Path, project: Path
) -> None:
    (project / ".claude").mkdir()
    approved(home, make_skill(tmp_path, files={"references/a.md": b"a\n"}))
    placed = place.place(home, "tidy-notes", "claude", project=project)
    (placed.path / "SKILL.md").write_text("mine now", "utf-8")
    (placed.path / "references" / "own.md").write_text("own", "utf-8")
    with pytest.raises(SkillError, match="your own changes"):
        place.place(home, "tidy-notes", "claude", project=project)
    result = place.remove(home, "tidy-notes", "claude", project=project)
    assert sorted(p.name for p in result.kept) == ["SKILL.md", "own.md"]
    assert (placed.path / "SKILL.md").read_text("utf-8") == "mine now"
    assert not (placed.path / "references" / "a.md").exists()
    assert (project / ".claude").is_dir()


def test_HS06_a_folder_worker_did_not_place_is_not_overwritten(
    home: Home, tmp_path: Path, project: Path
) -> None:
    theirs = project / ".claude" / "skills" / "tidy-notes"
    theirs.mkdir(parents=True)
    (theirs / "SKILL.md").write_text("theirs", "utf-8")
    approved(home, make_skill(tmp_path))
    with pytest.raises(SkillError, match="already exists"):
        place.place(home, "tidy-notes", "claude", project=project)
    with pytest.raises(SkillError, match="did not place"):
        place.remove(home, "tidy-notes", "claude", project=project)
    assert (theirs / "SKILL.md").read_text("utf-8") == "theirs"


def test_HS06_a_linked_folder_in_a_project_is_not_written_through(
    home: Home, tmp_path: Path, project: Path
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(elsewhere), str(project / ".claude"))
    else:
        os.symlink(elsewhere, project / ".claude", target_is_directory=True)
    approved(home, make_skill(tmp_path))
    with pytest.raises(SkillError, match="link"):
        place.place(home, "tidy-notes", "claude", project=project)
    assert list(elsewhere.iterdir()) == []


def test_HS05_placing_leaves_scripts_out_until_allowed(
    home: Home, tmp_path: Path, project: Path
) -> None:
    digest = approved(home, make_skill(tmp_path, files={"scripts/go.py": b"print(1)\n"}))
    placed = place.place(home, "tidy-notes", "claude", project=project)
    assert placed.withheld == ("scripts/go.py",)
    assert not (placed.path / "scripts").exists()
    registry.allow_scripts(home, digest)
    assert place.place(home, "tidy-notes", "claude", project=project).withheld == ()
    assert (placed.path / "scripts" / "go.py").is_file()
    registry.allow_scripts(home, digest, False)
    assert not placed.path.exists()


def test_HS05_frontmatter_that_grants_tools_is_not_placed_without_permission(
    home: Home, tmp_path: Path, project: Path
) -> None:
    approved(home, make_skill(tmp_path, front="allowed-tools: Bash(*)\n"))
    with pytest.raises(SkillError, match="allowed-tools"):
        place.place(home, "tidy-notes", "claude", project=project)
    assert list(project.iterdir()) == []


@pytest.mark.parametrize("stop", ["suspend", "revoke"])
def test_HS06_a_stopped_skill_is_taken_back(
    home: Home, tmp_path: Path, project: Path, stop: str
) -> None:
    digest = approved(home, make_skill(tmp_path))
    place.place(home, "tidy-notes", "codex", project=project)
    getattr(registry, stop)(home, digest, "no longer wanted")
    assert list(project.iterdir()) == []


def test_HS06_an_unapproved_skill_is_not_placed(home: Home, tmp_path: Path, project: Path) -> None:
    digest = registry.add(home, make_skill(tmp_path))
    with pytest.raises(SkillError, match="cannot be placed"):
        place.place(home, digest, "claude", project=project)
