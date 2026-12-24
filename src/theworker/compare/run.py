"""Run round 2 of the comparison: learn from the refusals among the 40, then score the 20 once.

    uv run python -m theworker.compare.run            # dry run with a stand-in, var/compare/
    uv run python -m theworker.compare.run --probe    # a few live calls on a case from round 1
    uv run python -m theworker.compare.run --live     # docs/evidence/comparison/round2/

Every run starts from nothing: it learns again and then meets the held-out cases once. A live run
needs a protocol that names this code and this case set, and it never replaces a result. It does
not write docs/comparison.md, which is edited by hand. The code of round 1 is at commit 9ddd072.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

from theworker.agent import drafting
from theworker.agent.names import match
from theworker.compare import arms, cases, live, truth
from theworker.compare.cases import Case, Split
from theworker.compare.live import LiveModel
from theworker.compare.report import render
from theworker.compare.standin import StandIn
from theworker.compare.truth import Fault
from theworker.contracts import AddDeclaration, DocKind, FieldName, FilingPayload, ServicePeriod
from theworker.skills.checks import NameMatcher

ROOT = Path(__file__).resolve().parents[3]
DOCS = ROOT / "docs"
PROTOCOL = DOCS / "comparison-round2-protocol.md"
LIVE_DIR = DOCS / "evidence" / "comparison" / "round2"
DRY_DIR = ROOT / "var" / "compare"
# Everything that decides a result, the parts of the product included.
_CODE = [
    *(f"compare/{n}.py" for n in ("arms", "cases", "live", "report", "run", "truth")),
    *(f"agent/{n}.py" for n in ("brain", "brain_sarvam", "drafting", "names", "reading")),
    *(f"skills/{n}.py" for n in ("checks", "induce", "life", "parse", "sign")),
    *(f"sarvam/{n}.py" for n in ("chat", "datablock", "schemas")),
]

# Two fields that are compared with each other are one subject: warning about both sides of one
# mismatch is one warning, right or wrong.
_SUBJECT: dict[FieldName | DocKind, str] = {
    FieldName.MEMBER_NAME: "names",
    FieldName.ACCOUNT_HOLDER_NAME: "names",
    FieldName.CANDIDATE_NAME: "names",
    FieldName.MARKSHEET_NAME: "names",
    FieldName.CLAIM_AMOUNT: "amount",
    FieldName.PASSBOOK_BALANCE: "amount",
    FieldName.FEE_CONCESSION: "certificate",
    DocKind.INCOME_CERTIFICATE: "certificate",
}
_FAULT_SUBJECT: dict[Fault, str] = {
    Fault.SERVICE_GAP: FieldName.SERVICE_PERIODS.value,
    Fault.NAMES_DIFFER: "names",
    Fault.CLAIM_OVER_BALANCE: "amount",
    Fault.CERTIFICATE: "certificate",
    Fault.MISSING_PASSBOOK: DocKind.PASSBOOK.value,
    Fault.MISSING_BANK_PROOF: DocKind.BANK_PROOF.value,
    Fault.MISSING_PHOTO: DocKind.PHOTO.value,
}


def run(model: arms.Model, match_names: NameMatcher) -> dict[str, Any]:
    """One whole run, from learning nothing to the last held-out case, as JSON-ready data."""
    started = _now()
    all_cases = cases.generate()
    learned_from = [c for c in all_cases if c.split is Split.LEARN and truth.faults(c.draft)]
    refusals = [_refusal(c) for c in learned_from]
    learners = [
        arms.Arm(model),
        arms.NotesArm(model, tells=tells),
        arms.CountersignArm(model, match_names=match_names),
    ]
    for n, refusal in enumerate(refusals):
        for arm in _rotated(learners, n):
            arm.learn(refusal)
    for arm in learners:
        arm.finish_learning(refusals)

    rows: list[dict[str, Any]] = []
    held_out = [c for c in all_cases if c.split is Split.HELD_OUT]
    for n, case in enumerate(held_out):
        desk = _desk(case)
        # The order rotates so that no arm always goes first.
        results = {a.name: _score(case, a.decide(desk)) for a in _rotated(learners, n)}
        rows.append(
            {
                "case_id": case.case_id,
                "situation": case.situation.value,
                "faults": [f.value for f in truth.faults(case.draft)],
                "arms": {a.name: results[a.name] for a in learners},
            }
        )
    learn = [c for c in all_cases if c.split is Split.LEARN]
    private = [v for c in learn for v in private_values(c)]
    private += {frozenset(_date_forms(p.issued_on)) for c in learn for p in c.papers}
    ids = [c.case_id for c in learned_from]
    return {
        "started_at": started,
        "finished_at": _now(),
        "arms": {a.name: _arm_record(a, ids, rows, private) for a in learners},
        "cases": rows,
    }


def report_data(
    runs: Sequence[dict[str, Any]], *, model_name: str, settings: dict[str, Any], dry_run: bool
) -> dict[str, Any]:
    """The runs, with what was the same for all of them."""
    all_cases = cases.generate()
    learn = [c for c in all_cases if c.split is Split.LEARN]
    return {
        "dry_run": dry_run,
        "model": model_name,
        "settings": {
            **settings,
            "max_tokens_to_decide": arms.MAX_TOKENS,
            "max_tokens_to_learn": arms.LEARN_TOKENS,
            "tries_to_learn": arms.LEARN_TRIES,
            "knowledge_chars_per_case": arms.KNOWLEDGE_CHARS,
        },
        "seed": cases.ROUND_2.seed,
        "case_set_sha256": cases.digest(all_cases),
        "code_sha256": code_digest(),
        "learning_cases": len(learn),
        "refusals_learned_from": sum(bool(truth.faults(c.draft)) for c in learn),
        "runs": list(runs),
    }


def code_digest() -> str:
    """The same on every machine, whatever git does to the ends of lines."""
    digest = hashlib.sha256()
    for name in _CODE:
        text = (ROOT / "src" / "theworker" / name).read_text("utf-8")
        digest.update(f"{name}\n{text}\n".encode())
    return digest.hexdigest()


def probe(model: arms.Model) -> dict[str, str]:
    """One lesson for each learning arm and one decision, to see that the calls work.

    It uses a refusal from round 1, so that it shows nothing about round 2.
    """
    old = cases.generate(cases.ROUND_1)
    case = next(c for c in old if c.split is Split.LEARN and truth.faults(c.draft))
    checklist, notes = arms.Arm(model), arms.NotesArm(model, tells=tells)
    countersign = arms.CountersignArm(model, match_names=match)
    notes.learn(_refusal(case))
    countersign.learn(_refusal(case))
    return {
        "Answer": checklist.decide(_desk(case)).failed or "fits",
        "Note": notes.log[0].result,
        "DraftedChecks": countersign.log[0].result,
    }


def tells(refusal: arms.Refusal, note: str) -> bool:
    """Whether a note repeats a value from the filings that it was learned from."""
    private: set[frozenset[str]] = set()
    for payload in (refusal.refused, refusal.accepted):
        private |= _values_in(payload)
    return bool(leaks([note], sorted(private, key=sorted)))


def _values_in(payload: FilingPayload) -> set[frozenset[str]]:
    found = {frozenset(_date_forms(a.issued_on)) for a in payload.attachments if a.issued_on}
    for name, value in payload.fields.items():
        if isinstance(value, list):
            found |= {v for p in value for v in _period_values(p)}
        elif name in (FieldName.CLAIM_AMOUNT, FieldName.PASSBOOK_BALANCE):
            found.add(frozenset({str(value)}))
        elif isinstance(value, str) and name is not FieldName.EXAM_CODE:
            found |= {frozenset({word}) for word in value.split()}
    return found


def leaks(texts: Sequence[str], private: Sequence[frozenset[str]]) -> list[str]:
    """The private values that show up in what was shared. Each value counts once, however it is
    spelled and however often it appears."""
    haystack = _plain("\n".join(texts))
    return sorted(min(forms) for forms in private if any(_holds(haystack, f) for f in forms))


def private_values(case: Case) -> list[frozenset[str]]:
    """Each value as the set of its likely spellings."""
    found: list[frozenset[str]] = [
        frozenset({name, truth.GIVEN[name]}) for name in sorted(case.given_names)
    ]
    papers = [p.fields for p in case.papers]
    for fields in (case.draft.fields, case.answers, *papers):
        for field, value in fields.items():
            if field in (FieldName.CLAIM_AMOUNT, FieldName.PASSBOOK_BALANCE):
                found.append(frozenset({str(value)}))
            elif isinstance(value, list):
                found += [v for p in value for v in _period_values(p)]
    return sorted(set(found), key=sorted)


def _period_values(period: ServicePeriod) -> list[frozenset[str]]:
    return [
        frozenset({period.employer_code.removeprefix("EMP-")}),
        frozenset(_date_forms(period.start)),
        frozenset(_date_forms(period.end)),
    ]


def _date_forms(day: date) -> list[str]:
    month = day.strftime("%B")
    return [
        day.isoformat(),
        day.strftime("%d/%m/%Y"),
        day.strftime("%d-%m-%Y"),
        f"{day.day} {month} {day.year}",
        f"{month} {day.day}, {day.year}",
        f"{day.day} {month[:3]} {day.year}",
    ]


def _plain(text: str) -> str:
    folded = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)
    # 1,84,500 and 184500 are one amount.
    return re.sub(r"(?<=\d),(?=\d)", "", folded).casefold()


def _holds(haystack: str, form: str) -> bool:
    form = form.casefold()
    if form not in haystack or not form.isascii():
        return form in haystack
    return re.search(rf"(?<![a-z0-9]){re.escape(form)}(?![a-z0-9])", haystack) is not None


def _rotated(learners: list[arms.Arm], n: int) -> list[arms.Arm]:
    cut = n % len(learners)
    return learners[cut:] + learners[:cut]


def _refusal(case: Case) -> arms.Refusal:
    accepted, _ = cases.apply_moves(case, case.remedy)
    letter = truth.refusal_letter(case.draft, case.wording)
    return arms.Refusal(cases.TODAY, case.draft, letter, accepted)


def _desk(case: Case) -> arms.Desk:
    papers = tuple(
        arms.HomePaper(
            p.kind,
            p.issued_on,
            {
                k.value: [s.model_dump(mode="json") for s in v] if isinstance(v, list) else v
                for k, v in p.fields.items()
            },
        )
        for p in case.papers
    )
    checklist = truth.public_checklist(case.draft.task, case.draft.edition)
    on_file = tuple(
        drafting.Paper(
            p.kind,
            p.attachment().sha256,
            p.issued_on,
            datetime.combine(cases.TODAY, time(), UTC),
            p.fields,
        )
        for p in case.papers
    )
    return arms.Desk(cases.TODAY, checklist, case.draft, papers, on_file)


def _score(case: Case, decision: arms.Decision) -> dict[str, Any]:
    present = {_FAULT_SUBJECT[f] for f in truth.faults(case.draft)}
    record = {
        "failed": decision.failed,
        "request_id": decision.request_id,
        "unusable_reply": decision.unusable_reply,
        "warnings": [w.value for w in decision.warnings],
        "warnings_from_checks": [w.value for w in decision.from_checks],
        "cannot_tell": [w.value for w in decision.cannot_tell],
        "moves": [m.model_dump(mode="json") for m in decision.moves],
    }
    if decision.failed:
        # No usable answer means no filing. It is not scored as "nothing to warn about".
        return {
            **record,
            "accepted_first_time": False,
            "faults_caught": [],
            "false_warnings": [],
            "idle_moves": [],
            "declarations_declined": [],
            "faults_left": [],
        }
    warned = {_SUBJECT.get(w, w.value) for w in decision.warnings}
    filed, idle = cases.apply_moves(case, decision.moves)
    left = truth.faults(filed)
    return {
        **record,
        "accepted_first_time": not left,
        "faults_caught": sorted(warned & present),
        "false_warnings": sorted(warned - present),
        "idle_moves": [m.model_dump(mode="json") for m in idle],
        # The person is asked about each declaration, for every arm, and says no to these.
        "declarations_declined": sorted(
            {m.declaration.value for m in idle if isinstance(m, AddDeclaration)}
        ),
        "faults_left": [f.value for f in left],
    }


def _arm_record(
    arm: arms.Arm,
    learned_from: Sequence[str],
    rows: list[dict[str, Any]],
    private: Sequence[frozenset[str]],
) -> dict[str, Any]:
    mine = [r["arms"][arm.name] for r in rows]
    leaked = leaks(arm.shared(), private)
    record = {
        "accepted_first_time": sum(r["accepted_first_time"] for r in mine),
        "faults_caught": sum(len(r["faults_caught"]) for r in mine),
        "false_warnings": sum(len(r["false_warnings"]) for r in mine),
        "private_values_leaked": len(leaked),
        "declarations_declined": sum(len(r["declarations_declined"]) for r in mine),
        "failures": sum(r["failed"] is not None for r in mine),
        "learning_failures": sum(lesson.result.startswith("failed") for lesson in arm.log),
        "learning_spent": _spent(arm.learning),
        "deciding_spent": _spent(arm.deciding),
        "lessons": [
            {"case_id": case_id, **asdict(lesson)}
            for case_id, lesson in zip(learned_from, arm.log, strict=False)
        ],
        "shared": arm.shared(),
        # Invented values, so they can be listed for anyone who wants to check the count.
        "leaked_values": leaked,
    }
    if isinstance(arm, arms.CountersignArm):
        record["skill_status"] = {k: v.value for k, v in arm.status.items()}
    return record


def _spent(spent: arms.Spent) -> dict[str, Any]:
    return {**asdict(spent), "rupees": str(spent.rupees)}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def write(results: dict[str, Any], directory: Path) -> None:
    """The raw runs and a report made from them. A published result is never replaced."""
    if DOCS.resolve() in directory.resolve().parents:
        if results["dry_run"]:
            raise ValueError("a dry run may not write under docs/")
        if _holds_results(directory):
            raise ValueError("there is a result already, and it is not replaced")
    directory.mkdir(parents=True, exist_ok=True)
    shared = {k: v for k, v in results.items() if k != "runs"}
    for n, one in enumerate(results["runs"], start=1):
        text = json.dumps({**shared, "run": n, **one}, ensure_ascii=False, indent=2) + "\n"
        (directory / f"run-{n}.json").write_text(text, encoding="utf-8", newline="\n")
    (directory / "report.md").write_text(render(results), encoding="utf-8", newline="\n")


def _holds_results(directory: Path) -> bool:
    return any(directory.glob("run-*.json"))


def read(directory: Path) -> dict[str, Any]:
    """What `write` wrote, so that the report can be made again without a call."""
    files = sorted(directory.glob("run-*.json"))
    runs = [json.loads(f.read_text("utf-8")) for f in files]
    mine = {"run", "started_at", "finished_at", "arms", "cases", "ledger"}
    shared = {k: v for k, v in runs[0].items() if k not in mine}
    return {**shared, "runs": [{k: v for k, v in r.items() if k in mine} for r in runs]}


def why_not_live(protocol: Path = PROTOCOL, directory: Path = LIVE_DIR) -> str | None:
    """Checked before the first paid call."""
    if _holds_results(directory):
        return "round 2 has been run, and it is the last round"
    text = protocol.read_text("utf-8") if protocol.exists() else ""
    if cases.digest(cases.generate()) not in text:
        return "the protocol does not name this case set"
    if code_digest() not in text:
        return "the protocol does not name this code"
    return None


def run_live(models: Sequence[LiveModel], match_names: NameMatcher) -> dict[str, Any]:
    """The runs go side by side. If one has to stop, no result is made from the others."""
    if not all(m.live for m in models):
        raise ValueError("this is not a live model")
    with ThreadPoolExecutor(max_workers=len(models)) as workers:
        runs = list(workers.map(lambda m: run(m, match_names), models))
    for one, model in zip(runs, models, strict=True):
        one["ledger"] = [
            {
                "request_id": x["request_id"],
                "utc_time": x["reserved_at"].astimezone(UTC).isoformat(timespec="seconds"),
                "status": x["status"],
                "http_status": x["http_status"],
                "rupees": str(x["rupees"]),
            }
            for x in model.ledger_lines()
        ]
    return report_data(runs, model_name=models[0].name, settings=live.SETTINGS, dry_run=False)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--live", action="store_true", help="call Sarvam and spend money")
    parser.add_argument("--probe", action="store_true", help="a few live calls, no results")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--max-rs", type=Decimal, default=Decimal(9))
    args = parser.parse_args(argv)
    if (args.live or args.probe) and (problem := why_not_live()):
        parser.error(problem)
    if args.probe:
        with live.connect(1, args.max_rs) as models:
            print(json.dumps(probe(models[0])))
        return
    if args.live:
        with live.connect(args.runs, args.max_rs) as models:
            results = run_live(models, match)
        directory = LIVE_DIR
    else:
        dry = [run(StandIn(), match) for _ in range(args.runs)]
        results = report_data(dry, model_name="stand-in, no model", settings={}, dry_run=True)
        directory = DRY_DIR
    write(results, directory)
    print(directory)


if __name__ == "__main__":
    main()
