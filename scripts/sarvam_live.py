"""One small real call for each Sarvam product, on invented content, with the answer checked.

    uv run python scripts/sarvam_live.py [--max-rs 4]

Writes docs/evidence/sarvam-live.json and .md, and exits with 1 if any product failed. The rows come
from the spending ledger, so each one is a request that was really sent. A run whose transport was
given its connection from outside, as in the tests, cannot write them.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from theworker import stack
from theworker.agent import names, reading
from theworker.agent.brain import RefusalKind
from theworker.agent.brain_sarvam import SarvamBrain
from theworker.common import db, ids
from theworker.contracts import (
    CheckResult,
    Desk,
    DocKind,
    FieldName,
    FilingPayload,
    MaxGapDays,
    Move,
    Outcome,
    ServicePeriod,
    SkillBody,
    SkillStatus,
    TakeFieldFromDoc,
    Task,
)
from theworker.demo.people import ASHA
from theworker.office import draft as office
from theworker.sarvam import ledger as ledger_module
from theworker.sarvam.client import Sarvam
from theworker.sarvam.errors import SarvamError
from theworker.sarvam.ledger import CAP_INR, Ledger
from theworker.sarvam.managed_agents import ManagedAgents, Mirror
from theworker.sarvam.prepare import prepare_case
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.token_factory import Speech, TestCitizen
from theworker.sarvam.tools import CheckOutcome, PaperOnFile
from theworker.sarvam.transport import Transport
from theworker.sarvam.voice_agents import ConsentMissing, VoiceAccount, VoiceAgents
from theworker.skills import checks

OUT = Path(__file__).resolve().parents[1] / "docs" / "evidence"
PF_REQUEST = "मेरा पीएफ निकलवा दो"
PASSBOOK = ASHA.papers[0]
BLOCKED = "needs a workspace key, an agent and a KYC phone number from the console"


class RunLedger(Ledger):
    """Remembers its own lines, because other processes may be writing to the same ledger."""

    def __init__(self, pool: db.Pool, cap: Decimal = CAP_INR) -> None:
        super().__init__(pool, cap)
        self.pool = pool
        self.entries: list[int] = []

    def reserve(self, product: str, model: str, purpose: str, worst_case: Decimal) -> int:
        entry = super().reserve(product, model, purpose, worst_case)
        self.entries.append(entry)
        return entry


@dataclass(frozen=True)
class Verdict:
    product: str
    what: str
    status: str  # OK, FAILED or BLOCKED
    detail: str = ""


@dataclass
class Report:
    verdicts: list[Verdict] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(v.status == "FAILED" for v in self.verdicts)


class WrongAnswer(Exception):
    """The call worked and the answer is not right. The text goes into the evidence."""


def expect(condition: bool, otherwise: str) -> None:
    if not condition:
        raise WrongAnswer(otherwise)


# --- the invented case -----------------------------------------------------------------------


def _filing(first_job_ends: date) -> FilingPayload:
    return FilingPayload(
        task=Task.PF_WITHDRAWAL,
        desk=Desk.SIM_PF_OFFICE,
        edition="2026-A",
        fields={
            FieldName.SERVICE_PERIODS: [
                ServicePeriod(
                    employer_code="EMP-NEELAM", start=date(2020, 4, 1), end=first_job_ends
                ),
                ServicePeriod(
                    employer_code="EMP-SAGAR", start=date(2023, 7, 1), end=date(2026, 8, 31)
                ),
            ]
        },
        attachments=[],
    )


REFUSED, FIXED = _filing(date(2023, 3, 31)), _filing(date(2023, 6, 30))
_FACTS = {"first": "EMP-NEELAM", "ended": "2023-03-31", "second": "EMP-SAGAR"}
_FACTS |= {"began": "2023-07-01", "days": "91"}
LETTER = office.template_letter(Outcome.REFUSED, [office.Finding("SERVICE_GAP", _FACTS)], "hi-IN")
GAP = MaxGapDays(op="MAX_GAP_DAYS", field=FieldName.SERVICE_PERIODS, max_days=60)
FIX = TakeFieldFromDoc(
    move="TAKE_FIELD_FROM_DOC", field=FieldName.SERVICE_PERIODS, doc=DocKind.SERVICE_LETTER
)


def _today() -> date:
    return datetime.now(UTC).date()


class OneCase:
    """The service letter has the right date, and only the right move puts it into the draft."""

    task = Task.PF_WITHDRAWAL

    def __init__(self) -> None:
        self.payload = REFUSED

    def papers(self) -> list[PaperOnFile]:
        return [
            PaperOnFile(kind=DocKind.PASSBOOK, supplies=[FieldName.MEMBER_NAME]),
            PaperOnFile(kind=DocKind.SERVICE_LETTER, supplies=[FieldName.SERVICE_PERIODS]),
        ]

    def run_checks(self) -> list[CheckOutcome]:
        result = checks.evaluate(GAP, self.payload, _today(), names.match)
        return [CheckOutcome(check=GAP, result=result)]

    def propose(self, move: Move) -> bool:
        if move == FIX:
            self.payload = FIXED
        return move == FIX


# --- one function for each group of products -------------------------------------------------

Done = list[tuple[str, str]]  # (product, what was shown to be right)


def speech_and_plan(sarvam: Sarvam) -> Done:
    brain = SarvamBrain(sarvam)
    sound = brain.speak(PF_REQUEST, "hi-IN")
    heard = brain.hear(sound)
    expect(heard.lang == "hi-IN", f"heard {heard.lang}")
    # The rules judge the transcript, so that 105B is not marking its own work.
    expect(reading.request_task(heard.text) is Task.PF_WITHDRAWAL, "the transcript lost the PF")
    plan = brain.plan(heard.text)
    expect(plan.by == "sarvam", f"the rules answered: {brain.answers[-1].why}")
    expect(plan.task is Task.PF_WITHDRAWAL, f"planned {plan.task}")
    return [
        ("bulbul", "spoke the Hindi PF request, and Saaras understood it"),
        ("saaras", "heard Bulbul's audio as Hindi and as a PF request"),
        ("chat", "planned PF_WITHDRAWAL from the transcript"),
    ]


def refusal_to_check(sarvam: Sarvam) -> Done:
    brain = SarvamBrain(sarvam)
    draft = brain.draft_check(LETTER, REFUSED)
    if draft is None or draft.by != "sarvam":
        raise WrongAnswer(f"no draft from Sarvam: {brain.answers[-1].why}")
    for payload, wanted in ((REFUSED, CheckResult.FAIL), (FIXED, CheckResult.PASS)):
        got = checks.overall(
            checks.evaluate(c, payload, _today(), names.match) for c in draft.checks
        )
        expect(got is wanted, f"the check says {got.value}, not {wanted.value}")
    return [("chat", "its check fails on the refused filing and passes on the fixed one")]


def refusal_sorted(sarvam: Sarvam) -> Done:
    brain = SarvamBrain(sarvam)
    found = brain.sort_refusal(LETTER)
    expect(found.by == "sarvam", f"the rules answered: {brain.answers[-1].why}")
    expect(found.kind is RefusalKind.SERVICE_GAP, f"sorted as {found.kind.value}")
    return [("prism", "sorted the Hindi refusal letter as SERVICE_GAP")]


def paper_read(sarvam: Sarvam) -> Done:
    brain = SarvamBrain(sarvam)
    path = ASHA.path(PASSBOOK)
    expect(path.exists(), "the demo passbook is not there")
    got = brain.read_paper(DocKind.PASSBOOK, path.read_bytes(), "application/pdf")
    expect(got.by == "sarvam", f"the rules answered: {brain.answers[-1].why}")
    # The renderer's own table is the truth, not another reading of the page.
    printed: dict[str, list[str]] = {}
    for label, value in PASSBOOK.lines:
        printed.setdefault(label.casefold(), []).append(value)
    expect(got.fields == reading.fields_from(DocKind.PASSBOOK, printed), "a field is wrong")
    expect(got.issued_on == PASSBOOK.issued_on, "the date of issue is wrong")
    return [("document_ai_parse", "read the demo passbook; every field equals what was printed")]


def fields_extracted(sarvam: Sarvam) -> Done:
    schema = {
        "type": "object",
        "properties": {
            "member_name": {"type": "string", "description": "name of the member"},
            "passbook_balance": {"type": "integer", "description": "balance in rupees"},
            "nominee": {"type": "string", "description": "name of the nominee"},
        },
    }
    data = ASHA.path(PASSBOOK).read_bytes()
    got = sarvam.documents.extract(
        data, "application/pdf", schema, purpose="LIVE_CHECK", language="en-IN"
    )
    expect(got.found == {"member_name": ASHA.name, "passbook_balance": 184500}, "a field is wrong")
    expect(got.missing == ("nominee",), "it did not report the missing nominee")
    return [("document_ai_extract", "two fields right; the absent nominee is 'not found'")]


def translated(sarvam: Sarvam) -> Done:
    text = SarvamBrain(sarvam).translate("मेरी पेंशन रुक गई है।", "hi-IN", "en-IN").casefold()
    expect("pension" in text and "stop" in text, "the translation lost the meaning")
    return [("translate", "the English sentence keeps 'pension' and 'stopped'")]


def names_compared(sarvam: Sarvam) -> Done:
    brain = SarvamBrain(sarvam)
    same = brain.names_match(ASHA.name_hi, ASHA.name)
    expect(brain.answers[-1].by == "sarvam", f"the rules answered: {brain.answers[-1].why}")
    expect(same is CheckResult.PASS, f"the same person gave {same.value}")
    other = brain.names_match("रवि कुमार", "Meena Devi")
    expect(other is CheckResult.FAIL, f"two people gave {other.value}")
    return [("transliterate", "one name in two scripts is PASS, two people are FAIL")]


def language_detected(sarvam: Sarvam) -> Done:
    sentence = "mujhe apna PF ka paisa nikalna hai, form bhar do"
    found = sarvam.language.detect(sentence, purpose="LIVE_CHECK").language
    expect(found == "hi-IN", f"detected {found}")
    # The detector has called this short one Punjabi. The person must still be answered in Hindi.
    short = "mera pf nikalwa do"
    alone = sarvam.language.detect(short, purpose="LIVE_CHECK").language
    plan = SarvamBrain(sarvam).plan(short)
    expect(plan.lang == "hi-IN", f"the short request is answered in {plan.lang}")
    what = f"a Roman-letter Hindi sentence is hi-IN; '{short}' alone came back as {alone}, and "
    return [("language_detection", what + "the plan still answers in Hindi")]


def test_citizens(sarvam: Sarvam) -> Done:
    citizen, brain = TestCitizen(sarvam.transport), SarvamBrain(sarvam)
    for speech in Speech:
        said = citizen.ask(Task.PF_WITHDRAWAL, speech).text
        hindi = any("\u0900" <= c <= "\u097f" for c in said)
        expect(hindi == (speech is Speech.HINDI), f"wrong script for {speech.name}")
        plan = brain.plan(said)
        expect(plan.by == "sarvam", f"the rules answered: {brain.answers[-1].why}")
        expect(plan.task is Task.PF_WITHDRAWAL, f"{speech.name} was planned as {plan.task}")
    return [("token_factory", "asked in Hindi, English and mixed; 105B understood all three")]


def prepared_directly(sarvam: Sarvam) -> Done:
    case = OneCase()
    done = prepare_case(case, sarvam.chat, None)
    expect(case.payload is FIXED and done.moves == (FIX,), "the tool loop did not find the fix")
    return [("chat", "its tool loop found the one move that fixes the draft")]


def prepared_by_managed_agents(sarvam: Sarvam) -> Done:
    skill = SkillBody(
        skill_id=ids.new("sk"),
        version=1,
        task=Task.PF_WITHDRAWAL,
        desk=Desk.SIM_PF_OFFICE,
        edition="2026-A",
        checks=[GAP],
        on_fail=[FIX],
        expires_on=_today() + timedelta(days=180),
    )
    agents = ManagedAgents(sarvam.transport, ids.handle_for(ids.new("live")))
    try:
        mirrored = agents.mirror_skill(skill, SkillStatus.SUPPORTED, _today())
        expect(mirrored is Mirror.MIRRORED, "the supported skill was not mirrored")
        case = OneCase()
        done = prepare_case(case, sarvam.chat, agents)
        expect(done.by == "managed", f"fell back to the direct loop: {done.fallback}")
        expect(case.payload is FIXED and done.moves == (FIX,), "it did not find the fix")
        gone = agents.mirror_skill(skill, SkillStatus.SUSPENDED, _today())
        expect(gone is Mirror.ABSENT, "the suspended skill was not removed")
    finally:
        agents.remove_everything()
    return [("managed_agents", "mirrored a skill, fixed the draft with our tools, removed it")]


class _NoConsents:
    def consent_expiry(self, phone: str) -> datetime | None:
        return None


def voice_agents(sarvam: Sarvam, settings: SarvamSettings) -> Verdict:
    """No call is placed. The gate is asked about a number that cannot exist."""
    agents = VoiceAgents(sarvam.transport, VoiceAccount.from_settings(settings), _NoConsents())
    try:
        agents.call_about_deadline("+910000000001", "C-0", _today(), lambda: datetime.now(UTC))
    except ConsentMissing:
        return Verdict("voice_agents", "refused a number without consent", "BLOCKED", BLOCKED)
    return Verdict("voice_agents", "the consent gate let a number through", "FAILED")


STEPS: dict[str, tuple[tuple[str, ...], Callable[[Sarvam], Done]]] = {
    "managed": (("managed_agents",), prepared_by_managed_agents),
    "speech": (("bulbul", "saaras", "chat"), speech_and_plan),
    "citizens": (("token_factory",), test_citizens),
    "paper": (("document_ai_parse",), paper_read),
    "extract": (("document_ai_extract",), fields_extracted),
    "check": (("chat",), refusal_to_check),
    "tools": (("chat",), prepared_directly),
    "prism": (("prism",), refusal_sorted),
    "translate": (("translate",), translated),
    "names": (("transliterate",), names_compared),
    "language": (("language_detection",), language_detected),
}


# --- running and reporting -------------------------------------------------------------------


def _step(name: str, sarvam: Sarvam) -> list[Verdict]:
    products, step = STEPS[name]
    try:
        return [Verdict(product, what, "OK") for product, what in step(sarvam)]
    except WrongAnswer as wrong:
        detail = str(wrong)
    except SarvamError as problem:
        detail = str(problem)
    except Exception as problem:
        traceback.print_exc()
        detail = type(problem).__name__
    return [Verdict(product, f"step '{name}'", "FAILED", detail) for product in products]


def run(transport: Transport, ledger: RunLedger, settings: SarvamSettings) -> Report:
    sarvam = Sarvam.on(transport)
    with ThreadPoolExecutor(max_workers=5) as workers:
        done = list(workers.map(lambda name: _step(name, sarvam), STEPS))
    report = Report([v for verdicts in done for v in verdicts])
    report.verdicts.append(voice_agents(sarvam, settings))
    with ledger.pool.connection() as conn:
        report.calls = conn.execute(
            "SELECT product, model, purpose, request_id, reserved_at, cost_inr, status, http_status"
            " FROM ledger WHERE entry_id = ANY(%s) ORDER BY entry_id",
            (ledger.entries,),
        ).fetchall()
    answered = {c["product"] for c in report.calls if c["status"] == "SETTLED" and c["request_id"]}
    for i, v in enumerate(report.verdicts):
        if v.status == "OK" and v.product not in answered:
            report.verdicts[i] = Verdict(v.product, v.what, "FAILED", "no request ID on record")
    return report


def write(report: Report, transport: Transport, total: Decimal, out: Path = OUT) -> None:
    if not transport.live:
        raise RuntimeError("evidence can only come from a transport that opened its own connection")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    calls = [
        {
            "product": c["product"],
            "model": c["model"],
            "purpose": c["purpose"],
            "request_id": c["request_id"],
            "utc_time": c["reserved_at"].astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "cost_inr": None if c["cost_inr"] is None else str(c["cost_inr"].normalize()),
            "status": c["status"],
            "http_status": c["http_status"],
        }
        for c in report.calls
    ]
    spent = sum((c["cost_inr"] or Decimal(0) for c in report.calls), Decimal(0))
    body = {
        "generated_at": now,
        "live": True,
        "content": "invented people and papers",
        "costs": "worked out from the price list and the reported usage, before GST",
        "spent_this_run_inr": f"{spent:.4f}",
        "ledger_total_inr": f"{total:.4f}",
        "products": [vars(v) for v in report.verdicts],
        "calls": calls,
    }
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
    (out / "sarvam-live.json").write_text(text, "utf-8", newline="\n")
    (out / "sarvam-live.md").write_text(_table(report, calls, body), "utf-8", newline="\n")


def _table(report: Report, calls: list[dict[str, Any]], body: dict[str, Any]) -> str:
    lines = [
        "# Sarvam, live",
        "",
        f"Written by `scripts/sarvam_live.py` at {body['generated_at']} from the spending ledger. "
        f"This run cost Rs {body['spent_this_run_inr']}; the ledger stands at Rs "
        f"{body['ledger_total_inr']} of 200. People and papers are invented. Costs are "
        f"{body['costs']}.",
        "",
        "| Product | What was checked | Status |",
        "|---|---|---|",
        *(
            f"| {v.product} | {v.what} | {v.status}{f': {v.detail}' if v.detail else ''} |"
            for v in report.verdicts
        ),
        "",
        "## Calls",
        "",
        "| Product | Model | Request ID | UTC time | Rs | Status |",
        "|---|---|---|---|---|---|",
        *(
            f"| {c['product']} | `{c['model']}` | `{c['request_id'] or 'none'}` | {c['utc_time']} "
            f"| {c['cost_inr']} | {c['status']} {c['http_status'] or ''} |"
            for c in calls
        ),
    ]
    return "\n".join(lines) + "\n"


def _ops_url(settings: SarvamSettings) -> str:
    """The shared ledger. Made here if the stack has not run yet."""
    if url := settings.ops_url():
        return url
    password = stack._shared_ops_password()
    stack.ensure_database(stack.ADMIN_URL, stack.OPS, password)
    return f"postgresql://{stack.OPS}:{password}@127.0.0.1:5544/{stack.OPS}"


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--max-rs", type=Decimal, default=Decimal(4), help="limit for this run")
    limit = parser.parse_args().max_rs
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    settings = SarvamSettings()
    if settings.key() is None:
        print("SARVAM_API_KEY is not set, so nothing was called and nothing was written.")
        return 1
    with db.pool(_ops_url(settings), max_size=4) as pool:
        with pool.connection() as conn:
            ledger_module.prepare(conn)
        ledger = RunLedger(pool, Ledger(pool).total() + limit)
        transport = Transport(settings.key(), ledger)
        report = run(transport, ledger, settings)
        write(report, transport, ledger.total())
    print((OUT / "sarvam-live.md").read_text("utf-8"))
    return int(report.failed)


if __name__ == "__main__":
    sys.exit(main())
