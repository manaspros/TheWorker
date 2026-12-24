"""Ask the live brain about the invented letters and count the right checks.

    uv run python -X utf8 tests/sarvam/live_drafts.py validation --before OLD.py --max-rs 2 --write

This is no test: it needs the key and spends money. `--before` is a file with an earlier version of
`brain_sarvam.py`, to be measured on the same texts. `--write` puts the result into
docs/evidence/sarvam-drafts-SET.json and .md.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

from theworker.agent import brain_sarvam
from theworker.agent.brain import BrainUnavailable, CheckDraft
from theworker.common import db

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "evidence"


def load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


live = load("sarvam_live", ROOT / "scripts" / "sarvam_live.py")
letters = load("letters", Path(__file__).with_name("letters.py"))
SETS: dict[str, tuple[list[Any], list[Any]]] = {
    "tuning": (letters.TUNING_LETTERS, letters.TUNING_NOTICES),
    "validation": (letters.VALIDATION_LETTERS, letters.VALIDATION_NOTICES),
    "second": (letters.SECOND_LETTERS, letters.SECOND_NOTICES),
}


def as_rule(check: Any) -> tuple[Any, ...]:
    """A check in the form of the answers. The order of two names is counted on its own."""
    match check.op:
        case "MAX_GAP_DAYS":
            return (check.op, check.max_days)
        case "DOC_ATTACHED":
            return (check.op, check.doc.value, check.when_true)
        case "DOC_MAX_AGE_DAYS":
            return (check.op, check.doc.value, check.max_days, check.when_true)
        case "DOC_ISSUED_ON_OR_AFTER":
            return (check.op, check.doc.value, check.on_or_after.isoformat(), check.when_true)
        case "FIELD_PRESENT":
            return (check.op, check.field.value)
        case _:
            return (check.op,)


def judge(name: str, wanted: Any, brain: Any, ask: Callable[[], CheckDraft | None]) -> Any:
    try:
        draft = ask()
    except BrainUnavailable:
        draft = None
    rules = [as_rule(c) for c in draft.checks] if draft else []
    asks_for = [m.field.value for m in (draft.on_fail if draft else []) if m.move == "ASK_USER"]
    return {
        "text": name,
        "right": set(rules) == set(wanted or ()),
        "unclear": draft is None,
        "wanted": wanted,
        "got": rules,
        "asks_for": asks_for,
        "by": brain.answers[-1].by,
        "why": brain.answers[-1].why,
    }


def measure(module: ModuleType, sarvam: Any, name: str) -> list[dict[str, Any]]:
    jobs: list[Callable[[], Any]] = []
    for letter in SETS[name][0]:
        brain = module.SarvamBrain(sarvam)
        ask = partial(brain.draft_check, letter.text, letter.refused())
        jobs.append(partial(judge, letter.name, letter.rules, brain, ask))
    for notice in SETS[name][1]:
        for lang, text in (("en", notice.en), ("hi", notice.hi)):
            brain = module.SarvamBrain(sarvam)
            ask = partial(brain.check_from_notice, text, notice.task)
            jobs.append(partial(judge, f"{notice.name} [{lang}]", notice.rules, brain, ask))
    with ThreadPoolExecutor(max_workers=5) as workers:
        return list(workers.map(lambda job: job(), jobs))


def counts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def right(some: list[dict[str, Any]]) -> str:
        return f"{sum(r['right'] for r in some)} of {len(some)}"

    notices = [r for r in rows if r["text"].endswith("]")]
    pairs = [notices[i : i + 2] for i in range(0, len(notices), 2)]
    return {
        "letters_right": right([r for r in rows if r not in notices]),
        "notice_texts_right": right(notices),
        "notices_right_in_both_languages": f"{sum(a['right'] and b['right'] for a, b in pairs)}"
        f" of {len(pairs)}",
        "wrong_check_given": sum(not r["right"] and not r["unclear"] for r in rows),
        "unclear_though_a_check_exists": sum(not r["right"] and r["unclear"] for r in rows),
        "answered_by_the_rules": dict(Counter(r["why"] for r in rows if r["by"] == "rules")),
    }


def table(body: dict[str, Any]) -> str:
    versions = body["versions"]
    lines = [
        "# Checks from new letters and notices, live",
        "",
        f"Written by `tests/sarvam/live_drafts.py` at {body['generated_at']}, with "
        f"{body['requests']} live requests for Rs {body['spent_inr']} before GST. The texts are "
        f"the {body['set']} set in `tests/sarvam/letters.py`. All are invented, and none is from "
        "the comparison. Right means exactly the expected checks, or no check where none can say "
        "what the text says. The answers are the product's, so a fallback to the rules counts.",
        *(["", body["note"]] if body["note"] else []),
        "",
        "| Count | " + " | ".join(versions) + " |",
        "|---|" + "---|" * len(versions),
    ]
    for key in next(iter(versions.values()))["counts"]:
        cells = [str(v["counts"][key]) for v in versions.values()]
        lines.append(f"| {key.replace('_', ' ')} | " + " | ".join(cells) + " |")
    lines += ["", "| Text | Expected | " + " | ".join(versions) + " |"]
    lines.append("|---|---|" + "---|" * len(versions))
    for rows in zip(*(v["answers"] for v in versions.values()), strict=True):
        cells = [f"{'right' if r['right'] else '**wrong**'}: {_say(r['got'])}" for r in rows]
        lines.append(
            f"| {rows[0]['text']} | {_say(rows[0]['wanted'])} | " + " | ".join(cells) + " |"
        )
    return "\n".join(lines) + "\n"


def _say(rules: Any) -> str:
    said = (" ".join(str(p) for p in rule if p is not None) for rule in rules or ())
    return "; ".join(said) or "unclear"


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("set", choices=list(SETS))
    parser.add_argument("--before", type=Path)
    parser.add_argument("--max-rs", type=Decimal, default=Decimal(1))
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--note", default="", help="what a reader of the result must know")
    options = parser.parse_args()
    settings = live.SarvamSettings()
    modules = {"after": brain_sarvam}
    if options.before:
        modules = {"before": load("brain_before", options.before), **modules}
    with db.pool(live._ops_url(settings), max_size=4) as pool:
        start = live.Ledger(pool).total()
        ledger = live.RunLedger(pool, start + options.max_rs)
        transport = live.Transport(settings.key(), ledger)
        sarvam = live.Sarvam.on(transport)
        versions = {k: measure(m, sarvam, options.set) for k, m in modules.items()}
        with pool.connection() as conn:
            row = conn.execute(
                "SELECT count(*) AS n, coalesce(sum(coalesce(cost_inr, reserved_inr)), 0) AS rs"
                " FROM ledger WHERE entry_id = ANY(%s)",
                (ledger.entries,),
            ).fetchone()
        assert row is not None
    if not transport.live:
        raise SystemExit("not live")
    if any(r["why"] == "BUDGET_EXCEEDED" for v in versions.values() for r in v):
        # Our own guard stopped a call, so the count would say nothing about the model.
        raise SystemExit("the budget of this run was too small: give more with --max-rs")
    body = {
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live": True,
        "set": options.set,
        "note": options.note,
        "requests": row["n"],
        "spent_inr": f"{row['rs']:.4f}",
        "versions": {k: {"counts": counts(v), "answers": v} for k, v in versions.items()},
    }
    text = table(body)
    if options.write:
        dumped = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
        (OUT / f"sarvam-drafts-{options.set}.json").write_text(dumped, "utf-8", newline="\n")
        (OUT / f"sarvam-drafts-{options.set}.md").write_text(text, "utf-8", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
