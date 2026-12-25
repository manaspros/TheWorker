"""Errors whose text is safe to show to a person."""

from __future__ import annotations


class CoreError(Exception):
    pass


class NotFound(CoreError):
    """The thing does not exist or belongs to someone else. The two look the same on purpose."""

    def __init__(self, what: str = "task") -> None:
        super().__init__(f"There is no such {what}. Check the id.")


class Refused(CoreError):
    """The request makes sense but not now, or not with these values."""
