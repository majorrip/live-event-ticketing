"""Booking states. `move` is the only code that changes a booking's status."""

from datetime import datetime

from .models import Booking

S = Booking.Status

ALLOWED: dict[str, set[str]] = {
    S.HELD: {S.PAID, S.EXPIRED, S.RELEASED},
    S.EXPIRED: {S.PAID},  # a late payment whose seats were still free (decision D3)
    S.PAID: {S.CANCELLED},  # every seat cancelled
    S.RELEASED: set(),
    S.CANCELLED: set(),
}


class IllegalTransition(Exception):
    pass


def move(booking: Booking, to: str, at: datetime) -> None:
    """Change the status. The caller must hold the booking's row lock.

    The same table is enforced by the booking_transition trigger in the database, so a stray
    UPDATE from a shell or from new code fails as well.
    """
    if to not in ALLOWED[booking.status]:
        raise IllegalTransition(f"{booking.status} -> {to} for booking {booking.pk}")
    fields = ["status"]
    booking.status = to
    if to == S.PAID:
        booking.paid_at, booking.closed_at = at, None
        fields += ["paid_at", "closed_at"]
    else:
        booking.closed_at = at
        fields.append("closed_at")
    booking.save(update_fields=fields)
