"""`worker models`: what each model did here. The counts are in core/model_counts.py."""

from __future__ import annotations

import argparse
from itertools import groupby
from typing import TYPE_CHECKING, Any

from .context import open_home
from .output import OK, clean, print_json, say, style, table
from .parse import Commands, add
from .tasks import _guarded, _json_ready

if TYPE_CHECKING:
    from ..core.model_counts import Line


def register(commands: Commands) -> None:
    top = add(
        commands,
        "models",
        "What each model did here: proven at the first try, and what it cost.",
        "worker models",
        "models:list_",
    )
    top.add_argument("--json", action="store_true")


def usd(micro: int | None) -> str:
    if micro is None:
        return "unknown"
    return f"${micro / 1e6:.2f}" if micro >= 10_000 or not micro else f"${micro / 1e6:.4f}"


def list_(args: argparse.Namespace) -> int:
    def work() -> int:
        from ..core import model_counts

        home = open_home(args)
        found = model_counts.lines(home, home.owner)
        if args.json:
            print_json({"lines": [_line(x) for x in found]})
            return OK
        _say_lines(found)
        return OK

    return _guarded(work)


def _line(line: Line) -> dict[str, Any]:
    from dataclasses import asdict

    more = {"label": line.label, "enough": line.enough, "per_proven": line.per_proven}
    ready: dict[str, Any] = _json_ready(asdict(line) | more)
    return ready


def _say_lines(found: list[Line]) -> None:
    from ..core.model_counts import ENOUGH

    if not found:
        say("Nothing is counted yet. A model is counted when a check, or you, judged its first")
        say("try at a task. Give work a kind to count it apart: worker do ... --class code")
        return
    for (kind, folder), group in groupby(found, key=lambda x: (x.task_class, x.folder)):
        lines = list(group)
        say(f"{style(f'Kind of work: {clean(kind)}', 'bold')}  {clean(str(folder))}")
        table(
            [
                [
                    clean(x.label),
                    f"{x.proven} of {x.tried}",
                    f"{x.after_proven} of {x.after_tried}" if x.after_tried else "none",
                    usd(x.per_proven),
                    usd(x.spent_on_failed),
                ]
                for x in lines
            ],
            ["MODEL", "PROVEN AT FIRST TRY", "AFTER ANOTHER FAILED", "A PROVEN TASK", "ON FAILED"],
        )
        for x in lines:
            if x.unknown:
                say(f"  {clean(x.label)}: {x.unknown} of its first tries did not say their cost.")
            if x.named:
                say(f"  {clean(x.label)}: {x.named} of {x.tried} you gave it by name.")
            if not x.said:
                say(f"  {clean(x.label)}: this is what was asked for. It did not say who answered.")
        if any(not x.enough for x in lines):
            say(f"  Under {ENOUGH} first tries nothing can be concluded: not enough yet.")
        say()
