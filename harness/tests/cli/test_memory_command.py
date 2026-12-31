"""`worker memory`: which one is used, whether one keeps the contract, and changing to it."""

from __future__ import annotations

import io
import tomllib
from pathlib import Path

import pytest
from cli_support import Run

from theworker_harness.connect import person
from theworker_harness.context import records
from theworker_harness.core import memories, notices, tasks
from theworker_harness.core.errors import CoreError
from theworker_harness.home import Home
from theworker_harness.memory import load
from theworker_harness.memory.check import Point

pytest_plugins = ("cli_fixtures",)
TESTS = Path(__file__).parents[1]
EXAMPLE = f"{(TESTS.parent / 'docs' / 'example_memory.py').as_posix()}:Pieces"
BAD = (TESTS / "memory" / "bad_memories.py").as_posix()


@pytest.fixture(autouse=True)
def by_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*person._OF_A_RUN, *person._OF_CLAUDE, *person._OF_OTHERS, person._OF_ANY):
        monkeypatch.delenv(name, raising=False)  # an agent may run this test
    monkeypatch.setattr(person, "in_a_run", lambda: False)
    monkeypatch.setattr(person, "_terminal", lambda: True)


def types(monkeypatch: pytest.MonkeyPatch, *lines: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("".join(f"{one}\n" for one in lines)))


def test_HF23_it_says_which_memory_is_used(cli: Run, home: Home, workspace: Path) -> None:
    tasks.create(home, home.owner, "Feed the heron", workspace)
    code, out = cli("memory")
    assert code == 0
    assert "Memory: words, version 1" in out
    assert "Texts in it: 0. Still to come: 1." in out
    cli("recall", "heron")
    assert "Texts in it: 1. Still to come: 0." in cli("memory")[1]


def test_HF23_a_memory_is_checked_with_one_command(cli: Run, home: Home) -> None:
    code, out = cli("memory", "check", EXAMPLE)
    assert code == 0, out
    assert "FAILED" not in out
    assert out.count("  passed  ") == 11
    code, out = cli("memory", "check", f"{BAD}:CutsFirst")
    assert code != 0
    assert "  FAILED  It asks who may read before it cuts at the limit." in out
    code, out = cli("memory", "check", f"{BAD}:Broken")
    assert code != 0
    assert "could not be loaded. RuntimeError: no model here" in out
    assert not home.config_file.read_text("utf-8").count("[memory]")


def test_HF23_a_person_changes_to_another_memory_and_back(
    cli: Run, home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tasks.create(home, home.owner, "Feed the heron", workspace)
    config = home.config_file.read_text("utf-8") + "# my own words\n"
    home.config_file.write_text(config, "utf-8")
    types(monkeypatch, "no")
    code, out = cli("memory", "use", EXAMPLE)
    assert code != 0
    assert "It runs with your own rights" in out
    types(monkeypatch, "yes", "no")
    assert "Nothing was changed." in cli("memory", "use", EXAMPLE)[1]
    assert home.config_file.read_text("utf-8") == config
    types(monkeypatch, "yes", "yes")
    code, out = cli("memory", "use", EXAMPLE)
    assert code == 0, out
    assert "Who else gets your texts, as it says itself: nobody" in out
    assert home.config_file.read_text("utf-8").startswith(config), "the rest stays as it was"
    assert "Feed the heron" in cli("recall", "herron")[1], "only this one finds it"
    assert "Texts in it: 1." in cli("memory")[1]
    assert "worker memory use words" in notices.recent(home, home.owner)[0].text
    code, out = cli("memory", "use", "words")
    assert code == 0, out
    assert records.used(home.db.read()).use == "words"
    assert "Nothing in the record matches" in cli("recall", "herron")[1]
    assert "Feed the heron" in cli("recall", "heron")[1]
    load.close(home.path, 2)


def test_HF23_who_gets_the_texts_is_said_before_the_yes(
    cli: Run, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(memories, "run", lambda *a: [Point("x", True)] * 11)
    types(monkeypatch, "yes", "no")
    out = cli("memory", "use", f"{BAD}:Sends")[1]
    assert "as it says itself: The texts go to a service of Example, who may keep them." in out


def test_HF24_one_that_does_not_keep_the_contract_is_not_used(
    cli: Run, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    types(monkeypatch, "yes", "yes")
    code, out = cli("memory", "use", f"{BAD}:CutsFirst")
    assert code != 0
    assert "It is not used" in out
    assert records.used(home.db.read()).use == "words"


def test_HF24_only_a_person_at_a_terminal_changes_it(
    cli: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(person, "_terminal", lambda: False)
    for name in (EXAMPLE, "words"):
        code, out = cli("memory", "use", name)
        assert code != 0
        assert "Only you can do this" in out
    monkeypatch.setattr(person, "_terminal", lambda: True)
    monkeypatch.setenv("AI_AGENT", "1")
    assert cli("memory", "use", "words")[0] != 0


def test_HF24_recall_says_which_memory_did_not_answer(cli: Run, home: Home) -> None:
    config = home.config_file.read_text("utf-8")
    home.config_file.write_text(f'{config}[memory]\nuse = "{EXAMPLE}"\n', "utf-8")
    code, out = cli("recall", "heron")
    assert code != 0
    assert "nobody has agreed to it" in out
    assert "worker memory use words" in out
    assert "which is not in use yet" in cli("memory")[1]


def test_HF23_going_back_to_the_words_works_with_a_wrong_setting_and_names_it(
    cli: Run, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    types(monkeypatch, "yes", "yes")
    assert cli("memory", "use", EXAMPLE)[0] == 0
    config = home.config_file.read_text("utf-8")
    home.config_file.write_text(f"{config}foo = 1  # mine\n", "utf-8")
    assert "foo is no setting" in cli("recall", "heron")[1]
    code, out = cli("memory", "use", "words")
    assert code == 0, out
    assert records.used(home.db.read()).use == "words"
    assert "foo is no setting under [memory]. It is a comment now" in out
    assert "\n# foo = 1  # mine\n" in home.config_file.read_text("utf-8")
    assert cli("recall", "heron")[0] == 0
    # A wrong value of a setting is left for the person.
    home.config_file.write_text(f"{config}least = 7\n", "utf-8")
    code, out = cli("memory", "use", "words")
    assert code == 0, out
    assert "A search does not work before that is put right" in out
    assert "least has to be a number from 0 to 1" in out
    home.config_file.write_text(f"{config}\n[limits\n", "utf-8")
    code, out = cli("memory", "use", "words")
    assert code != 0
    assert "could not be read" in out
    assert "Put that line right by hand" in out
    assert "worker memory use words" in out
    home.config_file.write_bytes(b'[memory]\nuse = "\xff"\n')
    assert "Put that line right by hand" in cli("memory", "use", "words")[1]


def test_HF23_the_yes_counts_for_the_options_that_were_checked(
    cli: Run, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = home.config_file.read_text("utf-8")
    home.config_file.write_text(f"{config}\n[memory.options]\nleast = 0.2\n", "utf-8")
    types(monkeypatch, "yes", "yes")
    assert cli("memory", "use", EXAMPLE)[0] == 0
    assert cli("recall", "heron")[0] == 0
    now = home.config_file.read_text("utf-8")
    home.config_file.write_text(now.replace("least = 0.2", "least = 0.4"), "utf-8")
    code, out = cli("recall", "heron")
    assert code != 0
    assert "[memory.options]" in out
    types(monkeypatch, "yes", "yes")
    assert cli("memory", "use", EXAMPLE)[0] == 0
    assert cli("recall", "heron")[0] == 0
    load.close(home.path, 2)


@pytest.mark.parametrize(
    "before",
    [
        "",
        "[limits]\nmemory_gb = 8",
        '# x\r\n[memory]\r\nhalf_life_days = 3\r\nuse = "words"  # mine\r\n[limits]\r\na = 1\r\n',
        "[memory]\nleast = 0.2\n[memory.options]\nuse = 5\n",
        "[memory.options]\nuse = 5\n[limits]\n",
    ],
)
def test_only_one_line_of_the_settings_changes(home: Home, before: str) -> None:
    home.config_file.write_bytes(before.encode())
    was = tomllib.loads(before)
    memories._write(home.config_file, "a.b:C")
    after = home.config_file.read_bytes().decode()
    assert tomllib.loads(after) == was | {"memory": was.get("memory", {}) | {"use": "a.b:C"}}
    kept = [line for line in before.splitlines() if "mine" not in line]
    assert [line for line in kept if line not in after.splitlines()] == []


@pytest.mark.parametrize(
    ("line", "after"),
    [
        ('use = "words"  # mine, "keep"', 'use = "a.b:C"  # mine, "keep"'),
        ("  use='x # y' # mine", '  use="a.b:C" # mine'),
        ('use = "a \\" # b"# mine', 'use = "a.b:C"# mine'),
        ("use = 5 # mine", 'use = "a.b:C" # mine'),
    ],
)
@pytest.mark.parametrize("end", ["\n", "\r\n"])
def test_the_comment_on_the_line_stays(home: Home, line: str, after: str, end: str) -> None:
    text = f"[memory]{end}{line}{end}least = 0.5{end}"
    home.config_file.write_bytes(text.encode())
    memories._write(home.config_file, "a.b:C")
    assert home.config_file.read_bytes().decode() == text.replace(line, after)


def test_settings_that_are_a_link_stay_one(home: Home, tmp_path: Path) -> None:
    real = tmp_path / "real.toml"
    real.write_text('[memory]\nuse = "x"\n', "utf-8")
    home.config_file.unlink(missing_ok=True)
    try:
        home.config_file.symlink_to(real)
    except OSError:
        pytest.skip("this computer allows no links")
    memories._write(home.config_file, "a.b:C")
    assert home.config_file.is_symlink()
    assert "a.b:C" in real.read_text("utf-8")


def test_settings_in_another_form_are_left_and_said(home: Home) -> None:
    before = 'memory = { use = "x" }\n'
    home.config_file.write_text(before, "utf-8")
    with pytest.raises(CoreError, match="by hand"):
        memories._write(home.config_file, "a.b:C")
    assert home.config_file.read_text("utf-8") == before
