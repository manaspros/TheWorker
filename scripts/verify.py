"""Does the product do what SPEC.md section 6 says? Prints one table and exits 1 on any doubt.

    uv run python scripts/verify.py [--only story,doubt] [--jobs 5]

Every part starts its own private copy of the services and drives it over HTTP. A row that failed
or did not run is a FAIL, and a database that is left behind fails the run. A full run writes
docs/evidence/verify.md and verify.json.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from theworker.stack import ROOT
from theworker.verify.evidence import (
    Book,
    Row,
    commit,
    product_fingerprint,
    spec_ids,
    table,
    write,
)
from theworker.verify.parts import PARTS
from theworker.verify.world import TAG, LeftBehind, databases, discard, read_only

_DOOR = threading.Lock()


def wait_for_room(most: int = 50, longest: float = 90) -> None:
    """Postgres takes 100 connections and is shared, so a part waits for the ones before it."""
    with _DOOR:
        ends = time.monotonic() + longest
        while time.monotonic() < ends:
            with read_only("postgres") as conn:
                row = conn.execute("SELECT count(*) AS n FROM pg_stat_activity").fetchone()
            if row is not None and row["n"] <= most:
                break
            time.sleep(1)
        time.sleep(3)  # until this one's own connections can be counted


def run_part(name: str, folder: Path, tag: str) -> tuple[dict[str, Row], str]:
    """The rows of one part, and why it ended early if it did."""
    out, log = folder / f"{name}.json", folder / f"{name}.log"
    env = os.environ | {TAG: tag, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
    wait_for_room()
    began, why = time.monotonic(), ""
    with log.open("wb") as lines:
        try:
            subprocess.run(
                [sys.executable, "-m", "theworker.verify.parts", name, str(out)],
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=lines,
                stderr=subprocess.STDOUT,
                timeout=PARTS[name].timeout,
            )
        except subprocess.TimeoutExpired:
            why = f"stopped after {PARTS[name].timeout}s"
    print(f"--- {name}, {time.monotonic() - began:.0f}s", flush=True)
    print(log.read_text("utf-8", "replace").rstrip(), flush=True)
    if not out.exists():
        return {}, why or "its process ended without a result"
    found = json.loads(out.read_text("utf-8"))
    rows = {
        k: Row(**(r | {"evidence": tuple(r["evidence"]), "problems": tuple(r["problems"])}))
        for k, r in found["rows"].items()
    }
    return rows, found["why"]


def clear_databases(tag: str) -> tuple[int, str]:
    """Parts leave their databases to be dropped together. Only names of this run are touched.

    Returns how many there were, and what went wrong if any may still be there."""
    names: set[str] = set()
    try:
        names = databases(tag)
        discard(names)
        if late := databases(tag):  # made by a process that outlived its part
            raise LeftBehind(f"left behind: {', '.join(sorted(late))}")
    except (psycopg.Error, LeftBehind) as error:
        why = f": {error.__cause__}" if error.__cause__ else ""
        return len(names), f"{type(error).__name__}: {error}{why}".strip()
    return len(names), ""


def main(argv: Sequence[str] | None = None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # a Windows console may not be, by default
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--only", default="", help=f"some of: {', '.join(PARTS)}")
    parser.add_argument("--jobs", type=int, default=5, help="parts that run at the same time")
    args = parser.parse_args(argv)
    chosen = [p for p in args.only.split(",") if p] or list(PARTS)
    if unknown := set(chosen) - set(PARTS):
        parser.error(f"no such part: {', '.join(sorted(unknown))}")

    began, tag = datetime.now(UTC), f"v{secrets.token_hex(2)}"
    at, before = commit(), product_fingerprint()
    book = Book({k: v for p in PARTS.values() for k, v in p.rows.items()}, quiet=True)
    why: dict[str, str] = {}
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with ThreadPoolExecutor(args.jobs) as pool:
                jobs = {n: pool.submit(run_part, n, Path(folder), tag) for n in chosen}
            for name, job in jobs.items():
                found, ended = job.result()
                book.rows |= found
                why |= {k: ended for k in PARTS[name].rows if ended}
    finally:
        made, untidy = clear_databases(tag)
        if untidy:
            print(f"DATABASES {tag}* WERE NOT ALL DROPPED. {untidy}", file=sys.stderr, flush=True)
    for name in set(PARTS) - set(chosen):
        why |= dict.fromkeys(PARTS[name].rows, "left out with --only")

    rows = book.close(spec_ids(), why)
    steady = product_fingerprint() == before
    took = (datetime.now(UTC) - began).total_seconds()
    notes = [
        f"Took {took:.0f} s, {args.jobs} parts at a time",
        "The product's files did not change during the run"
        if steady
        else "**The product's files CHANGED during the run, so it is not about one version**",
    ]
    if untidy:
        notes.append(f"**The databases {tag}\\* of this run were NOT all dropped. {untidy}**")
    elif made:
        notes.append(f"{made} databases that this run made were dropped again")
    print(f"\n{table(rows)}\n")
    for note in notes:
        print(note)
    passed = sum(r.passed for r in rows)
    print(f"{passed} of {len(rows)} rows passed; {sum(not r.ran for r in rows)} did not run")
    if args.only:
        print("a partial run writes no evidence")
    else:
        write(rows, at, began, notes, steady and not untidy, ROOT / "docs" / "evidence")
        print("wrote docs/evidence/verify.md and verify.json")
    return 0 if steady and not untidy and passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
