"""Run every quality gate and print its real exit code. Exits 1 if any gate fails."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PNPM = shutil.which("pnpm") or "pnpm"

GATES: dict[str, tuple[list[str], Path]] = {
    "lint": ([sys.executable, "-m", "ruff", "check", "."], ROOT),
    "format": ([sys.executable, "-m", "ruff", "format", "--check", "."], ROOT),
    "types": ([sys.executable, "-m", "mypy"], ROOT),
    "tests": ([sys.executable, "-m", "pytest", "--ignore=tests/e2e", "-ra"], ROOT),
    "browser": ([sys.executable, "-m", "pytest", "tests/e2e", "-ra", "-s"], ROOT),
    "web-lint": ([PNPM, "lint"], ROOT / "web"),
    "web-types": ([PNPM, "typecheck"], ROOT / "web"),
    "web-build": ([PNPM, "build"], ROOT / "web"),
}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    wanted = sys.argv[1:] or list(GATES)
    logs = ROOT / "var" / "check"
    logs.mkdir(parents=True, exist_ok=True)
    failed = False
    for name in wanted:
        command, cwd = GATES[name]
        log = logs / f"{name}.log"
        started = time.monotonic()
        with log.open("wb") as out:
            code = subprocess.run(command, cwd=cwd, stdout=out, stderr=subprocess.STDOUT).returncode
        text = log.read_text(encoding="utf-8", errors="replace")
        lines = [line for line in text.splitlines() if line.strip()]
        summary = lines[-1][:90] if lines else "(no output)"
        print(f"{name:10} exit {code}  {time.monotonic() - started:6.1f}s  {summary}")
        if name in {"tests", "browser"} and not re.search(r"\d+ passed", text):
            print(f"{name:10} counted as a failure: no test passed")
            failed = True
        if code:
            failed = True
            print("\n".join(f"    {line[:180]}" for line in lines[-25:]))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
