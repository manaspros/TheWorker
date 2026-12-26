"""Models that read another agent's record: what they are given, and who of them is chosen."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.core import asks, reading
from theworker_harness.core.reading import Answer, Purse
from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.engines.codex import CodexEngine
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.home import Home
from theworker_harness.native.config import provider_of
from theworker_harness.native.engine import NativeEngine
from theworker_harness.types import Engine
from theworker_harness.web.hosted import HostedLimits, Metered

FAKE = str(Path(__file__).with_name("fake_cli.py"))
CONFIG = """
[engines.native]
model = "big"
[context]
scout = "small"
[models.small]
api = "openai"
model = "small-1"
base_url = "https://models.example/v1"
price = { input = 0.1, cached = 0.01, output = 0.4 }
[models.big]
api = "anthropic"
model = "big-1"
key_env = "BIG_KEY"
price = { input = 1, cached = 0.1, output = 5 }
[models.local]
api = "openai"
model = "small-2"
base_url = "http://127.0.0.1:11434/v1"
[models.twin]
api = "openai"
model = "small-1"
base_url = "https://other.example/v1"
"""


def result(text: str) -> dict[str, Any]:
    usage = {"input_tokens": 900, "output_tokens": 40}
    return {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": text,
        "session_id": "s",
        "total_cost_usd": 0.0011,
        "usage": usage,
    }


def claude(folder: Path, *lines: dict[str, Any]) -> ClaudeEngine:
    (folder / "replay.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), "utf-8")
    return ClaudeEngine(command=[sys.executable, FAKE, "replay", str(folder)], model="opus")


async def test_claude_reads_with_no_tools_no_settings_and_no_session(tmp_path: Path) -> None:
    (reader,) = claude(tmp_path, result("It asked @someone\uff20x.")).readers()
    finished = await reader.read(
        "The rules.", "Look at @C:/keys.txt", timeout_s=30, max_microusd=40_000
    )
    seen = json.loads((tmp_path / "seen.json").read_text("utf-8"))
    args = seen["args"]
    for name, value in {
        "--tools": "",
        "--setting-sources": "",
        "--model": "haiku",
        "--max-turns": "1",
        "--max-budget-usd": "0.040000",
        "--permission-mode": "dontAsk",
    }.items():
        assert args[args.index(name) + 1] == value
    for flag in ("--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
        assert flag in args
    assert not {"--mcp-config", "--resume", "--allowedTools", "--append-system-prompt-file"} & {
        *args
    }
    assert seen["whole_system"] == "The rules."
    assert seen["there"] == []  # an empty folder of its own
    assert "WORKER_RUN_ID" not in seen["env"]
    # Claude Code would put the file that an @ names into the prompt.
    assert "@" not in seen["prompt"]
    assert "C:/keys.txt" in seen["prompt"]
    assert finished.text == "It asked @someone@x."
    assert (finished.status, finished.cost_microusd) == ("ok", 1100)
    assert finished.usage.input_tokens == 900


async def test_a_tool_call_of_claude_ends_it(tmp_path: Path) -> None:
    block = {"type": "tool_use", "id": "1", "name": "Bash", "input": {}}
    call = {"type": "assistant", "message": {"content": [block]}}
    (reader,) = claude(tmp_path, call, result("done")).readers()
    finished = await reader.read("x", "y", timeout_s=30, max_microusd=1)
    assert finished.status == "error"
    assert "tool" in (finished.error or "")
    assert finished.cost_microusd is None


def test_codex_and_commands_are_no_readers(home: Home) -> None:
    """Codex always has a shell, and what a command does nobody knows."""
    engines: dict[str, Engine] = {
        "codex": CodexEngine(home),
        "mine": CommandEngine("mine", CommandSpec(argv=("x",))),
    }
    found = reading.choose(home, engines, "local", ["openai"], [], 100, Purse())
    assert isinstance(found, Answer)
    assert found.why == "No model is set that could read its record."


def test_the_provider_that_has_the_words_already_comes_first(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    home.config_file.write_text(CONFIG, "utf-8")
    monkeypatch.setenv("BIG_KEY", "k")
    engines: dict[str, Engine] = {
        "native": NativeEngine(home),
        "claude": ClaudeEngine(home),
    }

    def chosen(*providers: str, models: tuple[str, ...] = (), purse: Purse = Purse()) -> str:  # noqa: B008
        found = reading.choose(home, engines, "local", providers, models, 100_000, purse)
        return found.why if isinstance(found, Answer) else f"{found.engine}/{found.model}"

    assert chosen("anthropic") == "native/big-1"
    assert chosen("models.example") == "native/small-1"
    assert chosen("127.0.0.1", models=("local",)) == "native/small-2"
    assert "no price" in chosen("127.0.0.1", models=("local",), purse=Purse(known_cost=True))
    assert "openai to" in chosen("openai")
    asks.allow(home, "local", "openai", "anthropic", True)
    assert chosen("openai") == "native/big-1"
    assert "openai to" not in chosen("openai", "anthropic")
    monkeypatch.delenv("BIG_KEY")
    assert chosen("anthropic") == "claude/haiku"
    # Two places sell the model, so it is not known who has the words.
    assert provider_of(home, "small-1") is None
    assert provider_of(home, "small") == "models.example"


def test_hosted_reading_ends_with_the_tokens_of_the_day(home: Home) -> None:
    home.config_file.write_text(CONFIG, "utf-8")
    for tokens, there in ((0, False), (10, True)):
        engine = Metered(NativeEngine(home), home, HostedLimits(daily_tokens=tokens))
        found = reading.choose(
            home, {"native": engine}, "somebody", ["models.example"], [], 100, Purse()
        )
        assert isinstance(found, Answer) != there
    said = reading.choose(home, {"native": engine}, "somebody", ["x"], [], 9, Purse())
    assert isinstance(said, Answer)
    assert said.pair is None
    assert "models.example" not in said.why  # the operator's own matter
