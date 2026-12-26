from collections.abc import Iterator
from contextlib import contextmanager

from django.db import connection, transaction


@contextmanager
def one_moment() -> Iterator[None]:
    """Several reads that all see the database at the same moment.

    Normally each query sees what was committed when that query started. A page built from three
    queries could then show a booking from before a payment next to the payment itself.
    """
    if connection.in_atomic_block:  # too late to choose; only happens inside tests
        yield
        return
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        yield
