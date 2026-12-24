from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from office.harness import Office, payload_json
from office.payloads import exam, pf
from theworker.common import signing
from theworker.contracts import (
    Declaration,
    FilingPayload,
    FilingView,
    SignedDecision,
    SignedNotice,
)
from theworker.demo.people import ASHA, RAVI
from theworker.office import draft as drafting


def submit(office: Office, who: str, body: dict[str, Any], key: str = "k") -> str:
    with office.client(who) as client:
        reply = client.post("/filings", json=body, headers={"Idempotency-Key": key})
        return str(payload_json(reply)["filing_id"])


def draft(office: Office, filing: str, lang: str = "en-IN", who: str = "clerk") -> dict[str, Any]:
    with office.client(who) as client:
        reply = client.post(f"/desk/filings/{filing}/draft", json={"letter_lang": lang})
        return dict(payload_json(reply))


def decision(text: str = "Refused.", outcome: str = "REFUSED") -> dict[str, str]:
    return {"outcome": outcome, "letter_text": text, "letter_lang": "en-IN"}


def test_h01_the_office_agent_only_drafts(office: Office) -> None:
    filing = submit(office, "asha", pf())
    proposed = draft(office, filing)
    assert proposed["proposed_outcome"] == "REFUSED"
    assert proposed["drafted_by"] == "rules"
    with office.client("asha") as asha:
        view = FilingView.model_validate(asha.get(f"/filings/{filing}").json())
    assert view.status == "RECEIVED"
    assert view.decision is None


def test_h02_a_clerk_reads_and_drafts_but_cannot_decide_or_publish(office: Office) -> None:
    filing = submit(office, "asha", pf())
    notice = {
        "task": "EXAM_FORM",
        "new_edition": "2026-B",
        "text_en": "Simulated",
        "text_hi": "नमूना",
        "respond_by": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
    }
    with office.client("clerk") as clerk:
        assert [r["filing_id"] for r in clerk.get("/desk/queue").json()] == [filing]
        assert clerk.get(f"/desk/filings/{filing}").status_code == 200
        assert clerk.post(f"/desk/filings/{filing}/draft").status_code == 200
        assert clerk.post(f"/desk/filings/{filing}/decision", json=decision()).status_code == 403
        assert clerk.post("/desk/notices", json=notice).status_code == 403
    with office.client("officer") as officer:
        published = SignedNotice.model_validate(
            payload_json(officer.post("/desk/notices", json=notice))
        )
        assert officer.post("/desk/notices", json=notice).status_code == 409
    assert published.notice.old_edition == "2026-A"
    assert signing.verify(office.key.public_key, published.notice, published.signature)


def test_d03_a_signed_decision_names_its_filing_key_and_payload(office: Office) -> None:
    body = pf(corrected=True)
    filing = submit(office, "asha", body, "approval-1")
    with office.client("officer") as officer:
        url = f"/desk/filings/{filing}/decision"
        sent = officer.post(url, json=decision("Accepted, thank you.", "ACCEPTED"))
        signed = SignedDecision.model_validate(payload_json(sent))
        assert officer.post(url, json=decision()).json()["error"]["code"] == "ALREADY_DECIDED"
    with office.client("asha") as asha:
        view = FilingView.model_validate(asha.get(f"/filings/{filing}").json())
    assert view.decision == signed
    assert view.status == "ACCEPTED"
    d = signed.decision
    assert (d.filing_id, d.idempotency_key, d.payload_hash) == (
        filing,
        "approval-1",
        view.payload_hash,
    )
    assert signing.verify(office.key.public_key, d, signed.signature)
    assert not signing.verify(signing.Keypair.generate().public_key, d, signed.signature)
    # The officer may write something else than the draft; it is still marked.
    assert d.letter_text == "SIMULATED LETTER\n\nAccepted, thank you."


def test_f02_notes_rule_names_and_reasons_stay_on_the_desk(office: Office) -> None:
    filing = submit(office, "asha", pf())
    proposed = draft(office, filing)
    assert "SERVICE_GAP" in proposed["reasons"][0]
    with office.client("officer") as officer:
        body = decision(proposed["letter_text"]) | {"internal_note": "SECRET-NOTE"}
        payload_json(officer.post(f"/desk/filings/{filing}/decision", json=body))
        assert officer.get(f"/desk/filings/{filing}").json()["internal_note"] == "SECRET-NOTE"
    with office.client("asha") as asha:
        seen = asha.get(f"/filings/{filing}").text
    for private in ("SECRET-NOTE", "SERVICE_GAP", "reasons", "internal_note", "draft"):
        assert private not in seen


def test_a_gap_is_explained_in_prose_in_both_languages(office: Office) -> None:
    filing = submit(office, "asha", pf())
    english = draft(office, filing)["letter_text"]
    hindi = draft(office, filing, "hi-IN")["letter_text"]
    assert english.startswith("SIMULATED LETTER")
    assert "gap of 91 days between the two employers" in english
    assert "Gaps over 60 days need proof" in english
    assert "2023-03-31" in english
    assert "91 दिनों का अंतर" in hindi
    assert "सिमुलेटेड" in hindi


def test_the_corrected_end_date_is_proposed_for_acceptance(office: Office) -> None:
    # Asha's bank proof is in Devanagari, so this also needs the names to match across scripts.
    for who, person in (("asha", ASHA), ("ravi", RAVI)):
        refused = draft(office, submit(office, who, pf(person), "1"))
        assert refused["proposed_outcome"] == "REFUSED"
        assert len(refused["reasons"]) == 1
        fixed = draft(office, submit(office, who, pf(person, corrected=True), "2"))
        assert fixed["proposed_outcome"] == "ACCEPTED"


def test_the_other_unwritten_rules(office: Office) -> None:
    over = draft(office, submit(office, "asha", pf(corrected=True, claim=10**7), "1"))
    assert over["reasons"] == ["CLAIM_OVER_BALANCE: claim=10000000, balance=184500"]
    body = pf(corrected=True)
    body["fields"]["account_holder_name"] = "Sunita Kumari"
    other = draft(office, submit(office, "asha", body, "2"))
    assert other["reasons"][0].startswith("NAME_MISMATCH_BANK")
    body["declarations"] = [Declaration.NAME_VARIANT_SAME_PERSON]
    assert draft(office, submit(office, "asha", body, "3"))["proposed_outcome"] == "ACCEPTED"
    gap = pf(declarations=(Declaration.SERVICE_GAP_EXPLAINED,))
    assert draft(office, submit(office, "asha", gap, "4"))["proposed_outcome"] == "ACCEPTED"


def test_the_gap_limit_is_sixty_days() -> None:
    def gaps(start: str) -> list[str]:
        body = pf()
        body["fields"]["service_periods"][1]["start"] = start
        payload = FilingPayload.model_validate(body)
        return [f.rule for f in drafting.apply_rules(payload, "2026-A")]

    assert gaps("2023-05-31") == []  # 60 days after 2023-03-31
    assert gaps("2023-06-01") == ["SERVICE_GAP"]


def test_g01_the_rule_change_refuses_only_the_old_certificate(office: Office) -> None:
    old = submit(office, "ravi", exam(income_year=2025), "1")
    assert draft(office, old)["proposed_outcome"] == "ACCEPTED"
    with office.client() as public:
        assert public.get("/public/notices").json() == []
        first = public.post("/lab/rule-change").json()
        assert public.post("/lab/rule-change").json() == first
        listed = public.get("/public/notices", params={"task": "EXAM_FORM"}).json()
        assert public.get("/public/notices", params={"task": "PF_WITHDRAWAL"}).json() == []
        checklist = public.get("/public/checklists/EXAM_FORM").json()
    signed = SignedNotice.model_validate(first)
    assert listed == [first]
    assert signing.verify(office.key.public_key, signed.notice, signed.signature)
    assert "2026-04-01" in signed.notice.text_en
    assert (checklist["edition"], checklist["required_docs"]) == ("2026-B", ["PHOTO"])
    assert draft(office, old)["proposed_outcome"] == "REFUSED"
    newer = submit(office, "ravi", exam(income_year=2026), "2")
    assert draft(office, newer)["proposed_outcome"] == "ACCEPTED"


def test_an_amendment_takes_the_place_of_its_filing(office: Office) -> None:
    filing = submit(office, "asha", pf(), "1")
    with office.client("asha") as asha:
        amended = payload_json(
            asha.post(
                f"/filings/{filing}/amendments",
                json=pf(corrected=True),
                headers={"Idempotency-Key": "2"},
            )
        )["filing_id"]
    with office.client("officer") as officer:
        assert [r["filing_id"] for r in officer.get("/desk/queue").json()] == [amended]
        reply = officer.post(f"/desk/filings/{filing}/decision", json=decision())
    assert reply.json()["error"]["code"] == "SUPERSEDED"


def test_every_response_is_marked_and_the_clock_moves(office: Office) -> None:
    with office.client() as public:
        info = public.get("/public/info")
        missing = public.get("/nowhere")
        moved = public.post("/lab/clock", json={"advance_seconds": 86400 * 3}).json()
        back = public.post("/lab/clock", json={"advance_seconds": -1})
    assert info.json()["public_key"] == office.key.public_key
    assert info.headers["x-simulated"] == missing.headers["x-simulated"] == "true"
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    assert datetime.fromisoformat(moved["now"]) - datetime.now(UTC) > timedelta(days=2)
    assert back.status_code == 422


def test_an_amendment_sent_before_the_decision_still_gets_its_ack_after_it(office: Office) -> None:
    filing = submit(office, "asha", pf(), "1")
    with office.client("asha") as asha:

        def amend(key: str) -> httpx.Response:
            url = f"/filings/{filing}/amendments"
            return asha.post(url, json=pf(corrected=True), headers={"Idempotency-Key": key})

        first = amend("2")
        amended = payload_json(first)["filing_id"]
        with office.client("officer") as officer:
            url = f"/desk/filings/{amended}/decision"
            payload_json(officer.post(url, json=decision("Accepted.", "ACCEPTED")))
        again = amend("2")
        late = asha.post(
            f"/filings/{amended}/amendments", json=pf(), headers={"Idempotency-Key": "3"}
        )
        assert asha.get("/sends/3").status_code == 404
    assert (again.status_code, again.json()) == (200, first.json())
    assert late.json()["error"]["code"] == "ALREADY_DECIDED"
