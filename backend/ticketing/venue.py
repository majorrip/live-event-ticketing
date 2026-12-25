"""Load an event with its venue, prices, limits and offers from a JSON description."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db import transaction

from .models import Event, Promotion, RefundTier, Seat, SeatMapVersion, SeatRow, Section, User


def poisha(bdt: str | int) -> int:
    amount = Decimal(str(bdt)) * 100
    if amount != int(amount):
        raise ValueError(f"{bdt} BDT is not a whole number of poisha")
    return int(amount)


def bp(percent: str | int) -> int:
    value = Decimal(str(percent)) * 100
    if value != int(value):
        raise ValueError(f"{percent}% has more than two decimals")
    return int(value)


@transaction.atomic
def load_event(data: dict[str, Any], organizer: User) -> Event:
    zone = ZoneInfo(data["timezone"])

    def when(text: str) -> datetime:
        return datetime.fromisoformat(text).replace(tzinfo=zone)

    limits, charges = data["limits"], data["charges"]
    event = Event.objects.create(
        organizer=organizer,
        slug=data["slug"],
        name=data["name"],
        venue_name=data.get("venue", ""),
        starts_at=when(data["starts_at"]),
        timezone=data["timezone"],
        max_seats_per_booking=limits["max_seats_per_booking"],
        hold_seconds=limits["hold_seconds"],
        holds_per_minute=limits["holds_per_minute"],
        service_fee_bp=bp(charges["service_fee_percent"]),
        service_fee_min=poisha(charges["service_fee_min"]),
        service_fee_max=poisha(charges["service_fee_max"]),
        vat_bp=bp(charges["vat_percent"]),
    )
    SeatMapVersion.objects.create(event=event)
    sections: dict[str, Section] = {}
    row_position = 0
    for order, item in enumerate(data["sections"], 1):
        section = Section.objects.create(
            event=event, name=item["name"], price=poisha(item["price"]), position=order
        )
        sections[section.name] = section
        aisles = item.get("aisles_after", [])
        for label in item["rows"]:
            row_position += 1
            row = SeatRow.objects.create(
                event=event,
                section=section,
                label=label,
                position=row_position,
                seat_count=item["seats_per_row"],
            )
            Seat.objects.bulk_create(
                Seat(
                    event=event,
                    row=row,
                    label=f"{label}-{n}",
                    number=n,
                    # An aisle skips a position, so seats across it are not neighbours.
                    position=n + sum(1 for a in aisles if n > a),
                )
                for n in range(1, item["seats_per_row"] + 1)
            )
    for item in data.get("promotions", []):
        promotion = Promotion.objects.create(
            event=event,
            key=item["key"],
            label=item["label"],
            scope=item["scope"],
            percent_bp=bp(item["percent"]),
            coupon_code=item.get("coupon_code", ""),
            min_seats=item.get("min_seats", 1),
            min_subtotal=poisha(item.get("min_subtotal", 0)),
            max_discount=poisha(item["max_discount"]) if "max_discount" in item else None,
            ends_at=when(item["ends_at"]) if "ends_at" in item else None,
            tie_rank=item.get("tie_rank", 0),
        )
        promotion.sections.set(sections[name] for name in item.get("sections", []))
    RefundTier.objects.bulk_create(
        RefundTier(
            event=event, min_seconds_before=t["hours_before"] * 3600, percent_bp=bp(t["percent"])
        )
        for t in data.get("refund_tiers", [])
    )
    return event
