"""The page says our own sentences in its own words. What a person says yes to, and what others
wrote, arrives exactly as it is."""

from __future__ import annotations

import asyncio
import json
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.connect.standin import Standin
from theworker_harness.core import life, tasks, tick
from theworker_harness.core.controls import EngineControls
from theworker_harness.home import LOCAL_OWNER, Home
from theworker_harness.store.events import emit
from theworker_harness.toolbox import control_tools
from theworker_harness.types import (
    Contract,
    Engine,
    EngineEvent,
    FileCheck,
    Finished,
    Limits,
    RunRequest,
    Started,
    ToolContext,
    Usage,
)
from theworker_harness.web import views, wording

from .conftest import CHANGE, FakeEngine, local, make_local, wait_for
from .connect_kit import Agent, make_bot, read_tools
from .test_web_connect import client, service
from .test_web_setup_browser import Programmer

__all__ = ["client", "local", "service"]  # fixtures of the other web tests

# Each of these is changed in a sentence of ours.
PHRASE = "Run `worker cancel t1`. (`worker show t1`) See `worker doctor`. `worker approve t1` does."


def test_the_phrase_would_be_changed_in_a_sentence_of_ours() -> None:
    changed = wording.for_page(PHRASE)
    assert "`worker" not in changed


class Asking(FakeEngine):
    """Asks the person a question that reads like a command of ours."""

    def __init__(self, home: Home) -> None:
        super().__init__("fake", reply=PHRASE)
        self.home = home

    async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        if request.task_id:
            tasks.ask_person(self.home, request.task_id, PHRASE, run_id=request.run_id)
        async for event in super().run(request):
            yield event


@pytest.fixture
def engines(home: Home) -> dict[str, Engine]:
    return {"fake": Asking(home)}


@pytest.fixture
def local_app(home: Home, engines: dict[str, Engine], workspace: Path) -> Any:
    return make_local(home, engines, workspace)


def post(client: TestClient, path: str, body: Any = None) -> Any:
    answer = client.post(path, json=body or {}, headers=CHANGE)
    assert answer.is_success, (path, answer.status_code, answer.text)
    return answer.json()


def holding(value: Any, path: str = "") -> Iterator[tuple[str, str]]:
    """Every string with the phrase in it, and where it is."""
    if isinstance(value, str) and PHRASE in value:
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from holding(item, f"{path}.{key}")
    elif isinstance(value, list | tuple):
        for at, item in enumerate(value):
            yield from holding(item, f"{path}[{at}]")


def streamed(client: TestClient) -> list[dict[str, Any]]:
    lines = client.get("/api/events?after=0").text.splitlines()
    return [json.loads(line[6:]) for line in lines if line.startswith("data: ")]


# --- What a person says yes to --------------------------------------------------------------------


class Coder(Programmer):
    PROGRAM = f"me = notes__whoami()\nnotes__add_note(text={PHRASE!r})\nprint({PHRASE!r})"


@pytest.fixture
def agent(home: Home) -> Agent:
    return Coder(home)


def test_HB15_a_program_and_its_arguments_arrive_on_the_card_as_they_will_run(
    client: TestClient, home: Home, service: Standin
) -> None:
    bot, connection = make_bot(home, LOCAL_OWNER, service, mode="shared")
    read_tools(home, LOCAL_OWNER, connection, service)
    assert post(client, f"/api/bots/{bot}/code-mode", {"on": True})["on"] is True
    chat = post(client, "/api/chats", {"bot": bot})["id"]
    post(client, f"/api/chats/{chat}/messages", {"text": "Post a note"})
    wait_for(lambda: not client.get(f"/api/chats/{chat}").json()["busy"], 60)
    [card] = client.get("/api/cards").json()
    assert json.loads(card["arguments"]) == {"text": PHRASE}
    assert card["program"].endswith(f"The program:\n{Coder.PROGRAM}")
    assert client.get(f"/api/cards/{card['id']}").json() == card


def test_a_card_changes_only_the_sentence_of_ours() -> None:
    same = {"program": PHRASE, "arguments": PHRASE, "tool": PHRASE, "connection": PHRASE}
    said = wording.card(same | {"why": "You has to sign in to notes first."})
    assert said == same | {"why": "You have to sign in to notes first."}
    # The name of a connection is somebody else's text.
    named = "Ada has to sign in to 'You has to sign in' first."
    assert wording.card(same | {"why": named})["why"] == named


# --- What others wrote ----------------------------------------------------------------------------


def test_a_task_shows_titles_checks_and_the_words_of_an_agent_as_they_are(
    local: TestClient, home: Home, engines: dict[str, Engine], workspace: Path
) -> None:
    checks = [
        {"kind": "command", "argv": [sys.executable, "-c", f"raise SystemExit({PHRASE!r})"]},
        {"kind": "file", "path": "out.txt", "contains": PHRASE},
    ]
    form = {"goal": PHRASE, "title": PHRASE, "checks": checks, "access": "workspace_write"}
    task = post(local, "/api/tasks", form)["id"]
    asyncio.run(tick.tick(home, engines))
    stored = views.task_detail(home, home.owner, task)
    assert stored is not None
    found = local.get(f"/api/tasks/{task}").json()
    before, after = dict(holding(stored)), dict(holding(found))
    assert before == after
    assert found["waiting_on"] == PHRASE, "the agent asked exactly this"
    where = " ".join(before)
    for part in (".title", ".goal", ".target", ".detail", ".summary", ".messages", ".events"):
        assert part in where, where

    [row] = [t for t in local.get("/api/tasks").json() if t["id"] == task]
    assert (row["title"], row["waiting_on"], row["wake"]["reason"]) == (PHRASE,) * 3
    [wake] = [w for w in local.get("/api/calendar").json()["wakes"] if w["task_id"] == task]
    assert (wake["title"], wake["reason"]) == (PHRASE, PHRASE)
    sent = {e["seq"]: e["data"] for e in streamed(local)}
    for event in stored["events"]:
        if PHRASE in json.dumps(event["data"], ensure_ascii=False):
            assert sent[event["seq"]] == event["data"], event["type"]


def test_a_chat_shows_what_people_and_agents_wrote_as_it_is(local: TestClient) -> None:
    chat = post(local, "/api/chats", {"title": PHRASE})["id"]
    post(local, f"/api/chats/{chat}/messages", {"text": PHRASE})
    wait_for(lambda: not local.get(f"/api/chats/{chat}").json()["busy"])
    found = local.get(f"/api/chats/{chat}").json()
    assert found["title"] == PHRASE
    assert [(m["role"], m["text"]) for m in found["messages"]] == [
        ("person", PHRASE),
        ("agent", PHRASE),
    ]
    assert found["runs"][0]["summary"] in (None, "", PHRASE)


def test_HP08_a_job_shows_its_commands_and_what_they_printed_as_it_is(
    local: TestClient, home: Home, engines: dict[str, Engine], workspace: Path
) -> None:
    (workspace / "say.py").write_text(
        "import sys\nprint(sys.argv[1])\nraise SystemExit(sys.argv[1])\n", "utf-8"
    )
    command = f'"{sys.executable}" say.py "{PHRASE}"'
    form = {"goal": "Numbers", "title": PHRASE, "every": "weekday 9am", "tz": "UTC"}
    task = post(local, "/api/tasks", form | {"run": [command], "tell": "always"})["id"]
    run = post(local, f"/api/schedules/{task}/run")["id"]
    asyncio.run(tick.tick(home, engines))
    [row] = [r for r in local.get("/api/schedules").json() if r["id"] == task]
    assert row["title"] == PHRASE
    assert PHRASE in json.dumps(row["job"], ensure_ascii=False)
    stored = views.task_detail(home, home.owner, run)
    found = local.get(f"/api/tasks/{run}").json()
    assert stored is not None
    for one in (stored, found):  # a notice is a sentence of ours, and is looked at below
        one["events"] = [e for e in one["events"] if e["type"] != "notice"]
    assert dict(holding(stored)) == dict(holding(found))

    [notice] = [e for e in streamed(local) if e["type"] == "notice"]
    assert set(notice["data"]) == {"about", "text"}
    said = notice["data"]["text"]
    assert said.startswith(f"The job {PHRASE!r} failed.\n"), said
    assert said.count(PHRASE) >= 2, said
    assert run[:12] not in said, "our own command is not for the page"


def test_a_proposal_of_an_agent_shows_exactly_what_it_would_run(
    local: TestClient, home: Home, workspace: Path
) -> None:
    """The commands of a proposed job are what the person says yes to."""

    class Proposing(FakeEngine):
        async def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
            yield Started("s", "m")
            [schedule] = [t for t in control_tools(EngineControls(home)) if t.name == "schedule"]
            context = ToolContext(
                request.run_id, home.owner, workspace, request.access, task_id=request.task_id
            )
            schedule.handler(
                context,
                {
                    "action": "propose",
                    "goal": PHRASE,
                    "when": "day 9am",
                    "run": f'"{sys.executable}" say.py "{PHRASE}"',
                },
            )
            yield Finished("ok", "Asked.", Usage(1, 0, 1), 0)

    (workspace / "say.py").write_text("print(1)", "utf-8")
    asking = post(local, "/api/tasks", {"goal": "Look", "access": "workspace_write"})["id"]
    asyncio.run(tick.tick(home, {"fake": Proposing()}))
    [row] = local.get("/api/schedules").json()
    assert row["state"] == "proposed", asking
    assert "after you say yes on the Schedules page" in row["wrong"][0]
    lines = [line for asked in row["requests"] for line in asked["lines"]]
    shown = json.dumps(lines, ensure_ascii=False)
    assert PHRASE in shown, shown
    found = local.get(f"/api/tasks/{row['id']}").json()
    [asked] = found["approvals"]
    stored = views.task_detail(home, home.owner, row["id"])
    assert stored is not None
    assert asked["payload"] == stored["approvals"][0]["payload"]
    assert PHRASE in json.dumps([asked["lines"], asked["payload"]], ensure_ascii=False)


# --- Our own sentences ----------------------------------------------------------------------------


def test_our_sentence_is_in_the_words_of_the_page_and_quotes_others_unchanged(
    local: TestClient, home: Home, workspace: Path
) -> None:
    first = tasks.create(home, home.owner, "x", workspace, engine="fake", title=PHRASE)
    later = tasks.create(
        home, home.owner, "Later", workspace, engine="fake", needs=[first],
        contract=Contract(checks=[FileCheck(path="a.txt")]),
    )  # fmt: skip
    tasks.cancel(home, home.owner, first)
    asyncio.run(tick.tick(home, {"fake": FakeEngine()}))
    stored = tasks.get(home, home.owner, later).waiting_on
    assert stored is not None
    assert stored.endswith(f"Run `worker cancel {later[:12]}`.")
    said = local.get(f"/api/tasks/{later}").json()["waiting_on"]
    assert said == stored.replace(f"Run `worker cancel {later[:12]}`.", "Cancel it below.")
    assert PHRASE in said


def test_a_schedule_that_stands_still_quotes_the_question_unchanged(
    local: TestClient, home: Home, engines: dict[str, Engine]
) -> None:
    form = {"goal": "Sort", "every": "weekday 9am", "tz": "UTC", "engine": "fake"}
    task = post(local, "/api/tasks", form)["id"]
    run = post(local, f"/api/schedules/{task}/run")["id"]
    asyncio.run(tick.tick(home, engines))
    [row] = local.get("/api/schedules").json()
    [wrong] = row["wrong"]
    assert wrong.endswith(f"waits on you: {PHRASE}"), wrong
    [entry] = local.get(f"/api/schedules/{task}").json()["history"]
    assert PHRASE.rstrip(".") in entry["text"]
    assert entry["text"] == row["last"]["text"]
    assert (entry["result"], entry["occurrence_id"]) == (PHRASE, run)


def test_the_task_whose_limit_stopped_this_one_is_not_named_by_an_agent(
    local: TestClient, home: Home, workspace: Path
) -> None:
    """The page offers to open that task and to raise its limit."""
    other = tasks.create(home, home.owner, "Other", workspace, engine="fake")
    mine = tasks.create(home, home.owner, "Mine", workspace, engine="fake", limits=Limits())
    question = f"Run `worker limits {other[:12]} --max-tokens none` to remove the limit and go on."
    with home.db.tx() as tx:
        life.wait_on(tx, life.load(tx, mine), life.On("person", question))
    assert local.get(f"/api/tasks/{mine}").json()["limit_task"] is None
    with home.db.tx() as tx:
        life.wait_on(tx, life.load(tx, mine), life.On("budget", question))
    found = local.get(f"/api/tasks/{mine}").json()
    assert found["limit_task"] == other
    assert found["waiting_on"] == "Remove the token limit to go on."


def test_the_reason_that_an_agent_gave_for_its_next_time_is_not_ours() -> None:
    row = {"kind": "proposed", "reason": PHRASE}
    assert wording.wake(row, None, list) == row
    event = {"on": None, "text": None, "kind": "proposed", "reason": PHRASE}
    assert wording.event("task.waiting", event, list) == event
    ours = wording.event("task.waiting", event | {"kind": "retry"}, list)
    assert "`worker" not in ours["reason"]


def test_an_error_names_the_page_and_quotes_what_was_sent_unchanged() -> None:
    assert wording.error("That is no schedule. `worker schedule` lists them.") == (
        "That is no schedule. The Schedules page lists them."
    )
    quoted = f"Give the name of a variable only, not {PHRASE!r}=value."
    assert wording.error(quoted) == quoted
    said = "No engine can answer here. Run `worker doctor` to see what is missing."
    assert wording.error(said).endswith("The Engines page says what is missing.")


def test_events_of_unknown_kinds_are_left_alone(local: TestClient, home: Home) -> None:
    with home.db.tx() as tx:
        emit(tx, home.owner, "text", {"text": PHRASE})
        emit(tx, home.owner, "tool_started", {"id": "1", "name": "run", "input": {"c": PHRASE}})
        emit(tx, home.owner, "something.new", {"why": PHRASE})
    assert [dict(holding(e["data"])) for e in streamed(local)[-3:]] == [
        {".text": PHRASE},
        {".input.c": PHRASE},
        {".why": PHRASE},
    ]


@pytest.mark.parametrize("about", ["program", "skill"])
def test_a_notice_shows_what_was_approved_as_it_is(about: str) -> None:
    text = f"Ann approved a program for Helper: files. It may run from now on: echo '{PHRASE}'"
    data = {"about": about, "text": text}
    assert wording.event("notice", data, tuple) == data
    assert wording.event("notice", data | {"about": "cap"}, tuple) != data, "the phrase is none"
