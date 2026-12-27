"""Made-up session files, in the forms that Claude Code 2.1 and Codex 0.180 write."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

START = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
CLAUDE_ID = "11111111-2222-4333-8444-555555555555"
AGENT_ID = "a0b1c2d3e4f5a6b7c"
CODEX_ID = "01999999-aaaa-7bbb-8ccc-dddddddddddd"


def lines(records: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(r) + "\n" for r in records)


class Claude:
    """One transcript. Each call adds a record, one second later."""

    def __init__(self, cwd: Path, session: str = CLAUDE_ID, agent: str | None = None) -> None:
        self.cwd, self.session, self.agent = cwd, session, agent
        self.records: list[dict[str, Any]] = [{"type": "mode", "mode": "normal"}]
        self._calls = 0

    def _add(self, type_: str, **more: Any) -> dict[str, Any]:
        number = len(self.records)
        record = {
            "type": type_,
            "uuid": f"u{number}-{self.session}-{self.agent}",
            "timestamp": (START + timedelta(seconds=number)).isoformat().replace("+00:00", "Z"),
            "cwd": str(self.cwd),
            "sessionId": self.session,
            "version": "2.1.358",
            "isSidechain": self.agent is not None,
            **({"agentId": self.agent} if self.agent else {}),
            **more,
        }
        self.records.append(record)
        return record

    def person(self, text: str, **more: Any) -> None:
        self._add("user", message={"role": "user", "content": text}, **more)

    def queued(self, text: str, origin: str) -> None:
        self._add(
            "attachment",
            attachment={"type": "queued_command", "prompt": text, "origin": {"kind": origin}},
        )

    def attached(self, type_: str, **more: Any) -> None:
        self._add("attachment", attachment={"type": type_, **more})

    def says(self, text: str, thinking: str = "") -> None:
        blocks: list[dict[str, Any]] = [{"type": "text", "text": text}]
        if thinking:
            blocks.insert(0, {"type": "thinking", "thinking": thinking, "signature": "x"})
        self._add("assistant", message={"role": "assistant", "content": blocks})

    def calls(self, name: str, given: dict[str, Any], out: str | None = "ok") -> None:
        """`out=None`: the call has not ended."""
        self._calls += 1
        id_ = f"toolu_{self._calls}"
        block = {"type": "tool_use", "id": id_, "name": name, "input": given}
        self._add("assistant", message={"role": "assistant", "content": [block]})
        if out is not None:
            result = {"type": "tool_result", "tool_use_id": id_, "content": out}
            self._add("user", message={"role": "user", "content": [result]})

    def write(self, root: Path) -> Path:
        """`root` stands for `~/.claude`."""
        folder = root / "projects" / "C--made-up"
        path = folder / f"{self.session}.jsonl"
        if self.agent:
            path = folder / self.session / "subagents" / f"agent-{self.agent}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(lines(self.records), "utf-8")
        return path

    def meta(self, root: Path, description: str) -> None:
        path = self.write(root)
        meta = {"agentType": "general-purpose", "description": description, "spawnDepth": 1}
        path.with_name(f"agent-{self.agent}.meta.json").write_text(json.dumps(meta), "utf-8")

    def live(self, root: Path, name: str, status: str = "busy", pid: int = 4242) -> None:
        folder = root / "sessions"
        folder.mkdir(parents=True, exist_ok=True)
        state = {"pid": pid, "sessionId": self.session, "cwd": str(self.cwd), "name": name}
        (folder / f"{pid}.json").write_text(json.dumps(state | {"status": status}), "utf-8")
        (folder / f"{pid}.key").write_text("never read this", "utf-8")


class Codex:
    def __init__(self, cwd: Path, session: str = CODEX_ID, version: str = "0.180.0") -> None:
        self.cwd, self.session = cwd, session
        self.records: list[dict[str, Any]] = []
        self._items = 0
        self.add(
            "session_meta",
            id=session,
            session_id=session,
            cwd=str(cwd),
            cli_version=version,
            source="cli",
        )

    def add(self, type_: str, **payload: Any) -> None:
        number = len(self.records)
        at = (START + timedelta(seconds=number)).isoformat().replace("+00:00", "Z")
        self.records.append({"timestamp": at, "type": type_, "ordinal": number, "payload": payload})

    def item(self, type_: str, **item: Any) -> None:
        self._items += 1
        self.add(
            "event_msg",
            type="item_completed",
            thread_id=self.session,
            turn_id="t1",
            item={"type": type_, "id": f"item_{self._items}", **item},
        )

    def person(self, text: str) -> None:
        self.item("UserMessage", content=[{"type": "text", "text": text}])

    def says(self, text: str) -> None:
        self.item("AgentMessage", content=[{"type": "Text", "text": text}], phase="final")

    def runs(self, *command: str) -> None:
        self.item(
            "CommandExecution",
            command=list(command),
            cwd=str(self.cwd),
            status="completed",
            exit_code=0,
            aggregated_output="what it printed",
        )

    def changes(self, path: Path) -> None:
        self.item(
            "FileChange",
            changes={str(path): {"type": "update", "unified_diff": "secret diff"}},
            status="completed",
        )

    def write(self, root: Path) -> Path:
        """`root` stands for `~/.codex`."""
        path = root / "sessions" / "2027" / "01" / "04"
        path.mkdir(parents=True, exist_ok=True)
        path /= f"rollout-2027-01-04T09-00-00-{self.session}.jsonl"
        path.write_text(lines(self.records), "utf-8")
        return path


def repository(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    return folder
