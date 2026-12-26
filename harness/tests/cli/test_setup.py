"""What the person is told about engines and checks, and `worker init`."""

from __future__ import annotations

import base64
import json
import os
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from theworker_harness.cli import chat, rights
from theworker_harness.cli.init import config_text
from theworker_harness.cli.main import main
from theworker_harness.core import tasks
from theworker_harness.engines.claude import ClaudeEngine
from theworker_harness.engines.codex import CodexEngine
from theworker_harness.engines.command import CommandEngine, CommandSpec
from theworker_harness.home import Home
from theworker_harness.native.config import load_model
from theworker_harness.types import (
    Capabilities,
    CommandCheck,
    Contract,
    HttpCheck,
    Note,
    ReceiptCheck,
)

Run = Callable[..., tuple[int, str]]
CHECKED = Contract(checks=[CommandCheck(argv=["python", "-V"])])


@pytest.fixture
def cli(
    home: Home, workspace: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Run:
    home.config_file.write_text(
        "[engines.claude]\nenabled = false\n[engines.codex]\nenabled = false\n"
        "[engines.native]\nenabled = false\n"
        f"[engines.say]\nargv = {json.dumps([sys.executable, '-c', 'print(1)'])}\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr("theworker_harness.cli.render.nothing_will_wake_it", lambda home: None)

    def run(*args: str) -> tuple[int, str]:
        try:
            code = main(list(args))
        except SystemExit as stop:
            code = int(stop.code or 0)
        out, err = capsys.readouterr()
        return code, out + err

    return run


def test_a_command_engine_is_said_to_run_as_you_with_or_without_write(cli: Run) -> None:
    for extra in ((), ("--write",)):
        out = cli("do", "look", "--engine", "say", "--detach", *extra)[1]

        assert "cannot limit what say reads or changes" in out
        assert out.count("runs as your own computer user") == 1
        assert "worker approve" in out
        assert "read but not change" not in out


def test_the_engines_list_warns_once(cli: Run) -> None:
    out = cli("engines")[1]

    assert out.count("run as your own computer user") == 1


@pytest.mark.parametrize(
    ("engine", "access", "contract", "warns"),
    [
        (ClaudeEngine(), "read_only", CHECKED, False),
        (ClaudeEngine(), "workspace_write", None, False),
        (ClaudeEngine(), "workspace_write", CHECKED, True),
        (ClaudeEngine(), "full", None, True),
        (CodexEngine(), "read_only", CHECKED, False),
        (CodexEngine(), "workspace_write", None, True),
        (CommandEngine("tool", CommandSpec(argv=("tool",))), "read_only", None, True),
    ],
)
def test_the_warning_is_given_exactly_when_an_engine_can_act_as_you(
    engine: object, access: str, contract: Contract | None, warns: bool
) -> None:
    said = rights.describe("tool", engine, access, contract)  # type: ignore[arg-type]

    assert any("your own computer user" in line for line in said) is warns


def test_receipt_and_http_checks_become_the_contract(cli: Run, home: Home, workspace: Path) -> None:
    public = Ed25519PrivateKey.generate().public_key()
    key = base64.b64encode(public.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()

    code, out = cli(
        "do",
        "file it",
        "--detach",
        "--receipt",
        "receipt.json",
        "--receipt-key",
        key,
        "--receipt-field",
        "outcome=ACCEPTED",
        "--receipt-field",
        "count=3",
        "--receipt-field",
        'ref="3"',
        "--http-check",
        "http://127.0.0.1:9/health=204",
        "--http-check",
        "http://127.0.0.1:9/list?page=200",
        "--http-check",
        "http://127.0.0.1:9/list?page=2=201",
    )

    assert code == 4, out
    (task,) = tasks.list_(home, home.owner)
    checks = task.contract.checks
    https = [(c.url, c.status) for c in checks if isinstance(c, HttpCheck)]
    assert https == [
        ("http://127.0.0.1:9/health", 204),
        ("http://127.0.0.1:9/list?page=200", 200),
        ("http://127.0.0.1:9/list?page=2", 201),
    ]
    (receipt,) = [c for c in checks if isinstance(c, ReceiptCheck)]
    assert receipt.public_key == key
    assert receipt.fields == {"outcome": "ACCEPTED", "count": 3, "ref": "3"}


@pytest.mark.parametrize(
    "args",
    [
        ("--receipt", "r.json"),
        ("--receipt-key", "A" * 43),
        ("--receipt", "r.json", "--receipt-key", "short"),
        ("--receipt", "r.json", "--receipt-key", "A" * 43, "--receipt-field", "noequals"),
        ("--http-check", "example.com"),
    ],
)
def test_an_incomplete_check_is_wrong_usage(cli: Run, args: tuple[str, ...]) -> None:
    code, out = cli("do", "x", *args)

    assert code == 2, out


def test_why_says_when_nothing_has_been_counted(cli: Run, home: Home) -> None:
    cli("do", "one", "--detach")
    (task,) = tasks.list_(home, home.owner)

    assert "No proofs counted yet" in cli("why", task.id)[1]

    cli("do", "two", "--file-check", "never.txt")
    assert "FAILED" in cli("why", task.id)[1]


def test_init_writes_a_config_adds_the_starters_and_says_what_to_type(
    home: Home, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.setenv("SARVAM_API_KEY", "sk-not-to-be-written")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)

    assert main(["init"]) == 0

    out = capsys.readouterr().out
    written = home.config_file.read_text("utf-8")
    assert "sk-not-to-be-written" not in written + out
    assert 'key_env = "SARVAM_API_KEY"' in written
    assert tomllib.loads(written) == {}  # nothing is switched on without a yes
    assert "Starter skills" in out
    assert out.rstrip().splitlines()[-1].lstrip().startswith("worker ")


def test_init_never_overwrites_a_config(
    cli: Run, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = home.config_file.read_bytes()

    for _ in range(2):
        code, out = cli("init")
        assert code == 0, out
        assert "Kept your config" in out

    assert home.config_file.read_bytes() == before


@pytest.mark.parametrize(
    ("variable", "name"), [("SARVAM_API_KEY", "sarvam"), ("ANTHROPIC_API_KEY", "claude")]
)
def test_the_offered_model_setup_loads(home: Home, variable: str, name: str) -> None:
    home.config_file.write_text(config_text(variable), "utf-8")

    assert tomllib.loads(config_text(variable))["engines"]["native"]["model"] == name
    load_model(home)


def test_init_asks_before_switching_a_paid_model_on(
    home: Home, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("WORKER_HOME", str(home.path))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("SARVAM_API_KEY", "x")
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")

    assert main(["init"]) == 0

    assert tomllib.loads(home.config_file.read_text("utf-8"))["engines"]["native"]


def test_proxy_addresses_reach_the_hosted_server_and_need_hosted(
    cli: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[object] = []
    monkeypatch.setattr(
        "theworker_harness.web.app.serve", lambda *a, **k: given.append(k["proxies"])
    )

    code, out = cli("web", "--proxy", "10.0.0.2")
    assert code == 2, out
    assert not given

    code, out = cli(
        "web", "--hosted", "--port", "8797", "--proxy", "10.0.0.2", "--proxy", "10.0.0.3"
    )
    assert code == 0, out
    assert given == [["10.0.0.2", "10.0.0.3"]]


def test_a_hosted_server_says_at_the_start_what_will_not_work(
    cli: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[tuple[object, object]] = []
    monkeypatch.setattr(
        "theworker_harness.web.app.serve",
        lambda *a, **k: given.append((k["public_url"], k["allowed_hosts"])),
    )

    code, out = cli("web", "--hosted", "--port", "8797")
    assert code == 0, out
    assert "no commands, jobs, Claude Code or Codex" in out
    assert "No --public-url, so nobody can sign in" in out
    code, out = cli("web", "--hosted", "--port", "8797", "--public-url", "https://w.example.org/")
    assert code == 0, out
    assert "People sign in to connections at https://w.example.org." in out
    assert given == [(None, []), ("https://w.example.org", ["w.example.org"])]
    assert cli("web", "--hosted", "--public-url", "http://w.example.org")[0] == 2
    assert cli("web", "--public-url", "https://w.example.org")[0] == 2
    assert len(given) == 2


def test_what_is_unknown_is_not_shown_as_zero(cli: Run, home: Home) -> None:
    cli("do", "one", "--file-check", "never.txt")
    (task,) = tasks.list_(home, home.owner)

    shown, why = cli("show", task.id)[1], cli("why", task.id)[1]

    assert "tokens not reported, cost unknown" in shown
    assert "0 tokens" not in shown
    assert "$0.0000" not in why
    assert why.count("unknown") >= 2, why


def test_chat_says_in_words_that_access_is_not_limited(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NO_COLOR", "1")

    chat.Printer().show(Note("access_not_enforced", {"asked": "read_only"}))

    out = capsys.readouterr().out
    assert "cannot be limited to read only" in out
    assert "_" not in out


def test_init_without_an_engine_says_how_to_add_one(
    cli: Run, home: Home, tmp_path: Path, workspace: Path
) -> None:
    off = "".join(f"[engines.{n}]\nenabled = false\n" for n in ("claude", "codex", "native"))
    home.config_file.write_text(off, encoding="utf-8")

    code, out = cli("init")

    assert code == 0, out
    assert "reads the prompt on stdin" in out
    # The example, followed as written: its table goes in the config, and the NEXT line works.
    example = tmp_path / "mytool.py"
    example.write_text("import sys\nsys.stdin.read()\nprint('NEXT: 2 h waiting')\n", "utf-8")
    table = "\n".join(line.strip() for line in out.splitlines() if line.startswith("  "))
    lines = table[table.index("[engines.mytool]") :].splitlines()[:2]
    text = "\n".join(lines).replace("C:/path/to/mytool.py", example.as_posix())
    text = text.replace('["python"', f"[{json.dumps(sys.executable)}")
    home.config_file.write_text(off + text, encoding="utf-8")

    code, out = cli("do", "wait", "--file-check", "never.txt")

    assert code == 4, out
    assert "in 2 h" in out


def test_placing_a_skill_without_for_picks_the_one_that_is_here(
    cli: Run, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, workspace: Path
) -> None:
    folder = tmp_path / "tidy"
    folder.mkdir()
    (folder / "SKILL.md").write_text(
        "---\nname: tidy\ndescription: Keep files tidy.\n---\nPut things back.\n", encoding="utf-8"
    )
    digest = cli("skills", "add", str(folder))[1].split("(")[1].split(")")[0]
    cli("skills", "approve", digest, "--yes")

    code, out = cli("skills", "place", "tidy")
    assert code == 2, out
    assert "--for claude or --for codex" in out

    monkeypatch.setattr(
        ClaudeEngine, "probe", lambda self: Capabilities(name="claude", available=True)
    )
    home_config = Path(os.environ["WORKER_HOME"]) / "config.toml"
    home_config.write_text("[engines.codex]\nenabled = false\n", encoding="utf-8")
    assert cli("skills", "place", "tidy")[0] == 0
    assert (workspace / ".claude/skills/tidy/SKILL.md").exists()
