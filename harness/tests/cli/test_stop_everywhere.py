"""`worker stop` from another process, for each way in which work can run. Every process here is a
real one, and each engine starts a child that must end too."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
from http.cookiejar import CookieJar
from pathlib import Path

import pytest

from theworker_harness.core import work
from theworker_harness.home import Home

# Notes each start, and has a child that holds a connection to this test for as long as it lives.
ENGINE = """
import subprocess, sys, time
with open(sys.argv[2], "a") as file:
    file.write("started\\n")
code = "import socket, sys, time; s = socket.create_connection(('127.0.0.1', int(sys.argv[1])));"
code += " s.sendall(b'x'); time.sleep(120)"
subprocess.Popen([sys.executable, "-c", code, sys.argv[1]])
time.sleep(120)
"""


class Bench:
    def __init__(self, folder: Path, listening: socket.socket) -> None:
        self.folder, self.home, self.listening = folder, folder / "home", listening
        self.starts = folder / "starts.txt"
        self.home.mkdir()
        self.work = folder / "work"
        self.work.mkdir()
        script = folder / "engine.py"
        script.write_text(ENGINE, "utf-8")
        argv = [sys.executable, str(script), str(listening.getsockname()[1]), str(self.starts)]
        off = "".join(f"[engines.{name}]\nenabled = false\n" for name in ("claude", "codex"))
        (self.home / "config.toml").write_text(
            f"[engines.slow]\nargv = {json.dumps(argv)}\n{off}", "utf-8"
        )
        self.running: list[subprocess.Popen[str]] = []

    def begin(self, *args: str) -> subprocess.Popen[str]:
        """A `worker` command that keeps running. What it prints goes to a file."""
        with (self.folder / f"out{len(self.running)}.txt").open("w") as out:
            made = subprocess.Popen(
                self.command(*args),
                cwd=self.work, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT,
                encoding="utf-8", env=self.env(),
            )  # fmt: skip
        self.running.append(made)
        return made

    def command(self, *args: str) -> list[str]:
        start = [sys.executable, "-u", "-m", "theworker_harness.cli"]
        return [*start, "--home", str(self.home), *args]

    def env(self) -> dict[str, str]:
        return {**os.environ, "PYTHONIOENCODING": "utf-8"}

    def said(self, at: int = 0) -> str:
        return (self.folder / f"out{at}.txt").read_text("utf-8")

    def run(self, *args: str, code: int = 0) -> str:
        done = subprocess.run(
            self.command(*args), cwd=self.work, capture_output=True, encoding="utf-8",
            timeout=60, env=self.env(),
        )  # fmt: skip
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout + done.stderr

    def child(self) -> socket.socket:
        """The connection of the engine's child, once it runs."""
        try:
            found, _ = self.listening.accept()
        except TimeoutError:
            raise AssertionError("no engine started: " + self.said()) from None
        assert found.recv(1) == b"x"
        return found

    def count(self) -> int:
        return len(self.starts.read_text().splitlines()) if self.starts.exists() else 0


@pytest.fixture
def bench(tmp_path: Path) -> Iterator[Bench]:
    with socket.create_server(("127.0.0.1", 0)) as listening:
        listening.settimeout(40)
        made = Bench(tmp_path, listening)
        try:
            yield made
        finally:
            work.stop(Home.open(made.home), "local")  # ends every engine that a test left
            for one in made.running:
                if one.stdin and not one.stdin.closed:
                    one.stdin.close()
                try:
                    one.wait(15)
                except subprocess.TimeoutExpired:
                    one.kill()
                    one.wait()


def assert_gone(child: socket.socket, seconds: float = 8) -> None:
    child.settimeout(seconds)
    try:
        left = child.recv(1)
    except ConnectionError:
        left = b""
    except TimeoutError:
        raise AssertionError("the child of the engine still runs") from None
    assert left == b""


def free_port() -> int:
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return int(found.getsockname()[1])


def nothing_starts(bench: Bench) -> None:
    """Something is due the whole time. No way of running takes it before the person goes on."""
    before = bench.count()
    assert "stopped" in bench.run("tick")
    assert "stopped" in bench.run("up", "--unless-stopped", "--port", str(free_port()))
    bench.run("do", "One more", "--engine", "slow", code=1)
    assert bench.count() == before
    assert json.loads(bench.run("status", "--json"))["running"] == 0

    bench.run("resume")
    bench.begin("tick")
    with bench.child() as child:
        assert bench.count() > before, "the person said so"
        bench.run("stop")
        assert_gone(child)


@pytest.mark.parametrize("way", ["up", "tick", "do"])
def test_a_stop_from_another_process_ends_the_run_and_its_children(bench: Bench, way: str) -> None:
    if way == "do":
        made = bench.begin("do", "Take long", "--engine", "slow")
    else:
        bench.run("do", "Take long", "--engine", "slow", "--detach", code=4)
        more = ["--no-browser", "--port", str(free_port())] if way == "up" else []
        made = bench.begin(way, *more)
    with bench.child() as child:
        bench.run("stop")
        assert_gone(child)
    made.wait(20)
    assert "stopped" in bench.said().lower(), bench.said()
    [task] = json.loads(bench.run("tasks", "--json"))
    assert (task["status"], task["attempts"]) == ("waiting_wake", 0), "it is tried again later"
    nothing_starts(bench)


def test_a_stop_ends_the_reply_of_a_chat_and_the_chat_starts_nothing_of_others(
    bench: Bench,
) -> None:
    bench.run("do", "Take long", "--engine", "slow", "--detach", code=4)
    made = bench.begin("chat", "--engine", "slow")
    assert made.stdin
    made.stdin.write("Hello\n")
    made.stdin.flush()
    with bench.child() as child:
        assert bench.count() == 1
        bench.run("stop")
        assert_gone(child)
    deadline = time.monotonic() + 10
    while "All work is stopped" not in bench.said():
        assert time.monotonic() < deadline, bench.said()
        time.sleep(0.1)
    assert made.poll() is None, "the person can still read and leave"
    assert bench.count() == 1
    # What the person writes themselves is answered also now, and another stop is not needed twice.
    made.stdin.write("Are you there?\n")
    made.stdin.flush()
    with bench.child() as child:
        assert bench.count() == 2
        bench.run("resume")
        bench.run("stop")
        assert_gone(child)
    made.stdin.write("/quit\n")
    made.stdin.close()
    made.wait(20)
    nothing_starts(bench)


def test_a_stop_ends_a_reply_in_the_page_of_a_server_that_runs_no_tasks(bench: Bench) -> None:
    port = free_port()
    bench.begin("web", "--port", str(port))
    deadline = time.monotonic() + 30
    while not (found := re.search(r"^Open \S+#token=(\S+)$", bench.said(), re.M)):
        assert time.monotonic() < deadline, bench.said()
        time.sleep(0.1)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(path: str, body: object) -> object:
        headers = {"X-Worker": "1", "Content-Type": "application/json"}
        url, data = f"http://127.0.0.1:{port}{path}", json.dumps(body).encode()
        with opener.open(urllib.request.Request(url, data, headers), timeout=20) as answer:
            return json.load(answer)

    call("/api/login", {"token": found[1]})
    chat = call("/api/chats", {"engine": "slow"})
    assert isinstance(chat, dict)
    call(f"/api/chats/{chat['id']}/messages", {"text": "Hello"})
    with bench.child() as child:
        bench.run("stop")
        assert_gone(child)
    assert json.loads(bench.run("status", "--json"))["running"] == 0


@pytest.mark.skipif(sys.platform != "win32", reason="elsewhere the lease of 90 s decides")
def test_HL02_after_a_kill_the_next_start_takes_the_task_at_once(bench: Bench) -> None:
    """The server is killed as by the Task Manager, so it can tidy up nothing."""
    bench.run("do", "Take long", "--engine", "slow", "--detach", code=4)
    first = bench.begin("up", "--no-browser", "--port", str(free_port()))
    with bench.child() as child:
        first.kill()
        assert_gone(child)
    killed = time.monotonic()
    bench.begin("up", "--no-browser", "--port", str(free_port()))
    with bench.child():
        took = time.monotonic() - killed
        assert took < 45, "it waited for the lease"
        assert bench.count() == 2
        print(f"after a kill: {took:.1f} s")
        bench.run("stop")
