"""Appendix C: how the fake gateway behaves, seen from the outside."""

import io
import urllib.error
from datetime import timedelta

import pytest
from django.test import Client

from gateway import tasks
from gateway.client import open_checkout
from gateway.models import Delivery
from ticketing import clock
from ticketing.payments import verify

from .conftest import NOON

pytestmark = pytest.mark.django_db


@pytest.fixture
def sent(monkeypatch):
    """Catches webhooks and queued jobs. Set `sent.answer` to the status we reply with."""

    class Sent(list):
        answer = 200
        queued: list = []

    calls = Sent()
    calls.queued = []

    class Answer(io.BytesIO):
        status = 200

    def urlopen(request, timeout):
        calls.append(request)
        if calls.answer != 200:
            raise urllib.error.HTTPError(request.full_url, calls.answer, "no", {}, None)
        return Answer()

    def enqueue(task, *args, countdown=0):
        calls.queued.append((task, args, countdown))

    monkeypatch.setattr("gateway.tasks.urllib.request.urlopen", urlopen)
    monkeypatch.setattr("gateway.tasks.enqueue", enqueue)
    monkeypatch.setattr("gateway.views.enqueue", enqueue)
    return calls


def press(choice):
    url = open_checkout("PAY-1", 7220, "Concert", "/bookings/1")
    assert Client().post(url, {"choice": choice}).status_code == 302
    return Delivery.objects.order_by("pk")


def test_retries_five_times_with_growing_delays_and_a_new_signature(sent):
    sent.answer = 500
    (delivery,) = press("succeed")
    delays, moment = [], NOON
    for _ in range(6):
        with clock.freeze(moment):
            tasks.deliver(delivery.pk)
            last = sent[-1]
            verify(last.headers["X-timestamp"], last.headers["X-signature"], last.data)
        if len(sent.queued) > len(delays) + 1:
            delays.append(sent.queued[-1][2])
            moment += timedelta(seconds=delays[-1])
    assert len(sent) == 6  # the first try and five retries, then it gives up
    assert len(delays) == 5 and delays == sorted(set(delays))
    assert len({r.data for r in sent}) == 1  # same event_id, same body
    assert len({r.headers["X-timestamp"] for r in sent}) == 6
    assert len({r.headers["X-signature"] for r in sent}) == 6


def test_stops_after_a_2xx(sent):
    (delivery,) = press("succeed")
    tasks.deliver(delivery.pk)
    assert tasks.deliver(delivery.pk) == "already delivered"
    assert len(sent) == 1 and len(sent.queued) == 1


def test_the_buttons(sent):
    page = Client().get(open_checkout("PAY-1", 7220, "Concert", "/")).content.decode()
    for text in ("Succeed<", "Fail<", "send the webhook twice", "after 9 minutes"):
        assert text in page
    assert "Test hook" not in page  # only when ALLOW_TEST_CLOCK=1


def test_twice_sends_one_event_two_times(sent):
    first, second = press("twice")
    assert first.event_id == second.event_id
    assert len(sent.queued) == 2


def test_late_waits_nine_minutes_and_fail_says_so(sent):
    press("late")
    assert sent.queued[0][2] == 540
    url = open_checkout("PAY-2", 1, "Concert", "/")
    Client().post(url, {"choice": "fail"})
    Client().post(url, {"choice": "succeed"})  # a second answer to the same payment is ignored
    assert [d.type for d in Delivery.objects.filter(charge__payment_ref="PAY-2")] == [
        "payment.failed"
    ]
