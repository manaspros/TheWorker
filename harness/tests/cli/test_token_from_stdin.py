"""The desktop app starts the server with its output in a file. A file can be read by an engine, so
the token that signs in to the page must not be there. The app makes the token and hands it over."""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest


def _port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _login(port: int, token: str) -> int:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/login",
        json.dumps({"token": token}).encode(),
        {"X-Worker": "1", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return int(answer.status)
    except urllib.error.HTTPError as error:
        return error.code
    except OSError:
        return 0


def _up(home: Path, port: int, log: Path) -> subprocess.Popen[str]:
    command = [sys.executable, "-u", "-X", "utf8", "-m", "theworker_harness.cli"]
    command += ["--home", str(home), "up", "--no-browser", "--port", str(port)]
    with log.open("w") as out:
        return subprocess.Popen(
            [*command, "--token-from-stdin"], cwd=home, stdin=subprocess.PIPE, stdout=out,
            stderr=subprocess.STDOUT, encoding="utf-8", env=dict(os.environ),
        )  # fmt: skip


@pytest.fixture
def home(tmp_path: Path) -> Path:
    made = tmp_path / "home"
    made.mkdir()
    off = "".join(f"[engines.{name}]\nenabled = false\n" for name in ("claude", "codex"))
    (made / "config.toml").write_text(off, "utf-8")
    return made


def test_a_token_that_was_handed_over_signs_in_and_stands_in_no_file(home: Path) -> None:
    token, port, log = secrets.token_urlsafe(32), _port(), home.parent / "out.txt"
    made = _up(home, port, log)
    try:
        assert made.stdin
        made.stdin.write(token + "\n")
        made.stdin.close()
        deadline = time.monotonic() + 40
        while _login(port, token) != 200:
            assert made.poll() is None, log.read_text("utf-8")
            assert time.monotonic() < deadline, log.read_text("utf-8")
            time.sleep(0.1)
        assert _login(port, secrets.token_urlsafe(32)) == 401
        said = log.read_text("utf-8")
        assert re.search(rf"^Open http://127\.0\.0\.1:{port}/$", said, re.M)
        assert "token" not in said
        for file in home.parent.rglob("*"):
            assert not file.is_file() or token.encode() not in file.read_bytes(), file
    finally:
        made.kill()
        made.wait(20)


@pytest.mark.parametrize("given", ["", "short\n", "a b" * 20 + "\n"])
def test_without_a_token_that_can_be_one_it_does_not_start(home: Path, given: str) -> None:
    made = _up(home, _port(), log := home.parent / "out.txt")
    try:
        made.communicate(given, timeout=40)
    finally:
        made.kill()
    assert made.returncode == 2
    assert "token" in log.read_text("utf-8")
