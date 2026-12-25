"""Part C: our side of the payment. A booking becomes PAID here and nowhere else."""

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.db import transaction

from . import clock, live
from .errors import Conflict
from .models import Booking, Payment, Refund, WebhookDelivery, WebhookEvent
from .pricing import FULL_BP, POISHA_PER_BDT
from .queue import enqueue
from .seats import expire_holds, lock_rows, taken_labels
from .states import S, move

P = Payment.Status
MAX_CLOCK_SKEW = 5 * 60


class Rejected(Exception):
    """Bad signature, old timestamp or unreadable body. Nothing was changed."""


# --- starting a payment -------------------------------------------------------------------


@transaction.atomic
def start_payment(booking_id: UUID | str) -> Payment:
    """Open a payment, or return the one that is already open (double click on Pay)."""
    booking = Booking.objects.select_for_update().get(pk=booking_id)
    now = clock.now()
    if booking.status != S.HELD or booking.hold_expires_at <= now:
        raise Conflict("Your hold has ended. Choose seats again to continue.", code="NOT_HELD")
    if open_payment := booking.payments.filter(status=P.PENDING).first():
        return open_payment
    return Payment.objects.create(
        booking=booking,
        ref=f"PAY-{secrets.token_hex(8).upper()}",
        amount_bdt=booking.payable // POISHA_PER_BDT,
        created_at=now,
    )


# --- signature ----------------------------------------------------------------------------


def sign(timestamp: int | str, body: bytes, secret: str | None = None) -> str:
    key = (secret or settings.PAYMENT_WEBHOOK_SECRET).encode()
    return hmac.new(key, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def verify(timestamp: str, signature: str, body: bytes) -> int:
    if not (timestamp.isascii() and timestamp.isdigit() and len(timestamp) <= 12):
        raise Rejected("bad timestamp")
    if not hmac.compare_digest(sign(timestamp, body).encode(), signature.encode()):
        raise Rejected("bad signature")
    if abs(clock.now().timestamp() - int(timestamp)) > MAX_CLOCK_SKEW:
        raise Rejected("timestamp too far from server time")
    return int(timestamp)


# --- webhook ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Notice:
    event_id: str
    type: str
    payment_ref: str
    amount: int


def parse(body: bytes) -> Notice:
    try:
        data = json.loads(body)
        notice = Notice(data["event_id"], data["type"], data["payment_ref"], data["amount"])
    except (ValueError, KeyError, TypeError) as error:
        raise Rejected("unreadable body") from error
    texts = (notice.event_id, notice.type, notice.payment_ref)
    if not all(isinstance(t, str) and 0 < len(t) <= 60 and "\x00" not in t for t in texts):
        raise Rejected("unreadable body")
    if type(notice.amount) is not int or not 0 <= notice.amount < 2**53:
        raise Rejected("unreadable body")
    return notice


def receive_webhook(timestamp: str, signature: str, body: bytes) -> str:
    """Verify, store and apply one delivery. Returns the outcome.

    Storing the event and acting on it is one transaction: either both happened or neither,
    so a crash at any point is repaired by the gateway's next retry (checkpoint C3).
    """
    signed_at = verify(timestamp, signature, body)
    try:
        notice = parse(body)
    except Rejected:
        # Really from the gateway but unusable: keep it, so that nobody loses track of money.
        WebhookDelivery.objects.create(
            raw_body=body.decode(errors="backslashreplace").replace("\x00", "\\x00"),
            signed_at=signed_at,
            received_at=clock.now(),
        )
        raise
    with transaction.atomic():
        now = clock.now()
        WebhookEvent.objects.bulk_create(
            [
                WebhookEvent(
                    event_id=notice.event_id,
                    type=notice.type,
                    payment_ref=notice.payment_ref,
                    received_at=now,
                )
            ],
            ignore_conflicts=True,
        )
        # Copies of one event queue up here; the first to get the lock does the work.
        event = WebhookEvent.objects.select_for_update().get(event_id=notice.event_id)
        WebhookDelivery.objects.create(
            event=event, raw_body=body.decode(), signed_at=signed_at, received_at=now
        )
        if event.outcome:
            return "duplicate"
        event.outcome, event.note = _apply(notice)
        event.save(update_fields=["outcome", "note"])
        return event.outcome


def _apply(notice: Notice) -> tuple[str, str]:
    found = Payment.objects.filter(ref=notice.payment_ref).select_related("booking").first()
    if found is None:
        return "unknown_payment", f"No payment {notice.payment_ref}"

    # Global lock order: seat rows, booking, payment. A booking's seats never change.
    lock_rows(found.booking.seats.values_list("seat__row_id", flat=True))
    booking = Booking.objects.select_for_update().get(pk=found.booking_id)
    payment = Payment.objects.select_for_update().get(pk=found.pk)
    now = clock.now()

    if notice.type == "payment.failed":
        if payment.status != P.PENDING:
            return "ignored", f"Payment is already {payment.status}"
        _settle(payment, P.FAILED, now, note="The gateway reported a failed payment")
        return "payment_failed", ""
    if notice.type != "payment.succeeded":
        return "ignored", f"Unknown event type {notice.type}"

    # Success beats an earlier failure, so the order of the two does not matter.
    if payment.status in (P.SUCCEEDED, P.REFUND_DUE, P.REFUNDED):
        return "already_settled", f"Payment is already {payment.status}"
    payment.received_bdt = notice.amount
    if notice.amount * POISHA_PER_BDT != booking.payable:
        note = (
            f"Received {notice.amount:,} BDT but the booking costs "
            f"{booking.payable // POISHA_PER_BDT:,} BDT. The booking was not confirmed."
        )
        _settle(payment, P.AMOUNT_MISMATCH, now, note)
        return "amount_mismatch", note

    if booking.status == S.HELD:
        # Also when the 8 minutes are over but nobody has taken the seats: they are still ours,
        # and we hold the row locks.
        return _confirm(booking, payment, now)
    if booking.status == S.EXPIRED:
        return _confirm_late(booking, payment, now)
    reason = (
        "The booking was already paid"
        if booking.status in (S.PAID, S.CANCELLED)
        else "The customer had released the seats"
    )
    return _give_back(booking, payment, now, reason)


def _confirm(booking: Booking, payment: Payment, now: datetime, note: str = "") -> tuple[str, str]:
    _settle(payment, P.SUCCEEDED, now, note)
    move(booking, S.PAID, now)
    booking.seats.update(active=True, sold_at=now)
    # Without this line the sweeper would still find the booking; it only makes tickets faster.
    booking_id = str(booking.pk)
    transaction.on_commit(lambda: enqueue("ticketing.tasks.issue_tickets", booking_id))
    labels = booking.seats.values_list("seat__label", flat=True)
    live.record(booking.event_id, [live.sold(label) for label in labels], now)
    return ("paid_late" if note else "paid"), note


def _confirm_late(booking: Booking, payment: Payment, now: datetime) -> tuple[str, str]:
    """Decision D3: the hold is gone. Give the seats if every one is free, else refund all."""
    seat_ids = list(booking.seats.values_list("seat_id", flat=True))
    if lost := taken_labels(now, pk__in=seat_ids):
        return _give_back(
            booking,
            payment,
            now,
            f"Hold expired and {', '.join(sorted(lost))} went to someone else",
        )
    if now >= booking.event.starts_at:
        return _give_back(booking, payment, now, "Hold expired and the event has started")
    # Holds of others on these seats that expired too, but were not tidied up yet.
    stale = Booking.objects.filter(seats__seat_id__in=seat_ids, seats__active=True)
    freed = expire_holds(Booking.objects.filter(pk__in=stale.values("pk")), now)
    ours = set(booking.seats.values_list("seat__label", flat=True))
    result = _confirm(booking, payment, now, "Paid after the hold expired; the seats were free")
    live.record(booking.event_id, [live.free(s) for s in freed if s not in ours], now)
    return result


def _give_back(booking: Booking, payment: Payment, now: datetime, reason: str) -> tuple[str, str]:
    """Money we may not keep. The booking is untouched; the payment waits for its refund."""
    _settle(payment, P.REFUND_DUE, now, reason)
    Refund.objects.create(
        event_id=booking.event_id,
        booking=booking,
        payment=payment,
        reason=Refund.Reason.UNUSED_PAYMENT,
        status=Refund.Status.DUE,
        percent_bp=FULL_BP,
        amount=(payment.received_bdt or 0) * POISHA_PER_BDT,
        created_at=now,
    )
    return "refund_due", reason


def _settle(payment: Payment, status: str, now: datetime, note: str = "") -> None:
    payment.status, payment.settled_at, payment.note = status, now, note
    payment.save(update_fields=["status", "settled_at", "note", "received_bdt"])


@transaction.atomic
def mark_refunded(payment_id: int) -> Payment:
    """The organizer has sent a due refund back."""
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    if payment.status != P.REFUND_DUE:
        raise Conflict("This payment is not waiting for a refund.", code="NOT_DUE")
    now = clock.now()
    payment.refunds.update(status=Refund.Status.PAID, paid_at=now)
    payment.status = P.REFUNDED
    payment.save(update_fields=["status"])
    return payment
