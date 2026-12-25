"""Bridges the database and the pure price engine."""

from collections.abc import Iterable
from datetime import datetime

from .models import Event, Promotion, Seat
from .pricing import Price, PricedSeat, Promo, Promotions, price_booking


def promotions_of(event: Event) -> Promotions:
    return Promotions(
        offers=tuple(
            Promo(
                key=p.key,
                label=p.label,
                per_seat=p.scope == Promotion.Scope.SEAT,
                percent_bp=p.percent_bp,
                coupon_code=p.coupon_code,
                sections=frozenset(s.name for s in p.sections.all()),
                min_seats=p.min_seats,
                min_subtotal=p.min_subtotal,
                max_discount=p.max_discount,
                ends_at=p.ends_at,
                tie_rank=p.tie_rank,
            )
            for p in event.promotions.prefetch_related("sections").order_by("tie_rank", "key")
        ),
        service_fee_bp=event.service_fee_bp,
        service_fee_min=event.service_fee_min,
        service_fee_max=event.service_fee_max,
        vat_bp=event.vat_bp,
    )


def price_seats(event: Event, seats: Iterable[Seat], coupon: str, at: datetime) -> Price:
    """`seats` need row and row.section loaded."""
    return price_booking(
        [
            PricedSeat(
                s.label, s.row.section.name, s.row.section.price, (s.row.position, s.position)
            )
            for s in seats
        ],
        promotions_of(event),
        coupon,
        at,
    )


def snapshot(price: Price, coupon: str) -> dict[str, object]:
    """Booking columns that freeze this price."""
    return {
        "coupon": coupon,
        "coupon_result": price.coupon_result,
        "gross": price.gross,
        "early_bird": price.early_bird,
        "discount": price.discount,
        "discount_label": price.discount_label,
        "service_fee": price.service_fee,
        "vat": price.vat,
        "payable": price.payable,
    }
