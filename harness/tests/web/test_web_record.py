"""The search field over what was said before."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from fastapi.testclient import TestClient

from theworker_harness.context import records
from theworker_harness.core import tasks
from theworker_harness.home import Home

from .conftest import CHANGE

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
