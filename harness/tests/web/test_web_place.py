"""The port of the server, and the proof that the server on it is ours."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from theworker_harness.home import Home
from theworker_harness.web import auth, place

from .conftest import CHANGE, wait_for

QUESTION = "q" * 32


def free_port() -> int:
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return int(found.getsockname()[1])


def web_command(home: Path, port: int) -> list[str]:
    worker = [sys.executable, "-u", "-m", "theworker_harness.cli", "--home", str(home)]
    return [*worker, "web", "--port", str(port)]


def listener(address: str, option: int | None = None) -> socket.socket:
    made = socket.socket()
    if option is not None:
        made.setsockopt(socket.SOL_SOCKET, option, 1)
    made.bind((address, 0))
    made.listen()
    return made


@pytest.mark.parametrize("address", ["127.0.0.1", "0.0.0.0"])
@pytest.mark.parametrize("option", [None, socket.SO_REUSEADDR])
def test_a_port_that_another_program_listens_on_is_refused(
    address: str, option: int | None
) -> None:
    with listener(address, option) as other, pytest.raises(place.PortTaken):
        place.bind("127.0.0.1", other.getsockname()[1])


def test_a_free_port_is_taken_quickly_and_nobody_can_join_it() -> None:
    port, before = free_port(), time.perf_counter()
    (ours,) = place.bind("127.0.0.1", port)
    with ours:
        assert time.perf_counter() - before < 1, "a closed port must not cost a wait of 2 s"
        with pytest.raises(place.PortTaken):
            place.bind("127.0.0.1", port)
        with socket.socket() as other:
            if sys.platform == "win32":  # there it would let two programs share a port
                other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError, match=r"."):
                other.bind(("127.0.0.1", port))


def test_the_port_is_free_again_at_once_after_a_server_with_open_connections() -> None:
    (ours,) = place.bind("127.0.0.1", 0)
    port = ours.getsockname()[1]
    ours.listen()
    with socket.create_connection(("127.0.0.1", port)) as client:
        served, _ = ours.accept()
        served.close()
        ours.close()
        assert client.recv(1) == b""
    (again,) = place.bind("127.0.0.1", port)
    again.close()


def test_the_file_is_there_while_the_server_runs_and_its_key_is_new_each_time(
    tmp_path: Path,
) -> None:
    (held,) = place.bind("127.0.0.1", 0)
    port = held.getsockname()[1]
    file = tmp_path / "serving" / f"{port}.json"
    keys = set()
    with held:
        for _ in range(2):
            with place.announced(tmp_path, port) as proof:
                found = json.loads(file.read_text("utf-8"))
                assert (found["pid"], found["port"]) == (os.getpid(), port)
                said = proof.answer(("127.0.0.1", port), QUESTION)
                assert said == place.answer(found["key"], f"127.0.0.1:{port}", QUESTION)
                keys.add(found["key"])
            assert not file.exists()
    assert len(keys) == 2


def test_only_this_user_can_read_the_file(tmp_path: Path) -> None:
    with place.announced(tmp_path, free_port()) as proof:
        file = tmp_path / "serving" / f"{proof.port}.json"
        if sys.platform != "win32":
            assert file.stat().st_mode & 0o077 == 0
            assert file.parent.stat().st_mode & 0o077 == 0
            return
        shown = subprocess.run(["icacls", str(file)], capture_output=True, text=True).stdout
        allowed = {line.split(str(file))[-1].strip().split(":(")[0] for line in shown.splitlines()}
        known = {r"NT AUTHORITY\SYSTEM", r"BUILTIN\Administrators", "OWNER RIGHTS"}
        assert "OWNER RIGHTS" in allowed or sys.version_info < (3, 12, 4)
        assert {a for a in allowed if a and "processed" not in a} <= known, shown


def test_what_a_crash_left_goes_and_what_another_server_uses_stays(tmp_path: Path) -> None:
    folder = tmp_path / "serving"
    folder.mkdir()
    with listener("127.0.0.1") as other:
        running = folder / f"{other.getsockname()[1]}.json"
        left = folder / f"{free_port()}.json"
        for file in (running, left):
            file.write_text("{}")
        with place.announced(tmp_path, free_port()):
            assert running.exists()
            assert not left.exists()


def test_the_answer_names_the_address_so_it_cannot_be_passed_on(tmp_path: Path) -> None:
    """A program on another port or address asks the real server and hands its answer on."""
    with place.announced(tmp_path, 8765) as real:
        passed_on = real.answer(("127.0.0.1", 8765), QUESTION)
        for asked in ("127.0.0.1:8766", "[::1]:8765", "127.0.0.2:8765", "localhost:8765", "8765"):
            assert passed_on != place.answer(real.key, asked, QUESTION), asked
        assert passed_on != real.answer(("127.0.0.1", 8765), "r" * 32)
    assert real.answer(("::1", 8765), QUESTION) == place.answer(real.key, "[::1]:8765", QUESTION)


def test_the_signed_text_is_exactly_what_other_programs_compute() -> None:
    """The desktop app has its own copy of this form."""
    text = b"worker-proof 2\n127.0.0.1:8765\n" + QUESTION.encode()
    by_hand = hmac.new(b"a" * 64, text, hashlib.sha256).hexdigest()
    assert place.answer("a" * 64, "127.0.0.1:8765", QUESTION) == by_hand


def test_a_question_has_a_fixed_form_and_the_key_opens_nothing(
    local: TestClient, tmp_path: Path
) -> None:
    body = {"question": QUESTION}
    unknown = local.post("/api/proof", json=body, headers=CHANGE)
    assert unknown.status_code == 404  # not started by `serve`
    proof = place.Proof(8765)
    local.app.state.web.proof = proof  # type: ignore[attr-defined]
    local.cookies.clear()
    answer = local.post("/api/proof", json=body, headers=CHANGE)
    assert answer.json() == {"answer": proof.answer(("127.0.0.1", 8765), QUESTION)}
    for bad in ("short", "x" * 129, "a\nb" * 20, ""):
        refused = local.post("/api/proof", json={"question": bad}, headers=CHANGE)
        assert refused.status_code == 422, bad
    assert local.post("/api/proof", json={"question": QUESTION}).status_code == 403
    signed = local.post("/api/login", json={"token": proof.key}, headers=CHANGE)
    assert signed.status_code == 401


@pytest.fixture
def server(tmp_path: Path) -> Iterator[tuple[Path, int, subprocess.Popen[str]]]:
    home, port = tmp_path / "home", free_port()
    made = subprocess.Popen(
        web_command(home, port),
        cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
    )  # fmt: skip
    try:
        assert made.stdout
        said = [""]
        while not said[-1].startswith("Open "):
            said.append(made.stdout.readline())
            assert said[-1], "".join(said)
        yield home, port, made
    finally:
        made.kill()
        made.wait()
        if made.stdout:
            made.stdout.close()


def bound(port: int) -> socket.socket | None:
    try:
        return place.bind("127.0.0.1", port)[0]
    except place.PortTaken:
        return None


def ask(port: int, host: str = "") -> str:
    sent = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/proof",
        json.dumps({"question": QUESTION}).encode(),
        {"Content-Type": "application/json", "X-Worker": "1"} | ({"Host": host} if host else {}),
    )
    with urllib.request.urlopen(sent, timeout=20) as answer:
        return str(json.load(answer)["answer"])


def test_a_real_server_answers_as_its_file_says_and_a_stale_file_proves_nothing(
    server: tuple[Path, int, subprocess.Popen[str]],
) -> None:
    home, port, process = server
    file = home / "serving" / f"{port}.json"
    found = json.loads(file.read_text("utf-8"))
    # Asked right after "Open": the port already listens, so an early question waits.
    ours = place.answer(found["key"], f"127.0.0.1:{port}", QUESTION)
    assert ask(port) == ours
    # What the request says about itself does not change what is signed.
    assert ask(port, f"localhost:{port}") == ours
    taken = subprocess.run(web_command(home, port), capture_output=True, text=True, timeout=60)
    assert taken.returncode == 1
    assert f"Port {port} is in use." in taken.stdout + taken.stderr
    assert json.loads(file.read_text("utf-8")) == found, "the second must not touch the file"

    process.kill()
    process.wait()
    # In a virtual environment on Windows that was the launcher. The server ends just after it.
    with closing(wait_for(lambda: bound(port))):
        assert file.exists()
        with pytest.raises(urllib.error.URLError):
            ask(port)


def test_HW02_an_unknown_name_costs_one_hash_from_the_first_time_on(
    home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is made at the first need, so the first unknown login takes as long as the next."""
    auth.signup(home, auth.create_invite(home), "asha", "asha-password")
    made: list[tuple[int, int, int, int]] = []
    real = hashlib.scrypt

    def counted(password: bytes, **how: Any) -> bytes:
        made.append((how["n"], how["r"], how["p"], len(password)))
        return real(password, **how)

    monkeypatch.setattr(hashlib, "scrypt", counted)
    for name in ("nobody", "nobody", "asha"):
        assert auth.authenticate(home, name, "wrong-password") is None
    assert len(made) == 3
    assert len(set(made)) == 1, "the same work for a name that is there and one that is not"
