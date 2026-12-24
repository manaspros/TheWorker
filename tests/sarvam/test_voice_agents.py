from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from theworker.common import db
from theworker.sarvam.errors import NotConfigured, ServerFailed, Unreachable
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.voice_agents import ConsentMissing, VoiceAccount, VoiceAgents

from .conftest import KEY, Fake, error, ok, rows

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
AGREED = "+910000000001"  # not a number that can exist
ACCOUNT = VoiceAccount("voice-key", "org", "ws", "app", 1, "conn", "+910000000009")


class Consents:
    def __init__(self, ends: datetime | None) -> None:
        self.ends = ends

    def consent_expiry(self, phone: str) -> datetime | None:
        return self.ends if phone == AGREED else None


def call(
    fake: Fake,
    phone: str = AGREED,
    ends: datetime | None = NOW + timedelta(days=1),
    account: VoiceAccount | None = ACCOUNT,
) -> str:
    agents = VoiceAgents(fake.transport, account, Consents(ends))
    return agents.call_about_deadline(phone, "C-12", date(2027, 1, 5), lambda: NOW)


@pytest.mark.parametrize(
    ("phone", "ends", "code"),
    [
        ("+910000000002", NOW + timedelta(days=1), "NO_CONSENT"),
        (AGREED, None, "NO_CONSENT"),
        (AGREED, NOW, "CONSENT_EXPIRED"),
        (AGREED, NOW - timedelta(seconds=1), "CONSENT_EXPIRED"),
        ("0000000001", NOW + timedelta(days=1), "BAD_NUMBER"),
        (f"{AGREED}\n", NOW + timedelta(days=1), "BAD_NUMBER"),
    ],
)
def test_i04_no_call_without_a_stored_unexpired_consent(
    fake: Fake, pool: db.Pool, phone: str, ends: datetime | None, code: str
) -> None:
    with pytest.raises(ConsentMissing, match=code):
        call(fake, phone, ends)
    assert fake.requests == []
    assert rows(pool) == []


def test_i04_the_gate_comes_before_the_missing_account(fake: Fake) -> None:
    with pytest.raises(ConsentMissing):
        call(fake, ends=None, account=None)
    with pytest.raises(NotConfigured, match="VOICE_AGENTS_BLOCKED"):
        call(fake, account=None)
    assert fake.requests == []


def test_a_consented_call_has_the_documented_shape_and_its_own_key(fake: Fake) -> None:
    fake.replies = [ok({"attempt_id": "at-1"})]
    assert call(fake) == "at-1"
    [request] = fake.requests
    assert request.url.path == "/api/outbounds/v1/orgs/org/workspaces/ws/outbounds"
    assert request.headers["x-api-key"] == "voice-key"
    assert KEY not in str(request.headers)
    sent = json.loads(request.content)
    assert sent["user_config"] == {"user_phone_number": AGREED}
    assert sent["app_config"]["agent_variables"] == {"case_id": "C-12", "respond_by": "2027-01-05"}


@pytest.mark.parametrize("failure", [error(503, "x"), httpx.ReadTimeout("slow")])
def test_a_failed_call_is_never_repeated(fake: Fake, failure: httpx.Response | Exception) -> None:
    fake.replies = [failure]
    with pytest.raises((ServerFailed, Unreachable)):
        call(fake)
    assert len(fake.requests) == 1


def test_calls_are_off_until_every_part_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    def account() -> VoiceAccount | None:
        return VoiceAccount.from_settings(SarvamSettings(_env_file=None))  # type: ignore[call-arg]

    assert account() is None
    parts = {
        "VOICE_AGENTS_API_KEY": "k",
        "VOICE_AGENTS_ORG_ID": "o",
        "VOICE_AGENTS_WORKSPACE_ID": "w",
        "VOICE_AGENTS_APP_ID": "a",
        "VOICE_AGENTS_APP_VERSION": "1",
        "VOICE_AGENTS_CONNECTION_ID": "c",
        "VOICE_AGENTS_NUMBER": "+910000000009",
    }
    for name, value in parts.items():
        monkeypatch.setenv(name, value)
    assert account() is None
    monkeypatch.setenv("TW_VOICE_CALLS", "true")
    assert account() is not None
