"""Shared types. Every module imports these; none redefines them."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

Access = Literal["read_only", "workspace_write", "full"]
TaskStatus = Literal[
    "running", "waiting_wake", "waiting_on", "done", "failed", "cancelled", "expired"
]
WaitingKind = Literal["person", "approval", "budget", "event", "subtasks", "connection", "engine"]
WakeKind = Literal["start", "retry", "proposed", "schedule", "check_back", "event", "manual"]
RunStatus = Literal["running", "ok", "error", "cancelled", "timeout", "lost"]
SkillStatus = Literal["draft", "candidate", "supported", "suspended", "expired", "revoked"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Done contracts -------------------------------------------------------------------------------


class CommandCheck(Model):
    """Passes when the command exits with `expect_exit`. Runs without a shell."""

    kind: Literal["command"] = "command"
    argv: list[str] = Field(min_length=1)
    expect_exit: int = 0
    timeout_s: float = Field(default=300, gt=0, le=3600)


class FileCheck(Model):
    """Passes when the workspace file exists and, if given, contains the text."""

    kind: Literal["file"] = "file"
    path: str
    contains: str | None = None


class HttpCheck(Model):
    """Passes when a GET returns `status` and, if given, `json_equals` (dotted path to value)."""

    kind: Literal["http"] = "http"
    url: str
    status: int = 200
    json_equals: dict[str, str | bool | int | None] = Field(default_factory=dict)
    timeout_s: float = Field(default=20, gt=0, le=120)


class ReceiptCheck(Model):
    """Passes when the JSON file carries a valid Ed25519 signature by the pinned key and the
    expected fields. The signature covers the RFC 8785 form of the object without `signature`."""

    kind: Literal["receipt"] = "receipt"
    path: str
    public_key: str
    fields: dict[str, str | bool | int | None] = Field(default_factory=dict)


class PersonCheck(Model):
    """Passes only when the task's owner says so in the CLI or the web page."""

    kind: Literal["person"] = "person"
    question: str = "Is this done?"


Check = Annotated[
    CommandCheck | FileCheck | HttpCheck | ReceiptCheck | PersonCheck, Field(discriminator="kind")
]


def _person_decides() -> list[Check]:
    return [PersonCheck()]


class Contract(Model):
    checks: list[Check] = Field(default_factory=_person_decides, min_length=1)
    # Workspace glob -> hashes recorded when the person set the contract. A change fails the proof.
    protected: dict[str, dict[str, str]] = Field(default_factory=dict)


class CheckResult(Model):
    kind: str
    status: Literal["pass", "fail", "error", "needs_person", "tampered"]
    detail: str  # short, safe to show and to give to the next run


class Limits(Model):
    max_attempts: int = Field(default=12, ge=1)
    max_no_progress: int = Field(default=3, ge=1)
    run_timeout_s: float = Field(default=1800, gt=0)
    max_turns: int = Field(default=60, ge=1)
    max_tokens: int | None = None
    max_microusd: int | None = None
    min_wait_s: int = Field(default=60, ge=1)
    max_wait_s: int = Field(default=7 * 24 * 3600, ge=60)
    expires_at: datetime | None = None
    # For a repeating task: over all its occurrences of a day, in its own time zone.
    day_tokens: int | None = None
    day_microusd: int | None = None


# --- Watches: code looks, an engine starts only on a change ---------------------------------------


class FilesLook(Model):
    """Changed when the bytes of these files, or of their lines that match, are different."""

    kind: Literal["files"] = "files"
    patterns: list[str] = Field(min_length=1)
    lines: str | None = None  # an expression for the lines that count


class HttpLook(Model):
    """Changed when a GET gives another body, or another value at `value` (dotted path)."""

    kind: Literal["http"] = "http"
    url: str
    value: str | None = None


class CommandLook(Model):
    """Changed when the exit code or the output is different. Only on the person's own computer."""

    kind: Literal["command"] = "command"
    argv: list[str] = Field(min_length=1)
    timeout_s: float = Field(default=60, gt=0, le=600)


class ChecksLook(Model):
    """There is work when the task's own checks do not pass."""

    kind: Literal["checks"] = "checks"


Look = Annotated[FilesLook | HttpLook | CommandLook | ChecksLook, Field(discriminator="kind")]


# --- Engines --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    cached_tokens: int = 0  # part of input_tokens
    output_tokens: int = 0
    known: bool = True  # False: the engine gave no count, and the zeros are not a measurement


@dataclass(frozen=True)
class Started:
    session_id: str | None
    model: str | None = None


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolStarted:
    id: str
    name: str
    input: Mapping[str, Any]


@dataclass(frozen=True)
class ToolFinished:
    id: str
    ok: bool
    output: str  # shortened for display


@dataclass(frozen=True)
class Note:
    """Anything worth showing that is not text or a tool: a cut, a rate limit, an unknown event."""

    kind: str
    data: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Finished:
    """Exactly one per run, last. Usage is for this run only."""

    status: Literal["ok", "error", "cancelled", "timeout"]
    text: str
    usage: Usage = Usage()
    cost_microusd: int | None = None
    exit_code: int | None = None
    error: str | None = None
    # Why the provider would not answer, and until when if it said so. Pauses the engine for all.
    stopped: Literal["down", "limited", "money", "key"] | None = None
    retry_at: datetime | None = None
    over_memory: bool = False  # ended because the engine and what it started used too much
    peak_mb: int | None = None  # the most memory seen, if the engine is a program and was looked at


EngineEvent = Started | TextDelta | ToolStarted | ToolFinished | Note | Finished


@dataclass(frozen=True)
class Capabilities:
    name: str
    available: bool
    version: str | None = None
    detail: str = ""  # why it is unavailable, or how it is logged in
    resume: bool = False
    tools: bool = False  # can call harness tools
    local_only: bool = True  # refused in hosted mode (R11)


@dataclass(frozen=True)
class RunRequest:
    run_id: str
    prompt: str
    cwd: Path
    access: Access
    model: str | None = None
    session_id: str | None = None  # resume this engine session
    system: str = ""
    max_turns: int = 60
    timeout_s: float = 1800
    max_microusd: int | None = None
    max_tokens: int | None = None  # input and output together; the built-in loop keeps it
    # Commands of the done contract. An engine that may write may also run exactly these.
    allow_commands: tuple[tuple[str, ...], ...] = ()
    # Set for engines that reach harness tools through `worker mcp`.
    tool_env: Mapping[str, str] = field(default_factory=dict)
    # Given to command engines as environment variables, so that they need not read the prompt.
    task_id: str | None = None
    goal: str = ""  # the person's own words


class Engine(Protocol):
    name: str

    def probe(self) -> Capabilities: ...

    def run(self, request: RunRequest) -> AsyncIterator[EngineEvent]:
        """Yield events. Closing the iterator or cancelling the task kills all child processes."""
        ...


def too_dear(microusd: int) -> str:
    """Why a reader is not started. Small amounts are shown whole."""
    usd = f"{microusd / 1_000_000:.6f}".rstrip("0")
    return f"It could cost more than ${usd}, which is all that it may."


class Reader(Protocol):
    """A model that answers from what it is given. It has no tools, and it keeps no conversation."""

    @property
    def engine(self) -> str: ...

    @property
    def name(self) -> str | None:
        """As the settings call the model. Whose computers it runs on follows from it."""
        ...

    @property
    def model(self) -> str:
        """For display."""
        ...

    def refuses(self, tokens: int, max_microusd: int, *, known_cost: bool) -> str | None:
        """Why it should not be given a request of so many tokens at the most, or None. If its
        longest answer to that could cost more than the limit, it must not start."""
        ...

    async def read(
        self, system: str, prompt: str, *, timeout_s: float, max_microusd: int
    ) -> Finished: ...


@dataclass(frozen=True)
class Past:
    """A run of ours. A copy of its agent would start from the conversation of that run."""

    run_id: str
    session_id: str
    owner: str
    cwd: Path
    access: Access
    version: str  # of the engine, then and now
    asked: str | None = None  # the model that the run was told to use


@dataclass(frozen=True)
class Copied:
    finished: Finished
    cached: int | None  # tokens of its first request that the provider had kept; None: not known
    ran: tuple[str, ...] = ()  # tools that ran in spite of everything


class Copy(Protocol):
    """An agent once more, from the same conversation, for one question. It changes nothing of the
    first one, and no tool of it runs."""

    @property
    def engine(self) -> str: ...

    @property
    def model(self) -> str: ...

    @property
    def kept(self) -> int:
        """Tokens of the agent's last request, which its provider keeps for `kept_s`."""
        ...

    @property
    def kept_s(self) -> float: ...

    def cost(self, tokens: int) -> tuple[int, int] | None:
        """What a question of so many tokens will cost if the provider kept the conversation, and
        what it can cost at the most. None: no price is known."""
        ...

    def most_tokens(self, tokens: int) -> int: ...

    async def ask(self, prompt: str, *, timeout_s: float, max_microusd: int) -> Copied: ...


# --- Harness tools (the same set for the native loop and for `worker mcp`) ------------------------


@dataclass(frozen=True)
class ToolContext:
    run_id: str
    owner: str
    workspace: Path
    access: Access
    task_id: str | None = None
    chat_id: str | None = None

    @property
    def scope(self) -> str:
        return self.task_id or self.chat_id or self.run_id


@dataclass(frozen=True)
class ToolSpec:
    """`effect`: 'read' may be cut from the conversation, 'write' and 'control' may not."""

    name: str
    description: str
    schema: Mapping[str, Any]
    effect: Literal["read", "write", "control"]
    handler: Callable[[ToolContext, Mapping[str, Any]], str]


class ToolError(Exception):
    """Shown to the engine as a failed tool call."""


# --- Context --------------------------------------------------------------------------------------


class Evidence(Model):
    path: str  # relative to the workspace, forward slashes
    start: int = Field(ge=1)
    end: int = Field(ge=1)
    quote: str = Field(min_length=1)
    file_sha256: str


class Finding(Model):
    id: str
    question: str
    answer: str
    status: Literal["found", "absent", "unsure"]
    evidence: list[Evidence]
    searched: list[str]
    blob_ids: list[str] = Field(default_factory=list)
    stale: bool = False  # computed when read


# --- Reward ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ArmCount:
    arm: str
    passed: int
    failed: int
    known_cost_microusd: int
    unknown_cost_runs: int
    tokens: int


@dataclass(frozen=True)
class Choice:
    engine: str
    reason: str  # one plain sentence
    counts: tuple[ArmCount, ...]
