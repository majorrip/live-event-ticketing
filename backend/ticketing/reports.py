"""Organizer reports. Each one is a fixed number of SQL statements, whatever the data size."""

import base64
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import connection
from django.db.models import Count, Max, Min, Q, Sum

from .errors import Problem
from .models import Booking, BookingSeat, Event, Refund, SeatRow, User
from .states import S


@dataclass(frozen=True)
class Period:
    """Whole business days in the event's time zone, both ends included."""

    first: date
    last: date
    zone: str

    @property
    def start(self) -> datetime:
        return datetime.combine(self.first, time.min, ZoneInfo(self.zone))

    @property
    def end(self) -> datetime:
        return datetime.combine(self.last + timedelta(days=1), time.min, ZoneInfo(self.zone))


# One short index range per day instead of one big GROUP BY: PostgreSQL cannot estimate the
# groups of an expression like (paid_at AT TIME ZONE zone)::date, so it sorted all rows on disk.
DAILY = """
SELECT d::date, sales.revenue, sales.bookings, refunds.refunded
  FROM generate_series(%(first)s::date, %(last)s::date, interval '1 day') AS d
 CROSS JOIN LATERAL (
       SELECT d::date::timestamp AT TIME ZONE %(zone)s AS starts,
              (d::date + 1)::timestamp AT TIME ZONE %(zone)s AS ends
 ) AS day
 CROSS JOIN LATERAL (
       SELECT coalesce(sum(payable), 0)::bigint AS revenue, count(*) AS bookings
         FROM ticketing_booking
        WHERE event_id = %(event)s AND paid_at >= day.starts AND paid_at < day.ends
 ) AS sales
 CROSS JOIN LATERAL (
       SELECT coalesce(sum(amount), 0)::bigint AS refunded
         FROM ticketing_refund
        WHERE event_id = %(event)s AND paid_at >= day.starts AND paid_at < day.ends
          AND reason = 'CANCELLATION'
 ) AS refunds
 ORDER BY 1
"""


def daily(event: Event, period: Period) -> list[dict]:
    with connection.cursor() as cur:
        cur.execute(
            DAILY,
            {
                "event": event.pk,
                "zone": period.zone,
                "first": period.first,
                "last": period.last,
            },
        )
        return [
            {"day": day, "revenue": revenue, "bookings": bookings, "refunded": refunded}
            for day, revenue, bookings, refunded in cur.fetchall()
        ]


def sections(event: Event, period: Period) -> dict:
    """Seats sold in the period and not cancelled since, against all seats of the section."""
    all_sections = list(event.sections.all())
    ids = [s.pk for s in all_sections]
    capacity = dict(
        SeatRow.objects.filter(event=event)
        .order_by()
        .values_list("section_id")
        .annotate(n=Sum("seat_count"))
    )
    sold = dict(
        BookingSeat.objects.filter(
            section__in=ids, active=True, sold_at__gte=period.start, sold_at__lt=period.end
        )
        .values_list("section_id")
        .annotate(n=Count("*"))  # not Count("pk"): the index alone can answer this
    )
    paid = Refund.objects.filter(event=event, paid_at__gte=period.start, paid_at__lt=period.end)
    refunded = {
        section: (count, amount)
        for section, count, amount in paid.filter(reason=Refund.Reason.CANCELLATION)
        .values_list("booking_seat__section_id")
        .annotate(n=Count("pk"), total=Sum("amount"))
    }
    returned = paid.filter(reason=Refund.Reason.UNUSED_PAYMENT).aggregate(t=Sum("amount"))["t"]
    return {
        "sections": [
            {
                "name": s.name,
                "seats": capacity.get(s.pk, 0),
                "sold": sold.get(s.pk, 0),
                "occupancy": occupancy(sold.get(s.pk, 0), capacity.get(s.pk, 0)),
                "seats_cancelled": refunded.get(s.pk, (0, 0))[0],
                "refunds_paid": refunded.get(s.pk, (0, 0))[1],
            }
            for s in all_sections
        ],
        "unused_payments_returned": returned or 0,
    }


def occupancy(sold: int, seats: int) -> str:
    """Percent with two decimals, half-up, in integers."""
    hundredths = (sold * 10_000 * 2 + seats) // (seats * 2) if seats else 0
    return f"{hundredths // 100}.{hundredths % 100:02d}"


def sales_range(event: Event) -> tuple[date, date] | None:
    """First and last business day with a sale."""
    found = Booking.objects.filter(event=event, paid_at__isnull=False).aggregate(
        first=Min("paid_at"), last=Max("paid_at")
    )
    if not found["first"]:
        return None
    zone = ZoneInfo(event.timezone)
    return found["first"].astimezone(zone).date(), found["last"].astimezone(zone).date()


COUNT_LIMIT = 10_000
FEW = 1_000


def booking_list(
    event: Event, period: Period, email: str, status: str, cursor: str | None, size: int
) -> dict:
    """Newest first. Pages continue after the last row seen instead of skipping rows, so page
    5,000 costs the same as page 1 (checkpoint C4)."""
    found = Booking.objects.filter(event=event, paid_at__gte=period.start, paid_at__lt=period.end)
    if status == "partly_cancelled":
        cancelled = BookingSeat.objects.filter(cancelled_at__isnull=False, section__event=event)
        found = found.filter(pk__in=cancelled.values("booking_id").distinct(), status=S.PAID)
    elif status:
        found = found.filter(status=status)
    if email:
        # Look the people up first. A short list lets PostgreSQL start from their bookings; for a
        # broad search ("gmail") it is faster to walk the bookings, where matches are frequent.
        people = User.objects.filter(email__icontains=email)
        few = list(people.values_list("pk", flat=True)[: FEW + 1])
        found = found.filter(user__in=few if len(few) <= FEW else people)
    # Counting stops at COUNT_LIMIT: nobody needs "183,212 results", but counting them is slow.
    total = found.order_by()[: COUNT_LIMIT + 1].count()

    page = found
    if cursor:
        paid_at, pk = _decode(cursor)
        page = page.filter(
            Q(paid_at__lt=paid_at) | Q(paid_at=paid_at, pk__lt=pk), paid_at__lte=paid_at
        )
    rows = list(
        page.select_related("user")
        .prefetch_related("seats__seat__row", "refunds")
        .order_by("-paid_at", "-pk")[: size + 1]
    )
    more, rows = len(rows) > size, rows[:size]
    return {
        "total": min(total, COUNT_LIMIT),
        "total_is_minimum": total > COUNT_LIMIT,
        "next": _encode(rows[-1]) if more else None,
        "results": [
            {
                "id": b.pk,
                "reference": str(b.pk)[:8].upper(),
                "email": b.user.email,
                "status": b.status,
                "paid_at": b.paid_at,
                "payable": b.payable,
                "refunded": sum(r.amount for r in b.refunds.all() if r.reason == "CANCELLATION"),
                "seats": [
                    {"seat": c.seat.label, "cancelled": c.cancelled_at is not None}
                    for c in sorted(
                        b.seats.all(), key=lambda c: (c.seat.row.position, c.seat.position)
                    )
                ],
            }
            for b in rows
        ],
    }


def _encode(b: Booking) -> str:
    assert b.paid_at
    return base64.urlsafe_b64encode(
        json.dumps([b.paid_at.isoformat(), str(b.pk)]).encode()
    ).decode()


def _decode(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        paid_at, pk = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        parsed = datetime.fromisoformat(paid_at)
        if parsed.tzinfo is None:
            raise ValueError
        return parsed, uuid.UUID(pk)
    except (ValueError, TypeError, AttributeError):
        raise Problem("This page link is not valid. Start from the first page.") from None
