"""Models that read another agent's record: what they are given, and who of them is chosen."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from theworker_harness.context.messages import most_tokens
from theworker_harness.core import asks, reading
from theworker_harness.core.reading import Answer, Purse
from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.engines.codex import CodexEngine
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.home import Home
from theworker_harness.native.config import provider_of
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.models import Anthropic, OpenAICompatible, Price
from theworker_harness.native.reader import NativeReader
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
        "--model": "claude-haiku-5-5",
        "--max-turns": "1",
        "--permission-mode": "dontAsk",
    }.items():
        assert args[args.index(name) + 1] == value
    for flag in ("--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
        assert flag in args
    assert not {"--mcp-config", "--resume", "--allowedTools", "--append-system-prompt-file"} & {
        *args
    }
    # When an answer is cut off, Claude Code asks again by itself. What is left for that is so much
    # less than the limit as one more request can cost.
    once = float(args[args.index("--max-budget-usd") + 1])
    assert 0.02 < once < 0.04
    assert (
        reader.refuses(most_tokens("The rules.Look at @C:/keys.txt"), 40_000, known_cost=True)
        is None
    )
    assert int(seen["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"]) <= 4_000  # with its thinking
    assert seen["env"]["CLAUDE_CODE_EFFORT_LEVEL"] == "low"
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
        found = reading.choose(home, engines, "local", providers, models, 25_000, purse)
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
    assert chosen("anthropic") == "claude/claude-haiku-5-5"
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


# --- What one question can cost -------------------------------------------------------------------


def test_the_highest_count_of_a_text_holds_for_dense_ones_too() -> None:
    prose = "I chose the port because the printer has the other one. "
    assert 12 <= most_tokens(prose) <= 40
    for dense in (
        "8f3a9c1e77b0" * 50,
        "{[(!?)]}" * 50,
        "\u0938\u094d\u0924\u0947" * 50,
        "1234567890" * 50,
    ):
        assert most_tokens(dense) >= len(dense) * 0.75, dense[:12]
    assert most_tokens("") == 0


ANTHROPIC = [
    ("claude-haiku-5-5", {"type": "disabled"}, None),
    ("claude-opus-5", {"type": "disabled"}, None),
    ("claude-sonnet-5", {"type": "disabled"}, None),
    ("claude-sonnet-5-5", {"type": "between_tools"}, None),
    ("claude-opus-5-6", None, "low"),  # it cannot be switched off
    ("claude-sonnet-5-6", None, "low"),
    ("claude-fable-5-2", None, "low"),
    ("claude-haiku-4-5", None, None),  # it does not think unless told to
    ("something-new", None, None),
]


@pytest.mark.parametrize(("name", "thinking", "effort"), ANTHROPIC)
async def test_a_reader_asks_for_a_short_answer_without_thinking(
    monkeypatch: pytest.MonkeyPatch, name: str, thinking: dict[str, str] | None, effort: str | None
) -> None:
    """Whatever the settings add for the work of an agent."""
    monkeypatch.setenv("BIG_KEY", "k")
    sent: list[dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(400, json={"error": {"message": "no"}})

    extra = {
        "thinking": {"type": "enabled", "budget_tokens": 60_000},
        "output_config": {"effort": "max"},
        "max_tokens": 64_000,
    }
    model = Anthropic(
        name,
        key_env="BIG_KEY",
        price=Price(1, 0.1, 5, 2),
        extra=extra,
        transport=httpx.MockTransport(answer),
    )
    reader = NativeReader(model, "big")
    finished = await reader.read("rules", "why?", timeout_s=30, max_microusd=50_000)
    assert finished.cost_microusd == 0  # refused, so it is free
    (body,) = sent
    assert body["max_tokens"] == 2_000
    assert body.get("thinking") == thinking
    assert body.get("output_config", {}).get("effort") == effort
    assert "cache_control" not in json.dumps(body)  # nobody asks the same again
    assert model.body("", [], [])["max_tokens"] == 64_000  # the agent's own requests stay


@pytest.mark.parametrize("url", ["https://api.openai.com/v1", "https://models.example/v1"])
async def test_an_openai_server_gets_the_same_limit(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("SMALL_KEY", "k")
    sent: list[dict[str, Any]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(400, json={"error": {"message": "no"}})

    extra = {
        "max_tokens": 90_000,
        "max_completion_tokens": 90_000,
        "n": 5,
        "reasoning_effort": "high",
    }
    model = OpenAICompatible(
        "m", url, key_env="SMALL_KEY", extra=extra, transport=httpx.MockTransport(answer)
    )
    await NativeReader(model, "m").read("rules", "why?", timeout_s=30, max_microusd=50_000)
    (body,) = sent
    limits = {k: v for k, v in body.items() if k.startswith("max") or k == "n"}
    assert list(limits.values()) == [2_000]
    assert body["reasoning_effort"] == "low"


def test_the_highest_cost_follows_from_the_request(tmp_path: Path) -> None:
    """The input at its price and the longest answer at its price: one microdollar less, and it is
    not started."""
    native = NativeReader(Anthropic("claude-haiku-4-5", price=Price(1, 0.1, 5, 2)), "big")
    assert native.refuses(10_000, 20_000, known_cost=True) is None
    assert "more than" in str(native.refuses(10_000, 19_999, known_cost=True))
    (small,) = claude(tmp_path).readers()
    for tokens in (0, 10_000, 60_000):
        assert small.refuses(tokens, 50_000, known_cost=True) is None
        assert "more than" in str(small.refuses(tokens, 1, known_cost=True))
    assert small.refuses(130_000, 50_000, known_cost=True)  # a long request has another price


def test_a_claude_that_somebody_else_sells_has_no_known_price(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    engine = ClaudeEngine(command=["x"], pass_env=["CLAUDE_CODE_USE_*"])
    (small,) = engine.readers()
    assert small.model == "haiku"  # the name that every seller knows
    assert "price" in str(small.refuses(100, 50_000, known_cost=True))
    assert small.refuses(100, 50_000, known_cost=False) is None


async def test_an_answer_that_was_all_thinking_says_so(home: Home) -> None:
    server = (
        'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n'
        'data: {"usage":{"prompt_tokens":10,"completion_tokens":2000},"choices":[]}\n\n'
    )
    model = OpenAICompatible(
        "m",
        "https://models.example/v1",
        key_env=None,
        price=Price(1, 1, 1),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=server)),
    )
    finished = await NativeReader(model, "m").read("r", "w", timeout_s=30, max_microusd=50_000)
    assert finished.status == "error"
    assert "before it said anything" in str(finished.error)
    assert finished.cost_microusd == 2010
