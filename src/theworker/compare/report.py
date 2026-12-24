"""The Markdown report. Every sentence about who did better is computed from the counts."""

from __future__ import annotations

from itertools import combinations
from typing import Any

_LABEL = {
    "checklist": "Official checklist",
    "notes": "Checklist and shared notes",
    "countersign": "Countersign",
}
_ROWS = [
    ("accepted_first_time", "Accepted first time", "cases", True),
    ("faults_caught", "Faults caught", "faults", True),
    ("false_warnings", "False warnings", None, False),
    ("private_values_leaked", "Private values leaked while sharing", None, False),
    ("failures", "Failures (no usable answer)", "cases", False),
]


def render(results: Any, raw_name: str) -> str:
    names = list(results["arms"])
    rows = results["cases"]
    parts = [
        "# Comparison: checklist, shared notes and Countersign",
        _banner(results),
        _setup(results),
        "## Counts",
        _counts(results, names),
        _reading(results, names),
        "## Case by case, where the arms differ",
        _flips(rows, names),
        "## Tokens",
        _tokens(results, names),
        "## What each arm learned",
        _learned(results, names),
        "## All held-out cases",
        _cases(rows, names),
        "## How it is scored",
        _SCORING,
        "## Limits",
        _LIMITS,
        "## What would change the result",
        _CHANGE,
        f"Raw results for every case, with the shared notes and skills: `{raw_name}`.",
    ]
    return "\n\n".join(p for p in parts if p) + "\n"


def _banner(results: Any) -> str:
    if results["dry_run"]:
        return (
            "> **DRY RUN.** No model was called. A stand-in with fixed rules answered, to test the "
            "harness. These counts say nothing about the arms. Token figures are estimates."
        )
    return "Everything here is simulated: people, papers, offices and letters are invented."


def _setup(results: Any) -> str:
    faulty = sum(bool(r["faults"]) for r in results["cases"])
    held_out = len(results["cases"])
    return (
        f"Model: `{results['model']}`. Run at {results['ran_at']}, once. "
        f"Case set: seed {results['seed']}, SHA-256 `{results['case_set_sha256'][:16]}`.\n\n"
        f"Of {results['learning_cases']} cases to learn from, the office refused "
        f"{results['refusals_learned_from']}. The two learning arms saw those refusals only: the "
        f"letter, the refused filing and the refiling that was accepted. All arms then handled the "
        f"same {held_out} held-out cases: {faulty} with a fault and {held_out - faulty} without."
    )


def _counts(results: Any, names: list[str]) -> str:
    held_out = len(results["cases"])
    faults = sum(len(r["faults"]) for r in results["cases"])
    of = {"cases": f" of {held_out}", "faults": f" of {faults}", None: ""}
    body = [
        [label, *(f"{results['arms'][n][key]}{of[unit]}" for n in names)]
        for key, label, unit, _ in _ROWS
    ]
    return _table(["", *(_LABEL[n] for n in names)], body)


def _reading(results: Any, names: list[str]) -> str:
    lines = []
    for key, label, _, more_is_better in _ROWS:
        scores = {n: results["arms"][n][key] for n in names}
        best = (max if more_is_better else min)(scores.values())
        winners = [n for n in names if scores[n] == best]
        if len(winners) == len(names):
            lines.append(f"- {label}: all arms the same.")
        else:
            verb = "did" if len(winners) == 1 else "tied for"
            lines.append(f"- {label}: {_and(winners)} {verb} best.")
    behind = [
        label
        for key, label, _, more in _ROWS
        if any(
            (results["arms"][n][key] - results["arms"]["countersign"][key]) * (1 if more else -1)
            > 0
            for n in names
        )
    ]
    if behind:
        lines.append(f"- Countersign was behind at least one other arm on: {', '.join(behind)}.")
    else:
        lines.append("- Countersign was not behind another arm on any count.")
    return "\n".join(lines)


def _flips(rows: Any, names: list[str]) -> str:
    """The arms saw the same cases, so only the cases on which two of them differ say anything."""
    body = []
    for a, b in combinations(names, 2):
        pairs = [
            (r["arms"][a]["accepted_first_time"], r["arms"][b]["accepted_first_time"], r["case_id"])
            for r in rows
        ]
        only_a = [c for x, y, c in pairs if x and not y]
        only_b = [c for x, y, c in pairs if y and not x]
        body.append([f"{_LABEL[a]} / {_LABEL[b]}", _ids(only_a), _ids(only_b)])
    head = ["Pair", "Accepted for the first only", "Accepted for the second only"]
    return _table(head, body)


def _tokens(results: Any, names: list[str]) -> str:
    body = []
    for name in names:
        learning, deciding = (
            results["arms"][name][k] for k in ("learning_spent", "deciding_spent")
        )
        total = sum(s["prompt_tokens"] + s["completion_tokens"] for s in (learning, deciding))
        body.append(
            [
                _LABEL[name],
                *(
                    f"{s['prompt_tokens']} in, {s['completion_tokens']} out ({s['calls']} calls)"
                    for s in (learning, deciding)
                ),
                str(total),
            ]
        )
    limit = (
        f"Each call of every arm may write at most {results['max_tokens_per_call']} tokens, and "
        f"what an arm learned may fill at most {results['knowledge_chars_per_case']} characters of "
        "a prompt. The budget is the same. What was used is not:"
    )
    return limit + "\n\n" + _table(["Arm", "Learning", "Held-out cases", "Total"], body)


def _learned(results: Any, names: list[str]) -> str:
    lines = []
    for name in names:
        arm = results["arms"][name]
        if not arm["learning_log"]:
            lines.append(f"- {_LABEL[name]}: does not learn.")
            continue
        tally = {
            entry: arm["learning_log"].count(entry) for entry in sorted(set(arm["learning_log"]))
        }
        text = "; ".join(f"{count} {entry}" for entry, count in tally.items())
        lines.append(f"- {_LABEL[name]}, one entry per refusal: {text}.")
        if "skill_status" in arm:
            status = list(arm["skill_status"].values())
            parts = "; ".join(f"{status.count(s)} {s}" for s in sorted(set(status))) or "none"
            lines.append(f"  - Skills after replay on every accepted refiling: {parts}.")
    return "\n".join(lines)


def _cases(rows: Any, names: list[str]) -> str:
    body = [
        [r["case_id"], r["situation"], *(_cell(r["arms"][n], bool(r["faults"])) for n in names)]
        for r in rows
    ]
    return _table(["Case", "Situation", *(_LABEL[n] for n in names)], body)


def _cell(result: Any, faulty: bool) -> str:
    if result["failed"]:
        return f"no answer ({result['failed']})"
    parts = ["accepted" if result["accepted_first_time"] else "refused"]
    if faulty:
        parts.append("caught" if result["faults_caught"] else "missed")
    if result["false_warnings"]:
        parts.append(f"{len(result['false_warnings'])} false")
    return ", ".join(parts)


def _table(head: list[str], body: list[list[str]]) -> str:
    lines = [head, ["---"] * len(head), *body]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def _ids(ids: list[str]) -> str:
    return f"{len(ids)}: {', '.join(ids)}" if ids else "0"


def _and(names: list[str]) -> str:
    return " and ".join(_LABEL[n] for n in names)


_SCORING = """\
- *Accepted first time*: the person acts on the arm's proposed moves, and the office's rules \
accept the result. The person answers truthfully and never signs a false declaration, for every \
arm.
- *Caught*: a warning points at the field or paper that the office would refuse. *False \
warning*: a warning points at something the office would accept. Two fields that are compared \
with each other count as one.
- *Leaked*: a name, amount, employer or service date of a person in the 40 appears in a shared \
note or skill. Each value counts once.
- *Failure*: no answer, or one that does not fit the schema. Nothing is filed, so it does not \
count as accepted.
- A Countersign check that FAILs warns in code, as it does in the product, even if the model \
leaves it out. The other arms have no such step. Raw results list these warnings separately.
- A Countersign check that CANNOT_TELL is shown to the model and is not counted as a warning. In \
the product the person is asked."""

_LIMITS = """\
- Twenty held-out cases and one run. A difference of a few cases can be chance, and nothing here \
is an estimate of a rate.
- We wrote the cases, the office's rules, the letters and Countersign. The check vocabulary was \
designed with these rules in mind, so a real office with other rules would suit it less.
- The held-out cases have new people, amounts and dates, but the same kinds of fault as the 40. \
This tests reuse of a lesson and not discovery of a new rule.
- Each case has at most one fault. Papers are given as clean fields, so misread papers are not \
tested.
- Every arm is offered the same list of moves and declarations. The list itself hints at what an \
office may ask for, which may help the checklist arm most.
- The arms see the checklist of the new edition but not the notice that announced the rule.
- The notes arm is told to leave private values out, and code does not check its notes. A filter \
on the notes could lower its leak count.
- The leak count looks for exact values in common spellings. It does not see a paraphrase, or a \
limit in a check that was copied from one person's gap."""

_CHANGE = """\
- Rules that the closed list of checks cannot express. Notes can state any rule. Checks cannot.
- A new form edition with an unchanged rule: a skill is tied to its edition and stays silent, \
while a note still informs.
- A stronger model, which may see a problem by comparing the papers with no lesson at all.
- Letters that never state a limit. A drafted check then guesses one, and a guess that is too \
strict gives false warnings.
- More or fewer refusals to learn from, another order, or another seed.
- Counting the time that a false warning costs a person against the cost of a refusal."""
