"""The only place this project reads the time.

Tests freeze it with `clock.freeze(...)`. When ALLOW_TEST_CLOCK=1 the demo can also move
the clock of every process at once with `manage.py testclock`, which stores an offset in
Redis. Without that setting the offset is never read.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import redis
from django.conf import settings

_frozen: datetime | None = None
OFFSET_KEY = "testclock:offset"


def now() -> datetime:
    if _frozen is not None:
        return _frozen
    current = datetime.now(UTC)
    if settings.ALLOW_TEST_CLOCK:
        current += timedelta(seconds=_offset())
    return current


def _offset() -> float:
    from .redis import client

    try:
        return float(client().get(OFFSET_KEY) or 0)
    except redis.RedisError:
        return 0  # a demo feature must not stop the sale


@contextmanager
def freeze(at: datetime) -> Iterator[None]:
    """Freeze the clock of this process (all threads)."""
    global _frozen
    if at.tzinfo is None:
        raise ValueError("The clock needs a time zone")
    previous, _frozen = _frozen, at.astimezone(UTC)
    try:
        yield
    finally:
        _frozen = previous


def shift(seconds: float) -> None:
    """Move the shared test clock. Refuses unless ALLOW_TEST_CLOCK=1."""
    if not settings.ALLOW_TEST_CLOCK:
        raise PermissionError("ALLOW_TEST_CLOCK is off")
    from .redis import client

    client().incrbyfloat(OFFSET_KEY, seconds)


def reset() -> None:
    from .redis import client

    client().delete(OFFSET_KEY)
