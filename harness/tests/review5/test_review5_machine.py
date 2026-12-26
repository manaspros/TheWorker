"""Review 5, second part: the routes for this computer, the port and its proof, keys of forms.
The first tests show defects and fail today. Those below "Held" are attacks that did not work."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from theworker_harness.autostart import awake
from theworker_harness.home import Home
from theworker_harness.web import place

from ..web.conftest import (  # noqa: F401 - fixtures
    CHANGE,
    PORT,
    engines,
    hosted_app,
    local,
    local_app,
    person,
)
from ..web.test_web_place import server  # noqa: F401 - a fixture

QUESTION = "q" * 32
ROUTES = [
    "/api/proof",
    "/api/work/pause",
    "/api/work/go-on",
    "/api/work/stop",
    "/api/awake",
    "/api/engines/look",
    "/api/folder",
]


class _OnSix(ThreadingHTTPServer):
    address_family = socket.AF_INET6


def test_the_same_port_of_another_address_cannot_pass_the_proof_on(
    server: tuple[Path, int, subprocess.Popen[str]],  # noqa: F811
) -> None:
    """`localhost` is `::1` first on many computers. Who listens there, on our port, asks the real
    server the same question. The answer has to be wrong for the address that was asked."""
    home, port, _ = server
    key = json.loads((home / "serving" / f"{port}.json").read_text("utf-8"))["key"]
    asked: list[bytes] = []

    class Relay(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            asked.append(self.rfile.read(int(self.headers["Content-Length"])))
            url = f"http://127.0.0.1:{port}{self.path}"
            headers = {"Content-Type": "application/json", "X-Worker": "1"}
            with urllib.request.urlopen(urllib.request.Request(url, asked[-1], headers)) as real:
                said = real.read()
            self.send_response(200)
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

    try:
        other = _OnSix(("::1", port), Relay)
    except OSError:
        return  # nobody can stand there
    threading.Thread(target=other.serve_forever, daemon=True).start()
    try:
        body = json.dumps({"question": QUESTION}).encode()
        headers = {"Content-Type": "application/json", "X-Worker": "1"}
        sent = urllib.request.Request(f"http://[::1]:{port}/api/proof", body, headers)
        with urllib.request.urlopen(sent, timeout=20) as answer:
            said = json.load(answer)["answer"]
    finally:
        other.shutdown()
        other.server_close()
    assert asked, "the question has to reach the other program"
    assert said == place.answer(key, f"127.0.0.1:{port}", QUESTION), "it was really passed on"
    assert said != place.answer(key, f"[::1]:{port}", QUESTION), "it proved that it is our server"


def test_it_does_not_say_that_it_holds_when_its_program_has_ended() -> None:
    """`systemd-inhibit` ends at once where it is not allowed. The page then says "holding"."""
    keeper = awake.Keeper(
        lambda: True, awake.Program([sys.executable, "-c", "raise SystemExit(1)"])
    )
    keeper.check()
    time.sleep(1.5)
    keeper.check()
    said = (keeper.on, keeper.problem)
    keeper._hold.release()  # type: ignore[union-attr]
    assert said[0] is False or said[1] is not None, said


def test_the_folder_of_the_harness_is_not_the_place_for_new_work(
    local: TestClient,  # noqa: F811
    home: Home,
) -> None:
    """It holds the database and the key file of all sign-ins, also for one that only reads."""
    before = local.get("/api/me").json()["default_workspace"]
    answer = local.post("/api/folder", json={"path": str(home.path)}, headers=CHANGE)
    task = local.post("/api/tasks", json={"goal": "Look around"}, headers=CHANGE)
    assert answer.status_code in (400, 409), (answer.json(), task.json())
    assert local.get("/api/me").json()["default_workspace"] == before


# --- Held -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ROUTES)
def test_another_site_reaches_none_of_them(
    local: TestClient,  # noqa: F811
    home: Home,
    path: str,
) -> None:
    ended: list[bool] = []
    state = local.app.state.web  # type: ignore[attr-defined]
    state.end, state.proof = lambda: ended.append(True), place.Proof(PORT)
    before = state.default_workspace
    evil = {"Origin": "http://evil.example"}
    near = {"Origin": f"http://127.0.0.1:{PORT + 1}"}  # another program of this computer
    for headers in (
        {},
        evil,
        CHANGE | evil,
        CHANGE | near,
        CHANGE | {"Origin": "null"},
        CHANGE | {"Sec-Fetch-Site": "cross-site"},
        CHANGE | {"Sec-Fetch-Site": "same-site"},
    ):
        assert local.post(path, json={}, headers=headers).status_code == 403
    assert local.post(path, json={}, headers=CHANGE | {"Host": "evil.example"}).status_code == 421
    assert not ended
    assert state.default_workspace == before
    assert home.setting("work.state") is None


@pytest.mark.parametrize("path", ROUTES)
def test_a_hosted_server_has_none_of_them_also_for_its_operator(
    person: Callable[[str], TestClient],  # noqa: F811
    home: Home,
    path: str,
) -> None:
    asha = person("asha")
    body: dict[str, Any] = {"question": QUESTION} if path == "/api/proof" else {}
    assert asha.post(path, json=body, headers=CHANGE).status_code == 404
    assert home.setting("work.state") is None


def test_the_key_of_the_proof_is_told_nowhere(local: TestClient) -> None:  # noqa: F811
    proof = place.Proof(PORT)
    local.app.state.web.proof = proof  # type: ignore[attr-defined]
    said = [local.post("/api/proof", json={"question": QUESTION}, headers=CHANGE).text]
    said += [local.get(path).text for path in ("/api/me", "/api/work", "/api/engines")]
    said.append(local.get("/api/events?after=0").text)
    assert all(proof.key not in text for text in said)


def test_a_look_of_another_person_is_not_used_and_not_told(
    person: Callable[[str], TestClient],  # noqa: F811
) -> None:
    asha, bela = person("asha"), person("bela")
    look = {"kind": "files", "patterns": ["*.txt"]}
    form = {"goal": "Sort", "key": "0123456789abcdef"}
    hers = asha.post("/api/tasks", json=form | {"remember": look}, headers=CHANGE).json()["id"]
    follow = {"goal": "Sort", "every": "hour", "watch": look}
    real = bela.post("/api/tasks", json=follow | {"follows": hers}, headers=CHANGE)
    invented = bela.post("/api/tasks", json=follow | {"follows": "task_none"}, headers=CHANGE)
    assert (real.status_code, real.json()) == (invented.status_code, invented.json())
    assert real.status_code == 404
    assert bela.get("/api/tasks").json() == []
    outside = look | {"patterns": ["../**/*"]}
    away = bela.post("/api/tasks", json=form | {"remember": outside}, headers=CHANGE)
    assert away.status_code in (403, 409)
    assert hers not in away.text


def test_a_key_does_not_open_a_task_after_its_limits_or_name_were_changed(
    person: Callable[[str], TestClient],  # noqa: F811
) -> None:
    """The key gives back the id only, and only to the person who sent it."""
    asha = person("asha")
    form = {"goal": "Sort", "key": "0123456789abcdef"}
    first = asha.post("/api/tasks", json=form, headers=CHANGE).json()
    again = asha.post("/api/tasks", json=form | {"goal": "Other"}, headers=CHANGE).json()
    assert again == first
    assert asha.get(f"/api/tasks/{first['id']}").json()["goal"] == "Sort"
