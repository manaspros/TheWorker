"""The routes for this computer: pause, stop, engines, folder and staying awake."""

from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import threading
import urllib.request
from collections.abc import Iterator
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from theworker_harness.autostart import awake, paths
from theworker_harness.core import work
from theworker_harness.home import Home
from theworker_harness.types import Capabilities

from .conftest import CHANGE, FakeEngine


def post(client: TestClient, path: str, body: dict[str, Any] | None = None) -> Any:
    answer = client.post(path, json=body or {}, headers=CHANGE)
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_pause_and_go_on_and_what_the_page_is_told(local: TestClient, home: Home) -> None:
    assert local.get("/api/work").json() == {
        "state": "on",
        "since": None,
        "running": 0,
        "next_due": None,
        "works_here": False,
        "awake": {"on": False, "holding": False, "problem": None},
    }
    local.post("/api/tasks", json={"goal": "Sort"}, headers=CHANGE)
    paused = post(local, "/api/work/pause")
    assert paused["state"] == "paused"
    assert paused["since"] is not None
    assert paused["next_due"] is not None
    assert work.state(home) == "paused"
    on = post(local, "/api/work/go-on")
    assert (on["state"], on["since"]) == ("on", None)
    assert '"state": "paused"' in local.get("/api/events?after=0").text


def test_a_stop_is_answered_and_then_ends_the_server(local: TestClient, home: Home) -> None:
    ended = threading.Event()
    local.app.state.web.end = ended.set  # type: ignore[attr-defined]
    assert post(local, "/api/work/stop")["state"] == "stopped"
    assert ended.is_set()
    assert work.state(home) == "stopped"


def test_staying_awake_is_off_until_it_is_switched_on(local: TestClient, home: Home) -> None:
    assert post(local, "/api/awake", {"on": True})["awake"]["on"] is True
    assert work.may_stay_awake(home)
    assert post(local, "/api/awake", {"on": False})["awake"]["on"] is False


def test_engines_are_looked_for_again_at_once(
    local: TestClient, engines: dict[str, FakeEngine], monkeypatch: pytest.MonkeyPatch
) -> None:
    looked: list[bool] = []
    monkeypatch.setattr(paths, "refresh", lambda: looked.append(True))
    before = local.get("/api/engines").json()
    assert before[0]["available"] is True
    gone = Capabilities("fake", False, detail="It was removed.")
    monkeypatch.setattr(engines["fake"], "probe", lambda: gone)
    assert local.get("/api/engines").json() == before, "the answer is kept for half a minute"
    after = post(local, "/api/engines/look")
    assert (after[0]["available"], after[0]["detail"]) == (False, "It was removed.")
    assert looked == [True]
    assert local.get("/api/engines").json() == after


def test_the_default_folder_changes_while_it_runs(local: TestClient, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    file = tmp_path / "file"
    file.write_text("x")
    for wrong in (str(tmp_path / "nothing"), "relative", str(file)):
        refused = local.post("/api/folder", json={"path": wrong}, headers=CHANGE)
        assert refused.status_code == 400
        assert "Give the full path" in refused.json()["detail"]
    said = post(local, "/api/folder", {"path": str(other)})
    assert said == {"default_workspace": str(other.resolve())}
    assert local.get("/api/me").json()["default_workspace"] == str(other.resolve())
    task = post(local, "/api/tasks", {"goal": "Sort"})["id"]
    assert local.get(f"/api/tasks/{task}").json()["workspace"] == str(other.resolve())


def test_the_folder_with_our_own_data_is_not_for_work_under_any_name(
    local: TestClient, home: Home, tmp_path: Path
) -> None:
    before = local.get("/api/me").json()["default_workspace"]
    own = home.path.resolve()
    (own / "inside" / "deep").mkdir(parents=True)
    away = tmp_path / "away"
    away.mkdir()
    link = away / "looks-harmless"
    if sys.platform == "win32":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(own)], check=True, capture_output=True
        )
    else:
        link.symlink_to(own, target_is_directory=True)
    names = [own, own / "inside" / "deep", own.parent, Path(own.anchor), link, link / "inside"]
    if sys.platform == "win32":
        network = Path(f"//localhost/{own.drive[0]}$") / own.relative_to(own.anchor)
        names += [Path(str(own).upper())] + ([network] if network.is_dir() else [])
    for name in names:
        refused = local.post("/api/folder", json={"path": str(name)}, headers=CHANGE)
        assert refused.status_code == 400, name
        assert "keeps its own data" in refused.json()["detail"]
    assert local.get("/api/me").json()["default_workspace"] == before
    # A folder beside it, whose name only begins the same, is fine.
    beside = own.with_name(own.name + "-work")
    beside.mkdir()
    assert post(local, "/api/folder", {"path": str(beside)})["default_workspace"] == str(beside)


def test_the_page_says_that_it_holds_only_while_it_does(local: TestClient, home: Home) -> None:
    keeper = awake.Keeper(lambda: True, awake.Program([sys.executable, "-c", "input()"]))
    local.app.state.web.keeper = keeper  # type: ignore[attr-defined]
    keeper.check()
    assert local.get("/api/work").json()["awake"]["holding"] is True
    running = keeper._hold._running  # type: ignore[union-attr]
    running.kill()
    running.wait()
    assert local.get("/api/work").json()["awake"]["holding"] is False, "without waiting for a look"
    keeper.check()
    said = local.get("/api/work").json()["awake"]
    assert said["holding"] is False
    assert "ended by itself" in said["problem"]
    keeper._hold.release()  # type: ignore[union-attr]


# --- A real server --------------------------------------------------------------------------------

SLOW = """
import subprocess, sys, time
from pathlib import Path
code = "import socket, sys, time; s = socket.create_connection(('127.0.0.1', int(sys.argv[1])));"
code += " s.sendall(b'x'); time.sleep(120)"
subprocess.Popen([sys.executable, "-c", code, sys.argv[1]])
time.sleep(120)
"""


class Worker:
    def __init__(self, folder: Path) -> None:
        self.folder, self.home = folder, folder / "home"
        self.home.mkdir()

    def command(self, *args: str) -> list[str]:
        return [
            sys.executable, "-u", "-m", "theworker_harness.cli", "--home", str(self.home), *args,
        ]  # fmt: skip

    def run(self, *args: str) -> str:
        done = subprocess.run(
            self.command(*args), cwd=self.folder, capture_output=True, encoding="utf-8", timeout=60
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    def up(self, port: int) -> subprocess.Popen[str]:
        self.process = subprocess.Popen(
            self.command("up", "--no-browser", "--port", str(port)),
            cwd=self.folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        )  # fmt: skip
        assert self.process.stdout
        self.said, self.base = "", f"http://127.0.0.1:{port}"
        while not (found := re.search(r"^Open \S+#token=(\S+)$", self.said, re.M)):
            line = self.process.stdout.readline()
            assert line, self.said
            self.said += line
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.call("/api/login", {"token": found[1]})
        return self.process

    def call(self, path: str, body: dict[str, Any] | None = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        headers = {"X-Worker": "1", "Content-Type": "application/json"}
        with self.opener.open(
            urllib.request.Request(self.base + path, data, headers), timeout=20
        ) as answer:
            return json.load(answer)


@pytest.fixture
def worker(tmp_path: Path) -> Iterator[Worker]:
    made = Worker(tmp_path)
    try:
        yield made
    finally:
        if hasattr(made, "process"):
            made.process.kill()
            made.process.wait()
            if made.process.stdout:
                made.process.stdout.close()


def test_a_real_stop_ends_the_children_and_nothing_starts_until_the_person_says_so(
    worker: Worker,
) -> None:
    """The child of the engine's program holds a connection to this test, so its end is seen."""
    with socket.create_server(("127.0.0.1", 0)) as listening, socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        port = found.getsockname()[1]
        found.close()
        script = worker.folder / "slow.py"
        script.write_text(SLOW, "utf-8")
        argv = [sys.executable, str(script), str(listening.getsockname()[1])]
        off = "".join(f"[engines.{name}]\nenabled = false\n" for name in ("claude", "codex"))
        (worker.home / "config.toml").write_text(
            f"[engines.slow]\nargv = {json.dumps(argv)}\n{off}", "utf-8"
        )
        process = worker.up(port)
        task = worker.call("/api/tasks", {"goal": "Take long", "engine": "slow"})["id"]
        listening.settimeout(30)
        child, _ = listening.accept()
        with child:
            assert child.recv(1) == b"x"
            running = worker.call("/api/work")
            assert (running["running"], running["works_here"]) == (1, True)

            assert worker.call("/api/work/stop", {})["state"] == "stopped"
            assert process.wait(20) == 0
            child.settimeout(5)
            try:
                left = child.recv(1)
            except ConnectionError:
                left = b""
            assert left == b"", "the child of the engine must be gone"
    assert process.stdout
    assert "Start it again with `worker up`" in process.stdout.read()
    assert not list((worker.home / "serving").glob("*.json"))

    assert "stopped" in worker.run("tick")
    assert "stopped" in worker.run("up", "--unless-stopped", "--port", str(port))
    shown = json.loads(worker.run("status", "--json"))
    assert (shown["state"], shown["running"]) == ("stopped", 0)
    listed = json.loads(worker.run("tasks", "--json"))
    assert [(t["id"], t["status"], t["attempts"]) for t in listed] == [(task, "waiting_wake", 0)]

    worker.run("pause")
    assert "Paused since" in worker.run("status")
    worker.up(port)
    assert "paused" in worker.said, "a pause is not ended by a new start"
    assert worker.call("/api/work")["state"] == "paused"
    assert "Stopped." in worker.run("stop")
    assert worker.process.wait(20) == 0, "a stop from the command line ends the server too"
    worker.up(port)
    assert worker.call("/api/work")["state"] == "on", "the person started it"
