"""The two things only the person does in the harness. Run with the harness's Python.

new  creates the task. Its done contract is one ReceiptCheck with the office's public key pinned.
     The claim is not written yet, so no receipt can pass.
pin  run after approving in the paperwork app. It binds the receipt to the claim you approved
     and to the filing that carried it. The harness's engine cannot do this.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from engine import RECEIPT, STATE, Agent
from theworker_harness.core import tasks
from theworker_harness.home import Home
from theworker_harness.types import Contract, Limits, ReceiptCheck

NOT_APPROVED = "nothing approved yet"
_SENDS = ("FILE", "REFILE", "AMEND")


def contract(office_key: str, desk: str, **claim: str) -> Contract:
    fields: dict[str, str | bool | int | None] = {
        "outcome": "ACCEPTED",
        "desk": desk,
        "payload_hash": NOT_APPROVED,
        **claim,
    }
    return Contract(checks=[ReceiptCheck(path=RECEIPT, public_key=office_key, fields=fields)])


def new(args: argparse.Namespace, home: Home) -> None:
    office = json.loads(args.local.read_text("utf-8"))["office"]
    args.dir = args.dir.expanduser()
    args.dir.mkdir(parents=True, exist_ok=True)
    task_id = tasks.create(
        home,
        home.owner,
        args.goal,
        args.dir,
        engine="paperwork",
        access="workspace_write",
        contract=contract(office["public_key"], args.desk),
        # An office takes days. A step that finds no change is normal here, so allow many.
        limits=Limits(max_attempts=100, max_no_progress=30),
    )
    print(task_id)


def approved_claim(agent: Agent, case_id: str, wait_s: float) -> dict[str, str]:
    """The payload hash you approved last, and the filing that carried it."""
    until = time.monotonic() + wait_s
    while True:
        mine = [
            a
            for a in agent.call("GET", "/approvals")
            if a.get("case_id") == case_id and a["action"] in _SENDS
        ]
        if any(a["status"] == "PENDING" for a in mine):
            raise SystemExit("An approval is waiting for you. Approve it in the app, then pin.")
        done = next((a for a in mine if a["status"] in ("GRANTED", "CONSUMED")), None)
        if done is None:
            raise SystemExit(f"You have not approved anything for case {case_id}.")
        sent = [
            e["data"]
            for e in agent.call("GET", f"/cases/{case_id}")["timeline"]
            if e["code"] == "FILED" and e["data"]["payload_hash"] == done["payload_hash"]
        ]
        if sent:
            return {"payload_hash": done["payload_hash"], "filing_id": sent[-1]["filing_id"]}
        if time.monotonic() > until:
            raise SystemExit("It is approved but the office has not got it yet. Pin again soon.")
        time.sleep(0.5)


def pin(args: argparse.Namespace, home: Home) -> None:
    task = tasks.get(home, home.owner, args.task)
    check: Any = task.contract.checks[0]
    case_id = json.loads((task.workspace / STATE).read_text("utf-8"))["case_id"]
    claim = approved_claim(Agent(args.local, args.citizen), case_id, args.wait)
    tasks.set_contract(
        home, home.owner, task.id, contract(check.public_key, check.fields["desk"], **claim)
    )
    print(f"Pinned: payload {claim['payload_hash']}, filing {claim['filing_id']}.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, help="the harness data folder")
    commands = parser.add_subparsers(required=True)
    one = commands.add_parser("new")
    one.add_argument("goal")
    one.add_argument("--dir", type=Path, required=True, help="a folder for this task")
    one.add_argument("--desk", default="SIM_PF_OFFICE")
    one.set_defaults(run=new)
    two = commands.add_parser("pin")
    two.add_argument("task")
    two.add_argument("--citizen", required=True)
    two.add_argument("--wait", type=float, default=30)
    two.set_defaults(run=pin)
    for command in (one, two):
        command.add_argument("--local", type=Path, required=True, help="the stack's var/local.json")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    args.run(args, Home.open(args.home))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
