"""What can go wrong with a Sarvam call. An error's text is only codes, so it is safe to log."""

from __future__ import annotations


class SarvamError(Exception):
    def __init__(
        self, code: str, *, status: int | None = None, request_id: str | None = None
    ) -> None:
        super().__init__(f"{code} (status={status}, request_id={request_id})")
        self.code = code
        self.status = status
        self.request_id = request_id


class NotConfigured(SarvamError):
    """No key, no ledger or a setting that is off. Nothing was sent."""


class BudgetExceeded(SarvamError):
    """The ledger refused the call. Nothing was sent."""


class BadInput(SarvamError):
    """Our side can see that the call would be wrong. Nothing was sent."""


class AuthFailed(SarvamError):
    """401 or 403."""


class NoCredits(SarvamError):
    """402, or a seat budget that is used up. Trying again does not help."""


class Rejected(SarvamError):
    """Any other 4xx."""


class RateLimited(SarvamError):
    """429 after every try."""


class ServerFailed(SarvamError):
    """5xx after every try."""


class Unreachable(SarvamError):
    """No answer. The request may or may not have been processed."""


class BadReply(SarvamError):
    """An answer that does not have the promised shape."""
