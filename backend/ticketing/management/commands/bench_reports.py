import statistics
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from ticketing.models import Event
from ticketing.reports import sales_range

from .seed_big import SLUG


class Command(BaseCommand):
    help = "Time every report endpoint on the big event and count its SQL queries."

    def add_arguments(self, parser):
        parser.add_argument("--runs", type=int, default=15)

    def handle(self, *args, runs, **options):
        settings.ALLOWED_HOSTS = ["testserver"]
        event = Event.objects.select_related("organizer").get(slug=SLUG)
        client = Client()
        client.force_login(event.organizer)
        sales = sales_range(event)
        assert sales
        first, last = sales
        period = f"first={first}&last={last}"
        base = f"/api/organizer/events/{event.pk}"
        cases = {
            "daily, full range": f"{base}/daily?{period}",
            "sections, full range": f"{base}/sections?{period}",
            "bookings, 10 rows": f"{base}/bookings?{period}&size=10",
            "bookings, 100 rows": f"{base}/bookings?{period}&size=100",
            "bookings, cancelled": f"{base}/bookings?{period}&status=CANCELLED",
            "bookings, partly cancelled": f"{base}/bookings?{period}&status=partly_cancelled",
            "bookings, email: one person": f"{base}/bookings?{period}&email=fan12345@",
            "bookings, email: many people": f"{base}/bookings?{period}&email=fan12",
            "bookings, email: a third of all": f"{base}/bookings?{period}&email=inbox",
            "bookings, email: nobody": f"{base}/bookings?{period}&email=zzz",
            "attention": f"{base}/attention",
            "events": "/api/organizer/events",
        }
        page = client.get(f"{base}/bookings?{period}&size=25").json()
        deep = self.page_5000(event)
        cases["bookings, page 2"] = f"{base}/bookings?{period}&size=25&cursor={page['next']}"
        cases["bookings, page 5,000"] = f"{base}/bookings?{period}&size=25&cursor={deep}"
        self.stdout.write(f"{'endpoint':34}{'median ms':>10}{'worst ms':>10}{'queries':>9}")
        for name, url in cases.items():
            times = []
            for _ in range(runs):
                started = time.perf_counter()
                response = client.get(url)
                times.append((time.perf_counter() - started) * 1000)
                assert response.status_code == 200, (name, response.content[:300])
            with CaptureQueriesContext(connection) as queries:
                client.get(url)
            worst = max(times)
            flag = "  OVER 300 ms" if worst >= 300 else ""
            self.stdout.write(
                f"{name:34}{statistics.median(times):10.1f}{worst:10.1f}{len(queries):9}{flag}"
            )

    def page_5000(self, event) -> str:
        from ticketing.models import Booking
        from ticketing.reports import _encode

        rows = Booking.objects.filter(event=event, paid_at__isnull=False)
        return _encode(rows.order_by("-paid_at", "-pk")[4999 * 25 - 1])
