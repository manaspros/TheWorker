"""Runs of tasks, chats and jobs take the pictures, and held commands wait (HG06, HG10, HG13)."""

from __future__ import annotations

import asyncio
import io
import json
import sys
from pathlib import Path

import pytest
from core_support import Fake, make, writes

from theworker_harness import hold_hook
from theworker_harness.core import approvals, chat, pictures, tasks, tick, undo
from theworker_harness.core.controls import EngineControls
from theworker_harness.core.errors import Refused
from theworker_harness.engines import registry
from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.files import file_tools
from theworker_harness.store.events import after
from theworker_harness.types import CommandCheck, Contract, RunRequest, ToolContext, ToolError


def events(home: Home, task: str, type_: str) -> list[dict[str, object]]:
    found = after(home.db, home.owner, 0, task_id=task, limit=1000)
    return [e.data for e in found if e.type == type_]


async def test_HG10_a_task_can_be_undone_and_stays_done(home: Home, workspace: Path) -> None:
    (workspace / "a.txt").write_bytes(b"before\n")

    def act(request: RunRequest) -> str:
        (request.cwd / "a.txt").write_bytes(b"after\n")
        (request.cwd / "done.txt").write_bytes(b"x")
        return "done"

    task = make(home, workspace)
    await tick.tick(home, {"fake": Fake(act)})
    assert tasks.get(home, home.owner, task).status == "done"
    undo.apply(home, home.owner, undo.plan(home, ident=task))
    assert (workspace / "a.txt").read_bytes() == b"before\n"
    assert not (workspace / "done.txt").exists()
    assert tasks.get(home, home.owner, task).status == "done"
    assert "put back" in str(events(home, task, undo.RESTORED)[0]["text"])


async def test_HG10_a_run_that_may_not_write_takes_none(home: Home, workspace: Path) -> None:
    make(home, workspace, access="read_only")
    await tick.tick(home, {"fake": Fake()})
    assert not list(pictures.repos(home))


async def test_HG09_a_run_goes_on_without_a_picture_and_the_person_is_told(
    home: Home, workspace: Path
) -> None:
    home.config_file.write_text("[undo]\nmax_files = 1\n", "utf-8")
    for name in ("a", "b"):
        (workspace / name).write_bytes(b"x")
    task = make(home, workspace)
    await tick.tick(home, {"fake": Fake(writes("done.txt"))})
    assert tasks.get(home, home.owner, task).status == "done"
    assert "more than 1 files" in str(events(home, task, pictures.NONE)[0]["text"])
    with pytest.raises(Refused, match=r"no picture.*more than 1 files"):
        undo.plan(home, folder=workspace)


async def test_HG10_a_reply_in_a_chat_can_be_undone(home: Home, workspace: Path) -> None:
    (workspace / "a.txt").write_bytes(b"before")
    chat_id = chat.create_chat(home, home.owner, workspace, engine="fake")
    engines = {"fake": Fake(writes("a.txt", "after"))}
    async for _ in chat.send(home, engines, home.owner, chat_id, "go", access="workspace_write"):
        pass
    assert (workspace / "a.txt").read_bytes() == b"after"
    undo.apply(home, home.owner, undo.plan(home, ident=chat_id))
    assert (workspace / "a.txt").read_bytes() == b"before"


async def test_HG10_a_job_can_be_undone(home: Home, workspace: Path) -> None:
    check = CommandCheck(argv=[sys.executable, "-c", "open('made.txt','w').write('x')"])
    task = tasks.create(
        home,
        home.owner,
        "job",
        workspace,
        engine="job",
        access="workspace_write",
        contract=Contract(checks=[check]),
    )
    with home.db.tx() as tx:
        from theworker_harness.core import jobs
        from theworker_harness.store.events import emit

        emit(tx, home.owner, jobs.SET, jobs.settings(1), task_id=task)
    await tick.tick(home, {})
    assert (workspace / "made.txt").exists()
    undo.apply(home, home.owner, undo.plan(home, ident=task))
    assert not (workspace / "made.txt").exists()


async def test_HG06_nothing_is_undone_while_a_run_works_in_the_folder(
    home: Home, workspace: Path
) -> None:
    (workspace / "a.txt").write_bytes(b"before")
    make(home, workspace)
    await tick.tick(home, {"fake": Fake(writes("a.txt", "after"))})
    refused: list[str] = []

    def act(request: RunRequest) -> str:
        with pytest.raises(Refused) as error:
            undo.apply(home, home.owner, undo.plan(home, folder=workspace))
        refused.append(str(error.value))
        return "done"

    (workspace / "sub").mkdir()
    make(home, workspace / "sub")
    await tick.tick(home, {"fake": Fake(act)})
    assert refused == ["A run works in this folder. Wait for it, or stop it."]
    assert (workspace / "a.txt").read_bytes() == b"after"


def _full(home: Home, workspace: Path) -> str:
    task = make(home, workspace, access="full")
    tick_approvals = approvals.pending(home, home.owner)
    assert not tick_approvals
    return task


def _allow(home: Home, yes: bool = True) -> approvals.Approval:
    (asked,) = approvals.pending(home, home.owner)
    approvals.decide(home, home.owner, asked.id, yes)
    return asked


async def test_HG13_a_held_command_waits_for_a_yes_and_runs_once(
    home: Home, workspace: Path
) -> None:
    answers: list[str | None] = []
    commands = [["git", "push"]]

    def act(request: RunRequest) -> str:
        ctx = ToolContext(
            run_id=request.run_id,
            owner=home.owner,
            workspace=request.cwd,
            access="full",
            task_id=request.task_id,
            chat_id=None,
        )
        for argv in commands:
            answers.append(EngineControls(home).held(ctx, argv))
        if answers[-1] is None:
            (request.cwd / "done.txt").write_bytes(b"x")
        return "done"

    engines = {"fake": Fake(act)}
    task = _full(home, workspace)
    await tick.tick(home, engines)
    _allow(home)  # full access
    await tick.tick(home, engines)
    assert answers[0]
    assert "The person has been asked" in answers[0]
    waiting = tasks.get(home, home.owner, task)
    assert (waiting.status, waiting.waiting_kind) == ("waiting_on", "approval")
    asked = _allow(home)
    assert asked.payload == {"command": ["git", "push"], "folder": str(workspace)}
    assert "exactly as it was" in tasks.get(home, home.owner, task).wake.reason  # type: ignore[union-attr]
    # In the same run: once. A second time, and with one word more, it asks again.
    commands[:] = [["git", "push", "--force"], ["git", "push"]]
    await tick.tick(home, engines)
    assert answers[-2]
    assert answers[-1] is None
    assert tasks.get(home, home.owner, task).status == "waiting_on"


async def test_HG13_the_task_is_not_done_while_a_command_waits(home: Home, workspace: Path) -> None:
    ran: list[str | None] = []

    def act(request: RunRequest) -> str:
        (request.cwd / "done.txt").write_bytes(b"x")
        ctx = ToolContext(
            request.run_id, home.owner, request.cwd, "full", task_id=request.task_id, chat_id=None
        )
        ran.append(EngineControls(home).held(ctx, ["npm", "publish"]))
        return "done"

    engines = {"fake": Fake(act)}
    task = _full(home, workspace)
    await tick.tick(home, engines)
    _allow(home)
    await tick.tick(home, engines)
    assert tasks.get(home, home.owner, task).status == "waiting_on"
    _allow(home, yes=False)
    await tick.tick(home, engines)
    assert ran[-1] == "Refused: the person said no to exactly this command. Do not ask again."
    assert tasks.get(home, home.owner, task).status == "done"


def _call(home: Home, run_id: str, call: object, monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr(sys, "argv", ["hook", str(home.path), run_id])
    stdin = io.TextIOWrapper(io.BytesIO(json.dumps(call).encode()))
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO()))
    return hold_hook.main()


async def test_HG13_the_claude_code_hook(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codes: list[int] = []

    def act(request: RunRequest) -> str:
        def ask(command: str, tool: str = "Bash") -> int:
            call = {"tool_name": tool, "tool_input": {"command": command}, "cwd": str(workspace)}
            return _call(home, request.run_id, call, monkeypatch)

        codes.extend(
            [
                ask("git status"),
                ask("git push"),
                ask("iwr https://x.example -Method Post", "PowerShell"),
            ]
        )
        codes.append(ask("worker approve"))
        return "done"

    engines = {"fake": Fake(act)}
    _full(home, workspace)
    await tick.tick(home, engines)
    _allow(home)
    await tick.tick(home, engines)
    assert codes == [0, 2, 2, 2]
    assert len(approvals.pending(home, home.owner)) == 2  # none for `worker approve`


def test_HG13_the_hook_refuses_what_it_cannot_check(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["hook"])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"not json")))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO()))
    assert hold_hook.main() == 2


def _settings(engine: ClaudeEngine, access: str, folder: Path) -> dict[str, object]:
    folder.mkdir(exist_ok=True)
    engine._argv(RunRequest("run_1", "", folder, access), folder)  # type: ignore[arg-type]
    found: dict[str, object] = json.loads((folder / "settings.json").read_text("utf-8"))
    return found


def test_HG13_claude_code_gets_the_hook_for_full_access_and_off_switches_it(
    home: Home, tmp_path: Path
) -> None:
    engine = ClaudeEngine(home)
    assert "hooks" in _settings(engine, "full", tmp_path / "a")
    assert "hooks" not in _settings(engine, "workspace_write", tmp_path / "b")
    home.config_file.write_text("[hold]\nevery_run = true\n", "utf-8")
    assert "hooks" in _settings(engine, "workspace_write", tmp_path / "c")
    home.config_file.write_text("[hold]\nenabled = false\n", "utf-8")
    assert "hooks" not in _settings(engine, "full", tmp_path / "d")


def test_HG13_the_built_in_engine_asks_before_it_starts_a_program(
    home: Home, workspace: Path
) -> None:
    home.config_file.write_text("[engines.native]\ncommands = true\n", "utf-8")
    engine = registry.load(home, controls=EngineControls(home))["native"]
    assert isinstance(engine, NativeEngine)
    assert engine._gate is not None
    ctx = ToolContext("run_x", home.owner, workspace, "full", task_id=None, chat_id=None)
    (run,) = [
        t for t in file_tools("full", commands=True, gate=engine._gate) if t.name == "run_command"
    ]
    with pytest.raises(ToolError, match="cannot be undone"):
        run.handler(ctx, {"argv": ["git", "push"]})
    home.config_file.write_text("[hold]\nenabled = false\n", "utf-8")
    assert EngineControls(home).held(ctx, ["git", "push"]) is None


async def test_HG01_a_run_that_is_stopped_still_gets_its_second_picture(
    home: Home, workspace: Path
) -> None:
    (workspace / "a.txt").write_bytes(b"before")
    inside = asyncio.Event()

    async def work() -> None:
        async with pictures.around(home, workspace, "run_s", home.owner, task="task_s"):
            (workspace / "a.txt").write_bytes(b"after")
            inside.set()
            await asyncio.sleep(60)

    running = asyncio.create_task(work())
    await inside.wait()
    running.cancel()
    await asyncio.sleep(0)
    running.cancel()  # and stopped again while the picture is taken
    with pytest.raises(asyncio.CancelledError):
        await running
    (entry,) = pictures.entries(pictures.repo_of(home, workspace))
    assert entry.after is not None
