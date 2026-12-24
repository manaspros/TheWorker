"""Run the comparison: learn from the refusals among the 40, then score the 20 once.

    uv run python -m theworker.compare.run
    uv run python -m theworker.compare.run --model package.module:make_model

The first is a dry run with a stand-in and writes to var/compare/. The second is live. `make_model`
takes nothing and returns something with the shape of `arms.Model`. Only a live run may write
docs/comparison.md.
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from theworker.agent.names import match
from theworker.compare import arms, cases, truth
from theworker.compare.cases import Case, Split
from theworker.compare.report import render
from theworker.compare.standin import StandIn
from theworker.compare.truth import Fault
from theworker.contracts import DocKind, FieldName, ServicePeriod
from theworker.skills.checks import NameMatcher

ROOT = Path(__file__).resolve().parents[3]
LIVE_REPORT = ROOT / "docs" / "comparison.md"
LIVE_RAW = ROOT / "docs" / "comparison-results.json"
DRY_DIR = ROOT / "var" / "compare"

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


def run(model: arms.Model, match_names: NameMatcher, *, model_name: str, dry_run: bool) -> Any:
    """Everything that happened, as JSON-ready data."""
    if isinstance(model, StandIn) and not dry_run:
        raise ValueError("the stand-in is not a live model")
    all_cases = cases.generate()
    refusals = [_refusal(c) for c in all_cases if c.split is Split.LEARN and truth.faults(c.draft)]
    learners = [
        arms.Arm(model),
        arms.NotesArm(model),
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
    private = [v for c in all_cases if c.split is Split.LEARN for v in private_values(c)]
    return {
        "dry_run": dry_run,
        "model": model_name,
        "ran_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "seed": cases.SEED,
        "case_set_sha256": cases.digest(all_cases),
        "max_tokens_per_call": arms.MAX_TOKENS,
        "knowledge_chars_per_case": arms.KNOWLEDGE_CHARS,
        "learning_cases": sum(c.split is Split.LEARN for c in all_cases),
        "refusals_learned_from": len(refusals),
        "arms": {a.name: _arm_record(a, rows, private) for a in learners},
        "cases": rows,
    }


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
    return arms.Desk(cases.TODAY, checklist, case.draft, papers)


def _score(case: Case, decision: arms.Decision) -> dict[str, Any]:
    present = {_FAULT_SUBJECT[f] for f in truth.faults(case.draft)}
    record = {
        "failed": decision.failed,
        "request_id": decision.request_id,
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
        "faults_left": [f.value for f in left],
    }


def _arm_record(
    arm: arms.Arm, rows: list[dict[str, Any]], private: Sequence[frozenset[str]]
) -> dict[str, Any]:
    mine = [r["arms"][arm.name] for r in rows]
    leaked = leaks(arm.shared(), private)
    record = {
        "accepted_first_time": sum(r["accepted_first_time"] for r in mine),
        "faults_caught": sum(len(r["faults_caught"]) for r in mine),
        "false_warnings": sum(len(r["false_warnings"]) for r in mine),
        "private_values_leaked": len(leaked),
        "failures": sum(r["failed"] is not None for r in mine),
        "learning_failures": sum(entry.startswith("failed") for entry in arm.log),
        "learning_spent": asdict(arm.learning),
        "deciding_spent": asdict(arm.deciding),
        "learning_log": arm.log,
        "shared": arm.shared(),
        # Invented values, so they can be listed for anyone who wants to check the count.
        "leaked_values": leaked,
    }
    if isinstance(arm, arms.CountersignArm):
        record["skill_status"] = {k: v.value for k, v in arm.status.items()}
    return record


def write(results: Any, raw: Path, report: Path) -> None:
    live = {LIVE_RAW.resolve(), LIVE_REPORT.resolve()}
    if results["dry_run"] and live & {raw.resolve(), report.resolve()}:
        raise ValueError("a dry run may not write the published results")
    for path in (raw, report):
        path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(results, ensure_ascii=False, indent=2) + "\n"
    raw.write_text(text, encoding="utf-8", newline="\n")
    report.write_text(render(results, raw.name), encoding="utf-8", newline="\n")


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--model", help="package.module:function that returns the live model")
    args = parser.parse_args(argv)
    if args.model:
        module, _, function = args.model.partition(":")
        model = getattr(importlib.import_module(module), function)()
        name = str(getattr(model, "model", args.model))
        results = run(model, match, model_name=name, dry_run=False)
        raw, report = LIVE_RAW, LIVE_REPORT
    else:
        results = run(StandIn(), match, model_name="stand-in, no model", dry_run=True)
        raw, report = DRY_DIR / "dry-run-results.json", DRY_DIR / "dry-run.md"
    write(results, raw, report)
    print(f"{raw}\n{report}")


if __name__ == "__main__":
    main()
