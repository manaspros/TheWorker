"""Hashes, signatures and the gap rule, worked out here again.

The product has its own code for each of these. A verifier that borrowed it would agree with its
mistakes.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

import rfc8785
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

Json = dict[str, Any]


def digest(value: Any) -> str:
    return hashlib.sha256(rfc8785.dumps(value)).hexdigest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def signed_by(public_key: str, statement: Any, signature: str) -> bool:
    key = Ed25519PublicKey.from_public_bytes(_unb64(public_key))
    try:
        key.verify(_unb64(signature), rfc8785.dumps(statement))
    except InvalidSignature:
        return False
    return True


class Key:
    def __init__(self, secret: str | None = None) -> None:
        self._key = (
            Ed25519PrivateKey.from_private_bytes(_unb64(secret))
            if secret
            else Ed25519PrivateKey.generate()
        )
        self.public = _b64(self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))

    def sign(self, statement: Any) -> str:
        return _b64(self._key.sign(rfc8785.dumps(statement)))


def skill_signature_holds(signed: Mapping[str, Any], public_key: str) -> bool:
    parts = ("skill", "status", "evidence", "public_key")
    statement = {k: signed[k] for k in parts}
    return signed["public_key"] == public_key and signed_by(
        public_key, statement, signed["signature"]
    )


def receipt_problem(
    receipt: Mapping[str, Any], office_key: str, filing_id: str, key: str, payload_hash: str
) -> str:
    """Empty if the office signed an acceptance of exactly this filing."""
    decision = receipt["decision"]
    wanted = {
        "outcome": "ACCEPTED",
        "filing_id": filing_id,
        "idempotency_key": key,
        "payload_hash": payload_hash,
    }
    if wrong := [k for k, v in wanted.items() if decision[k] != v]:
        return f"receipt is for another {', '.join(wrong)}"
    return "" if signed_by(office_key, decision, receipt["signature"]) else "bad signature"


def longest_gap(payload: Mapping[str, Any]) -> int:
    """Whole days not worked between one job and the next, from the filed service periods."""
    spans = sorted(
        (date.fromisoformat(p["start"]), date.fromisoformat(p["end"]))
        for p in payload["fields"]["service_periods"]
    )
    longest, worked_until = 0, spans[0][1]
    for start, end in spans[1:]:
        longest = max(longest, (start - worked_until).days - 1)
        worked_until = max(worked_until, end)
    return longest


# --- skills made here, good and bad -------------------------------------------------------


def skill_id(letter: str) -> str:
    return "sk_" + letter * 16


def skill_body(id_: str, **changes: Any) -> Json:
    """A sound skill about service gaps, with parts replaced."""
    body: Json = {
        "schema_version": "theworker.skill/1",
        "skill_id": id_,
        "version": 1,
        "task": "PF_WITHDRAWAL",
        "desk": "SIM_PF_OFFICE",
        "edition": "2026-A",
        "checks": [gap_check(60)],
        "on_fail": [
            {"move": "TAKE_FIELD_FROM_DOC", "field": "service_periods", "doc": "SERVICE_LETTER"}
        ],
        "expires_on": (date.today() + timedelta(days=300)).isoformat(),
    }
    return body | changes


def gap_check(days: int) -> Json:
    return {
        "op": "MAX_GAP_DAYS",
        "field": "service_periods",
        "max_days": days,
        "waived_by": "SERVICE_GAP_EXPLAINED",
    }


def signed_skill(key: Key, body: Json, status: str = "supported", accepted: int = 9) -> Json:
    statement = {
        "skill": body,
        "status": status,
        "evidence": {
            "accepted_after_pass": accepted,
            "caught_before_filing": 0,
            "contradicted": 0,
        },
        "public_key": key.public,
    }
    return statement | {"signature": key.sign(statement)}


def wire(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode()


# --- papers --------------------------------------------------------------------------------


def paper(*lines: str) -> bytes:
    """A one-page PDF with a real text layer, for papers that the demo set does not have."""
    shown = ["SIMULATED", *lines]
    text = "BT /F1 12 Tf 50 780 Td 18 TL " + " ".join(
        "({}) Tj T*".format(s.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)"))
        for s in shown
    )
    stream = f"{text} ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n"
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % start
    return bytes(out)
