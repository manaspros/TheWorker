"""The live model's plumbing, against a fake Sarvam. Nothing here opens an outside connection."""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import httpx
import psycopg
import pytest

from theworker.common import db
from theworker.compare import arms, run
from theworker.compare.live import LiveModel, Pace, RunLedger
from theworker.contracts import CheckResult
from theworker.sarvam import errors
from theworker.sarvam import ledger as ledger_module
from theworker.sarvam.transport import Transport

ADMIN = "postgresql://postgres:local-dev-only@127.0.0.1:5544/postgres"
Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(scope="module")
def pool() -> Iterator[db.Pool]:
    name = f"test_compare_{secrets.token_hex(6)}"
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}".encode())
    try:
        with db.pool(ADMIN.rsplit("/", 1)[0] + f"/{name}", max_size=2) as p:
            with p.connection() as conn:
                ledger_module.prepare(conn)
            yield p
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)".encode())


def model(pool: db.Pool, handler: Handler, cap: Decimal = Decimal(100)) -> LiveModel:
    ledger = RunLedger(pool, cap)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    transport = Transport("not-a-real-key", ledger, http=http, sleep=lambda _: None)
    return LiveModel(transport, ledger, Pace(0))


def chat(content: str, finish: str = "stop", cached: int = 0) -> httpx.Response:
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 100,
        "prompt_tokens_details": {"cached_tokens": cached},
    }
    choice = {"finish_reason": finish, "message": {"role": "assistant", "content": content}}
    return httpx.Response(200, json={"id": "rid-1", "choices": [choice], "usage": usage})


NOTHING = json.dumps({"warnings": [], "moves": []})


def ask(m: LiveModel) -> Any:
    return m.complete_json("s", "u", {"title": "Answer", "type": "object"}, 50)


def test_every_call_has_the_same_settings_and_the_title_stays_home(pool: db.Pool) -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return chat(NOTHING)

    run.probe(model(pool, handler))
    assert {(b["temperature"], b["reasoning_effort"]) for b in bodies} == {(0, "none")}
    assert {b["max_tokens"] for b in bodies} == {arms.MAX_TOKENS, arms.LEARN_TOKENS}
    for body in bodies:
        schema = body["response_format"]["json_schema"]["schema"]
        assert "title" not in schema
        assert "$ref" not in json.dumps(schema)


def test_rupees_come_from_the_ledger(pool: db.Pool) -> None:
    reply = ask(model(pool, lambda _: chat(NOTHING, cached=400)))
    assert reply.usage.rupees == Decimal("0.0086")  # 600 fresh, 400 cached, 100 out
    assert (reply.usage.prompt_tokens, reply.request_id) == (1000, "rid-1")


def test_a_reply_that_was_cut_off_is_billed_and_is_a_failure_of_the_arm(pool: db.Pool) -> None:
    with pytest.raises(arms.ModelFailed) as caught:
        ask(model(pool, lambda _: chat('{"warn', finish="length")))
    assert caught.value.code == "CUT_OFF"
    assert caught.value.usage is not None
    assert caught.value.usage.rupees == Decimal("0.0125")


def test_retries_are_billed_to_the_arm_that_asked(pool: db.Pool) -> None:
    replies = [httpx.Response(500, json={}), chat(NOTHING)]
    m = model(pool, lambda _: replies.pop(0))
    reply = ask(m)
    lines = m.ledger_lines()
    assert [x["status"] for x in lines] == ["UNKNOWN", "SETTLED"]
    assert reply.usage.rupees == sum(x["rupees"] for x in lines) > Decimal("0.0125")


def test_a_server_that_stays_down_is_a_failure_of_the_arm(pool: db.Pool) -> None:
    with pytest.raises(arms.ModelFailed):
        ask(model(pool, lambda _: httpx.Response(503, json={})))


@pytest.mark.parametrize("status", [400, 401, 402])
def test_a_refused_request_stops_the_run_and_blames_no_arm(pool: db.Pool, status: int) -> None:
    m = model(pool, lambda _: httpx.Response(status, json={}))
    with pytest.raises(errors.SarvamError):
        run.run(m, lambda a, b: CheckResult.CANNOT_TELL)


def test_i02_the_run_stops_at_its_own_limit(pool: db.Pool) -> None:
    asked: list[int] = []

    def handler(_: httpx.Request) -> httpx.Response:
        asked.append(1)
        return chat(NOTHING)

    with pytest.raises(errors.BudgetExceeded):
        ask(model(pool, handler, cap=Decimal(0)))
    assert asked == []


def test_a_model_on_a_fake_connection_cannot_publish(pool: db.Pool) -> None:
    m = model(pool, lambda _: chat(NOTHING))
    assert not m.live
    with pytest.raises(ValueError, match="not a live model"):
        run.run_live([m], lambda a, b: CheckResult.CANNOT_TELL)
    assert not m.ledger_lines()


def test_parallel_runs_share_one_pace() -> None:
    slept: list[float] = []
    pace = Pace(2.0, clock=lambda: 10.0, sleep=slept.append)
    for _ in range(3):
        pace.wait()
    assert slept == [0.0, 2.0, 4.0]
