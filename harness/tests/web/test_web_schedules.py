"""The Schedules page's API (docs/SCHEDULER.md): what the command does, over HTTP."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from theworker_harness.core import tick
from theworker_harness.core.controls import EngineControls
from theworker_harness.home import Home
from theworker_harness.toolbox import control_tools
from theworker_harness.types import Engine, EngineEvent, RunRequest, ToolContext

from .conftest import CHANGE, FakeEngine

People = Callable[[str], TestClient]


def post(client: TestClient, path: str, body: dict[str, Any] | None = None) -> Any:
    return client.post(path, json=body or {}, headers=CHANGE)


def add(client: TestClient, **form: Any) -> str:
    body = {"goal": "Sort the inbox", "every": "weekday 9am", "tz": "UTC", "engine": "fake"}
    answer = post(client, "/api/tasks", body | form)
    assert answer.status_code == 200, answer.text
    return str(answer.json()["id"])


def rows(client: TestClient) -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in client.get("/api/schedules").json()}


def group(client: TestClient, task_id: str) -> str:
    tasks = client.get("/api/overview").json()["tasks"]
    return str(next(t["group"] for t in tasks if t["id"] == task_id))


def test_HP01_words_are_previewed_with_the_next_five_times(local: TestClient) -> None:
    found = post(local, "/api/schedules/preview", {"every": "weekday 9am", "tz": "UTC"}).json()
    assert found["when"] == "every weekday at 09:00"
    assert len(found["next"]) == 5
    assert all(t[11:16] == "09:00" for t in found["next"])
    refused = post(local, "/api/schedules/preview", {"every": "now and then", "tz": "UTC"})
    assert refused.status_code == 409
    assert "understand" in refused.json()["detail"]


def test_HP01_the_list_says_kind_times_result_tokens_and_what_is_wrong(
    local: TestClient, workspace: Path
) -> None:
    (workspace / "inbox").mkdir()
    agent = add(local)
    watched = add(local, watch={"kind": "files", "patterns": ["inbox/*"]})
    job = add(local, run=[f'"{sys.executable}" -c "print(1)"'], goal="Weekly numbers")

    found = rows(local)
    assert [found[i]["kind"] for i in (agent, watched, job)] == ["agent", "watch", "job"]
    assert found[agent]["when"] == "every weekday at 09:00"
    assert len(found[agent]["next"]) == 5
    assert found[agent]["last"] is None
    assert found[agent]["tokens_7d"] == 0
    assert found[watched]["watch"] == "the files inbox/*"
    assert found[job]["title"] == "Weekly numbers"


def test_HP02_pause_resume_run_edit_and_remove(local: TestClient) -> None:
    task = add(local)
    assert post(local, f"/api/schedules/{task}/pause").status_code == 200
    row = rows(local)[task]
    assert (row["state"], row["next"]) == ("paused", [])
    assert "Resume it on the Schedules page" in row["wrong"][0]
    assert group(local, task) == "waiting"  # a pause asks nothing of anybody

    assert post(local, f"/api/schedules/{task}/resume").status_code == 200
    assert rows(local)[task]["state"] == "on"

    made = post(local, f"/api/schedules/{task}/run").json()["id"]
    history = local.get(f"/api/schedules/{task}").json()["history"]
    assert made in [e["occurrence_id"] for e in history]
    assert {"paused", "resumed", "run"} <= {e["kind"] for e in history}
    again = post(local, f"/api/schedules/{task}/run")
    assert again.status_code == 409
    assert "still open. Finish it, or cancel it." in again.json()["detail"]
    assert "`worker" not in again.json()["detail"]

    assert post(local, f"/api/schedules/{task}/edit", {"every": "monday 8am"}).status_code == 200
    assert rows(local)[task]["when"] == "every Monday at 08:00"
    assert post(local, f"/api/schedules/{task}/edit").status_code == 400

    assert post(local, f"/api/schedules/{task}/remove").status_code == 200
    assert task not in rows(local)


def test_HP02_a_watch_can_be_put_on_and_taken_off(local: TestClient, workspace: Path) -> None:
    (workspace / "inbox").mkdir()
    task = add(local)
    look = {"kind": "files", "patterns": ["inbox/*"]}
    assert post(local, f"/api/schedules/{task}/edit", {"watch": look}).status_code == 200
    assert rows(local)[task]["kind"] == "watch"
    assert post(local, f"/api/schedules/{task}/edit", {"every_time": True}).status_code == 200
    assert rows(local)[task]["kind"] == "agent"


def test_HP08_a_job_from_the_form_runs_without_an_engine(
    local: TestClient, home: Home, engines: dict[str, Engine]
) -> None:
    task = add(local, run=[f'"{sys.executable}" -c "print(1)"'])
    made = post(local, f"/api/schedules/{task}/run").json()["id"]
    asyncio.run(tick.tick(home, engines))
    assert local.get(f"/api/tasks/{made}").json()["status"] == "done"
    assert engines["fake"].requests == []  # type: ignore[attr-defined]
    assert rows(local)[task]["last"]["proven"] is True

    bad = post(local, "/api/tasks", {"goal": "x", "run": ["echo a && echo b"], "tz": "UTC"})
    assert bad.status_code == 409
    assert "without a shell" in bad.json()["detail"]


def test_HP07_a_replaced_run_is_not_judged_rather_than_cancelled(
    local: TestClient, home: Home, engines: dict[str, Engine]
) -> None:
    task = add(local)
    first = post(local, f"/api/schedules/{task}/run").json()["id"]
    asyncio.run(tick.tick(home, engines))
    assert group(local, first) == "needs_you"
    post(local, f"/api/schedules/{task}/run")

    detail = local.get(f"/api/tasks/{first}").json()
    assert (detail["status"], detail["not_judged"]) == ("cancelled", True)
    listed = {t["id"]: t for t in local.get("/api/tasks").json()}
    assert listed[first]["not_judged"] is True
    assert rows(local)[task]["not_judged"] == 1


def test_HP03_a_run_that_reports_no_tokens_is_unknown_not_zero(
    local: TestClient, home: Home, engines: dict[str, Engine]
) -> None:
    task = add(local)
    post(local, f"/api/schedules/{task}/run")
    asyncio.run(tick.tick(home, engines))
    with home.db.tx() as tx:
        tx.execute("UPDATE runs SET usage = '{\"known\": false}', cost_microusd = NULL")
    row = rows(local)[task]
    assert (row["tokens_7d"], row["unreported_7d"]) == (None, 1)


def test_HD07_the_page_hears_when_a_result_does_not_prove_its_own_run(
    local: TestClient, home: Home, engines: dict[str, Engine], workspace: Path
) -> None:
    """In the lists, in the task and in the history, for a file, a command and a state."""

    class Writer(FakeEngine):
        writes = True

        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            if self.writes:
                (request.cwd / "answer.txt").write_text("dinner", "utf-8")
            async for event in super().run(request):
                yield event

    engine = Writer()
    engines["fake"] = engine
    reads = [sys.executable, "-c", "open('answer.txt').read()"]
    state = [sys.executable, "-c", "pass"]
    form = {"workspace": str(workspace), "access": "workspace_write"}
    checks: list[dict[str, Any]] = [
        {"kind": "file", "path": "answer.txt"},
        {"kind": "command", "argv": reads},
        {"kind": "command", "argv": state},
    ]
    schedules = [add(local, **form, goal=f"Plan {n}", checks=[c]) for n, c in enumerate(checks)]

    def once() -> list[str | None]:
        said = []
        for schedule in schedules:
            run = post(local, f"/api/schedules/{schedule}/run").json()["id"]
            asyncio.run(tick.tick(home, engines))
            detail = local.get(f"/api/tasks/{run}").json()
            lists = [local.get("/api/tasks").json(), local.get("/api/overview").json()["tasks"]]
            history = local.get(f"/api/schedules/{schedule}").json()["history"]
            assert history[0]["occurrence_id"] == run
            found = [next(t for t in rows if t["id"] == run) for rows in lists]
            ((one, why),) = {
                (r["not_checked"], r["not_checked_why"]) for r in (detail, history[0], *found)
            }
            (check,) = detail["checks"]
            assert check["why"] == why
            words.append(why)
            said.append(one)
        return said

    words: list[str | None] = []
    always = "Done, but not checked: its checks passed before this run too"
    first = once()
    assert first[:2] == [None, None]
    assert str(first[2]).startswith(always)
    engine.writes = False
    file, command, state_ = map(str, once())
    old = "Not checked: answer.txt is still the one from an earlier run. This run did not write it."
    assert file == old
    assert command == f"{old} The check itself passes. Does the result count?"
    assert state_.startswith(always)
    assert words == [None, None, "passed_before", "left_over", "left_over", "passed_before"]


def test_HD07_a_single_task_whose_checks_passed_before_it_is_not_shown_as_proven(
    local: TestClient, home: Home, engines: dict[str, Engine], workspace: Path
) -> None:
    """If one of the checks failed before and passes now, it is."""

    class Writer(FakeEngine):
        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            (request.cwd / "answer.txt").write_text("dinner", "utf-8")
            async for event in super().run(request):
                yield event

    always = {"kind": "command", "argv": [sys.executable, "-c", "pass"]}
    made = {"kind": "file", "path": "answer.txt"}
    form = {"workspace": str(workspace), "access": "workspace_write", "every": None}
    seen = []
    for engine, checks in ((FakeEngine(), [always]), (Writer(), [always, made])):
        engines["fake"] = engine
        task = add(local, **form, goal=f"Do {len(checks)}", checks=checks)
        asyncio.run(tick.tick(home, engines))
        detail = local.get(f"/api/tasks/{task}").json()
        assert (detail["status"], detail["parent_id"]) == ("done", None)
        whys = [c["why"] for c in detail["checks"]]
        seen.append((detail["not_checked_why"], detail["not_checked"] is None, whys))
    assert seen == [("passed_before", False, ["passed_before"]), (None, True, [None, None])]


def proposal(home: Home, client: TestClient, workspace: Path) -> str:
    chat = post(client, "/api/chats", {"engine": "fake"}).json()["id"]
    context = ToolContext("run_x", home.owner, workspace, "read_only", chat_id=chat)
    (tool,) = [t for t in control_tools(EngineControls(home)) if t.name == "schedule"]
    tool.handler(context, {"action": "propose", "goal": "Look at the news", "when": "day 8am"})
    return str(next(iter(rows(client))))


def test_HP04_a_proposal_shows_what_the_yes_covers(
    local: TestClient, home: Home, workspace: Path
) -> None:
    task = proposal(home, local, workspace)
    row = rows(local)[task]
    assert row["state"] == "proposed"
    assert group(local, task) == "needs_you"
    (asked,) = row["requests"]
    shown = "\n".join(asked["lines"])
    for said in (
        "A new schedule: Look at the news",
        "every day at 08:00",
        "next:",
        "Engine: fake",
        "Access: read only",
        "Done when:",
        "What a run uses is not known yet.",
    ):
        assert said in shown, said
    assert shown.count("next:") == 3
    (on_task,) = local.get(f"/api/tasks/{task}").json()["approvals"]
    assert on_task["lines"] == asked["lines"]

    assert post(local, f"/api/approvals/{asked['id']}", {"yes": True}).status_code == 200
    assert rows(local)[task]["state"] == "on"


def test_HW02_a_hosted_server_runs_no_commands_and_shows_only_ones_own(person: People) -> None:
    ann, ben = person("ann"), person("ben")
    form = {"goal": "ann-only-goal", "every": "day 9am", "tz": "UTC"}
    job = post(ann, "/api/tasks", form | {"run": ["python x.py"]})
    assert job.status_code == 403
    look = {"kind": "command", "argv": ["x"]}
    assert post(ann, "/api/tasks", form | {"watch": look}).status_code == 403

    made = post(ann, "/api/tasks", form | {"engine": "native"}).json()["id"]
    assert post(ann, f"/api/schedules/{made}/edit", {"watch": look}).status_code == 403
    assert [r["folder"] for r in ann.get("/api/schedules").json()] == [None]
    assert ben.get("/api/schedules").json() == []
    assert ben.get(f"/api/schedules/{made}").status_code == 404
    for act in ("pause", "resume", "run", "remove"):
        assert post(ben, f"/api/schedules/{made}/{act}").status_code == 404
    assert post(ben, f"/api/schedules/{made}/edit", {"every": "day 1am"}).status_code == 404


def test_HP02_a_job_is_changed_only_as_it_was_shown(
    local: TestClient, home: Home, workspace: Path
) -> None:
    (workspace / "one.py").write_text("print('one')\n", "utf-8")
    (workspace / "two.py").write_text("print('two')\n", "utf-8")
    python = f'"{sys.executable}"'
    task = add(local, run=[f"{python} one.py"])
    before = rows(local)[task]["job"]
    assert before["commands"][0].endswith("one.py")

    wanted = {"run": [f"{python} two.py"], "tell": "change"}
    shown = post(local, f"/api/schedules/{task}/job/preview", wanted).json()
    assert shown["commands"][0].endswith("two.py")
    assert [(s["name"], s["changed"]) for s in shown["scripts"]] == [("two.py", True)]
    assert "print('two')" in shown["scripts"][0]["text"]
    assert rows(local)[task]["job"] == before

    again = post(local, f"/api/schedules/{task}/job", wanted | {"seen": "something else"})
    assert again.status_code == 409
    (workspace / "two.py").write_text("print('other')\n", "utf-8")
    stale = post(local, f"/api/schedules/{task}/job", wanted | {"seen": shown["seen"]})
    assert stale.status_code == 409
    assert rows(local)[task]["job"] == before

    shown = post(local, f"/api/schedules/{task}/job/preview", wanted).json()
    done = post(local, f"/api/schedules/{task}/job", wanted | {"seen": shown["seen"]})
    assert done.status_code == 200, done.text
    assert rows(local)[task]["job"]["commands"] == shown["commands"]
    assert rows(local)[task]["job"]["tell"] == "change"
    # The line the page is given splits back into the same command.
    back = post(local, f"/api/schedules/{task}/job/preview", {"run": shown["commands"]}).json()
    assert back["commands"] == shown["commands"]


def test_HP09_the_page_gets_the_names_of_variables_and_never_a_value(
    local: TestClient,
    home: Home,
    engines: dict[str, Engine],
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    value = "value-that-must-not-show-9142"
    monkeypatch.setenv("REPORT_TOKEN", value)
    script = "import os, sys\nprint(os.environ['REPORT_TOKEN'])\nsys.exit(1)\n"
    (workspace / "job.py").write_text(script, "utf-8")
    task = add(local, run=[f'"{sys.executable}" job.py'], env=["REPORT_TOKEN"], tell="always")
    made = post(local, f"/api/schedules/{task}/run").json()["id"]
    asyncio.run(tick.tick(home, engines))
    assert local.get(f"/api/tasks/{made}").json()["status"] == "failed"
    assert rows(local)[task]["job"]["env"] == ["REPORT_TOKEN"]

    replies = [
        local.get(path).text
        for path in (
            "/api/schedules",
            f"/api/schedules/{task}",
            f"/api/tasks/{task}",
            f"/api/tasks/{made}",
            "/api/overview",
        )
    ]
    replies.append(post(local, f"/api/schedules/{task}/job/preview", {}).text)
    for bad in ({"env": [f"NAME={value}"]}, {"env": f"NAME={value}"}, {"envs": [value]}):
        replies.append(post(local, f"/api/schedules/{task}/job/preview", bad).text)
    replies.append(
        post(
            local, "/api/tasks", {"goal": "x", "run": ["x"], "env": [f"N={value}"], "tz": "UTC"}
        ).text
    )
    assert "REPORT_TOKEN" in "".join(replies)
    assert value not in "".join(replies)


def test_HW02_a_hosted_server_changes_no_job(person: People) -> None:
    ann = person("ann")
    form = {"goal": "Look", "every": "day 9am", "tz": "UTC", "engine": "native"}
    made = post(ann, "/api/tasks", form).json()["id"]
    for path in ("job/preview", "job"):
        body = {"run": ["x"]} | ({"seen": "x"} if path == "job" else {})
        assert post(ann, f"/api/schedules/{made}/{path}", body).status_code == 403
