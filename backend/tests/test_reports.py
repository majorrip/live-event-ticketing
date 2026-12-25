"""TC-22: the number of SQL queries does not depend on the number of rows."""

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.models import Sum
from django.test.utils import CaptureQueriesContext

from ticketing.models import Booking, Event
from ticketing.quotes import price_seats
from ticketing.reports import occupancy, sales_range

from .conftest import api


@pytest.fixture
def big(transactional_db, organizer):
    call_command(
        "seed_big", bookings=2_000, organizer=organizer.email, stdout=open("/dev/null", "w")
    )
    return Event.objects.get()


def test_tc22_same_queries_for_10_and_100_rows(big, organizer):
    first, last = sales_range(big)
    client, base = api(organizer), f"/api/organizer/events/{big.pk}"

    def count(path, expected_rows=None):
        with CaptureQueriesContext(connection) as queries:
            r = client.get(f"{base}/{path}first={first}&last={last}")
        assert r.status_code == 200
        if expected_rows:
            assert len(r.json()["results"]) == expected_rows
        return len(queries)

    assert count("bookings?size=10&", 10) == count("bookings?size=100&", 100) <= 10
    assert count("daily?") <= 5
    assert count("sections?") <= 8


def test_reports_agree_with_the_table_and_the_price_engine(big, organizer):
    first, last = sales_range(big)
    client, base = api(organizer), f"/api/organizer/events/{big.pk}"
    days = client.get(f"{base}/daily?first={first}&last={last}").json()["days"]
    paid = Booking.objects.filter(event=big, paid_at__isnull=False)
    assert sum(d["bookings"] for d in days) == paid.count() == 2_000
    assert sum(d["revenue"] for d in days) == paid.aggregate(t=Sum("payable"))["t"]

    for b in paid.prefetch_related("seats__seat__row__section")[:50]:
        price = price_seats(big, [c.seat for c in b.seats.all()], "", b.created_at)
        assert (b.gross, b.service_fee, b.vat, b.payable) == (
            price.gross,
            price.service_fee,
            price.vat,
            price.payable,
        )

    seen, cursor = [], ""
    while cursor is not None:
        page = client.get(
            f"{base}/bookings?first={first}&last={last}&size=100&cursor={cursor}"
        ).json()
        seen += [r["id"] for r in page["results"]]
        cursor = page["next"]
    assert len(seen) == len(set(seen)) == 2_000  # nothing skipped, nothing twice


def test_occupancy_rounds_half_up():
    assert [occupancy(*x) for x in ((8, 20), (5, 48), (1, 3), (0, 9), (0, 0))] == [
        "40.00",
        "10.42",
        "33.33",
        "0.00",
        "0.00",
    ]
