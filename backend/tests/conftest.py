import json
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from rest_framework.test import APIClient

from ticketing import clock
from ticketing.models import User
from ticketing.payments import sign
from ticketing.redis import client as redis_client
from ticketing.seed_data import read
from ticketing.venue import load_event

DHAKA = ZoneInfo("Asia/Dhaka")


def dhaka(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=DHAKA)


NOON = dhaka(2026, 12, 28, 12)


@pytest.fixture(autouse=True)
def quiet_infrastructure(monkeypatch, settings):
    """Tests run jobs by hand. The rate limit counters live in Redis, so clear them."""
    settings.ALLOW_TEST_CLOCK = False
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    monkeypatch.setattr("ticketing.payments.enqueue", lambda *a, **k: None)
    for key in redis_client().scan_iter("limit:*"):
        redis_client().delete(key)


@pytest.fixture
def at():
    """Freeze the server clock: `with at(dhaka(...))`."""
    return clock.freeze


@pytest.fixture
def organizer(db):
    return User.objects.create_user("org@test.dev", "pw", role="organizer")


@pytest.fixture
def event(organizer):
    return load_event(read("winter_concert"), organizer)


@pytest.fixture
def make_customer(db) -> Callable[[], User]:
    return lambda: User.objects.create_user(f"{uuid.uuid4().hex}@test.dev", "pw")


@pytest.fixture
def customer(make_customer):
    return make_customer()


def api(user: User | None = None) -> APIClient:
    client = APIClient()
    if user:
        client.force_login(user)
    return client


def hold(user, event, seats, coupon="", key=None):
    labels = seats.split() if isinstance(seats, str) else seats
    return api(user).post(
        "/holds",
        {"event": event.pk, "seats": labels, "coupon": coupon},
        format="json",
        headers={"Idempotency-Key": key or uuid.uuid4().hex},
    )


def pay_ref(user, booking_id) -> str:
    url = api(user).post(f"/api/bookings/{booking_id}/pay").json()["pay_url"]
    return url.rsplit("/", 1)[1]


def webhook(ref, amount, type="payment.succeeded", event_id=None, timestamp=None, tamper=None):
    body = json.dumps(
        {
            "event_id": event_id or f"evt_{uuid.uuid4().hex}",
            "type": type,
            "payment_ref": ref,
            "amount": amount,
        },
        separators=(",", ":"),
    ).encode()
    timestamp = timestamp if timestamp is not None else int(clock.now().timestamp())
    signature = sign(timestamp, body)
    return APIClient().generic(
        "POST",
        "/webhooks/payment",
        tamper(body) if tamper else body,
        content_type="application/json",
        headers={"X-Timestamp": str(timestamp), "X-Signature": signature},
    )


def in_parallel(*calls: Callable):
    """Run every call at the same instant, each in its own thread and database connection."""
    barrier = threading.Barrier(len(calls))

    def run(call):
        try:
            connection.ensure_connection()
            barrier.wait(timeout=20)
            return call()
        finally:
            connection.close()

    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result(timeout=60) for f in [pool.submit(run, c) for c in calls]]
