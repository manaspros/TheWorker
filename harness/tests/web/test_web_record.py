"""The search field over what was said before."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from theworker_harness.context import records
from theworker_harness.context.names import Names
from theworker_harness.core import approvals, notices, tasks
from theworker_harness.home import Home
from theworker_harness.types import ToolContext

from .conftest import CHANGE, PORT

People = Callable[[str], TestClient]


def test_HF13_the_search_finds_only_what_is_ones_own(person: People) -> None:
    asha, ben = person("asha"), person("ben")
    for who, word in ((asha, "heron"), (ben, "otter")):
        made = who.post("/api/tasks", json={"goal": f"Feed the {word} at noon"}, headers=CHANGE)
        assert made.status_code == 200, made.text
    (hit,) = asha.get("/api/record", params={"words": "feed at noon"}).json()["hits"]
    assert (hit["kind"], hit["text"]) == ("goal", "Feed the heron at noon")
    assert asha.get("/api/record", params={"words": "otter"}).json()["hits"] == []


def test_words_that_say_nothing_find_nothing(local: TestClient, workspace: Path) -> None:
    for words in ("", "  ", "the of is", '"', "NEAR( OR *", "x" * 900):
        found = local.get("/api/record", params={"words": words})
        assert found.status_code == 200, (words, found.text)
        assert found.json()["hits"] == []


def test_HF12_what_a_program_gave_is_marked(local: TestClient, home: Home, workspace: Path) -> None:
    for goal, also in (("Feed the heron", None), ("Weigh the heron", records.by_program)):
        tasks.create(home, home.owner, goal, workspace, also=also)
    hits = local.get("/api/record", params={"words": "heron"}).json()["hits"]
    assert {h["text"]: h["by_program"] for h in hits} == {
        "Feed the heron": False,
        "Weigh the heron": True,
    }


def test_HF20_a_pair_is_stored_shown_used_and_taken_back(
    local: TestClient, home: Home, workspace: Path
) -> None:
    tasks.create(home, home.owner, "The billing port is 4117", workspace)
    alone = local.get("/api/record", params={"words": "invoices"}).json()
    assert (alone["hits"], alone["nowhere"]) == ([], ["invoices"])
    before = local.get("/api/names").json()
    assert before["pairs"] == []
    assert str(workspace.resolve()) in before["folders"]
    two = {"name": "invoices", "other": "billing", "folder": str(workspace)}
    assert local.post("/api/names", json=two).status_code == 403, "without our header"
    made = local.post("/api/names", json=two, headers=CHANGE)
    assert made.status_code == 200, made.text
    (pair,) = local.get("/api/names").json()["pairs"]
    assert (pair["name"], pair["other"], pair["status"]) == ("invoices", "billing", "yes")
    (hit,) = local.get("/api/record", params={"words": "invoices"}).json()["hits"]
    assert hit["found_as"] == "billing"
    refused = local.post("/api/names", json=two | {"other": "the"}, headers=CHANGE)
    assert refused.status_code == 409
    assert "no name" in refused.json()["detail"]
    done = local.post(f"/api/names/{pair['id']}/undo", headers=CHANGE)
    assert done.json() == {"ok": True, "still": [], "joined": False}
    assert local.get("/api/record", params={"words": "invoices"}).json()["hits"] == []
    assert local.get("/api/names").json()["pairs"][0]["status"] == "no"
    assert local.post(f"/api/names/{pair['id']}/undo", headers=CHANGE).status_code == 200
    assert local.post(f"/api/names/{pair['id']}/undo", headers=CHANGE).status_code == 404


def test_HF21_a_person_sees_and_changes_only_their_own_pairs(person: People) -> None:
    asha, ben = person("asha"), person("ben")
    two = {"name": "invoices", "other": "billing"}
    ident = asha.post("/api/names", json=two, headers=CHANGE).json()["id"]
    assert ben.get("/api/names").json() == {"pairs": [], "folders": []}
    for what in ("yes", "undo"):
        assert ben.post(f"/api/names/{ident}/{what}", headers=CHANGE).status_code == 404
    (pair,) = asha.get("/api/names").json()["pairs"]
    assert (pair["id"], pair["folder"]) == (ident, None)
    (told,) = asha.get("/api/programs/notices").json()
    assert "'invoices' is also called 'billing'" in told["text"]
    assert "Folder" not in told["text"], "a hosted page shows no path"
    assert ben.get("/api/programs/notices").json() == []
    other = asha.post("/api/names", json=two | {"folder": "C:/x"}, headers=CHANGE)
    assert other.status_code == 400


def test_a_server_shows_no_notice_that_may_name_its_folders(person: People, home: Home) -> None:
    asha = person("asha")
    with home.db.tx() as tx:
        for row in tx.execute("SELECT id FROM people").fetchall():
            notices.tell(tx, row["id"], "schedule", "It stands still.")
            notices.tell(tx, row["id"], "forget", "Left: C:/work/secret-client")
    assert [n["about"] for n in asha.get("/api/programs/notices").json()] == ["schedule"]


def test_HF20_who_finds_the_pages_token_has_no_easier_yes_here_than_elsewhere(
    local_app: FastAPI, home: Home, workspace: Path
) -> None:
    """The start token alone answers nothing: it must be traded for a session, like the person's
    browser does. Who does that is the person for every yes on the page, and also for this one. The
    harness cannot tell them apart (docs/MEMORY.md). What it does is tell the person of each yes."""
    task = tasks.create(home, home.owner, "Send it", workspace)
    approval = approvals.ask(home, task, "send", {"to": "x"})
    ctx = ToolContext("r", home.owner, workspace, "read_only", task_id=task)
    Names(home.db).propose(ctx, "invoices", "billing")
    pair = Names(home.db).all(home.owner)[0].id
    yes = {
        f"/api/names/{pair}/yes": {},
        "/api/names": {"name": "heron", "other": "wader"},
        f"/api/approvals/{approval}": {"yes": True},
        "/api/skills/sha256:0/approve": {},
        "/api/ask-pairs": {"of": "claude", "to": "codex"},
    }
    token = "start-token"
    address = f"http://127.0.0.1:{PORT}"
    with TestClient(local_app, base_url=address) as agent:
        for path, body in yes.items():
            for headers in (
                CHANGE,
                CHANGE | {"Authorization": f"Bearer {token}"},
                CHANGE | {"Cookie": f"worker_{PORT}={token}"},
            ):
                answer = agent.post(path, json=body, headers=headers, params={"token": token})
                assert answer.status_code == 401, (path, headers)
        assert agent.post("/api/login", json={"token": token}, headers=CHANGE).status_code == 200
        for path, body in yes.items():
            assert agent.post(path, json=body).status_code == 403, "without our header"
            other = CHANGE | {"Sec-Fetch-Site": "cross-site"}
            assert agent.post(path, json=body, headers=other).status_code == 403
        before = len(notices.recent(home, home.owner, about="name"))
        # The limit: from here on it is the person, for this yes as for the others.
        for path in list(yes)[:3]:
            assert agent.post(path, json=yes[path], headers=CHANGE).status_code == 200, path
        assert len(notices.recent(home, home.owner, about="name")) == before + 2


def test_HF24_the_page_is_told_which_memory_did_not_answer(local: TestClient, home: Home) -> None:
    home.config_file.write_text('[memory]\nuse = "some.package:Mine"\n', "utf-8")
    found = local.get("/api/record", params={"words": "heron"})
    assert found.status_code == 409
    assert "worker memory use words" in found.json()["detail"]
