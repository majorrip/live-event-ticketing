"""Background jobs. Each one is safe to run twice, late, or at the same time as another."""

import secrets
from datetime import timedelta

from celery import shared_task
from django.db import transaction

from . import clock, live
from .models import Booking, SeatChange, Ticket
from .seats import expire_holds
from .states import S


@shared_task
def issue_tickets(booking_id: str) -> int:
    """One ticket per active seat. The booking lock makes parallel runs take turns, and the
    unique booking_seat on Ticket would refuse a second ticket anyway."""
    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(pk=booking_id)
        if booking.status != S.PAID or booking.tickets_issued_at:
            return 0
        now = clock.now()
        tickets = Ticket.objects.bulk_create(
            Ticket(booking_seat=claim, code=secrets.token_hex(8).upper(), issued_at=now)
            for claim in booking.seats.filter(active=True, ticket=None)
        )
        booking.tickets_issued_at = now
        booking.save(update_fields=["tickets_issued_at"])
    return len(tickets)


@shared_task
def issue_missing_tickets() -> int:
    """Catches paid bookings whose job was never queued (crash or Redis down after commit)."""
    missing = Booking.objects.filter(status=S.PAID, tickets_issued_at=None)
    ids = list(missing.order_by("paid_at").values_list("pk", flat=True)[:500])
    return sum(issue_tickets(str(pk)) for pk in ids)


@shared_task
def sweep_expired_holds() -> int:
    """Housekeeping only: an expired hold is already free for everyone (see seats.blocking)."""
    now = clock.now()
    stale = Booking.objects.filter(status=S.HELD, hold_expires_at__lte=now)
    ids = list(stale.order_by("hold_expires_at").values_list("pk", "event_id")[:500])
    for pk, event_id in ids:
        with transaction.atomic():
            freed = expire_holds(Booking.objects.filter(pk=pk), now)
            live.record(event_id, [live.free(label) for label in freed], now)
    return len(ids)


@shared_task
def prune_seat_changes() -> int:
    """A browser that was away for more than a day gets a full map instead."""
    old = SeatChange.objects.filter(created_at__lt=clock.now() - timedelta(days=1))
    return old.delete()[0]
