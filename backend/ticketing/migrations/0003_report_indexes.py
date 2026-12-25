from django.db import migrations, models
from django.db.models import F, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce


def count_seats(apps, schema_editor):
    Row, Seat = (apps.get_model("ticketing", n) for n in ("SeatRow", "Seat"))
    seats = Seat.objects.filter(row=OuterRef("pk")).values("row").annotate(n=models.Count("pk"))
    Row.objects.update(seat_count=Coalesce(Subquery(seats.values("n")), 0))


class Migration(migrations.Migration):
    dependencies = [("ticketing", "0002_guards")]
    operations = [
        migrations.AddField(
            "seatrow",
            "seat_count",
            models.PositiveIntegerField(default=0, help_text="Set when the venue is loaded"),
            preserve_default=False,
        ),
        migrations.RunPython(count_seats, migrations.RunPython.noop),
        migrations.AddIndex(
            "booking",
            models.Index(
                "event",
                F("paid_at").desc(),
                F("id").desc(),
                include=["payable", "status"],
                condition=Q(paid_at__isnull=False),
                name="booking_sales",
            ),
        ),
        migrations.AddIndex(
            "bookingseat",
            models.Index(
                fields=["section", "sold_at"], condition=Q(active=True), name="seat_sales"
            ),
        ),
        migrations.AddIndex(
            "bookingseat",
            models.Index(
                fields=["booking"], condition=Q(cancelled_at__isnull=False), name="seat_cancelled"
            ),
        ),
    ]
