"""Transcripts of Claude Code: one JSON record a line, for a session or one of its agents.

Seen with 2.1.226 and 2.1.348 to 2.1.358. Records that hold no talk (settings, titles, costs) come
and go with versions, so an unknown one is passed over. An unknown form of the talk itself is not.
"""

from __future__ import annotations

import re
from collections.abc import Set
from pathlib import Path
from typing import Any

from ..context.record import Builder
from .form import CannotRead, Found, parsed, when, whole_lines, words

WHOSE = "Claude Code"
_SILENT = {
    "thinking",
    "redacted_thinking",
    "image",
    "document",
    "fallback",
    "container_upload",
}
# Records about the talk that repeat a part of it under the same names.
_COPIES = {"system", "api-request-blob"}
# Talk that nobody typed: results of background work, and what the program adds by itself.
_NOT_TOLD = {"task-notification", "auto-continuation"}
_ADDED = re.compile(r"<system-reminder>.*?(?:</system-reminder>|\Z)", re.DOTALL)
_PRINTED = ("<local-command-", "<bash-stdout>", "<bash-stderr>", "<task-notification>")
_OURS = "mcp__worker-ask__"  # the tools of a run of ours can be those of a connected service
_MARK = "marker_only_not_a_tool_call"  # says that a service is connected, and not that it was used
_NOTED = "ReadMcpResourceTool"  # stands in the notes of sessions that never called it
# Tools that use no account at another service. Any other one counts as one that does, so a new tool
# keeps words back until it is known here. The web is read without an account.
_NAMES = """
    Agent AskUserQuestion Bash BashOutput CronCreate CronDelete CronList Edit EnterPlanMode
    EnterWorktree ExitPlanMode ExitWorktree Glob Grep KillBash KillShell LS LSP ListAgents Monitor
    MultiEdit NotebookEdit NotebookRead PowerShell Read ScheduleWakeup SendMessage
    StructuredOutput Task TaskCreate TaskGet TaskList TaskOutput TaskStop TaskUpdate
    TodoRead TodoWrite ToolSearch WebFetch WebSearch Workflow Write web_fetch web_search
"""
_LOCAL = frozenset(_NAMES.split())
_SKILLS = {"Skill": "skill", "SlashCommand": "command"}  # local or not, as their name says
_COMMAND = re.compile(r"<command-name>\s*(.*?)\s*(?:</command-name>|\Z)", re.DOTALL)
# Who wrote a message: the person, the agent that this one works for, or the program. Another
# session writes as "peer", as does an agent that this session started, which has a task here.
_WRITERS = {"human", "coordinator", *_NOT_TOLD}
_HINTS = (b"tool_use", b"tools-used", b"mcp_", b'"origin"', b"command-name")  # for `Services`


def read(path: Path) -> Found:
    """What `Services` says about it and its agents is not in it."""
    made, folders, seen = Builder(), set[str](), set[str]()
    version, talk = None, False
    for line in whole_lines(path):
        record = parsed(line)
        if record is None:
            raise CannotRead(WHOSE, version)
        version = record["version"] if isinstance(record.get("version"), str) else version
        if isinstance(record.get("cwd"), str):
            folders.add(record["cwd"])
        id_ = record.get("uuid")
        if isinstance(id_, str):
            if id_ in seen:  # a session that was taken up again repeats what was before
                continue
            seen.add(id_)
        type_ = record.get("type")
        if type_ in ("user", "assistant"):
            talk = True
            _talk(made, record, version)
        elif type_ == "attachment":
            _queued(made, record)
        elif not isinstance(type_, str) or (type_ not in _COPIES and "message" in record):
            raise CannotRead(WHOSE, version)
    if not talk:
        raise CannotRead(WHOSE, version)
    return Found(made.record(), folders, version)


class Services:
    """Whether something of a connected service came into a session or one of its agents. What is
    not known to be local counts, and so does a line that cannot be read."""

    def __init__(self, plugins: Set[str], agents: Set[str]) -> None:
        self._plugins = plugins  # the names of those that the person installed
        self._agents = agents  # the ids of those whose files are looked at too
        self._seen = False
        self._noted, self._called = set[str](), set[str]()

    def look(self, path: Path) -> None:
        for line in whole_lines(path):
            if self._seen:
                return
            if any(hint in line for hint in _HINTS):
                record = parsed(line)
                self._seen = record is None or self._foreign(record)

    @property
    def used(self) -> bool:
        """One name stands in the notes of sessions that never called it. That there is no such call
        is believed only if the files hold the calls of the other tools in the notes. A file that
        the person names is read without a call. Of a skill, only the call says which one it was."""
        others = self._noted - {_NOTED, "Read"}
        doubt = _NOTED in self._noted and (not others or not others <= self._called)
        return self._seen or doubt or not (self._noted & {*_SKILLS}) <= self._called

    def _foreign(self, record: dict[str, Any]) -> bool:
        type_ = record.get("type")
        if type_ == "tools-used":
            return self._notes(record.get("tools"))
        if type_ == "attachment":
            note = record.get("attachment")
            return isinstance(note, dict) and (
                "mcp_resource" in str(note.get("type")) or self._elsewhere(note)
            )
        if type_ not in ("user", "assistant"):
            return False
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
        return self._elsewhere(record) or any(self._block(b) for b in blocks if isinstance(b, dict))

    def _notes(self, names: object) -> bool:
        if not isinstance(names, list):
            return True
        for name in names:
            if isinstance(name, str) and name.split("__")[2:] == [_MARK]:
                continue
            if name != _NOTED and name not in _SKILLS and _is_service(name):
                return True
            self._noted.add(name)
        return False

    def _block(self, block: dict[str, Any]) -> bool:
        if not str(block.get("type")).endswith("tool_use"):
            return any(self._not_local(name) for name in _COMMAND.findall(str(block.get("text"))))
        name, given = block.get("name"), block.get("input")
        if name in _SKILLS:
            self._called.add(name)
            return self._not_local(given.get(_SKILLS[name]) if isinstance(given, dict) else None)
        if _is_service(name):
            return True
        self._called.add(str(name))
        return False

    def _not_local(self, skill: object) -> bool:
        """A skill of the person's own folders has a plain name. One of a plugin or of a connected
        service begins with the name of that."""
        name = (
            skill.split()[0].removeprefix("/") if isinstance(skill, str) and skill.strip() else ""
        )
        owner, colon, _ = name.partition(":")
        return not name or name.startswith("mcp__") or bool(colon and owner not in self._plugins)

    def _elsewhere(self, message: dict[str, Any]) -> bool:
        """Whether another session wrote this, or an agent of one. What that one used is not known
        here."""
        origin = message.get("origin")
        if origin is None:
            return False
        if not isinstance(origin, dict):
            return True
        kind, sender = origin.get("kind"), origin.get("senderTaskId")
        own = kind == "peer" and isinstance(sender, str) and sender in self._agents
        return not own and kind not in _WRITERS


def _is_service(name: object) -> bool:
    return not isinstance(name, str) or not (name in _LOCAL or name.startswith(_OURS))


def _talk(made: Builder, record: dict[str, Any], version: str | None) -> None:
    message, at = record.get("message"), when(record)
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str | list):
        raise CannotRead(WHOSE, version)
    if record.get("isApiErrorMessage"):
        return
    mine = record["type"] == "assistant"
    told = not (record.get("isMeta") or record.get("isCompactSummary") or _origin(record))
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    for block in content:
        type_ = block.get("type") if isinstance(block, dict) else None
        if type_ == "text" and isinstance(block.get("text"), str):
            if mine:
                made.said(block["text"], at)
            elif told:
                _told(made, block["text"], at)
        elif type_ in ("tool_use", "server_tool_use"):
            given = block.get("input")
            name = str(block.get("name"))
            made.started(str(block.get("id")), name, given if isinstance(given, dict) else {}, at)
        elif isinstance(type_, str) and type_.endswith("tool_result"):
            made.finished(str(block.get("tool_use_id")), at, not block.get("is_error"))
        elif type_ not in _SILENT:
            raise CannotRead(WHOSE, version)


def _queued(made: Builder, record: dict[str, Any]) -> None:
    """A message that came while the agent was at work."""
    note = record.get("attachment")
    if isinstance(note, dict) and note.get("type") == "queued_command" and not _origin(note):
        _told(made, words(note.get("prompt")), when(record))


def _origin(record: dict[str, Any]) -> bool:
    origin = record.get("origin")
    return isinstance(origin, dict) and origin.get("kind") in _NOT_TOLD


def _told(made: Builder, text: str, at: Any) -> None:
    text = _ADDED.sub("", text).strip()
    if text and not text.startswith(_PRINTED):
        made.told(text, at)
