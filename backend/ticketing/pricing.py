"""The price engine. Pure: no database, no clock, no settings. All money is integer poisha."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

POISHA_PER_BDT = 100
FULL_BP = 10_000  # 100% in basis points


def percent(amount: int, bp: int) -> int:
    """`bp` basis points of `amount`, rounded half-up to a whole poisha."""
    return (amount * bp + FULL_BP // 2) // FULL_BP


def round_to_bdt(amount: int) -> int:
    """Half-up to whole BDT, still expressed in poisha."""
    return (amount + POISHA_PER_BDT // 2) // POISHA_PER_BDT * POISHA_PER_BDT


@dataclass(frozen=True)
class PricedSeat:
    """Input: one seat. `order` is (row position, seat position) and breaks rounding ties."""

    label: str
    section: str
    price: int
    order: tuple[int, int]


@dataclass(frozen=True)
class Promo:
    key: str
    label: str
    per_seat: bool
    percent_bp: int
    coupon_code: str = ""
    sections: frozenset[str] = frozenset()  # empty = every section
    min_seats: int = 1
    min_subtotal: int = 0
    max_discount: int | None = None
    ends_at: datetime | None = None  # exclusive
    tie_rank: int = 0


@dataclass(frozen=True)
class Promotions:
    """Everything an event configures about price: its offers, service fee and VAT."""

    offers: tuple[Promo, ...]
    service_fee_bp: int
    service_fee_min: int
    service_fee_max: int
    vat_bp: int


@dataclass(frozen=True)
class SeatPrice:
    label: str
    list_price: int
    early_bird: int
    net: int


@dataclass(frozen=True)
class Price:
    gross: int
    early_bird: int
    subtotal: int
    discount: int
    discount_key: str
    discount_label: str
    service_fee: int
    vat: int
    payable: int
    seats: tuple[SeatPrice, ...]
    coupon_result: str
    """"" (none entered), applied, not_best, below_minimum, expired or unknown."""


def normalise_coupon(coupon: str | None) -> str:
    return (coupon or "").strip().upper()


def price_booking(
    seats: Sequence[PricedSeat], promotions: Promotions, coupon: str | None, at: datetime
) -> Price:
    if not seats:
        raise ValueError("A booking needs at least one seat")
    seats = sorted(seats, key=lambda s: s.order)
    coupon = normalise_coupon(coupon)

    # Steps 1 and 2: gross, then per-seat offers. If several match a seat, the best one counts.
    seat_offers = [p for p in promotions.offers if p.per_seat and _running(p, at)]
    off = [
        max(
            (percent(s.price, p.percent_bp) for p in seat_offers if _covers(p, s.section)),
            default=0,
        )
        for s in seats
    ]
    gross = sum(s.price for s in seats)
    early_bird = sum(off)
    subtotal = gross - early_bird

    # Step 3: only the best booking offer applies; tie_rank decides an equal amount.
    best: Promo | None = None
    discount = 0
    for p in sorted(promotions.offers, key=lambda p: p.tie_rank):
        if p.per_seat or not _qualifies(p, seats, subtotal, coupon, at):
            continue
        value = percent(subtotal, p.percent_bp)
        if p.max_discount is not None:
            value = min(value, p.max_discount)
        if value > discount:
            best, discount = p, value

    # Steps 4 to 6.
    after = subtotal - discount
    fee = percent(after, promotions.service_fee_bp)
    fee = min(max(fee, promotions.service_fee_min), promotions.service_fee_max)
    vat = percent(after + fee, promotions.vat_bp)

    after_early = [s.price - o for s, o in zip(seats, off, strict=True)]
    shares = split(discount, after_early)
    return Price(
        gross=gross,
        early_bird=early_bird,
        subtotal=subtotal,
        discount=discount,
        discount_key=best.key if best else "",
        discount_label=best.label if best else "",
        service_fee=fee,
        vat=vat,
        payable=round_to_bdt(after + fee + vat),
        seats=tuple(
            SeatPrice(s.label, s.price, o, a - share)
            for s, o, a, share in zip(seats, off, after_early, shares, strict=True)
        ),
        coupon_result=_coupon_result(promotions, coupon, best, subtotal, at),
    )


def split(total: int, weights: Sequence[int]) -> list[int]:
    """Split `total` in proportion to `weights` so that the shares add up to exactly `total`.

    Every share is rounded down; what is left over goes, one poisha each, to the largest
    remainders. Python's sort is stable, so on a tie the earlier seat wins.
    """
    whole = sum(weights)
    if whole == 0:
        return [0] * len(weights)
    shares = [total * w // whole for w in weights]
    by_remainder = sorted(range(len(weights)), key=lambda i: -(total * weights[i] % whole))
    for i in by_remainder[: total - sum(shares)]:
        shares[i] += 1
    return shares


def refund_percent(
    tiers: Sequence[tuple[int, int]], starts_at: datetime, at: datetime
) -> tuple[int, int | None]:
    """(percent in bp, seconds-before-start that opened this tier). Tiers are (seconds, bp)."""
    left = starts_at - at
    for seconds, bp in sorted(tiers, reverse=True):
        if left >= timedelta(seconds=seconds):
            return bp, seconds
    return 0, None


def _running(p: Promo, at: datetime) -> bool:
    return p.ends_at is None or at < p.ends_at


def _covers(p: Promo, section: str) -> bool:
    return not p.sections or section in p.sections


def _qualifies(
    p: Promo, seats: Sequence[PricedSeat], subtotal: int, coupon: str, at: datetime
) -> bool:
    return (
        _running(p, at)
        and (not p.coupon_code or normalise_coupon(p.coupon_code) == coupon)
        and len(seats) >= p.min_seats
        and subtotal >= p.min_subtotal
        and (not p.sections or all(s.section in p.sections for s in seats))
    )


def _coupon_result(
    promotions: Promotions, coupon: str, best: Promo | None, subtotal: int, at: datetime
) -> str:
    if not coupon:
        return ""
    offer = next(
        (p for p in promotions.offers if normalise_coupon(p.coupon_code) == coupon), None
    )
    if offer is None:
        return "unknown"
    if offer is best:
        return "applied"
    if not _running(offer, at):
        return "expired"
    if subtotal < offer.min_subtotal:
        return "below_minimum"
    return "not_best"
