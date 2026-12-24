"""The live script itself is not run here. These are the guards around what it writes."""

from __future__ import annotations

import importlib.util
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest

from theworker.common import db
from theworker.sarvam.settings import SarvamSettings
from theworker.sarvam.transport import Transport

from .conftest import Fake, error, ok

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "sarvam_live.py"


@pytest.fixture(scope="module")
def live() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sarvam_live", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["sarvam_live"] = module
    spec.loader.exec_module(module)
    return module


def _run(live: ModuleType, fake: Fake, pool: db.Pool) -> tuple[object, Transport]:
    ledger = live.RunLedger(pool)
    transport = Transport("k", ledger, http=fake.transport._http, sleep=lambda _: None)
    return live.run(transport, ledger, SarvamSettings(_env_file=None)), transport  # type: ignore[call-arg]


def test_i01_a_mock_cannot_write_evidence(
    live: ModuleType, fake: Fake, pool: db.Pool, tmp_path: Path
) -> None:
    fake.handler = lambda _: ok({})
    report, transport = _run(live, fake, pool)
    with pytest.raises(RuntimeError):
        live.write(report, transport, Decimal(0), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_i01_every_failure_is_reported_as_one(
    live: ModuleType, fake: Fake, pool: db.Pool, tmp_path: Path
) -> None:
    fake.handler = lambda _: error(402, "insufficient_quota_error")
    report, _ = _run(live, fake, pool)
    status = {v.product: v.status for v in report.verdicts}  # type: ignore[attr-defined]
    assert status.pop("voice_agents") == "BLOCKED"
    assert set(status) == {
        "bulbul",
        "chat",
        "document_ai_extract",
        "document_ai_parse",
        "language_detection",
        "managed_agents",
        "prism",
        "saaras",
        "token_factory",
        "translate",
        "transliterate",
    }
    assert set(status.values()) == {"FAILED"}
    assert report.failed  # type: ignore[attr-defined]
    # The written form, from a transport that is live but sends nothing.
    live.write(report, Transport(None, None), Decimal(0), tmp_path)
    written = json.loads((tmp_path / "sarvam-live.json").read_text("utf-8"))
    assert {p["status"] for p in written["products"]} == {"FAILED", "BLOCKED"}
