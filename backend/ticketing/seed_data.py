"""Demo accounts and the Appendix B bookings, made through the real hold and webhook code."""

import json
import uuid
from datetime import datetime
from pathlib import Path

from django.conf import settings

from . import clock
from .holds import create_hold
from .models import Booking, Event, User
from .payments import receive_webhook, sign, start_payment
from .tasks import issue_tickets

SEED_DIR = Path(settings.BASE_DIR) / "seed"

# Public demo logins, listed in the README on purpose.
DEMO_USERS = [
    ("customer@example.com", "Test Customer", "customer"),
    ("customer2@example.com", "Second Customer", "customer"),
    ("organizer@example.com", "Test Organizer", "organizer"),
    ("organizer2@example.com", "Other Organizer", "organizer"),
]
DEMO_PASSWORD = "concert-demo"

APPENDIX_B = [
    ("B1", "2026-12-30T17:45:00Z", "A-1 A-2", ""),
    ("B2", "2026-12-30T18:15:00Z", "C-1 C-2 C-3 C-4", "STAGE15"),
    ("B3", "2026-12-31T17:59:59Z", "G-1 G-2 G-3", "STAGE15"),
    ("B4", "2026-12-31T18:00:00Z", "G-4 G-5 G-6", "STAGE15"),
    ("B5", "2027-01-09T18:00:00Z", "D-5 D-6 D-7 H-8", "STAGE15"),
    ("B6", "2027-01-10T06:30:00Z", "A-3 A-4 A-5 A-6 A-7 A-8", ""),
]


def read(name: str) -> dict:
    return json.loads((SEED_DIR / f"{name}.json").read_text())


def pay(booking: Booking) -> None:
    """Pay as the gateway would: a signed webhook, not a direct status change."""
    payment = start_payment(booking.pk)
    body = json.dumps(
        {
            "event_id": f"evt_{uuid.uuid4().hex}",
            "type": "payment.succeeded",
            "payment_ref": payment.ref,
            "amount": payment.amount_bdt,
        }
    ).encode()
    timestamp = int(clock.now().timestamp())
    receive_webhook(str(timestamp), sign(timestamp, body), body)


def load_appendix_b(event: Event, user: User) -> dict[str, Booking]:
    bookings = {}
    for name, at, seats, coupon in APPENDIX_B:
        with clock.freeze(datetime.fromisoformat(at)):
            booking = create_hold(
                user, event, seats.split(), coupon, f"appendix-b-{event.pk}-{name}"
            )
            pay(booking)
            issue_tickets(str(booking.pk))
        booking.refresh_from_db()
        bookings[name] = booking
    return bookings
