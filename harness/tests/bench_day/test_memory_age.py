"""The judge of bench/PROTOCOL-MEMORY-4.md: its worlds, its counting, and that it can fail."""

from __future__ import annotations

import json
import tomllib
from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from bench import memory
from bench import memory_age as bench
from bench.memory_names_2 import SENTENCE, SHORT, forms
from bench.memory_world import DAYS, MONTHS, PER_MONTH, Fact, Message, World, make, month_end
from theworker_harness.context.messages import tokens
from theworker_harness.context.records import Found, Records
from theworker_harness.home import Home

SEED = 101


@pytest.fixture(autouse=True)
def fewer_draws(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(memory, "DRAWS", 300)


def small() -> World:
    return make(SEED, changed=10, unchanged=8, implied=6, unknown=2)


# --- The worlds -----------------------------------------------------------------------------------


def test_the_added_talk_has_no_value_of_any_fact() -> None:
    world = make(SEED)
    values = [s.value for f in world.facts for s in f.statements]
    added = "\n".join(m.text for m in bench.later(SEED))
    assert not [v for v in values if v in added]


def test_the_added_talk_has_as_many_messages_in_each_month() -> None:
    added = bench.later(SEED)
    month = Counter((m.at - month_end(0)) // timedelta(days=DAYS) for m in added)
    assert month == dict.fromkeys(range(MONTHS, MONTHS + 24), PER_MONTH)
    assert len(make(SEED).messages) >= PER_MONTH * MONTHS


def test_every_present_value_is_at_least_two_years_old_at_the_end() -> None:
    world = bench.world_of(SEED, bench.THREE)
    end = month_end(bench.WORLDS[bench.THREE])
    two_years = timedelta(days=24 * DAYS)
    for fact in world.facts:
        present = fact.present(end)
        assert present
        assert end - fact.statements[-1].at >= two_years
        assert end - max(m.at for m in world.messages if present in m.text) >= two_years


def test_the_three_years_are_the_year_and_more_and_come_from_the_seed() -> None:
    year, three = bench.world_of(SEED, bench.YEAR), bench.world_of(SEED, bench.THREE)
    assert year.messages == make(SEED).messages
    assert three.messages[: len(year.messages)] == year.messages
    assert (three.facts, three.questions) == (year.facts, year.questions)
    assert bench.later(SEED) == bench.later(SEED) != bench.later(SEED + 1)


# --- Fake searches --------------------------------------------------------------------------------


class Fake:
    """A search that knows the answers. `before` finds the present value only in the large room,
    after the oldest one. What an arm does is what `kind` says."""

    def __init__(self, world: World, kind: str, only: Sequence[str] = ()) -> None:
        self.kind, self.only = kind, tuple(only)  # only: the arms that differ from `before`
        self.asked: list[tuple[str, str, int, datetime]] = []
        self.facts: dict[str, Fact] = {
            text: world.facts[q.fact]
            for q in world.questions
            if q.kind in bench.KINDS and not q.other_words
            for _, text in forms(q, SEED)
        }

    def __call__(self, arm: bench.Arm, question: str, room: int, now: datetime) -> str:
        self.asked.append((arm.name, question, room, now))
        fact = self.facts[question]
        present = fact.present(now) or ""
        old = fact.statements[0].value
        differs = arm.name != bench.BEFORE and (not self.only or arm.name in self.only)
        if differs and self.kind == "perfect":
            return f"{present}\n{old}"
        if differs and self.kind == "buries old texts":
            young = [s.value for s in fact.statements if now - s.at < timedelta(days=200)]
            return "\n".join(["talk of last week", *young])
        if differs and self.kind == "no room":
            return f"{present} " + "word " * 1_000
        if room == bench.SMALL:
            return present if fact.kind == "unchanged" else "talk"
        return f"{old}\n{present}" if old != present else present


def judged(kind: str, only: Sequence[str] = (), worlds: Sequence[str] = (bench.YEAR,)) -> dict:  # type: ignore[type-arg]
    world = small()
    arms = bench.arms_of([90], [0.3])
    answers = []
    for name in worlds:
        answers += bench.ask(world, name, SEED, arms, Fake(world, kind, only))
    return bench.summary(answers, arms)


def test_a_search_that_changes_nothing_does_no_harm_and_shows_no_gain() -> None:
    found = judged("nothing")
    for arm in (bench.AGE, bench.NEIGHBOURS, bench.BOTH):
        assert found["judged"][arm]["no_harm"]
        assert not found["judged"][arm]["gains"]
        assert found["changed_answers"][arm] == 0
    assert found["verdict"][bench.AGE] == "on, without a gain, say so wherever described"
    assert found["verdict"][bench.NEIGHBOURS] == "taken out"
    assert not found["whole_rule"]  # one world only


def test_a_perfect_search_passes() -> None:
    found = judged("perfect", worlds=(bench.YEAR, bench.THREE))
    for arm in (bench.AGE, bench.NEIGHBOURS, bench.BOTH):
        assert found["judged"][arm]["no_harm"]
        assert [g["holds"] for g in found["judged"][arm]["gain"]] == [True, True]
        assert found["judged"][arm]["room_kept"]
    assert found["verdict"] == {
        bench.AGE: "on, with a gain",
        bench.NEIGHBOURS: "stays if HF08 also passes",
        bench.BOTH: "does no harm: both stay",
    }
    assert found["whole_rule"]


def test_a_search_that_buries_old_texts_does_harm() -> None:
    found = judged("buries old texts", only=(bench.AGE,), worlds=(bench.YEAR, bench.THREE))
    age = found["judged"][bench.AGE]
    assert not age["no_harm"]
    failed = {(g["world"], g["kind"], g["measure"]) for g in age["harm"] if not g["holds"]}
    for world in (bench.YEAR, bench.THREE):
        assert (world, "unchanged", "right") in failed
    assert (bench.YEAR, "changed", "right") in failed
    assert (bench.YEAR, "unchanged", "right_400") in failed
    assert found["verdict"][bench.AGE] == "off, can be switched on"
    assert found["verdict"][bench.BOTH].startswith("not asked")
    assert found["judged"][bench.NEIGHBOURS]["no_harm"]


def test_when_both_stay_and_both_together_harm_only_age_stays() -> None:
    world = small()
    arms = bench.arms_of([90], [0.3])
    good = Fake(world, "perfect")
    bad = Fake(world, "buries old texts")

    def search(arm: bench.Arm, question: str, room: int, now: datetime) -> str:
        return (bad if arm.name == bench.BOTH else good)(arm, question, room, now)

    found = bench.summary(bench.ask(world, bench.YEAR, SEED, arms, search), arms)
    assert found["verdict"][bench.BOTH] == "does harm: only age stays"
    assert found["verdict"][bench.NEIGHBOURS] == "taken out"


def test_a_search_that_does_not_keep_the_room_does_not_pass() -> None:
    found = judged("no room", only=(bench.AGE,))
    assert not found["judged"][bench.AGE]["room_kept"]
    assert found["verdict"][bench.AGE] == "off, can be switched on"


# --- Rooms, First, pairing ------------------------------------------------------------------------


def test_each_question_is_asked_in_both_forms_and_both_rooms_at_the_time_of_the_end() -> None:
    world = small()
    fake = Fake(world, "nothing")
    arms = bench.arms_of([90], [0.3])[:1]
    answers = bench.ask(world, bench.THREE, SEED, arms, fake)
    assert len(answers) == 2 * (10 + 8 + 6)  # with the name of the messages only, no unanswerable
    assert {a.form for a in answers} == {SHORT, SENTENCE}
    assert Counter(room for _, _, room, _ in fake.asked) == {2_000: len(answers), 400: len(answers)}
    assert {now for *_, now in fake.asked} == {month_end(36)}
    one = answers[0]
    assert one.tokens_400 == tokens("talk")
    assert one.tokens != one.tokens_400
    assert (one.right, one.right_400) == (True, False)


def test_first_means_that_the_present_value_stands_before_the_other_ones() -> None:
    values = ["4001", "4002", "4003"]
    assert bench._read("4003 and before that 4001", values, "4003") == (True, True)
    assert bench._read("4001, then 4003", values, "4003") == (True, False)
    assert bench._read("4001 only", values, "4003") == (False, False)
    assert bench._read("nothing", values, "4003") == (False, False)


def answer(arm: str, number: int, right: bool, *, fact: int = 0, seed: int = 1) -> bench.Answer:
    return bench.Answer(
        seed, bench.YEAR, arm, SHORT, number, fact, "changed", right, right, right, right, 1, 1
    )


def test_an_answer_is_compared_with_the_answer_to_the_same_question() -> None:
    old = [
        answer("before", 1, False),
        answer("before", 2, True),
        answer("before", 3, True),
        answer("before", 1, True, seed=2),
    ]
    new = [
        answer("age", 1, True, seed=2),
        answer("age", 3, True),
        answer("age", 2, False),
        answer("age", 1, True),
    ]
    found = bench.compare(old + new, "age", "right", "changed")
    assert (found["right"], found["before"], found["asked"]) == (3, 3, 4)
    assert (found["won"], found["lost"], found["points"]) == (1, 1, 0.0)
    with pytest.raises(ValueError, match="same questions"):
        bench.compare(old + new[1:], "age", "right", "changed")


def test_the_interval_draws_whole_facts() -> None:
    # One fact with all the gain: a draw may leave it out, so the lower end is 0.
    old = [answer("before", n, False, fact=n // 4) for n in range(8)]
    new = [answer("age", n, n < 4, fact=n // 4) for n in range(8)]
    found = bench.compare(old + new, "age", "right", "changed")
    assert (found["points"], found["low"], found["high"]) == (50.0, 0.0, 100.0)


# --- The runs -------------------------------------------------------------------------------------


def test_the_arms_of_a_test_run_and_of_a_choosing_run() -> None:
    assert bench.arms_of([90], [0.3]) == [
        bench.Arm("before", 0, 0.3, False),
        bench.Arm("neighbours", 0, 0.3, True),
        bench.Arm("age", 90, 0.3, False),
        bench.Arm("both", 90, 0.3, True),
    ]
    names = [a.name for a in bench.arms_of([90, 180], [0.3, 0.5])]
    assert len(names) == len(set(names)) == 10
    assert "both 180/0.5" in names


def test_an_arm_is_set_in_the_config_of_the_home_and_the_search_is_told_the_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Home.open(tmp_path)
    seen = []

    def search(self: Records, owner: str, query: str, reach: object, *, limit: int, now: datetime):  # type: ignore[no-untyped-def]
        seen.append((tomllib.loads(home.config_file.read_text("utf-8"))["memory"], limit, now))
        return Found([], 0, [], 0, 0)

    monkeypatch.setattr(Records, "search", search)
    assert bench.knows_now()
    find = bench.real_search(home)
    find(bench.Arm("before", 0, 0.3, False), "q", 2_000, month_end(12))
    find(bench.Arm("both", 90.0, 0.5, True), "q", 400, month_end(36))
    home.db.close()
    assert seen == [
        (
            {"use": "words", "half_life_days": 0, "least": 0.3, "neighbours": False},
            2_000,
            month_end(12),
        ),
        (
            {"use": "words", "half_life_days": 90, "least": 0.5, "neighbours": True},
            400,
            month_end(36),
        ),
    ]


def test_a_home_is_filled_and_asked_with_the_search_of_this_code(tmp_path: Path) -> None:
    world = make(SEED, changed=1, unchanged=1, implied=0, unknown=0)
    said = [
        Message(s.at, "person", f"The {f.attribute} of {f.name} is {s.value}.")
        for f in world.facts
        for s in f.statements
    ]
    tiny = World(said, world.facts, world.questions, world.values)
    home = memory.fill(tmp_path, tiny, month_end(12))
    arms = bench.arms_of([90], [0.3])[:1]
    answers = bench.ask(tiny, bench.YEAR, SEED, arms, bench.real_search(home))
    home.db.close()
    assert [a.right for a in answers] == [True] * 4


@pytest.mark.parametrize(("half_lives", "test_run"), [(["90"], True), (["90", "180"], False)])
def test_the_command_says_holds_or_fails_and_stores_what_it_found(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    half_lives: list[str],
    test_run: bool,
) -> None:
    world = small()

    def run(seed: int, name: str, arms: Sequence[bench.Arm], folder: Path):  # type: ignore[no-untyped-def]
        return bench.ask(world, name, seed, arms, Fake(world, "perfect")), 0.0

    monkeypatch.setattr(bench, "run", run)
    monkeypatch.setattr(bench, "knows_now", lambda: True)
    store = tmp_path / "found.json"
    asked = ["--seeds", str(SEED), "--half-life", *half_lives, "--least", "0.3"]
    assert bench.main([*asked, "--jobs", "1", "--store", str(store)]) == 0
    printed = capsys.readouterr().out
    found = json.loads(store.read_text("utf-8"))
    assert "holds" in printed
    assert found["seeds"] == [SEED]
    assert ("verdict" in found) == ("What the rule says" in printed) == test_run
    assert len(found["tables"]) == (3 if test_run else 5)


def test_the_command_refuses_a_search_that_takes_no_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bench, "knows_now", lambda: False)
    store = str(tmp_path / "found.json")
    with pytest.raises(SystemExit):
        bench.main(["--seeds", "101", "--half-life", "90", "--least", "0.3", "--store", store])
