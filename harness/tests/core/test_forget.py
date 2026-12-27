"""Forgetting: what goes, what stays, and that nothing outside our own folder is touched."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import forget_support
import pytest
from core_support import git_in
from forget_support import (
    FIXED,
    Planter,
    World,
    in_the_file,
    plain,
    repo,
    rows_of,
    words_left,
)

from theworker_harness.context.place import Reach
from theworker_harness.context.records import Records
from theworker_harness.core import chat, forget, git, leftover, tasks
from theworker_harness.core.errors import NotFound, Refused
from theworker_harness.home import Home
from theworker_harness.types import Contract, Limits


def other(home: Home) -> str:
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p_other','Ben','x')")
    return "p_other"


def worlds(home: Home, tmp_path: Path) -> tuple[Planter, dict[str, World]]:
    planter = Planter(home)
    ours, theirs, elsewhere = (repo(tmp_path / n) for n in ("ours", "theirs", "elsewhere"))
    found = {
        "it": World(planter, home.owner, ours),
        "beside": World(planter, home.owner, elsewhere, "beside"),
        "other": World(planter, other(home), theirs, "other"),
    }
    for owner in (home.owner, "p_other"):
        Records(home.db).catch_up(owner)
    return planter, found


def target(kind: forget.Kind, world: World) -> str:
    return {
        "task": world.top,
        "chat": world.chat,
        "project": str(world.folder),
        "connection": world.conn,
        "person": world.owner,
        "note": world.note,
    }[kind]


def test_HF12_every_table_has_a_rule_and_every_text_column_was_planted(
    home: Home, tmp_path: Path
) -> None:
    """The walk through the schema. A new table or column fails here until somebody has said what a
    forget does with it."""
    planter, _ = worlds(home, tmp_path)
    conn = home.db.read()
    tables = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%'"
        )
        if not r[0].startswith("words_")
    }
    assert tables == set(forget.TABLES)
    # What the data steps 5 to 10 made, by hand, so that a walk that is wrong loses none.
    assert tables >= {
        "people",
        "tasks",
        "task_deps",
        "wakes",
        "runs",
        "proofs",
        "approvals",
        "chats",
        "messages",
        "events",
        "blobs",
        "blob_refs",
        "findings",
        "skills",
        "skill_active",
        "skill_uses",
        "skill_log",
        "rewards",
        "watches",
        "engine_pauses",
        "bots",
        "bot_members",
        "connections",
        "connection_tools",
        "secrets",
        "sign_ins",
        "grants",
        "calls",
        "settings",
        "commands",
        "connection_tests",
        "bot_skills",
        "programs",
        "asks",
        "model_choices",
        "run_models",
        "model_list",
        "task_starts",
        "records",
        "records_gone",
        "forgetting",
        "forgotten_use",
        "forgotten_tries",
        "notes",
        "used_service",
    }
    kept = {t for t, rule in forget.TABLES.items() if rule.stays}
    assert all(bool(r.goes) != bool(r.stays) for r in forget.TABLES.values())
    for table in tables - kept:
        for column in conn.execute(f"PRAGMA table_info({table})"):
            if column["type"] == "TEXT" and not FIXED.fullmatch(column["name"]):
                given = (table, column["name"]) in {("runs", "summary"), ("asks", "about")} | {
                    ("asks", "engine"),
                    ("connections", "name"),
                    ("connections", "url"),
                    ("blob_refs", "tool"),
                    ("settings", "key"),
                    ("tasks", "engine"),
                    ("runs", "engine"),
                    ("chats", "engine"),
                    ("programs", "links"),
                }
                assert given or column["name"] in planter.filled[table], (table, column["name"])


@pytest.mark.parametrize("kind", ["task", "chat", "project", "connection", "person", "note"])
def test_HF12_a_planted_word_is_found_nowhere_and_the_rest_is_untouched(
    home: Home, tmp_path: Path, kind: forget.Kind
) -> None:
    _, world = worlds(home, tmp_path)
    before = words_left(home)
    assert any(kind in goes for goes in before), "the test sees what it looks for"
    rest = set(rows_of(home, world["other"]))
    counts = in_the_file(home)
    if kind == "person":  # both worlds are of this owner, so the other one is the measure
        world["beside"] = world["other"]
    beside = set(rows_of(home, world["beside"]))

    done = forget.forget(home, kind, target(kind, world["it"]))

    # Of the kept worlds the words are still there, so count by the rows, and by word for ours.
    assert set(rows_of(home, world["other"])) == rest
    assert set(rows_of(home, world["beside"])) == beside
    mine = [r for r in rows_of(home, world["it"]) if holds(r, kind)]
    assert mine == []
    assert done.compacted
    assert done.files_left == []
    assert in_the_file(home) < counts
    if kind != "connection":
        assert done.left == []
    assert home.db.read().execute("SELECT count(*) FROM forgetting").fetchone()[0] == 0
    assert home.db.read().execute("PRAGMA foreign_key_check").fetchall() == []
    assert (
        not home.db.read()
        .execute(
            "SELECT 1 FROM tasks WHERE status = 'done' AND proof_id NOT IN (SELECT id FROM proofs)"
        )
        .fetchone()
    )


def holds(row: tuple[object, ...], kind: str) -> bool:
    return any(isinstance(v, str) and f"-{kind}" in plain(v) and "Zqxk" in v for v in row)


@pytest.mark.parametrize("kind", ["task", "chat", "project", "connection", "person"])
def test_HF12_with_one_world_only_the_right_words_are_left(
    home: Home, tmp_path: Path, kind: forget.Kind
) -> None:
    """Every table, the index, the files and the bytes of the database."""
    planter = Planter(home)
    world = World(planter, home.owner, repo(tmp_path / "ours"))
    Records(home.db).catch_up(home.owner)
    before = words_left(home)
    said = forget.plan(home, kind, target(kind, world))
    assert words_left(home) == before, "the plan changes nothing"
    assert said.goes
    forget.forget(home, kind, target(kind, world))
    after = words_left(home)
    gone = {goes for goes in before if f"-{kind}" in goes}
    assert {goes: places for goes, places in after.items() if goes in gone} == {}
    assert after == {goes: places for goes, places in before.items() if goes not in gone}
    if kind == "person":
        assert set(after) == {"-never"}
    log = (home.path / "tick.log").read_text("utf-8")
    assert "nothing to do" in log
    assert (world.top in log) == (kind in ("chat", "connection"))


ONE = "Qjvx7planted"  # nothing else begins like it, so the index cannot shorten it to its end


def bytes_with_it(home: Home) -> set[str]:
    """Every file under the home folder, the database, its journal and the index among them."""
    end = ONE[1:].lower()
    forms = (end.encode(), end.encode("utf-16-le"))
    return {
        file.relative_to(home.path).parts[0]
        for file in home.path.rglob("*")
        if file.is_file() and any(form in file.read_bytes().lower() for form in forms)
    }


@pytest.mark.parametrize("kind", ["task", "chat", "project", "connection", "person"])
def test_HF12_one_word_planted_everywhere_is_in_no_byte_of_the_home_folder(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: forget.Kind
) -> None:
    monkeypatch.setattr(forget_support, "word", lambda *goes: ONE if kind in goes else "else")
    planter = Planter(home)
    world = World(planter, home.owner, repo(tmp_path / "ours"))
    Records(home.db).catch_up(home.owner)
    index = list(leftover._index(home.db.read(), [ONE]))
    assert bool(index) == (kind != "connection"), "what repeats a service is not in the index"
    before = bytes_with_it(home)
    assert before >= {"worker.db"} | {
        "task": {"sessions", "worktrees", "tick.log"},
        "chat": {"sessions"},
        "project": {"sessions", "worktrees", "tick.log"},
        "connection": {"sessions", "programs"},
        "person": {"sessions", "worktrees", "programs", "workspaces", "tick.log"},
    }.get(kind, set())
    assert forget.forget(home, kind, target(kind, world)).compacted
    assert bytes_with_it(home) == set()


def test_HF12_every_place_in_the_home_folder_is_known() -> None:
    """A new folder or file that the code names under the home folder fails here until somebody has
    said what a forget does with it."""
    source = Path(forget.__file__).parents[1]
    named = re.compile(r"""\b(?:_?home|self)\.path / f?"([^"/]+)""")
    found = {m for f in source.rglob("*.py") for m in named.findall(f.read_text("utf-8"))}
    assert found == {
        "sessions",  # deleted with the task or chat, or with a service or answer that it repeats
        "worktrees",  # deleted with the task
        "programs",  # deleted with the connection
        "workspaces",  # deleted with the person
        "locks",  # empty files with a hash for a name
        "skills",  # a person approved them for every bot
        "registry.db",  # a copy of the public list of services
        "publisher.key",
        "config.toml",
    }


def test_HF12_words_of_deleted_rows_are_not_in_the_bytes_either(home: Home, tmp_path: Path) -> None:
    folder = tmp_path / "work"
    folder.mkdir()
    task = tasks.create(home, home.owner, "Ask José Zqxkplanted about the heron", folder)
    Records(home.db).catch_up(home.owner)
    assert in_the_file(home)
    assert forget.forget(home, "task", task).left == []
    assert in_the_file(home) == 0


def test_the_final_search_reads_each_form(home: Home, tmp_path: Path) -> None:
    said = "Ask José Zqxkplanted about the heron tomorrow"
    folder = tmp_path / "work"
    folder.mkdir()
    task = tasks.create(home, home.owner, said, folder)
    talk = chat.create_chat(home, home.owner, folder)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO messages(id, chat_id, role, text, created_at) VALUES ('m',?,?,?,'x')",
            (talk, "person", f"As I said: {said}!"),
        )
    Records(home.db).catch_up(home.owner)
    places = home.path / "sessions"
    places.mkdir()
    (places / "escaped.jsonl").write_text(json.dumps({"a": json.dumps({"b": said})}), "utf-8")
    (places / "wide.txt").write_bytes(said.encode("utf-16"))
    (places / "apart.txt").write_text(said.replace("é", "e\u0301"), "utf-8")
    left = "\n".join(forget.forget(home, "task", task).left)
    for place in ("escaped.jsonl", "wide.txt", "apart.txt", "messages", "index of the record"):
        assert place in left


def test_a_short_text_is_no_proof_of_anything() -> None:
    assert leftover.phrases(["yes", "ok, do it"]) == []
    (piece,) = leftover.phrases(["one two three four five six seven eight nine ten eleven"])
    assert piece == "three four five six seven eight nine"


# --- Whole or not at all ------------------------------------------------------------------------


def subtask(home: Home, parent: str, folder: Path) -> str:
    ident = "task_" + "c" * 20
    with home.db.tx() as tx:
        tasks.insert(
            tx,
            home,
            home.owner,
            "A part of it",
            folder,
            contract=Contract(),
            limits=Limits(),
            parent_id=parent,
            task_id=ident,
        )
    return ident


def test_a_task_goes_whole_or_not_at_all(home: Home, workspace: Path) -> None:
    top = tasks.create(home, home.owner, "Build the house", workspace)
    sub = subtask(home, top, workspace)
    with pytest.raises(Refused, match=f"worker forget task {top}"):
        forget.plan(home, "task", sub)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, engine, status, started_at)"
            " VALUES ('r', ?, 'fake', 'running', '2027-01-04T10:00:00.000000Z')",
            (sub,),
        )
    for ask in (forget.plan, forget.forget):
        with pytest.raises(Refused, match="Stop it first"):
            ask(home, "task", top)
    with home.db.tx() as tx:
        tx.execute("UPDATE runs SET status = 'ok' WHERE id = 'r'")
    said = forget.plan(home, "task", top)
    assert "2 tasks, with their subtasks" in said.goes
    forget.forget(home, "task", top)
    assert not home.db.read().execute("SELECT 1 FROM tasks").fetchone()
    with pytest.raises(NotFound):
        forget.plan(home, "task", top)


def test_what_another_task_waits_for_stays(home: Home, workspace: Path) -> None:
    first = tasks.create(home, home.owner, "First", workspace)
    second = tasks.create(home, home.owner, "Second", workspace)
    with home.db.tx() as tx:
        tx.execute("INSERT INTO task_deps VALUES (?,?)", (second, first))
    with pytest.raises(Refused, match=second):
        forget.forget(home, "task", first)
    forget.forget(home, "task", second)
    forget.forget(home, "task", first)


def test_a_proof_or_a_wake_never_goes_alone(home: Home, tmp_path: Path) -> None:
    World(Planter(home), home.owner, repo(tmp_path / "ours"))
    for table in ("proofs", "wakes"):
        with pytest.raises(sqlite3.IntegrityError, match="are kept"), home.db.tx() as tx:
            tx.execute(f"DELETE FROM {table}")


def test_a_project_is_one_folder(home: Home, workspace: Path) -> None:
    inside = workspace / "part"
    inside.mkdir()
    here = tasks.create(home, home.owner, "Here", workspace)
    there = tasks.create(home, home.owner, "There", inside)
    (workspace / "mine.txt").write_text("mine", "utf-8")
    said = forget.plan(home, "project", str(workspace))
    assert any("1 tasks and chats about folders inside" in s for s in said.stays)
    forget.forget(home, "project", str(workspace))
    left = [r["id"] for r in home.db.read().execute("SELECT id FROM tasks")]
    assert left == [there] != [here]
    assert (workspace / "mine.txt").read_text("utf-8") == "mine"
    with pytest.raises(Refused, match="nothing about"):
        forget.plan(home, "project", str(workspace))


def test_a_removed_person_leaves_only_an_empty_row(home: Home, tmp_path: Path) -> None:
    ben = other(home)
    World(Planter(home), ben, repo(tmp_path / "theirs"))
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO bots(id, name, created_by, created_at) VALUES ('b_shared','S',?,'x')",
            (ben,),
        )
        for who in (ben, home.owner):
            tx.execute("INSERT INTO bot_members VALUES ('b_shared',?,'admin')", (who,))
    said = forget.plan(home, "person", ben)
    assert any("Bots that others use too (S)" in s for s in said.stays)
    forget.forget(home, "person", ben)
    conn = home.db.read()
    people = [tuple(r) for r in conn.execute("SELECT id, name, password_hash FROM people")]
    assert people == [("local", "You", None), (ben, "Removed person", None)]
    assert [r["id"] for r in conn.execute("SELECT id FROM bots")] == ["b_shared"]


# --- Files --------------------------------------------------------------------------------------


def link(at: Path, to: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(to), str(at))
    else:
        at.symlink_to(to, target_is_directory=True)


@pytest.fixture
def precious(tmp_path: Path) -> Path:
    folder = tmp_path / "precious"
    (folder / "deep").mkdir(parents=True)
    (folder / "deep" / "work.txt").write_text("years of work", "utf-8")
    return folder


def test_a_link_out_of_a_work_folder_stops_it_before_anything_is_deleted(
    home: Home, tmp_path: Path, precious: Path
) -> None:
    world = World(Planter(home), home.owner, repo(tmp_path / "ours"))
    tree = home.path / "worktrees" / world.sub
    link(tree / "data", precious)
    before = list(home.db.read().iterdump())
    for ask in (forget.plan, forget.forget):
        with pytest.raises(Refused, match="link to another folder"):
            ask(home, "task", world.top)
    assert list(home.db.read().iterdump()) == before
    assert (tree / "new.txt").is_file()
    assert (precious / "deep" / "work.txt").read_text("utf-8") == "years of work"


def test_a_link_in_place_of_a_work_folder_is_refused(
    home: Home, tmp_path: Path, precious: Path
) -> None:
    top = tasks.create(home, home.owner, "Build", tmp_path)
    sub = subtask(home, top, tmp_path)
    (home.path / "worktrees").mkdir()
    link(home.path / "worktrees" / sub, precious)
    with pytest.raises(Refused, match="link to another folder"):
        forget.forget(home, "task", top)
    assert (precious / "deep" / "work.txt").is_file()


def test_deleting_never_goes_through_a_link(home: Home, tmp_path: Path, precious: Path) -> None:
    """Also where nobody looks first: the folder of a connection's program, and a link that was put
    there between the look and the delete."""
    world = World(Planter(home), home.owner, repo(tmp_path / "ours"))
    link(home.path / "programs" / world.conn / "tmp" / "out", precious)
    assert forget.forget(home, "connection", world.conn).files_left == []
    assert not (home.path / "programs" / world.conn).exists()
    tree = home.path / "worktrees" / world.sub
    link(tree / "data", precious)
    assert forget._delete_file(home, {"path": str(tree), "repo": str(world.folder)})
    assert not tree.exists()
    assert (precious / "deep" / "work.txt").read_text("utf-8") == "years of work"


def test_only_files_of_ours_are_deleted(home: Home, precious: Path) -> None:
    for path in (precious, home.path, home.path / "worktrees" / ".." / "worker.db", precious / "x"):
        assert not forget._delete_file(home, {"path": str(path)}), "it is not said to be gone"
    assert (home.path / "worker.db").is_file()
    assert (precious / "deep" / "work.txt").is_file()


def test_git_loses_the_entry_of_the_folder_and_keeps_the_commits(
    home: Home, tmp_path: Path
) -> None:
    folder = repo(tmp_path / "ours")
    world = World(Planter(home), home.owner, folder)
    kept = tmp_path / "of the person"
    git_in(folder, "worktree", "add", "-q", "-b", "mine", str(kept))
    said = forget.plan(home, "task", world.top)
    assert any(f"worker/{world.sub}" in s and "git branch -D" in s for s in said.stays)
    forget.forget(home, "task", world.top)
    listed = git_in(folder, "worktree", "list")
    assert world.sub not in listed
    assert kept.name in listed
    assert git.run(folder, "rev-parse", "--verify", "-q", f"worker/{world.sub}")[0] == 0


def test_a_forget_that_was_cut_off_is_finished_later(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = World(Planter(home), home.owner, repo(tmp_path / "ours"))
    file = home.path / "sessions" / f"{world.session}.jsonl"
    with monkeypatch.context() as cut:
        cut.setattr(forget, "finish_files", lambda home: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            forget.forget(home, "task", world.top)
    assert file.is_file()
    assert forget.finish_files(home) == []
    assert not file.exists()
    assert home.setting(forget.FILES) is None


def test_old_copies_of_the_database_are_named_and_deleted_apart(
    home: Home, workspace: Path
) -> None:
    copy = home.db.copy_of(9)
    copy.write_bytes(b"old")
    task = tasks.create(home, home.owner, "Feed the heron", workspace)
    assert any(copy.name in s for s in forget.plan(home, "task", task).stays)
    forget.forget(home, "task", task)
    assert copy.is_file()
    forget.delete_copies(home)
    assert not copy.exists()


def test_the_search_does_not_find_what_was_forgotten(home: Home, workspace: Path) -> None:
    task = tasks.create(home, home.owner, "Feed the heron", workspace)
    records = Records(home.db)
    assert len(records.search(home.owner, "heron", Reach()).hits) == 1
    forget.forget(home, "task", task)
    assert records.search(home.owner, "heron", Reach()).hits == []
