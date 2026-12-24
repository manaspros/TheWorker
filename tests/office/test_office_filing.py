from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any

import httpx
import psycopg
import pytest

from office.harness import Office, payload_json, serve
from office.payloads import exam, pf
from theworker.common import canonical
from theworker.contracts import Ack, FilingView


def file(
    client: httpx.Client, body: dict[str, Any], key: str, path: str = "/filings"
) -> httpx.Response:
    return client.post(path, json=body, headers={"Idempotency-Key": key})


def test_h04_same_key_returns_first_ack_and_other_payload_conflicts(office: Office) -> None:
    with office.client("asha") as asha:
        first = file(asha, pf(), "key-1")
        again = file(asha, pf(), "key-1")
        other = file(asha, pf(corrected=True), "key-1")
    assert (first.status_code, again.status_code, other.status_code) == (201, 200, 409)
    assert again.json() == first.json()
    assert other.json()["error"]["code"] == "KEY_REUSED"
    assert Ack.model_validate(first.json()).payload_hash == canonical.sha256_hex(pf())


def test_h04_simultaneous_requests_with_one_key_make_one_record(office: Office) -> None:
    for round_ in range(5):
        barrier = Barrier(8)

        def send(_: int, key: str = f"race-{round_}", gate: Barrier = barrier) -> httpx.Response:
            with office.client("asha") as asha:
                asha.get("/public/info")
                gate.wait()
                return file(asha, pf(), key)

        with ThreadPoolExecutor(8) as pool:
            replies = list(pool.map(send, range(8)))
        assert sorted(r.status_code for r in replies) == [200] * 7 + [201]
        assert len({r.text for r in replies}) == 1
    with office.client("asha") as asha:
        assert asha.get("/lab/counts").json()["FILE"] == 5
    with psycopg.connect(office.database_url) as conn:
        row = conn.execute("SELECT count(*) FROM filings").fetchone()
    assert row == (5,)


def test_h04_a_key_belongs_to_one_kind_of_send(office: Office) -> None:
    with office.client("asha") as asha:
        filing = payload_json(file(asha, pf(), "k"))["filing_id"]
        reused = file(asha, pf(), "k", f"/filings/{filing}/amendments")
    assert reused.status_code == 409


def test_c01_amendment_and_reminder_are_each_recorded_once(office: Office) -> None:
    with office.client("asha") as asha:
        filing = payload_json(file(asha, pf(), "f"))
        base = f"/filings/{filing['filing_id']}"
        amended = [file(asha, pf(corrected=True), "a", f"{base}/amendments") for _ in range(2)]
        reminded = [file(asha, {}, "r", f"{base}/reminders") for _ in range(2)]
        counts = asha.get("/lab/counts").json()
        assert asha.get("/sends/r").json() == reminded[0].json()
    assert [r.status_code for r in amended + reminded] == [201, 200, 201, 200]
    assert amended[0].json()["filing_id"] != filing["filing_id"]
    assert reminded[0].json()["filing_id"] == filing["filing_id"]
    assert reminded[0].json()["payload_hash"] == canonical.sha256_hex({})
    assert counts == {"FILE": 1, "AMEND": 1, "REMIND": 1}


def test_h03_a_citizen_cannot_reach_another_citizen_or_the_desk(office: Office) -> None:
    with office.client("asha") as asha:
        filing = payload_json(file(asha, pf(), "hers"))["filing_id"]
        assert FilingView.model_validate(asha.get(f"/filings/{filing}").json())
        for path in ("/desk/queue", f"/desk/filings/{filing}"):
            assert asha.get(path).status_code == 403
        assert asha.post(f"/desk/filings/{filing}/draft").status_code == 403
    with office.client("ravi") as ravi:
        assert ravi.get(f"/filings/{filing}").status_code == 404
        assert ravi.get("/sends/hers").status_code == 404
        assert file(ravi, pf(), "x", f"/filings/{filing}/amendments").status_code == 404
        assert file(ravi, {}, "y", f"/filings/{filing}/reminders").status_code == 404
    with office.client() as stranger:
        assert stranger.get(f"/filings/{filing}").status_code == 401
        wrong = {"Authorization": "Bearer nope"}
        assert stranger.get("/desk/queue", headers=wrong).status_code == 401
    with office.client("officer") as officer:
        assert file(officer, pf(), "o").status_code == 403


def test_c02_a_lost_reply_still_leaves_one_record_found_by_key(office: Office) -> None:
    with office.client("asha") as asha:
        asha.post("/lab/fault", json={"fault": "DROP_REPLY_AFTER_COMMIT", "times": 1})
        with pytest.raises(httpx.RemoteProtocolError):
            file(asha, pf(), "lost")
        found = payload_json(asha.get("/sends/lost"))
        again = file(asha, pf(), "lost")
        assert asha.get("/lab/counts").json()["FILE"] == 1
    assert again.status_code == 200
    assert again.json() == found


def test_c03_the_lab_can_make_the_lookup_fail(office: Office) -> None:
    with office.client("asha") as asha:
        asha.post("/lab/fault", json={"fault": "LOOKUP_500", "times": 2})
        assert [asha.get("/sends/none").status_code for _ in range(3)] == [500, 500, 404]


def test_f03_an_aadhaar_shaped_value_is_refused_and_not_stored(office: Office) -> None:
    body = exam()
    body["fields"]["exam_code"] = "Aadhaar 2345 6789 0123"
    with office.client("ravi") as ravi:
        reply = file(ravi, body, "p")
        assert reply.json()["error"]["code"] == "PII_REFUSED"
        assert "2345" not in reply.text
        assert ravi.get("/sends/p").status_code == 404


def test_an_invalid_request_does_not_echo_its_values(office: Office) -> None:
    body = pf()
    body["extra"] = "private words"
    with office.client("asha") as asha:
        reply = file(asha, body, "bad")
        assert asha.post("/filings", json=pf()).json()["error"]["code"] == (
            "IDEMPOTENCY_KEY_REQUIRED"
        )
    assert reply.status_code == 422
    assert reply.json()["error"]["code"] == "INVALID_REQUEST"
    assert "private words" not in reply.text


def test_lab_routes_do_not_exist_without_tw_lab(database_url: str) -> None:
    with serve(database_url, lab=False) as office, office.client("officer") as client:
        assert client.get("/lab/counts").status_code == 404
        assert client.post("/lab/clock", json={"advance_seconds": 1}).status_code == 404
        assert client.post("/lab/fault", json={"fault": "NONE"}).status_code == 404
        assert client.post("/lab/rule-change").status_code == 404
