"""Voice Agents: a phone call, only to a number whose owner has agreed to it (I04).

Docs: api-reference/instant-outbound/create. Blocked until the owner has done the console steps in
docs/research/sarvam.md; until then this code has only met recorded shapes.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from theworker.sarvam import prices
from theworker.sarvam.errors import BadReply, NotConfigured, SarvamError
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.transport import VOICE, Bill, Transport

_PHONE = re.compile(r"\+[1-9][0-9]{7,14}")
_LONGEST_CALL_MINUTES = 5  # what we reserve; the docs give no way to set it on the call


class ConsentMissing(SarvamError):
    """No stored, unexpired consent for exactly this number. Nothing was sent."""


class ConsentStore(Protocol):
    def consent_expiry(self, phone: str) -> datetime | None:
        """When the consent for exactly this number ends. None if there is none or it was
        withdrawn."""
        ...


@dataclass(frozen=True)
class VoiceAccount:
    key: str = field(repr=False)
    org_id: str
    workspace_id: str
    app_id: str
    app_version: int
    connection_id: str
    number: str

    @classmethod
    def from_settings(cls, s: SarvamSettings) -> VoiceAccount | None:
        """None if calls are switched off or any part is missing."""
        key = s.voice_agents_api_key.get_secret_value() if s.voice_agents_api_key else ""
        account = cls(
            key,
            s.voice_agents_org_id,
            s.voice_agents_workspace_id,
            s.voice_agents_app_id,
            s.voice_agents_app_version,
            s.voice_agents_connection_id,
            s.voice_agents_number,
        )
        return account if s.tw_voice_calls and all(vars(account).values()) else None


def require_consent(phone: str, consents: ConsentStore, now: datetime) -> None:
    if not _PHONE.fullmatch(phone):
        raise ConsentMissing("BAD_NUMBER")
    expiry = consents.consent_expiry(phone)
    if expiry is None:
        raise ConsentMissing("NO_CONSENT")
    if expiry <= now:
        raise ConsentMissing("CONSENT_EXPIRED")


class VoiceAgents:
    def __init__(
        self, transport: Transport, account: VoiceAccount | None, consents: ConsentStore
    ) -> None:
        self._transport = transport
        self._account = account
        self._consents = consents

    def call_about_deadline(
        self, phone: str, case_id: str, respond_by: date, now: Callable[[], datetime]
    ) -> str:
        """Returns the attempt ID. `now` is the agent's own clock.

        A failure is never tried again. No idempotency key is documented, so a second request
        could ring the person twice.
        """
        require_consent(phone, self._consents, now())
        account = self._account
        if account is None:
            raise NotConfigured("VOICE_AGENTS_BLOCKED")
        most = _LONGEST_CALL_MINUTES * (
            prices.VOICE_AGENT_PER_MINUTE + 2 * prices.VOICE_LINE_PER_HALF_MINUTE
        )
        reply = self._transport.paid(
            # The length of the call is not known yet, so the whole reservation is kept.
            Bill("voice_agents", "voice-agent", "DEADLINE_CALL", most, lambda _: most),
            "POST",
            f"{VOICE}/outbounds/v1/orgs/{account.org_id}/workspaces/{account.workspace_id}"
            "/outbounds",
            tries=1,
            headers={"X-API-Key": account.key},
            json={
                "app_config": {
                    "app_id": account.app_id,
                    "app_version": account.app_version,
                    "connection_config": {
                        "connection_id": account.connection_id,
                        "agent_phone_number": account.number,
                    },
                    "agent_variables": {"case_id": case_id, "respond_by": respond_by.isoformat()},
                    "app_overrides": {"initial_language_name": "Hindi"},
                },
                "user_config": {"user_phone_number": phone},
            },
        )
        attempt = reply.body.get("attempt_id")
        if not isinstance(attempt, str) or not attempt:
            raise BadReply("NO_ATTEMPT", status=reply.status, request_id=reply.request_id)
        return attempt
