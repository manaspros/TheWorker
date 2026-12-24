"""The story of SPEC section 1, told over HTTP by the two citizens and a scripted officer."""

from __future__ import annotations

import time
from datetime import date

from theworker.contracts import DocKind
from theworker.verify import office, proof, secrecy
from theworker.verify.evidence import Book
from theworker.verify.procs import Watched
from theworker.verify.world import (
    DAY,
    ENGLISH_EXAM,
    ENGLISH_PF,
    HINDI_EXAM,
    HINDI_PF,
    Json,
    World,
    until,
)

ROWS = {
    "A01": "Asha to Ravi, end to end, over HTTP between separate processes and databases",
    "A03": "The refused payload FAILs the drafted check and the fixed payload PASSes it",
    "A04": "Ravi's borrowed skill is a candidate, runs in his agent and warns before he files",
    "A05": "Follow-ups on days 3 and 7 of the moved clock, the second after a worker was killed",
    "E04": "A borrowed skill that claims 'supported' starts as candidate with zero local evidence",
    "G01": "Rule change: Ravi gets a drafted fix that waits, Asha gets 'nothing to do' and why",
    **secrecy.ROWS,
    **office.ROWS,
}
NOTE = "OFFICER-NOTE-7K2 the clerk thinks this one is odd"


def run(book: Book, w: World) -> None:
    asha, ravi, officer = w.asha, w.ravi, w.officer
    office_key = w.public["office"].get("/public/info")["public_key"]
    with book.check("A01", w.brain) as c:
        pids = {p: w.stack.pid(p) for p in w.stack.processes()}
        c.saw(f"processes {', '.join(f'{p}={n}' for p, n in pids.items())}")
        c.need(len(set(pids.values())) == len(pids), "every part is its own process")
        names = {w.database(p) for p in ("office", "agent_asha", "agent_ravi")}
        c.saw(f"databases {', '.join(sorted(names))}")

        # Asha: first filing
        asha.add_papers()
        case = asha.draft(HINDI_PF)
        case_id, first = case["case_id"], case["approval"]
        c.saw(f"Asha said '{case['heard']}' ({case['lang']}), case {case_id}")
        c.need(case["heard"] == HINDI_PF and case["lang"] == "hi-IN", "the request is shown back")
        c.need(first["action"] == "FILE", "the first approval is to FILE")
        c.need(proof.digest(first["preview"]) == first["payload_hash"], "preview hashes as shown")
        c.need(w.filings_of("asha") == 0, "nothing reached the office before her approval")
        asha.grant(first)
        filed = asha.wait(case_id, "FILED")["filing_id"]
        held = officer.filing(filed)
        c.saw(f"first filing {filed}, payload {held['payload_hash'][:12]}")
        c.need(held["payload"] == first["preview"], "the office holds exactly what she approved")

        follow_ups(book, w, case_id, filed)

        # The refusal, the check and the fix
        refused = officer.follow_draft(filed, note=NOTE)["decision"]
        c.need(refused["outcome"] == "REFUSED", "the officer refused the first filing")
        c.need("simulated" in refused and refused["simulated"] is True, "the letter is simulated")
        case = asha.wait(case_id, "AWAITING_APPROVAL")
        second, letters = case["approval"], [e["code"] for e in case["timeline"]]
        c.need(second["action"] == "REFILE", "the new approval is to REFILE")
        c.need("REFUSED" in letters and "CHECK_DRAFTED" in letters, "the letter led to a check")
        c.need(w.filings_of("asha") == 1, "nothing was filed again without her approval")
        skill_id = check_proven(book, w, case, first["preview"], second["preview"])

        [activate] = asha.pending("ACTIVATE_SKILL")
        asha.grant(activate)
        asha.wait_skill(skill_id, "candidate")
        asha.grant(second)
        refiled = asha.wait(case_id, "FILED")["filing_id"]
        c.need(refiled != filed and w.filings_of("asha") == 2, "the office has two filings")
        accepted = officer.follow_draft(refiled)["decision"]
        c.need(accepted["outcome"] == "ACCEPTED", "the officer accepted the second filing")
        done = asha.wait(case_id, "DONE")
        problem = proof.receipt_problem(
            done["receipt"], office_key, refiled, second["approval_id"], second["payload_hash"]
        )
        c.need(not problem, f"her case closed on a receipt for this very filing {problem}")
        c.saw(f"refiled {refiled}, receipt {done['receipt']['decision']['decision_id']} verifies")

        # The profile
        held_skill = asha.wait_skill(skill_id, "supported")
        c.need(held_skill["evidence"]["accepted_after_pass"] == 1, "one accepted filing backs it")
        publish = asha.post(f"/skills/{skill_id}/publish")
        c.need(not _public_skills(w, "asha"), "nothing is public before she approves")
        asha.grant(publish)
        [shown] = _public_skills(w, "asha")
        asha_key = w.public["asha"].get("/public/profile")["public_key"]
        c.need(proof.skill_signature_holds(shown, asha_key), "the public skill's signature holds")
        c.saw(f"public skill {skill_id} v1, signature verified with her profile key")

        # Ravi borrows it and files once
        ravi.add_papers([k for k in DocKind if k is not DocKind.SERVICE_LETTER])
        borrow(book, w, skill_id)
        case = ravi_files(book, w, skill_id)
        ravi.grant(case["approval"])
        only = ravi.wait(case["case_id"], "FILED")["filing_id"]
        decision = officer.follow_draft(only)["decision"]
        c.need(decision["outcome"] == "ACCEPTED", "his first filing was accepted")
        done = ravi.wait(case["case_id"], "DONE")
        problem = proof.receipt_problem(
            done["receipt"],
            office_key,
            only,
            case["approval"]["approval_id"],
            case["approval"]["payload_hash"],
        )
        c.need(not problem, f"his case closed on a receipt for this very filing {problem}")
        c.need(w.filings_of("ravi") == 1, "Ravi needed one filing")
        c.saw(f"Ravi filed once: {only}, accepted; office rows Asha=2 Ravi=1")
        ravi.wait_skill(skill_id, "supported")

        rule_change(book, w)
        c.need(book.rows["G01"].passed, "the rule change reached both people as G01 says")
    secrecy.run(book, w, NOTE)
    office.run(book, w)


def _public_skills(w: World, who: str) -> list[Json]:
    found: list[Json] = w.public[who].get("/public/profile")["skills"]
    return found


def follow_ups(book: Book, w: World, case_id: str, filing_id: str) -> None:
    with book.check("A05", w.brain) as c:
        w.advance(3 * DAY - 600)
        time.sleep(2)
        c.need(w.reminders_of("asha") == 0, "no reminder ten minutes before day 3")
        w.advance(700)
        until(lambda: w.reminders_of("asha") == 1, "the day 3 reminder at the office")
        w.asha.wait_event(case_id, "REMINDED")
        old = w.asha.worker_pid()
        with Watched(old) as worker:
            w.asha.post("/lab/kill", {"point": "NOW"})
            gone = worker.wait_gone(20)
            c.need(gone, f"worker {old} is gone")
            c.saw(f"after day 3, worker pid {old} ended with exit code {worker.exit_code()}")
        w.advance(4 * DAY - 700)
        new = w.asha.new_worker(old)
        time.sleep(2)
        c.need(w.reminders_of("asha") == 1, "no second reminder before day 7")
        w.advance(700)
        until(lambda: w.reminders_of("asha") == 2, "the day 7 reminder at the office")
        w.asha.wait_event(case_id, "REMINDED", count=2)
        days = w.rows(
            "office",
            "SELECT round(extract(epoch FROM s.received_at - f.received_at) / 86400, 2) AS day"
            " FROM sends s JOIN filings f USING (filing_id)"
            " WHERE s.kind = 'REMIND' AND filing_id = %s ORDER BY 1",
            (filing_id,),
        )
        found = [float(d["day"]) for d in days]
        c.need([int(d) for d in found] == [3, 7], f"reminders on days 3 and 7, not {found}")
        c.saw(f"reminders in the office's table on days {found}, the second by worker pid {new}")


def check_proven(book: Book, w: World, case: Json, refused: Json, fixed: Json) -> str:
    """The product says FAIL and PASS. Here the gap is measured again from both payloads."""
    drafted = next(e["data"] for e in case["timeline"] if e["code"] == "CHECK_DRAFTED")
    skill_id = str(drafted["skill_id"])
    with book.check("A03", w.brain) as c:
        [check] = drafted["checks"]
        proven = next(e["data"] for e in case["timeline"] if e["code"] == "CHECK_PROVEN")
        before, after = proof.longest_gap(refused), proof.longest_gap(fixed)
        c.need(check["op"] == "MAX_GAP_DAYS", "the check is about the service gap")
        c.need(before > check["max_days"], "the refused payload breaks the limit")
        c.need(after <= check["max_days"], "the fixed payload keeps to it")
        c.need((proven["refused"], proven["fixed"]) == ("FAIL", "PASS"), "the agent says the same")
        c.need(case["field_sources"]["service_periods"] == "SERVICE_LETTER", "from her letter")
        c.need(drafted["by"] == "rules" or w.brain != "rules", "the evidence names the brain")
        c.saw(
            f"{skill_id}: at most {check['max_days']} days; refused payload has {before},"
            f" fixed payload has {after}; drafted by {drafted['by']}"
        )
    return skill_id


def borrow(book: Book, w: World, skill_id: str) -> None:
    with book.check("E04", w.brain) as c:
        w.ravi.post("/peers/request-skill", {"peer": "asha", "task": "PF_WITHDRAWAL"})
        answered = until(
            lambda: next(
                (r for r in w.ravi.get("/peers/requests") if r["status"] == "ANSWERED"), None
            ),
            "Asha's agent to answer",
        )
        [sent] = _public_skills(w, "asha")
        got = w.ravi.skill(skill_id)
        if not c.need(got is not None, "Ravi's agent holds the skill") or got is None:
            return
        c.need(sent["status"] == "supported", "the peer claims 'supported'")
        c.need(got["status"] == "candidate" and got["origin"] == "borrowed", "it is a candidate")
        c.need(set(got["evidence"].values()) == {0}, "its local evidence is zero")
        c.need(got["claimed_evidence"] == sent["evidence"], "the claim is kept apart")
        c.saw(
            f"request {answered['request_id']}; peer claims {sent['status']} with"
            f" {sent['evidence']['accepted_after_pass']} accepted; here {got['status']}"
            f" with {got['evidence']['accepted_after_pass']}"
        )


def ravi_files(book: Book, w: World, skill_id: str) -> Json:
    case = w.ravi.draft(ENGLISH_PF)
    case_id = case["case_id"]
    with book.check("A04", w.brain) as c:
        warned = [x for x in case["warnings"] if x["skill_id"] == skill_id]
        c.need([x["result"] for x in warned] == ["FAIL"], "the skill warns FAIL on his draft")
        status = (w.ravi.skill(skill_id) or {}).get("status")
        c.need(status == "candidate", "it is still a candidate when it warns")
        c.need(w.filings_of("ravi") == 0, "the office has nothing from Ravi yet")
        runs = w.rows(
            "agent_ravi", "SELECT result, at FROM skill_runs WHERE case_id = %s", (case_id,)
        )
        c.need([r["result"] for r in runs] == ["FAIL"], "his own agent recorded the run")
        gap = proof.longest_gap(case["draft"])
        # He has not shown his service letter yet, so that is the first thing it asks for.
        [first, *_] = warned[0]["moves"]
        c.need(first.get("needs_doc") == "SERVICE_LETTER", f"it asks for the letter first {first}")
        w.ravi.add_papers([DocKind.SERVICE_LETTER])
        move = until(
            lambda: next(
                (
                    m
                    for x in w.ravi.case(case_id)["warnings"]
                    for m in x["moves"]
                    if m.get("available")
                ),
                None,
            ),
            "a move that the letter makes possible",
        )
        w.ravi.post(f"/cases/{case_id}/moves", {"move": move})
        fixed = until(
            lambda: (
                now
                if (now := w.ravi.case(case_id))["state"] == "AWAITING_APPROVAL"
                and not now["warnings"]
                else None
            ),
            "Ravi's draft without the warning",
        )
        c.need(proof.longest_gap(fixed["draft"]) <= 60, "the offered move closes the gap")
        c.need(fixed["draft"]["declarations"] == [], "he had to state nothing")
        old = w.ravi.approval(case["approval"]["approval_id"])["status"]
        c.need(old == "SUPERSEDED", f"the approval of the draft with the gap is void ({old})")
        c.saw(
            f"warned on a gap of {gap} days with 0 filings at the office; asked for"
            f" {first['needs_doc']}; after {move['move']} from {move.get('doc')} the gap is"
            f" {proof.longest_gap(fixed['draft'])}, declarations 0"
        )
        case = fixed
    return case


def rule_change(book: Book, w: World) -> None:
    with book.check("G01", w.brain) as c:
        his, hers = w.ravi.file(ENGLISH_EXAM), w.asha.file(HINDI_EXAM)
        c.need(hers["draft"]["fields"]["fee_concession"] is False, "Asha claims no concession")
        c.need(his["draft"]["fields"]["fee_concession"] is True, "Ravi claims the concession")
        before = {p: w.filings_of(p) for p in ("asha", "ravi")}
        notice = w.officer.post("/lab/rule-change")["notice"]
        affected = w.ravi.wait(his["case_id"], "AWAITING_APPROVAL")
        reason = w.asha.wait_event(hers["case_id"], "NOTHING_TO_DO")["data"]
        time.sleep(2)
        c.need({p: w.filings_of(p) for p in before} == before, "nothing was sent on its own")
        approval = affected["approval"]
        papers = {a["kind"]: a["issued_on"] for a in approval["preview"]["attachments"]}
        c.need(approval["action"] == "AMEND", "Ravi is asked to approve an AMEND")
        issued = papers.get(DocKind.INCOME_CERTIFICATE)
        good = issued is not None and date.fromisoformat(issued) >= date(2026, 4, 1)
        c.need(good, "the fix attaches a certificate issued on or after 2026-04-01")
        why = [(r["code"], r.get("field"), r.get("value")) for r in reason["reasons"]]
        c.need(why == [("DOES_NOT_APPLY", "fee_concession", False)], f"Asha is told why: {why}")
        c.need(w.asha.case(hers["case_id"])["state"] == "FILED", "Asha's form stays filed")
        c.need(w.asha.case(hers["case_id"])["approval"] is None, "Asha is asked for nothing")
        w.ravi.grant(approval)
        amended = w.ravi.wait(his["case_id"], "FILED")["filing_id"]
        outcome = w.officer.follow_draft(amended)["decision"]["outcome"]
        c.need(outcome == "ACCEPTED", "the amended form is accepted")
        w.ravi.wait(his["case_id"], "DONE")
        c.saw(
            f"notice {notice['notice_id']} {notice['old_edition']}→{notice['new_edition']}; Ravi:"
            f" amendment {amended} with a certificate of {issued}, accepted; Asha: {why[0]}"
        )
