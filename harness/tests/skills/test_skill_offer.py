"""Of many skills a run is told only of those that fit (docs/SKILLS.md)."""

from __future__ import annotations

from pathlib import Path

import pytest
from skill_helpers import approved

from theworker_harness.core import prompts, tasks
from theworker_harness.home import Home
from theworker_harness.skills import for_bots, offer, registry
from theworker_harness.skills.tools import skill_tools
from theworker_harness.store.db import now
from theworker_harness.types import ToolContext


def add(home: Home, tmp_path: Path, name: str, description: str) -> str:
    folder = tmp_path / "in" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\nDo it.\n", "utf-8"
    )
    return approved(home, folder)


def listed(home: Home, workspace: Path, goal: str, arm: tuple[str, str | None]) -> str:
    task = tasks.create(home, home.owner, goal, workspace)
    _, prompt = prompts.build(
        home, tasks.get(home, home.owner, task), reason="", tools=True, arm=arm
    )
    start = prompt.index("Skills you can load with skill_load")
    return prompt[start : prompt.index("</data-", start)]


NAMES = {
    "csv-cleanup": "Clean a CSV spreadsheet.",
    "dockerfile": "Build a container image.",
    "email-reply": "Draft a reply to an email.",
    "git-untangle": "Repair a git history.",
    "log-triage": "Read server logs for the first error.",
    "pdf-forms": "Fill in a PDF form.",
}


def many(home: Home, tmp_path: Path, count: int) -> None:
    for number in range(count - len(NAMES)):
        add(home, tmp_path, f"other-{number:02}", "Sort the stamps of a collection by country.")
    for name, description in NAMES.items():
        add(home, tmp_path, name, description)


def test_HS16_up_to_twenty_every_skill_is_listed(
    home: Home, tmp_path: Path, workspace: Path
) -> None:
    many(home, tmp_path, offer.ALL)
    found = listed(home, workspace, "Build a container image", ("native", None))
    assert all(f"{name}: " in found for name in NAMES)
    assert found.count(": ") == offer.ALL
    assert "not listed" not in found


def test_HS16_of_more_those_that_fit_are_listed_and_the_others_are_counted(
    home: Home, tmp_path: Path, workspace: Path
) -> None:
    many(home, tmp_path, offer.ALL + 5)
    found = listed(home, workspace, "Build a container image for the service", ("native", None))
    assert "dockerfile: " in found
    assert "email-reply" not in found
    assert "(24 other skills are not listed. skill_search finds them.)" in found
    # Words fail for another language: the list of before.
    found = listed(home, workspace, "Исправь сборку", ("native", None))
    assert "(5 other skills are not listed." in found


def test_HS16_a_left_out_skill_is_not_offered_to_that_model(
    home: Home, tmp_path: Path, workspace: Path
) -> None:
    digest = add(home, tmp_path, "dockerfile", NAMES["dockerfile"])
    add(home, tmp_path, "log-triage", NAMES["log-triage"])
    with home.db.tx() as tx:
        tx.execute("INSERT INTO skill_left_out VALUES (?,?,?)", (digest, "claude:haiku", now()))
    assert "dockerfile" not in listed(home, workspace, "image", ("claude", "haiku"))
    assert "dockerfile" in listed(home, workspace, "image", ("claude", None))
    assert "dockerfile" in listed(home, workspace, "image", ("codex", "haiku"))
    task = tasks.create(home, home.owner, "x", workspace)
    with home.db.tx() as tx:
        tx.execute(
            "INSERT INTO runs(id, task_id, engine, status, started_at) VALUES ('r',?,?,?,?)",
            (task, "claude", "running", now()),
        )
        tx.execute("INSERT INTO run_models(run_id, asked) VALUES ('r','haiku')")
    tools = {t.name: t for t in skill_tools(home)}
    context = ToolContext("r", home.owner, workspace, "read_only", task_id=task)
    assert "dockerfile" not in tools["skill_search"].handler(context, {"query": "image"})


def test_HS16_of_many_a_bots_own_skill_is_still_listed(
    home: Home, tmp_path: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(offer.ALL + 5):
        add(home, tmp_path, f"pdf-tool-{number:02}", "Split, merge and rotate PDF pages.")
    own = add(home, tmp_path, "house-style", "Our tone of voice for replies to customers.")
    # As if it were one bot's: not among those that are on everywhere.
    everywhere = {s.name: s.digest for s in registry.list_(home) if s.digest != own}
    usable = registry.list_(home)
    monkeypatch.setattr(for_bots, "usable", lambda home, bot: usable)
    monkeypatch.setattr(for_bots, "in_use", lambda conn, bot: everywhere)
    found = listed(home, workspace, "Merge the PDF pages into one file", ("native", None))
    assert "house-style: " in found
    assert "not listed" in found
