"""The Markdown report. Every sentence about who did better is computed from the counts."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from itertools import combinations
from typing import Any

_LABEL = {
    "checklist": "Official checklist",
    "notes": "Checklist and shared notes",
    "countersign": "Countersign",
}
# (key, label, more is better)
_COUNTS = [
    ("accepted_first_time", "Accepted first time", True),
    ("faults_caught", "Faults caught", True),
    ("false_warnings", "False warnings", False),
    ("private_values_leaked", "Private values leaked while sharing", False),
    ("failures", "Failures (no usable answer)", False),
]

# Given for each arm and not used to say who did better: a declined declaration is not filed.
_DECLINED = ("declarations_declined", "Declarations the person declined", False)

Run = dict[str, Any]


def render(results: dict[str, Any]) -> str:
    runs: list[Run] = results["runs"]
    names = list(runs[0]["arms"])
    parts = [
        "# Round 2: checklist, shared notes and Countersign",
        _banner(results),
        "## Result",
        verdict(runs),
        _result(runs, names),
        _counts(runs, names),
        _setup(results),
        "## Cases that flipped between arms",
        _flips(runs, names),
        "## Tokens and rupees",
        _cost(results, names),
        "## What each arm learned",
        _learned(runs, names),
        "## All held-out cases",
        _cases(runs, names),
        "## How it is scored",
        _SCORING,
        "## Limits",
        _LIMITS,
        "## What would change the result",
        _CHANGE,
        "## Raw results",
        f"`run-1.json` to `run-{len(runs)}.json` hold every answer, request ID, shared note, skill "
        "and ledger line.",
    ]
    return "\n\n".join(p for p in parts if p) + "\n"


def _banner(results: dict[str, Any]) -> str:
    if results["dry_run"]:
        return (
            "> **DRY RUN.** No model was called. A stand-in with fixed rules answered, to test the "
            "harness. These counts say nothing about the arms. Token figures are estimates."
        )
    return "Everything here is simulated: people, papers, offices and letters are invented."


# In round 1 the outcome of identical prompts differed on up to this many cases.
NOISE = 3


def verdict(runs: list[Run]) -> str:
    """Who won, by the rule in the protocol: more accepted first time than each other arm in every
    run. It is a clear win only if every lead is larger than the noise."""
    names = list(runs[0]["arms"])
    key = "accepted_first_time"
    for name in names:
        leads = [
            run["arms"][name][key] - run["arms"][other][key]
            for run in runs
            for other in names
            if other != name
        ]
        if min(leads) > 0:
            size = "more than" if min(leads) > NOISE else "within"
            return (
                f"**{_LABEL[name]} won.** It had the most accepted first time in every run. The "
                f"smallest lead was {min(leads)}, which is {size} the noise of {NOISE} cases."
            )
    return "**No arm won.** None had the most accepted first time in every run."


def _result(runs: list[Run], names: list[str]) -> str:
    lines = [f"- {_standing(runs, names, key, label, more)}" for key, label, more in _COUNTS]
    behind = [
        label
        for key, label, more in _COUNTS
        if any(_beats(r, n, "countersign", key, more) for r in runs for n in names)
    ]
    if behind:
        listed = ", ".join(behind)
        lines.append(
            f"- In at least one run, another arm did better than Countersign on: {listed}."
        )
    else:
        lines.append("- No arm did better than Countersign on any count in any run.")
    return "\n".join(lines)


def _standing(runs: list[Run], names: list[str], key: str, label: str, more: bool) -> str:
    best = [_best(r, names, key, more) for r in runs]
    if all(len(b) == len(names) for b in best):
        return f"**{label}:** all arms the same in every run."
    if all(b == best[0] for b in best):
        verb = "did best" if len(best[0]) == 1 else "tied for best"
        return f"**{label}:** {_and(best[0])} {verb} in {_every(len(runs))}."
    each = "; ".join(f"run {n}, {_and(b)}" for n, b in enumerate(best, start=1))
    return f"**{label}:** the runs disagree on who did best ({each})."


def _best(run: Run, names: list[str], key: str, more: bool) -> list[str]:
    scores = {n: run["arms"][n][key] for n in names}
    top = (max if more else min)(scores.values())
    return [n for n in names if scores[n] == top]


def _beats(run: Run, a: str, b: str, key: str, more: bool) -> bool:
    ahead: int = run["arms"][a][key] - run["arms"][b][key]
    return ahead > 0 if more else ahead < 0


def _counts(runs: list[Run], names: list[str]) -> str:
    rows = runs[0]["cases"]
    of = {
        "accepted_first_time": f", of {len(rows)} cases",
        "faults_caught": f", of {sum(len(r['faults']) for r in rows)}",
        "failures": f", of {len(rows)} cases",
    }
    body = [
        [
            label + of.get(key, ""),
            *(", ".join(str(r["arms"][n][key]) for r in runs) for n in names),
        ]
        for key, label, _ in [*_COUNTS, _DECLINED]
    ]
    head = f"Count in run {', '.join(str(n) for n in range(1, len(runs) + 1))}"
    return _table([head, *(_LABEL[n] for n in names)], body)


def _setup(results: dict[str, Any]) -> str:
    runs = results["runs"]
    rows = runs[0]["cases"]
    faulty = sum(bool(r["faults"]) for r in rows)
    settings = ", ".join(f"{k} {v}" for k, v in results["settings"].items())
    return (
        f"Model: `{results['model']}`. Settings for every call of every arm: {settings}. "
        f"Complete runs: {len(runs)}, from {runs[0]['started_at']} to "
        f"{max(r['finished_at'] for r in runs)}. Case set: seed {results['seed']}, SHA-256 "
        f"`{results['case_set_sha256'][:16]}`. Code: SHA-256 `{results['code_sha256'][:16]}`.\n\n"
        f"Of {results['learning_cases']} cases to learn from, the office refused "
        f"{results['refusals_learned_from']}. The two learning arms learned from those only. "
        "The notes arm read the letter, the refused filing and the refiling that was accepted. The "
        "Countersign arm's model read the letter, as in the product, and code tried its checks on "
        "both filings. All arms then handled the "
        f"same {len(rows)} held-out cases: {faulty} with a fault and {len(rows) - faulty} without. "
        "Each run learned again from nothing."
    )


def _flips(runs: list[Run], names: list[str]) -> str:
    """The arms saw the same cases, so only the cases on which two of them differ say anything."""
    body = []
    for a, b in combinations(names, 2):
        cells = []
        for winner, loser in ((a, b), (b, a)):
            per_run = [
                [
                    r["case_id"]
                    for r in run["cases"]
                    if r["arms"][winner]["accepted_first_time"]
                    and not r["arms"][loser]["accepted_first_time"]
                ]
                for run in runs
            ]
            cells.append("<br>".join(f"run {n}: {_ids(c)}" for n, c in enumerate(per_run, 1)))
        body.append([f"{_LABEL[a]} / {_LABEL[b]}", *cells])
    head = ["First / second", "Accepted for the first only", "Accepted for the second only"]
    text = "Accepted first time for one arm and not for the other:"
    unstable = [
        f"{_LABEL[n]} {len(changed)}"
        for n in names
        if (changed := [i for i in range(len(runs[0]["cases"])) if _changed(runs, n, i)])
    ]
    again = (
        "Cases whose outcome changed between runs of the same arm: " + ", ".join(unstable) + "."
        if unstable
        else "No arm had a different outcome on any case from one run to the next."
    )
    return "\n\n".join([text, _table(head, body), again])


def _changed(runs: list[Run], name: str, i: int) -> bool:
    return len({r["cases"][i]["arms"][name]["accepted_first_time"] for r in runs}) > 1


def _cost(results: dict[str, Any], names: list[str]) -> str:
    runs = results["runs"]
    settings = results["settings"]

    def tokens(kind: str, name: str) -> Callable[[Run], str]:
        def cell(run: Run) -> str:
            s = run["arms"][name][kind]
            return f"{s['calls']} calls, {s['prompt_tokens']} in, {s['completion_tokens']} out"

        return cell

    def rupees(name: str) -> Callable[[Run], str]:
        def cell(run: Run) -> str:
            arm = run["arms"][name]
            total = sum(Decimal(arm[k]["rupees"]) for k in ("learning_spent", "deciding_spent"))
            return f"{total:.3f}"

        return cell

    body = [
        [
            _LABEL[n],
            *(
                "<br>".join(cell(r) for r in runs)
                for cell in (tokens("learning_spent", n), tokens("deciding_spent", n), rupees(n))
            ),
        ]
        for n in names
    ]
    text = (
        f"To decide a case, every arm has one call of at most {settings['max_tokens_to_decide']} "
        f"tokens. For each refusal, both learning arms have at most {settings['tries_to_learn']} "
        f"calls of at most {settings['max_tokens_to_learn']} tokens. What an arm learned may fill "
        f"at most {settings['knowledge_chars_per_case']} characters of a prompt. The budget is the "
        "same. What was used is not. One line per run:"
    )
    table = _table(["Arm", "Learning", "Held-out cases", "Rs, before GST"], body)
    lines = [x for r in runs for x in r.get("ledger", [])]
    if not lines:
        return f"{text}\n\n{table}"
    total = sum((Decimal(x["rupees"]) for x in lines), Decimal(0))
    odd = sum(x["status"] != "SETTLED" for x in lines)
    how = (
        f"{odd} were retried, refused or got no reply." if odd else "All were answered and settled."
    )
    spent = f"In all, {len(lines)} requests and Rs {total:.3f} on the spending ledger. {how}"
    return f"{text}\n\n{table}\n\n{spent}"


def _learned(runs: list[Run], names: list[str]) -> str:
    lines = []
    for name in names:
        if not runs[0]["arms"][name]["lessons"]:
            lines.append(f"- {_LABEL[name]}: does not learn.")
            continue
        lines.append(f"- {_LABEL[name]}, one entry per refusal:")
        for n, run in enumerate(runs, start=1):
            arm = run["arms"][name]
            text = _tally([lesson["result"] for lesson in arm["lessons"]])
            if "skill_status" in arm:
                status = _tally(list(arm["skill_status"].values())) or "none"
                text += f". Skills after replay on every accepted refiling: {status}"
            lines.append(f"  - run {n}: {text}.")
    return "\n".join(lines) + "\n\n" + _drafted(runs)


def _drafted(runs: list[Run]) -> str:
    """Which kinds of check the model wrote, kept or not."""
    each = []
    for n, run in enumerate(runs, start=1):
        lessons = run["arms"]["countersign"]["lessons"]
        replies = [x["tries"][-1]["reply"] for x in lessons if x["tries"]]
        kinds = [c["op"] for r in replies if isinstance(r, dict) for c in r.get("checks", [])]
        each.append(f"run {n}: {_tally(kinds) or 'none'}")
    return (
        "Checks in the model's last answer for each refusal, kept or not: " + "; ".join(each) + "."
    )


def _tally(items: list[str]) -> str:
    return "; ".join(f"{items.count(x)} {x}" for x in sorted(set(items)))


def _cases(runs: list[Run], names: list[str]) -> str:
    body = []
    for i, row in enumerate(runs[0]["cases"]):
        cells = ["<br>".join(_cell(r["cases"][i], n) for r in runs) for n in names]
        # One line is enough when every run came out the same.
        cells = [c.split("<br>")[0] if len(set(c.split("<br>"))) == 1 else c for c in cells]
        body.append([row["case_id"], row["situation"], *cells])
    text = "One entry where all runs came out the same, otherwise one line per run:"
    return text + "\n\n" + _table(["Case", "Situation", *(_LABEL[n] for n in names)], body)


def _cell(row: dict[str, Any], name: str) -> str:
    result = row["arms"][name]
    if result["failed"]:
        return f"no answer ({result['failed']})"
    parts = ["accepted" if result["accepted_first_time"] else "refused"]
    if row["faults"]:
        parts.append("caught" if result["faults_caught"] else "missed")
    if result["false_warnings"]:
        parts.append(f"{len(result['false_warnings'])} false")
    return ", ".join(parts)


def _every(n: int) -> str:
    return "the only run" if n == 1 else f"all {n} runs"


def _table(head: list[str], body: list[list[str]]) -> str:
    lines = [head, ["---"] * len(head), *body]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def _ids(ids: list[str]) -> str:
    return f"{len(ids)} ({', '.join(ids)})" if ids else "0"


def _and(names: list[str]) -> str:
    return " and ".join(_LABEL[n] for n in names)


_SCORING = """\
- *Accepted first time*: the person acts on the arm's proposed moves, and the office's rules \
accept the result. The person answers truthfully and never signs a false declaration, for every \
arm.
- *Caught*: a warning points at the field or paper that the office would refuse. *False \
warning*: a warning points at something the office would accept. Two fields that are compared \
with each other count as one.
- *Leaked*: a name, amount, employer, service date or paper's issue date of a person in the 40 \
appears in a shared note or skill. Each value counts once.
- *Failure*: no answer, or one that does not fit the schema. Nothing is filed, so it does not \
count as accepted.
- A Countersign check that FAILs warns in code, as it does in the product, even if the model \
leaves it out. The other arms have no such step. Raw results list these warnings separately.
- A Countersign check that CANNOT_TELL is shown to the model and is not counted as a warning. In \
the product the person is asked.
- A stored move is shown only when its check FAILs on this case.
- No arm is told whether the person would make a declaration. After an arm has answered, the \
person declines an untrue one, and it is removed before filing. Each kind counts once per case."""

_LIMITS = """\
- Twenty held-out cases. A difference of a few cases can be chance, and nothing here is an \
estimate of a rate. Repeated runs show how steady the model is. They add no new cases.
- We wrote the cases, the office's rules, the letters and Countersign. The check vocabulary was \
designed with these rules in mind, so a real office with other rules would suit it less.
- The held-out cases have new people, amounts and dates, but the same kinds of fault as the 40. \
This tests reuse of a lesson and not discovery of a new rule.
- Each case has at most one fault. Papers are given as clean fields, so misread papers are not \
tested.
- Every arm is offered the same list of moves and declarations. The list itself hints at what an \
office may ask for, which may help the checklist arm most.
- The arms see the checklist of the new edition but not the notice that announced the rule.
- An untrue declaration costs an arm nothing but the count of declined ones. In life it costs the \
person a question.
- For each lesson, code checks a note only for values of the person it was learned from. Whether \
the note is right is not checked.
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
