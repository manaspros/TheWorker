"""F: numbers that must never be stored, and private files."""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest
from agent.conftest import Agent, pdf
from agent.flows import draft_pf
from pypdf import PdfReader, PdfWriter

from theworker.common import pii
from theworker.stack import _write_private

from .conftest import stored_text

_BODY = "23456789012"
AADHAAR_SHAPED = next(_BODY + str(d) for d in range(10) if pii.verhoeff_ok(_BODY + str(d)))
_GROUPS = (AADHAAR_SHAPED[:4], AADHAAR_SHAPED[4:8], AADHAAR_SHAPED[8:])


@pytest.mark.parametrize(
    "between",
    ["  ", " - ", "\n", ".", "/", "\u2013", "\u00a0", "\u200b"],
    ids=["two spaces", "spaced dash", "line", "dot", "slash", "en dash", "no-break", "zero width"],
)
def test_f03_an_aadhaar_is_found_however_its_groups_are_set_apart(between: str) -> None:
    assert pii.scan(f"My number is {between.join(_GROUPS)}") == ["AADHAAR_LIKE"]


def test_f03_an_otp_read_out_digit_by_digit_is_found() -> None:
    assert pii.scan("The OTP is 4 8 2 9 1 3") == ["OTP_LIKE"]


def test_f03_an_aadhaar_with_two_spaces_is_not_stored(agent: Agent) -> None:
    number = "  ".join(_GROUPS)
    reply = agent.http.post("/tell", json={"text": f"Withdraw my PF. My Aadhaar is {number}"})
    assert number not in stored_text(agent, "cases")
    assert reply.status_code == 422


def test_f03_an_aadhaar_typed_as_the_amount_is_not_stored(agent: Agent) -> None:
    case_id = draft_pf(agent)
    agent.ask_for(case_id, "claim_amount")
    question = agent.case(case_id)["questions"][0]["question_id"]
    body = {"question_id": question, "value": int(AADHAAR_SHAPED)}
    reply = agent.http.post(f"/cases/{case_id}/answers", json=body)
    assert AADHAAR_SHAPED not in stored_text(agent, "cases")
    assert reply.status_code == 422


def test_f03_every_page_of_a_paper_is_scanned(agent: Agent) -> None:
    writer = PdfWriter()
    first = ["Paper: BANK_PROOF", "Account holder name: Asha Kumari"]
    for lines in [first, *([["blank"]] * 29), [f"Id {AADHAAR_SHAPED}"]]:
        writer.add_page(PdfReader(io.BytesIO(pdf(lines))).pages[0])
    out = io.BytesIO()
    writer.write(out)
    reply = agent.http.post(
        "/papers", files={"file": ("p", out.getvalue())}, data={"kind": "BANK_PROOF"}
    )
    assert agent.get("/papers") == []
    assert reply.status_code == 422


@pytest.mark.skipif(sys.platform != "win32", reason="file modes do this elsewhere")
def test_the_file_with_every_token_is_readable_only_by_its_owner(tmp_path: Path) -> None:
    # A checkout outside the user's profile inherits read access for other accounts, as here.
    everyone = "*S-1-1-0"
    subprocess.run(
        ["icacls", str(tmp_path), "/grant", f"{everyone}:(OI)(CI)R"],
        check=True,
        capture_output=True,
    )
    path = tmp_path / "local.json"
    _write_private(path, {"token": "x"})
    # A saved ACL names accounts by SID, which does not depend on the language of Windows.
    saved = tmp_path / "acl.txt"
    subprocess.run(["icacls", str(path), "/save", str(saved)], check=True, capture_output=True)
    acl = saved.read_text("utf-16-le")
    assert ";;;WD)" not in acl
