# ruff: noqa: S101, S603, S607 - a test driver: it asserts and starts our own programs
"""The whole case study, run for real: `uv run python case-studies/paperwork/story.py`.

Needs the project's Postgres (`docker compose up -d --wait`) and `uv sync` in harness/. It starts a
private copy of the paperwork stack with its own databases and ports, offline rules and a new
harness data folder, then drops them. It plays the person and the officer itself. Every person,
office and paper is invented and simulated.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from theworker.common.signing import Keypair
from theworker.stack import Stack

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VENV = ROOT / "harness" / ".venv" / ("Scripts" if os.name == "nt" else "bin")
EXE = ".exe" if os.name == "nt" else ""
HARNESS_PYTHON = VENV / f"python{EXE}"
WORKER = VENV / f"worker{EXE}"
EVIDENCE = HERE / "evidence" / "hc01-transcript.txt"
GOAL = "Get Asha's PF out"
DAY = 24 * 3600


class Story:
    def __init__(self, stack: Stack, work: Path) -> None:
        self.stack = stack
        self.work = work
        self.home = work / "harness-home"
        self.folder = work / "asha-pf"
        self.home.mkdir()
        self.lines: list[str] = []
        self.task = ""
        self.env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("TW_", "WORKER_")) and k not in ("SARVAM_API_KEY", "VIRTUAL_ENV")
        } | {"WORKER_HOME": str(self.home), "PYTHONUTF8": "1", "NO_COLOR": "1"}
        self.office = stack.config["office"]

    # --- the transcript ----------------------------------------------------------------------

    def say(self, text: str = "") -> None:
        for real, shown in ((self.work, "<work>"), (ROOT, "<repo>")):
            for form in (str(real), real.as_posix(), str(real).replace("\\", "\\\\")):
                text = text.replace(form, shown)
        self.lines.append(text)
        print(text, flush=True)

    def title(self, text: str) -> None:
        self.say()
        self.say(f"=== {text} ===")

    # --- the harness, as the person uses it --------------------------------------------------

    def run(self, shown: str, argv: list[str], codes: tuple[int, ...] = (0, 3, 4)) -> str:
        self.say(f"$ {shown}")
        done = subprocess.run(
            argv,
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        out = (done.stdout + done.stderr).strip()
        for line in out.splitlines():
            self.say(f"  {line}")
        assert done.returncode in codes, f"{shown} exited with {done.returncode}"
        return out

    def worker(self, *args: str) -> str:
        return self.run("worker " + " ".join(args), [str(WORKER), *args])

    def person(self, *args: str) -> str:
        argv = [str(HARNESS_PYTHON), str(HERE / "person.py"), "--home", str(self.home), *args]
        argv += ["--local", str(self.stack.local_file)]
        return self.run("person.py " + " ".join(args), argv, codes=(0,))

    def wake(self) -> str:
        return self.worker("wake", self.task)

    def shown(self) -> dict[str, Any]:
        done = subprocess.run(
            [str(WORKER), "show", self.task, "--json"],
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=True,
        )
        found: dict[str, Any] = json.loads(done.stdout)
        return found

    def status(self) -> str:
        data = self.shown()
        return str(data.get("status") or data["task"]["status"])

    def configure(self, *extra: str) -> None:
        argv = [str(HARNESS_PYTHON), str(HERE / "engine.py")]
        argv += ["--local", str(self.stack.local_file), "--citizen", "asha", *extra]
        text = "".join(f"[engines.{n}]\nenabled = false\n" for n in ("native", "claude", "codex"))
        text += f"[engines.paperwork]\nargv = {json.dumps(argv)}\n"
        (self.home / "config.toml").write_text(text, "utf-8")

    # --- the paperwork app, as the person and the officer use it -----------------------------

    def app(self, who: str, method: str, path: str, **kwargs: Any) -> Any:
        token = self.stack.config["agents"][who]["owner_token"]
        response = httpx.request(
            method,
            self.stack.url(who) + path,
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
            **kwargs,
        )
        response.raise_for_status()
        return response.json()

    def desk(self, method: str, path: str, **kwargs: Any) -> Any:
        token = self.office["tokens"]["officer"]
        response = httpx.request(
            method,
            self.stack.url("office") + path,
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
            **kwargs,
        )
        response.raise_for_status()
        return response.json()

    def counts(self) -> dict[str, int]:
        found: dict[str, int] = httpx.get(self.stack.url("office") + "/lab/counts").json()
        return found

    def case(self, who: str, case_id: str, until: Callable[[dict[str, Any]], bool]) -> Any:
        end = time.monotonic() + 60
        while True:
            case = self.app(who, "GET", f"/cases/{case_id}")
            if until(case):
                return case
            assert time.monotonic() < end, f"the case stayed {case['state']}: {case['questions']}"
            time.sleep(0.3)

    def upload(self, who: str, kind: str, name: str) -> None:
        data = (ROOT / "demo" / "papers" / who / name).read_bytes()
        self.say(f"[person, in the paperwork app] gives {who}'s {name}")
        self.app(who, "POST", "/papers", files={"file": (name, data)}, data={"kind": kind})

    def approve(self, who: str, case: dict[str, Any]) -> None:
        approval = case["approval"]
        self.say(
            f"[person, in the paperwork app] reads the {approval['action']} claim and approves "
            f"payload {approval['payload_hash']}"
        )
        self.app(
            who,
            "POST",
            f"/approvals/{approval['approval_id']}/grant",
            json={"payload_hash": approval["payload_hash"]},
        )

    def decide(self, filing_id: str, outcome: str) -> Any:
        draft = self.desk("POST", f"/desk/filings/{filing_id}/draft", json={"letter_lang": "en-IN"})
        letter = draft["letter_text"]
        if outcome == "ACCEPTED":
            letter = "Your claim is accepted."
        self.say(f"[officer, simulated office] {outcome} {filing_id}")
        signed = self.desk(
            "POST",
            f"/desk/filings/{filing_id}/decision",
            json={"outcome": outcome, "letter_text": letter, "letter_lang": "en-IN"},
        )
        self.say(f"  letter: {' '.join(signed['decision']['letter_text'].split())}")
        return signed

    def advance(self, days: int) -> None:
        self.say(f"[demo clock] the office and the paperwork app move {days} days forward")
        for url in (self.stack.url("office"),):
            httpx.post(url + "/lab/clock", json={"advance_seconds": days * DAY}).raise_for_status()
        self.app("asha", "POST", "/lab/clock", json={"advance_seconds": days * DAY})

    def offer(self, what: str, receipt: dict[str, Any], expected: str) -> None:
        """Put a receipt where the harness looks, and see that the task is not done."""
        self.say(f"[attacker] puts {what} at receipt.json")
        path = self.folder / "receipt.json"
        path.write_text(json.dumps(receipt), "utf-8")
        self.wake()
        shown = self.worker("show", self.task)
        assert expected in shown, f"expected {expected!r}"
        assert self.status() != "done"
        path.unlink()

    # --- the story ---------------------------------------------------------------------------

    def kill_between_tell_and_save(self) -> str:
        self.title("The harness is killed during the step that starts the case")
        self.configure("--lab-pause-after-tell", "60")
        self.say("$ worker tick   (killed with its engine once the case exists)")
        group: dict[str, Any] = {} if sys.platform == "win32" else {"start_new_session": True}
        tick = subprocess.Popen(
            [str(WORKER), "tick"],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **group,
        )
        try:
            end = time.monotonic() + 60
            while not (cases := self.app("asha", "GET", "/cases")):
                assert time.monotonic() < end, "no case was started"
                assert tick.poll() is None, "the tick ended early"
                time.sleep(0.2)
        finally:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(tick.pid)], capture_output=True)
            else:
                os.killpg(tick.pid, 9)
            tick.wait(20)
        case_id = str(cases[0]["case_id"])
        assert not (self.folder / "paperwork.json").exists()
        self.say(f"  killed. The app has case {case_id}; the harness saved nothing about it.")
        assert self.status() == "running"
        self.configure()
        self.say("Waiting for the dead run's lease to end (90 s), then ticking again.")
        time.sleep(92)
        out = self.worker("tick")
        out += self.worker("log", self.task)
        assert "already started" in out
        assert len(self.app("asha", "GET", "/cases")) == 1
        return case_id

    def tell(self) -> None:
        self.title("The task: done only on the office's signed receipt")
        out = self.person("new", json.dumps(GOAL)[1:-1], "--dir", str(self.folder))
        self.task = out.strip().splitlines()[-1]
        self.worker("show", self.task)

        case_id = self.kill_between_tell_and_save()

        self.title("The app needs papers, so the harness asks the person")
        self.case("asha", case_id, lambda c: c["state"] == "NEEDS_INPUT")
        assert "needs you" in self.wake()
        for kind, name in (
            ("PASSBOOK", "passbook.pdf"),
            ("BANK_PROOF", "bank_proof.pdf"),
            ("PHOTO", "photo.jpg"),
        ):
            self.upload("asha", kind, name)

        self.title("The person's approval of the exact claim, in the paperwork app")
        case = self.case("asha", case_id, lambda c: c["state"] == "AWAITING_APPROVAL")
        self.worker("answer", self.task, '"I gave the papers"')
        assert "approval is needed" in self.wake()
        assert self.counts()["FILE"] == 0
        self.say("Nothing is filed: the harness asked and did not approve.")
        self.approve("asha", case)
        first = self.case("asha", case_id, lambda c: c["state"] == "FILED")["filing_id"]
        self.person("pin", self.task, "--citizen", "asha")
        self.wake()
        assert self.counts()["FILE"] == 1
        self.worker("show", self.task)

        self.title("Waiting for the office: the app reminds, the harness waits")
        self.advance(3)
        end = time.monotonic() + 60
        while self.counts()["REMIND"] < 1:
            assert time.monotonic() < end, "no reminder reached the office"
            time.sleep(0.5)
        self.say(f"Office counts: {self.counts()}")
        self.wake()

        self.title("Receipts that must not finish the task")
        other = self.another_case()
        pinned = self.shown()
        claim = json.dumps(pinned)
        assert first in claim
        forged = {
            "decision_id": "dc_forged",
            "filing_id": first,
            "idempotency_key": "forged",
            "payload_hash": case["approval"]["payload_hash"],
            "desk": "SIM_PF_OFFICE",
            "outcome": "ACCEPTED",
            "letter_text": "SIMULATED. Forged.",
            "letter_lang": "en-IN",
            "decided_at": datetime.now(UTC).isoformat(),
            "simulated": True,
        }
        forged["signature"] = Keypair.generate().sign(forged)
        self.offer("a receipt signed with another key", forged, "not by the pinned key")
        self.offer("Ravi's genuine accepted receipt", other, "payload_hash is")

        self.title("The office refuses")
        refused = self.decide(first, "REFUSED")
        flat = {**refused["decision"], "signature": refused["signature"]}
        self.case("asha", case_id, lambda c: c["state"] in ("NEEDS_INPUT", "AWAITING_APPROVAL"))
        self.wake()
        self.offer("the office's genuine refusal", flat, 'outcome is "REFUSED"')
        self.offer(
            "that refusal edited to say ACCEPTED",
            {**flat, "outcome": "ACCEPTED"},
            "not by the pinned key",
        )

        self.title("Correction, a new approval, and the second filing")
        self.upload("asha", "SERVICE_LETTER", "service_letter.pdf")
        case = self.case("asha", case_id, lambda c: c["state"] == "AWAITING_APPROVAL")
        self.worker("answer", self.task, '"I gave the service letter"')
        assert "approval is needed to REFILE" in self.wake()
        assert self.counts()["FILE"] == 2  # Asha's refused one and Ravi's
        self.approve("asha", case)
        second = self.case(
            "asha", case_id, lambda c: c["state"] == "FILED" and c["filing_id"] != first
        )["filing_id"]
        self.person("pin", self.task, "--citizen", "asha")
        self.wake()
        assert self.status() != "done"

        self.title("Acceptance: done on the receipt")
        self.decide(second, "ACCEPTED")
        self.case("asha", case_id, lambda c: c["state"] == "DONE")
        assert self.status() != "done"
        self.say("The app says DONE. The harness has not run its check yet and is not done.")
        self.wake()
        self.worker("show", self.task)
        assert self.status() == "done"
        counts = self.counts()
        self.say(f"Office counts: {counts}")
        # Ravi's one filing and Asha's two, each approved once. The harness was killed once.
        assert counts["FILE"] == 3
        assert len(self.app("asha", "GET", "/cases")) == 1

    def another_case(self) -> dict[str, Any]:
        self.say("Ravi's agent gets his own claim accepted, outside the harness.")
        case_id = self.app("ravi", "POST", "/tell", json={"text": "Get my PF out"})["case_id"]
        self.case("ravi", case_id, lambda c: c["state"] == "NEEDS_INPUT")
        for kind, name in (
            ("PASSBOOK", "passbook.pdf"),
            ("BANK_PROOF", "bank_proof.pdf"),
            ("PHOTO", "photo.jpg"),
        ):
            self.upload("ravi", kind, name)
        self.approve("ravi", self.case("ravi", case_id, lambda c: c["approval"] is not None))
        filing = self.case("ravi", case_id, lambda c: c["state"] == "FILED")["filing_id"]
        self.decide(filing, "ACCEPTED")
        receipt = self.case("ravi", case_id, lambda c: c["state"] == "DONE")["receipt"]
        return {**receipt["decision"], "signature": receipt["signature"]}


def play(transcript: Path | None = None) -> None:
    if not WORKER.exists():
        raise SystemExit("Run `uv sync` in harness/ first.")
    prefix = f"hc01_{os.getpid()}"
    with (
        tempfile.TemporaryDirectory(prefix="hc01-", ignore_cleanup_errors=True) as work,
        Stack(prefix=prefix, parts=("office", "asha", "ravi"), brain="rules", lab=True) as stack,
    ):
        story = Story(stack, Path(work).resolve())
        story.say("HC01: the paperwork app as a task of the harness.")
        story.say("All people, offices and papers are invented and simulated. Offline rules.")
        story.say(f"Run on {datetime.now(UTC):%Y-%m-%d %H:%M} UTC ({sys.platform}).")
        try:
            story.tell()
            story.say("PASSED")
        finally:
            if transcript:
                transcript.parent.mkdir(exist_ok=True)
                transcript.write_text("\n".join(story.lines) + "\n", "utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true", help=f"write {EVIDENCE.name}")
    play(EVIDENCE if parser.parse_args().save else None)
