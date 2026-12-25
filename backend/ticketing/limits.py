"""Fixed-window rate limits. INCR is atomic, so parallel requests cannot slip through."""

import logging

import redis

from . import clock
from .errors import Problem
from .redis import client

log = logging.getLogger(__name__)


def limit(name: str, who: object, per_minute: int) -> None:
    window = int(clock.now().timestamp() // 60)
    key = f"limit:{name}:{who}:{window}"
    try:
        pipe = client().pipeline()
        pipe.incr(key)
        pipe.expire(key, 120)
        used = pipe.execute()[0]
    except redis.RedisError:
        # The limit protects against abuse, not correctness: without Redis, keep selling.
        log.exception("Rate limit skipped")
        return
    if used > per_minute:
        raise Problem(
            "Too many attempts. Wait a minute, then try again.", code="RATE_LIMITED", status=429
        )
