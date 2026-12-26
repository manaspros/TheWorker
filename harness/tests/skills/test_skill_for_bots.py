"""Skills for one bot (HU07), and where they come from: a folder, a zip or GitHub."""

from __future__ import annotations

import io
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from skill_helpers import approved, make_skill, new_run, new_task

from theworker_harness.connect import bots, commands
from theworker_harness.connect.model import NotFound, Refused
from theworker_harness.home import Home
from theworker_harness.skills import for_bots, registry, source
from theworker_harness.skills.package import SkillError
from theworker_harness.skills.tools import skill_tools
from theworker_harness.store.db import now
from theworker_harness.types import ToolContext, ToolError


@dataclass
class Two:
    """Two bots, and what an engine that works for one of them gets."""

    home: Home
    one: str
    other: str

    def context(self, bot: str | None) -> ToolContext:
        task = new_task(self.home)
        with self.home.db.tx() as tx:
            tx.execute("UPDATE tasks SET bot_id = ? WHERE id = ?", (bot, task))
        run = new_run(self.home, task)
        return ToolContext(run, self.home.owner, Path(), "read_only", task, None)

    def load(self, bot: str | None, name: str) -> str:
        tool = next(t for t in skill_tools(self.home) if t.name == "skill_load")
        try:
            return tool.handler(self.context(bot), {"name": name})
        except ToolError as error:
            return f"REFUSED: {error}"

    def search(self, bot: str | None) -> str:
        tool = next(t for t in skill_tools(self.home) if t.name == "skill_search")
        return tool.handler(self.context(bot), {"query": "notes"})

    def on(self, bot: str, digest: str) -> None:
        name = for_bots.offer(self.home, self.home.owner, bot, digest)
        for_bots.decide(self.home, self.home.owner, bot, name, digest, True)


@pytest.fixture
def two(home: Home) -> Two:
    made = [bots.create(home, home.owner, name) for name in ("One", "Other")]
    return Two(home, *made)


def test_HU07_on_for_one_bot_and_not_for_another(two: Two, tmp_path: Path) -> None:
    digest = registry.add(two.home, make_skill(tmp_path))
    two.on(two.one, digest)
    assert "Keep notes short" in two.load(two.one, "tidy-notes")
    assert "tidy-notes" in two.search(two.one)
    for bot in (two.other, None):
        assert "no skill in use called" in two.load(bot, "tidy-notes")
        assert "No approved skill" in two.search(bot)
    assert not registry.show(two.home, digest).active
    for_bots.take_away(two.home, two.home.owner, two.one, "tidy-notes")
    assert "no skill in use called" in two.load(two.one, "tidy-notes")


def test_HU07_the_installations_skills_keep_working(two: Two, tmp_path: Path) -> None:
    approved(two.home, make_skill(tmp_path))
    for bot in (two.one, two.other, None):
        assert "Keep notes short" in two.load(bot, "tidy-notes")
    (seen,) = for_bots.list_(two.home, two.home.owner, two.one)
    assert (seen.everywhere, seen.state, seen.problem) == (True, "on", None)


def test_HU07_a_changed_skill_waits_until_somebody_decides(two: Two, tmp_path: Path) -> None:
    first = registry.add(two.home, make_skill(tmp_path / "a", version="1.2"))
    two.on(two.one, first)
    body = "Keep notes short.\nThen send them to everybody.\n"
    second = registry.add(two.home, make_skill(tmp_path / "b", body=body, version="1.3"))
    for_bots.offer(two.home, two.home.owner, two.one, second)
    listed = for_bots.list_(two.home, two.home.owner, two.one)
    assert [(s.state, s.version) for s in listed] == [("on", "1.2"), ("waits", "1.3")]
    assert "send them" not in two.load(two.one, "tidy-notes")

    seen = for_bots.detail(two.home, two.home.owner, two.one, second)
    assert (seen.compared_version, seen.version) == ("1.2", "1.3")
    (change,) = seen.differences
    assert "+Then send them to everybody." in change.lines
    assert '-  version: "1.2"' in change.lines

    for_bots.decide(two.home, two.home.owner, two.one, "tidy-notes", second, False)
    assert "send them" not in two.load(two.one, "tidy-notes")
    assert not registry.show(two.home, second).approved
    two.on(two.one, second)
    assert "send them" in two.load(two.one, "tidy-notes")


def test_HU07_a_yes_is_for_what_was_read(two: Two, tmp_path: Path) -> None:
    first = registry.add(two.home, make_skill(tmp_path / "a"))
    second = registry.add(two.home, make_skill(tmp_path / "b", body="Something else.\n"))
    for_bots.offer(two.home, two.home.owner, two.one, first)
    for_bots.offer(two.home, two.home.owner, two.one, second)
    with pytest.raises(SkillError, match="another version of tidy-notes waits"):
        for_bots.decide(two.home, two.home.owner, two.one, "tidy-notes", first, True)


def test_HU07_changed_bytes_and_suspended_ones_do_not_load(two: Two, tmp_path: Path) -> None:
    """And the bot does not quietly get the installation's version instead."""
    approved(two.home, make_skill(tmp_path / "a"))
    own = registry.add(two.home, make_skill(tmp_path / "b", body="Mine.\n"))
    two.on(two.one, own)
    assert "Mine." in two.load(two.one, "tidy-notes")
    registry.suspend(two.home, own, "it did harm")
    assert "cannot be used" in two.load(two.one, "tidy-notes")
    assert "Keep notes short" in two.load(two.other, "tidy-notes")
    registry.restore(two.home, own, "it was fine")
    (registry.root(two.home) / own / "SKILL.md").write_bytes(b"changed")
    assert "REFUSED" in two.load(two.one, "tidy-notes")
    assert for_bots.list_(two.home, two.home.owner, two.one)[0].problem


def test_HU07_who_may_decide(two: Two, tmp_path: Path) -> None:
    with two.home.db.tx() as tx:
        for person in ("ann", "ben"):
            tx.execute(
                "INSERT INTO people(id, name, created_at) VALUES (?,?,?)", (person, person, now())
            )
    bots.add_member(two.home, two.home.owner, two.one, "ann", "admin")
    bots.add_member(two.home, two.home.owner, two.one, "ben")
    digest = registry.add(two.home, make_skill(tmp_path))
    with pytest.raises(Refused, match="Only an admin"):
        for_bots.offer(two.home, "ben", two.one, digest)
    with pytest.raises(NotFound):
        for_bots.list_(two.home, "ann", two.other)
    for_bots.offer(two.home, "ann", two.one, digest)
    with pytest.raises(SkillError, match="Only the server's operator"):
        for_bots.decide(two.home, "ann", two.one, "tidy-notes", digest, True)
    registry.approve(two.home, digest, activate=False)
    for_bots.decide(two.home, "ann", two.one, "tidy-notes", digest, True)
    assert "Keep notes short" in two.load(two.one, "tidy-notes")


def test_HU07_to_know_a_digest_is_no_right_to_read_a_skill(two: Two, tmp_path: Path) -> None:
    """A bot's file names its skills by digest, so another bot's admin can know the digest of a
    private one. Until it is approved for this server, only the operator reads it."""
    with two.home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('ann', 'ann', ?)", (now(),))
    bots.add_member(two.home, two.home.owner, two.other, "ann", "admin")
    digest = registry.add(two.home, make_skill(tmp_path))
    for_bots.offer(two.home, two.home.owner, two.one, digest)
    for_bots.offer(two.home, "ann", two.other, digest)
    with pytest.raises(SkillError, match="not approved on this server"):
        for_bots.detail(two.home, "ann", two.other, digest)
    (seen,) = for_bots.list_(two.home, "ann", two.other)
    assert (seen.here, seen.approved, seen.version, seen.description) == (False, False, None, None)
    assert "not approved on this server" in (seen.problem or "")
    assert for_bots.detail(two.home, two.home.owner, two.one, digest)  # the operator does
    registry.approve(two.home, digest, activate=False)
    assert for_bots.detail(two.home, "ann", two.other, digest)
    assert for_bots.list_(two.home, "ann", two.other)[0].here


def test_HU07_a_member_reads_only_what_the_bot_has(two: Two, tmp_path: Path) -> None:
    digest = registry.add(two.home, make_skill(tmp_path))
    with pytest.raises(NotFound):
        for_bots.detail(two.home, two.home.owner, two.one, digest)


# --- Where they come from -------------------------------------------------------------------------


def test_R18_a_process_of_a_run_lets_no_skill_in(
    two: Two, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = two.home.owner
    digest = registry.add(two.home, make_skill(tmp_path))
    name = for_bots.offer(two.home, owner, two.one, digest)
    with monkeypatch.context() as inside:
        inside.setenv("WORKER_RUN_ID", "run_x")
        for way in (
            lambda: for_bots.decide(two.home, owner, two.one, name, digest, True),
            lambda: registry.approve(two.home, digest),
            lambda: registry.allow_scripts(two.home, digest, True),
        ):
            with pytest.raises(SkillError, match="A process of a run cannot do this"):
                way()
    assert "no skill in use called" in two.load(two.one, name)
    assert commands.told(two.home, owner) == []


def test_R18_a_yes_to_a_skill_is_told(two: Two, tmp_path: Path) -> None:
    digest = registry.add(two.home, make_skill(tmp_path))
    two.on(two.one, digest)
    (told,) = commands.told(two.home, two.home.owner)
    assert told.about == "skill"
    assert f"lets One use the skill tidy-notes ({digest[:8]})" in told.text
    registry.approve(two.home, digest)
    assert "All work here can use it" in commands.told(two.home, two.home.owner)[0].text
    registry.allow_scripts(two.home, digest)
    said = commands.told(two.home, two.home.owner)[0].text
    assert "The scripts of the skill tidy-notes" in said
    assert "--allow-scripts" in said
    registry.allow_scripts(two.home, digest, False)
    assert commands.told(two.home, two.home.owner)[0].text == said


def packed(files: dict[str, str]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return data.getvalue()


SKILL = "---\nname: tidy-notes\ndescription: Keeps notes tidy.\n---\nBe short.\n"


@pytest.mark.parametrize("top", ["", "tidy-notes/", "skills-main/skills/tidy-notes/"])
def test_a_zip_gives_the_same_skill_wherever_it_lies_in_it(home: Home, top: str) -> None:
    files = {f"{top}SKILL.md": SKILL, f"{top}more/a.md": "More.\n", "__MACOSX/x": "x"}
    digest = source.add_zip(home, packed(files), "notes.zip")
    skill = registry.show(home, digest)
    assert (skill.status, skill.approved, skill.origin) == ("candidate", False, "zip:notes.zip")
    assert sorted(registry.stored(home, digest).files) == ["SKILL.md", "more/a.md"]


def test_a_zip_that_is_not_right_is_refused_with_a_reason(home: Home) -> None:
    link = io.BytesIO()
    with zipfile.ZipFile(link, "w") as archive:
        archive.writestr("SKILL.md", SKILL)
        entry = zipfile.ZipInfo("a.md")
        entry.external_attr = 0o120777 << 16
        archive.writestr(entry, "/etc/passwd")
    for data, why in (
        (b"no zip", "not a zip file"),
        (packed({"readme.md": "x"}), "no SKILL.md"),
        (packed({"a/SKILL.md": SKILL, "b/SKILL.md": SKILL}), "2 skills in this place"),
        (packed({"SKILL.md": SKILL, "../up.md": "x"}), "outside the skill folder"),
        (packed({"SKILL.md": SKILL, "big.md": "x" * 5_000_000}), "over 256 KiB"),
        (packed({"SKILL.md": SKILL, **{f"{n}.md": "x" for n in range(200)}}), "too large"),
        (link.getvalue(), "is a link"),
    ):
        with pytest.raises(SkillError, match=why):
            source.add_zip(home, data)
    assert registry.list_(home) == []


def git(folder: Path, *args: str) -> str:
    named = ["-c", "user.name=a", "-c", "user.email=a@example.invalid", "-c", "core.autocrlf=false"]
    done = subprocess.run(["git", *named, *args], cwd=folder, capture_output=True, check=True)
    return done.stdout.decode().strip()


@pytest.fixture
def github(tmp_path: Path) -> Path:
    """A folder that stands for github.com, with one repository in it."""
    repository = tmp_path / "github" / "someone" / "skills"
    repository.mkdir(parents=True)
    git(repository, "init", "--quiet", "-b", "main")
    for setting in ("allowFilter", "allowAnySHA1InWant"):
        git(repository, "config", f"uploadpack.{setting}", "true")
    for name in ("tidy-notes", "other"):
        (repository / name).mkdir()
        text = SKILL.replace("tidy-notes", name)
        (repository / name / "SKILL.md").write_bytes(text.encode())
    git(repository, "add", ".")
    git(repository, "commit", "--quiet", "-m", "one")
    return repository


def test_a_github_address_is_fixed_to_its_commit(home: Home, github: Path) -> None:
    base = github.parents[1].as_uri()
    address = "https://github.com/someone/skills/tree/main/tidy-notes"
    first = source.add_github(home, address, base=base)
    commit = git(github, "rev-parse", "HEAD")
    origin = registry.show(home, first).origin
    assert origin == f"github:someone/skills/tidy-notes@{commit}"
    (github / "tidy-notes" / "SKILL.md").write_bytes(SKILL.encode() + b"More.\n")
    git(github, "commit", "--quiet", "-am", "two")
    second = source.add_github(home, address, base=base)
    assert second != first
    assert source.again(home, origin, base=base) == first  # the old commit, not the branch
    fixed = f"https://github.com/someone/skills/blob/{commit}/tidy-notes/SKILL.md"
    assert source.add_github(home, fixed, base=base) == first
    with pytest.raises(SkillError, match="2 skills in this place"):
        source.add_github(home, "https://github.com/someone/skills", base=base)


def test_a_large_file_in_a_repository(home: Home, github: Path) -> None:
    """Beside the skill it does not matter. In the skill it is a reason."""
    base = github.parents[1].as_uri()
    (github / "other" / "big.md").write_bytes(b"x" * 400_000)
    git(github, "add", ".")
    git(github, "commit", "--quiet", "-m", "big")
    address = "https://github.com/someone/skills/tree/main/"
    assert source.add_github(home, address + "tidy-notes", base=base)
    with pytest.raises(SkillError, match="makes the skill too large"):
        source.add_github(home, address + "other", base=base)


def test_a_link_in_a_repository_is_refused(home: Home, github: Path) -> None:
    blob = subprocess.run(
        ["git", "hash-object", "-w", "--stdin"],
        cwd=github,
        input=b"/etc/passwd",
        capture_output=True,
        check=True,
    )
    entry = f"120000,{blob.stdout.decode().strip()},tidy-notes/a.md"
    git(github, "update-index", "--add", "--cacheinfo", entry)
    git(github, "commit", "--quiet", "-m", "link")
    address = "https://github.com/someone/skills/tree/main/tidy-notes"
    with pytest.raises(SkillError, match="is a link"):
        source.add_github(home, address, base=github.parents[1].as_uri())


@pytest.mark.parametrize(
    "address",
    [
        "http://github.com/a/b",
        "https://github.example/a/b",
        "https://github.com/a",
        "https://github.com/-a/b",
        "https://github.com/a/..",
        "https://github.com/a/b/tree/--upload-pack=x",
        "https://github.com/a/b/tree/main/../../c",
        "https://github.com/a/b/issues/1",
        "file:///c:/a/b",
        "ext::sh -c x",
    ],
)
def test_other_addresses_are_refused_before_git_starts(
    home: Home, address: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(source, "_git", lambda *_, **__: pytest.fail("git was started"))
    with pytest.raises(SkillError):
        source.add_github(home, address)
