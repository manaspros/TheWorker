"""A02 with the real Sarvam, and the rows that rest on evidence that other scripts produced.

This is the only module that spends money: about Rs 1.2 a run, for one spoken sentence, its
transcript, one plan and the two papers that the filing needs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from pydantic import SecretStr

from theworker.contracts import DocKind
from theworker.sarvam.client import connect
from theworker.sarvam.errors import SarvamError
from theworker.sarvam.settings import SarvamSettings
from theworker.stack import OPS, ROOT
from theworker.verify.evidence import Book, Check
from theworker.verify.world import HINDI_PF, World, read_only

ROWS_VOICE = {
    "A02": "Hindi audio in, filing out, with live Bulbul and Saaras and their request IDs"
}
ROWS_RECORDS = {
    "I01": "Every Sarvam product has a live request ID that is also in the spending ledger",
    "K01": "Comparison: 60 cases, 40 and 20, three arms, one model and budget, raw counts",
}
ROWS_SCREENS = {
    "J01": "The browser story at 390 px, Hindi and English, with screenshots (tests/e2e)",
}
MOST_RUPEES = 3
PAPERS = (DocKind.PASSBOOK, DocKind.BANK_PROOF)
EVIDENCE = ROOT / "docs" / "evidence"
PRODUCTS = {
    "Saaras": "saaras",
    "Bulbul": "bulbul",
    "105B": "chat",
    "Managed Agents": "managed_agents",
    "Prism": "prism",
    "Document AI": "document_ai_parse",
    "Translate": "translate",
    "Transliterate": "transliterate",
    "Language detection": "language_detection",
    "Token Factory": "token_factory",
}


def has_key() -> bool:
    return SarvamSettings().key() is not None


def standalone_voice(book: Book) -> None:
    if not has_key():
        book.did_not_run("A02", "no SARVAM_API_KEY, so nothing was spoken or heard live")
        return
    with (
        book.check("A02", "sarvam, live") as c,
        World("live", brain="sarvam", shared_ledger=True) as w,
    ):
        last = int(w.one("ops", "SELECT coalesce(max(entry_id), 0) FROM ledger"))
        asha = w.asha
        for kind in PAPERS:
            asha.add_papers([kind])
        ledger = SecretStr(w.stack.config["ops_database_url"])
        try:
            sarvam = connect(SarvamSettings(tw_ops_database_url=ledger))
            audio = sarvam.bulbul.speak(HINDI_PF, "hi-IN", purpose="VERIFY_REQUEST")
        except SarvamError as problem:
            raise RuntimeError(f"Bulbul did not speak: {problem}") from None
        told = asha.post("/tell/voice", files={"audio": ("asha.wav", audio, "audio/wav")})
        case = asha.wait(told["case_id"], "AWAITING_APPROVAL", "NEEDS_INPUT")
        c.need(told["task"] == "PF_WITHDRAWAL", f"the plan is a PF withdrawal ({told['task']})")
        c.need(told["lang"] == "hi-IN", f"it was heard as Hindi ({told['lang']})")
        c.need("पीएफ" in told["heard"] or "PF" in told["heard"].upper(), "the transcript names PF")
        c.need(told["brain"] == "sarvam", f"105B made the plan ({told['brain']})")
        questions = [q["code"] for q in case["questions"]]
        if c.need(case["state"] == "AWAITING_APPROVAL", f"a draft is ready {questions}"):
            asha.approve(case["case_id"])
            filed = asha.wait(case["case_id"], "FILED")
            held = w.officer.filing(filed["filing_id"])
            c.need(held["payload"] == case["draft"], "the office holds what she approved")
            c.saw(f"heard '{told['heard']}' in {len(audio)} bytes; filed {filed['filing_id']}")
        # Other copies may spend at the same time: these are the calls that this run explains.
        purposes = ("VERIFY_REQUEST", "HEAR_REQUEST", "PLAN", "READ_PAPER", "PAPER_FIELDS")
        calls = w.rows(
            "ops",
            "SELECT product, purpose, request_id, cost_inr, http_status FROM ledger"
            " WHERE entry_id > %s AND status = 'SETTLED' ORDER BY entry_id",
            (last,),
        )
        mine = [x for x in calls if x["purpose"] in purposes]
        for product in ("bulbul", "saaras", "chat"):
            ids = [x["request_id"] for x in mine if x["product"] == product and x["request_id"]]
            c.need(bool(ids), f"{product} answered with a request ID")
            c.saw(f"{product} {', '.join(ids[:2])}")
        spent = sum(x["cost_inr"] for x in calls)
        c.need(spent < MOST_RUPEES, f"the run cost less than Rs {MOST_RUPEES} ({spent})")
        c.saw(f"spent Rs {spent:.4f} in {len(calls)} calls, before GST")


# --- evidence made by others -------------------------------------------------------------


def standalone_records(book: Book) -> None:
    with book.check("I01", "sarvam, live earlier") as c:
        _products(c)
    with book.check("K01", "sarvam, live earlier") as c:
        for name, folder in ROUNDS.items():
            _comparison(c, name, folder)
        c.saw("counts are accepted first time/faults caught/false warnings/values leaked/failures")


def _products(c: Check) -> None:
    record = json.loads((EVIDENCE / "sarvam-live.json").read_text("utf-8"))
    c.need(record["live"] is True, "the record says that it was live")
    with read_only(OPS) as conn:
        rows = conn.execute("SELECT * FROM ledger WHERE request_id IS NOT NULL").fetchall()
    known = {r["request_id"]: r for r in rows}
    missing: list[str] = []
    found: list[str] = []
    for name, product in PRODUCTS.items():
        ids = [x["request_id"] for x in record["calls"] if x["product"] == product]
        there = [i for i in ids if i in known and known[i]["product"] == product]
        (found if there else missing).append(f"{name} {there[0] if there else ''}".strip())
    c.need(not missing, f"each has a request ID in the ledger too {missing}")
    failed = [p["product"] for p in record["products"] if p["status"] not in ("OK", "BLOCKED")]
    c.need(not failed, f"no product failed {failed}")
    blocked = {p["product"]: p["detail"] for p in record["products"] if p["status"] == "BLOCKED"}
    c.need(set(blocked) <= {"voice_agents"}, f"only Voice Agents is blocked {sorted(blocked)}")
    c.need(all(blocked.values()), "and the reason is stated")
    c.saw(f"record of {record['generated_at']}; {'; '.join(found)}")
    c.saw(f"Voice Agents never called: {blocked.get('voice_agents', 'no reason needed')}")


def _comparison(c: Check, name_of_round: str, folder: Path) -> None:
    runs = [json.loads(p.read_text("utf-8")) for p in sorted(folder.glob("run-*.json"))]
    c.need(bool(runs), f"{name_of_round} has results")
    for run in runs:
        n = run["run"]
        c.need(run["dry_run"] is False, f"run {n} was not a dry run")
        c.need(run["learning_cases"] == 40, f"run {n} learned from 40")
        c.need(len(run["cases"]) == 20, f"run {n} held out 20, not {len(run['cases'])}")
        c.need(len(run["arms"]) == 3, f"run {n} has three arms")
        for name, arm in run["arms"].items():
            counts = [arm[k] for k in COUNTS]
            c.need(all(isinstance(x, int) for x in counts), f"{name} has raw counts")
            rows = [case["arms"][name] for case in run["cases"]]
            again = [
                sum(r["accepted_first_time"] for r in rows),
                sum(len(r["faults_caught"]) for r in rows),
                sum(len(r["false_warnings"]) for r in rows),
            ]
            c.need(counts[:3] == again, f"{name}'s counts match its 20 cases {counts[:3]} {again}")
        calls = {arm["deciding_spent"]["calls"] for arm in run["arms"].values()}
        c.need(len(calls) == 1, f"every arm had the same number of deciding calls {calls}")
        shown = "; ".join(
            f"{name} {'/'.join(str(arm[k]) for k in COUNTS)}" for name, arm in run["arms"].items()
        )
        c.saw(f"{name_of_round}, run {n} {run['model']}: {shown}")
    c.need(len({r["model"] for r in runs}) == 1, "one model in every run")
    c.need(len({json.dumps(r["settings"], sort_keys=True) for r in runs}) == 1, "one budget")
    c.need(len({r["case_set_sha256"] for r in runs}) == 1, "one set of cases")


ROUNDS = {
    "round 1": EVIDENCE / "comparison",
    "round 2": EVIDENCE / "comparison" / "round2",
}
COUNTS = (
    "accepted_first_time",
    "faults_caught",
    "false_warnings",
    "private_values_leaked",
    "failures",
)


def standalone_screens(book: Book) -> None:
    test = ROOT / "tests" / "e2e" / "test_story.py"
    folder = EVIDENCE / "screens"
    with book.check("J01", "rules") as c:
        before = {p: p.stat().st_mtime_ns for p in folder.glob("*.png")}
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "pytest", str(test), "-q", "-x", "--no-header"],
            cwd=ROOT,
            env=os.environ | {"PYTHONUTF8": "1"},
            capture_output=True,
            encoding="utf-8",
            timeout=540,
        )
        lines = [x for x in done.stdout.splitlines() if x.strip()]
        why = next((x[1:].strip() for x in lines if x.startswith("E  ")), "")
        c.need(done.returncode == 0, f"pytest ended with {done.returncode}: {why}")
        c.need(" passed" in (lines or [""])[-1], f"it says so itself: {(lines or [''])[-1]}")
        shots = [p for p in folder.glob("*.png") if before.get(p) != p.stat().st_mtime_ns]
        c.need(len(shots) >= 8, f"it took new screenshots ({len(shots)})")
        c.saw(f"{(lines or [''])[-1]}; {len(shots)} new screenshots in docs/evidence/screens")
