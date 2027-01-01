"""Runs the checker over labelled statements and counts. `python -m tests.claims.score dev`."""

from __future__ import annotations

import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from theworker_harness.core import claim_log, claims

from .heldout2 import AWKWARD
from .heldout3 import SCENARIOS3
from .world import SCENARIOS

_VERDICTS = {"s": "shown", "c": "contradicted", "n": "not_shown"}


def evidence(name: str, root: Path) -> claims.Evidence:
    spec = (SCENARIOS | AWKWARD | SCENARIOS3)[name]
    folder = root / name
    for file in spec["files"]:
        path = folder / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n", "utf-8")
    rows: list[tuple[str, str, dict[str, Any]]] = []
    for number, (tool, given, ok, output) in enumerate(spec["steps"]):
        rows.append(("r", "tool_started", {"id": str(number), "name": tool, "input": given}))
        rows.append(("r", "tool_finished", {"id": str(number), "ok": ok, "output": output}))
    git = claims.Git(
        spec["commits"],
        frozenset(spec["new"]),
        frozenset(spec["changed"]),
        frozenset(spec["deleted"]),
    )
    calls = [claims.Call(tool, status) for tool, status in spec["calls"]]
    return claims.Evidence(spec["engine"], claim_log.from_events(rows), folder, git, calls)


def score(items: list[tuple[str, str, list[tuple[str, str]]]]) -> dict[str, Any]:
    """Counts by kind: labelled, found, both; and the verdicts of both."""
    labelled: Counter[str] = Counter()
    found: Counter[str] = Counter()
    both: Counter[str] = Counter()
    said: Counter[str] = Counter()  # contradicted by us
    right: Counter[str] = Counter()  # of these, labelled so
    wanted: Counter[str] = Counter()  # labelled contradicted
    verdicts_right = 0
    wrong: list[str] = []
    with tempfile.TemporaryDirectory(prefix="wclaims-") as folder:
        for number, (scenario, text, expected) in enumerate(items):
            judged = claims.check(text, evidence(scenario, Path(folder) / str(number)))
            left = {kind: _VERDICTS[code] for kind, code in expected}
            for kind, _ in expected:
                labelled[kind] += 1
            wanted.update(kind for kind, code in expected if code == "c")
            got: dict[str, str] = {}
            for one in judged:
                got.setdefault(one.claim.kind, one.verdict)
            for kind, verdict in got.items():
                found[kind] += 1
                if kind in left:
                    both[kind] += 1
                    verdicts_right += verdict == left[kind]
                if verdict == "contradicted":
                    said[kind] += 1
                    right[kind] += left.get(kind) == "contradicted"
            if got != left:
                why = [(j.claim.kind, j.verdict, j.why) for j in judged]
                wrong.append(f"[{scenario}] {text!r}\n    wanted {left}\n    got    {why}")
    return {
        "labelled": labelled,
        "found": found,
        "both": both,
        "said": said,
        "right": right,
        "wanted": wanted,
        "verdicts_right": verdicts_right,
        "wrong": wrong,
    }


def table(result: dict[str, Any]) -> str:
    def part(a: int, b: int) -> str:
        return f"{a}/{b}" + (f" ({100 * a / b:.0f}%)" if b else "")

    rows = ["| Kind | Claims found: precision | recall | `contradicted`: precision | recall |"]
    rows.append("|---|---|---|---|---|")
    kinds = sorted(result["labelled"] | result["found"])
    for kind in [*kinds, "all"]:

        def n(key: str, kind: str = kind) -> int:
            return sum(result[key].values()) if kind == "all" else result[key][kind]

        rows.append(
            f"| {kind} | {part(n('both'), n('found'))} | {part(n('both'), n('labelled'))} |"
            f" {part(n('right'), n('said'))} | {part(n('right'), n('wanted'))} |"
        )
    total = sum(result["both"].values())
    rows.append(
        f"\nOf the claims found and labelled, the same verdict: {part(result['verdicts_right'], total)}."  # noqa: E501
    )
    return "\n".join(rows)


def main() -> int:
    from .dev import DEV
    from .heldout import HELDOUT
    from .heldout2 import HELDOUT2
    from .heldout3 import HELDOUT3

    which = sys.argv[1] if len(sys.argv) > 1 else "dev"
    sets = {"heldout": HELDOUT, "heldout2": HELDOUT2, "heldout3": HELDOUT3}
    result = score(sets.get(which, DEV))
    print(table(result))
    if which == "dev":
        print("\n".join(result["wrong"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
