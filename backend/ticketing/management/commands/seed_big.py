import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from ticketing.models import Event, SeatMapVersion, Section, User

SLUG = "big-test-event"
SECTIONS = 8
ROWS = 120  # per section
SEATS = 500  # per row; 8 * 120 * 500 = 480,000 seats

SQL = """
INSERT INTO ticketing_seatrow (event_id, section_id, label, position, seat_count)
SELECT %(event)s, s.id, 'S' || s.position || 'R' || r, (s.position - 1) * %(rows)s + r, %(seats)s
  FROM ticketing_section s, generate_series(1, %(rows)s) r WHERE s.event_id = %(event)s;

INSERT INTO ticketing_seat (event_id, row_id, label, number, position)
SELECT %(event)s, r.id, r.label || '-' || n, n, n
  FROM ticketing_seatrow r, generate_series(1, %(seats)s) n WHERE r.event_id = %(event)s
 ORDER BY r.position, n;

INSERT INTO ticketing_user (password, email, name, role)
SELECT '!', 'fan' || n || '@' || (ARRAY['mail', 'post', 'inbox'])[1 + n %% 3] || '.example',
       'Fan ' || n, 'customer'
  FROM generate_series(1, %(bookings)s / 4) n
    ON CONFLICT (email) DO NOTHING;

-- One line per booking: how many seats (1 to 3), who, and when in the last 90 days.
CREATE TEMP TABLE plan ON COMMIT DROP AS
SELECT n, gen_random_uuid() AS id, 1 + n %% 3 AS seats,
       sum(1 + n %% 3) OVER (ORDER BY n) - n %% 3 AS first_seat,
       %(now)s::timestamptz - random() * interval '90 days' AS at,
       1 + (n * 7919) %% (%(bookings)s / 4) AS fan
  FROM generate_series(1, %(bookings)s) n;

CREATE TEMP TABLE numbered ON COMMIT DROP AS
SELECT row_number() OVER (ORDER BY r.position, s.position) AS n, s.id AS seat_id,
       r.section_id, c.price
  FROM ticketing_seat s
  JOIN ticketing_seatrow r ON r.id = s.row_id
  JOIN ticketing_section c ON c.id = r.section_id
 WHERE s.event_id = %(event)s;
CREATE UNIQUE INDEX ON numbered (n);

CREATE TEMP TABLE lines ON COMMIT DROP AS
SELECT p.id AS booking_id, p.at, s.seat_id, s.section_id, s.price, p.n AS booking_no,
       s.n = p.first_seat AS is_first
  FROM plan p JOIN numbered s ON s.n BETWEEN p.first_seat AND p.first_seat + p.seats - 1;

-- Same arithmetic as pricing.py for an event without offers (half-up in integers).
INSERT INTO ticketing_booking (id, event_id, user_id, status, created_at, hold_expires_at,
    paid_at, tickets_issued_at, idempotency_key, request_hash, coupon, coupon_result, seat_count,
    gross, early_bird, discount, discount_label, service_fee, vat, payable)
SELECT p.id, %(event)s, u.id, 'PAID', p.at, p.at + interval '8 minutes', p.at + interval '2 minutes',
       p.at + interval '2 minutes', 'big-' || p.id, '', '', '', p.seats,
       g.gross, 0, 0, '', f.fee, v.vat, (g.gross + f.fee + v.vat + 50) / 100 * 100
  FROM plan p
  JOIN (SELECT booking_id, sum(price)::bigint AS gross FROM lines GROUP BY 1) g ON g.booking_id = p.id
  JOIN ticketing_user u
    ON u.email = 'fan' || p.fan || '@' || (ARRAY['mail', 'post', 'inbox'])[1 + p.fan %% 3] || '.example'
 CROSS JOIN LATERAL (SELECT least(greatest((g.gross * 250 + 5000) / 10000, 4000), 15000) AS fee) f
 CROSS JOIN LATERAL (SELECT ((g.gross + f.fee) * 500 + 5000) / 10000 AS vat) v;

-- About 3%% of the bookings cancelled their first seat a week later at 90%%.
INSERT INTO ticketing_bookingseat (booking_id, seat_id, section_id, active, list_price, early_bird,
    net_price, sold_at, cancelled_at)
SELECT booking_id, seat_id, section_id, NOT gone, price, 0, price, at + interval '2 minutes',
       CASE WHEN gone THEN at + interval '7 days' END
  FROM (SELECT *, is_first AND booking_no %% 32 = 0
                    AND at < %(now)s::timestamptz - interval '8 days' AS gone FROM lines) l;

INSERT INTO ticketing_payment (booking_id, ref, status, amount_bdt, received_bdt, note,
    created_at, settled_at)
SELECT id, 'BIG-' || id, 'SUCCEEDED', payable / 100, payable / 100, '', created_at, paid_at
  FROM ticketing_booking WHERE event_id = %(event)s;

INSERT INTO ticketing_refund (event_id, booking_id, booking_seat_id, payment_id, reason, status,
    percent_bp, amount, created_at, paid_at)
SELECT %(event)s, s.booking_id, s.id, p.id, 'CANCELLATION', 'PAID', 9000,
       (s.net_price * 9000 + 5000) / 10000, s.cancelled_at, s.cancelled_at
  FROM ticketing_bookingseat s
  JOIN ticketing_booking b ON b.id = s.booking_id AND b.event_id = %(event)s
  JOIN ticketing_payment p ON p.booking_id = b.id
 WHERE s.cancelled_at IS NOT NULL;

UPDATE ticketing_booking b SET status = 'CANCELLED', closed_at = paid_at + interval '7 days'
 WHERE event_id = %(event)s AND NOT EXISTS (
       SELECT 1 FROM ticketing_bookingseat s WHERE s.booking_id = b.id AND s.active);

INSERT INTO ticketing_ticket (booking_seat_id, code, issued_at, voided_at)
SELECT s.id, upper(substr(md5(s.id::text || 'big'), 1, 20)), s.sold_at, s.cancelled_at
  FROM ticketing_bookingseat s
  JOIN ticketing_booking b ON b.id = s.booking_id AND b.event_id = %(event)s;
"""


class Command(BaseCommand):
    help = "Create a large test event with 200,000 paid bookings (Part F)."

    def add_arguments(self, parser):
        parser.add_argument("--bookings", type=int, default=200_000)
        parser.add_argument("--organizer", default="organizer@example.com")

    def handle(self, *args, bookings, organizer, **options):
        if Event.objects.filter(slug=SLUG).exists():
            self.stdout.write("The big test event is already there")
            return
        if not 4 <= bookings <= SECTIONS * ROWS * SEATS // 2:
            raise SystemExit("--bookings must be between 4 and 240000")
        from ticketing import clock

        started = time.monotonic()
        with transaction.atomic():
            event = Event.objects.create(
                organizer=User.objects.get(email=organizer),
                slug=SLUG,
                name="Big Test Event",
                venue_name="Load test",
                starts_at=clock.now() + timedelta(days=60),
                is_listed=False,
                max_seats_per_booking=6,
                hold_seconds=480,
                holds_per_minute=10,
                service_fee_bp=250,
                service_fee_min=4_000,
                service_fee_max=15_000,
                vat_bp=500,
            )
            SeatMapVersion.objects.create(event=event)
            for n in range(1, SECTIONS + 1):
                Section.objects.create(
                    event=event, name=f"Block {n}", price=(SECTIONS + 1 - n) * 50_000, position=n
                )
            with connection.cursor() as cur:
                values = {
                    "event": event.pk,
                    "rows": ROWS,
                    "seats": SEATS,
                    "bookings": bookings,
                    "now": clock.now(),
                }
                for statement in SQL.split(";\n"):
                    if statement.strip():
                        cur.execute(statement, values)
        with connection.cursor() as cur:
            # Refresh planner statistics and the visibility map that index-only scans rely on.
            cur.execute("VACUUM (ANALYZE)")
        self.stdout.write(
            self.style.SUCCESS(
                f"{bookings:,} bookings in event {event.pk} "
                f"after {time.monotonic() - started:.0f} s"
            )
        )
