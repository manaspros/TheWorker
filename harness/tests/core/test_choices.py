"""A cheaper model tries first, after a person's yes, and the usual one goes on."""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from core_support import PERSON, Clock, check_rules, claim_run, due, python
from model_support import CONFIG, Cast, give, opus_and_haiku, work

from theworker_harness.connect import bots
from theworker_harness.core import (
    cheaper,
    choices,
    model_counts,
    models,
    notices,
    pauses,
    tasks,
    tick,
)
from theworker_harness.core.choices import Account, Choice, Limit
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home
from theworker_harness.types import (
    Contract,
    FileCheck,
    Finished,
    HttpCheck,
    Limits,
    PersonCheck,
    ReceiptCheck,
    RunRequest,
)

pytest_plugins = ("core_fixtures",)
CLAUDE = ["claude"]


@pytest.fixture(autouse=True)
def config(home: Home) -> None:
    home.config_file.write_text(CONFIG, "utf-8")


@pytest.fixture
def undrawn(monkeypatch: pytest.MonkeyPatch) -> None:
    """No task goes to the usual model by the draw."""
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: False)


def yes(home: Home, folder: Path, limit: Limit | None = None, name: str = "haiku") -> str:
    limit = limit or Limit("money", 10_000_000)
    seen = choices.terms(home, home.owner, "claude", name, "code", folder, CLAUDE, limit)
    return choices.begin(home, home.owner, seen, CLAUDE)


def now(home: Home, choice_id: str) -> Choice:
    return choices.get(home.db.read(), home.owner, choice_id)


def account(home: Home, choice_id: str) -> Account:
    return choices.account(home.db.read(), home, now(home, choice_id))


async def each(home: Home, cast: Cast, clock: Clock, task_id: str) -> None:
    """Until the task has ended."""
    for _ in range(6):
        await work(home, cast)
        if not tasks.get(home, "local", task_id).open:
            return
        clock.now = max(clock.now, due(home, task_id))
    raise AssertionError("it did not end")


# --- The order ------------------------------------------------------------------------------------


@pytest.mark.usefixtures("undrawn")
async def test_the_usual_model_goes_on_when_the_checks_fail(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku(does=lambda n: n == 1)
    choice = yes(home, workspace)
    for number in (1, 2):
        await each(home, cast, clock, give(home, workspace, number))
    assert cast.asked == ["haiku", "haiku", "opus"]
    # What did it is told by its own name, and the rescue is no first try of the usual model.
    lines = {x.label: x for x in model_counts.lines(home, home.owner)}
    haiku, opus = lines["claude/claude-haiku-5-5"], lines["claude/claude-opus-5-6"]
    assert (haiku.proven, haiku.tried) == (1, 2)
    assert (opus.tried, opus.after_proven, opus.after_tried) == (0, 1, 1)
    found = account(home, choice)
    assert (found.tally.proven, found.tried, found.rescues) == (1, 2, 1)
    assert found.rescue_cost == 100_000
    check_rules(home)


@pytest.mark.usefixtures("undrawn")
async def test_after_one_failure_the_task_stays_with_the_usual_model(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku(does=lambda n: False)
    cast.parts["opus"].does = lambda n: cast.asked.count("opus") > 1
    choice = yes(home, workspace)
    task_id = give(home, workspace, 1)
    await work(home, cast)
    choices.stop(home, home.owner, choice)  # also when the person stops the trial meanwhile
    await each(home, cast, clock, task_id)
    assert cast.asked == ["haiku", "opus", "opus"]


def test_one_task_in_five_starts_with_the_usual_model_and_the_id_decides() -> None:
    ids = [f"task_{n}" for n in range(5_000)]
    found = [choices.drawn(i, cheaper.DRAWN_EVERY) for i in ids]
    assert found == [choices.drawn(i, cheaper.DRAWN_EVERY) for i in ids]
    assert 900 < sum(found) < 1_100


async def test_a_drawn_task_is_kept_with_the_choice(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: True)
    choice = yes(home, workspace)
    cast = opus_and_haiku()
    await each(home, cast, clock, give(home, workspace, 1))
    assert cast.asked == ["opus"]
    row = home.db.read().execute("SELECT pick, choice_id FROM run_models").fetchone()
    assert tuple(row) == ("drawn", choice)
    assert account(home, choice).drawn == 1


@pytest.mark.usefixtures("undrawn")
async def test_a_cheaper_model_whose_provider_is_down_is_left_out(
    home: Home, workspace: Path, clock: Clock
) -> None:
    def down(request: RunRequest) -> Finished | None:
        if request.model != "haiku":
            return None
        return Finished("error", "", cost_microusd=0, error="overloaded", stopped="down")

    cast = opus_and_haiku()
    cast.finish = down
    choice = yes(home, workspace)
    await each(home, cast, clock, give(home, workspace, 1))
    assert cast.asked == ["haiku", "opus"]
    assert [p.name for p in pauses.current(home)] == ["claude/haiku"]
    await each(home, cast, clock, give(home, workspace, 2))
    assert cast.asked[2:] == ["opus"]
    found = account(home, choice)
    assert (found.tried, found.lost) == (0, 0)


# --- HF01: where it takes no part -----------------------------------------------------------------

KEY = "11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo="


@pytest.mark.parametrize(
    "planted",
    [
        {"access": "full"},
        {"contract": Contract(checks=[HttpCheck(url="https://example.com/")])},
        {"contract": Contract(checks=[ReceiptCheck(path="r.json", public_key=KEY)])},
        {"contract": PERSON},
        {"contract": Contract(checks=[FileCheck(path="1.txt"), PersonCheck()])},
        {"model": "opus"},
        {"engine": "claude"},
        {"limits": Limits(max_attempts=1)},
        {"task_class": "letters"},
        {"bot": True},
        {"elsewhere": True},
    ],
    ids=lambda p: next(iter(p)),
)
@pytest.mark.usefixtures("undrawn")
async def test_HF01_it_takes_no_part_in_other_work(
    home: Home, workspace: Path, planted: dict[str, object], tmp_path: Path
) -> None:
    yes(home, workspace)
    folder = workspace
    if planted.pop("bot", False):
        planted["bot_id"] = bots.create(home, home.owner, "Helper")
    if planted.pop("elsewhere", False):
        folder = tmp_path / "elsewhere"
        folder.mkdir()
    task_id = give(home, folder, 1, **planted)
    with home.db.tx() as tx:
        made = choices.pick(tx, home, tasks.get(home, "local", task_id), CLAUDE, lambda e, m: True)
    assert made is None


@pytest.mark.usefixtures("undrawn")
async def test_HF01_command_and_file_checks_are_enough(home: Home, workspace: Path) -> None:
    yes(home, workspace)
    both = Contract(checks=[python("pass"), FileCheck(path="1.txt")])
    cast = opus_and_haiku()
    give(home, workspace, 1, contract=both)
    await work(home, cast)
    assert cast.asked == ["haiku"]


@pytest.mark.parametrize(
    ("engine", "config", "says"),
    [
        ("mytool/x", '[engines.mytool]\nargv = ["mytool"]\n', "is a command"),
        (
            "native/small",
            '[engines.native]\ncommands = true\n[models.small]\napi = "openai"\nmodel = "s-1"\n',
            "may run any command",
        ),
        ("native/none", "", "There is no model"),
        ("claude/opus", "", "is what does this work now"),
        ("codex/x", "", "cannot run here"),
    ],
)
def test_HF01_engines_that_are_not_held_to_the_folder_are_refused(
    home: Home, workspace: Path, engine: str, config: str, says: str
) -> None:
    home.config_file.write_text(CONFIG + config, "utf-8")
    name, _, model = engine.partition("/")
    usable = ["claude", "mytool", "native"]
    with pytest.raises(Refused, match=says):
        choices.terms(home, "local", name, model, "code", workspace, usable, Limit("tries", 3))


@pytest.mark.usefixtures("undrawn")
async def test_HF01_nothing_of_the_persons_folder_is_reset(
    home: Home, workspace: Path, clock: Clock
) -> None:
    (workspace / "mine.txt").write_text("before", "utf-8")

    def leaves_things(request: RunRequest) -> None:
        if request.model == "haiku":
            (request.cwd / "mine.txt").write_text("by haiku", "utf-8")
            (request.cwd / "new.txt").write_text("by haiku", "utf-8")

    cast = opus_and_haiku(does=lambda n: False)
    cast.finish = leaves_things
    yes(home, workspace)
    await each(home, cast, clock, give(home, workspace, 1))
    assert cast.asked == ["haiku", "opus"]
    assert (workspace / "mine.txt").read_text("utf-8") == "by haiku"
    assert (workspace / "new.txt").exists()


# --- HF03: the yes --------------------------------------------------------------------------------


async def test_HF03_nothing_changes_without_a_yes(home: Home, workspace: Path) -> None:
    cast = opus_and_haiku()
    choices.terms(home, "local", "claude", "haiku", "code", workspace, CLAUDE, Limit("tries", 3))
    give(home, workspace, 1)
    await work(home, cast)
    assert cast.asked == ["opus"]


def test_HF03_the_yes_names_everything_it_covers(home: Home, workspace: Path) -> None:
    found = choices.terms(
        home, "local", "claude", "haiku", "code", workspace, CLAUDE, Limit("money", 500_000)
    )
    said = " ".join(choices.in_words(found))
    for part in ("claude/haiku", "claude/opus", "your Claude Code sign-in", "'code'", "$0.50"):
        assert part in said
    assert str(workspace.resolve()) in said
    assert "read this whole folder" in said


def test_HF03_a_run_or_a_job_cannot_say_yes(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    running = yes(home, workspace)
    monkeypatch.setenv("WORKER_RUN_ID", "run_1")
    with pytest.raises(Refused, match="Only a person"):
        yes(home, workspace)
    with pytest.raises(Refused, match="Only a person"):
        choices.stop(home, home.owner, running)
    with pytest.raises(Refused, match="Only a person"):
        choices.decide(home, home.owner, running, True, CLAUDE)


NATIVE = (
    '[engines.native]\nmodel = "big"\n'
    '[models.big]\napi = "openai"\nmodel = "big-1"\nbase_url = "https://a.example/v1"\n'
    '[models.small]\napi = "openai"\nmodel = "small-1"\nbase_url = "https://a.example/v1"\n'
    "price = { input = 1, cached = 1, output = 1 }\n"
)


@pytest.mark.parametrize(
    ("was", "is_", "says"),
    [
        ("small-1", "small-2", "behind native/small changed"),
        (
            'small-1"\nbase_url = "https://a.example/v1"',
            'small-1"\nbase_url = "https://b.example/v1"',
            "behind native/small changed",
        ),
        ('model = "big"', 'model = "small"', "would use another model"),
        ("[engines.native]\n", "[engines.native]\ncommands = true\n", "may run commands"),
    ],
)
@pytest.mark.usefixtures("undrawn")
async def test_HF03_any_change_in_the_config_asks_again(
    home: Home, workspace: Path, was: str, is_: str, says: str
) -> None:
    home.config_file.write_text(NATIVE, "utf-8")
    seen = choices.terms(
        home, "local", "native", "small", "code", workspace, ["native"], Limit("tries", 5)
    )
    choice = choices.begin(home, home.owner, seen, ["native"])
    assert was in NATIVE
    home.config_file.write_text(NATIVE.replace(was, is_, 1), "utf-8")
    with pytest.raises(Refused, match=r"changed since|takes no part|does this work now"):
        choices._check_same(home, "local", seen, ["native"])
    cast = opus_and_haiku()
    cast.name, cast.default = "native", "opus"
    give(home, workspace, 1)
    await work(home, cast)
    assert cast.asked == ["opus"]
    found = now(home, choice)
    assert found.status == "stopped"
    assert says in found.why
    assert says in notices.recent(home, "local")[0].text


SECRET = "sk-not-for-the-page"


@pytest.mark.parametrize(
    ("options", "variables", "says"),
    [
        (
            'pass_env = ["CLAUDE_CODE_USE_BEDROCK", "ANTHROPIC_BEDROCK_BASE_URL"]',
            {
                "CLAUDE_CODE_USE_BEDROCK": "1",
                "ANTHROPIC_BEDROCK_BASE_URL": f"https://me:{SECRET}@b.example/x?key={SECRET}",
            },
            ["Amazon Bedrock", "https://b.example/x"],
        ),
        (
            'pass_env = ["CLAUDE_CODE_USE_VERTEX", "ANTHROPIC_VERTEX_PROJECT_ID"]',
            {"CLAUDE_CODE_USE_VERTEX": "1", "ANTHROPIC_VERTEX_PROJECT_ID": "p-1"},
            ["Google Vertex AI", "ANTHROPIC_VERTEX_PROJECT_ID=p-1"],
        ),
        (  # a pattern lets it through as well
            'pass_env = ["ANTHROPIC_*"]',
            {"ANTHROPIC_BASE_URL": "https://a.example"},
            ["https://a.example"],
        ),
        (
            'pass_env = ["ANTHROPIC_API_KEY"]',
            {"ANTHROPIC_API_KEY": SECRET},
            ["ANTHROPIC_API_KEY"],
        ),
        ('command = ["other-wrapper", "--x"]', {}, ["`other-wrapper --x`", "decides where"]),
        ("", {"CLAUDE_CONFIG_DIR": "/another/sign-in"}, ["CLAUDE_CONFIG_DIR=/another/sign-in"]),
    ],
)
@pytest.mark.usefixtures("undrawn")
async def test_HF03_another_way_to_the_model_asks_again(
    home: Home,
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    options: str,
    variables: dict[str, str],
    says: list[str],
) -> None:
    for name in ("CLAUDE_CONFIG_DIR", *variables):
        monkeypatch.delenv(name, raising=False)
    choice = yes(home, workspace)
    assert (
        "answers through your Claude Code sign-in." in choices.in_words(now(home, choice).terms)[1]
    )
    home.config_file.write_text(f"{CONFIG}{options}\n", "utf-8")
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    cast = opus_and_haiku()
    give(home, workspace, 1)
    await work(home, cast)
    assert cast.asked == ["opus"]
    assert "The model or the address behind claude/haiku changed" in now(home, choice).why
    # The next yes names it, and shows no secret.
    seen = choices.terms(
        home, "local", "claude", "haiku", "code", workspace, CLAUDE, Limit("tries", 1)
    )
    said = choices.in_words(seen)[1]
    assert all(part in said for part in says)
    assert SECRET not in f"{said} {seen}"
    choices.begin(home, "local", seen, CLAUDE)
    give(home, workspace, 2)
    await work(home, cast)
    assert cast.asked == ["opus", "haiku"]


def with_secret(host: str) -> str:
    return f"https://me:{SECRET}@{host}/x"


@pytest.mark.parametrize(
    ("name", "was", "is_", "says"),
    [
        ("HTTPS_PROXY", with_secret("a.example"), with_secret("b.example"), "https://b.example/x"),
        ("HTTPS_PROXY", f"me:{SECRET}@a.example:80", f"me:{SECRET}@b.example:80", "b.example:80"),
        ("https_proxy", "http://a.example", "http://b.example", "http://b.example"),
        ("ALL_PROXY", "socks5://a.example", "socks5://b.example", "socks5://b.example"),
        ("NO_PROXY", "a.example", "b.example", "b.example"),
        ("AWS_ENDPOINT_URL_BEDROCK_RUNTIME", "https://a.example", "https://b.example", "b.example"),
        ("VERTEX_REGION_CLAUDE_HAIKU_5_5", "us-east5", "europe-west1", "europe-west1"),
        ("GOOGLE_CLOUD_PROJECT", "p-1", "p-2", "GOOGLE_CLOUD_PROJECT=p-2"),
        # Only the hidden part is another: that is noticed as well, and still not shown.
        (
            "ALL_PROXY",
            with_secret("a.example"),
            "https://me:other@a.example/x",
            "https://a.example/x",
        ),
        ("X_CUSTOM_HEADERS", f"to: a {SECRET}", f"to: b {SECRET}", "X_CUSTOM_HEADERS"),
    ],
)
def test_HF03_every_variable_that_decides_where_the_words_go_is_seen(
    home: Home,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    was: str,
    is_: str,
    says: str,
) -> None:
    proxy = name.lower().endswith("_proxy")  # always passed on, so no config names it
    for engine in ("claude", "codex", *(["native"] if proxy else [])):
        passed = "" if proxy else f'pass_env = ["{name}"]\n'
        home.config_file.write_text(f'[engines.{engine}]\nmodel = "m"\n{passed}', "utf-8")
        for other in (name, "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "NO_PROXY"):
            monkeypatch.delenv(other, raising=False)
        before = models.known(home, engine)
        found = []
        for value in (was, is_):
            monkeypatch.setenv(name, value)
            found.append(models.known(home, engine))
            assert found[-1] == models.known(home, engine)
        assert len({before, *found}) == 3
        assert says in models.where(found[1])
        assert SECRET not in f"{found} {models.where(found[0])}"


def test_HF03_keys_that_a_cloud_renews_by_itself_do_not_ask_again(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    home.config_file.write_text(f'{CONFIG}pass_env = ["AWS_*"]\n', "utf-8")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "one")
    before = models.known(home, "claude")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "two")
    assert models.known(home, "claude") == before
    assert "AWS_SESSION_TOKEN" in models.where(before)


@pytest.mark.usefixtures("undrawn")
async def test_HF03_a_new_version_under_the_same_name_asks_again(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku()
    choice = yes(home, workspace)
    await each(home, cast, clock, give(home, workspace, 1))
    assert now(home, choice).first_version == "claude-haiku-5-5"
    cast.parts["haiku"].says = "claude-haiku-6"
    await each(home, cast, clock, give(home, workspace, 2))
    # It was another model, so its pass is not counted for the one that the yes named.
    assert account(home, choice).tally.proven == 1
    await each(home, cast, clock, give(home, workspace, 3))
    assert cast.asked == ["haiku", "haiku", "opus"]
    assert "another version now: claude-haiku-6" in now(home, choice).why


@pytest.mark.usefixtures("undrawn")
async def test_HF03_a_run_answered_by_another_model_is_not_counted(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku(says="claude-sonnet-5-6")
    choice = yes(home, workspace)
    await each(home, cast, clock, give(home, workspace, 1))
    found = account(home, choice)
    assert (found.tried, found.tally.proven) == (0, 0)
    assert found.lost == 10_000  # but it was paid


def test_HF03_the_record_of_a_yes_cannot_be_rewritten(home: Home, workspace: Path) -> None:
    choice = yes(home, workspace)
    for change in ("folder = 'C:/'", "limit_value = 9", "first = '{}'", "status = 'suggested'"):
        with pytest.raises(sqlite3.IntegrityError, match="R3"), home.db.tx() as tx:
            tx.execute(f"UPDATE model_choices SET {change} WHERE id = ?", (choice,))
    choices.stop(home, home.owner, choice)
    with pytest.raises(sqlite3.IntegrityError, match="R3"), home.db.tx() as tx:
        tx.execute("UPDATE model_choices SET status = 'yes' WHERE id = ?", (choice,))


def test_one_trial_at_a_time_for_the_same_work(home: Home, workspace: Path) -> None:
    yes(home, workspace)
    with pytest.raises(Refused, match="already tries first"):
        yes(home, workspace, name="sonnet")


async def test_a_config_that_is_being_written_changes_nothing(home: Home, workspace: Path) -> None:
    choice = yes(home, workspace)
    home.config_file.write_text(CONFIG + "[broken", "utf-8")
    give(home, workspace, 1)
    await work(home, opus_and_haiku())
    assert now(home, choice).status == "yes"


# --- HF04: the limit on the loss ------------------------------------------------------------------


@pytest.mark.usefixtures("undrawn")
async def test_HF04_it_stops_by_itself_and_says_so(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku(does=lambda n: False)
    choice = yes(home, workspace, Limit("money", 25_000))
    for number in range(1, 6):
        await each(home, cast, clock, give(home, workspace, number))
    assert cast.asked.count("haiku") == 3  # 30,000 lost: the limit and part of one run
    found = now(home, choice)
    assert (found.status, found.why) == ("stopped", "It has lost the $0.03 that you allowed.")
    (told,) = notices.recent(home, "local")
    assert told.about == "model"
    assert "claude/opus does this work again" in told.text


def test_HF04_before_the_first_try_the_account_claims_nothing(home: Home, workspace: Path) -> None:
    choice = yes(home, workspace)
    said = choices.how_it_goes(now(home, choice), account(home, choice))
    assert said[0] == "No first try of claude/haiku has been judged yet."
    assert said[1].startswith("Nothing lost so far, of the $10.00 that you allowed.")
    assert "-0" not in " ".join(said)


async def test_HF04_a_proven_try_earns_what_the_drawn_tasks_cost(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: True)
    cast = opus_and_haiku(does=lambda n: n % 2 == 0)
    choice = yes(home, workspace)
    for number in range(1, cheaper.PRICED + 1):
        await each(home, cast, clock, give(home, workspace, number))
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: False)
    for number in (6, 7):
        await each(home, cast, clock, give(home, workspace, number))
    assert account(home, choice).lost == 2 * 10_000 - 100_000


async def test_HF04_without_a_limit_it_may_lose_what_a_few_tasks_cost(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku()
    for number in range(1, cheaper.PRICED_BEFORE + 1):
        with pytest.raises(Refused, match="Say how much"):
            choices.terms(home, "local", "claude", "haiku", "code", workspace, CLAUDE)
        await each(home, cast, clock, give(home, workspace, number))
    seen = choices.terms(home, "local", "claude", "haiku", "code", workspace, CLAUDE)
    assert seen.limit == Limit("money", cheaper.TASKS_AT_RISK * 100_000)


@pytest.mark.usefixtures("undrawn")
@pytest.mark.parametrize("kind", ["named", "of a bot", "judged by a person", "one attempt"])
async def test_HF04_only_tasks_that_could_take_part_say_what_the_usual_model_costs(
    home: Home, workspace: Path, clock: Clock, kind: str
) -> None:
    """Other tasks may be ten times as large. Then each proven try would seem to save ten times too
    much, and the limit would never be reached."""
    cast = opus_and_haiku(does=lambda n: n % 2 == 0, cost=90_000)
    cast.parts["opus"].cost = 1_000_000
    for number in range(1, 6):
        others: dict[str, dict[str, object]] = {
            "named": {"engine": "claude", "model": "opus"},
            "of a bot": {"bot_id": bots.create(home, "local", f"Helper {number}")},
            "judged by a person": {
                "contract": Contract(checks=[FileCheck(path=f"{number}.txt"), PersonCheck()])
            },
            "one attempt": {"limits": Limits(max_attempts=1)},
        }
        task_id = give(home, workspace, number, **others[kind])
        await work(home, cast)
        if kind == "judged by a person":
            tasks.confirm_done(home, "local", task_id, True)
            await work(home, cast)
        assert tasks.get(home, "local", task_id).status == "done"
    with pytest.raises(Refused, match="Say how much"):
        choices.terms(home, "local", "claude", "haiku", "code", workspace, CLAUDE)
    cast.parts["opus"].cost = 100_000
    choice = yes(home, workspace, Limit("money", 500_000))
    for number in range(11, 51):
        if now(home, choice).status != "yes":
            break
        await each(home, cast, clock, give(home, workspace, number))
    assert now(home, choice).status == "stopped"
    assert account(home, choice).lost <= 500_000 + 90_000  # by at most one run


@pytest.mark.usefixtures("undrawn")
async def test_HF04_larger_tasks_from_before_do_not_hide_a_loss(
    home: Home, workspace: Path, clock: Clock
) -> None:
    """Nobody named their model, but the work was ten times as large then."""
    cast = opus_and_haiku(does=lambda n: n % 2 == 0, cost=90_000)
    cast.parts["opus"].cost = 1_000_000
    for number in range(1, 9):
        await each(home, cast, clock, give(home, workspace, number))
    choice = yes(home, workspace, Limit("money", 500_000))
    cast.parts["opus"].cost = 100_000
    begun = 0
    while now(home, choice).status == "yes" and begun < 40:
        begun += 1
        await each(home, cast, clock, give(home, workspace, 10 + begun))
    (paid,) = (
        home.db.read()
        .execute(
            "SELECT sum(r.cost_microusd) FROM runs r JOIN run_models m ON m.run_id = r.id"
            " WHERE m.choice_id = ?",
            (choice,),
        )
        .fetchone()
    )
    assert paid - begun * 100_000 <= 500_000 + 90_000  # by at most one run


async def test_HF02_the_usual_model_gets_every_second_task_until_its_cost_is_known(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[int] = []

    def drawn(task_id: str, every: int) -> bool:
        asked.append(every)
        return True

    monkeypatch.setattr(choices, "drawn", drawn)
    choice = yes(home, workspace)
    said = " ".join(choices.in_words(now(home, choice).terms))
    assert "every second task" in said
    assert "every second task" in " ".join(
        choices.how_it_goes(now(home, choice), account(home, choice))
    )
    cast = opus_and_haiku()
    for number in range(1, cheaper.PRICED + 2):
        await each(home, cast, clock, give(home, workspace, number))
    assert asked == [cheaper.DRAWN_AT_FIRST] * cheaper.PRICED + [cheaper.DRAWN_EVERY]
    assert "every second task" not in " ".join(
        choices.how_it_goes(now(home, choice), account(home, choice))
    )


async def test_HF02_a_usual_model_that_never_tells_its_cost_is_not_waited_for(
    home: Home, workspace: Path
) -> None:
    home.config_file.write_text("", "utf-8")
    with home.db.tx() as tx:
        tx.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('default_engine','codex')")
    seen = choices.terms(
        home,
        "local",
        "claude",
        "haiku",
        "code",
        workspace,
        ["claude", "codex"],
        Limit("money", 500_000),
    )
    assert seen.usual.label == "codex"
    choice = choices.begin(home, "local", seen, ["claude", "codex"])
    assert "every second task" not in " ".join(choices.in_words(seen))
    said = " ".join(choices.how_it_goes(now(home, choice), account(home, choice)))
    assert "codex does not say what it costs, so all that failed tries cost counts as lost." in said
    assert "Whether it saves money cannot be said" in said


@pytest.mark.usefixtures("undrawn")
async def test_HF04_a_run_whose_process_was_killed_counts(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku()
    choice = yes(home, workspace, Limit("money", 300_000))
    task_id = give(home, workspace, 1)
    kills = 0
    while now(home, choice).status == "yes":
        claim = await claim_run(home, cast, "w")
        assert claim is not None
        assert claim.picked is not None
        if claim.picked.pick != "first":
            break
        assert kills < 3, "the limit was passed by more than one run"
        kills += 1
        clock.move(seconds=tick.LEASE_S + 1)
        tick.recover(home)
        clock.now = max(clock.now, due(home, task_id))
        # Nobody knows what it used, so it counts as a whole task's worth.
        assert account(home, choice).lost == kills * 100_000
    assert kills == 3
    assert now(home, choice).status == "stopped"
    check_rules(home)


@pytest.mark.usefixtures("undrawn")
def test_HF04_one_cheaper_try_runs_at_a_time(home: Home, workspace: Path) -> None:
    yes(home, workspace)
    cast = opus_and_haiku()
    for number in (1, 2):
        give(home, workspace, number, access="read_only")
    picked = []
    for _ in range(2):
        claim = tick.claim_next(home, {"claude": cast.probe()}, "w", set())
        assert claim is not None
        assert claim.picked is not None
        picked.append(claim.picked.pick)
    assert picked == ["first", "usual"]


@pytest.mark.usefixtures("undrawn")
def test_HF04_two_workers_at_once_start_one_cheaper_try(home: Home, workspace: Path) -> None:
    """Each has its own connection to the data, as two processes have."""
    seen = choices.terms(
        home, "local", "claude", "haiku", "code", workspace, CLAUDE, Limit("money", 1_000_000)
    )
    for number in range(8):
        give(home, workspace, number, access="read_only")
    ready, able = threading.Barrier(4), {"claude": opus_and_haiku().probe()}

    def worker(name: str) -> tuple[bool, list[str]]:
        own = Home.open(home.path)
        try:
            ready.wait(timeout=30)
            try:
                choices.begin(own, "local", seen, CLAUDE)
                began = True
            except Refused:
                began = False
            ready.wait(timeout=30)
            claims = [tick.claim_next(own, able, name, set()) for _ in range(2)]
            return began, [c.picked.pick for c in claims if c is not None and c.picked is not None]
        finally:
            own.db.close()

    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(worker, "abcd"))
    assert sum(began for began, _ in found) == 1
    picks = [pick for _, picked in found for pick in picked]
    assert sorted(picks) == ["first"] + ["usual"] * 7


@pytest.mark.usefixtures("undrawn")
async def test_HF04_a_model_of_unknown_cost_gets_a_limit_in_tokens_or_tries(
    home: Home, workspace: Path, clock: Clock
) -> None:
    usable = ["claude", "codex"]
    with pytest.raises(Refused, match="tokens or tries"):
        choices.terms(home, "local", "codex", "mini", "code", workspace, usable, Limit("money", 5))
    with pytest.raises(Refused, match="Say how much"):
        choices.terms(home, "local", "codex", "mini", "code", workspace, usable)
    for unit, value, tries in (("tokens", 1500, 2), ("tries", 1, 1)):
        folder = workspace / unit
        folder.mkdir()
        cast = opus_and_haiku(does=lambda n: False, cost=None)
        limit = Limit(unit, value)  # type: ignore[arg-type]
        choice = yes(home, folder, limit)
        for number in range(1, 5):
            await each(home, cast, clock, give(home, folder, number))
        assert cast.asked.count("haiku") == tries
        assert now(home, choice).status == "stopped"


@pytest.mark.usefixtures("undrawn")
async def test_HF04_a_cost_that_stays_unknown_ends_a_limit_in_money(
    home: Home, workspace: Path, clock: Clock
) -> None:
    cast = opus_and_haiku(cost=None)
    choice = yes(home, workspace)
    for number in (1, 2):
        await each(home, cast, clock, give(home, workspace, number))
    assert cast.asked == ["haiku", "opus"]
    assert "did not say what it used" in now(home, choice).why


@pytest.mark.usefixtures("undrawn")
async def test_a_task_with_a_limit_in_money_gets_no_model_of_unknown_cost(
    home: Home, workspace: Path
) -> None:
    home.config_file.write_text(NATIVE.replace("price = ", "extra = "), "utf-8")
    seen = choices.terms(
        home, "local", "native", "small", "code", workspace, ["native"], Limit("tries", 5)
    )
    choices.begin(home, "local", seen, ["native"])
    task_id = give(home, workspace, 1, limits=Limits(max_microusd=1_000_000))
    with home.db.tx() as tx:
        task = tasks.get(home, "local", task_id)
        assert choices.pick(tx, home, task, ["native"], lambda e, m: True) is None


# --- The verdict ----------------------------------------------------------------------------------


async def test_one_unknown_cost_is_said_and_not_taken_for_too_few_tasks(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cheaper, "ENOUGH", 4)
    monkeypatch.setattr(cheaper, "PRICED", 2)
    drawn: set[str] = set()
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: task_id in drawn)
    cast = opus_and_haiku()
    choice = yes(home, workspace)
    for number in range(1, 9):
        clock.move(seconds=1)
        task_id = give(home, workspace, number)
        if number in (1, 2, 7, 8):
            drawn.add(task_id)
        if number == 3:  # its process is killed, and the task goes on after that
            claim = await claim_run(home, cast, "w")
            assert claim is not None
            clock.move(seconds=tick.LEASE_S + 1)
            tick.recover(home)
            clock.now = max(clock.now, due(home, task_id))
        await each(home, cast, clock, task_id)
    found = account(home, choice)
    assert found.verdict is None
    said = " ".join(choices.how_it_goes(now(home, choice), found))
    assert "not enough yet" not in said
    assert (
        "Whether it saves cannot be said: what 1 of the tasks cost is not known, so no average is"
        " known." in said
    )


async def test_the_verdict_counts_what_each_task_took_in_all(
    home: Home, workspace: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the tasks of the start, where the draw is more frequent: if those were larger, more
    of the large ones would be among the drawn."""
    monkeypatch.setattr(cheaper, "ENOUGH", 4)
    monkeypatch.setattr(cheaper, "PRICED", 2)
    drawn: set[str] = set()
    monkeypatch.setattr(choices, "drawn", lambda task_id, every: task_id in drawn)
    cast = opus_and_haiku(does=lambda n: n != 5, cost=30_000)
    cast.parts["opus"].cost = 300_000
    choice = yes(home, workspace)
    for number in range(1, 11):
        assert account(home, choice).verdict is None
        clock.move(seconds=1)
        if number == 5:  # the cost of two drawn tasks is known, so the start is over
            assert account(home, choice).tally.usual == 300_000
            cast.parts["haiku"].cost, cast.parts["opus"].cost = 10_000, 100_000
        task_id = give(home, workspace, number)
        if number in (2, 4, 6, 10):
            drawn.add(task_id)
        await each(home, cast, clock, task_id)
        if number == 6:
            said = " ".join(choices.how_it_goes(now(home, choice), account(home, choice)))
            assert "4 first tries of claude/haiku (1 so far)" in said
            assert "2 of claude/opus that were drawn (1 so far), after the tasks of the" in said
    found = account(home, choice).verdict
    assert found is not None
    assert found.tasks == 4
    # Three at 10,000 and one at 10,000 + 100,000, against 100,000 each.
    assert found.share == pytest.approx(1 - 140_000 / 400_000)
