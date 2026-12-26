"""Run the test files in separate pytest processes, each with its own temporary folder."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

LANE_TIMEOUT_S = 600
_MAX_LANES = 8
_GB_PER_LANE = 0.8
_BATCHES_PER_LANE = 3  # a free lane takes the next batch, so a wrong guess costs little


@dataclass(frozen=True)
class Case:
    file: str  # relative to the root, with forward slashes
    name: str  # the function, with its parameter id if it has one
    outcome: str  # passed, failed, xfailed (a failure we know of) or skipped
    seconds: float


@dataclass(frozen=True)
class Lane:
    number: int
    files: tuple[str, ...]
    code: int
    seconds: float
    cases: tuple[Case, ...]
    log: Path

    def count(self, outcome: str) -> int:
        return sum(case.outcome == outcome for case in self.cases)

    @property
    def ok(self) -> bool:
        return self.code == 0 and self.count("passed") > 0


def test_files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.glob("tests/**/test_*.py"))


def free_memory_gb() -> float:
    if sys.platform == "win32":

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong)
                for name in ("total", "free", "tp", "fp", "tv", "fv", "xv")
            ]

        status = Status()
        status.length = ctypes.sizeof(status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return float(status.free) / 1024**3
    try:
        return float(os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")) / 1024**3
    except (ValueError, OSError):
        return 8.0  # macOS does not say


def lane_count(files: int) -> int:
    by_cpu = (os.cpu_count() or 2) // 2
    by_memory = int(free_memory_gb() // _GB_PER_LANE)
    return max(1, min(by_cpu, by_memory, _MAX_LANES, files))


def pack(files: Sequence[str], lanes: int, weights: Mapping[str, float]) -> list[list[str]]:
    """Longest file first, each into the lane with the least work so far."""
    packed: list[list[str]] = [[] for _ in range(lanes)]
    load = [0.0] * lanes
    for file in sorted(files, key=lambda f: (-weights.get(f, 1.0), f)):
        lightest = load.index(min(load))
        packed[lightest].append(file)
        load[lightest] += weights.get(file, 1.0)
    return [sorted(p) for p in packed if p]


def run(
    root: Path,
    targets: Sequence[str],
    *,
    logs: Path,
    lanes: int | None = None,
    pytest_args: Sequence[str] = (),
    env: Mapping[str, str] | None = None,
    python: str = sys.executable,
    on_done: Callable[[Lane], None] | None = None,
) -> list[Lane]:
    """`targets` are test files, or node ids when `lanes` is 1."""
    logs.mkdir(parents=True, exist_ok=True)
    timings = logs / "timings.json"
    weights: dict[str, float] = {}
    if timings.is_file():
        weights = json.loads(timings.read_text("utf-8"))
    for file in targets:
        if file not in weights and (root / file).is_file():
            weights[file] = (root / file).read_text("utf-8").count("def test_") * 0.5
    side_by_side = lanes or lane_count(len(targets))
    batches = 1 if side_by_side == 1 else min(len(targets), side_by_side * _BATCHES_PER_LANE)
    packed = pack(targets, batches, weights)
    packed.sort(key=lambda files: -sum(weights.get(file, 1.0) for file in files))

    def one(number: int) -> Lane:
        lane = _run_lane(
            root, number, packed[number], logs, python=python, args=pytest_args, extra=env or {}
        )
        if on_done:
            on_done(lane)
        return lane

    with ThreadPoolExecutor(max_workers=side_by_side) as pool:
        done = list(pool.map(one, range(len(packed))))
    for file, seconds in by_file(done).items():
        weights[file] = seconds
    timings.write_text(json.dumps(weights, indent=1, sort_keys=True), "utf-8")
    return done


def by_file(lanes: Sequence[Lane]) -> dict[str, float]:
    spent: dict[str, float] = {}
    for lane in lanes:
        for case in lane.cases:
            spent[case.file] = spent.get(case.file, 0.0) + case.seconds
    return spent


def _run_lane(
    root: Path,
    number: int,
    files: Sequence[str],
    logs: Path,
    *,
    python: str,
    args: Sequence[str],
    extra: Mapping[str, str],
) -> Lane:
    # A short name: tests build deep folders, and Windows limits path length.
    folder = Path(tempfile.mkdtemp(prefix=f"wl{number}-"))
    (folder / "tmp").mkdir()
    report = folder / "report.xml"
    log = logs / f"lane-{number}.log"
    kept = log.with_suffix(".xml")
    kept.unlink(missing_ok=True)  # one of an earlier run would speak for this one
    temp = str(folder / "tmp")
    env = {**os.environ, "TMP": temp, "TEMP": temp, "TMPDIR": temp}
    env |= {"WORKER_HOME": str(folder / "home"), **extra}
    command = [python, "-m", "pytest", *files, "-q", "-ra", "-p", "no:cacheprovider"]
    command += [f"--basetemp={folder / 'pt'}", f"--junitxml={report}", *args]
    started = time.monotonic()
    with log.open("wb") as out:
        process = subprocess.Popen(
            command,
            cwd=root,
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
            start_new_session=sys.platform != "win32",
        )
        timer = threading.Timer(LANE_TIMEOUT_S, _kill_tree, [process])
        timer.start()
        try:
            code = process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:
                _kill_tree(process)
    seconds = time.monotonic() - started
    cases = tuple(_cases(report, root)) if report.is_file() else ()
    if report.is_file():
        shutil.copyfile(report, kept)
    remove_folder(folder)
    return Lane(number, tuple(files), code, seconds, cases, log)


def _kill_tree(process: subprocess.Popen[bytes]) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        os.killpg(process.pid, signal.SIGKILL)


def remove_folder(folder: Path) -> None:
    def writable(function: Callable[[str], object], path: str, error: BaseException) -> None:
        # git marks its objects read-only, and Windows will not delete those.
        try:
            os.chmod(path, stat.S_IWRITE)
            function(path)
        except OSError:
            pass  # something still holds it; it is in the system temp folder

    shutil.rmtree(folder, onexc=writable)


def kept_run(root: Path, report: Path) -> tuple[list[Case], datetime] | str:
    """The results of the last `check.py`, or why they do not count for the files as they are."""
    if not report.is_file():
        return "there is no saved run"
    suites = ET.parse(report).getroot().iter("testsuite")  # noqa: S314 (our own file)
    starts = [datetime.fromisoformat(s.attrib["timestamp"]) for s in suites]
    if not starts:
        return "the saved run has no results"
    start = min(starts).timestamp()
    single = [root / "pyproject.toml", root / "uv.lock"]
    folders = [p for f in ("src", "tests", "skills", "bench") for p in (root / f).rglob("*")]
    for path in single + folders:
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.stat().st_mtime > start:
            return f"{path.relative_to(root).as_posix()} changed after it started"
    return _cases(report, root), min(starts)


def _cases(report: Path, root: Path) -> list[Case]:
    found = []
    for case in ET.parse(report).getroot().iter("testcase"):  # noqa: S314 (our own file)
        dotted = case.get("classname") or case.get("name", "")
        parts = dotted.split(".")
        while parts and not (root / Path(*parts)).with_suffix(".py").is_file():
            parts.pop()
        children = {child.tag for child in case}
        if children & {"failure", "error"}:
            outcome = "failed"
        elif (skipped := case.find("skipped")) is not None:
            outcome = "xfailed" if skipped.get("type") == "pytest.xfail" else "skipped"
        else:
            outcome = "passed"
        file = "/".join(parts) + ".py" if parts else dotted
        found.append(Case(file, case.get("name", ""), outcome, float(case.get("time", 0))))
    return found
