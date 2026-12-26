"""Review 5: who may do what, over HTTP and at the command line. Each test shows a defect, so it
fails today."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from fastapi.testclient import TestClient

from theworker_harness.connect import bots, commands
from theworker_harness.home import Home
from theworker_harness.skills import registry
from theworker_harness.web import auth

from ..connect.support import Team
from ..connect.test_programs import item
from ..web.conftest import CHANGE, engines, hosted_app, person  # noqa: F401 - fixtures

PRIVATE = "Our price floor is 41."


def _admin(home: Home, name: str, bot: str) -> str:
    bot_id = bots.create(home, home.owner, bot)
    found = auth.person_named(home, name)
    assert found is not None
    bots.add_member(home, home.owner, bot_id, found, "admin")
    return bot_id


def _file(name: str, **more: object) -> dict[str, str]:
    return {"text": json.dumps({"theworker_bot": 1, "name": name, **more})}


def test_a_bot_file_does_not_open_the_skill_of_another_bot(
    home: Home,
    person: Callable[[str], TestClient],  # noqa: F811
    tmp_path: Path,
) -> None:
    """The file of a bot names its skills by digest, and leaves the files of a private one out. On
    the same server, an admin of any other bot who opens it reads them, approved or not."""
    eve = person("eve")
    _admin(home, "eve", "Eve's")
    folder = tmp_path / "prices"
    folder.mkdir()
    about = "---\nname: prices\ndescription: How we price.\n---\n"
    (folder / "SKILL.md").write_text(about + PRIVATE, "utf-8")
    digest = registry.add(home, folder)  # by the operator, and not approved
    skills = [{"name": "prices", "digest": digest}]
    opened = eve.post("/api/bot-files", json=_file("Mine", skills=skills), headers=CHANGE)
    assert opened.status_code == 200, opened.text
    seen = eve.get(f"/api/bots/{opened.json()['bot_id']}/skills/{digest}")
    assert PRIVATE not in seen.text


async def test_R18_a_process_of_a_run_cannot_approve_a_program(team: Team, script: Path) -> None:
    """No terminal and no person: the digest that it needs is printed by the same command line."""
    link = await commands.add(team.home, "ann", team.bot, item(script))
    env = {**os.environ, "WORKER_RUN_ID": "run_x", "WORKER_HOME": str(team.home.path)}

    def worker(*words: str) -> str:
        start = "import sys; from theworker_harness.cli.main import main; sys.exit(main())"
        asked = [sys.executable, "-c", start, "connections", *words]
        done = subprocess.run(
            asked, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
        )
        return done.stdout + done.stderr

    shown = worker("command", "files")
    assert "digest" in shown, shown
    said = worker("approve", "files", "--digest", shown.split("digest")[1].split()[0])
    assert not commands.view(team.home, "ann", link).approved, said
