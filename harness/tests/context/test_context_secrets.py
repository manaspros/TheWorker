"""Keys stay out of everything the loop stores, and true findings about such files still hold."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from theworker_harness.context import clean, search, verify
from theworker_harness.context.blobs import Blobs
from theworker_harness.context.findings import Findings
from theworker_harness.context.ledger import Session
from theworker_harness.context.messages import Message, Original, ToolCall, ToolResult
from theworker_harness.context.tools import context_tools, notes
from theworker_harness.home import Home
from theworker_harness.native.engine import NativeEngine
from theworker_harness.native.files import file_tools
from theworker_harness.native.models import OpenAICompatible, Scripted
from theworker_harness.types import (
    EngineEvent,
    Finished,
    RunRequest,
    ToolContext,
    ToolError,
    ToolSpec,
)

OWN = "correct horse battery staple"  # known only as the value of a variable
SHAPED = "sk-live-" + "a1B2c3D4" * 4  # known by its shape
PEM = [
    "-----BEGIN PRIVATE KEY-----",
    "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC",
    "Qm9ndXMgYm9keSBvZiBhIGZha2Uga2V5",
    "-----END PRIVATE KEY-----",
]
SETTINGS = "\n".join(
    [
        "# Settings",
        f'PASSWORD = "{OWN}"',
        f'API_KEY = "{SHAPED}"  # rotate in May',
        *PEM,
        "PORT = 8080",
        "",
    ]
)
SECRETS = (OWN, SHAPED, PEM[1], PEM[2])


@pytest.fixture(autouse=True)
def _own(monkeypatch: pytest.MonkeyPatch, repo: Path) -> None:
    monkeypatch.setenv("SHOP_PASSWORD", OWN)
    (repo / "settings.py").write_text(SETTINGS, "utf-8")


def call(tools: Sequence[ToolSpec], name: str, ctx: ToolContext, **args: Any) -> str:
    return next(t for t in tools if t.name == name).handler(ctx, args)


def stored(home: Home) -> bytes:
    home.db.read().execute("PRAGMA wal_checkpoint(TRUNCATE)")
    files = [p for p in home.path.rglob("*") if p.is_file()]
    return b"\n".join(p.read_bytes() for p in files)


def none_of_them(text: str | bytes) -> bool:
    raw = text if isinstance(text, bytes) else text.encode()
    return not any(secret.encode() in raw for secret in SECRETS)


async def play(home: Home, repo: Path, model: Scripted, **more: Any) -> list[EngineEvent]:
    engine = NativeEngine(home, model, **more)
    asked = RunRequest("r1", "What is set?", repo, "workspace_write")
    return [event async for event in engine.run(asked)]


async def test_R12_no_key_from_a_file_reaches_the_model_or_the_disk(home: Home, repo: Path) -> None:
    quotes = [{"path": "settings.py", "line": 3, "quote": 'API_KEY = "[hidden]"  # rotate in May'}]
    report = {"question": "When?", "status": "found", "answer": "In May", "evidence": quotes}
    model = Scripted(
        [
            ToolCall("a", "read_file", {"path": "settings.py"}),
            ToolCall("b", "search_text", {"pattern": "KEY|PASSWORD|MII"}),
            ToolCall("c", "report", report),
            f"The password is {OWN} and the key {SHAPED}.",
        ]
    )
    home.config_file.write_text("[context]\ncut_over_tokens = 0\n", "utf-8")
    events = await play(home, repo, model, search="cut")
    finished = events[-1]
    assert isinstance(finished, Finished)
    assert finished.status == "ok"
    assert finished.text == "The password is [hidden] and the key [hidden]."
    seen = str(model.requests)
    assert "rotate in May" in seen
    assert "PORT = 8080" in seen
    assert none_of_them(seen)
    assert none_of_them(str(events))
    assert none_of_them(stored(home))
    # The true finding was accepted and still holds.
    (found,) = Findings(home.db).current(home.owner, repo)
    assert found.evidence[0].start == 3


async def test_R12_what_a_command_prints_is_cleaned(home: Home, repo: Path) -> None:
    say = ToolSpec("say", "", {"type": "object"}, "write", lambda _c, _a: f"it says {OWN}")
    broken = ToolSpec("broken", "", {"type": "object"}, "read", _fail)
    model = Scripted([ToolCall("a", "say", {}), ToolCall("b", "broken", {}), "done"])
    events = await play(home, repo, model, extra_tools=[say, broken])
    assert "it says [hidden]" in str(model.requests)
    assert none_of_them(str(model.requests) + str(events))
    assert none_of_them(stored(home))


async def test_R12_a_key_is_not_left_in_half_where_a_long_result_is_shortened(
    home: Home, repo: Path
) -> None:
    for before in (1_990, 3_990):  # what is shown to people, and what is sent to the model
        text = f"{'x ' * (before // 2)}{SHAPED} {'y ' * 20_000}"
        (repo / "long.txt").write_text(text, "utf-8")
        long = ToolSpec("long", "", {"type": "object"}, "read", _long)
        model = Scripted([ToolCall("a", "long", {}), "done"])
        events = await play(home, repo, model, extra_tools=[long])
        assert SHAPED[:8] not in str(model.requests) + str(events)


def test_a_look_for_a_key_is_known_again_after_a_cut() -> None:
    session = Session()
    look = ToolCall("a", "search_text", {"pattern": SHAPED})
    session.add(Message("person", "Where?"))
    session.add(Message("agent", calls=(look,)), cuttable=True)
    session.add(Message("tools", results=(ToolResult("a", "x " * 2_000),)), cuttable=True)
    assert session.cut({"f_1": "found"}, "recall")
    assert session.removed_look(look) is not None


def _long(ctx: ToolContext, _args: Any) -> str:
    return (ctx.workspace / "long.txt").read_text("utf-8")


def _fail(_ctx: ToolContext, _args: Any) -> str:
    raise ToolError(f"refused with {SHAPED}")


async def test_R12_a_call_with_a_key_runs_as_asked_and_is_stored_without_it(
    home: Home, repo: Path
) -> None:
    got: list[str] = []

    def use(_ctx: ToolContext, args: Any) -> str:
        got.append(args["with"])
        return "used"

    tool = ToolSpec("use", "", {"type": "object"}, "write", use)
    model = Scripted([ToolCall("a", "use", {"with": SHAPED}), "done"])
    await play(home, repo, model, extra_tools=[tool])
    assert got == [SHAPED]
    assert none_of_them(stored(home))


def test_R12_notes_blobs_and_findings_are_stored_clean(home: Home, ctx: ToolContext) -> None:
    call(context_tools(home), "note", ctx, text=f"use {SHAPED} here")
    assert notes(home, ctx.owner, ctx.scope) == ["use [hidden] here"]
    Blobs(home.db).put(ctx.owner, ctx.scope, "find", {"question": OWN}, f"a {OWN} b")
    question = f"Where is {SHAPED} used?"
    quote = {"path": "settings.py", "line": 8, "quote": "PORT = 8080"}
    claim = {"status": "found", "answer": f"next to {OWN}", "evidence": [quote]}
    findings = Findings(home.db)
    made = findings.report(ctx, question, claim, [f"text {OWN!r}"])
    assert none_of_them(stored(home))
    known = findings.answering(ctx.owner, ctx.workspace, question)
    assert known is not None
    assert known.id == made.id


def test_R12_the_search_model_is_sent_no_key(home: Home, ctx: ToolContext) -> None:
    quote = {"path": "settings.py", "line": 8, "quote": "PORT = 8080"}
    claim = {"status": "found", "answer": "8080", "evidence": [quote]}
    look = ToolCall("a", "read_file", {"path": "settings.py"})
    scout = Scripted([look, ToolCall("b", "report", claim)])
    call(context_tools(home, scout), "find", ctx, question=f"Which PORT goes with {SHAPED}?")
    assert "PORT = 8080" in str(scout.requests)
    assert none_of_them(str(scout.requests))
    assert none_of_them(stored(home))


def test_line_numbers_do_not_move_when_a_key_of_many_lines_is_hidden(
    home: Home, ctx: ToolContext
) -> None:
    text = call(file_tools("read_only"), "read_file", ctx, path="settings.py")
    assert "8\tPORT = 8080" in text
    assert "lines 1-8 of 8" in text
    assert none_of_them(text)
    assert none_of_them(str(search.rank(ctx.workspace, "PRIVATE KEY PORT")))
    # Without a model `find` quotes lines itself.
    assert none_of_them(call(context_tools(home), "find", ctx, question="Which PRIVATE KEY PORT?"))
    assert none_of_them(stored(home))


def test_HX02_a_quote_beside_a_key_is_checked_like_any_other(ctx: ToolContext) -> None:
    line = 'API_KEY = "[hidden]"  # rotate in May'
    proven = verify.prove(ctx.workspace, "settings.py", 3, line)
    assert proven.quote == line
    assert verify.check(proven, ctx.workspace) == "ok"
    with pytest.raises(verify.QuoteError):
        verify.prove(ctx.workspace, "settings.py", 3, line.replace("May", "June"))
    forged = proven.model_copy(update={"quote": line.replace("May", "June")})
    assert verify.check(forged, ctx.workspace) == "wrong"


def test_HX03_a_finding_holds_where_the_variable_is_not_set(
    ctx: ToolContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The process that checks a finding may know other keys than the one that made it."""
    made = verify.prove(ctx.workspace, "settings.py", 2, 'PASSWORD = "[hidden]"')
    monkeypatch.delenv("SHOP_PASSWORD")
    assert verify.check(made, ctx.workspace) == "ok"
    open_one = verify.prove(ctx.workspace, "settings.py", 2, f'PASSWORD = "{OWN}"')
    monkeypatch.setenv("SHOP_PASSWORD", OWN)
    assert verify.check(open_one, ctx.workspace) == "ok"
    (ctx.workspace / "settings.py").write_text(SETTINGS.replace("8080", "9090"), "utf-8")
    assert verify.check(made, ctx.workspace) == "stale"


def test_the_mark_for_a_hidden_key_is_never_written_over_the_key(ctx: ToolContext) -> None:
    tools = file_tools("workspace_write")
    place = ctx.workspace / "settings.py"
    seen = SETTINGS.replace(SHAPED, "[hidden]").replace("8080", "9090")
    with pytest.raises(ToolError, match="hidden"):
        call(tools, "write_file", ctx, path="settings.py", text=seen)
    with pytest.raises(ToolError, match="hidden"):
        call(tools, "edit_file", ctx, path="settings.py", old="PORT", new='K = "[hidden]"\nPORT')
    old = 'API_KEY = "[hidden]"'
    with pytest.raises(ToolError, match="hidden"):
        call(tools, "edit_file", ctx, path="settings.py", old=old, new="API_KEY = None")
    assert place.read_text("utf-8") == SETTINGS
    call(tools, "edit_file", ctx, path="settings.py", old="PORT = 8080", new="PORT = 9090")
    assert place.read_text("utf-8") == SETTINGS.replace("8080", "9090")
    call(tools, "write_file", ctx, path="about.md", text="A key is shown as [hidden].")
    call(tools, "write_file", ctx, path="about.md", text="Keys are shown as [hidden].")


def test_a_message_without_keys_is_kept_as_the_provider_sent_it() -> None:
    """Signed thinking must go back byte for byte, so only a message with a key is changed."""
    signed = Message("agent", "plain words", original=Original("p", {"thinking": "signed"}))
    assert clean.message(signed) is signed
    holding = replace(signed, text=f"it is {OWN}")
    assert clean.message(holding) == Message("agent", "it is [hidden]")
    assert clean.message(holding).original is None
    thought = replace(signed, original=Original("p", {"thinking": f"so {OWN}"}))
    assert clean.message(thought).original is None


def test_a_key_variable_of_any_name_is_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MY_MODEL", "zebra-lantern-77")
    assert clean.text("zebra-lantern-77") == "zebra-lantern-77"
    OpenAICompatible("m", "https://example.com/v1", key_env="MY_MODEL")
    assert clean.text("zebra-lantern-77") == "[hidden]"
