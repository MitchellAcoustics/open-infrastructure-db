"""Progress messages for long-running work. Silent unless a command installs a reporter."""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager

_reporter: Callable[[str], None] | None = None
_prefix = ""


def step(message: str) -> None:
    """Say what is happening now."""
    if _reporter:
        _reporter(_prefix + message)


@contextmanager
def item(index: int, total: int) -> Generator[None]:
    """Mark the steps inside as belonging to one of several items, such as '[3/12]'."""
    global _prefix
    earlier, _prefix = _prefix, f"[{index}/{total}] "
    try:
        yield
    finally:
        _prefix = earlier


@contextmanager
def reporting(reporter: Callable[[str], None]) -> Generator[None]:
    global _reporter
    earlier, _reporter = _reporter, reporter
    try:
        yield
    finally:
        _reporter = earlier
