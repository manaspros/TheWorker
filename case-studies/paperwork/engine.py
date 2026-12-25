"""One step of a paperwork case, run by the harness as a command engine.

The harness writes its prompt to stdin and reads the last line: NEXT, ASK or CANNOT. A step only
looks at the case, starts it if there is none, or saves the office's receipt. It never approves,
answers or files: the paperwork app has one owner token, so this file keeps the list of routes it
may use.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

STATE = "paperwork.json"
RECEIPT = "receipt.json"
_ALLOWED = re.compile(r"GET /(cases|approvals)|GET /cases/[A-Za-z0-9_]+|POST /tell")
_CLOSED = ("DONE", "CANCELLED")


class Agent:
    """The person's paperwork agent, over its public HTTP API."""

    def __init__(self, local: Path, citizen: str) -> None:
        me = json.loads(local.read_text("utf-8"))["agents"][citizen]
        self.url = me["url"]
        self._token = me["owner_token"]

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        if not _ALLOWED.fullmatch(f"{method} {path}"):
            raise PermissionError(f"the harness may not call {method} {path}")
        request = urllib.request.Request(  # noqa: S310 - the URL is the stack's own
            self.url + path,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        # No proxy: the agent is on this computer.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=15) as response:
            return json.load(response)


def signed_receipt(receipt: dict[str, Any]) -> dict[str, Any]:
    """The office's decision with its own signature beside its fields.

    The office signs the canonical JSON of `decision`, and a ReceiptCheck verifies the canonical
    JSON of the file without `signature`. Those are the same bytes, so nothing is signed again.
    """
    return {**receipt["decision"], "signature": receipt["signature"]}


def write_json(path: Path, value: Any) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", "utf-8")
    os.replace(temp, path)


def goal_of(prompt: str) -> str:
    found = re.search(r"The task:\n(.*?)\n\nIt is done when:", prompt, re.DOTALL)
    if found is None:
        raise ValueError("the harness prompt has no task in it")
    return found[1].strip()


def case_of(agent: Agent, goal: str, pause: float) -> str:
    """The case this workspace follows. A step that died after starting one finds it again."""
    state = Path(STATE)
    if state.exists():
        return str(json.loads(state.read_text("utf-8"))["case_id"])
    for line in agent.call("GET", "/cases"):
        if line["state"] not in _CLOSED:
            case = agent.call("GET", f"/cases/{line['case_id']}")
            if case["heard"] == goal:
                print(f"Found the case {case['case_id']} already started for this request.")
                return str(case["case_id"])
    case_id = str(agent.call("POST", "/tell", {"text": goal})["case_id"])
    print(f"Started the case {case_id}.", flush=True)
    time.sleep(pause)
    return case_id


def one_line(words: str) -> str:
    return " ".join(words.split())[:1900]


def claim_in_words(payload: dict[str, Any]) -> str:
    fields = payload["fields"]
    jobs = ", ".join(
        f"{p['employer_code']} {p['start']} to {p['end']}"
        for p in fields.get("service_periods", [])
    )
    papers = ", ".join(a["kind"] for a in payload["attachments"])
    declared = ", ".join(payload.get("declarations", [])) or "none"
    return (
        f"amount {fields.get('claim_amount')}, jobs [{jobs}], papers [{papers}], "
        f"declarations [{declared}]"
    )


def questions_in_words(questions: list[dict[str, Any]]) -> str:
    words = []
    for q in questions:
        about = q.get("doc") or q.get("field") or q.get("declaration") or ""
        words.append(f"{q['code']} {about}".strip())
    return "; ".join(words)


def step(agent: Agent, case: dict[str, Any], where: str) -> str:
    """What the harness should do next, as the last line of the run."""
    case_id, state, approval = case["case_id"], case["state"], case["approval"]
    if state == "CANCELLED":
        return f"CANNOT: the case {case_id} was cancelled in the paperwork app."
    if state == "DONE" and case["receipt"]:
        write_json(Path(RECEIPT), signed_receipt(case["receipt"]))
        print(f"Saved the office's signed receipt to {RECEIPT}.")
        return (
            "ASK: The office accepted the claim and its receipt is saved. If this task is not "
            "done, the claim you approved is not pinned yet: run person.py pin with this task."
        )
    if state == "AWAITING_APPROVAL" and approval and approval["status"] == "PENDING":
        return "ASK: " + one_line(
            f"Your approval is needed to {approval['action']} case {case_id}: "
            f"{claim_in_words(approval['preview'])}. Read it and approve it in the paperwork app "
            f"({where}, approval {approval['approval_id']}, payload {approval['payload_hash']}, "
            f"expires {approval['expires_at']}). Then run person.py pin with this task."
        )
    if state == "NEEDS_INPUT" and case["questions"]:
        return "ASK: " + one_line(
            f"The paperwork app needs you for case {case_id}: "
            f"{questions_in_words(case['questions'])}. Give it the papers or answers in the app "
            f"({where}), then answer this task."
        )
    if state == "UNCLEAR":
        return f"ASK: It is not clear whether case {case_id} reached the office. See {where}."
    if state == "FILED":
        return f"NEXT: 1 d filed as {case['filing_id']}, waiting for the office's decision."
    return f"NEXT: 1 m the paperwork app is working on the case ({state})."


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", type=Path, required=True, help="the stack's var/local.json")
    parser.add_argument("--citizen", required=True)
    parser.add_argument("--web", help="the paperwork web page, named when you are asked")
    parser.add_argument(
        "--lab-pause-after-tell", type=float, default=0, help="for the kill test only"
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    goal = goal_of(sys.stdin.buffer.read().decode("utf-8"))
    agent = Agent(args.local, args.citizen)
    try:
        case_id = case_of(agent, goal, args.lab_pause_after_tell)
        case = agent.call("GET", f"/cases/{case_id}")
    except urllib.error.HTTPError as error:
        print(f"The paperwork app answered {error.code}: {error.read().decode()[:300]}")
        return 1
    except urllib.error.URLError as error:
        print(f"The paperwork app at {agent.url} did not answer ({error.reason}). Start it.")
        return 1
    # Changes only when the case does, so the harness sees whether a step got anywhere.
    write_json(
        Path(STATE),
        {
            "case_id": case_id,
            "state": case["state"],
            "filing_id": case["filing_id"],
            "approval_id": (case["approval"] or {}).get("approval_id"),
            "questions": [q["question_id"] for q in case["questions"]],
        },
    )
    print(f"Case {case_id} is {case['state']}.")
    print(step(agent, case, args.web or f"{agent.url}/cases/{case_id}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
