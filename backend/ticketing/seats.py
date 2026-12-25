"""Reading and locking seats. Every write path locks in one global order, which is why the
app cannot deadlock:  seat rows (by id)  ->  bookings (by id)  ->  payment  ->  map version.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime

from django.db.models import Q, QuerySet

from .models import Booking, BookingSeat, Seat, SeatRow
from .seat_rules import Row, free_runs
from .states import S, move


def lock_rows(row_ids: Iterable[int]) -> None:
    ids = sorted(set(row_ids))
    list(SeatRow.objects.select_for_update().filter(pk__in=ids).order_by("pk").values_list("pk"))


def blocking(now: datetime) -> Q:
    """Claims that really block a seat. An expired hold does not, whether or not the worker has
    tidied it up yet."""
    return Q(active=True) & ~Q(booking__status=S.HELD, booking__hold_expires_at__lte=now)


def taken_labels(now: datetime, **seat_filter) -> set[str]:
    lookup = {f"seat__{k}": v for k, v in seat_filter.items()}
    return set(
        BookingSeat.objects.filter(blocking(now), **lookup).values_list("seat__label", flat=True)
    )


def load_rows(seats: QuerySet[Seat]) -> list[Row]:
    rows: dict[int, list[tuple[str, int]]] = defaultdict(list)
    for row_id, label, position in seats.order_by("row__position", "position").values_list(
        "row_id", "label", "position"
    ):
        rows[row_id].append((label, position))
    return list(rows.values())


def section_runs(section_id: int, now: datetime) -> list[list[str]]:
    taken = taken_labels(now, row__section_id=section_id)
    rows = load_rows(Seat.objects.filter(row__section_id=section_id))
    return [run for row in rows for run in free_runs(row, taken)]


def expire_holds(bookings: QuerySet[Booking], now: datetime) -> list[str]:
    """Close expired holds and free their seats. Returns the freed seat labels."""
    freed: list[str] = []
    stale = bookings.filter(status=S.HELD, hold_expires_at__lte=now)
    for booking in stale.select_for_update(of=("self",)).order_by("pk"):
        move(booking, S.EXPIRED, now)
        claims = booking.seats.filter(active=True)
        freed += claims.values_list("seat__label", flat=True)
        claims.update(active=False)
    return freed
