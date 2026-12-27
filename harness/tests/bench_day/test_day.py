"""The simulated day: its clock, its counting, and the published numbers."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bench import day
from bench.day import Day, load, report, simulate
from bench.day_world import DAY, HOUR, events, jobs
from bench.skiploop import SkipLoop
from theworker_harness.core import pauses, tasks
from theworker_harness.home import Home


@pytest.fixture(autouse=True)
def key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKER_BENCH_DAY_KEY", "not-a-real-key-0000")


@pytest.fixture
def lived(tmp_path: Path) -> Iterator[list[Day]]:
    days: list[Day] = []
    yield days
    for one in days:
        one.close()


def live(lived: list[Day], folder: Path, *, rough: bool, until: float) -> dict[str, Any]:
    one = Day(folder, rough=rough, until=until)
    lived.append(one)
    one.live()
    return one.count()


# --- The loop -------------------------------------------------------------------------------------


def test_waiting_takes_no_real_time_and_keeps_its_order() -> None:
    loop, seen = SkipLoop(), []

    async def after(seconds: float) -> None:
        await asyncio.sleep(seconds)
        seen.append(round(loop.time()))

    async def main() -> None:
        await asyncio.gather(after(DAY), after(5), after(HOUR))

    began = time.perf_counter()
    loop.run_until_complete(main())
    loop.close()
    assert seen == [5, HOUR, DAY]
    assert time.perf_counter() - began < 5


def test_a_working_thread_holds_the_clock_and_timers_still_fire() -> None:
    """`try_checks` waits in a thread for an answer that a timer of the loop has to give."""
    loop = SkipLoop()
    answered: list[bool] = []

    def ask() -> float:
        deadline = time.monotonic() + 10
        while not answered and time.monotonic() < deadline:
            time.sleep(0.01)
        return loop.time()

    async def main() -> float:
        loop.call_later(0.2, answered.append, True)
        return await asyncio.to_thread(ask)

    at = loop.run_until_complete(main())
    loop.run_until_complete(loop.shutdown_default_executor())
    loop.close()
    assert answered
    assert at < 5  # not skipped ahead while the thread worked


# --- The day --------------------------------------------------------------------------------------


def test_the_mix_is_the_one_that_is_described() -> None:
    found = events(1)
    assert found == events(1) != events(2)
    assert sum(e.matters for e in found) == 20
    assert sum(not e.matters for e in found) == 200
    assert sum(job.rule is None for job in jobs()) == 10
    assert all(0 <= e.at < DAY for e in found)


def test_two_runs_of_the_same_hours_count_the_same() -> None:
    counted = [simulate(rough=False, until=0.8 * HOUR) for _ in range(2)]
    for one in counted:
        del one["database"]  # its size depends on random ids
    assert counted[0] == counted[1]
    # The first look at each of the two files. After that code looks, and there was nothing to do.
    # No mail is open at the first look at the checks of the mailbox, so that starts nothing.
    assert {name: row["runs"] for name, row in counted[0]["work"].items()} == {
        "price page": 1,
        "service status": 1,
    }


def test_the_counts_are_those_the_harness_stored(
    lived: list[Day], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also over an orderly restart. Only answers that were cut off are not in it."""
    monkeypatch.setattr(day, "RESTARTED", (5.0, 65.0))
    found = live(lived, tmp_path, rough=True, until=1.6 * HOUR)
    assert found["matter"]["m-6"] is not None
    home = lived[0].home
    rows = home.db.read().execute("SELECT status, usage FROM runs").fetchall()
    stored = sum(json.loads(r["usage"]).get("input_tokens", 0) for r in rows)
    cut = [r for r in rows if r["status"] == "cancelled"]
    assert len(cut) == 1  # the first look at the status page
    answered = lived[0].provider.requests
    in_cut = {r.number for r in lived[0].provider.runs if r.at < 5}
    unknown = sum(r.input for r in answered if r.run in in_cut)
    assert stored == found["input"] - unknown
    assert found["tasks"]["lost"] == 0


def test_a_killed_process_loses_its_run_but_not_the_task(
    lived: list[Day], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(day, "RESTARTED", (100.0, 101.0))
    monkeypatch.setattr(day, "KILLED", (5408.0, 5700.0))  # while it answers m-6
    found = live(lived, tmp_path, rough=True, until=6000)
    home: Home = lived[0].home
    statuses = [r["status"] for r in home.db.read().execute("SELECT status FROM runs")]
    assert statuses.count("lost") == 1
    assert "cancelled" not in statuses
    assert found["work"]["mailbox"]["runs"] == 2  # the killed one, and that one again
    assert found["matter"]["m-6"] is not None
    assert found["tasks"]["lost"] == 0


def test_an_outage_is_no_model_call_and_an_unseen_event_is_missed(
    lived: list[Day], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(day, "RESTARTED", (100.0, 101.0))
    monkeypatch.setattr(day, "DOWN", (3300.0, 9 * HOUR))
    found = live(lived, tmp_path, rough=True, until=1.6 * HOUR)
    assert found["work"]["mailbox"]["no_answer"] >= 1
    assert found["refused_requests"] == 4 * sum(r["no_answer"] for r in found["work"].values())
    assert found["matter"] == {"m-6": None}
    assert all(t.open for t in tasks.list_(lived[0].home, "local", open_only=True))
    (pause,) = pauses.current(lived[0].home)
    assert pause.why == "down"  # said by the built-in engine itself


def test_the_stored_day_was_run_on_this_code() -> None:
    """Else the published numbers belong to older code. Run `python -m bench.day --name watched`
    again, then `python docs/readme/make.py`, and renew bench/DAY.md and the README."""
    (watched,) = [s for s in load() if s["name"] == "watched"]
    assert watched.get("decides") == day.decided()


def test_the_numbers_in_the_readme_are_the_stored_ones() -> None:
    harness = Path(day.__file__).parent.parent
    top = harness.parent
    today, watched = (
        next(s for s in load() if s["name"] == name)["days"]["calm"]
        for name in ("today", "watched")
    )
    needless = [sum(w["needless"] for w in d["work"].values()) for d in (today, watched)]
    runs = sum(w["runs"] for w in watched["work"].values())
    rows = json.loads((harness / "bench" / "results" / "codemode.json").read_text("utf-8"))["rows"]
    tokens = [
        next(
            r["input"]
            for r in rows
            if (r["task"], r["tools"], r["arm"]) == ("filter 400 rows", 59, arm)
        )
        for arm in ("direct", "code")
    ]
    said = [
        f"Needless runs on a simulated day: {needless[0]} → {needless[1]}",
        f"Input tokens, estimated: {tokens[0]:,} → {tokens[1]:,}",
    ]
    readme = (top / "README.md").read_text("utf-8")
    failed = f"{needless[1] / runs:.1%} needless runs on a simulated day"
    assert f"{needless[1]} of {runs} runs were needless" in " ".join(readme.split())
    for text in said:
        assert text in readme
    for theme in ("light", "dark"):
        for name, text in zip(
            ("always-on", "code-mode", "evidence"), [*said, failed], strict=False
        ):
            picture = (
                top
                / "docs"
                / "readme"
                / (f"evidence-{theme}.svg" if name == "evidence" else f"card-{name}-{theme}.svg")
            )
            assert text.split(": ")[-1] in picture.read_text("utf-8")


def test_the_published_numbers_are_the_stored_ones() -> None:
    stored = load()
    assert "today" in [s["name"] for s in stored]
    published = (Path(day.__file__).parent / "DAY.md").read_text("utf-8")
    assert report(stored) in published


NEW = "watched"


def test_HT08_no_event_is_missed_and_no_task_is_lost() -> None:
    """From the stored days: one takes minutes. Run them again when the design changes."""
    days = next(s for s in load() if s["name"] == NEW)["days"]
    missed = {d: [name for name, s in days[d]["matter"].items() if s is None] for d in days}
    # INC-3 was over before the provider was back, so no model could have read the page in time.
    assert missed == {"calm": [], "rough": ["INC-3"]}
    for counted in days.values():
        assert (counted["tasks"]["lost"], counted["tasks"]["stuck"]) == (0, [])
        assert set(counted["tasks"]["one_off"].values()) == {"done"}


@pytest.mark.xfail(strict=True, reason="not reached: see `Not accepted yet` in bench/DAY.md")
def test_HT08_at_most_one_run_in_twenty_is_needless() -> None:
    calm = next(s for s in load() if s["name"] == NEW)["days"]["calm"]
    runs = sum(row["runs"] for row in calm["work"].values())
    assert sum(row["needless"] for row in calm["work"].values()) <= 0.05 * runs
