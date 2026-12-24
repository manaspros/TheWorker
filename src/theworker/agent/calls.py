"""The one phone call that an agent may place: a deadline is near and nothing was answered."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

from theworker.agent import store
from theworker.agent.settings import Settings
from theworker.common import clock
from theworker.common.db import Pool
from theworker.sarvam.client import Sarvam, connect
from theworker.sarvam.errors import NotConfigured, SarvamError
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.voice_agents import (
    ConsentMissing,
    VoiceAccount,
    VoiceAgents,
    require_consent,
)


@dataclass(frozen=True)
class Said:
    """`result` is PLACED, NO_CONSENT, NOT_SET_UP, FAILED or UNKNOWN."""

    result: str
    reason: str | None = None
    attempt_id: str | None = None


@lru_cache(maxsize=1)
def _sarvam() -> Sarvam:
    """One client for the process: each has its own connections to the ledger."""
    return connect()


def _voice(settings: Settings, pool: Pool) -> VoiceAgents:
    """The offline brain means that nothing leaves for Sarvam, and that includes calls."""
    if settings.brain != "sarvam":
        raise NotConfigured("OFFLINE")
    account = VoiceAccount.from_settings(SarvamSettings())
    if account is None:
        raise NotConfigured("VOICE_AGENTS_BLOCKED")
    return VoiceAgents(_sarvam().transport, account, store.Consents(pool))


def about_deadline(settings: Settings, pool: Pool, case_id: str, respond_by: datetime) -> Said:
    """Never raises for a call that was not placed: the case goes on without it."""

    def now() -> datetime:
        with pool.connection() as conn:
            return clock.now(conn)

    consents = store.Consents(pool)
    phone = consents.phone()
    if phone is None:
        return Said("NO_CONSENT", "NO_CONSENT")
    try:
        # Asked here too, so that a missing consent is recorded as that when calls are not set up.
        require_consent(phone, consents, now())
        attempt = _voice(settings, pool).call_about_deadline(phone, case_id, respond_by.date(), now)
    except ConsentMissing as missing:
        return Said("NO_CONSENT", missing.code)
    except NotConfigured as missing:
        return Said("NOT_SET_UP", missing.code)
    except SarvamError as problem:
        return Said("FAILED", problem.code)
    return Said("PLACED", attempt_id=attempt)
