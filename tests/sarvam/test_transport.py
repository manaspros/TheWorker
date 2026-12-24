from __future__ import annotations

import traceback
from decimal import Decimal

import httpx
import pytest

from theworker.common import db
from theworker.sarvam import errors
from theworker.sarvam.transport import API, MANAGED, Bill, Transport

from .conftest import KEY, RID, Fake, error, ok, rows

BILL = Bill("chat", "sarvam-105b", "TEST", Decimal(1), lambda _: Decimal("0.25"))


def _send(fake: Fake, tries: int = 3) -> object:
    return fake.transport.paid(BILL, "POST", f"{API}/x", tries=tries, json={}).body


def test_busy_and_broken_are_tried_again_and_each_try_is_on_the_ledger(
    fake: Fake, pool: db.Pool
) -> None:
    fake.replies = [
        error(429, "rate_limit_exceeded_error", **{"retry-after": "2"}),
        error(503, "model_overloaded"),
        ok({"a": 1}),
    ]
    assert _send(fake) == {"a": 1}
    assert fake.slept == [2.0, 1.0]
    assert [(r["status"], r["cost_inr"], r["http_status"]) for r in rows(pool)] == [
        ("REFUSED", Decimal(0), 429),
        ("UNKNOWN", Decimal(1), 503),
        ("SETTLED", Decimal("0.25"), 200),
    ]


def test_tries_are_bounded(fake: Fake) -> None:
    fake.replies = [error(500, "internal_server_error") for _ in range(9)]
    with pytest.raises(errors.ServerFailed):
        _send(fake)
    assert len(fake.requests) == 3


@pytest.mark.parametrize(
    ("status", "code", "kind"),
    [
        (400, "invalid_request_error", errors.Rejected),
        (401, "CHAT_UNAUTHORIZED", errors.AuthFailed),
        (402, "insufficient_quota_error", errors.NoCredits),
        (403, "invalid_api_key_error", errors.AuthFailed),
        (404, "not_found_error", errors.Rejected),
        (422, "unprocessable_entity_error", errors.Rejected),
        (429, "seat_budget_exhausted_error", errors.NoCredits),
    ],
)
def test_other_errors_are_not_tried_again(
    fake: Fake, status: int, code: str, kind: type[errors.SarvamError]
) -> None:
    fake.replies = [error(status, code)]
    with pytest.raises(kind) as caught:
        _send(fake)
    assert (caught.value.code, caught.value.request_id) == (code, RID)
    assert "content" not in str(caught.value)


def test_a_timeout_keeps_the_reservation_and_no_connection_does_not(
    fake: Fake, pool: db.Pool
) -> None:
    fake.replies = [httpx.ReadTimeout("slow"), httpx.ConnectError("down")]
    for code in ("TIMEOUT", "NO_CONNECTION"):
        with pytest.raises(errors.Unreachable, match=code):
            _send(fake)
    assert [(r["status"], r["cost_inr"]) for r in rows(pool)] == [
        ("UNKNOWN", Decimal(1)),
        ("SETTLED", Decimal(0)),
    ]


def test_the_key_goes_only_to_sarvam_and_never_into_an_error(fake: Fake) -> None:
    fake.replies = [ok({}), ok({}), httpx.ReadTimeout("slow")]
    fake.transport.free("GET", f"{API}/x")
    fake.transport.free("GET", f"{MANAGED}/x")
    assert fake.requests[0].headers["api-subscription-key"] == KEY
    assert fake.requests[1].headers["authorization"] == f"Bearer {KEY}"
    for elsewhere in ("https://example.com/x", "https://api.sarvam.ai.example.com/x"):
        with pytest.raises(errors.BadInput):
            fake.transport.free("GET", elsewhere)
    with pytest.raises(errors.Unreachable) as caught:
        fake.transport.free("GET", f"{API}/x")
    assert KEY not in "".join(traceback.format_exception(caught.value))
    assert KEY not in repr(fake.transport)
    assert len(fake.requests) == 3


def test_the_request_id_is_found_wherever_it_is(fake: Fake) -> None:
    fake.replies = [
        httpx.Response(200, json={}, headers={"x-kong-request-id": "kong"}),
        httpx.Response(200, json={"request_id": "in-body"}),
        httpx.Response(200, json={"id": "chat-id"}),
    ]
    found = [fake.transport.free("GET", f"{API}/x").request_id for _ in range(3)]
    assert found == ["kong", "in-body", "chat-id"]


def test_i03_without_a_key_nothing_is_sent_or_reserved(fake: Fake, pool: db.Pool) -> None:
    http = httpx.Client(transport=httpx.MockTransport(lambda _: ok({})))
    bare = Transport(None, fake.transport.ledger, http=http)
    with pytest.raises(errors.NotConfigured):
        bare.paid(BILL, "POST", f"{API}/x")
    assert rows(pool) == []


def test_only_a_transport_with_its_own_connection_is_live(fake: Fake) -> None:
    assert not fake.transport.live
    assert Transport(None, None).live
