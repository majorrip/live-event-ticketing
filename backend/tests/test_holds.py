"""Part A through the HTTP API on a real PostgreSQL."""

import uuid

import pytest
from django.db import IntegrityError, transaction

from ticketing.models import Booking, BookingSeat, Seat

from .conftest import NOON, dhaka, hold, in_parallel
from .conftest import api as client

pytestmark = pytest.mark.django_db


def violations(response):
    return [(v["rule"], v["seats"]) for v in response.json()["error"]["violations"]]


@pytest.fixture(autouse=True)
def noon(at):
    with at(NOON):
        yield


def test_tc01_seven_seats(event, customer):
    r = hold(customer, event, "C-1 C-2 C-3 C-4 C-5 C-6 C-7")
    assert r.status_code == 422
    assert [v[0] for v in violations(r)] == ["MAX_SEATS"]
    assert not Booking.objects.exists()


def test_tc02_leaves_c5_alone_then_allowed(event, customer, make_customer):
    assert hold(make_customer(), event, "C-1 C-2 C-3 C-4").status_code == 201
    r = hold(customer, event, "C-6 C-7")
    assert r.status_code == 422
    assert violations(r) == [("LONELY_SEAT", ["C-5"])]
    assert hold(customer, event, "C-5 C-6").status_code == 201


def test_tc03_both_lonely_seats_listed(event, customer):
    r = hold(customer, event, "D-2 D-3 D-5")
    assert violations(r) == [("LONELY_SEAT", ["D-1"]), ("LONELY_SEAT", ["D-4"])]


def test_tc04_seat_that_was_already_alone(event, customer, make_customer):
    f = {s.label: s for s in Seat.objects.filter(event=event, row__label="F")}
    first = hold(make_customer(), event, "F-1 F-2 F-3").json()["id"]
    BookingSeat.objects.filter(booking=first, seat=f["F-2"]).update(active=False)
    assert hold(customer, event, "F-2").status_code == 201


def test_d2_last_pair_of_a_section_can_be_split(event, make_customer):
    for start in range(1, 9, 4):
        assert (
            hold(make_customer(), event, [f"A-{n}" for n in range(start, start + 4)]).status_code
            == 201
        )
    # Row B is still empty, so a single customer has other choices in VIP.
    assert violations(hold(make_customer(), event, "A-9")) == [("LONELY_SEAT", ["A-10"])]
    for start in (1, 6):
        assert (
            hold(make_customer(), event, [f"B-{n}" for n in range(start, start + 5)]).status_code
            == 201
        )
    assert hold(make_customer(), event, "A-9").status_code == 201


def test_taken_and_other_rules_are_reported_together(event, customer, make_customer):
    hold(make_customer(), event, "C-1 C-2")
    r = hold(customer, event, "C-1 C-4 Q-9")
    assert r.status_code == 409
    assert violations(r) == [
        ("UNKNOWN_SEAT", ["Q-9"]),
        ("SEAT_TAKEN", ["C-1"]),
        ("LONELY_SEAT", ["C-3"]),
    ]


def test_tc14_expired_hold_is_free_without_the_worker(event, customer, make_customer, at):
    first = hold(customer, event, "C-1 C-2 G-1").json()
    with at(dhaka(2026, 12, 28, 12, 7, 59)):
        assert hold(make_customer(), event, "C-1 C-2").status_code == 409
    with at(dhaka(2026, 12, 28, 12, 8, 0)):
        assert hold(make_customer(), event, "C-1 C-2").status_code == 201
        assert client(customer).get(f"/api/bookings/{first['id']}").json()["status"] == "EXPIRED"
        assert hold(make_customer(), event, "G-1").status_code == 201


def test_tc15_same_key_same_answer(event, customer):
    a = hold(customer, event, "C-1 C-2", key="k1")
    b = hold(customer, event, "C-2 C-1", key="k1")
    assert (a.status_code, a.content) == (b.status_code, b.content)
    assert Booking.objects.count() == 1
    assert hold(customer, event, "C-5 C-6", key="k1").json()["error"]["code"] == "KEY_REUSED"


def test_key_is_required_and_belongs_to_one_account(event, customer, make_customer):
    r = client(customer).post("/holds", {"event": event.pk, "seats": ["C-1"]}, format="json")
    assert r.json()["error"]["code"] == "NO_KEY"
    assert hold(customer, event, "C-1", key="same").status_code == 201
    assert hold(make_customer(), event, "D-1", key="same").status_code == 201


def test_no_holds_after_the_start(event, customer, at):
    with at(event.starts_at):
        assert hold(customer, event, "C-1").json()["error"]["code"] == "SALES_CLOSED"


def test_hold_rate_limit(event, customer):
    codes = [hold(customer, event, "C-1").status_code for _ in range(event.holds_per_minute + 1)]
    assert codes[0] == 201 and codes[-1] == 429 and codes.count(429) == 1


def test_release_frees_the_seats(event, customer, make_customer):
    booking = hold(customer, event, "C-1 C-2").json()["id"]
    assert client(customer).post(f"/api/bookings/{booking}/release").json()["status"] == "RELEASED"
    assert hold(make_customer(), event, "C-1 C-2").status_code == 201


def test_database_alone_refuses_a_double_sale_and_an_illegal_move(event, customer, make_customer):
    hold(customer, event, "C-1 C-2")
    other = hold(make_customer(), event, "D-1").json()["id"]
    seat = Seat.objects.select_related("row").get(event=event, label="C-1")
    with pytest.raises(IntegrityError, match="one_active_claim_per_seat"), transaction.atomic():
        BookingSeat.objects.create(
            booking_id=other,
            seat=seat,
            section=seat.row.section,
            list_price=1,
            early_bird=0,
            net_price=1,
        )
    with pytest.raises(IntegrityError, match="illegal booking transition"), transaction.atomic():
        Booking.objects.filter(pk=other).update(status="CANCELLED", paid_at=NOON)


# --- real parallel connections --------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_tc05_fifty_customers_one_winner(event, make_customer):
    users = [make_customer() for _ in range(50)]
    answers = in_parallel(*[lambda u=u: hold(u, event, "C-1 C-2") for u in users])
    assert sorted(a.status_code for a in answers) == [201] + [409] * 49
    for a in answers:
        if a.status_code == 409:
            assert violations(a) == [("SEAT_TAKEN", ["C-1", "C-2"])]
    assert BookingSeat.objects.filter(active=True).count() == 2


@pytest.mark.django_db(transaction=True)
def test_tc06_never_leaves_e3_alone(event, make_customer):
    for _ in range(20):
        a, b = make_customer(), make_customer()
        answers = in_parallel(lambda: hold(a, event, "E-1 E-2"), lambda: hold(b, event, "E-4 E-5"))
        assert sorted(r.status_code for r in answers) == [201, 422]
        loser = next(r for r in answers if r.status_code == 422)
        assert violations(loser) == [("LONELY_SEAT", ["E-3"])]
        winner = next(r for r in answers if r.status_code == 201)
        assert (
            client(a if winner is answers[0] else b)
            .post(f"/api/bookings/{winner.json()['id']}/release")
            .status_code
            == 200
        )


@pytest.mark.django_db(transaction=True)
def test_tc07_opposite_order_no_deadlock(event, make_customer):
    for _ in range(20):
        a, b = make_customer(), make_customer()
        answers = in_parallel(
            lambda: hold(a, event, ["C-1", "C-2", "C-3"]),
            lambda: hold(b, event, ["C-3", "C-2", "C-1"]),
        )
        assert sorted(r.status_code for r in answers) == [201, 409]
        winner = 0 if answers[0].status_code == 201 else 1
        client([a, b][winner]).post(f"/api/bookings/{answers[winner].json()['id']}/release")


@pytest.mark.django_db(transaction=True)
def test_many_rows_in_opposite_order_no_deadlock(event, make_customer):
    """Holds that cross in several rows are where a missing lock order would show."""
    for _ in range(10):
        a, b = make_customer(), make_customer()
        codes = [
            r.status_code
            for r in in_parallel(
                lambda: hold(a, event, "C-1 D-1 E-1"), lambda: hold(b, event, "E-1 D-1 C-1")
            )
        ]
        assert sorted(codes) == [201, 409]
        for booking in Booking.objects.filter(status="HELD"):
            client(booking.user).post(f"/api/bookings/{booking.pk}/release")


@pytest.mark.django_db(transaction=True)
def test_tc15_double_click_in_parallel(event, customer):
    key = uuid.uuid4().hex
    answers = in_parallel(*[lambda: hold(customer, event, "C-1 C-2", key=key)] * 5)
    assert {a.status_code for a in answers} == {201}
    assert len({a.content for a in answers}) == 1
    assert Booking.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_expired_hold_is_taken_over_by_exactly_one(event, customer, make_customer, at):
    hold(customer, event, "C-1 C-2 D-1")
    with at(dhaka(2026, 12, 28, 12, 9)):
        users = [make_customer() for _ in range(8)]
        answers = in_parallel(
            *[
                lambda u=u, s=s: hold(u, event, s)
                for u, s in zip(users, ["C-1 C-2", "D-1"] * 4, strict=False)
            ]
        )
    assert sorted(a.status_code for a in answers) == [201, 201] + [409] * 6


def test_holds_work_while_redis_is_down(event, customer, settings, monkeypatch):
    """Redis carries messages and limits. Without it we lose speed, never a sale."""
    import redis

    dead = redis.Redis(port=1, socket_connect_timeout=1)
    monkeypatch.setattr("ticketing.redis.client", lambda: dead)
    monkeypatch.setattr("ticketing.limits.client", lambda: dead)
    settings.CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": ["redis://localhost:1"]},
        }
    }
    assert hold(customer, event, "C-1 C-2").status_code == 201
