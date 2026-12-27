"""What a security review found: guards that a forget took away, and things of others that went."""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path

import pytest
from forget_support import Planter, World, files_of, idents, named_by, repo, target

from theworker_harness.context import own_log
from theworker_harness.context.place import Reach
from theworker_harness.context.records import Records
from theworker_harness.core import asking, asks, forget, forget_settings, life, prompts, tasks
from theworker_harness.core.asking import Asker
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.skills import place

# --- What used a service --------------------------------------------------------------------------


def withheld(home: Home, task_id: str, folder: Path) -> str | None:
    """What an agent outside is told instead of the words of this task."""
    asker = Asker("local", "agent", provider="anthropic", outside=True, folder=folder)
    return asking._with_words(home, asker, life.load(home.db.read(), task_id))[2]


def test_HF12_the_words_of_a_forgotten_service_are_still_kept_from_others(
    home: Home, tmp_path: Path
) -> None:
    """What an agent wrote after it had used a service may repeat what that showed. The rows of the
    calls said so, and they go with the connection."""
    folder = repo(tmp_path / "ours")
    world = World(Planter(home), "local", folder)
    with home.db.tx() as tx:
        for ident, column, work in (("m1", "task_id", world.top), ("m2", "chat_id", world.chat)):
            tx.execute(
                f"INSERT INTO messages(id, {column}, role, text, created_at)"
                " VALUES (?,?,'agent','The heron costs 91000','2027-01-05T09:00:00.000000Z')",
                (ident, work),
            )
        tx.execute("INSERT INTO task_deps VALUES (?,?)", (world.asker, world.top))
    before = withheld(home, world.top, folder)
    assert before is not None
    # The words were not in the index yet when the connection went.
    forget.forget(home, "connection", world.conn)
    conn = home.db.read()
    assert withheld(home, world.top, folder) == before
    assert own_log.of_task(conn, world.top).connections
    assert Records(home.db).search("local", "heron 91000", Reach()).hits == []
    assert world.top not in prompts._results(conn, world.asker)
    marks = [tuple(r) for r in conn.execute("SELECT * FROM used_service ORDER BY work")]
    assert marks == sorted((w, "2027-01-03T09:00:00.000000Z") for w in (world.chat, world.top))
    forget.forget(home, "chat", world.chat)
    forget.forget(home, "task", world.top)
    assert not conn.execute("SELECT 1 FROM used_service").fetchone()


# --- Things of others -----------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["task", "chat", "project", "connection", "person", "note"])
def test_HF12_a_neighbour_with_the_same_words_stays_byte_for_byte(
    home: Home, tmp_path: Path, kind: forget.Kind
) -> None:
    """The same titles, names and texts in every table and file. Only the ids are others."""
    planter = Planter(home)
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p_other','You','x')")
    world = World(planter, "local", repo(tmp_path / "ours"))
    owner = "p_other" if kind == "person" else "local"
    folder = repo(tmp_path / "beside") if kind in ("person", "project") else world.folder
    beside = World(planter, owner, folder, "beside", words="first")
    assert beside.title == world.title
    alone = "3 of the tests fail. " + beside.title  # names no id at all
    told = json.dumps({"about": "watch", "text": alone})
    mine = {
        "skills.pin.local": "KEY",
        "skills.revoked.local": '["bad"]',
        "skills.seen.local": '{"hash":"x","serial":7}',
        "skills.placements": json.dumps({str(tmp_path / "site" / "good"): {"digest": "d"}}),
        "told.model.drop.p_x.local.x": "1",
        "web.login:local": "p_x",
        "caps": '{"local":1}',
        "ask.copies": "5",
    }
    with home.db.tx() as tx:
        tx.executemany("INSERT INTO settings VALUES (?,?)", mine.items())
        tx.execute(
            "INSERT INTO events(owner, type, data, at) VALUES (?,'notice',?,'x')", (owner, told)
        )
    with (home.path / "tick.log").open("a", encoding="utf-8") as log:
        log.write(alone + "\n")
    lines = [x for x in (home.path / "tick.log").read_text("utf-8").splitlines() if x]
    names = idents(beside)
    rows, files = named_by(home, names), files_of(home, names)
    assert len({r[0] for r in rows}) > 30
    assert len(files) >= 5

    forget.forget(home, kind, target(kind, world))

    assert named_by(home, names) == rows
    assert files_of(home, names) == files
    kept = {r[0]: r[1] for r in home.db.read().execute("SELECT key, value FROM settings")}
    assert {key: kept.get(key) for key in mine} == mine
    query = "SELECT 1 FROM events WHERE data = ?"
    assert home.db.read().execute(query, (told,)).fetchone()
    gone = idents(world) if kind in ("task", "project", "person") else set()
    wanted = [x for x in lines if not any(name in x for name in gone)]
    assert (home.path / "tick.log").read_text("utf-8").splitlines() == wanted


def test_HF12_only_the_places_of_skills_in_a_work_folder_that_goes_are_forgotten(
    home: Home, tmp_path: Path
) -> None:
    world = World(Planter(home), "local", repo(tmp_path / "ours"))
    here = home.path / "worktrees" / world.sub / ".claude" / "skills" / "good"
    there = tmp_path / "site" / ".claude" / "skills" / "good"
    record = {"base": str(tmp_path), "created": [], "digest": "d", "files": {}}
    home.set_setting(place._SETTING, json.dumps({str(p): record for p in (here, there)}))
    forget.forget(home, "task", world.top)
    assert place.placed(home) == {there: "d"}


def test_HF12_a_setting_of_a_person_goes_with_them_and_is_found_by_its_place(home: Home) -> None:
    """Every setting that names a person, with the same id as a word in another place."""
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES ('p_ann','Ann','x')")
    theirs = {
        "calendar_secret:{}": "s",
        "task.key:{}:0a": '{"task":"task_z"}',
        "told.model.drop.{}.code.haiku": "1",
        'ask.pair.["{}","openai","anthropic"]': "x",
        "web.login:ann": "{}",
        "web.session:1": '{"owner":"{}"}',
        "web.invite-bot:1": '{"by":"{}","bot":"b"}',
        "connect.ask.a": '{"connection":"c","person":"{}"}',
        "connect.flow.a": '{"connection":"c","person":"{}","card":"k"}',
    }
    named = [k.replace("{}", "p_ann") for k in theirs]
    others = {k.replace("{}", "p_bo") + "2": v.replace("{}", "p_bo") for k, v in theirs.items()}
    with home.db.tx() as tx:
        for key, (form, value) in zip(named, theirs.items(), strict=True):
            tx.execute("INSERT INTO settings VALUES (?,?)", (key, value.replace("{}", "p_ann")))
            assert form
        for key, value in others.items():
            tx.execute("INSERT INTO settings VALUES (?,?)", (key.replace("]2", "]"), value))
    before = {r[0] for r in home.db.read().execute("SELECT key FROM settings")}
    forget.forget(home, "person", "p_ann")
    after = {r[0] for r in home.db.read().execute("SELECT key FROM settings")}
    assert before - after == set(named)


def test_HF12_every_kind_of_setting_is_decided() -> None:
    """A new key in the code fails here until somebody has said what a forget does with it."""
    families = {
        p.split(".")[0].split(":")[0] for p in (*forget_settings.KEYS, *forget_settings.STAYS)
    }
    literal = re.compile(rf'"((?:{"|".join(sorted(families))})[.:][a-z_.:-]*)[{{"\[]')
    source = Path(forget.__file__).parents[1]
    known = (*forget_settings.KEYS, *forget_settings.STAYS)
    asked = re.compile(r"setting|_KEY|_PREFIX|key = ")
    for file in source.rglob("*.py"):
        text = file.read_text("utf-8")
        if not asked.search(text):
            continue
        for line in text.splitlines():
            for name in literal.findall(line) if "setting" in line or " = " in line else ():
                # The others are the address of a program and files, and no settings.
                known_here = (*known, "program:", "connect.key", "mcp.json")
                assert name.startswith(known_here), (file.name, name)


def test_HF12_a_log_with_another_name_elsewhere_is_not_written(
    home: Home, workspace: Path, tmp_path: Path
) -> None:
    task_id = tasks.create(home, "local", "Feed the heron", workspace)
    theirs = tmp_path / "theirs.txt"
    theirs.write_text(f"my own line about {task_id}\n", "utf-8")
    os.link(theirs, home.path / "web.log")
    (home.path / "tick.log").write_text(f"started {task_id}\nother\n", "utf-8")
    done = forget.forget(home, "task", task_id)
    assert theirs.read_text("utf-8") == f"my own line about {task_id}\n"
    assert (home.path / "tick.log").read_text("utf-8") == "other\n"
    assert any("web.log" in where for where in done.left)


def test_HF12_the_same_words_without_an_id_stay_and_the_search_says_where(
    home: Home, workspace: Path
) -> None:
    """They may be somebody's own. So they are named and not deleted."""
    said = "Count the seven sleeping herons at noon"
    goes, stays = (tasks.create(home, "local", said, workspace) for _ in range(2))
    with home.db.tx() as tx:
        asks.add(tx, "local", "person", said, task_id=None, about_task=stays, about=None)
    done = forget.forget(home, "task", goes)
    conn = home.db.read()
    assert [r["id"] for r in conn.execute("SELECT id FROM tasks")] == [stays]
    assert conn.execute("SELECT question FROM asks").fetchone()[0] == said
    assert any("the table asks" in where for where in done.left)


def test_HF12_what_a_person_said_in_another_task_stays_in_its_log(
    home: Home, workspace: Path
) -> None:
    gone, stays = (tasks.create(home, "local", f"Feed bird {n}", workspace) for n in range(2))
    tasks.answer(home, "local", stays, f"Do it as in {gone}, and mind the cranes")
    query = "SELECT type, data FROM events WHERE task_id = ? ORDER BY seq"
    before = [tuple(r) for r in home.db.read().execute(query, (stays,))]
    forget.forget(home, "task", gone)
    assert [tuple(r) for r in home.db.read().execute(query, (stays,))] == before


def test_HF12_a_database_in_use_is_said_in_plain_words(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task_id = tasks.create(home, "local", "Feed the bird", workspace)
    home.db.read().execute("PRAGMA busy_timeout=100")
    other = sqlite3.connect(home.db.path, isolation_level=None)
    try:
        other.execute("BEGIN")
        other.execute("SELECT * FROM tasks").fetchone()
        with pytest.raises(Refused, match="Another program is using the database"):
            forget.forget(home, "task", task_id)
    finally:
        other.close()
    assert tasks.get(home, "local", task_id).id == task_id
    assert forget.forget(home, "task", task_id).unfinished == []
