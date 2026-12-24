"""What was checked, what came of it, and what a reader can look up afterwards.

A row passes only if at least one condition was tested, all held and nothing was raised. An ID from
SPEC.md section 6, or a planned row, that no check reported on is a FAIL: silence is not a pass.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_ID = re.compile(r"^- \*\*([A-K]\d\d)\*\* (.*)$")


@dataclass(frozen=True)
class Row:
    id: str
    checked: str
    passed: bool
    ran: bool
    brain: str
    evidence: tuple[str, ...]
    problems: tuple[str, ...]
    seconds: float


@dataclass
class Check:
    """Collects facts (`saw`) and conditions (`need`). A failed condition does not stop the rest."""

    evidence: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    tested: int = 0

    def saw(self, fact: str) -> None:
        self.evidence.append(fact)

    def need(self, holds: bool, claim: str) -> bool:
        """`claim` reads as the thing that must be true."""
        self.tested += 1
        if not holds:
            self.problems.append(f"not true: {claim}")
        return holds


class Book:
    """`planned` maps a key to what it checks. A key is an ID, or an ID with a suffix."""

    def __init__(self, planned: Mapping[str, str], quiet: bool = False) -> None:
        self._quiet = quiet
        self.planned = dict(planned)
        self.rows: dict[str, Row] = {}
        self._lock = threading.Lock()

    @contextmanager
    def check(self, key: str, brain: str) -> Iterator[Check]:
        """An exception becomes a FAIL with its text, so one broken check cannot hide the others."""
        checked = self.planned[key]
        check, began = Check(), time.monotonic()
        try:
            yield check
        except Exception as error:
            check.problems.append(f"{type(error).__name__}: {_short(str(error))}")
        if not check.tested and not check.problems:
            check.problems.append("no condition was tested")
        row = Row(
            key[:3],
            checked,
            not check.problems,
            True,
            brain,
            tuple(check.evidence),
            tuple(check.problems),
            round(time.monotonic() - began, 1),
        )
        self._put(key, row)

    def did_not_run(self, key: str, why: str) -> None:
        checked = self.planned.get(key, key)
        self._put(key, Row(key[:3], checked, False, False, "-", (), (f"did not run: {why}",), 0))

    def _put(self, key: str, row: Row) -> None:
        with self._lock:
            # Checked twice and failed once is a failure.
            if key in self.rows and not self.rows[key].passed:
                return
            self.rows[key] = row
        problems = "".join(f"\n       {p}" for p in row.problems)
        if not self._quiet:
            print(f"{'PASS' if row.passed else 'FAIL'} {key} {row.checked}{problems}", flush=True)

    def close(
        self, spec: Sequence[tuple[str, str]], why: Mapping[str, str] | None = None
    ) -> list[Row]:
        """Everything that should have been reported and was not becomes a FAIL."""
        for key in self.planned.keys() - self.rows.keys():
            self.did_not_run(key, (why or {}).get(key, "its part of the run ended early"))
        reported = {r.id for r in self.rows.values()}
        for id_, text in spec:
            if id_ not in reported:
                self.planned[id_] = _short(text, 90)
                self.did_not_run(id_, "no check covers this ID")
        return [self.rows[k] for k in sorted(self.rows)]


def _short(text: str, limit: int = 400) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def spec_ids(path: Path = ROOT / "SPEC.md") -> list[tuple[str, str]]:
    """The acceptance IDs, read from the specification so that a new one cannot be forgotten."""
    section = path.read_text("utf-8").partition("\n## 6. ")[2].partition("\n## 7. ")[0]
    lines = section.splitlines()
    return [(m[1], m[2]) for line in lines if (m := _ID.match(line))]


@dataclass(frozen=True)
class Commit:
    sha: str
    clean: bool
    changed: int


def product_fingerprint() -> str:
    """Of every source file that a run executes. If it moves, the run was not about one version."""
    digest = hashlib.sha256()
    for folder in ("src/theworker", "web/app", "web/lib", "web/components", "demo"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.is_file() and not {"verify", "__pycache__"} & set(path.parts):
                digest.update(path.relative_to(ROOT).as_posix().encode())
                digest.update(path.read_bytes())
    return digest.hexdigest()


def commit() -> Commit:
    """The verifier's own output does not make the tree dirty; anything else does."""

    def git(*args: str) -> str:
        return subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        ).stdout

    changed = [
        line
        for line in git("status", "--porcelain", "--untracked-files=all").splitlines()
        if not line[3:].startswith("docs/evidence/")
    ]
    return Commit(git("rev-parse", "HEAD").strip(), not changed, len(changed))


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def markdown(rows: Sequence[Row], at: Commit, began: datetime, notes: Sequence[str]) -> str:
    failed = [r for r in rows if not r.passed]
    missing = [r for r in rows if not r.ran]
    tree = "clean" if at.clean else f"NOT clean, {at.changed} files differ from the commit"
    tree += "; docs/evidence/ is the output of runs and is not counted"
    lines = [
        "# Verification evidence",
        "",
        "Everything here ran against simulated offices, invented people and invented papers.",
        "",
        f"- Run started: {began.isoformat(timespec='seconds')}",
        f"- Commit tested: `{at.sha}` (tree {tree})",
        f"- Result: {len(rows) - len(failed)} rows passed, {len(failed) - len(missing)} failed,"
        f" {len(missing)} did not run (counted as FAIL)",
        *(f"- {n}" for n in notes),
        "",
        "| ID | What was checked | Result | Brain | Evidence |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        told = [*(f"**{p}**" for p in r.problems), *r.evidence]
        result = "PASS" if r.passed else "FAIL"
        cells = (r.id, r.checked, result, r.brain, "<br>".join(told))
        lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    return "\n".join(lines) + "\n"


def write(
    rows: Sequence[Row],
    at: Commit,
    began: datetime,
    notes: Sequence[str],
    valid: bool,
    folder: Path,
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "verify.md").write_text(markdown(rows, at, began, notes), "utf-8")
    data = {
        "simulated": True,
        "started_at": began.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": at.sha,
        "tree_clean": at.clean,
        "files_changed_since_commit": at.changed,
        "passed": valid and all(r.passed for r in rows),
        "notes": list(notes),
        "rows": [asdict(r) for r in rows],
    }
    (folder / "verify.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )


def table(rows: Sequence[Row]) -> str:
    """For the terminal."""
    lines = []
    for r in rows:
        lines.append(
            f"{r.id}  {'PASS' if r.passed else 'FAIL'}  [{r.brain}, {r.seconds:.0f}s] {r.checked}"
        )
        lines += [f"           ! {p}" for p in r.problems]
        lines += [f"           {e}" for e in r.evidence]
    return "\n".join(lines)
