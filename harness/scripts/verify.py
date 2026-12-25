"""Show the evidence for every acceptance test in SPEC.md section 4.

uv run python scripts/verify.py                 run the offline tests; show saved live records
uv run python scripts/verify.py --live HL07     also run these live tests and save the records
uv run python scripts/verify.py --live          run every live test (uses real engines and quota)
uv run python scripts/verify.py --self-test     show that a failure and a missing test are reported

Writes docs/evidence/verify.md and verify.json. Exits 1 unless every ID is PASS.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import lanes

ROOT = Path(__file__).resolve().parent.parent
LIVE_IDS = frozenset({"HE01", "HE02", "HE05", "HL07", "HC01"})
REAL_PROCESS = {
    "HL02": "worker processes killed mid-run",
    "HE03": "a real child process",
    "HE04": "stand-in CLI processes",
    "HE06": "stand-in CLI processes",
    "HE07": "stand-in CLI processes",
    "HI01": "built wheel, installed",
    "HO02": "real git worktrees",
    "HO03": "real git merges",
    "HW05": "a real browser",
}
_ID = re.compile(r"[A-Z]{2}\d\d")


@dataclass(frozen=True)
class Outside:
    """Test files that run from another folder with its own Python."""

    root: Path
    pattern: str
    python: Path


@dataclass(frozen=True)
class Row:
    id: str
    result: str  # PASS, FAIL or NOT RUN
    how: str
    evidence: str


@dataclass(frozen=True)
class Report:
    rows: tuple[Row, ...]
    problems: tuple[str, ...]
    ran_at: str = ""  # of a reused run

    @property
    def code(self) -> int:
        return int(bool(self.problems) or any(r.result != "PASS" for r in self.rows))


def ids_of(name: str) -> set[str]:
    """The IDs a test name carries. An ID in the parameters narrows a name that lists several."""
    function, _, parameters = name.partition("[")
    in_parameters = {p for p in re.split(r"[^A-Za-z0-9]", parameters) if _ID.fullmatch(p)}
    return in_parameters or {p for p in function.split("_") if _ID.fullmatch(p)}


def spec_ids(spec: Path) -> dict[str, str]:
    text = spec.read_text("utf-8")
    section = text.split("## 4.", 1)[1].split("\n## ", 1)[0]
    return dict(re.findall(r"^- \*\*([A-Z]{2}\d\d)\*\* (.+)$", section, re.M))


def written_tests(root: Path, files: Sequence[str]) -> dict[str, set[str]]:
    """ID to the files that have a test function naming it, read from the source."""
    found: dict[str, set[str]] = {}
    for file in files:
        tree = ast.parse((root / file).read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith(
                "test_"
            ):
                for one in ids_of(node.name):
                    found.setdefault(one, set()).add(file)
    return found


def git_state(root: Path) -> tuple[str, bool]:
    def git(*args: str) -> str:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else ""

    return git("rev-parse", "--short", "HEAD") or "no commit", bool(
        git("status", "--porcelain", "--", "src", "tests")
    )


def source_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted((root / "src").rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def fixture_note(root: Path, one: str) -> str | None:
    """A live run that left its output as a test fixture, but no saved verdict."""
    folder = root / "tests" / "engines" / "fixtures"

    def text(name: str) -> str:
        path = folder / f"{name}.jsonl"
        return path.read_text("utf-8") if path.is_file() else ""

    def date(content: str) -> str | None:
        found = re.search(r'"written_at":"(\d{4}-\d\d-\d\d)', content)
        return found[1] if found else None

    if one == "HE01":
        content = text("claude_resume")
        shown = "done.txt" in content and content.count('"type":"result"') == 2
        names, when = "claude_resume", date(content)
    elif one == "HE02":
        content = text("codex_resume")
        shown = "done.txt" in content and content.count('"turn.completed"') == 2
        # Codex writes no dates; the Claude captures of the same session carry one.
        names, when = "codex_resume", date(text("claude_resume"))
    elif one == "HE05":
        both = [text("claude_tools"), text("codex_tools")]
        shown = all("propose_next" in c and "BLUEBIRD-7" in c for c in both)
        names, when = "claude_tools, codex_tools", date(both[0])
    else:
        return None
    if not shown or when is None:
        return None
    if one == "HE02":
        names += "; date from the Claude captures, Codex writes none"
    return f"passed when run on {when}, no saved record (fixtures: {names})"


def _short(names: Sequence[str]) -> str:
    plain = [re.sub(r"^test_(?:[A-Z]{2}\d\d_)*", "", n).replace("_", " ") for n in names]
    return plain[0][:70] + (f" (+{len(plain) - 1} more)" if len(plain) > 1 else "")


def _row(
    one: str,
    live: bool,
    cases: Sequence[lanes.Case],
    files: set[str],
    reported: set[str],
    broken: set[str],
    record: dict[str, Any] | None,
    ran_now: bool,
    digest: str,
    note: str | None,
) -> Row:
    kind = "real process" if one in REAL_PROCESS else "offline test"
    failed = [c for c in cases if c.outcome == "failed"]
    passed = [c for c in cases if c.outcome == "passed"]
    skipped = [c for c in cases if c.outcome == "skipped"]
    if failed:
        return Row(
            one,
            "FAIL",
            kind,
            f"{len(failed)} of {len(cases)} failed: {_short([c.name for c in failed])}",
        )
    # A known failure keeps the test run green, but the requirement is still not met.
    known = [c for c in cases if c.outcome == "xfailed"]
    if known:
        return Row(
            one,
            "FAIL",
            kind,
            f"known, not met: {_short([c.name for c in known])}; {len(passed)} passed",
        )
    if files & broken:
        return Row(one, "FAIL", kind, f"does not import: {', '.join(sorted(files & broken))}")
    if record:
        where = f"live record {record['date'][:10]} at {record['commit']}"
        if record["dirty"]:
            where += " + uncommitted"
        how = "live run now" if ran_now else where
        results = record["tests"]
        bad = [name for name, outcome in results.items() if outcome == "failed"]
        if bad:
            return Row(one, "FAIL", how, f"live test failed: {_short(bad)}")
    missing = files - reported
    # A file of live tests gives no result in the offline run; its record speaks for it.
    if missing and not live:
        return Row(one, "NOT RUN", kind, f"no result from {', '.join(sorted(missing))}")
    if live:
        offline = f"; {len(passed)} offline tests pass" if passed else ""
        if record and "passed" in record["tests"].values():
            count = sum(o == "passed" for o in record["tests"].values())
            stale = "" if record["source"] == digest else "; source changed since"
            return Row(one, "PASS", how, f"{count} live test(s) passed{stale}{offline}")
        if note:
            return Row(one, "NOT RUN", "fixture only", f"{note}{offline}")
        reason = "live test not run, no saved record" if files else "no test names this ID"
        return Row(one, "NOT RUN", "-", f"{reason}{offline}")
    if passed:
        extra = f"; {len(skipped)} skipped" if skipped else ""
        label = f"{REAL_PROCESS[one]}: " if one in REAL_PROCESS else ""
        return Row(
            one,
            "PASS",
            kind,
            f"{label}{len(passed)} passed{extra}: {_short([c.name for c in passed])}",
        )
    if skipped:
        return Row(one, "NOT RUN", kind, f"all {len(skipped)} skipped on this computer")
    return Row(one, "NOT RUN", "-", "no test names this ID")


def _live_nodes(root: Path, python: str, files: Sequence[str], wanted: set[str]) -> list[str]:
    command = [python, "-m", "pytest", *files, "-m", "live", "--collect-only", "-q"]
    done = subprocess.run(command, cwd=root, capture_output=True, text=True)
    nodes = [line for line in done.stdout.splitlines() if "::" in line]
    return [n for n in nodes if ids_of(n.rsplit("::", 1)[1]) & wanted]


def verify(
    root: Path,
    *,
    logs: Path,
    live: set[str] | None = None,
    outside: Outside | None = None,
    python: str = sys.executable,
    kept: Path | None = None,
) -> Report:
    """`live` is the IDs to run for real; None runs none of them. `kept` is the report of a run of
    all offline tests to use instead of a new one, if no file has changed since."""
    spec = spec_ids(root / "SPEC.md")
    records = root / "docs" / "evidence" / "live"
    files = lanes.test_files(root)
    written = written_tests(root, files)
    suites = [(root, python, files)]
    if outside:
        other = sorted(
            p.relative_to(outside.root).as_posix() for p in outside.root.glob(outside.pattern)
        )
        for one, found in written_tests(outside.root, other).items():
            written.setdefault(one, set()).update(found)
        suites.append((outside.root, str(outside.python), other))
    problems: list[str] = []
    done: list[lanes.Lane] = []
    ran_at = ""
    if kept:
        found_run = lanes.kept_run(root, kept)
        if isinstance(found_run, str):
            raise SystemExit(f"The last run cannot be used: {found_run}. Leave out --reuse.")
        cases, start = found_run
        ran_at = start.isoformat(timespec="seconds")
    else:
        done = lanes.run(root, files, logs=logs, python=python)
        cases = [c for lane in done for c in lane.cases]
    broken = {c.file for c in cases if c.outcome == "failed" and c.name.startswith("tests.")}
    for lane in done:
        if lane.code and not lane.count("failed"):
            problems.append(f"test lane {lane.number} exit {lane.code}; see {lane.log}")
    for case in cases:
        if case.outcome == "failed" and not ids_of(case.name) & spec.keys():
            problems.append(f"failed, no spec ID: {case.file}::{case.name}")

    commit, dirty = git_state(root)
    digest = source_digest(root)
    ran: set[str] = set()
    if live:
        records.mkdir(parents=True, exist_ok=True)
        results: dict[str, dict[str, str]] = {}
        for suite_root, suite_python, suite_files in suites:
            if not Path(suite_python).is_file():
                problems.append(
                    f"{suite_root.name}: no Python at {suite_python}; run uv sync there"
                )
                continue
            nodes = _live_nodes(suite_root, suite_python, suite_files, live)
            if not nodes:
                continue
            # One process: live tests share accounts, ports and the OS timer.
            for lane in lanes.run(
                suite_root,
                nodes,
                logs=logs / f"live-{suite_root.name}",
                lanes=1,
                pytest_args=["-m", "live"],
                python=suite_python,
            ):
                if lane.code and not lane.count("failed"):
                    problems.append(f"live run exit {lane.code}; see {lane.log}")
                for case in lane.cases:
                    for one in ids_of(case.name) & live:
                        if case.outcome != "skipped":
                            results.setdefault(one, {})[f"{case.file}::{case.name}"] = case.outcome
        for one, tests in results.items():
            fresh = {
                "id": one,
                "date": datetime.now(UTC).isoformat(timespec="seconds"),
                "commit": commit,
                "dirty": dirty,
                "source": digest,
                "platform": sys.platform,
                "tests": tests,
            }
            (records / f"{one}.json").write_text(json.dumps(fresh, indent=1) + "\n", "utf-8")
            ran.add(one)

    reported = {c.file for c in cases}
    rows = []
    for one, text in spec.items():
        is_live = one in LIVE_IDS or "(live" in text
        saved = records / f"{one}.json"
        record: dict[str, Any] | None = None
        if is_live and saved.is_file():
            record = json.loads(saved.read_text("utf-8"))
        if live and one in live and one not in ran:
            record = None  # asked to run it now and nothing ran: an old record is not this run
        rows.append(
            _row(
                one,
                is_live,
                [c for c in cases if one in ids_of(c.name)],
                written.get(one, set()),
                reported,
                broken,
                record,
                one in ran,
                digest,
                fixture_note(root, one),
            )
        )
    return Report(tuple(rows), tuple(problems), ran_at)


def table(report: Report) -> str:
    lines = [f"{'ID':5} {'RESULT':8} {'HOW':50} EVIDENCE"]
    lines += [f"{r.id:5} {r.result:8} {r.how:50} {r.evidence}" for r in report.rows]
    totals = ", ".join(
        f"{sum(r.result == name for r in report.rows)} {name}"
        for name in ("PASS", "FAIL", "NOT RUN")
    )
    lines += [f"{len(report.rows)} IDs: {totals}"]
    lines += [f"problem: {p}" for p in report.problems]
    return "\n".join(lines)


def save(report: Report, root: Path) -> Path:
    folder = root / "docs" / "evidence"
    folder.mkdir(parents=True, exist_ok=True)
    commit, dirty = git_state(root)
    at = datetime.now(UTC).isoformat(timespec="seconds")
    state = f"{commit}{' with uncommitted changes in src or tests' if dirty else ''}"
    totals = {
        name: sum(r.result == name for r in report.rows) for name in ("PASS", "FAIL", "NOT RUN")
    }
    data = {
        "date": at,
        "commit": commit,
        "uncommitted": dirty,
        "platform": sys.platform,
        "totals": totals,
        "exit_code": report.code,
        "rows": [asdict(r) for r in report.rows],
        "problems": list(report.problems),
    }
    (folder / "verify.json").write_text(json.dumps(data, indent=1) + "\n", "utf-8")
    text = [
        "# Evidence for SPEC.md section 4",
        "",
        f"Made by `scripts/verify.py` on {at} at {state}, on {sys.platform}.",
        "",
        ", ".join(f"{n} {name}" for name, n in totals.items()) + ".",
        "A live record is the saved result of an earlier run, not a run made now.",
        *([f"The offline tests ran at {report.ran_at}."] if report.ran_at else []),
        "",
        "| ID | Result | How shown | Evidence |",
        "|---|---|---|---|",
        *(
            f"| {r.id} | {r.result} | {r.how} | {r.evidence.replace('|', '/')} |"
            for r in report.rows
        ),
    ]
    if report.problems:
        text += ["", "Other problems:", "", *(f"- {p}" for p in report.problems)]
    (folder / "verify.md").write_text("\n".join(text) + "\n", "utf-8")
    return folder / "verify.md"


_SELF_SPEC = """## 4. Acceptance tests
- **ZZ01** A test that passes.
- **ZZ02** A test that fails.
- **ZZ03** No test.
- **ZZ04** A skipped test.
- **ZZ05** Offline test only (live).
- **ZZ06** A live test (live).
- **ZZ07** A live test with a failing record (live).
- **ZZ08** One test passes, and one is a known failure.

## 5. Not claimed
"""

_SELF_TESTS = """import pytest

def test_ZZ01_passes():
    pass

def test_ZZ02_fails():
    assert 1 == 2

@pytest.mark.skip(reason="self-test")
def test_ZZ04_skipped():
    pass

def test_ZZ05_offline_part():
    pass

@pytest.mark.live
def test_ZZ06_live():
    pass

@pytest.mark.live
def test_ZZ07_live():
    pass

def test_ZZ08_one_part():
    pass

@pytest.mark.xfail(strict=True, reason="self-test")
def test_ZZ08_known_failure():
    assert 1 == 2
"""


def self_test() -> int:
    """Run the same machinery over a small made-up project and check every verdict."""
    with tempfile.TemporaryDirectory(prefix="wverify-") as folder:
        root = Path(folder)
        (root / "tests").mkdir()
        (root / "docs" / "evidence" / "live").mkdir(parents=True)
        (root / "src").mkdir()
        (root / "SPEC.md").write_text(_SELF_SPEC, "utf-8")
        (root / "tests" / "test_made_up.py").write_text(_SELF_TESTS, "utf-8")
        (root / "pyproject.toml").write_text(
            "[tool.pytest.ini_options]\nmarkers = ['live: real']\naddopts = \"-m 'not live'\"\n",
            "utf-8",
        )
        failed = {
            "id": "ZZ07",
            "date": "2000-01-01",
            "commit": "abc",
            "dirty": False,
            "source": "",
            "tests": {"test_ZZ07_live": "failed"},
        }
        (root / "docs" / "evidence" / "live" / "ZZ07.json").write_text(json.dumps(failed), "utf-8")
        expected = ["PASS", "FAIL", "NOT RUN", "NOT RUN", "NOT RUN", "NOT RUN", "FAIL", "FAIL"]
        report = verify(root, logs=root / "logs")
        print(table(report))
        wrong = [r.result for r in report.rows] != expected or report.code != 1
        live = verify(root, logs=root / "logs", live={"ZZ06"})
        later = verify(root, logs=root / "logs")
        wrong |= [live.rows[5].result, live.rows[5].how] != ["PASS", "live run now"]
        wrong |= later.rows[5].result != "PASS" or not later.rows[5].how.startswith("live record")
        print(f"with --live ZZ06:  {live.rows[5].result}, {live.rows[5].how}")
        print(f"the run after it:  {later.rows[5].result}, {later.rows[5].how}")
    print("self-test FAILED" if wrong else "self-test passed: failures and missing tests show")
    return int(wrong)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description="Show the evidence for every SPEC test ID.")
    parser.add_argument("--live", nargs="*", metavar="ID", help="run these live tests (none: all)")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument(
        "--reuse", action="store_true", help="use the last check.py run, if no file changed since"
    )
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    live = None
    if args.live is not None:
        live = set(args.live) or set(LIVE_IDS)
        unknown = live - LIVE_IDS
        if unknown:
            parser.error(f"not a live ID: {', '.join(sorted(unknown))}")
    repo = ROOT.parent
    python = repo / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    report = verify(
        ROOT,
        logs=ROOT / "var" / "verify",
        live=live,
        outside=Outside(repo, "case-studies/**/test_*.py", python),
        kept=ROOT / "var" / "check" / "tests.xml" if args.reuse else None,
    )
    print(table(report))
    print(f"saved {save(report, ROOT)}")
    return report.code


if __name__ == "__main__":
    sys.exit(main())
