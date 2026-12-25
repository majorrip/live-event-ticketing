"""Prints every answer of ANSWERS.md from the project's own code. Changes nothing: the bookings
are made in a fresh copy of the event inside a transaction that is rolled back."""

from collections import defaultdict
from datetime import UTC, date, datetime
from itertools import combinations
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.db import transaction

from ticketing import clock, reports
from ticketing.cancellations import cancel_seats, tier_of
from ticketing.models import User
from ticketing.payments import sign
from ticketing.pricing import percent
from ticketing.seat_rules import check_selection, free_runs
from ticketing.seed_data import load_appendix_b, read
from ticketing.venue import load_event


def bdt(poisha: int) -> str:
    return f"{poisha // 100:,}.{poisha % 100:02d}"


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **options):
        with transaction.atomic():
            data = read("winter_concert") | {"slug": "answers-copy"}
            organizer = User.objects.create_user("answers-org@localhost", role="organizer")
            customer = User.objects.create_user("answers@localhost")
            self.bookings(load_event(data, organizer), customer)
            transaction.set_rollback(True)
        self.fewest_single_seats()
        self.signature()

    def out(self, text: str = "") -> None:
        self.stdout.write(text)

    def bookings(self, event, customer) -> None:
        bookings = load_appendix_b(event, customer)
        self.out("Q1. Payable")
        for name, b in bookings.items():
            self.out(
                f"  {name}  {bdt(b.payable):>12}  {b.discount_label or '-'} [{b.coupon_result}]"
            )
        self.out(f"  Total {bdt(sum(b.payable for b in bookings.values())):>11}")

        self.out("\nQ2. Revenue per business day in Asia/Dhaka")
        period = reports.Period(date(2026, 12, 30), date(2027, 1, 10), event.timezone)
        for day in reports.daily(event, period):
            self.out(f"  {day['day']}  {bdt(day['revenue']):>12}  {day['bookings']} bookings")
        wrong = defaultdict(list)
        for name, b in bookings.items():
            assert b.paid_at
            local = b.paid_at.astimezone(ZoneInfo(event.timezone)).date()
            utc = b.paid_at.astimezone(UTC).date()
            if local != utc:
                wrong[f"{local} in Dhaka, {utc} in UTC"].append(name)
        for days, names in wrong.items():
            self.out(f"  Wrong day by UTC: {', '.join(names)} ({days})")

        b5 = bookings["B5"]
        after = b5.subtotal - b5.discount
        self.out("\nQ3. B5 step by step")
        for c in b5.seats.select_related("seat").order_by("seat__row__position", "seat__position"):
            self.out(
                f"  {c.seat.label}: price {bdt(c.list_price)}, early bird {bdt(c.early_bird)}, "
                f"net {bdt(c.net_price)}"
            )
        self.out(
            f"  gross {bdt(b5.gross)}, early bird {bdt(b5.early_bird)}, subtotal {bdt(b5.subtotal)}"
        )
        self.out(f"  {b5.discount_label}: {bdt(b5.discount)}; coupon: {b5.coupon_result}")
        self.out(
            f"  fee: 2.5% of {bdt(after)} = {after * 250 / 1_000_000:.4f} -> {bdt(b5.service_fee)}"
        )
        base = after + b5.service_fee
        self.out(f"  VAT: 5% of {bdt(base)} = {base * 500 / 1_000_000:.4f} -> {bdt(b5.vat)}")
        self.out(f"  sum {bdt(base + b5.vat)} -> payable {bdt(b5.payable)}")

        self.out("\nQ4. B2 cancels C-3 and C-4")
        at = datetime.fromisoformat("2027-01-12T13:00:01Z")
        with clock.freeze(at):
            bp, _ = tier_of(event, at)
            refunds = cancel_seats(bookings["B2"].pk, ["C-3", "C-4"])
        self.out(f"  Time left: {event.starts_at - at}; tier {bp / 100:.0f}%")
        for r in refunds:
            assert r.booking_seat
            net, label = r.booking_seat.net_price, r.booking_seat.seat.label
            self.out(f"  {label}: {bdt(net)} x {bp / 100:.0f}% = {bdt(percent(net, bp))}")
        self.out(f"  Refund {bdt(sum(r.amount for r in refunds))}")

        self.out("\nQ5. Occupancy after Q4")
        for s in reports.sections(event, period)["sections"]:
            self.out(f"  {s['name']:7} {s['sold']:3} of {s['seats']:3} = {s['occupancy']}%")

    def fewest_single_seats(self) -> None:
        """Q6 by brute force: try every set of sold seats, smallest first, and keep only the sets
        that single customers can really reach, one legal booking after another."""
        row = [(f"C-{n}", n) for n in range(1, 13)]
        labels = [label for label, _ in row]

        def allowed(taken: frozenset[str]) -> list[str]:
            """Plain rule: no section runs given, so the D2 exception is off."""
            return [
                s
                for s in labels
                if s not in taken and not check_selection({s}, [row], set(taken), 6)
            ]

        reachable = {frozenset[str]()}
        self.out("\nQ6. Row C, single seats only, plain rule")
        for size in range(13):
            stuck = [taken for taken in reachable if not allowed(taken)]
            self.out(
                f"  {size} sold: {len(reachable)} reachable arrangements, {len(stuck)} are stuck"
            )
            if stuck:
                sold = min(stuck, key=lambda t: sorted(int(s[2:]) for s in t))
                picture = " ".join("X" if s in sold else "." for s in labels)
                runs = [len(r) for r in free_runs(row, set(sold))]
                self.out(f"  Example: {picture}   free runs {runs}")
                break
            reachable = {taken | {s} for taken in reachable for s in allowed(taken)}
        three = min(max(len(r) for r in free_runs(row, set(c))) for c in combinations(labels, 3))
        self.out(
            f"  Any 3 sold seats leave a free run of at least {three}, and its end seat is bookable"
        )

    def signature(self) -> None:
        body = (
            b'{"event_id":"evt_1002","type":"payment.failed",'
            b'"payment_ref":"PAY-1002","amount":4060}'
        )
        self.out("\nQ7. Signature of the second example")
        self.out(f"  {sign(1798700300, body, 'whsec_fullstack_test')}")
