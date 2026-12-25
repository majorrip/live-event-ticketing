"""Part A: hold every selected seat, or none."""

import hashlib
import json
from collections.abc import Iterable
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction

from . import clock, live
from .errors import Conflict, Problem, RuleBroken
from .limits import limit
from .models import Booking, BookingSeat, Event, Seat, User
from .pricing import normalise_coupon
from .quotes import price_seats, snapshot
from .seat_rules import SEAT_TAKEN, UNKNOWN_SEAT, Violation, check_selection
from .seats import expire_holds, load_rows, lock_rows, section_runs, taken_labels
from .states import S, move


def create_hold(
    user: User, event: Event, labels: Iterable[str], coupon: str | None, key: str
) -> Booking:
    chosen = sorted(set(labels))
    coupon = normalise_coupon(coupon)
    fingerprint = hashlib.sha256(json.dumps([event.pk, chosen, coupon]).encode()).hexdigest()

    # A retry is answered before the rate limit, so it costs the customer nothing.
    if earlier := _replay(user, key, fingerprint):
        return earlier
    limit("hold", user.pk, event.holds_per_minute)
    try:
        return _hold(user, event, chosen, coupon, key, fingerprint)
    except IntegrityError:
        # Same key at the same instant for different rows: one_hold_per_key refused the second.
        if earlier := _replay(user, key, fingerprint):
            return earlier
        raise


@transaction.atomic
def _hold(
    user: User, event: Event, chosen: list[str], coupon: str, key: str, fingerprint: str
) -> Booking:
    seats = list(
        Seat.objects.filter(event=event, label__in=chosen)
        .select_related("row__section")
        .order_by("row__position", "position")
    )
    # Lock whole rows, not only the chosen seats: the lonely-seat rule also depends on the
    # neighbours (checkpoint C1). Everything below is read after the lock.
    lock_rows(s.row_id for s in seats)
    if earlier := _replay(user, key, fingerprint):
        return earlier
    now = clock.now()
    if now >= event.starts_at:
        raise Conflict("Ticket sales for this event have ended.", code="SALES_CLOSED")

    evaluate(event, chosen, seats, now)

    freed = expire_holds(
        Booking.objects.filter(
            pk__in=BookingSeat.objects.filter(active=True, seat__in=seats).values("booking_id")
        ),
        now,
    )
    price = price_seats(event, seats, coupon, now)
    booking = Booking.objects.create(
        event=event,
        user=user,
        created_at=now,
        hold_expires_at=now + timedelta(seconds=event.hold_seconds),
        idempotency_key=key,
        request_hash=fingerprint,
        seat_count=len(seats),
        **snapshot(price, coupon),
    )
    # one_active_claim_per_seat is the final guarantee: even if the locking above were wrong,
    # the second insert for a seat would fail.
    BookingSeat.objects.bulk_create(
        BookingSeat(
            booking=booking,
            seat=seat,
            section=seat.row.section,
            list_price=line.list_price,
            early_bird=line.early_bird,
            net_price=line.net,
        )
        for seat, line in zip(seats, price.seats, strict=True)
    )
    live.record(
        event.pk,
        [live.free(label) for label in freed if label not in chosen]
        + [live.held(label, booking.hold_expires_at) for label in chosen],
        now,
    )
    return booking


def evaluate(event: Event, chosen: list[str], seats: list[Seat], now: datetime) -> None:
    """Raise with every reason why `chosen` cannot be held, or return."""
    known = {s.label for s in seats}
    row_ids = {s.row_id for s in seats}
    rows = load_rows(Seat.objects.filter(row_id__in=row_ids))
    taken = taken_labels(now, row_id__in=row_ids)

    violations: list[Violation] = []
    if missing := [label for label in chosen if label not in known]:
        violations.append(
            Violation(UNKNOWN_SEAT, missing, f"No such seat: {', '.join(missing)}.")
        )
    lost = [label for label in chosen if label in taken]
    if lost:
        verb = "is" if len(lost) == 1 else "are"
        violations.append(
            Violation(SEAT_TAKEN, lost, f"{', '.join(lost)} {verb} already taken.")
        )
    violations += check_selection(
        set(chosen),
        rows,
        taken,
        event.max_seats_per_booking,
        (lambda: section_runs(seats[0].row.section_id, now)) if seats else None,
    )
    if lost:
        message = next(v.message for v in violations if v.rule == SEAT_TAKEN)
        raise Conflict(message, code="SEATS_TAKEN", violations=violations)
    if violations:
        raise RuleBroken("These seats cannot be held together.", violations=violations)


def _replay(user: User, key: str, fingerprint: str) -> Booking | None:
    earlier = Booking.objects.filter(user=user, idempotency_key=key).first()
    if earlier and earlier.request_hash != fingerprint:
        raise Problem(
            "This Idempotency-Key was already used for a different request.",
            code="KEY_REUSED",
            status=422,
        )
    return earlier


@transaction.atomic
def release(booking_id: object) -> Booking:
    """The customer gives the seats back before paying."""
    booking = Booking.objects.select_for_update().get(pk=booking_id)
    now = clock.now()
    if booking.status != S.HELD:
        raise Conflict("This booking is no longer on hold.", code="NOT_HELD")
    claims = booking.seats.filter(active=True)
    labels = list(claims.values_list("seat__label", flat=True))
    move(booking, S.RELEASED, now)
    claims.update(active=False)
    live.record(booking.event_id, [live.free(label) for label in labels], now)
    return booking


@transaction.atomic
def change_coupon(booking_id: object, coupon: str | None) -> Booking:
    """Re-price with another coupon, still at the time the hold was created."""
    booking = Booking.objects.select_for_update().select_related("event").get(pk=booking_id)
    if booking.status != S.HELD or booking.hold_expires_at <= clock.now():
        raise Conflict("This hold has ended, so the price cannot change.", code="NOT_HELD")
    if booking.payments.filter(status="PENDING").exists():
        raise Conflict(
            "Payment has started, so the price is locked.", code="PAYMENT_STARTED"
        )
    code = normalise_coupon(coupon)
    claims = {c.seat.label: c for c in booking.seats.select_related("seat__row__section")}
    price = price_seats(booking.event, [c.seat for c in claims.values()], code, booking.created_at)
    for field, value in snapshot(price, code).items():
        setattr(booking, field, value)
    booking.save()
    for line in price.seats:
        claims[line.label].net_price = line.net
    BookingSeat.objects.bulk_update(claims.values(), ["net_price"])
    return booking
