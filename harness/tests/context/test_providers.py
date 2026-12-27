"""What goes over the wire, against servers that check it as strictly as the real ones."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from theworker_harness.context.messages import Message, ToolCall
from theworker_harness.home import Home
from theworker_harness.native import http
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.http import ModelError
from theworker_harness.native.models import Anthropic, OpenAICompatible, Price, Reply
from theworker_harness.types import Finished, Note, RunRequest, TextDelta, ToolSpec

KEY = "sk-very-secret"
STEPS: list[tuple[str, dict[str, Any]] | str] = [
    ("read_file", {"path": "docs/long.md"}),
    ("read_file", {"path": "docs/long.md", "start": 2}),
    ("write_file", {"path": "out.txt", "text": "41"}),
    ("read_file", {"path": "docs/long.md", "start": 3}),
    "All done.",
]


@pytest.fixture(autouse=True)
def _keys(monkeypatch: pytest.MonkeyPatch, repo: Path) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    monkeypatch.setattr(http, "_WAIT_S", 0.0)
    lines = [f"zebra line {i} with words that make it long enough to matter" for i in range(200)]
    (repo / "docs" / "long.md").write_text("\n".join(lines), "utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def sse(events: list[dict[str, Any]]) -> bytes:
    return b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)


class StrictAnthropic:
    """Signs each thinking block over everything before it, and refuses any change to that."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.raw: list[bytes] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == KEY
        assert request.headers["anthropic-version"] == "2026-10-21"
        body = json.loads(request.content)
        self.raw.append(request.content)
        self.bodies.append(body)
        problem = self.problem(body)
        if problem:
            return httpx.Response(400, json={"error": {"message": problem}})
        step = STEPS[len(self.bodies) - 1]
        signature = self.sign(body, body["messages"])
        start = {"type": "message_start", "message": {"usage": {"input_tokens": 3}}}
        start["message"]["usage"] |= {  # type: ignore[index]
            "cache_creation_input_tokens": 50,
            "cache_read_input_tokens": 1000,
            "output_tokens": 1,
        }
        thinking = {"type": "thinking", "thinking": "", "signature": ""}
        events: list[dict[str, Any]] = [
            start,
            {"type": "content_block_start", "index": 0, "content_block": thinking},
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "signature_delta", "signature": signature},
            },
            {"type": "content_block_stop", "index": 0},
            {"type": "ping"},
        ]
        if isinstance(step, str):
            block: dict[str, Any] = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": step}
        else:
            block = {"type": "tool_use", "id": f"toolu_{len(self.bodies)}", "name": step[0]}
            block["input"] = {}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(step[1])}
        events += [
            {"type": "content_block_start", "index": 1, "content_block": block},
            {"type": "content_block_delta", "index": 1, "delta": delta},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn" if isinstance(step, str) else "tool_use"},
                "usage": {"output_tokens": 20},
            },
            {"type": "message_stop"},
        ]
        return httpx.Response(200, content=sse(events))

    @staticmethod
    def sign(body: dict[str, Any], before: list[Any]) -> str:
        return digest([body.get("system"), body.get("tools"), before])

    def problem(self, body: dict[str, Any]) -> str | None:
        messages = body["messages"]
        for at, message in enumerate(messages):
            blocks = message["content"]
            uses = [b["id"] for b in blocks if b["type"] == "tool_use"]
            if uses:
                following = messages[at + 1]["content"] if at + 1 < len(messages) else []
                answered = [b.get("tool_use_id") for b in following][: len(uses)]
                if answered != uses:
                    return "tool_use ids were found without tool_result blocks immediately after"
            for block in blocks:
                if block["type"] == "tool_result":
                    asked = [b.get("id") for b in messages[at - 1]["content"]] if at else []
                    if block["tool_use_id"] not in asked:
                        return "unexpected tool_use_id found in tool_result blocks"
                if block["type"] == "thinking" and block["signature"] != self.sign(
                    body, messages[:at]
                ):
                    return "thinking block is bound to a different conversation"
        return None


class StrictOpenAI:
    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {KEY}"
        body = json.loads(request.content)
        self.bodies.append(body)
        waiting: list[str] = []
        for message in body["messages"]:
            if message["role"] == "tool":
                if message["tool_call_id"] not in waiting:
                    return httpx.Response(400, json={"error": {"message": "unpaired result"}})
                waiting.remove(message["tool_call_id"])
                continue
            if waiting:
                return httpx.Response(400, json={"error": {"message": "unanswered call"}})
            for call in message.get("tool_calls") or ():
                json.loads(call["function"]["arguments"])
                waiting.append(call["id"])
        step = STEPS[len(self.bodies) - 1]
        deltas: list[dict[str, Any]] = []
        if isinstance(step, str):
            deltas = [{"content": piece} for piece in (step[:3], step[3:])]
        else:
            text = json.dumps(step[1])
            call = {"index": 0, "id": f"call_{len(self.bodies)}", "type": "function"}
            call["extra_content"] = {"signature": "keep-me"}
            deltas = [
                {"tool_calls": [{**call, "function": {"name": step[0], "arguments": ""}}]},
                {"tool_calls": [{"index": 0, "function": {"arguments": text[:7]}}]},
                {"tool_calls": [{"index": 0, "function": {"arguments": text[7:]}}]},
            ]
        events: list[dict[str, Any]] = [{"choices": [{"delta": d}]} for d in deltas]
        events.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        usage = {"prompt_tokens": 100, "completion_tokens": 10}
        events.append(
            {"choices": [], "usage": {**usage, "prompt_tokens_details": {"cached_tokens": 60}}}
        )
        return httpx.Response(200, content=sse(events) + b"data: [DONE]\n\n")


async def run(home: Home, repo: Path, model: Any) -> tuple[Finished, int]:
    home.config_file.write_text("[context]\nlimit_tokens = 4000\n", "utf-8")
    engine = NativeEngine(home, model)
    events = [e async for e in engine.run(RunRequest("r", "Find it", repo, "workspace_write"))]
    last = events[-1]
    assert isinstance(last, Finished)
    return last, sum(isinstance(e, Note) and e.kind == "cut" for e in events)


async def test_HX05_anthropic_accepts_the_conversation_after_each_rewind(
    home: Home, repo: Path
) -> None:
    server = StrictAnthropic()
    model = Anthropic(price=Price(4, 0.2, 20, 5), transport=httpx.MockTransport(server))
    finished, cuts = await run(home, repo, model)
    assert finished.error is None
    assert (finished.text, cuts) == ("All done.", 2)

    # Before the first result that changed, the bytes are the same, and so is the signed thinking.
    first = server.bodies[1]["messages"][:2]
    assert all(body["messages"][:2] == first for body in server.bodies[1:])
    assert first[1]["content"][0]["type"] == "thinking"
    start = server.raw[0][: server.raw[0].rindex(b"]")]
    assert all(raw.startswith(start) for raw in server.raw)
    assert "zebra line 150" in json.dumps(server.bodies[1]["messages"])
    assert "zebra line 150" not in json.dumps(server.bodies[2]["messages"][:3])
    assert [len(body["messages"]) for body in server.bodies] == [1, 3, 5, 7, 9]

    calls = len(STEPS)
    assert finished.usage.input_tokens == calls * 1053
    assert finished.usage.cached_tokens == calls * 1000
    assert finished.cost_microusd == calls * (3 * 4 + 50 * 5 + 200 + 400)


async def test_the_strict_server_does_refuse_a_changed_history() -> None:
    server = StrictAnthropic()
    body = {
        "system": "a",
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "x"}]},
            {"role": "assistant", "content": [{"type": "thinking", "signature": "old"}]},
        ],
    }
    assert "bound to a different" in str(server.problem(body))


async def test_HX05_openai_style_servers_accept_the_conversation_after_each_rewind(
    home: Home, repo: Path
) -> None:
    server = StrictOpenAI()
    model = OpenAICompatible("m", price=Price(1, 0, 1), transport=httpx.MockTransport(server))
    finished, cuts = await run(home, repo, model)
    assert finished.error is None
    assert (finished.text, cuts) == ("All done.", 2)
    assert server.bodies[4]["messages"][:2] == server.bodies[0]["messages"]
    assert "zebra line 150" not in json.dumps(server.bodies[2]["messages"][:4])
    # What the server attached to a call comes back to it.
    assert "keep-me" in json.dumps(server.bodies[1]["messages"])
    assert server.bodies[0]["max_completion_tokens"] == 4096
    assert finished.usage.cached_tokens == 60 * len(STEPS)


async def test_changed_tools_drop_old_thinking_on_resume(home: Home, repo: Path) -> None:
    server = StrictAnthropic()
    model = Anthropic(transport=httpx.MockTransport(server))
    ping = ToolSpec("ping", "", {"type": "object"}, "read", lambda _c, _a: "pong")
    asked = RunRequest("r", "Find it", repo, "workspace_write", max_turns=2)
    events = [e async for e in NativeEngine(home, model, extra_tools=[ping]).run(asked)]
    session_id = events[0].session_id  # type: ignore[union-attr]
    again = RunRequest("r", "Go on", repo, "read_only", session_id=session_id, max_turns=1)
    events = [e async for e in NativeEngine(home, model, search="keep").run(again)]
    last = events[-1]
    assert isinstance(last, Finished)
    assert "1 turns" in str(last.error)  # not a 400
    assert "thinking" not in json.dumps(server.bodies[-1]["messages"])


async def collect(model: Any, text: str = "hi") -> tuple[str, Reply]:
    said, reply = "", None
    async for event in model.stream("", [Message("person", text)], []):
        if isinstance(event, TextDelta):
            said += event.text
        else:
            reply = event
    assert reply is not None
    return said, reply


def serve(handler: Callable[[httpx.Request], httpx.Response]) -> OpenAICompatible:
    transport = httpx.MockTransport(handler)
    return OpenAICompatible("m", "https://models.test/v1", transport=transport)


class Pieces(httpx.AsyncByteStream):
    def __init__(self, data: bytes, size: int) -> None:
        self._data, self._size = data, size

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for at in range(0, len(self._data), self._size):
            yield self._data[at : at + self._size]


async def test_text_survives_any_split_and_odd_line_breaks() -> None:
    text = "निकलवाने\u2028next\x85end"
    event = {"choices": [{"delta": {"content": text}, "finish_reason": "stop"}]}
    data = b"data: " + json.dumps(event, ensure_ascii=False).encode() + b"\r\n\r\n"
    for size in (1, 7, 1000):
        model = serve(lambda _, size=size: httpx.Response(200, stream=Pieces(data, size)))  # type: ignore[misc]
        said, reply = await collect(model)
        assert said == text
        assert not reply.measured  # no usage was sent, so it is only an estimate
        assert reply.cost_microusd is None


async def test_a_busy_server_is_asked_again_and_a_refusal_is_not() -> None:
    answers = [429, 503, 200]

    def busy(_: httpx.Request) -> httpx.Response:
        status = answers.pop(0)
        event = {"choices": [{"delta": {"content": "ok"}, "finish_reason": "stop"}]}
        return httpx.Response(status, content=sse([event]), headers={"retry-after": "0"})

    assert (await collect(serve(busy)))[0] == "ok"

    asked = []

    def refuse(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(401, json={"error": {"message": f"bad key {KEY}"}})

    with pytest.raises(ModelError, match="API key was refused") as error:
        await collect(serve(refuse))
    assert KEY not in str(error.value)
    assert len(asked) == 1


async def test_an_answer_that_breaks_off_is_an_error() -> None:
    half = sse([{"choices": [{"delta": {"content": "The answer is"}}]}])
    with pytest.raises(ModelError, match="broke off") as error:
        await collect(serve(lambda _: httpx.Response(200, content=half)))
    assert error.value.maybe_billed


async def test_bad_arguments_are_not_run_and_not_sent_back() -> None:
    function = {"name": "write_file", "arguments": '{"path": "a.txt", "te'}
    call = {"index": 0, "id": "c", "function": function}
    event = {"choices": [{"delta": {"tool_calls": [call]}, "finish_reason": "length"}]}
    model = serve(lambda _: httpx.Response(200, content=sse([event])))
    _, reply = await collect(model)
    assert reply.stop == "length"
    assert "not valid JSON" in reply.message.calls[0].problem
    sent = model.body("", [reply.message], [])["messages"][0]
    assert sent["tool_calls"][0]["function"]["arguments"] == "{}"


async def test_a_missing_key_says_which_variable_to_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(ModelError, match="ANTHROPIC_API_KEY"):
        await collect(Anthropic())


def test_another_providers_message_is_rendered_from_its_plain_parts() -> None:
    message = Message("agent", "Looking.", (ToolCall("c1", "read_file", {"path": "a"}),))
    blocks = Anthropic().body("", [message], [])["messages"][0]["content"]
    assert [b["type"] for b in blocks] == ["text", "tool_use"]


def test_a_capped_request_differs_in_its_longest_answer_only() -> None:
    """A copy of an agent is worth its price only if the provider finds the same start."""
    tool = ToolSpec("read_file", "Read.", {"type": "object"}, "read", lambda *_: "")
    said = [Message("person", "Hello"), Message("agent", "Yes?"), Message("person", "Which port?")]
    extra = {"thinking": {"type": "adaptive"}, "output_config": {"effort": "high"}}
    anthropic = Anthropic("claude-x", max_tokens=9_000, extra={**extra, "max_tokens": 8_000})
    openai = OpenAICompatible("m", max_tokens=9_000, extra={"reasoning_effort": "high", "n": 2})
    for model in (anthropic, openai):
        short = model.capped(2_000)
        assert short is not None
        before, after = model.body("Be kind.", said, [tool]), short.body("Be kind.", said, [tool])
        limits = {"max_tokens", "max_completion_tokens", "n"}
        assert {after.pop(name) for name in limits if name in after} == {2_000}
        assert after == {k: v for k, v in before.items() if k not in limits}
    fixed = {"thinking": {"type": "enabled", "budget_tokens": 4_000}}
    assert Anthropic("claude-x", max_tokens=9_000, extra=fixed).capped(2_000) is None
