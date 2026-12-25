"""Run every quality gate and print its real exit code. Exits 1 if any gate fails.

uv run python scripts/check.py [--lanes N] [--only tests|web-build]

`.preci.yml` runs the same gates one by one before a push.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import lanes

ROOT = Path(__file__).resolve().parent.parent
WEBUI = ROOT / "webui"
STATIC = ROOT / "src" / "theworker_harness" / "web" / "static"
LOGS = ROOT / "var" / "check"


@dataclass(frozen=True)
class Gate:
    name: str
    code: int
    seconds: float
    output: str

    def line(self) -> str:
        lines = [line for line in self.output.splitlines() if line.strip()]
        summary = lines[-1][:80] if lines else "(no output)"
        return f"{self.name:14} exit {self.code}  {self.seconds:6.1f}s  {summary}"


def command(name: str, argv: list[str], cwd: Path = ROOT) -> Gate:
    started = time.monotonic()
    program = shutil.which(argv[0])
    if program is None:
        return Gate(name, 127, 0.0, f"{argv[0]} is not installed")
    done = subprocess.run(
        [program, *argv[1:]], cwd=cwd, capture_output=True, encoding="utf-8", errors="replace"
    )
    return Gate(name, done.returncode, time.monotonic() - started, done.stdout + done.stderr)


def fresh_build() -> Gate:
    """Build the page somewhere else and compare it, byte for byte, with what ships."""
    with tempfile.TemporaryDirectory(prefix="wweb-") as folder:
        built = Path(folder) / "static"
        argv = ["pnpm", "exec", "vite", "build", "--outDir", str(built), "--emptyOutDir"]
        build = command("web-build", argv, WEBUI)
        if build.code:
            return build
        new, old = _files(built), _files(STATIC)
        wrong = [f"not in web/static: {n}" for n in sorted(new.keys() - old.keys())]
        wrong += [f"left over in web/static: {n}" for n in sorted(old.keys() - new.keys())]
        wrong += [f"differs: {n}" for n in sorted(new.keys() & old.keys()) if new[n] != old[n]]
    if wrong:
        wrong.append("web/static is stale. In webui run: pnpm build")
        return Gate("web-build", 1, build.seconds, "\n".join(wrong))
    return Gate(
        "web-build", 0, build.seconds, f"web/static equals a fresh build ({len(new)} files)"
    )


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


GATES: tuple[Callable[[], Gate], ...] = (
    lambda: command("lint", [sys.executable, "-m", "ruff", "check", "."]),
    lambda: command("format", [sys.executable, "-m", "ruff", "format", "--check", "."]),
    lambda: command("types", [sys.executable, "-m", "mypy"]),
    lambda: command("types-scripts", [sys.executable, "-m", "mypy", "scripts"]),
    lambda: command("web-lint", ["pnpm", "lint"], WEBUI),
    lambda: command("web-types", ["pnpm", "typecheck"], WEBUI),
    fresh_build,
)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    parser = argparse.ArgumentParser(description="Run every quality gate.")
    parser.add_argument("--lanes", type=int, help="test processes (default: from cores and memory)")
    parser.add_argument("--only", choices=("tests", "web-build"), help="one part, for .preci.yml")
    args = parser.parse_args()
    if args.only == "web-build":
        gate = fresh_build()
        print(gate.output if gate.code else gate.line())
        return gate.code
    started = time.monotonic()
    files = lanes.test_files(ROOT)
    count = args.lanes or lanes.lane_count(len(files))
    print(f"{len(files)} test files in {count} lanes; {lanes.free_memory_gb():.1f} GB free")
    with ThreadPoolExecutor() as pool:
        gates = [] if args.only else [pool.submit(gate) for gate in GATES]
        done = lanes.run(ROOT, files, logs=LOGS, lanes=count)
        results = [g.result() for g in gates]
    failed = False
    for gate in results:
        print(gate.line())
        (LOGS / f"{gate.name}.log").write_text(gate.output, "utf-8")
        if gate.code:
            failed = True
            _show(gate.output)
    for lane in done:
        counts = ", ".join(f"{lane.count(o)} {o}" for o in ("passed", "failed", "skipped"))
        print(f"tests lane {lane.number:<3} exit {lane.code}  {lane.seconds:6.1f}s  {counts}")
        if not lane.ok:
            failed = True
            if not lane.count("passed"):
                print("    counted as a failure: no test passed")
            _show(lane.log.read_text("utf-8", errors="replace"))
    _report(done)
    _join_reports(done)
    print(f"total {time.monotonic() - started:.1f}s  {'FAILED' if failed else 'all gates passed'}")
    return int(failed)


def _join_reports(done: list[lanes.Lane]) -> None:
    """One JUnit file for all lanes, so that preci can name the failing test."""
    whole = ET.Element("testsuites")
    for lane in done:
        report = lane.log.with_suffix(".xml")
        if report.is_file():
            whole.extend(ET.parse(report).getroot())  # noqa: S314 - pytest wrote it
    ET.ElementTree(whole).write(LOGS / "tests.xml", "utf-8", xml_declaration=True)


def _show(output: str) -> None:
    lines = [line for line in output.splitlines() if line.strip()]
    print("\n".join(f"    {line[:180]}" for line in lines[-30:]))


def _report(done: list[lanes.Lane]) -> None:
    cases = sorted((c for lane in done for c in lane.cases), key=lambda c: -c.seconds)
    totals = {
        o: sum(c.outcome == o for c in cases) for o in ("passed", "failed", "xfailed", "skipped")
    }
    print("tests " + ", ".join(f"{n} {o}" for o, n in totals.items()))
    print("slowest tests:")
    for case in cases[:10]:
        print(f"    {case.seconds:5.1f}s  {case.file}::{case.name}")
    spent = lanes.by_file(done)
    core = {f: s for f, s in spent.items() if f.startswith("tests/core/")}
    print(f"tests/core by file ({sum(core.values()):.1f}s of test time):")
    for file, seconds in sorted(core.items(), key=lambda item: -item[1]):
        print(f"    {seconds:5.1f}s  {file}")


if __name__ == "__main__":
    sys.exit(main())
