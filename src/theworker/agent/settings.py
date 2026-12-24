"""Everything the agent is told from outside, read once at start."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta

from theworker.common.signing import Keypair

APPROVAL_LIFE = timedelta(hours=24)
FOLLOW_UP_DAYS = (3, 7)
MAX_UPLOAD = 10 * 1024 * 1024


@dataclass(frozen=True)
class Peer:
    url: str
    public_key: str


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    citizen: str
    owner_token: str = field(repr=False)
    key: Keypair = field(repr=False)
    office_url: str
    office_token: str = field(repr=False)
    office_public_key: str
    peers: Mapping[str, Peer]
    brain: str = "rules"
    lab: bool = False
    # Lets a hosted agent propose moves on a draft. It costs far more than a direct call.
    managed_agents: bool = False
    http_timeout: float = 4.0
    lease_seconds: float = 15.0
    # A step that asks a model may be slow; it takes a longer lease before it starts.
    slow_lease_seconds: float = 180.0
    poll_seconds: float = 2.0
    retry_seconds: float = 1.0

    def __post_init__(self) -> None:
        # A lease that ends during a request would hand a healthy worker's case to another. The
        # third part is for the database work around it.
        if self.http_timeout * 3 >= self.lease_seconds:
            raise ValueError("the lease must outlast a whole request")

    @property
    def request_seconds(self) -> float:
        """The longest that one request may take, from connecting to the last byte of the reply."""
        return self.http_timeout * 2

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Settings:
        peers = json.loads(env.get("TW_PEERS") or "{}")
        return cls(
            database_url=env["TW_DATABASE_URL"],
            citizen=env["TW_CITIZEN"],
            owner_token=env["TW_OWNER_TOKEN"],
            key=Keypair.from_secret(env["TW_SIGNING_SECRET"]),
            office_url=env.get("TW_OFFICE_URL", "http://127.0.0.1:8100").rstrip("/"),
            office_token=env["TW_OFFICE_TOKEN"],
            office_public_key=env["TW_OFFICE_PUBLIC_KEY"],
            peers={n: Peer(p["url"].rstrip("/"), p["public_key"]) for n, p in peers.items()},
            brain=env.get("TW_BRAIN", "rules"),
            lab=env.get("TW_LAB") == "1",
            managed_agents=env.get("TW_MANAGED_AGENTS", "").lower() in ("1", "true"),
            http_timeout=float(env.get("TW_HTTP_TIMEOUT", "4")),
            lease_seconds=float(env.get("TW_LEASE_SECONDS", "15")),
            poll_seconds=float(env.get("TW_POLL_SECONDS", "2")),
            retry_seconds=float(env.get("TW_RETRY_SECONDS", "1")),
        )
