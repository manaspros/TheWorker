"""A cheaper model is suggested, and never begun."""

from __future__ import annotations

from pathlib import Path

import pytest
from core_support import PERSON, Clock
from model_support import CONFIG, Cast, give, opus_and_haiku, work

from theworker_harness.core import cheaper, choices, models, notices, suggestions, tasks, tick
from theworker_harness.core.choices import Choice
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home

pytest_plugins = ("core_fixtures",)
CLAUDE = ["claude"]
CHEAP = models.Price(1, 0.1, 5)  # opus costs 100,000 for 1,000 tokens in and 100 out: this is 2%


@pytest.fixture(autouse=True)
def config(home: Home) -> None:
    home.config_file.write_text(CONFIG, "utf-8")


async def proven(
    home: Home, folder: Path, clock: Clock, tasks_: int = cheaper.PRICED_BEFORE, **options: object
) -> None:
    cast = opus_and_haiku()
    for number in range(1, tasks_ + 1):
        give(home, folder, number, **options)
    await work(home, cast)


def look(home: Home, usable: list[str] = CLAUDE) -> list[Choice]:
    suggestions.look(home, home.owner, usable)
    return [c for c in choices.all_(home.db.read(), home.owner) if c.status == "suggested"]


async def test_a_listed_model_of_half_the_price_or_less_is_suggested(
    home: Home, workspace: Path, clock: Clock
) -> None:
    await proven(home, workspace, clock)
    assert look(home) == []  # nothing is known that could be tried
    models.add(home, "claude", "haiku", CHEAP)
    (found,) = look(home)
    assert (found.terms.first.label, found.terms.usual.label) == ("claude/haiku", "claude/opus")
    assert (found.terms.task_class, found.terms.limit.value) == ("code", 300_000)
    assert "about 2%" in found.why
    assert "This is a price and no proof" in found.why
    (told,) = notices.recent(home, home.owner)
    assert (told.about, "claude/haiku" in told.text) == ("model", True)
    # It stays the same one, and is told once.
    assert [c.id for c in look(home)] == [found.id]
    assert len(notices.recent(home, home.owner)) == 1


async def test_HF03_a_suggestion_changes_nothing(home: Home, workspace: Path, clock: Clock) -> None:
    await proven(home, workspace, clock)
    models.add(home, "claude", "haiku", CHEAP)
    assert look(home)
    cast = opus_and_haiku()
    give(home, workspace, 9)
    await work(home, cast)
    assert cast.asked == ["opus"]


@pytest.mark.parametrize(
    "missing",
    ["price", "half", "proven", "money", "part", "engine"],
)
async def test_what_is_not_suggested(
    home: Home, workspace: Path, clock: Clock, missing: str
) -> None:
    options: dict[str, object] = {}
    enough = cheaper.PRICED_BEFORE
    if missing == "part":  # only a person can say whether this is done
        options = {"model": "opus", "engine": "claude"}
    if missing == "money":
        cast = opus_and_haiku()
        cast.parts["opus"].cost = None
        for number in range(1, cheaper.PRICED_BEFORE + 1):
            give(home, workspace, number)
        await work(home, cast)
    else:
        await proven(home, workspace, clock, enough - (missing == "proven"), **options)
    price = {"price": None, "half": models.Price(60, 60, 60)}.get(missing, CHEAP)
    models.add(home, "claude", "haiku", price)
    assert look(home, ["say"] if missing == "engine" else CLAUDE) == []


async def test_work_that_a_person_judges_is_not_suggested(
    home: Home, workspace: Path, clock: Clock
) -> None:
    ids = [give(home, workspace, n, contract=PERSON) for n in range(1, cheaper.PRICED_BEFORE + 1)]
    await work(home, opus_and_haiku())
    for task_id in ids:
        tasks.confirm_done(home, home.owner, task_id, True)
    models.add(home, "claude", "haiku", CHEAP)
    assert look(home) == []


@pytest.mark.parametrize("name", ["opus", "claude-opus-5-6"])
async def test_HF02_the_same_model_under_another_name_is_not_suggested(
    home: Home, workspace: Path, clock: Clock, name: str
) -> None:
    await proven(home, workspace, clock)
    models.add(home, "claude", name, CHEAP)
    assert look(home) == []


async def test_HF02_the_same_model_twice_in_the_config_is_not_suggested(
    home: Home, workspace: Path, clock: Clock
) -> None:
    table = 'api = "openai"\nmodel = "m-1"\nprice = {{ input = {0}, cached = 1, output = 1 }}\n'
    home.config_file.write_text(
        '[engines.native]\nmodel = "opus"\n[models.opus]\n'
        + table.format(50)
        + "[models.second]\n"
        + table.format(1),
        "utf-8",
    )
    cast = opus_and_haiku()
    cast.name = "native"
    cast.parts["opus"].says = "m-1"
    for number in range(1, cheaper.PRICED_BEFORE + 1):
        give(home, workspace, number)
    await work(home, cast)
    assert look(home, ["native"]) == []


async def test_the_models_of_the_config_are_known_without_a_list(
    home: Home, workspace: Path, clock: Clock
) -> None:
    await proven(home, workspace, clock)
    home.config_file.write_text(
        CONFIG + '[engines.native]\nmodel = "small"\n[models.small]\napi = "openai"\n'
        'model = "s-1"\nprice = { input = 2, cached = 2, output = 2 }\n',
        "utf-8",
    )
    (found,) = look(home, ["claude", "native"])
    assert found.terms.first.label == "native/small"
    assert found.terms.first.address == "https://api.openai.com/v1"


async def test_without_a_price_what_it_cost_here_is_used(
    home: Home, workspace: Path, clock: Clock, tmp_path: Path
) -> None:
    await proven(home, workspace, clock)
    models.add(home, "claude", "haiku", None)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    cast = opus_and_haiku()
    for number in range(1, cheaper.PRICED + 1):
        assert look(home) == []
        give(home, elsewhere, number, model="haiku", engine="claude", task_class="other")
        await work(home, cast)
    (found,) = look(home)
    assert "about 10%" in found.why


async def test_a_no_holds_for_these_versions(
    home: Home, workspace: Path, clock: Clock, tmp_path: Path
) -> None:
    await proven(home, workspace, clock)
    models.add(home, "claude", "haiku", CHEAP)
    (found,) = look(home)
    choices.decide(home, home.owner, found.id, False, CLAUDE)
    assert look(home) == []
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    async def answers(version: str) -> None:
        cast: Cast = opus_and_haiku(says=version)
        give(home, elsewhere, 1, model="haiku", engine="claude", task_class="other")
        await work(home, cast)

    await answers("claude-haiku-5-5")  # it says for the first time which one it is
    assert look(home) == []
    second = choices.all_(home.db.read(), home.owner)
    assert [c.status for c in second] == ["no"]


async def test_a_no_does_not_hold_for_a_new_version(
    home: Home, workspace: Path, clock: Clock, tmp_path: Path
) -> None:
    await proven(home, workspace, clock)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    for version, number in (("claude-haiku-5-5", 1), ("claude-haiku-6", 2)):
        give(home, elsewhere, number, model="haiku", engine="claude", task_class="other")
        await work(home, opus_and_haiku(says=version))
        models.add(home, "claude", "haiku", CHEAP)
        (found,) = look(home)
        assert found.first_version == version
        choices.decide(home, home.owner, found.id, False, CLAUDE)


async def test_a_suggestion_that_is_out_of_date_goes_away(
    home: Home, workspace: Path, clock: Clock
) -> None:
    await proven(home, workspace, clock)
    models.add(home, "claude", "haiku", CHEAP)
    (found,) = look(home)
    home.config_file.write_text(CONFIG.replace("opus", "sonnet"), "utf-8")
    with pytest.raises(Refused, match="changed"):
        choices.decide(home, home.owner, found.id, True, CLAUDE)
    assert look(home) == []
    home.config_file.write_text(CONFIG, "utf-8")
    assert look(home)
    models.forget(home, "claude", "haiku")
    assert look(home) == []


async def test_a_yes_to_a_suggestion_begins_it(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: False)
    await proven(home, workspace, clock)
    models.add(home, "claude", "haiku", CHEAP)
    (found,) = look(home)
    choices.decide(home, home.owner, found.id, True, CLAUDE)
    cast = opus_and_haiku()
    give(home, workspace, 9)
    await work(home, cast)
    assert cast.asked == ["haiku"]
    assert look(home) == []  # one at a time, and this one has been tried


async def test_the_clockwork_looks_by_itself_once_an_hour(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    await proven(home, workspace, clock)
    models.add(home, "claude", "haiku", CHEAP)
    clock.move(hours=2)
    looks: list[list[str]] = []
    real = suggestions.look

    def counted(home_: Home, owner: str, usable: list[str]) -> None:
        looks.append(usable)
        real(home_, owner, usable)

    monkeypatch.setattr(suggestions, "look", counted)
    for _ in range(3):
        await tick.tick(home, {"claude": opus_and_haiku()})
    assert looks == [["claude"]]
    assert [c.status for c in choices.all_(home.db.read(), home.owner)] == ["suggested"]


def test_a_run_and_a_server_suggest_nothing(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    suggestions.look(home, home.owner, CLAUDE)
    with pytest.raises(Refused, match="Only a person"):
        models.add(home, "claude", "haiku", CHEAP)
