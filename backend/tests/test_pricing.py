"""TC-08 to TC-13 on the pure engine, with the numbers of the brief."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from ticketing.pricing import (
    PricedSeat,
    Promo,
    Promotions,
    percent,
    price_booking,
    refund_percent,
    split,
)

DHAKA = ZoneInfo("Asia/Dhaka")
NEW_YEAR = datetime(2027, 1, 1, tzinfo=DHAKA)
BEFORE = NEW_YEAR - timedelta(seconds=1)
EVENT = datetime(2027, 1, 15, 19, tzinfo=DHAKA)
TIERS = [(72 * 3600, 9000), (24 * 3600, 5000)]

RULES = Promotions(
    offers=(
        Promo(
            "P1", "Early bird", True, 1200, sections=frozenset({"GOLD", "SILVER"}), ends_at=NEW_YEAR
        ),
        Promo("P2", "Group", False, 800, min_seats=4, tie_rank=1),
        Promo(
            "P3",
            "Coupon",
            False,
            1500,
            coupon_code="STAGE15",
            min_subtotal=500_000,
            max_discount=60_000,
            ends_at=datetime(2027, 1, 10, tzinfo=DHAKA),
            tie_rank=2,
        ),
    ),
    service_fee_bp=250,
    service_fee_min=4_000,
    service_fee_max=15_000,
    vat_bp=500,
)
SECTIONS = {
    **dict.fromkeys("AB", ("VIP", 350_000)),
    **dict.fromkeys("CDEF", ("GOLD", 225_000)),
    **dict.fromkeys("GHJKLM", ("SILVER", 127_500)),
}


def seats(*labels: str) -> list[PricedSeat]:
    return [
        PricedSeat(label, *SECTIONS[label[0]], order=(ord(label[0]), int(label[2:])))
        for label in labels
    ]


X = seats("C-1", "C-2", "G-1", "G-2", "G-3")
Y = seats(*[f"A-{n}" for n in range(1, 7)])
Z = seats("H-1", "H-2", "H-3", "H-4")


def test_tc08_coupon_beats_group():
    p = price_booking(X, RULES, "STAGE15", BEFORE)
    assert (p.gross, p.early_bird, p.subtotal) == (832_500, 99_900, 732_600)
    assert (p.discount_key, p.discount) == ("P3", 60_000)
    assert percent(p.subtotal, 800) == 58_608  # the group discount it beat
    assert (p.service_fee, p.vat, p.payable) == (15_000, 34_380, 722_000)
    assert p.coupon_result == "applied"


def test_tc09_group_beats_coupon_and_early_bird_is_over():
    p = price_booking(X, RULES, "STAGE15", NEW_YEAR)
    assert (p.early_bird, p.subtotal) == (0, 832_500)
    assert (p.discount_key, p.discount) == ("P2", 66_600)
    assert (p.service_fee, p.vat, p.payable) == (15_000, 39_045, 819_900)
    assert p.coupon_result == "not_best"


def test_tc10():
    p = price_booking(Y, RULES, "STAGE15", NEW_YEAR)
    assert (p.discount_key, p.discount, p.vat, p.payable) == ("P2", 168_000, 97_350, 2_044_400)


def test_tc11_subtotal_too_low_for_coupon():
    p = price_booking(Z, RULES, "STAGE15", BEFORE)
    assert (p.subtotal, p.discount_key, p.discount) == (448_800, "P2", 35_904)
    assert (p.service_fee, p.vat, p.payable) == (10_322, 21_161, 444_400)
    assert p.coupon_result == "below_minimum"


def test_tc12_net_prices():
    p = price_booking(list(reversed(X)), RULES, "STAGE15", BEFORE)  # input order must not matter
    assert {s.label: s.net for s in p.seats} == {
        "C-1": 181_783,
        "C-2": 181_784,
        "G-1": 103_011,
        "G-2": 103_011,
        "G-3": 103_011,
    }
    assert sum(s.net for s in p.seats) == 672_600


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        (datetime(2027, 1, 12, 19, 0, 0, tzinfo=DHAKA), [163_605, 92_710]),
        (datetime(2027, 1, 12, 19, 0, 1, tzinfo=DHAKA), [90_892, 51_506]),
        (EVENT - timedelta(hours=24), [90_892, 51_506]),
        (EVENT - timedelta(hours=23, minutes=59, seconds=59), [0, 0]),
    ],
)
def test_tc13_refund_tiers(at, expected):
    bp, _ = refund_percent(TIERS, EVENT, at)
    assert [percent(net, bp) for net in (181_783, 103_011)] == expected


def test_coupon_ends_exactly_at_its_deadline():
    end = datetime(2027, 1, 10, tzinfo=DHAKA)
    assert price_booking(X, RULES, " stage15 ", end).coupon_result == "expired"
    three = seats("D-1", "D-2", "D-3")
    assert price_booking(three, RULES, "STAGE15", end - timedelta(seconds=1)).discount == 60_000
    assert price_booking(three, RULES, "nope", end).coupon_result == "unknown"


def test_equal_discounts_go_to_the_group_offer():
    rules = Promotions(
        offers=(
            Promo("P3", "c", False, 800, coupon_code="X", tie_rank=2),
            Promo("P2", "g", False, 800, min_seats=4, tie_rank=1),
        ),
        service_fee_bp=0,
        service_fee_min=0,
        service_fee_max=0,
        vat_bp=0,
    )
    assert price_booking(Z, rules, "X", BEFORE).discount_key == "P2"


def test_split_is_exact_and_never_negative():
    for total in range(0, 400, 7):
        for weights in ([1, 1, 1], [5, 3, 2, 90], [0, 0], [7]):
            shares = split(total, weights)
            assert min(shares) >= 0
            assert sum(shares) == (total if sum(weights) else 0)


def test_fee_has_a_floor():
    assert price_booking(seats("G-1"), RULES, None, NEW_YEAR).service_fee == 4_000
