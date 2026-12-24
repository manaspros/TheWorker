"""I5: which signed decision counts, and for what."""

from __future__ import annotations

from theworker.common import signing
from theworker.common.db import Row
from theworker.contracts import DESK_FOR_TASK, Ack, SendKind, SignedDecision, Task


def why_not(
    signed: SignedDecision, office_key: str, *, send: Row, filing_id: str, task: Task
) -> str | None:
    """None if the office signed this decision for this filing, this key and these bytes."""
    decision = signed.decision
    if not signing.verify(office_key, decision, signed.signature):
        return "BAD_SIGNATURE"
    if decision.filing_id != filing_id:
        return "OTHER_FILING"
    if decision.idempotency_key != send["idempotency_key"]:
        return "OTHER_KEY"
    if decision.payload_hash != send["payload_hash"]:
        return "OTHER_PAYLOAD"
    if decision.desk is not DESK_FOR_TASK[task]:
        return "OTHER_DESK"
    return None


def ack_fits(ack: Ack, send: Row) -> bool:
    if ack.idempotency_key != send["idempotency_key"] or ack.payload_hash != send["payload_hash"]:
        return False
    return bool(send["kind"] != SendKind.REMIND or ack.filing_id == send["target_filing_id"])
