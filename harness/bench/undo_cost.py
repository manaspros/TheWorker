"""What a picture of a folder costs (docs/UNDO.md): seconds and disk for 20,000 files.

    uv run python bench/undo_cost.py FOLDER     make the folder there once, then measure

The folder is read once before anything is timed, as a virus scanner looks at a new file when it is
first opened, and a person's folder is not new.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from theworker_harness.core import pictures, undo
from theworker_harness.home import Home

FILES = 20_000


def path_of(folder: Path, number: int) -> Path:
    return folder / f"pkg{number % 40}" / f"mod{number % 500 // 50}" / f"f{number}.py"


def make(folder: Path) -> None:
    chance = random.Random(1)  # the same files each time
    words = ["".join(chance.choice("abcdefgh") for _ in range(6)) for _ in range(2000)]
    for number in range(FILES):
        path = path_of(folder, number)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = " ".join(chance.choice(words) for _ in range(chance.randint(50, 600)))
        path.write_text(f"{number} {text}\n", "utf-8")


def disk(folder: Path) -> float:
    total = sum(os.path.getsize(os.path.join(a, f)) for a, _, fs in os.walk(folder) for f in fs)
    return total / 1e6


def measure(folder: Path, repo: bool) -> None:
    shutil.rmtree(folder / ".git", ignore_errors=True)
    if repo:
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        home = Home.open(Path(scratch) / "home")
        print("git repository" if repo else "plain folder", f"of {disk(folder):.1f} MB")

        def timed(label: str, entry: str, phase: str) -> None:
            started = time.perf_counter()
            pictures.take(home, folder, entry, phase)
            spent = time.perf_counter() - started
            print(f"  {label}: {spent:.1f} s, pictures {disk(home.path / 'pictures'):.1f} MB")

        timed("first picture", "run_1", "before")
        timed("after, nothing changed", "run_1", "after")
        timed("a later run, before", "run_2", "before")
        for number in range(20):
            path_of(folder, number).write_text(f"changed {number}\n", "utf-8")
        timed("after 20 files changed", "run_2", "after")
        started = time.perf_counter()
        made = undo.plan(home, folder=folder)
        print(f"  preview: {time.perf_counter() - started:.1f} s, {len(made.changes)} files")
        started = time.perf_counter()
        undo.apply(home, home.owner, made)
        print(f"  undo: {time.perf_counter() - started:.1f} s", flush=True)
        home.db.close()


def main() -> None:
    folder = Path(sys.argv[1]).resolve()
    if not folder.exists():
        make(folder)
    started = time.perf_counter()
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(Path.read_bytes, folder.rglob("*.py")))
    print(f"read once in {time.perf_counter() - started:.0f} s (not counted)", flush=True)
    for repo in (True, False):
        measure(folder, repo)


if __name__ == "__main__":
    main()
