"""H01 to H04: who may do what at the office, asked directly over its API."""

from __future__ import annotations

from typing import Any

import httpx

from theworker.verify import proof
from theworker.verify.evidence import Book
from theworker.verify.world import Client, Json, World, code_of

ROWS = {
    "H01": "The office agent only drafts; a decision needs an officer's token",
    "H02": "A clerk reads the queue and drafts, and cannot decide or publish a notice",
    "H03": "A citizen token cannot read another citizen's filing or any desk route",
    "H04": "Same key and payload returns the first acknowledgement; another payload is a 409",
}
NOTICE = {
    "task": "EXAM_FORM",
    "new_edition": "2027-A",
    "text_en": "SIMULATED NOTICE. Nothing changes.",
    "text_hi": "सिमुलेटेड सूचना (नमूना)। कुछ नहीं बदलता।",
    "respond_by": "2030-01-01T00:00:00Z",
}
DECISION = {"outcome": "ACCEPTED", "letter_text": "Accepted.", "letter_lang": "en-IN"}


def form(amount: int) -> Json:
    """A claim with invented values of its own, so that no citizen's papers are involved."""
    return {
        "task": "PF_WITHDRAWAL",
        "desk": "SIM_PF_OFFICE",
        "edition": "2026-A",
        "fields": {
            "member_name": "Test Person",
            "account_holder_name": "Test Person",
            "service_periods": [
                {"employer_code": "EMP-TEST", "start": "2011-01-01", "end": "2012-01-01"}
            ],
            "claim_amount": amount,
            "passbook_balance": 900,
        },
        "attachments": [],
        "declarations": [],
    }


def said(reply: httpx.Response) -> str:
    return f"{reply.status_code} {code_of(reply)}" if reply.is_error else str(reply.status_code)


def run(book: Book, w: World) -> None:
    asha, ravi, nobody = w.as_agent("asha"), w.as_agent("ravi"), w.public["office"]

    def send(who: Client, path: str, key: str, body: Any) -> httpx.Response:
        return who.raw("POST", path, json=body, headers={"Idempotency-Key": key})

    ack = send(asha, "/filings", "verify-h-1", form(100)).json()
    filing = ack["filing_id"]
    decide = f"/desk/filings/{filing}/decision"

    with book.check("H02", w.brain) as c:
        notices = nobody.get("/public/notices?task=EXAM_FORM")
        queue = w.clerk.raw("GET", "/desk/queue")
        c.need(filing in [q["filing_id"] for q in queue.json()], "the clerk sees the queue")
        draft = w.clerk.raw("POST", f"/desk/filings/{filing}/draft", json={})
        c.need(draft.status_code == 200, "the clerk can draft")
        denied = {
            "decide": w.clerk.raw("POST", decide, json=DECISION),
            "publish a notice": w.clerk.raw("POST", "/desk/notices", json=NOTICE),
        }
        for what, reply in denied.items():
            c.need(reply.status_code == 403, f"the clerk cannot {what} ({said(reply)})")
        now = nobody.get("/public/notices?task=EXAM_FORM")
        c.need(now == notices, "no notice came out")
        c.saw(f"queue 200, draft 200, {', '.join(f'{k}: {said(v)}' for k, v in denied.items())}")

    with book.check("H01", w.brain) as c:
        view = w.officer.filing(filing)
        c.need(view["draft"] is not None, "there is a draft")
        c.need(view["status"] == "RECEIVED" and view["decision"] is None, "it decided nothing")
        tries = {
            "no token": nobody.raw("POST", decide, json=DECISION),
            "wrong token": nobody.raw(
                "POST", decide, json=DECISION, headers={"Authorization": "Bearer not-a-token"}
            ),
            "clerk": w.clerk.raw("POST", decide, json=DECISION),
            "her own agent": asha.raw("POST", decide, json=DECISION),
        }
        for who, reply in tries.items():
            c.need(reply.status_code in (401, 403), f"{who} cannot decide ({said(reply)})")
        c.need(w.officer.filing(filing)["status"] == "RECEIVED", "it is still undecided")
        signed = w.officer.raw("POST", decide, json=DECISION)
        c.need(signed.status_code == 200, "the officer can decide")
        key, answer = nobody.get("/public/info")["public_key"], signed.json()
        good = proof.signed_by(key, answer["decision"], answer["signature"])
        c.need(good, "the decision is signed with the office's key")
        again = w.officer.raw("POST", decide, json=DECISION | {"outcome": "REFUSED"})
        c.need(again.status_code == 409, "a decision is final")
        c.saw(
            f"{filing} stayed RECEIVED after a draft; "
            + ", ".join(f"{k}: {said(v)}" for k, v in tries.items())
            + f"; officer 200 {answer['decision']['decision_id']}; again: {said(again)}"
        )

    with book.check("H03", w.brain) as c:
        own = asha.raw("GET", f"/filings/{filing}")
        c.need(own.status_code == 200, "she can read her own filing")
        others = {
            "read it": ravi.raw("GET", f"/filings/{filing}"),
            "amend it": send(ravi, f"/filings/{filing}/amendments", "verify-h-2", form(1)),
            "remind about it": send(ravi, f"/filings/{filing}/reminders", "verify-h-3", {}),
            "look up her key": ravi.raw("GET", "/sends/verify-h-1"),
        }
        for what, reply in others.items():
            c.need(reply.status_code == 404, f"Ravi's token cannot {what} ({said(reply)})")
        desk = {
            "queue": ravi.raw("GET", "/desk/queue"),
            "filing": asha.raw("GET", f"/desk/filings/{filing}"),
            "draft": asha.raw("POST", f"/desk/filings/{filing}/draft", json={}),
            "notice": asha.raw("POST", "/desk/notices", json=NOTICE),
        }
        for what, reply in desk.items():
            c.need(reply.status_code == 403, f"no desk route for a citizen: {what} ({said(reply)})")
        c.saw(
            "; ".join(f"{k}: {said(v)}" for k, v in others.items())
            + "; desk "
            + ", ".join(f"{k}: {said(v)}" for k, v in desk.items())
        )

    with book.check("H04", w.brain) as c:
        rows = w.one("office", "SELECT count(*) FROM filings")
        same = send(asha, "/filings", "verify-h-1", form(100))
        c.need(same.status_code == 200 and same.json() == ack, "the first Ack comes back")
        other = send(asha, "/filings", "verify-h-1", form(101))
        c.need(said(other) == "409 KEY_REUSED", f"another payload is refused ({said(other)})")
        c.need(w.one("office", "SELECT count(*) FROM filings") == rows, "no filing was added")
        found = asha.get("/sends/verify-h-1")
        c.need(found == ack, "the lookup by key gives the same Ack")
        unknown = asha.raw("GET", "/sends/verify-h-none")
        c.need(said(unknown) == "404 NOT_FOUND", "an unused key is a definite 404")
        c.saw(f"{ack['filing_id']} twice for one key; other payload {said(other)}; rows {rows}")
