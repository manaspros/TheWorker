"""Each client against the response shapes recorded in docs/research/sarvam.md."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import httpx
import pytest

from theworker.common import db
from theworker.contracts import Strict, Task
from theworker.sarvam.chat import UnusableJson
from theworker.sarvam.errors import BadInput, BadReply
from theworker.sarvam.token_factory import Speech, TestCitizen
from theworker.sarvam.tools import Effect, Tool, ToolSpec

from .conftest import RID, Fake, chat, ok, rows, speech, wav

HINDI = "मेरा पीएफ निकलवा दो"


def _cost(pool: db.Pool) -> Decimal:
    return Decimal(rows(pool)[-1]["cost_inr"])


def test_saaras_reads_text_and_language_and_bills_by_the_second(fake: Fake, pool: db.Pool) -> None:
    fake.replies = [ok({"request_id": RID, "transcript": f"{HINDI}।", "language_code": "hi-IN"})]
    heard = fake.sarvam.saaras.transcribe(wav(3.2), purpose="TEST")
    assert (heard.text, heard.language) == (f"{HINDI}।", "hi-IN")
    assert _cost(pool) == pytest.approx(Decimal("0.49") * 4 / 60, abs=Decimal("0.000001"))
    assert b'name="model"\r\n\r\nsaaras:v4' in fake.requests[0].content


def test_saaras_refuses_long_or_unknown_audio_before_sending(fake: Fake) -> None:
    for audio in (wav(31), b"not audio at all"):
        with pytest.raises(BadInput):
            fake.sarvam.saaras.transcribe(audio, purpose="TEST")
    assert fake.requests == []


def test_saaras_bills_audio_of_unknown_length_at_the_longest(fake: Fake, pool: db.Pool) -> None:
    fake.replies = [ok({"transcript": "x", "language_code": None})]
    fake.sarvam.saaras.transcribe(b"\x1a\x45\xdf\xa3webm", purpose="TEST")
    assert _cost(pool) == Decimal("0.245")


def test_bulbul_returns_wav_and_names_its_model(fake: Fake, pool: db.Pool) -> None:
    fake.replies = [speech(wav())]
    assert fake.sarvam.bulbul.speak(HINDI, "hi-IN", purpose="TEST")[:4] == b"RIFF"
    assert fake.sent()["model"] == "bulbul:v4-flash"
    assert _cost(pool) == Decimal(len(HINDI)) * 2 / 1000


@pytest.mark.parametrize("body", [{}, {"audios": []}, {"audios": ["%%%"]}, {"audios": ["aGk="]}])
def test_bulbul_does_not_pass_on_what_is_not_sound(fake: Fake, body: Any) -> None:
    fake.replies = [ok(body)]
    with pytest.raises(BadReply):
        fake.sarvam.bulbul.speak(HINDI, "hi-IN", purpose="TEST")


def test_complete_json_gives_data_tokens_and_request_id(fake: Fake, pool: db.Pool) -> None:
    fake.replies = [chat('{\n  "days": 60\n}')]
    schema = {"type": "object", "properties": {"days": {"type": "integer"}}}
    reply = fake.sarvam.chat.complete_json("s", "u", schema, 50)
    assert (reply.data, reply.request_id) == ({"days": 60}, RID)
    assert (reply.usage.prompt_tokens, reply.usage.completion_tokens) == (1000, 100)
    sent = fake.sent()
    assert sent["reasoning_effort"] == "none"  # null would leave reasoning on
    assert sent["response_format"]["json_schema"] == {
        "name": "reply",
        "strict": True,
        "schema": schema,
    }
    assert "tools" not in sent
    [row] = rows(pool)
    assert row["cost_inr"] == Decimal("0.0125")


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (chat('{"days": ', finish="length"), "CUT_OFF"),
        (chat("sure!"), "NOT_JSON"),
        (chat(None), "NOT_JSON"),
    ],
)
def test_an_unusable_reply_still_reports_its_tokens(
    fake: Fake, reply: httpx.Response, code: str
) -> None:
    fake.replies = [reply]
    with pytest.raises(UnusableJson, match=code) as caught:
        fake.sarvam.chat.complete_json("s", "u", {}, 50)
    assert caught.value.usage.prompt_tokens == 1000


class _CaseId(Strict):
    case_id: str


def _tool(seen: list[str]) -> Tool:
    def get_case(arguments: _CaseId) -> dict[str, str]:
        seen.append(arguments.case_id)
        return {"status": "returned"}

    return Tool(ToolSpec("get_case", Effect.READ, "Fetch a case", _CaseId), get_case)


def _call(name: str, arguments: str) -> list[dict[str, Any]]:
    function = {"name": name, "arguments": arguments}
    return [{"id": "call-1", "type": "function", "function": function}]


def test_the_tool_loop_runs_known_tools_and_answers_wrong_calls(fake: Fake) -> None:
    seen: list[str] = []
    fake.replies = [
        chat(None, finish="tool_calls", calls=_call("approve", "{}")),
        chat(None, finish="tool_calls", calls=_call("get_case", '{"nope": 1}')),
        chat(None, finish="tool_calls", calls=_call("get_case", '{"case_id": "C-12"}')),
        chat("It was returned."),
    ]
    done = fake.sarvam.chat.run_tools("s", "u", [_tool(seen)], purpose="TEST")
    assert (done.text, done.ended, seen) == ("It was returned.", "DONE", ["C-12"])
    assert done.tools_used == ("UNKNOWN_TOOL", "get_case", "get_case")
    answers = [json.loads(m["content"]) for m in fake.sent()["messages"] if m["role"] == "tool"]
    assert answers == [
        {"error": "UNKNOWN_TOOL"},
        {"error": "BAD_ARGUMENTS"},
        {"status": "returned"},
    ]


def test_the_tool_loop_stops_at_each_cap(fake: Fake) -> None:
    again = [
        chat(None, finish="tool_calls", calls=_call("get_case", '{"case_id": "C"}'))
        for _ in range(9)
    ]
    fake.replies = [*again]
    run = fake.sarvam.chat.run_tools
    tools = [_tool([])]
    assert run("s", "u", tools, purpose="TEST", max_steps=2).ended == "STEP_CAP"
    assert run("s", "u", tools, purpose="TEST", token_cap=1500).ended == "TOKEN_CAP"
    times = iter([0.0, 1.0, 61.0])
    assert run("s", "u", tools, purpose="TEST", clock=lambda: next(times)).ended == "TIME_CAP"


def test_prism_gives_the_probability_and_not_the_rescaled_confidence(
    fake: Fake, pool: db.Pool
) -> None:
    answer = {"type": "choice", "choice": "a", "confidence": 0.95}
    answer["probabilities"] = {"a": 0.965, "b": 0.035}
    usage = {"input_tokens": 168, "output_tokens": 0}
    fake.replies = [ok({"model": "sarvam-prism", "answers": {"label": answer}, "usage": usage})]
    found = fake.sarvam.prism.choose("letter", "why?", {"a": "A", "b": "B"}, purpose="TEST")
    assert (found.label, found.probability) == ("a", 0.965)
    assert _cost(pool) == Decimal("0.000672")
    assert set(fake.sent()) == {"model", "state", "questions"}  # any other key is a 422


def test_translate_transliterate_and_detect(fake: Fake, pool: db.Pool) -> None:
    fake.replies = [
        ok({"request_id": RID, "translated_text": "My PF", "source_language_code": "hi-IN"}),
        ok({"request_id": RID, "transliterated_text": "Asha", "source_language_code": "hi-IN"}),
        ok({"request_id": RID, "language_code": "hi-IN", "script_code": "Deva"}),
        ok({"request_id": RID, "language_code": None, "script_code": None}),
    ]
    s = fake.sarvam
    assert s.translate.translate("मेरा पीएफ", "hi-IN", "en-IN", purpose="TEST") == "My PF"
    assert s.transliterate.transliterate("आशा", "hi-IN", "en-IN", purpose="TEST") == "Asha"
    assert s.language.detect("आशा", purpose="TEST").language == "hi-IN"
    assert s.language.detect("??", purpose="TEST").language is None
    assert [r["product"] for r in rows(pool)] == [
        "translate",
        "transliterate",
        "language_detection",
        "language_detection",
    ]


def _job(results: Any, status: str = "completed") -> list[httpx.Response]:
    return [
        ok({"job_id": "j1", "status": "pending", "run_id": "r1"}, 201),
        ok({"job_id": "j1", "status": "running"}),
        ok({"job_id": "j1", "status": status}),
        ok(results),
    ]


LINK = {"filename": "p.png", "source_file": "https://storage.example/signed?sig=abc"}


def test_document_ai_null_with_full_confidence_is_not_found(fake: Fake, pool: db.Pool) -> None:
    body = {
        "job_id": "j1",
        "type": "extract",
        "status": "completed",
        "result": {"account_holder": "Test Holder One", "closing_balance": 0, "nominee": None},
        "annotations": {"nominee": {"confidence": 1, "sources": []}},
        "documents": [LINK],
    }
    fake.replies = list(_job(body))
    properties = {k: {"type": "string"} for k in ("account_holder", "closing_balance", "nominee")}
    schema = {"type": "object", "properties": properties}
    got = fake.sarvam.documents.extract(b"png", "image/png", schema, purpose="TEST")
    assert got.found == {"account_holder": "Test Holder One", "closing_balance": 0}
    assert got.missing == ("nominee",)
    [row] = rows(pool)
    assert (row["product"], row["cost_inr"]) == ("document_ai_extract", Decimal(1))


def test_document_ai_drops_the_link_to_the_uploaded_paper(fake: Fake) -> None:
    fake.replies = list(_job({"documents": [LINK], "deep": [{"source_file": "https://x"}]}))
    results = fake.sarvam.documents._run("parse", Decimal(1), b"x", "image/png", {}, None, "TEST")
    assert results == {"documents": [{"filename": "p.png"}], "deep": [{}]}


def test_document_ai_joins_blocks_in_reading_order(fake: Fake) -> None:
    blocks = [{"reading_order": 2, "text": "second"}, {"reading_order": 1, "text": "first"}]
    fake.replies = list(_job({"documents": [{"pages": [{"page_num": 1, "blocks": blocks}]}]}))
    text = fake.sarvam.documents.parse(b"png", "image/png", purpose="TEST", language="hi-IN")
    assert text == "first\nsecond"
    assert b'name="language"' in fake.requests[0].content  # `language_code` is ignored silently


def test_document_ai_failed_jobs_and_other_files_are_errors(fake: Fake) -> None:
    fake.replies = list(_job({}, "failed"))
    with pytest.raises(BadReply, match="JOB_NOT_COMPLETED"):
        fake.sarvam.documents.parse(b"png", "image/png", purpose="TEST")
    with pytest.raises(BadInput):
        fake.sarvam.documents.parse(b"MZ", "application/x-msdownload", purpose="TEST")


def test_token_factory_uses_another_model_without_reasoning(fake: Fake, pool: db.Pool) -> None:
    fake.replies = [chat(f"\n{HINDI}")]
    said = TestCitizen(fake.transport).ask(Task.PF_WITHDRAWAL, Speech.HINDI)
    assert said.text == HINDI
    assert fake.sent()["model"] == "deepseekv4.1-flash-1214"
    assert fake.sent()["reasoning_effort"] == "none"
    assert rows(pool)[-1]["product"] == "token_factory"
