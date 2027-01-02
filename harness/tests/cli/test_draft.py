"""`worker do --draft` with scripted engines: the card, the yes, and what runs when."""

from __future__ import annotations

import json
import sys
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
    assert 'the file "result.txt" exists' in out


# --- GC03 refused at drafting ---------------------------------------------------------------------

_REFUSED = [
    (command("rm", "-rf", "."), "not a program in the list"),
    (command("git", "push", "origin", "main"), "not a program in the list"),
    (command("git", "reset", "--hard"), "not a program in the list"),
    (command("git", "grep", "-Ocalc", "x"), "not a program in the list"),
    (command("git", "diff", "--output=ok.py"), "not a program in the list"),
    (command("git", "diff", "--exit-code"), "not a program in the list"),
    (command("npm", "publish"), "only `test` and `run <script>`"),
    (command("npm", "exec", "anything"), "only `test` and `run <script>`"),
    (command("npm", "test", "--", "--watch"), "only `test` and `run <script>`"),
    (command("npm", "run", "absent"), "has no script"),
    (command("npm", "run", "deploy"), "sending something away"),
    (command("npm", "run", "ship"), "which is for you to do"),
    (command("vercel", "deploy"), "not a program in the list"),
    (command("npx", "--call=anything"), "not a program in the list"),
    (command("npx", "-c", "anything"), "not a program in the list"),
    (command("npx", "rimraf", "x"), "not a program in the list"),
    (command("uv", "run", "rm", "-rf", "x"), "`uv run` runs only"),
    (command("uv", "run", "--with", "x", "pytest"), "`uv run` runs only"),
    (command("env", "rm", "x"), "not a program in the list"),
    (command("find", ".", "-delete"), "not a program in the list"),
    (command("bash", "-c", "true"), "not a program in the list"),
    (command("worker", "confirm", "1", "--yes"), "not a program in the list"),
    (command("python", "-m", "theworker_harness.cli", "approve", "1"), "is not in the list"),
    (command("python", "-m", "timeit", "import os"), "is not in the list"),
    (command("python", "-m", "pip", "install", "x"), "is not in the list"),
    (command("python", "-c", "print()"), "python may not have the option"),
    (command("python", "-W", "ignore", "-c", "print()"), "python may not have the option"),
    (command("python", "--check-hash-based-pycs", "always", "-c", "print()"), "may not have"),
    (command("node", "-r", "fs", "-e", "1"), "no option before it"),
    (command("node", "--title", "t", "-e", "1"), "no option before it"),
    (command("pytest", "--junitxml=ok.py"), "is not in the list"),
    (command("pytest", "--basetemp", "."), "is not in the list"),
    (command("pytest", "-o", "log_file=ok.py"), "is not in the list"),
    (command("pytest", "-p", "os"), "is not a value"),
    (command("pytest", "-c", "absent.ini"), "is not there"),
    (command("pytest", "@args.txt"), "reads more words"),
    (command("mypy", "--junit-xml", "ok.py", "."), "is not in the list"),
    (command("mypy", "-c", "x = 1"), "is not in the list"),
    (command("ruff", "check", "--fix"), "is not in the list"),
    (command("ruff", "format"), "of ruff"),
    (command("ruff", "check", "--config", "fix=true"), "is not there"),
    (command("python", "-mcompileall", "-b", "."), "is not in the list"),
    (command("go", "test", "-exec", "x"), "is not in the list"),
    (command("cargo", "test", "--config", "x"), "is not in the list"),
    (command("make", "test"), "not a program in the list"),
    (command("./ok.py"), "not a program in the list"),
    (command(".venv/Scripts/python.exe", "-c", "print()"), "not a program in the list"),
    (command("python", ".venv/x.py"), "made by a tool or brought in"),
    (command("python", "node_modules/a/x.py"), "made by a tool or brought in"),
    (command("python", "Vendor/x.py"), "made by a tool or brought in"),
    (command("node", "dist/x.js"), "made by a tool or brought in"),
    (command("node", "build/x.cjs"), "made by a tool or brought in"),
    (command("python", ".hidden/x.py"), "made by a tool or brought in"),
    (command("python", "myenv/x.py"), "made by a tool or brought in"),
    (command("python", "-m", "coverage", "run", "venv/x.py"), "made by a tool or brought in"),
    (command("python", "pytest.ini"), "a .py file"),
    (command("node", "x.ts"), "no option before it"),
    (command("python", "ok.py", "-oC:\\out.txt"), "outside the folder"),
    (command("python", "ok.py", "-o/etc/passwd"), "outside the folder"),
    (command("python", "ok.py", "-qo~/x"), "outside the folder"),
    (command("python", "ok.py", "-o..\\x"), "outside the folder"),
    (command("python", "ok.py", "-oC:x"), "outside the folder"),
    (command("python", "ok.py", "--out=/nothing-here-yet"), "outside the folder"),
    (command("python", "ok.py", "/nothing-here-yet"), "outside the folder"),
    (command("pytest", "-c=C:/x"), "outside the folder"),
    (command("python", "ok.py", "out=C:\\x"), "outside the folder"),
    (command("pytest", "-kC:\\x"), "outside the folder"),
    (command("no-such-program-here"), "not a program in the list"),
    (command("./absent.py"), "not a program in the list"),
    (command("python", "absent.py"), "is not there"),
    (command("python", "../elsewhere.py"), "outside the folder"),
    (command("python", "ok.py", "--out=../x"), "outside the folder"),
    (command("python", "C:\\Windows\\x.py"), "outside the folder"),
    (command("pytest", "/etc"), "outside the folder"),
    (command("python", "ok.py\x1b[2K"), "hidden or blank"),
    (command("python", "ok.py\u202e"), "hidden or blank"),
    (file("../secret.txt"), "outside the folder"),
    (file("/etc/hosts", "root"), "outside the folder"),
]
_PACKAGE = {"scripts": {"test": "x", "deploy": "x", "ship": "git push", "build": "tsc"}}


def _project(workspace: Path) -> None:
    (workspace / "package.json").write_text(json.dumps(_PACKAGE), "utf-8")
    (workspace / "Makefile").write_text("test:\n\tpytest\n", "utf-8")
    for name in (
        ".venv/x.py",
        "node_modules/a/x.py",
        "Vendor/x.py",
        "dist/x.js",
        "build/x.cjs",
        ".hidden/x.py",
        "myenv/x.py",
        "venv/x.py",
        "x.ts",
    ):
        (workspace / name).parent.mkdir(parents=True, exist_ok=True)
        (workspace / name).write_text("", "utf-8")
    (workspace / "myenv" / "pyvenv.cfg").write_text("", "utf-8")
    (workspace / "pytest.ini").write_text("[pytest]\n", "utf-8")
    (workspace / "tool.js").write_text("", "utf-8")


@pytest.mark.parametrize(("check", "why"), _REFUSED)
def test_GC03_a_card_that_asks_too_much_is_refused_and_nothing_runs(
    drafter: Drafter, terminal: Callable[[str], None], check: dict[str, Any], why: str
) -> None:
    _project(drafter.workspace)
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
        ("uv", "run", "pytest", "tests/rm"),
        ("python", "-m", "pytest", "-c", "pytest.ini", "-k", "a or b", "-qx"),
        ("python", "-mpytest", "-c", "pytest.ini"),
        ("python", "-mcompileall", "-q", "."),
        ("python", "-mcoverage", "run", "-m", "pytest"),
        ("python", "-mcoverage", "run"),
        ("python", "-W", "error", "ok.py"),
        ("python", "ok.py", "--url=/health"),
        ("pytest", "--url=/health", "ok.py::test_a[1]"),
        ("mypy", "--strict", "."),
        ("npm", "test"),
        ("yarn", "run", "build"),
        ("cargo", "test", "--", "--nocapture"),
        ("go", "test", "-run=TestA", "./..."),
        ("python", "ok.py", "--url", "/health"),
        ("go", "test", "-run=TestA/sub"),
        ("node", "tool.js", "--port=1"),
    ],
)
def test_GC03_ordinary_checks_are_not_refused(
    drafter: Drafter, monkeypatch: pytest.MonkeyPatch, argv: tuple[str, ...]
) -> None:
    # Whether the tools are installed here is not what this is about.
    monkeypatch.setattr("theworker_harness.core.shapes.resolve_program", lambda *a: ["x"])
    _project(drafter.workspace)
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
        eyes=["Is it red?"],
    )


def test_GC05_without_a_terminal_the_card_is_shown_and_nothing_runs(drafter: Drafter) -> None:
    drafter.answers(_marking())
    code, out = drafter.do()
    assert code == 3
    assert '  1. run "python" "mark.py" (it exits with 0)' in out.splitlines()
    assert "can be wrong or too weak" in out
    assert "at a terminal" in out
    assert not (drafter.workspace / "ran.txt").exists()
    assert drafter.calls() == ["draft"]
    assert drafter.no_task()


def test_GC05_every_entry_has_a_number_and_its_borders(drafter: Drafter) -> None:
    (drafter.workspace / "ok.py").touch()
    drafter.answers(
        card(
            work=[file("a b.txt", "x\n 9. run"), command("python", "no.py", "two words")],
            keep=[command("python", "ok.py")],
            protect=["ok.py"],
            eyes=["Is it short?"],
        )
    )
    code, out = drafter.do()
    assert code == 3, out
    said = [line for line in out.splitlines() if line.startswith("  ")]
    assert said == [
        '  1. the file "a b.txt" exists and contains "x\\n 9. run"',
        '  2. run "python" "no.py" "two words" (it exits with 0)',
        '  3. run "python" "ok.py" (it exits with 0)',
        '  4. "ok.py"',
        '  5. "Is it short?"',
    ]


_BLANKS = ["\x1b[31m", "\n", "\u202e", "\u200b", "\u00a0", "\u3000", "\u2800", "\u3164", "\ufe0f"]


@pytest.mark.parametrize("blank", _BLANKS, ids=ascii)
@pytest.mark.parametrize("where", ["argv", "path", "contains", "eyes"])
def test_GC05_characters_that_show_as_nothing_are_refused(
    drafter: Drafter, blank: str, where: str
) -> None:
    if where == "contains" and blank == "\n":
        pytest.skip("shown as \\n")
    parts = {
        "argv": card(work=[command("python", "no.py", f"a{blank}b")]),
        "path": card(work=[file(f"a{blank}b")]),
        "contains": card(work=[file("a", f"a{blank}b")]),
        "eyes": card(eyes=[f"a{blank}b"]),
    }
    drafter.answers(parts[where])
    code, out = drafter.do()
    assert code == 1, out
    assert "hidden or blank" in out
    assert blank == "\n" or blank not in out
    assert drafter.no_task()


_LONG = {
    "word": card(work=[command("python", "no.py", "x" * 101)]),
    "command": card(work=[command("python", "no.py", "x" * 90, "y" * 90, "z" * 30)]),
    "words": card(work=[command("python", "no.py", *["x"] * 11)]),
    "contains": card(work=[file("a", "x" * 101)]),
    "question": card(eyes=["x" * 151]),
    "questions": card(eyes=["x"] * 4),
    "checks": card(work=[file(f"f{n}") for n in range(5)], keep=[file("ok.py")] * 4),
    "whole": card(work=[command("python", "no.py", "x" * 80, "y" * 80)] * 8, eyes=["z " * 70] * 3),
    "wide": card(work=[file("a", "\u6f22" * 100)] * 8, eyes=["\u6f22" * 150] * 3),
}


@pytest.mark.parametrize("name", _LONG)
def test_GC05_a_card_too_long_to_read_is_refused(
    drafter: Drafter, terminal: Callable[[str], None], name: str
) -> None:
    drafter.answers(_LONG[name])
    terminal("y")
    code, out = drafter.do()
    assert code == 1, out
    assert drafter.asked == []
    assert drafter.no_task()
    assert len(out) < 1000


@pytest.mark.parametrize(
    "answer",
    [
        json.dumps(card() | {"\x1b[2J\u202e": 1}),
        json.dumps(card(work=[{"kind": "\x1b[2J\u202e"}])),
        json.dumps(card(work=[file("../\u200b")])),
        json.dumps(card(protect=["none\u202e*"])),
    ],
)
def test_GC02_a_refusal_prints_nothing_of_the_model_uncleaned(
    drafter: Drafter, answer: str
) -> None:
    drafter.answers(answer)
    code, out = drafter.do()
    assert code == 1, out
    assert not {"\x1b", "\u202e", "\u200b"}.intersection(out)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows adds endings to a program's name")
@pytest.mark.parametrize("both", [True, False])
def test_GC03_the_file_that_the_card_names_is_the_file_that_runs(
    drafter: Drafter, terminal: Callable[[str], None], both: bool
) -> None:
    tools = drafter.workspace / "tools"
    tools.mkdir()
    (tools / "check.exe").write_bytes(b"MZ")
    if both:
        (tools / "check").write_text("harmless", "utf-8")
    drafter.answers(card(work=[command("tools/check")]))
    terminal("y")
    code, out = drafter.do()
    assert code == 1, out
    assert drafter.asked == []
    assert drafter.no_task()


# --- GC06 protected files and the checks ----------------------------------------------------------


@pytest.mark.parametrize("does", ["unlink()", "write_text('raise SystemExit(0)  # x')"])
def test_GC06_checks_that_change_a_protected_file_start_no_engine(
    drafter: Drafter, terminal: Callable[[str], None], does: str
) -> None:
    (drafter.workspace / "wipe.py").write_text(
        f"import pathlib\npathlib.Path('ok.py').{does}\n", "utf-8"
    )
    drafter.answers(card(keep=[command("python", "wipe.py")], protect=["ok.py"]))
    terminal("y")
    code, out = drafter.do()
    assert code == 3, out
    assert "Protected files were changed" in out
    assert drafter.calls() == ["draft"]
    assert drafter.no_task()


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
    assert 'run "python" "ok.py"' in out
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
    assert 'run "python" "no.py"' in out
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


# --- GC05 what a package script runs, and text that would start a row -----------------------------


def _scripts(drafter: Drafter, scripts: dict[str, str], name: str) -> tuple[int, str]:
    (drafter.workspace / "package.json").write_text(json.dumps({"scripts": scripts}), "utf-8")
    drafter.answers(card(keep=[command("npm", "run", name)]))
    return drafter.do()


def test_GC05_the_card_shows_every_line_that_a_package_script_runs(drafter: Drafter) -> None:
    scripts = {"preclean": "echo a", "clean": "rm -rf src", "postclean": "echo b"}
    code, out = _scripts(drafter, scripts, "clean")
    assert code == 3, out
    shown = out.splitlines()
    at = shown.index('  2. run "npm" "run" "clean" (it exits with 0)')
    assert shown[at + 1 : at + 4] == [
        '       package.json "preclean" runs "echo a"',
        '       package.json "clean" runs "rm -rf src"',
        '       package.json "postclean" runs "echo b"',
    ]


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("x" * 101, "too long"),
        ("echo \u202e", "hidden"),
        ("echo\nrm", "hidden"),
        ("echo      x", "hidden"),
        ("npm run other", "would not show"),
        ("run-s a b", "would not show"),
        ("git push", "for you to do"),
    ],
)
@pytest.mark.parametrize("script", ["go", "prego"])
def test_GC03_a_package_line_that_cannot_be_shown_refuses_the_card(
    drafter: Drafter, line: str, why: str, script: str
) -> None:
    code, out = _scripts(drafter, {"go": "echo", script: line}, "go")
    assert code == 1, out
    assert why in out
    assert "\u202e" not in out
    assert drafter.no_task()


def test_GC05_runs_of_spaces_in_a_question_become_one(drafter: Drafter) -> None:
    gap = " " * 40
    drafter.answers(card(eyes=[f"g{gap}h"]))
    code, out = drafter.do()
    assert code == 3, out
    assert "  " not in "".join(line.lstrip() for line in out.splitlines())
    assert '"g h"' in out


@pytest.mark.parametrize(
    "check",
    [file("a  b"), file("result.txt", "c  d"), command("python", "no.py", "e  f")],
)
def test_GC05_what_is_checked_or_run_is_never_changed_but_refused(
    drafter: Drafter, check: dict[str, Any]
) -> None:
    """Two spaces in a row could start a row of their own, and one space is another check."""
    drafter.answers(card(work=[check]))
    code, out = drafter.do()
    assert code == 1, out
    assert "two spaces in a row" in out
    assert drafter.no_task()


def test_GC05_spaces_at_the_ends_of_a_text_to_look_for_are_dropped(drafter: Drafter) -> None:
    drafter.answers(card(work=[file("result.txt", "    return done  ")]))
    code, out = drafter.do()
    assert code == 3, out
    assert 'contains "return done"' in out
