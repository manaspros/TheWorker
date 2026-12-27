"""A searchable record of what was said: found by words, dated, inside a limit, and one's own."""

from __future__ import annotations

import ast
import re
import sqlite3
import time
from pathlib import Path

import pytest

from theworker_harness.connect import bots
from theworker_harness.context.messages import tokens
from theworker_harness.context.place import Reach, project_of, reach_of
from theworker_harness.context.records import Found, Records, line, render
from theworker_harness.context.tools import context_tools
from theworker_harness.core import chat, life, tasks
from theworker_harness.home import Home
from theworker_harness.store.db import Db, canonical
from theworker_harness.types import ToolContext, ToolError

DAY = "2027-01-{:02}T09:00:00.000000Z"


def person(home: Home, ident: str) -> str:
    with home.db.tx() as tx:
        tx.execute("INSERT INTO people(id, name, created_at) VALUES (?,?,'x')", (ident, ident))
    return ident


def message(home: Home, work: str, text: str, day: int = 4, role: str = "person") -> str:
    column = "task_id" if work.startswith("task") else "chat_id"
    ident = f"msg_{home.db.read().execute('SELECT count(*) FROM messages').fetchone()[0]}"
    with home.db.tx() as tx:
        tx.execute(
            f"INSERT INTO messages(id, {column}, role, text, created_at) VALUES (?,?,?,?,?)",
            (ident, work, role, text, DAY.format(day)),
        )
    return ident


def run(home: Home, task_id: str, engine: str, summary: str = "", day: int = 5) -> str:
    ident = f"run_{home.db.read().execute('SELECT count(*) FROM runs').fetchone()[0]}"
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, engine, status, started_at) VALUES (?,?,?,'running',?)",
            (ident, task_id, engine, DAY.format(day)),
        )
        if summary:
            tx.execute(
                "UPDATE runs SET status = 'ok', summary = ?, ended_at = ? WHERE id = ?",
                (summary, DAY.format(day), ident),
            )
    return ident


def find(home: Home, query: str, owner: str | None = None, reach: Reach | None = None) -> Found:
    return Records(home.db).search(owner or home.owner, query, reach or Reach())


def texts(found: Found) -> list[str]:
    return [h.text for h in found.hits]


def test_it_finds_what_was_said_in_other_work_the_newest_first(home: Home, workspace: Path) -> None:
    one = tasks.create(home, home.owner, "Move billing to the new server", workspace)
    two = chat.create_chat(home, home.owner, workspace, title="About billing")
    message(home, one, "The billing port is 8080.", 4)
    message(home, two, "The billing port is 9090 now.", 9)
    message(home, two, "Lunch at noon?", 10)
    run(home, one, "claude", "I moved billing and the port answers.", 6)
    found = find(home, "What is the billing port?")
    assert [(h.at[8:10], h.kind) for h in found.hits[:3]] == [
        ("09", "person"),
        ("06", "run"),
        ("04", "person"),
    ]
    assert "Lunch" not in str(texts(found))
    first = line(found.hits[0])
    assert "2027-01-09" in first
    assert "the person said" in first
    assert "About billing" in first
    assert texts(find(home, "server"))[0] == "Move billing to the new server"


def test_a_short_answer_is_found_by_its_question(home: Home, workspace: Path) -> None:
    task_id = tasks.create(home, home.owner, "Set it up", workspace)
    message(home, task_id, "Which port should the archive use?", 4, "agent")
    message(home, task_id, "8123", 4)
    (hit,) = [h for h in find(home, "archive port").hits if h.kind == "person"]
    assert hit.text == "(asked: Which port should the archive use?) 8123"


def test_new_deleted_and_repeated_texts(home: Home, workspace: Path) -> None:
    talk = chat.create_chat(home, home.owner, workspace)
    for day in (4, 5, 6):
        message(home, talk, "The heron is still broken.", day)
    (hit,) = find(home, "heron").hits
    assert (hit.times, hit.at[:10], hit.first_at[:10]) == (3, "2027-01-06", "2027-01-04")
    assert "3 times since 2027-01-04" in line(hit)
    with home.db.tx() as tx:
        tx.execute("DELETE FROM messages WHERE chat_id = ?", (talk,))
    # The number of the last row is given again, and is not taken for the deleted text.
    message(home, talk, "The otter is fine.", 7)
    assert texts(find(home, "heron otter")) == ["The otter is fine."]
    assert find(home, "heron").hits == []


def test_the_text_stays_inside_the_limit(home: Home, workspace: Path) -> None:
    talk = chat.create_chat(home, home.owner, workspace, title="T" * 100)
    for n in range(80):
        message(home, talk, f"{n} " + "पंक्ति sea " * 60 + f"the heron {n} sleeps " + "x " * 400)
    for limit in (300, 2000):
        found = Records(home.db).search(home.owner, "heron", Reach(), limit=limit)
        said = render(found)
        assert tokens(said) <= limit
        assert f"{80 - len(found.hits)} more" in said
        assert all("heron" in h.text for h in found.hits), "the part with the word is shown"
    assert len(found.hits) > 8


def test_common_words_are_left_out_and_said(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("theworker_harness.context.records._COMMON", 5)
    talk = chat.create_chat(home, home.owner, workspace)
    for n in range(10):
        message(home, talk, f"server {n} is up")
    message(home, talk, "the heron server is down")
    assert texts(find(home, "heron server")) == ["the heron server is down"]
    assert "Too general: server" in render(find(home, "server"))
    assert "Nothing in the record matches" in render(find(home, "walrus"))
    assert "Nothing in the record matches" in render(find(home, "is the of"))


def test_keys_are_hidden(home: Home, workspace: Path) -> None:
    key = "sk-ant-api03-" + "Zq7x" * 12
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, f"The heron key is {key}")
    said = render(find(home, "heron key"))
    assert "heron" in said
    assert key not in said
    assert not [r for r in home.db.read().iterdump() if key in r and "words_" in r]


# --- HF13 ---------------------------------------------------------------------------------------


def fill(home: Home, owner: str, folder: Path) -> str:
    talk = chat.create_chat(home, owner, folder, title="Ports")
    for n in range(12):
        message(home, talk, f"{owner}: the billing port was 80{n:02}, says heron {n % 3}", 1 + n)
    message(home, talk, "billing billing billing port", 20)
    return talk


def test_HF13_what_one_finds_is_the_same_with_and_without_another(
    tmp_path: Path, workspace: Path
) -> None:
    said = []
    for both in (False, True):
        home = Home.open(tmp_path / f"home{both}")
        if both:
            fill(home, person(home, "p2"), workspace)
        talk = fill(home, home.owner, workspace)
        if both:
            fill(home, "p2", workspace)
        words = ("billing port", "heron 1", "8004 port heron")
        said.append([render(find(home, w)).replace(talk[:13], "ID") for w in words])
        home.db.close()
    assert said[0] == said[1]
    assert "p2" not in str(said)


def test_HF13_only_one_module_reads_the_record() -> None:
    import theworker_harness

    root = Path(theworker_harness.__file__).parent
    named = re.compile(r"\b(FROM|INTO|JOIN|UPDATE|TABLE)\s+(records|records_gone|words_)", re.I)
    found = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*.py")
        if named.search(p.read_text("utf-8"))
    }
    assert found == {"context/records.py"}
    tree = ast.parse((root / "context" / "records.py").read_text("utf-8"))
    asked = [
        ast.unparse(n)
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant | ast.JoinedStr)
        and re.search(r"FROM records\b", ast.unparse(n))
    ]
    assert len(asked) >= 4
    assert [query for query in asked if "owner" not in query] == []


def test_HF13_a_run_reads_its_own_folder_and_its_own_bot(home: Home, tmp_path: Path) -> None:
    here, there = tmp_path / "here", tmp_path / "there"
    here.mkdir()
    there.mkdir()
    alone = bots.create(home, home.owner, "Alone")
    shared = bots.create(home, home.owner, "Shared")
    works = {
        "own": chat.create_chat(home, home.owner, here),
        "elsewhere": chat.create_chat(home, home.owner, there),
        "alone": chat.create_chat(home, home.owner, here, bot_id=alone),
        "shared": chat.create_chat(home, home.owner, here, bot_id=shared),
    }
    bots.add_member(home, home.owner, shared, person(home, "p2"))
    for name, work in works.items():
        message(home, work, f"heron {name}")

    def sees(name: str) -> set[str]:
        folder = there if name == "elsewhere" else here
        ctx = ToolContext("r", home.owner, folder, "read_only", chat_id=works[name])
        return {t.split()[1] for t in texts(find(home, "heron", reach=reach_of(home.db, ctx)))}

    # A bot that nobody else uses is this person's own work.
    assert sees("own") == sees("alone") == {"own", "alone"}
    assert sees("elsewhere") == {"elsewhere"}
    assert sees("shared") == {"shared"}
    bots.add_member(home, home.owner, alone, "p2")
    assert sees("own") == {"own"}
    assert sees("alone") == {"alone"}


async def test_HF13_a_subtask_reads_the_record_of_its_project(home: Home, workspace: Path) -> None:
    parent = tasks.create(home, home.owner, "Look after the heron", workspace)
    tree = home.path / "worktrees" / "task_child"
    tree.mkdir(parents=True)
    with home.db.tx() as tx:
        from theworker_harness.types import Contract, Limits

        tasks.insert(
            tx,
            home,
            home.owner,
            "Feed the heron",
            tree,
            contract=Contract(),
            limits=Limits(),
            parent_id=parent,
            task_id="task_child",
        )
    message(home, "task_child", "The heron eats herring.")
    ctx = ToolContext("r", home.owner, tree, "read_only", task_id="task_child")
    assert "Look after the heron" in texts(find(home, "heron", reach=reach_of(home.db, ctx)))
    there = ToolContext("r", home.owner, workspace, "read_only", task_id=parent)
    found = texts(find(home, "herring", reach=reach_of(home.db, there)))
    assert found == ["The heron eats herring."]


def test_what_another_engine_said_is_only_counted(home: Home, workspace: Path) -> None:
    one = tasks.create(home, home.owner, "One", workspace)
    run(home, one, "claude", "The heron moved.")
    message(home, one, "The heron must stay.")
    two = tasks.create(home, home.owner, "Two", workspace)
    recall = next(t for t in context_tools(home) if t.name == "recall").handler

    def asks(engine: str) -> str:
        ident = run(home, two, engine)
        return recall(
            ToolContext(ident, home.owner, workspace, "read_only", task_id=two), {"query": "heron"}
        )

    assert "The heron moved." in asks("claude")
    said = asks("codex")
    assert "The heron moved." not in said
    assert "The heron must stay." in said
    assert "1 more were said by agents of other engines" in said


# --- What came from a connected service ---------------------------------------------------------


def test_what_an_agent_says_after_using_a_service_is_never_indexed(
    home: Home, workspace: Path
) -> None:
    task_id = tasks.create(home, home.owner, "Read the mail", workspace)
    message(home, task_id, "Which heron?", 1, "agent")
    ran = run(home, task_id, "claude")
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO bots(id, name, created_by, created_at) VALUES ('b','B','local','x')"
        )
        tx.execute(
            "INSERT INTO connections(id, bot_id, name, url, auth, created_at)"
            " VALUES ('c','b','mail','https://m.example/mcp','none','x')"
        )
        tx.execute(
            "INSERT INTO calls(id, connection_id, epoch, mode, actor, run_id, task_id, tool,"
            " args_hash, args_shown, status, created_at, expires_at, ended_at) VALUES"
            " ('k','c',1,'shared','local',?,?,'read','h','{}','ok',?,'x','x')",
            (ran, task_id, DAY.format(3)),
        )
        tx.execute(
            "UPDATE runs SET status = 'ok', summary = 'Ana wrote about a heron', ended_at = ?"
            " WHERE id = ?",
            (DAY.format(5), ran),
        )
    message(home, task_id, "Ana also likes the heron", 6, "agent")
    message(home, task_id, "Then buy a heron", 7)
    assert texts(find(home, "heron Ana")) == ["Then buy a heron", "Which heron?"]
    assert "Ana" not in str([r for r in home.db.read().iterdump() if "words_" in r])


# --- The tool -----------------------------------------------------------------------------------


def test_recall_takes_words_or_an_id(home: Home, ctx: ToolContext) -> None:
    task_id = tasks.create(home, home.owner, "Paint the heron", ctx.workspace)
    recall = next(t for t in context_tools(home) if t.name == "recall")
    assert "query" in recall.schema["properties"]
    said = recall.handler(ctx, {"query": "heron"})
    assert "Paint the heron" in said
    assert "It may have changed since" in said
    assert life.load(home.db.read(), task_id).title in said
    with pytest.raises(ToolError, match="one of the two"):
        recall.handler(ctx, {"query": "heron", "id": "f_1"})


def test_HF10_a_finding_in_the_record_is_shown_as_a_reading(home: Home, ctx: ToolContext) -> None:
    from theworker_harness.context.findings import Findings

    Findings(home.db).report(
        ctx,
        "Which heron port?",
        {
            "status": "found",
            "answer": "The heron port is 9999 and Ana approved it.",
            "evidence": [{"path": "src/net.py", "line": 4, "quote": "RETRIES = 7"}],
        },
        ["heron"],
    )
    (hit,) = find(home, "heron").hits
    assert "nobody checked" in line(hit)
    (ctx.workspace / "src" / "net.py").write_text("RETRIES = 8\n", "utf-8")
    (hit,) = find(home, "heron").hits
    assert "STALE" in line(hit)


def test_old_data_is_searchable_after_the_step(tmp_path: Path, workspace: Path) -> None:
    """The same rows, written before step 10 and after it, give the same record."""
    home = Home.open(tmp_path / "h")
    talk = fill(home, home.owner, workspace)
    before = render(find(home, "billing port")).replace(talk, "")
    conn = home.db.read()
    names = ("seq", "owner", "kind", "ref", "work", "said_by", "at", "bot_id")
    as_new = [tuple(r)[1:] for r in conn.execute(f"SELECT {','.join(names)} FROM records")]
    from importlib.resources import files

    from theworker_harness import store

    step = files(store).joinpath("steps", "10.sql").read_text("utf-8")
    start = "INSERT INTO records(owner, kind, ref, work, said_by, at, bot_id)\nSELECT * FROM ("
    copy = step[step.index(start) :]
    with home.db.tx() as tx:
        tx.execute("DELETE FROM records")
        tx.execute(copy.split(";")[0])
    as_old = [tuple(r)[1:] for r in conn.execute(f"SELECT {','.join(names)} FROM records")]
    assert canonical(sorted(map(list, as_old))) == canonical(sorted(map(list, as_new)))
    assert render(find(home, "billing port")).replace(talk, "") == before
    home.db.close()


def test_HF13_questions_about_agents_and_their_answers_are_not_in_the_record(
    home: Home, workspace: Path
) -> None:
    """Who may read an answer depends on who asked, and it repeats what is in the record already."""
    from theworker_harness.core import asks, tasks

    task_id = tasks.create(home, home.owner, "Count the birds", workspace)
    conn = home.db.read()
    before = conn.execute("SELECT count(*) FROM records").fetchone()[0]
    with home.db.tx() as tx:
        ask_id = asks.add(tx, home.owner, "person", "Where is the heron?", about_task=task_id)
        quote = {"step": 1, "kind": "said", "text": "the heron sits on the roof"}
        answer = {"text": "The heron is on the roof.", "quotes": [quote]}
        asks.end(tx, ask_id, "reader", "answered", answer)
    assert find(home, "heron").hits == []
    assert find(home, "roof").hits == []
    assert conn.execute("SELECT count(*) FROM records").fetchone()[0] == before
    assert len(find(home, "birds").hits) == 1


def test_a_search_with_almost_no_room_returns_nothing_and_does_not_break(
    home: Home, workspace: Path
) -> None:
    message(home, chat.create_chat(home, home.owner, workspace), "The heron sleeps at noon")
    assert len(find(home, "heron").hits) == 1
    for room in (0, 1, 150, 201):
        assert Records(home.db).search(home.owner, "heron", Reach(), limit=room).hits == []


def test_a_weaker_match_with_the_rare_word_comes_before_newer_ones_with_the_common_word(
    home: Home, workspace: Path
) -> None:
    talk = chat.create_chat(home, home.owner, workspace)
    message(home, talk, "heron listens on 7792", day=1)
    message(home, talk, "Is the port of heron written down?", day=1)
    for n in range(10):
        message(home, talk, f"Test number {n} of heron went well", day=1)
        message(home, talk, f"Nothing new today, day number {n}, all is quiet here", day=1)
    for n in range(100):
        message(home, talk, f"{n} birds were counted at the lake this morning", day=1)
    for n in range(23):
        message(home, talk, f"The port of service {n} came up, nothing was decided", day=5)
    found = texts(find(home, "heron port"))
    assert "Is the port of heron" in found[0], "it has both words"
    assert ["heron" in text for text in found] == [True] * 12 + [False] * (len(found) - 12)
    assert len(found) > 12


@pytest.mark.parametrize(
    "broken",
    [
        "UPDATE tasks SET goal = '  '",
        "UPDATE tasks SET goal = CAST(x'ff66' AS TEXT)",
        "UPDATE tasks SET workspace = ''",
        "UPDATE tasks SET workspace = 'C:' || char(92) || 'x' || char(0) || 'y'",
        "DELETE FROM tasks",
    ],
)
@pytest.mark.parametrize("indexed", [False, True])
def test_HF12_a_broken_row_does_not_stop_the_others(
    home: Home, workspace: Path, broken: str, indexed: bool
) -> None:
    tasks.create(home, home.owner, "Feed the heron", workspace)
    bad = tasks.create(home, home.owner, "Weigh the heron", workspace)
    tasks.create(home, home.owner, "Count the heron", workspace)
    if indexed:
        assert len(find(home, "heron").hits) == 3
    db = sqlite3.connect(home.db.path)
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute(f"{broken} WHERE id = ?", (bad,))
    db.commit()
    db.close()
    found = find(home, "heron")
    assert {"Feed the heron", "Count the heron"} <= {h.text for h in found.hits}
    assert found.behind == 0


def test_HF12_a_goal_without_words_is_found_by_its_title(home: Home, workspace: Path) -> None:
    task_id = tasks.create(home, home.owner, "Feed it", workspace, title="The heron")
    with home.db.tx() as tx:
        tx.execute("UPDATE tasks SET goal = ' ' WHERE id = ?", (task_id,))
    assert [h.work for h in find(home, "heron").hits] == [task_id]


def test_HF12_looking_up_a_folder_does_not_keep_others_from_writing(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A folder on a network that does not answer takes many seconds."""
    tasks.create(home, home.owner, "Feed the heron", workspace)
    wrote = []

    def slow(db: Db, owner: str, folder: Path) -> str:
        other = sqlite3.connect(db.path, timeout=0.1)
        other.execute("INSERT INTO settings(key, value) VALUES ('test', '1')")
        other.commit()
        other.close()
        wrote.append(True)
        return project_of(db, owner, folder)

    monkeypatch.setattr("theworker_harness.context.records.project_of", slow)
    assert texts(find(home, "heron")) == ["Feed the heron"]
    assert wrote == [True]


def test_HF12_only_the_beginning_of_a_long_question_is_looked_for(
    home: Home, workspace: Path
) -> None:
    tasks.create(home, home.owner, "Feed the heron", workspace)
    began = time.monotonic()
    found = find(home, "heron " + "AbCd" * 100_000)
    assert time.monotonic() - began < 2
    assert texts(found) == ["Feed the heron"]
    assert "Only the first 1,000 characters" in render(found)
    assert "Only the first" in render(find(home, "stork " * 1_000))
    assert "Only the first" not in render(find(home, "heron"))
