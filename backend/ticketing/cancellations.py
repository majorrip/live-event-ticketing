"""Part B, refunds: cancel some or all seats of a paid booking."""

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from django.db import transaction

from . import clock, live
from .errors import Conflict, Problem
from .models import Booking, Event, Refund, Ticket
from .pricing import percent, refund_percent
from .seats import lock_rows
from .states import S, move


def tier_of(event: Event, at: datetime) -> tuple[int, int | None]:
    tiers = list(event.refund_tiers.values_list("min_seconds_before", "percent_bp"))
    return refund_percent(tiers, event.starts_at, at)


@transaction.atomic
def cancel_seats(booking_id: UUID | str, labels: Iterable[str]) -> list[Refund]:
    chosen = set(labels)
    if not chosen:
        raise Problem("Choose at least one seat to cancel.", code="NO_SEATS")
    known = Booking.objects.get(pk=booking_id)
    lock_rows(known.seats.values_list("seat__row_id", flat=True))
    booking = (
        Booking.objects.select_for_update(of=("self",)).select_related("event").get(pk=booking_id)
    )
    if booking.status != S.PAID:
        raise Conflict("Only a paid booking can be cancelled.", code="NOT_PAID")
    active = {
        claim.seat.label: claim
        for claim in booking.seats.filter(active=True).select_related("seat__row")
    }
    if gone := sorted(chosen - active.keys()):
        raise Conflict(
            f"{', '.join(gone)} cannot be cancelled: not an active seat of this booking.",
            code="SEAT_NOT_ACTIVE",
        )
    now = clock.now()
    bp, _ = tier_of(booking.event, now)
    payment = booking.payments.filter(status="SUCCEEDED").first()
    refunds = []
    claims = [active[label] for label in chosen]
    for claim in sorted(claims, key=lambda c: (c.seat.row.position, c.seat.position)):
        claim.active, claim.cancelled_at = False, now
        claim.save(update_fields=["active", "cancelled_at"])
        # The fake gateway has no refund call, so a cancellation refund counts as paid now.
        refunds.append(
            Refund.objects.create(
                event=booking.event,
                booking=booking,
                booking_seat=claim,
                payment=payment,
                reason=Refund.Reason.CANCELLATION,
                status=Refund.Status.PAID,
                percent_bp=bp,
                amount=percent(claim.net_price, bp),
                created_at=now,
                paid_at=now,
            )
        )
    Ticket.objects.filter(booking_seat__in=claims, voided_at=None).update(voided_at=now)
    if len(claims) == len(active):
        move(booking, S.CANCELLED, now)
    live.record(booking.event_id, [live.free(label) for label in sorted(chosen)], now)
    return refunds
