"""`worker usage`: where the tokens went, and whether the week fits. See docs/USAGE.md."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from typing import Any

from .context import open_home
from .output import OK, USAGE, CliError, clean, one_line, print_json, say
from .parse import Commands, add


def register(commands: Commands) -> None:
    found = add(
        commands,
        "usage",
        "Where the tokens went, and whether the planned work fits the week.",
        "worker usage --days 7 --by schedule",
        "usage:show",
    )
    found.add_argument("--days", type=int, default=7, help="today and the days before (default 7)")
    found.add_argument(
        "--by",
        default="purpose",
        choices=("task", "schedule", "purpose", "engine", "model", "folder"),
    )
    found.add_argument("--json", action="store_true")


def show(args: argparse.Namespace) -> int:
    from ..core import forecast, usage
    from ..core.errors import Refused

    home = open_home(args)
    try:
        spent = usage.report(home, home.owner, days=args.days, by=args.by)
    except Refused as error:
        raise CliError(str(error), USAGE) from error
    week = forecast.week(home, home.owner)
    if args.json:
        print_json({"spent": spent, "week": asdict(week) | {"schedules": _json(week.schedules)}})
        return OK
    # What will not fit is said first.
    for line in week.wont_fit + week.limits:
        say(clean(line))
    if week.uses_most:
        say(clean(week.uses_most))
    if week.wont_fit or week.limits or week.uses_most:
        say()
    say(f"The last {args.days} days, by {args.by}:")
    _table(spent["rows"], spent["total"])  # type: ignore[arg-type]
    say()
    say("By day:")
    for day in spent["days"]:  # type: ignore[attr-defined]
        say(f"  {day['date']}  {_amount(day)}")
    say()
    _next_week(week)
    return OK


def _json(planned: list[Any]) -> list[dict[str, Any]]:
    return [asdict(p) | {"days": {d.isoformat(): n for d, n in p.days.items()}} for p in planned]


def _amount(row: dict[str, Any]) -> str:
    said = f"{row['tokens']:,} tokens"
    if row["microusd"]:
        said += f", ${row['microusd'] / 1e6:,.2f} known"
    if row["unreported"]:
        said += f", and {row['unreported']} not reported"
    if row["running"]:
        said += f", {row['running']} running"
    return said


def _table(rows: list[dict[str, Any]], total: dict[str, Any]) -> None:
    if not rows:
        say("  Nothing ran.")
        return
    wide = min(44, max(len(r["name"]) for r in rows))
    for row in rows:
        runs = f"{row['runs']} run{'' if row['runs'] == 1 else 's'}" if row["runs"] else ""
        say(f"  {one_line(row['name'], 44):<{wide}}  {_amount(row)}  {runs}".rstrip())
    say(f"  {'total':<{wide}}  {_amount(total)}")


def _next_week(week: Any) -> None:
    say("The next 7 days, from the schedules:")
    if not week.schedules:
        say("  No schedule is on.")
        return
    for one in week.schedules:
        if one.kind == "job":
            used = "0 tokens (a job uses no model)"
        elif one.tokens is None:
            used = f"not enough yet ({one.rests_on} of 5 finished runs)"
        else:
            used = f"{round(one.tokens.low):,} to {round(one.tokens.high):,} tokens"
            used += f", from {one.rests_on} runs"
        starts = f"{one.starts} start{'' if one.starts == 1 else 's'}"
        say(f"  {one_line(one.title, 40)}  {starts}: {used}")
    if week.tokens:
        low, high = week.tokens
        say(f"  All counted: {low:,} to {high:,} tokens, from {week.rests_on} runs.")
    if week.not_counted:
        say(f"  {week.not_counted} without enough runs is not in that range.")
