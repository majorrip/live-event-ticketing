"""Model to JSON. Money leaves the API as integer poisha."""

from django.db.models import Count, QuerySet, Sum

from ..cancellations import tier_of
from ..clock import now as clock_now
from ..errors import Problem
from ..models import Booking, BookingSeat, Event, Seat, SeatMapVersion
from ..pricing import Price, percent
from ..seats import blocking
from ..states import S

# The browser draws one button per seat. A bigger venue needs a map per section (see README).
MAX_MAP_SEATS = 5_000


def event_summary(event: Event) -> dict:
    return {
        "id": event.pk,
        "name": event.name,
        "venue": event.venue_name,
        "starts_at": event.starts_at,
        "timezone": event.timezone,
    }


def event_cards(events: QuerySet[Event]) -> list[dict]:
    """Events with their seats left and the shape of the venue. Four queries for any number."""
    found = list(events.prefetch_related("sections__rows"))
    taken = dict(
        BookingSeat.objects.filter(blocking(clock_now()), section__event__in=found)
        .order_by()
        .values_list("section__event_id")
        .annotate(n=Count("pk"))
    )
    cards = []
    for event in found:
        sections = list(event.sections.all())
        plan = [[row.seat_count for row in s.rows.all()] for s in sections]
        cards.append(
            event_summary(event)
            | {
                "price_from": min((s.price for s in sections), default=None),
                "seats_left": sum(map(sum, plan)) - taken.get(event.pk, 0),
                "plan": plan,
            }
        )
    return cards


def price(p: Price) -> dict:
    return {
        "gross": p.gross,
        "early_bird": p.early_bird,
        "discount": p.discount,
        "discount_label": p.discount_label,
        "service_fee": p.service_fee,
        "vat": p.vat,
        "payable": p.payable,
        "coupon_result": p.coupon_result,
    }


def booking_queryset():
    return Booking.objects.select_related("event").prefetch_related(
        "seats__seat__row",
        "seats__section",
        "seats__ticket",
        "seats__refund",
        "payments",
        "refunds",
    )


def booking(b: Booking) -> dict:
    now = clock_now()
    # The worker may not have closed an expired hold yet; the customer sees the truth anyway.
    status = S.EXPIRED if b.status == S.HELD and b.hold_expires_at <= now else b.status
    claims = sorted(b.seats.all(), key=lambda c: (c.seat.row.position, c.seat.position))
    bp, _ = tier_of(b.event, now) if status == S.PAID else (0, None)
    payments = sorted(b.payments.all(), key=lambda p: p.created_at)
    seats = []
    for c in claims:
        ticket = getattr(c, "ticket", None)
        refund = getattr(c, "refund", None)
        seats.append(
            {
                "seat": c.seat.label,
                "section": c.section.name,
                "list_price": c.list_price,
                "early_bird": c.early_bird,
                "net_price": c.net_price,
                "cancelled": c.cancelled_at is not None,
                "ticket": ticket.code if ticket and not ticket.voided_at else None,
                "refunded": refund.amount if refund else None,
                "refund_if_cancelled_now": percent(c.net_price, bp)
                if status == S.PAID and c.active
                else None,
            }
        )
    return {
        "id": b.pk,
        "reference": str(b.pk)[:8].upper(),
        "status": status,
        "event": event_summary(b.event),
        "created_at": b.created_at,
        "hold_expires_at": b.hold_expires_at,
        "paid_at": b.paid_at,
        "coupon": b.coupon,
        "price": {
            "gross": b.gross,
            "early_bird": b.early_bird,
            "discount": b.discount,
            "discount_label": b.discount_label,
            "service_fee": b.service_fee,
            "vat": b.vat,
            "payable": b.payable,
            "coupon_result": b.coupon_result,
        },
        "seats": seats,
        "refund_percent_now": bp / 100,
        "payment": {
            "status": payments[-1].status,
            "note": payments[-1].note,
            "received_bdt": payments[-1].received_bdt,
        }
        if payments
        else None,
    }


def seat_map(event: Event, user) -> dict:
    """The whole map, with the version it belongs to."""
    size = event.rows.aggregate(n=Sum("seat_count"))["n"] or 0
    if size > MAX_MAP_SEATS:
        raise Problem(
            f"This event has {size:,} seats, too many to draw at once.",
            code="MAP_TOO_BIG",
            status=422,
        )
    # Version first, seats second: a change in between is then delivered again, never missed.
    seq = map_version(event.pk)
    now = clock_now()
    claims = {c["seat_id"]: c for c in event_claims(event.pk, now)}
    seats_by_row: dict[int, list] = {}
    for pk, row_id, label, number, position in (
        Seat.objects.filter(event=event)
        .order_by("position")
        .values_list("pk", "row_id", "label", "number", "position")
    ):
        claim = claims.get(pk)
        state, until = "free", None
        if claim:
            is_hold = claim["booking__status"] == S.HELD
            state = "held" if is_hold else "sold"
            until = claim["booking__hold_expires_at"] if is_hold else None
        seats_by_row.setdefault(row_id, []).append(
            {"seat": label, "number": number, "position": position, "state": state, "until": until}
        )
    sections = [
        {
            "name": s.name,
            "price": s.price,
            "rows": [{"label": r.label, "seats": seats_by_row.get(r.pk, [])} for r in s.rows.all()],
        }
        for s in event.sections.prefetch_related("rows")
    ]
    my_hold = None
    if user.is_authenticated:
        mine = Booking.objects.filter(
            event=event, user=user, status=S.HELD, hold_expires_at__gt=now
        )
        my_hold = mine.order_by("-created_at").first()
    return {
        "event": event_summary(event),
        "max_seats": event.max_seats_per_booking,
        "hold_seconds": event.hold_seconds,
        "sales_open": now < event.starts_at,
        "seq": seq,
        "sections": sections,
        "my_hold": {
            "id": my_hold.pk,
            "hold_expires_at": my_hold.hold_expires_at,
            "seats": sorted(my_hold.seats.values_list("seat__label", flat=True)),
        }
        if my_hold
        else None,
    }


def event_claims(event_id: int, now):
    return BookingSeat.objects.filter(blocking(now), seat__event_id=event_id).values(
        "seat_id", "booking__status", "booking__hold_expires_at"
    )


def map_version(event_id: int) -> int:
    return SeatMapVersion.objects.filter(pk=event_id).values_list("seq", flat=True).first() or 0
