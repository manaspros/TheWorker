"""`worker do --draft` with scripted engines: the card, the yes, and what runs when."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from cli_support import PYTHON, Run

from theworker_harness.core import caps, goals, usage
from theworker_harness.core.errors import Refused
from theworker_harness.home import Home

# Drafts what `card.json` beside it says. Any other run is the work: it makes result.txt.
_ENGINE = """
import pathlib, sys
here = pathlib.Path(sys.argv[1])
asked = sys.stdin.read()
drafting = "You draft the checks" in asked
with (here / "calls.txt").open("a") as log:
    log.write("draft\\n" if drafting else "work\\n")
if drafting:
    (here / "asked.txt").write_text(asked, "utf-8")
    if (here / "meddle").exists():
        pathlib.Path("made-while-drafting.txt").write_text("x")
    sys.stdout.write((here / "card.json").read_text("utf-8"))
else:
    pathlib.Path("result.txt").write_text("done")
    print("All done.")
"""
pytest_plugins = ("cli_fixtures",)
_MARK = "open('ran.txt', 'a').write('x')"


def command(*argv: str) -> dict[str, Any]:
    return {"kind": "command", "argv": list(argv)}


def file(path: str, contains: str | None = None) -> dict[str, Any]:
    return {"kind": "file", "path": path} | ({"contains": contains} if contains else {})


def card(**parts: Any) -> dict[str, Any]:
    whole = {"work": [file("result.txt", "done")], "keep": [], "protect": [], "eyes": []}
    return whole | parts


class Drafter:
    def __init__(self, run: Run, folder: Path, workspace: Path) -> None:
        self.run, self.folder, self.workspace = run, folder, workspace
        self.asked: list[str] = []

    def answers(self, what: dict[str, Any] | str) -> None:
        text = what if isinstance(what, str) else json.dumps(what)
        (self.folder / "card.json").write_text(text, "utf-8")

    def calls(self) -> list[str]:
        log = self.folder / "calls.txt"
        return log.read_text().split() if log.exists() else []

    def do(self, *more: str) -> tuple[int, str]:
        return self.run("do", "write the result", "--draft", "--write", *more)

    def no_task(self) -> bool:
        code, out = self.run("tasks", "--json")
        return code == 0 and json.loads(out) == []


@pytest.fixture
def drafter(cli: Run, home: Home, workspace: Path, tmp_path: Path) -> Drafter:
    folder = tmp_path / "engine"
    folder.mkdir()
    script = folder / "engine.py"
    script.write_text(_ENGINE, "utf-8")
    config = home.config_file.read_text("utf-8")
    argv = json.dumps([PYTHON, str(script), str(folder)])
    kept = config[: config.index("[engines.say]")]
    home.config_file.write_text(f"{kept}[engines.say]\nargv = {argv}\n", "utf-8")
    (workspace / "mark.py").write_text(f"{_MARK}\n", "utf-8")
    (workspace / "ok.py").write_text("raise SystemExit(0)\n", "utf-8")
    (workspace / "no.py").write_text("raise SystemExit(1)\n", "utf-8")
    one = Drafter(cli, folder, workspace)
    one.answers(card())
    return one


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch, drafter: Drafter) -> Callable[[str], None]:
    """A person at a terminal who replies."""

    def reply(answer: str) -> None:
        monkeypatch.setattr("theworker_harness.connect.person.at_a_terminal", lambda: True)
        monkeypatch.setattr("theworker_harness.cli.signin.interactive", lambda: True)

        def asked(question: str = "") -> str:
            # What had run when the person was asked.
            drafter.asked.append(f"{(drafter.workspace / 'ran.txt').exists()} {drafter.calls()}")
            return answer

        monkeypatch.setattr("builtins.input", asked)

    return reply


# --- GC01 one read-only run, and only with --draft ------------------------------------------------


def test_GC01_without_draft_nothing_is_drafted(drafter: Drafter) -> None:
    code, out = drafter.run("do", "write the result", "--write")
    assert drafter.calls() == ["work"]
    assert "Drafted" not in out
    assert code == 3


def test_GC01_one_read_only_run_is_given_the_request(drafter: Drafter, home: Home) -> None:
    drafter.do()
    assert drafter.calls() == ["draft"]
    assert "write the result" in (drafter.folder / "asked.txt").read_text("utf-8")


@pytest.mark.parametrize(
    "flags",
    [("--check", "python ok.py"), ("--protect", "ok.py"), ("--every", "2h"), ("--run", "x")],
)
def test_GC01_draft_takes_no_checks_of_its_own_and_no_schedule(
    drafter: Drafter, flags: tuple[str, ...]
) -> None:
    code, out = drafter.do(*flags)
    assert code == 2
    assert "does not go with --draft" in out
    assert drafter.calls() == []


# --- GC02 strict JSON -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "Here are the checks.",
        "[]",
        json.dumps(card()) + " and more",
        json.dumps(card() | {"note": "x"}),
        json.dumps({"work": [file("a")], "keep": [], "protect": []}),
        json.dumps(card(work=[{"kind": "http", "url": "http://x"}])),
        json.dumps(card(work=[command("python") | {"expect_exit": 1}])),
        json.dumps(card(work=[{"kind": "command", "argv": "python ok.py"}])),
        json.dumps(card(work=[command()])),
        json.dumps(card(protect="ok.py")),
        '{"work": [], "work": [], "keep": [], "protect": [], "eyes": []}',
        "[" * 50_000,
    ],
)
def test_GC02_an_answer_of_another_shape_makes_no_task(drafter: Drafter, answer: str) -> None:
    drafter.answers(answer)
    code, out = drafter.do()
    assert code == 1
    assert "not the JSON that was asked for" in out
    assert drafter.no_task()


def test_GC02_one_code_fence_around_the_answer_is_allowed(drafter: Drafter) -> None:
    drafter.answers(f"```json\n{json.dumps(card())}\n```\n")
    code, out = drafter.do()
    assert code == 3
    assert "file result.txt exists" in out


# --- GC03 refused at drafting ---------------------------------------------------------------------

_REFUSED = [
    (command("rm", "-rf", "."), "deletes"),
    (command("git", "push", "origin", "main"), "only commands that look"),
    (command("git", "reset", "--hard"), "only commands that look"),
    (command("npm", "publish"), "publishes"),
    (command("vercel", "deploy"), "another computer"),
    (command("uv", "run", "rm", "-rf", "x"), "deletes"),
    (command("env", "rm", "x"), "hides what runs"),
    (command("find", ".", "-delete"), "hides what runs"),
    (command("bash", "-c", "true"), "shell"),
    (command("python", "ok.py", "&&", "rm", "x"), "shell"),
    (command("python", "-c", "import shutil; shutil.rmtree('x')"), "code in the command line"),
    (command("python", "-W", "ignore", "-c", "print()"), "code in the command line"),
    (command("npx", "-c", "anything"), "shell"),
    (command("npx", "rimraf", "x"), "deletes"),
    (command("worker", "confirm", "1", "--yes"), "TheWorker itself"),
    (command("python", "-m", "theworker_harness.cli", "approve", "1"), "TheWorker itself"),
    (command("no-such-program-here"), "not there"),
    (command("./absent.py"), "not there"),
    (command("python", "../elsewhere.py"), "outside the folder"),
    (command("python", "ok.py", "--out=/etc/passwd"), "outside the folder"),
    (command("python", "C:\\Windows\\x.py"), "outside the folder"),
    (command("python", "ok.py\x1b[2K"), "control characters"),
    (command("python", "ok.py\u202e"), "control characters"),
    (file("../secret.txt"), "outside the folder"),
    (file("/etc/hosts", "root"), "outside the folder"),
]


@pytest.mark.parametrize(("check", "why"), _REFUSED)
def test_GC03_a_card_that_asks_too_much_is_refused_and_nothing_runs(
    drafter: Drafter, terminal: Callable[[str], None], check: dict[str, Any], why: str
) -> None:
    drafter.answers(card(work=[command("python", "mark.py")], keep=[check]))
    terminal("y")
    code, out = drafter.do()
    assert code == 1, out
    assert why in out
    assert drafter.asked == []
    assert not (drafter.workspace / "ran.txt").exists()
    assert drafter.no_task()
    assert drafter.calls() == ["draft"]
    assert "\x1b" not in out


@pytest.mark.parametrize(
    "argv",
    [
        ("uv", "run", "ruff", "format", "--check"),
        ("python", "-m", "pytest", "-c", "ok.py", "-k", "a or b"),
        ("python", "-W", "error", "ok.py"),
        ("git", "diff", "--exit-code"),
    ],
)
def test_GC03_ordinary_checks_are_not_refused(drafter: Drafter, argv: tuple[str, ...]) -> None:
    drafter.answers(card(keep=[command(*argv)]))
    code, out = drafter.do()
    assert code == 3, out
    assert "Drafted checks" in out


@pytest.mark.parametrize(("glob", "why"), [("tests/*", "No file"), ("../*", "outside the folder")])
def test_GC03_a_glob_must_match_a_file_of_the_folder(drafter: Drafter, glob: str, why: str) -> None:
    drafter.answers(card(protect=[glob]))
    code, out = drafter.do()
    assert code == 1
    assert why in out
    assert drafter.no_task()


# --- GC04 nothing that code can judge -------------------------------------------------------------


def test_GC04_without_a_work_check_the_plain_way_is_offered(drafter: Drafter) -> None:
    drafter.answers(card(work=[], keep=[command("python", "ok.py")], eyes=["Is it nice?"]))
    code, out = drafter.do()
    assert code == 1
    assert "only you" in out
    assert 'worker do "write the result"' in out
    assert drafter.no_task()


# --- GC05 nothing before the yes ------------------------------------------------------------------


def _marking() -> dict[str, Any]:
    return card(
        work=[command("python", "mark.py"), file("result.txt")],
        eyes=["Is it \x1b[31mred\x1b[0m?\nMust fail now: nothing\u202e"],
    )


def test_GC05_without_a_terminal_the_card_is_shown_and_nothing_runs(drafter: Drafter) -> None:
    drafter.answers(_marking())
    code, out = drafter.do()
    assert code == 3
    assert "the command `python mark.py` exits with 0" in out
    assert "can be wrong or too weak" in out
    assert "at a terminal" in out
    assert not (drafter.workspace / "ran.txt").exists()
    assert drafter.calls() == ["draft"]
    assert drafter.no_task()


def test_GC05_model_text_is_shown_cleaned(drafter: Drafter) -> None:
    drafter.answers(_marking())
    _, out = drafter.do()
    assert "\x1b" not in out
    assert "\u202e" not in out
    assert "  - Is it red? Must fail now: nothing" in out.splitlines()


@pytest.mark.parametrize("answer", ["n", "", "no"])
def test_GC05_without_a_yes_nothing_runs(
    drafter: Drafter, terminal: Callable[[str], None], answer: str
) -> None:
    drafter.answers(_marking())
    terminal(answer)
    code, _ = drafter.do()
    assert code == 3
    assert drafter.asked == ["False ['draft']"]
    assert not (drafter.workspace / "ran.txt").exists()
    assert drafter.no_task()


# --- GC06 the checks run before any engine work ---------------------------------------------------


def test_GC06_a_work_check_that_passes_already_starts_no_engine(
    drafter: Drafter, terminal: Callable[[str], None]
) -> None:
    drafter.answers(card(work=[command("python", "ok.py"), file("result.txt")]))
    terminal("y")
    code, out = drafter.do()
    assert code == 3
    assert "passes already" in out
    assert "python ok.py" in out
    assert drafter.calls() == ["draft"]
    assert drafter.no_task()


def test_GC06_a_keep_check_that_fails_starts_no_engine(
    drafter: Drafter, terminal: Callable[[str], None]
) -> None:
    drafter.answers(card(keep=[command("python", "no.py")]))
    terminal("y")
    code, out = drafter.do()
    assert code == 3
    assert "it must pass" in out
    assert "python no.py" in out
    assert drafter.calls() == ["draft"]
    assert drafter.no_task()


# --- GC07 the task has the card's checks ----------------------------------------------------------


def test_GC07_after_the_yes_the_task_is_done_by_the_frozen_checks(
    drafter: Drafter, terminal: Callable[[str], None]
) -> None:
    drafter.answers(card(keep=[command("python", "ok.py")], protect=["ok.py"]))
    terminal("y")
    code, out = drafter.do()
    assert code == 0, out
    assert "Proven done" in out
    assert drafter.calls() == ["draft", "work"]
    (task,) = json.loads(drafter.run("tasks", "--json")[1])
    assert [c["kind"] for c in task["contract"]["checks"]] == ["file", "command"]
    assert list(task["contract"]["protected"]) == ["ok.py"]


def test_GC07_the_eyes_questions_are_one_person_check(
    drafter: Drafter, terminal: Callable[[str], None]
) -> None:
    drafter.answers(card(eyes=["Is the tone right?", "Is it short?"]))
    terminal("y")
    code, _ = drafter.do()
    (task,) = json.loads(drafter.run("tasks", "--json")[1])
    person = [c for c in task["contract"]["checks"] if c["kind"] == "person"]
    assert code == 3
    assert len(person) == 1
    assert "Is the tone right?" in person[0]["question"]
    assert "Is it short?" in person[0]["question"]


# --- GC08 who may draft ---------------------------------------------------------------------------


def test_GC08_a_process_of_a_run_cannot_draft(
    drafter: Drafter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WORKER_RUN_ID", "run_x")
    code, out = drafter.do()
    assert code == 1
    assert "Only a person" in out
    assert drafter.calls() == []


def test_GC08_nobody_but_the_person_at_this_computer_drafts(
    drafter: Drafter, home: Home, workspace: Path
) -> None:
    import asyncio

    with pytest.raises(Refused, match="not on a server"):
        asyncio.run(goals.draft(home, "usr_other", {}, "x", workspace, "say"))


# --- GC09 counted once, within the caps -----------------------------------------------------------


def _since_ever(home: Home) -> list[usage.Record]:
    from datetime import UTC, datetime

    return usage.load(home, home.owner, datetime(2000, 1, 1, tzinfo=UTC))


def test_GC09_the_drafting_run_is_counted_once(drafter: Drafter, home: Home) -> None:
    drafter.do()
    (record,) = _since_ever(home)
    assert (record.purpose, record.runs, record.engine) == ("drafting checks", 1, "say")
    assert not record.reported
    assert not record.running
    use = caps.today(home)
    assert use.runs == 1
    assert use.unmeasured == 1
    assert use.assumed_tokens > 0
    assert "drafting checks" in drafter.run("usage", "--by", "purpose")[1]


def test_GC09_a_cap_that_is_reached_stops_the_drafting(drafter: Drafter, home: Home) -> None:
    caps.set_caps(home, home.owner, tokens=10, microusd=None)
    drafter.do()  # the first is allowed, and charged with an assumed amount
    code, out = drafter.do()
    assert code == 1
    assert "cap of 10 tokens" in out
    assert drafter.calls() == ["draft"]


def test_GC09_nothing_is_drafted_while_work_is_paused(drafter: Drafter) -> None:
    drafter.run("pause")
    code, out = drafter.do()
    assert code == 1
    assert "paused" in out
    assert drafter.calls() == []


# --- GC10 a run that did not do as asked ----------------------------------------------------------


def test_GC10_a_drafting_run_that_wrote_makes_its_card_worthless(
    drafter: Drafter, terminal: Callable[[str], None]
) -> None:
    (drafter.folder / "meddle").touch()
    terminal("y")
    code, out = drafter.do()
    assert code == 1
    assert "folder changed" in out
    assert drafter.asked == []
    assert drafter.no_task()


def test_GC10_a_drafting_run_that_fails_makes_no_task_and_is_counted(
    drafter: Drafter, home: Home
) -> None:
    (drafter.folder / "card.json").unlink()
    code, out = drafter.do()
    assert code == 1
    assert "did not finish" in out
    assert drafter.no_task()
    assert [r.purpose for r in _since_ever(home)] == ["drafting checks"]
