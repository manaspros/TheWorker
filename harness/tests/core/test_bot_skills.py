"""HU07: the prompt names the skills that `skill_load` would give, and no others."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_support import make

from theworker_harness.connect import bots
from theworker_harness.core import prompts, tasks
from theworker_harness.home import Home
from theworker_harness.skills import for_bots, registry

pytest_plugins = ("core_fixtures",)


def skill(home: Home, parent: Path, name: str, *, everywhere: bool = False) -> str:
    folder = parent / name
    folder.mkdir(parents=True)
    head = f"---\nname: {name}\ndescription: What {name} does.\n---\n"
    (folder / "SKILL.md").write_text(f"{head}Body.\n", "utf-8")
    digest = registry.add(home, folder)
    if everywhere:
        registry.approve(home, digest)
    return digest


def said(home: Home, workspace: Path, bot: str | None) -> str:
    task = tasks.get(home, "local", make(home, workspace, bot_id=bot))
    return prompts.build(home, task, reason="", tools=True)[1]


@pytest.mark.parametrize("many", [0, 30])
def test_HU07_a_bots_prompt_names_its_own_skills_and_never_those_of_another(
    home: Home, workspace: Path, tmp_path: Path, many: int
) -> None:
    one, other = (bots.create(home, "local", name) for name in ("One", "Other"))
    skill(home, tmp_path, "common", everywhere=True)
    for n in range(many):
        skill(home, tmp_path, f"a-{n}", everywhere=True)
    for bot, name in ((one, "zz-of-one"), (other, "zz-of-other")):
        digest = skill(home, tmp_path, name)
        for_bots.offer(home, "local", bot, digest)
        assert name not in said(home, workspace, bot), "it only waits for a yes"
        for_bots.decide(home, "local", bot, name, digest, True)

    assert "zz-of-one: What zz-of-one does." in said(home, workspace, one)
    assert "zz-of-other" not in said(home, workspace, one)
    assert "zz-of-other" in said(home, workspace, other)
    assert "zz-of" not in said(home, workspace, None)
    if not many:
        assert all("common: " in said(home, workspace, bot) for bot in (one, other, None))
