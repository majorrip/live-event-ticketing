"""Part C: signatures, repeats, wrong order, late money, tickets, and refunds on cancellation."""

import uuid

import pytest
from django.db import IntegrityError, connection, transaction

from ticketing import payments, tasks
from ticketing.models import (
    Booking,
    BookingSeat,
    Payment,
    Refund,
    Ticket,
    WebhookDelivery,
    WebhookEvent,
)

from .conftest import NOON, api, dhaka, hold, in_parallel, pay_ref, webhook

pytestmark = pytest.mark.django_db
LAST_YEAR = dhaka(2026, 12, 31, 23, 59, 59)
SECRET = "whsec_fullstack_test"


def buy(user, event, seats, coupon=""):
    """Hold, pay and issue tickets. Returns the booking id."""
    booking = hold(user, event, seats, coupon).json()
    ref = pay_ref(user, booking["id"])
    assert webhook(ref, booking["price"]["payable"] // 100).json() == {"outcome": "paid"}
    tasks.issue_tickets(booking["id"])
    return booking["id"]


def state(booking_id):
    return Booking.objects.get(pk=booking_id).status


@pytest.fixture
def held(event, customer, at):
    """X from the brief, held at LAST_YEAR with STAGE15: payable 7,220."""
    with at(LAST_YEAR):
        booking = hold(customer, event, "C-1 C-2 G-1 G-2 G-3", "STAGE15").json()
        yield booking["id"], pay_ref(customer, booking["id"])


def test_example_signature_of_appendix_c():
    body = (
        b'{"event_id":"evt_1001","type":"payment.succeeded","payment_ref":"PAY-1001","amount":7220}'
    )
    assert payments.sign(1798700000, body, SECRET) == (
        "80b3d49b457bfe360e0575fcdb493bc3e406db312494266eddb9018c71d6d7d4"
    )


def test_tc08_price_through_the_api(held, customer):
    price = api(customer).get(f"/api/bookings/{held[0]}").json()["price"]
    assert price == {
        "gross": 832500,
        "early_bird": 99900,
        "discount": 60000,
        "discount_label": "Coupon STAGE15",
        "service_fee": 15000,
        "vat": 34380,
        "payable": 722000,
        "coupon_result": "applied",
    }


def test_paid_only_by_the_webhook(held, customer):
    booking, ref = held
    assert state(booking) == "HELD"
    assert webhook(ref, 7220).status_code == 200
    assert state(booking) == "PAID"


def test_tc13_cancel_two_seats(event, customer, make_customer, at):
    for when, amounts in (
        (dhaka(2027, 1, 12, 19, 0, 0), (163605, 92710)),
        (dhaka(2027, 1, 12, 19, 0, 1), (90892, 51506)),
    ):
        user = make_customer()
        with at(LAST_YEAR):
            booking = buy(user, event, "C-1 C-2 G-1 G-2 G-3", "STAGE15")
        with at(when):
            url = f"/api/bookings/{booking}/cancel"
            r = api(user).post(url, {"seats": ["C-1", "G-3"]}, format="json")
            assert r.json()["refunded"] == sum(amounts)
            assert api(user).post(url, {"seats": ["C-1"]}, format="json").status_code == 409
            assert state(booking) == "PAID"
            assert Ticket.objects.filter(voided_at=None, booking_seat__booking=booking).count() == 3
            assert not BookingSeat.objects.filter(seat__label="C-1", active=True).exists()
            r = api(user).post(url, {"seats": ["C-2", "G-1", "G-2"]}, format="json")
            assert r.json()["booking"]["status"] == "CANCELLED"


def test_tc13_two_parallel_cancels_refund_once(transactional_db, event, customer, at):
    with at(LAST_YEAR):
        booking = buy(customer, event, "C-1 C-2")
        answers = in_parallel(
            *[
                lambda: api(customer).post(
                    f"/api/bookings/{booking}/cancel", {"seats": ["C-1"]}, format="json"
                )
            ]
            * 4
        )
    assert sorted(a.status_code for a in answers) == [200, 409, 409, 409]
    assert Refund.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_tc16_same_event_three_times_in_parallel(held):
    booking, ref = held
    event_id = uuid.uuid4().hex
    answers = in_parallel(*[lambda: webhook(ref, 7220, event_id=event_id)] * 3)
    assert [a.status_code for a in answers] == [200] * 3
    assert sorted(a.json()["outcome"] for a in answers) == ["duplicate", "duplicate", "paid"]
    assert WebhookEvent.objects.count() == 1 and WebhookDelivery.objects.count() == 3
    in_parallel(*[lambda: tasks.issue_tickets(booking)] * 3)
    tasks.issue_missing_tickets()
    assert state(booking) == "PAID"
    assert Payment.objects.filter(status="SUCCEEDED").count() == 1
    assert Ticket.objects.count() == 5
    assert Ticket.objects.values("booking_seat").distinct().count() == 5


def test_success_with_a_new_event_id_is_not_a_second_payment(held):
    _booking, ref = held
    webhook(ref, 7220)
    assert webhook(ref, 7220).json()["outcome"] == "already_settled"
    assert not Refund.objects.exists()


def test_tc17_failed_after_succeeded(held):
    booking, ref = held
    webhook(ref, 7220)
    assert webhook(ref, 7220, type="payment.failed").json()["outcome"] == "ignored"
    assert state(booking) == "PAID"


def test_succeeded_after_failed(held):
    booking, ref = held
    webhook(ref, 7220, type="payment.failed")
    assert state(booking) == "HELD"
    assert webhook(ref, 7220).json()["outcome"] == "paid"
    assert state(booking) == "PAID"


def test_second_payment_of_one_booking_is_refunded(held, customer):
    booking, first = held
    webhook(first, 7220, type="payment.failed")
    second = pay_ref(customer, booking)
    assert second != first
    assert webhook(second, 7220).json()["outcome"] == "paid"
    assert webhook(first, 7220).json()["outcome"] == "refund_due"
    assert Refund.objects.get().amount == 722000


def test_wrong_amount_is_not_confirmed_and_the_organizer_sees_why(held, event, organizer):
    booking, ref = held
    assert webhook(ref, 7219).json()["outcome"] == "amount_mismatch"
    assert state(booking) == "HELD"
    (issue,) = api(organizer).get(f"/api/organizer/events/{event.pk}/attention").json()
    assert (issue["expected_bdt"], issue["received_bdt"]) == (7220, 7219)
    assert "not confirmed" in issue["note"]


@pytest.mark.parametrize("worker_ran", [False, True])
def test_d3_late_payment_with_free_seats(held, at, worker_ran):
    booking, ref = held
    with at(dhaka(2027, 1, 1, 0, 9)):
        if worker_ran:
            tasks.sweep_expired_holds()
            assert state(booking) == "EXPIRED"
        webhook(ref, 7220)
    assert state(booking) == "PAID"
    assert BookingSeat.objects.filter(active=True).count() == 5


@pytest.mark.parametrize("sold", [False, True])
def test_tc18_late_payment_and_the_seats_are_gone(held, event, make_customer, organizer, at, sold):
    booking, ref = held
    with at(dhaka(2027, 1, 1, 0, 9)):
        if sold:
            other = buy(make_customer(), event, "C-1 C-2")
        else:
            other = hold(make_customer(), event, "C-1 C-2").json()["id"]
        assert webhook(ref, 7220).json()["outcome"] == "refund_due"
        assert state(other) == ("PAID" if sold else "HELD")
    assert state(booking) == "EXPIRED"
    assert BookingSeat.objects.filter(active=True, booking=other).count() == 2
    assert BookingSeat.objects.filter(active=True).count() == 2
    refund = Refund.objects.get()
    assert (refund.amount, refund.status, refund.payment.status) == (722000, "DUE", "REFUND_DUE")
    url = f"/api/organizer/payments/{refund.payment_id}/refunded"
    assert [api(organizer).post(url).status_code for _ in range(2)] == [204, 409]


def test_late_payment_takes_over_someone_elses_expired_hold(held, event, make_customer, at):
    booking, ref = held
    with at(dhaka(2027, 1, 1, 0, 9)):
        other = hold(make_customer(), event, "C-1 C-2 D-1").json()["id"]
    with at(dhaka(2027, 1, 1, 0, 18)):
        assert webhook(ref, 7220).json()["outcome"] == "paid_late"
    assert (state(booking), state(other)) == ("PAID", "EXPIRED")


@pytest.mark.django_db(transaction=True)
def test_late_payment_races_a_new_hold(event, make_customer, at):
    """Either the late payer or the new customer gets the seats, never both."""
    for _ in range(10):
        a, b = make_customer(), make_customer()
        with at(NOON):
            booking = hold(a, event, "C-1 C-2").json()
            ref = pay_ref(a, booking["id"])
        with at(dhaka(2026, 12, 28, 12, 9)):
            paid, held = in_parallel(
                lambda: webhook(ref, booking["price"]["payable"] // 100),
                lambda: hold(b, event, "C-2 C-1"),
            )
            assert (paid.json()["outcome"], held.status_code) in {
                ("paid", 409),
                ("paid_late", 409),
                ("refund_due", 201),
            }
            assert BookingSeat.objects.filter(active=True).count() == 2
            if held.status_code == 201:
                api(b).post(f"/api/bookings/{held.json()['id']}/release")
            else:
                api(a).post(
                    f"/api/bookings/{booking['id']}/cancel",
                    {"seats": ["C-1", "C-2"]},
                    format="json",
                )


def test_payment_after_release_is_refunded(held, customer):
    booking, ref = held
    api(customer).post(f"/api/bookings/{booking}/release")
    assert webhook(ref, 7220).json()["outcome"] == "refund_due"


def test_tc19_changed_body_or_old_timestamp(held):
    booking, ref = held
    now = int(LAST_YEAR.timestamp())
    assert webhook(ref, 7220, tamper=lambda b: b.replace(b"7220", b"7221")).status_code == 401
    # Same JSON, one extra space: the signature covers the raw bytes, not their meaning.
    assert webhook(ref, 7220, tamper=lambda b: b.replace(b":", b": ", 1)).status_code == 401
    assert webhook(ref, 7220, timestamp=now - 360).status_code == 401
    assert webhook(ref, 7220, timestamp=now + 360).status_code == 401
    assert state(booking) == "HELD"
    assert not WebhookEvent.objects.exists() and not WebhookDelivery.objects.exists()
    assert webhook(ref, 7220, timestamp=now - 300).status_code == 200


def test_crash_after_commit(held):
    """C3: paid and committed, but no answer was sent and no ticket job was queued."""
    _booking, ref = held
    webhook(ref, 7220, event_id="evt_c3")
    assert not Ticket.objects.exists()  # tests never queue jobs, just like the crash
    assert webhook(ref, 7220, event_id="evt_c3").json()["outcome"] == "duplicate"
    assert tasks.issue_missing_tickets() == 5
    assert tasks.issue_missing_tickets() == 0


def test_webhook_history_cannot_be_deleted(held):
    webhook(held[1], 7220)
    for model in (WebhookDelivery, WebhookEvent):
        with pytest.raises(IntegrityError, match="keeps every row"), transaction.atomic():
            model.objects.all()._raw_delete("default")


def test_unusable_but_signed_body_is_kept(held):
    assert webhook(held[1], "7220").status_code == 400
    assert WebhookDelivery.objects.get().event is None


def test_unknown_payment_is_kept(event):
    assert webhook("PAY-NOPE", 1).json()["outcome"] == "unknown_payment"


def test_no_payment_for_an_expired_hold(held, customer, at):
    with at(dhaka(2027, 1, 1, 0, 9)):
        assert (
            api(customer).post(f"/api/bookings/{held[0]}/pay").json()["error"]["code"] == "NOT_HELD"
        )


def test_coupon_keeps_the_price_of_the_hold_time(event, customer, at):
    with at(LAST_YEAR):
        booking = hold(customer, event, "C-1 C-2 G-1 G-2 G-3").json()["id"]
    with at(dhaka(2027, 1, 1, 0, 5)):  # early bird is over, but not for this hold
        url = f"/api/bookings/{booking}/coupon"
        assert (
            api(customer).post(url, {"coupon": "stage15"}, format="json").json()["price"]["payable"]
            == 722000
        )
        pay_ref(customer, booking)
        r = api(customer).post(url, {"coupon": ""}, format="json")
        assert r.json()["error"]["code"] == "PAYMENT_STARTED"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("path", ["/api/bookings/{}", "/api/bookings"])
def test_a_payment_during_a_page_load_never_shows_half_of_it(held, customer, path):
    """The webhook commits after the page has read the booking and before it reads the payment.
    The answer must be all old or all new. A mix would tell a customer who paid "Not paid yet"."""
    booking, ref = held
    fired = []

    def pay_in_between(execute, sql, params, many, context):
        if 'FROM "ticketing_payment"' in sql and not fired:
            fired.append(in_parallel(lambda: webhook(ref, 7220))[0].json()["outcome"])
        return execute(sql, params, many, context)

    client = api(customer)
    with connection.execute_wrapper(pay_in_between):
        seen = client.get(path.format(booking)).json()
    seen = seen[0] if isinstance(seen, list) else seen
    assert fired == ["paid"]
    assert (seen["status"], seen["payment"]["status"]) in {
        ("HELD", "PENDING"),
        ("PAID", "SUCCEEDED"),
    }
    assert client.get(f"/api/bookings/{booking}").json()["status"] == "PAID"
