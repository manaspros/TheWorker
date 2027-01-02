"""What a review of the registry found, one test for each point (docs/SKILLS.md)."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from measure_kit import Tools, engines, photo, proven, skill, told, writes_when
from skill_helpers import approved, make_skill

from theworker_harness.core import tasks, work
from theworker_harness.home import Home
from theworker_harness.skills import (
    index,
    measure,
    places,
    publishing,
    registry,
    sign,
    updates,
)
from theworker_harness.skills.package import SkillError


@pytest.fixture
def other(tmp_path: Path) -> Iterator[Home]:
    opened = Home.open(tmp_path / "other-home")
    yield opened
    opened.db.close()


def mark(home: Home) -> str:
    return sign.fingerprint(sign.public_text(sign.private_key(home)))


def published(home: Home, tmp_path: Path, body: str = "One.\n", **more: Any) -> tuple[str, str]:
    digest = approved(home, make_skill(tmp_path / f"src{len(body)}", body=body, **more))
    where = str(tmp_path / "index")
    publishing.publish(home, digest, where, "asha")
    return digest, where


def index_of(where: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((Path(where) / "index.json").read_text("utf-8"))
    return found


def planted(home: Home, table: str, **given: object) -> None:
    """One row, without the rows that it points to: only what is read from it matters here."""
    conn = home.db.read()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("PRAGMA ignore_check_constraints = ON")
    values = {
        c["name"]: "x" if c["type"] == "TEXT" else 0
        for c in conn.execute(f"PRAGMA table_info({table})")
        if c["notnull"]
    } | given
    names, marks = ",".join(values), ",".join("?" * len(values))
    conn.execute(f"INSERT INTO {table}({names}) VALUES ({marks})", list(values.values()))
    conn.execute("PRAGMA ignore_check_constraints = OFF")
    conn.execute("PRAGMA foreign_keys = ON")


# 1 --------------------------------------------------------------------------------------------


def test_HS18_a_run_pins_no_publisher_key(
    home: Home, other: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, where = published(home, tmp_path)
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    for act in (
        lambda: index.browse(other, where, trust_key=mark(home)),
        lambda: index.fetch(other, where, "tidy-notes", trust_key=mark(home)),
    ):
        with pytest.raises(SkillError, match="process of a run"):
            act()
    assert other.setting("skills.publisher.asha") is None
    assert not list(other.db.read().execute("SELECT 1 FROM settings WHERE key LIKE 'skills.%'"))


# 2 --------------------------------------------------------------------------------------------


def test_HS11_a_publish_meanwhile_does_not_bring_back_what_was_taken_back(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, where = published(home, tmp_path)
    second = approved(home, make_skill(tmp_path / "two", body="Two, longer.\n"))
    real = index._write
    taking: list[threading.Thread] = []

    def slow(path: Path, data: bytes) -> None:
        real(path, data)
        if path.name == "manifest.json" and not taking:
            # Another process takes the first version back while this one publishes.
            def take() -> None:
                publishing.unpublish(home, first, where, "Wrong.", "asha")
                home.db.close()

            taking.append(threading.Thread(target=take))
            taking[0].start()
            taking[0].join(2)

    monkeypatch.setattr(index, "_write", slow)
    publishing.publish(home, second, where, "asha")
    taking[0].join(60)
    found = index_of(where)
    assert [r["digest"] for r in found["revoked"]] == [first]
    assert [e["digest"] for e in found["packages"]] == [second]


def test_HS11_a_git_place_that_moved_is_started_over(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bare = tmp_path / "bare"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    first = approved(home, make_skill(tmp_path / "one"))
    publishing.publish(home, first, str(bare), "asha")
    second = approved(home, make_skill(tmp_path / "two", body="Two, longer.\n"))
    real = index._commit
    done: list[int] = []

    def meanwhile(folder: Path, message: str) -> None:
        if not done:
            done.append(1)
            publishing.unpublish(home, first, str(bare), "Wrong.", "asha")
        real(folder, message)

    monkeypatch.setattr(index, "_commit", meanwhile)
    publishing.publish(home, second, str(bare), "asha")
    listed = index.browse(home, str(bare))
    assert [e.digest for e in listed.packages] == [second]
    raw = subprocess.run(
        ["git", "-C", str(bare), "show", "HEAD:index.json"], capture_output=True, check=True
    )
    assert [r["digest"] for r in json.loads(raw.stdout)["revoked"]] == [first]


# 3 --------------------------------------------------------------------------------------------


def notices(home: Home) -> list[str]:
    rows = home.db.read().execute("SELECT data FROM events WHERE type = 'notice'")
    return [json.loads(r["data"])["text"] for r in rows]


def test_HS13_the_daily_look_tells_of_withdrawals_and_wakes_the_open_tasks(
    home: Home, other: Home, tmp_path: Path, workspace: Path
) -> None:
    digest, where = published(home, tmp_path)
    places.add(other, where, trust=mark(home))
    places.install(other, "asha", "tidy-notes")
    registry.approve(other, digest)
    task = tasks.create(other, other.owner, "Use the notes", workspace)
    planted(other, "skill_uses", run_id="r", task_id=task, digest=digest)
    publishing.unpublish(home, digest, where, "It was wrong.", "asha")
    updates.tell_of_new(other)
    assert any("withdrawn" in n and "tidy-notes" in n for n in notices(other))
    told_to = other.db.read().execute(
        "SELECT data FROM events WHERE task_id = ? AND data LIKE '%It was wrong%'", (task,)
    )
    assert told_to.fetchone(), "the open task is woken, as by `worker skills revoke`"


def test_HS13_a_place_that_cannot_be_reached_is_said_once(
    home: Home, other: Home, tmp_path: Path
) -> None:
    _, where = published(home, tmp_path)
    places.add(other, where, trust=mark(home))
    os.replace(Path(where) / "index.json", Path(where) / "away")
    updates.tell_of_new(other)
    updates.tell_of_new(other)
    assert sum("could not be reached" in n for n in notices(other)) == 1
    os.replace(Path(where) / "away", Path(where) / "index.json")
    updates.tell_of_new(other)
    os.replace(Path(where) / "index.json", Path(where) / "away")
    updates.tell_of_new(other)
    assert sum("could not be reached" in n for n in notices(other)) == 2


# 4 --------------------------------------------------------------------------------------------


def test_HS10_private_things_are_found(home: Home, tmp_path: Path) -> None:
    spaced = tmp_path / "My Own Files" / "plan.txt"
    spaced.parent.mkdir()
    spaced.write_text("x", "utf-8")
    user = Path.home().name
    found = publishing.leaks(
        [
            (".env", "A=1\n"),
            ("a/.env", "A=1\n"),
            (f"references/{user}-notes.md", "x\n"),
            ("b.md", f"one\nopen {spaced}\n"),
            ("c.md", r"see \\fileserver\payroll\2026" + "\n"),
            ("d.md", "postgres://admin:hunter2@db.internal/x\n"),
        ]
    )
    assert {x.file for x in found} == {
        ".env",
        "a/.env",
        f"references/{user}-notes.md",
        "b.md",
        "c.md",
        "d.md",
    }
    assert publishing.leaks([("ok.md", "Use \\\\d+ and https://example.com/a@b\n")]) == []


# 5 --------------------------------------------------------------------------------------------


def test_HS09_two_places_of_one_name_are_told_apart_by_their_own_id(
    home: Home, tmp_path: Path
) -> None:
    one = places.add(home, str(tmp_path / "one"), own="asha")
    two = places.add(home, str(tmp_path / "two"), own="asha")
    assert places.ident(one) != places.ident(two)
    assert places.find(home, places.ident(two)) == two
    with pytest.raises(SkillError, match="two places"):
        places.find(home, "asha")


# 6 --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("where", [".claude/skills/tidy-notes", "sub/.agents/skills/renamed"])
def test_HS14_runs_without_the_skill_do_not_find_it_in_the_folder(
    home: Home,
    workspace: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    where: str,
) -> None:
    held_there = workspace / where
    held_there.mkdir(parents=True)
    old = "---\nname: tidy-notes\ndescription: Old.\n---\nOld.\n"
    (held_there / "SKILL.md").write_text(old, "utf-8")
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    seen: list[tuple[bool, str | None]] = []

    def act(request: Any) -> str:
        there = request.cwd / where / "SKILL.md"
        seen.append((told(request), there.read_text("utf-8") if there.exists() else None))
        return writes_when(told)(request)

    engines(monkeypatch, Tools(act))
    before = photo(workspace)
    measure.start(home, measure.plan(home, digest, [task], times=2))
    measured = registry.stored(home, digest).text
    for with_skill, text in seen:
        assert (text is not None) == with_skill
        assert text is None or text.replace("\r\n", "\n") == measured.replace("\r\n", "\n")
    assert len(seen) == 4
    assert photo(workspace) == before


# 7 --------------------------------------------------------------------------------------------


def test_HS14_a_run_that_the_token_limit_cut_counts_for_nothing(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(lambda _: False)))  # each run uses 110 tokens
    measure.start(home, measure.plan(home, digest, [task], times=2, limit=50))
    found = measure.result(home, digest)
    assert found is not None
    passed = home.db.read().execute("SELECT passed FROM skill_trials").fetchall()
    assert [r["passed"] for r in passed] == [None]
    assert "limit" in found.why


# 8 --------------------------------------------------------------------------------------------


def test_HS12_without_versions_the_order_of_the_place_decides(
    home: Home, other: Home, tmp_path: Path
) -> None:
    made: list[str] = []
    where = str(tmp_path / "index")
    for body in ("One.\n", "Two, longer.\n", "Three, longer still.\n"):
        folder = make_skill(tmp_path / f"v{len(made)}", body=body, version=None)
        digest = approved(home, folder)
        publishing.publish(home, digest, where, "asha")
        made.append(digest)
    places.add(other, where, trust=mark(home))
    registry.approve(other, places.install(other, "asha", "tidy-notes"))  # the third, local "1"
    assert updates.look(other).updates == ()
    publishing.publish(home, made[0], where, "asha")  # an older one, offered again
    assert updates.look(other).updates == ()
    newer = approved(home, make_skill(tmp_path / "v9", body="Four.\n", version=None))
    publishing.publish(home, newer, where, "asha")
    assert [u.digest for u in updates.look(other).updates] == [newer]


# 9 --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "config",
    ["[undo] # mine\nenabled = true\n", "undo.enabled = true\n", "undo = {enabled = true}\n"],
)
def test_HS14_any_way_of_writing_the_undo_settings_can_be_measured(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: str
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    home.config_file.write_text(config, "utf-8")
    read: list[dict[str, Any]] = []

    def act(request: Any) -> str:
        copied = (request.cwd.parent / "home" / "config.toml").read_text("utf-8")
        read.append(tomllib.loads(copied))  # an engine reads it: it must still be TOML
        return writes_when(told)(request)

    engines(monkeypatch, Tools(act))
    measure.start(home, measure.plan(home, digest, [task], times=1))
    found = measure.result(home, digest)
    assert found is not None
    assert (found.state, found.done, len(read)) == ("done", 2, 2)


# 10 -------------------------------------------------------------------------------------------


def test_HS14_the_sweep_takes_copies_left_behind_and_none_in_use(home: Home) -> None:
    from theworker_harness.skills import copies

    left = Path(tempfile.mkdtemp(prefix=copies.prefix(home)))
    (left / "home").mkdir()
    old = time.time() - 3600
    os.utime(left, (old, old))
    with copies.scratch(home) as in_use:
        os.utime(in_use, (old, old))
        copies.sweep(home)
        assert in_use.is_dir()
        assert not left.exists()
    assert not in_use.exists()


def test_HS14_the_sweep_of_due_work_takes_them(home: Home) -> None:
    import asyncio

    from theworker_harness.core import tick
    from theworker_harness.skills import copies

    left = Path(tempfile.mkdtemp(prefix=copies.prefix(home)))
    old = time.time() - 3600
    os.utime(left, (old, old))
    asyncio.run(tick.sweep(home))
    assert not left.exists()


# 11 -------------------------------------------------------------------------------------------


def test_HS14_no_path_is_kept_with_a_measurement(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(told)))
    made = measure.plan(home, digest, [task], times=1)

    def broken(*args: object) -> None:
        raise SkillError(f"git could not ls-tree in {workspace}.")

    monkeypatch.setattr(measure, "_copy", broken)
    with pytest.raises(SkillError):
        measure.start(home, made)
    why = home.db.read().execute("SELECT why FROM skill_measures").fetchone()["why"]
    assert why
    assert str(workspace) not in why
    assert workspace.name not in why


# 15 -------------------------------------------------------------------------------------------


def test_HS09_a_token_in_an_address_is_not_shown() -> None:
    shown = places.shown_address("https://me:tok3n-abc@example.com/i.git?token=tok3n-abc")
    assert "tok3n" not in shown
    assert "example.com" in shown
    assert places.shown_address("C:/a/b") == "C:/a/b"


# 16 -------------------------------------------------------------------------------------------


def test_HS14_the_runs_are_in_mixed_order(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(told)))
    measure.start(home, measure.plan(home, digest, [task], times=12))
    rows = home.db.read().execute("SELECT with_skill FROM skill_trials ORDER BY number")
    assert [r[0] for r in rows] != [1, 0] * 12


def test_HS14_paused_work_starts_no_measurement(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engine = Tools(writes_when(told))
    engines(monkeypatch, engine)
    made = measure.plan(home, digest, [task], times=1)
    work.pause(home, home.owner)
    with pytest.raises(SkillError, match="paused"):
        measure.start(home, made)
    assert engine.requests == []


def test_HS14_a_task_that_used_a_connection_is_not_measured(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    planted(home, "calls", task_id=task, status="done")
    with pytest.raises(SkillError, match="connections"):
        measure.plan(home, digest, [task])


# 17 -------------------------------------------------------------------------------------------


def test_HS15_all_measurements_of_the_same_bytes_are_added_up(
    home: Home, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = proven(home, workspace)
    digest = skill(home, tmp_path)
    engines(monkeypatch, Tools(writes_when(told)))
    for _ in range(2):
        measure.start(home, measure.plan(home, digest, [task], times=3))
    found = measure.result(home, digest)
    assert found is not None
    (model,) = found.models
    assert (model.pairs, model.word) == (6, "helps")
    assert [(m.done, m.planned) for m in found.all] == [(6, 6), (6, 6)]


# second review -------------------------------------------------------------------------------


def test_HS10_a_path_is_found_whatever_follows_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The temporary folder can be inside the user folder, which another check would find.
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "someone-else"))
    folder = tmp_path / "secret client" / "repo"
    folder.mkdir(parents=True)
    for after in (" " + "a b " * 60, "!", "=1", "里面有代码", "", ". Then go on."):
        text = f"Run it in {folder}{after}"
        assert publishing.leaks([("SKILL.md", text)]), after
