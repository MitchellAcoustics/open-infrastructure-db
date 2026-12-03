"""Checks that a download or a tidied table lost nothing. Plain SQL, no framework."""

from __future__ import annotations

from infradb.errors import InfradbError


class CheckError(InfradbError):
    """Data failed a check."""


def row_count(ref: str, found: int, expected: int | None) -> None:
    """The downloaded file must hold exactly the records the portal reported."""
    if expected is not None and found != expected:
        raise CheckError(
            f"Dataset '{ref}' downloaded with {found} records but the portal reports {expected}."
        )
