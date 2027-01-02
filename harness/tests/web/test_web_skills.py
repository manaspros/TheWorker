"""The Skills page over HTTP (docs/SKILLS.md)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from theworker_harness.home import Home
from theworker_harness.skills import index, registry, sign

from .conftest import CHANGE

HOSTILE = "Notes ‮<img src=x onerror=alert(1)> tidy."


def make(home: Home, tmp_path: Path, name: str = "tidy-notes", body: str = "Short.\n") -> str:
    folder = tmp_path / "in" / name
    folder.mkdir(parents=True, exist_ok=True)
    text = f"---\nname: {name}\ndescription: '{HOSTILE}'\n---\n{body}"
    (folder / "SKILL.md").write_text(text, "utf-8")
    return registry.add(home, folder)


def mine(local: TestClient, tmp_path: Path) -> str:
    where = str(tmp_path / "index")
    said = local.post(
        "/api/registry/places", json={"location": where, "own": "asha"}, headers=CHANGE
    )
    assert said.json() == {"added": "asha"}
    return where


def test_HS09_the_page_shows_what_is_installed_read_as_text_with_hidden_signs_written_out(
    local: TestClient, home: Home, tmp_path: Path
) -> None:
    digest = make(home, tmp_path)
    (skill,) = local.get("/api/skills").json()["skills"]
    assert (skill["digest"], skill["saved"]) == (digest, False)
    read = local.get(f"/api/skills/{digest}/text").json()
    assert "‮" not in read["files"][0]["text"]
    assert "\\u202e" in read["files"][0]["text"]
    assert local.get("/api/skills/tidy-notes/text").status_code == 404


def test_HS09_a_place_is_trusted_by_its_key_then_searched_and_installed(
    local: TestClient, home: Home, tmp_path: Path
) -> None:
    other = Home.open(tmp_path / "other")
    folder = tmp_path / "theirs" / "tidy-notes"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: tidy-notes\ndescription: '{HOSTILE}'\n---\nBody.\n", "utf-8"
    )
    digest = registry.add(other, folder)
    registry.approve(other, digest)
    where = str(tmp_path / "theirs-index")
    index.publish(other, digest, where, "asha")
    mark = sign.fingerprint(sign.public_text(sign.private_key(other)))
    other.db.close()
    asked = local.post("/api/registry/places", json={"location": where}, headers=CHANGE).json()
    assert asked["trust"] == {"name": "asha", "mark": mark}
    assert local.get("/api/registry").json()["places"] == []
    body = {"location": where, "trust": mark}
    assert local.post("/api/registry/places", json=body, headers=CHANGE).json() == {"added": "asha"}
    (offer,) = local.get("/api/registry/search", params={"q": "tidy"}).json()["offers"]
    assert "‮" not in offer["description"]
    assert not offer["here"]
    got = local.post(
        "/api/registry/install", json={"place": "asha", "name": "tidy-notes"}, headers=CHANGE
    )
    assert got.json() == {"digest": digest}
    assert not registry.show(home, digest).approved
    local.post(f"/api/skills/{digest}/approve", headers=CHANGE)
    assert registry.show(home, digest).approved


def test_HS10_publishing_shows_the_files_and_takes_the_yes_for_them(
    local: TestClient, home: Home, tmp_path: Path
) -> None:
    digest = make(home, tmp_path)
    registry.approve(home, digest)
    where = mine(local, tmp_path)
    shown = local.get(f"/api/skills/{digest}/publish", params={"place": "asha"}).json()
    assert set(shown["files"]) == {"SKILL.md"}
    assert (shown["publisher"], shown["leaks"]) == ("asha", [])
    wrong = local.post(
        f"/api/skills/{digest}/publish", json={"place": "asha", "seen": "0"}, headers=CHANGE
    )
    assert wrong.status_code >= 400
    body = {"place": "asha", "seen": shown["mark"]}
    done = local.post(f"/api/skills/{digest}/publish", json=body, headers=CHANGE)
    assert done.json() == {"serial": 1}
    assert (Path(where) / "index.json").exists()
    taken = local.post(
        f"/api/skills/{digest}/unpublish",
        json={"place": "asha", "reason": "old"},
        headers=CHANGE,
    )
    assert taken.json() == {"serial": 2}


def test_HS10_a_key_in_the_files_stops_it_on_the_page_too(
    local: TestClient, home: Home, tmp_path: Path
) -> None:
    digest = make(home, tmp_path, body="sk-" + "a1" * 20 + "\n")
    registry.approve(home, digest)
    mine(local, tmp_path)
    shown = local.get(f"/api/skills/{digest}/publish", params={"place": "asha"}).json()
    assert shown["leaks"]
    body = {"place": "asha", "seen": shown["mark"]}
    assert local.post(f"/api/skills/{digest}/publish", json=body, headers=CHANGE).status_code >= 400


def test_HS18_a_page_that_a_run_served_changes_nothing(
    local: TestClient, home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    digest = make(home, tmp_path)
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    wanted = {"digest": digest, "tasks": ["t"]}
    for path, body in (
        ("/api/registry/places", {"location": str(tmp_path), "own": "asha"}),
        ("/api/registry/places/remove", {"name": "asha"}),
        ("/api/registry/install", {"place": "asha", "name": "x"}),
        ("/api/registry/update", {"name": "x"}),
        ("/api/registry/daily", {"on": True}),
        ("/api/registry/measure/plan", wanted),
        ("/api/registry/measure/start", wanted | {"mark": "m"}),
        (f"/api/skills/{digest}/publish", {"place": "asha", "seen": "s"}),
        (f"/api/skills/{digest}/unpublish", {"place": "asha", "reason": "r"}),
        (f"/api/skills/{digest}/leave-out", {"model": "claude"}),
        (f"/api/skills/{digest}/suspend", {}),
        (f"/api/skills/{digest}/approve", {}),
        (f"/api/skills/{digest}/rollback", {}),
    ):
        said = local.post(path, json=body, headers=CHANGE)
        assert said.status_code >= 400, path
        assert "process of a run" in said.json()["detail"], path


def test_HS18_a_hosted_server_has_none_of_it(person: Callable[[str], TestClient]) -> None:
    asha = person("asha")
    assert asha.get("/api/registry").status_code == 404
    assert asha.get("/api/skills").json()["can_change"] is False


def test_HS09_the_empty_page_adds_from_a_folder_github_or_the_starters(
    local: TestClient, home: Home, tmp_path: Path
) -> None:
    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: tidy-notes\ndescription: Notes.\n---\nBody.\n", "utf-8"
    )
    said = local.post("/api/registry/add", json={"folder": str(folder)}, headers=CHANGE)
    digest = said.json()["digest"]
    assert not registry.show(home, digest).approved, "adding is not approving"
    for body in ({}, {"folder": "relative"}, {"folder": str(folder), "github": "x"}):
        assert local.post("/api/registry/add", json=body, headers=CHANGE).status_code >= 400
    assert local.post("/api/registry/starters", headers=CHANGE).json()["added"] > 0
    assert len(registry.list_(home)) > 1


def test_HS18_a_page_that_a_run_served_adds_nothing(
    local: TestClient, home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    for path, body in (
        ("/api/registry/add", {"folder": str(tmp_path)}),
        ("/api/registry/starters", {}),
    ):
        said = local.post(path, json=body, headers=CHANGE)
        assert "process of a run" in said.json()["detail"], path
    assert local.get("/api/registry/search").status_code == 403
    assert registry.list_(home) == []


def test_HS09_windows_line_ends_are_not_shown_as_marks(
    local: TestClient, home: Home, tmp_path: Path
) -> None:
    folder = tmp_path / "tidy-notes"
    folder.mkdir()
    (folder / "SKILL.md").write_bytes(
        b"---\r\nname: tidy-notes\r\ndescription: Notes.\r\n---\r\nBody.\rNot a line end.\r\n"
    )
    digest = registry.add(home, folder)
    text = local.get(f"/api/skills/{digest}/text").json()["files"][0]["text"]
    assert "Body.\\rNot a line end.\n" in text
    assert text.count("\\r") == 1
