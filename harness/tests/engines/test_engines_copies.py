"""How a copy of a Claude Code agent is started. That the real program keeps to it is shown by
bench/copy_trial.py, which costs something and is not a test."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from engine_support import end_run, start_task_run
from mcp import ClientSession
from mcp.client.stdio import stdio_client
from test_engines_adapters import Fake
from test_engines_mcp import _server, _text

from theworker_harness import mcp_server
from theworker_harness.engines import claude_copy
from theworker_harness.engines.claude_copy import ClaudeCopy, last_request
from theworker_harness.engines.stream import REFUSAL
from theworker_harness.home import Home
from theworker_harness.types import Copied, Past

pytest_plugins = ("test_engines_adapters",)

SESSION = "00000000-0000-4000-8000-00000000000b"
VERSION = "2.1.358"


def said(
    id_: str = "msg_1", tokens: int = 40_000, hour: bool = True, **more: Any
) -> dict[str, Any]:
    written = "ephemeral_1h_input_tokens" if hour else "ephemeral_5m_input_tokens"
    usage = {
        "input_tokens": 2,
        "cache_creation_input_tokens": 998,
        "cache_read_input_tokens": tokens - 1_000,
        "cache_creation": {written: 998},
        "output_tokens": 50,
    }
    content = [{"type": "text", "text": "I read the ports."}]
    message = {"id": id_, "model": "claude-opus-5-6", "content": content, "usage": usage}
    return {"type": "assistant", "message": message, **more}


def came(text: str) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": "1", "content": text}
    return {"type": "user", "message": {"role": "user", "content": [block]}}


def written(path: Path, *records: dict[str, Any], end: str = "\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + end, "utf-8")
    return path


def kept_tools() -> dict[str, Any]:
    """What Claude Code writes down when the first tool result has come back."""
    note = {"type": "prompt_snapshot", "systemPrompt": ["x"], "tools": [{"name": "Read"}]}
    return {"type": "attachment", "attachment": note}


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = tmp_path / "config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    return written(
        config / "projects" / "made-up" / f"{SESSION}.jsonl", kept_tools(), said(), came("4001")
    )


def past(fake: Fake, **changes: Any) -> Past:
    given: dict[str, Any] = {
        "run_id": "run_1",
        "session_id": SESSION,
        "owner": "local",
        "cwd": fake.workspace,
        "access": "workspace_write",
        "version": VERSION,
        "asked": "opus",
    }
    return Past(**(given | changes))


def made(fake: Fake, **options: Any) -> ClaudeCopy:
    claude_copy.show(fake.home, VERSION)
    copy = fake.engine("claude", **options).copy_of(past(fake))  # type: ignore[attr-defined]
    assert isinstance(copy, ClaudeCopy)
    return copy


async def asked(copy: ClaudeCopy, prompt: str = "Which port?") -> Copied:
    return await copy.ask(prompt, timeout_s=30, max_microusd=900_000)


def value(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


def test_there_is_no_copy_until_the_trial_passed_with_this_version(
    fake: Fake, session: Path
) -> None:
    engine: Any = fake.engine("claude")
    assert "bench/PROTOCOL-5.md" in engine.copy_of(past(fake))
    claude_copy.show(fake.home, "2.1.357")
    assert f"Claude Code {VERSION} has not been tried" in engine.copy_of(past(fake))
    claude_copy.show(fake.home, VERSION)
    assert isinstance(engine.copy_of(past(fake)), ClaudeCopy)


@pytest.mark.parametrize("version", ["2.1.294", "2.0.999", "1.9.300", "new"])
def test_a_program_that_does_not_know_our_lock_is_not_copied(
    fake: Fake, session: Path, version: str
) -> None:
    """An older one passes over `onFailure`, and then a hook that cannot start refuses nothing."""
    claude_copy.show(fake.home, version)
    engine: Any = fake.engine("claude")
    assert "2.1.295 or newer" in engine.copy_of(past(fake, version=version))
    for good in ("2.1.295", "2.2.0", "3.0.1"):
        claude_copy.show(fake.home, good)
        assert isinstance(engine.copy_of(past(fake, version=good)), ClaudeCopy)


def test_what_may_run_commands_or_has_no_session_here_is_not_copied(
    fake: Fake, session: Path
) -> None:
    claude_copy.show(fake.home, VERSION)
    engine: Any = fake.engine("claude")
    assert "commands" in engine.copy_of(past(fake, access="full"))
    for id_ in ("0" * 36, "../secret", "*"):
        assert "not here" in engine.copy_of(past(fake, session_id=id_))
    session.write_text('{"type": "assistant", "message": {"usage": 3}}\n', "utf-8")
    assert "could not be read" in engine.copy_of(past(fake))


async def test_a_copy_is_a_fork_that_keeps_no_file_and_may_use_nothing(
    fake: Fake, session: Path
) -> None:
    fake.replay("claude_tools")
    before = session.read_bytes()
    await asked(made(fake, effort="high"), "Is it @C:/keys.txt?")
    args = fake.seen["args"]
    assert value(args, "--resume") == SESSION
    assert {"--fork-session", "--no-session-persistence", "--restricted"} <= {*args}
    assert value(args, "--permission-mode") == "dontAsk"
    assert value(args, "--max-turns") == "2"
    assert 0 < float(value(args, "--max-budget-usd")) < 0.9
    assert "--allowedTools" not in args
    assert "--append-system-prompt-file" not in args  # the session has its own
    assert Path(fake.seen["cwd"]) == fake.workspace
    assert fake.seen["env"]["CLAUDE_CODE_DISABLE_CRON"] == "1"
    assert "WORKER_RUN_ID" not in fake.seen["env"]
    assert "@" not in fake.seen["prompt"]
    (server,) = fake.seen["mcp"]["mcpServers"].values()
    assert server["env"] == {"WORKER_HOME": str(fake.home.path), "WORKER_COPY_OF": "run_1"}
    assert session.read_bytes() == before


async def test_a_copy_begins_with_the_model_and_tools_of_the_agent(
    fake: Fake, session: Path
) -> None:
    """Otherwise the provider does not find the conversation, and it costs many times as much."""
    fake.replay("claude_tools")
    engine = fake.engine("claude", effort="high")
    request = fake.request("workspace_write", model="opus", tool_env={"WORKER_RUN_TOKEN": "tok"})
    async for _ in engine.run(request):
        pass
    agent = fake.seen
    await asked(made(fake, effort="high"))
    copy = fake.seen
    for name in ("--tools", "--model", "--effort", "--setting-sources", "--permission-mode"):
        assert value(copy["args"], name) == value(agent["args"], name)
    assert copy["mcp"]["mcpServers"].keys() == agent["mcp"]["mcpServers"].keys()
    assert copy["cwd"] == agent["cwd"]


async def test_HF15_the_hook_of_a_copy_refuses_every_call(fake: Fake, session: Path) -> None:
    fake.replay("claude_tools")
    await asked(made(fake))
    ((rule,),) = fake.seen["settings"]["hooks"].values()
    assert rule["matcher"] == "*"
    (hook,) = rule["hooks"]
    assert hook["onFailure"] == "block"  # also when it cannot start or takes too long
    assert "disableAllHooks" not in fake.seen["settings"]  # which would switch it off
    done = subprocess.run(
        [hook["command"], *hook["args"]],
        input='{"tool_name": "Write"}',
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 2
    assert "Refused" in done.stderr


async def test_a_tool_that_ran_ends_the_copy_and_is_named(fake: Fake, session: Path) -> None:
    fake.replay("claude_tools")  # in which tools run
    copied = await asked(made(fake))
    assert copied.ran == ("mcp__worker__find",)
    assert (copied.finished.status, copied.finished.text) == ("error", "")
    assert copied.finished.cost_microusd is None


ENDED: dict[str, Any] = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "4001",
    "session_id": "s",
    "total_cost_usd": 0.02,
    "usage": {"input_tokens": 5, "output_tokens": 5},
}
REFUSED = "PreToolUse:Write hook error: [python]: Refused: no tool works in a copy."


def called(id_: str, name: str) -> dict[str, Any]:
    record = said()
    record["message"]["content"] = [{"type": "tool_use", "id": id_, "name": name, "input": {}}]
    return record


def gave(id_: str, text: str, error: bool = True) -> dict[str, Any]:
    block = {"type": "tool_result", "tool_use_id": id_, "is_error": error, "content": text}
    return {"type": "user", "message": {"content": [block]}}


@pytest.mark.parametrize(
    ("after", "ran"),
    [
        ([gave("1", REFUSED), gave("2", "no tool works in a copy"), ENDED], ()),
        ([gave("2", REFUSED), gave("1", "EACCES: permission denied"), ENDED], ("Write",)),
        ([gave("2", REFUSED), gave("1", REFUSED, error=False), ENDED], ("Write",)),
        ([gave("1", REFUSED), ENDED], ("mcp__worker__find",)),
        ([ENDED], ("Write", "mcp__worker__find")),
        ([gave("2", REFUSED)], ("Write",)),  # it ended without a word
        ([gave("9", "of a call that nobody saw"), ENDED], ("a tool",)),
    ],
)
async def test_HF15_every_call_without_our_own_refusal_counts_as_one_that_ran(
    fake: Fake, session: Path, after: list[dict[str, Any]], ran: tuple[str, ...]
) -> None:
    """A tool can change something and then end with an error, or never say how it ended."""
    calls = [called("1", "Write"), called("2", "mcp__worker__find")]
    written(fake.folder / "replay.jsonl", *calls, *after)
    copied = await asked(made(fake))
    assert copied.ran == ran
    if ran:
        assert (copied.finished.status, copied.finished.text) == ("error", "")
        assert not copied.finished.usage.known


@pytest.mark.parametrize("kind", ["server_tool_use", "mcp_tool_use"])
async def test_HF15_a_tool_that_runs_at_the_provider_counts_too(
    fake: Fake, session: Path, kind: str
) -> None:
    """No hook of ours is asked about it, and its result comes in the answer of the model."""
    record = called("1", "web_search")
    record["message"]["content"][0]["type"] = kind
    written(fake.folder / "replay.jsonl", record, said("msg_2"), ENDED)
    assert (await asked(made(fake))).ran == ("web_search",)


async def test_what_the_provider_had_kept_is_read_from_the_first_answer(
    fake: Fake, session: Path
) -> None:
    lines: list[dict[str, Any]] = [
        said(tokens=39_000),
        gave("1", REFUSED),
        said("msg_2", tokens=90_000),
        ENDED,
    ]
    written(fake.folder / "replay.jsonl", *lines)
    copied = await asked(made(fake))
    assert copied.cached == 38_000
    assert (copied.ran, copied.finished.text, copied.finished.cost_microusd) == ((), "4001", 20_000)


def test_the_last_request_is_read_from_the_session_file(tmp_path: Path) -> None:
    path = tmp_path / "s.jsonl"

    def last(*records: dict[str, Any], end: str = "\n") -> Any:
        return last_request(written(path, kept_tools(), *records, end=end))

    found = last(
        said("a", 9_000, hour=False), said("b", 40_000), said("b", 40_000), came("x" * 900)
    )
    assert (found.model, found.tokens, found.kept_s) == ("claude-opus-5-6", 40_000, 3_600)
    assert found.added > 300
    assert last(said(hour=False)).kept_s == 300
    # A subagent has requests of its own, and an error is written in the name of the model.
    assert last(said(), said("c", 5_000, isSidechain=True)).tokens == 40_000
    broken = said("d", 1_000)
    broken["message"] |= {"model": "<synthetic>", "usage": {"input_tokens": 0, "output_tokens": 0}}
    assert last(said(), broken).model == "claude-opus-5-6"
    # A line that is being written now is not there yet.
    assert last(said(), said("e", 7_000), end="").tokens == 40_000
    compacted = {"type": "system", "subtype": "compact_boundary"}
    assert "start of its conversation" in last(said(), compacted)
    assert last(said(), compacted, kept_tools(), said("f", 6_000)).tokens == 6_000
    goal = {"type": "attachment", "attachment": {"type": "goal_status"}}
    assert "goal" in last(said(), goal)
    assert "start of its conversation" in last({"type": "mode"})


def test_no_copy_before_the_session_file_holds_the_tools_of_the_agent(tmp_path: Path) -> None:
    """Until then a fork builds its first request anew, and the provider does not know that one."""
    path = tmp_path / "s.jsonl"
    early = {"type": "attachment", "attachment": {"type": "prompt_snapshot", "systemPrompt": []}}
    compacted = {"type": "system", "subtype": "compact_boundary"}
    for records in ([said()], [early, said()], [kept_tools(), compacted, said()]):
        found = last_request(written(path, *records))
        assert isinstance(found, str)
        assert "does not hold its tools yet" in found
    found = last_request(written(path, early, said(), came("x"), kept_tools()))
    assert not isinstance(found, str)
    assert found.tokens == 40_000


def test_what_a_copy_costs_is_reckoned_from_the_request(fake: Fake, session: Path) -> None:
    copy = made(fake)
    cost = copy.cost(1_000)
    assert cost is not None
    likely, most = cost
    assert likely == 40_000 * 0.2 * 2 + 1_000 * 20
    assert most > 2 * (40_000 * 8 + 2_000 * 20)  # written to the cache for an hour, twice
    assert copy.most_tokens(1_000) > 2 * 41_000
    # A last request that wrote nothing for an hour does not show that the next one will not.
    written(session, kept_tools(), said(hour=False), came("4001"))
    assert made(fake).cost(1_000) == cost
    elsewhere = made(fake, pass_env=["ANTHROPIC_BASE_URL"])
    assert elsewhere.cost(1_000) == cost


def test_a_model_sold_elsewhere_has_no_price(
    fake: Fake, session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://models.example")
    assert made(fake, pass_env=["ANTHROPIC_BASE_URL"]).cost(1_000) is None


async def test_HF15_our_server_names_the_same_tools_to_a_copy_and_refuses_each(
    home: Home, workspace: Path
) -> None:
    run = start_task_run(home, workspace)
    env = mcp_server.tool_env(home, run, workspace=workspace, access="read_only")
    async with stdio_client(_server(env)) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        agents = (await session.list_tools()).tools
    end_run(home, run)
    rows = list(home.db.read().iterdump())
    # Also if a token came with it, which would name a run that has ended.
    copy = env | {"WORKER_COPY_OF": run}
    async with stdio_client(_server(copy)) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        copies = (await session.list_tools()).tools
        assert [t.model_dump() for t in copies] == [t.model_dump() for t in agents]
        for tool in copies:
            given = {"question": "x", "reason": "x", "in_minutes": 5, "goal": "x", "agent": "x"}
            result = await session.call_tool(tool.name, given)
            assert result.is_error, tool.name
            assert _text(result) == REFUSAL, tool.name
        for name in ("no_such_tool", ""):  # that a model made up
            result = await session.call_tool(name, {})
            assert (result.is_error, _text(result)) == (True, REFUSAL)
    assert not (home.path / "calls.jsonl").exists()
    assert list(home.db.read().iterdump()) == rows
