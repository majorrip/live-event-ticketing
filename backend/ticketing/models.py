"""Data model. All money is integer poisha. All times are timestamptz."""

import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import F, Q


class UserManager(BaseUserManager["User"]):
    def create_user(self, email: str, password: str | None = None, **extra) -> "User":
        user = self.model(email=email.strip().lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    class Role(models.TextChoices):
        CUSTOMER = "customer"
        ORGANIZER = "organizer"

    email = models.EmailField(unique=True)
    name = models.CharField(max_length=120, blank=True)
    role = models.CharField(max_length=10, choices=Role, default=Role.CUSTOMER)

    USERNAME_FIELD = "email"
    objects = UserManager()

    class Meta:
        indexes = [GinIndex(fields=["email"], opclasses=["gin_trgm_ops"], name="user_email_trgm")]


class Event(models.Model):
    organizer = models.ForeignKey(User, models.PROTECT, related_name="events")
    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=200)
    venue_name = models.CharField(max_length=200, blank=True)
    starts_at = models.DateTimeField()
    timezone = models.CharField(max_length=60, default="Asia/Dhaka")
    is_listed = models.BooleanField(default=True)

    # Limits
    max_seats_per_booking = models.PositiveSmallIntegerField()
    hold_seconds = models.PositiveIntegerField()
    holds_per_minute = models.PositiveIntegerField(help_text="Per account")

    # Charges. Rates are basis points: 250 = 2.5%.
    service_fee_bp = models.PositiveIntegerField()
    service_fee_min = models.BigIntegerField()
    service_fee_max = models.BigIntegerField()
    vat_bp = models.PositiveIntegerField()


class Section(models.Model):
    event = models.ForeignKey(Event, models.CASCADE, related_name="sections")
    name = models.CharField(max_length=60)
    price = models.BigIntegerField()
    position = models.PositiveIntegerField(help_text="Order from the stage")

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["event", "name"], name="section_name_per_event"),
            models.CheckConstraint(condition=Q(price__gte=0), name="section_price_not_negative"),
        ]


class SeatRow(models.Model):
    """One physical row. This is the row we lock to make seat decisions one at a time."""

    event = models.ForeignKey(Event, models.CASCADE, related_name="rows")
    section = models.ForeignKey(Section, models.CASCADE, related_name="rows")
    label = models.CharField(max_length=10)
    position = models.PositiveIntegerField(help_text="Order from the stage")
    seat_count = models.PositiveIntegerField(help_text="Set when the venue is loaded")

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["event", "label"], name="row_label_per_event")
        ]


class Seat(models.Model):
    """`position` gives neighbours: two seats touch when their positions differ by one.
    An aisle is a skipped position, so it acts as a wall."""

    event = models.ForeignKey(Event, models.CASCADE, related_name="seats")
    row = models.ForeignKey(SeatRow, models.CASCADE, related_name="seats")
    label = models.CharField(max_length=20)
    number = models.PositiveIntegerField()
    position = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "label"], name="seat_label_per_event"),
            models.UniqueConstraint(fields=["row", "position"], name="seat_position_per_row"),
        ]


class Promotion(models.Model):
    class Scope(models.TextChoices):
        SEAT = "seat", "Taken off each matching seat"
        BOOKING = "booking", "Taken off the booking; only the best one applies"

    event = models.ForeignKey(Event, models.CASCADE, related_name="promotions")
    key = models.CharField(max_length=20)
    label = models.CharField(max_length=80)
    scope = models.CharField(max_length=10, choices=Scope)
    percent_bp = models.PositiveIntegerField()
    coupon_code = models.CharField(max_length=40, blank=True)
    sections = models.ManyToManyField(Section, blank=True, help_text="Empty = all sections")
    min_seats = models.PositiveIntegerField(default=1)
    min_subtotal = models.BigIntegerField(default=0)
    max_discount = models.BigIntegerField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True, help_text="Exclusive")
    tie_rank = models.PositiveIntegerField(default=0, help_text="Lowest wins an equal discount")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "key"], name="promotion_key_per_event")
        ]


class RefundTier(models.Model):
    event = models.ForeignKey(Event, models.CASCADE, related_name="refund_tiers")
    min_seconds_before = models.PositiveIntegerField()
    percent_bp = models.PositiveIntegerField()

    class Meta:
        ordering = ["-min_seconds_before"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "min_seconds_before"], name="refund_tier_per_event"
            )
        ]


class Booking(models.Model):
    class Status(models.TextChoices):
        HELD = "HELD"
        PAID = "PAID"
        EXPIRED = "EXPIRED"
        RELEASED = "RELEASED"
        CANCELLED = "CANCELLED"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(Event, models.PROTECT, related_name="bookings")
    user = models.ForeignKey(User, models.PROTECT, related_name="bookings")
    status = models.CharField(max_length=10, choices=Status, default=Status.HELD)
    created_at = models.DateTimeField(help_text="Hold time; the price is fixed at this moment")
    hold_expires_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True, help_text="Expired, released or cancelled")
    tickets_issued_at = models.DateTimeField(null=True)

    idempotency_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)

    # Price snapshot
    coupon = models.CharField(max_length=40, blank=True)
    coupon_result = models.CharField(max_length=20, blank=True)
    seat_count = models.PositiveSmallIntegerField()
    gross = models.BigIntegerField()
    early_bird = models.BigIntegerField()
    discount = models.BigIntegerField()
    discount_label = models.CharField(max_length=80, blank=True)
    service_fee = models.BigIntegerField()
    vat = models.BigIntegerField()
    payable = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "idempotency_key"], name="one_hold_per_key"),
            models.CheckConstraint(
                condition=Q(status__in=["HELD", "PAID", "EXPIRED", "RELEASED", "CANCELLED"]),
                name="booking_status_known",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status__in=["PAID", "CANCELLED"], paid_at__isnull=False)
                    | Q(status__in=["HELD", "EXPIRED", "RELEASED"], paid_at__isnull=True)
                ),
                name="booking_paid_at_matches_status",
            ),
            models.CheckConstraint(
                condition=Q(payable__gte=0) & Q(payable=F("payable") / 100 * 100),
                name="booking_payable_whole_bdt",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="booking_by_user"),
            # Booking list in page order, and the daily report without touching the table.
            models.Index(
                "event",
                F("paid_at").desc(),
                F("id").desc(),
                include=["payable", "status"],
                condition=Q(paid_at__isnull=False),
                name="booking_sales",
            ),
            models.Index(
                fields=["hold_expires_at"], condition=Q(status="HELD"), name="booking_open_holds"
            ),
            models.Index(
                fields=["paid_at"],
                condition=Q(status="PAID", tickets_issued_at__isnull=True),
                name="booking_missing_tickets",
            ),
        ]

    @property
    def subtotal(self) -> int:
        return self.gross - self.early_bird


class BookingSeat(models.Model):
    """A booking's claim on a seat. `active` claims block the seat: see one_active_claim."""

    booking = models.ForeignKey(Booking, models.PROTECT, related_name="seats")
    seat = models.ForeignKey(Seat, models.PROTECT, related_name="claims")
    section = models.ForeignKey(Section, models.PROTECT, related_name="+")
    active = models.BooleanField(default=True)
    list_price = models.BigIntegerField()
    early_bird = models.BigIntegerField()
    net_price = models.BigIntegerField()
    sold_at = models.DateTimeField(null=True, help_text="Copy of booking.paid_at, for reports")
    cancelled_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["seat"], condition=Q(active=True), name="one_active_claim_per_seat"
            ),
            models.UniqueConstraint(fields=["booking", "seat"], name="seat_once_per_booking"),
        ]
        indexes = [
            models.Index(
                fields=["section", "sold_at"], condition=Q(active=True), name="seat_sales"
            ),
            models.Index(
                fields=["booking"],
                condition=Q(cancelled_at__isnull=False),
                name="seat_cancelled",
            ),
        ]


class Payment(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING"
        FAILED = "FAILED"
        SUCCEEDED = "SUCCEEDED"
        AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
        REFUND_DUE = "REFUND_DUE"
        REFUNDED = "REFUNDED"

    booking = models.ForeignKey(Booking, models.PROTECT, related_name="payments")
    ref = models.CharField(max_length=40, unique=True)
    status = models.CharField(max_length=20, choices=Status, default=Status.PENDING)
    amount_bdt = models.BigIntegerField()
    received_bdt = models.BigIntegerField(null=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField()
    settled_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["booking"], condition=Q(status="PENDING"), name="one_open_payment"
            ),
            models.UniqueConstraint(
                fields=["booking"], condition=Q(status="SUCCEEDED"), name="booking_paid_once"
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                condition=Q(status__in=["AMOUNT_MISMATCH", "REFUND_DUE"]),
                name="payment_needs_attention",
            )
        ]


class Refund(models.Model):
    class Reason(models.TextChoices):
        CANCELLATION = "CANCELLATION"
        UNUSED_PAYMENT = "UNUSED_PAYMENT", "Paid, but the seats could not be given"

    class Status(models.TextChoices):
        DUE = "DUE"
        PAID = "PAID"

    event = models.ForeignKey(Event, models.PROTECT, related_name="refunds")
    booking = models.ForeignKey(Booking, models.PROTECT, related_name="refunds")
    booking_seat = models.OneToOneField(BookingSeat, models.PROTECT, null=True)
    payment = models.ForeignKey(Payment, models.PROTECT, null=True, related_name="refunds")
    reason = models.CharField(max_length=20, choices=Reason)
    status = models.CharField(max_length=5, choices=Status)
    percent_bp = models.PositiveIntegerField()
    amount = models.BigIntegerField()
    created_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["payment"],
                condition=Q(reason="UNUSED_PAYMENT"),
                name="unused_payment_refunded_once",
            )
        ]
        indexes = [models.Index(fields=["event", "paid_at"], name="refund_by_event_day")]


class Ticket(models.Model):
    booking_seat = models.OneToOneField(BookingSeat, models.PROTECT, related_name="ticket")
    code = models.CharField(max_length=24, unique=True)
    issued_at = models.DateTimeField()
    voided_at = models.DateTimeField(null=True)


class WebhookEvent(models.Model):
    """One row per event_id. `outcome` says what we did with it, in words for the organizer."""

    event_id = models.CharField(max_length=100, unique=True)
    type = models.CharField(max_length=60)
    payment_ref = models.CharField(max_length=60, db_index=True)
    outcome = models.CharField(max_length=30, blank=True)
    note = models.TextField(blank=True)
    received_at = models.DateTimeField()


class WebhookDelivery(models.Model):
    """Every correctly signed request, repeats included. Append-only (a trigger blocks DELETE)."""

    event = models.ForeignKey(WebhookEvent, models.PROTECT, null=True, related_name="deliveries")
    raw_body = models.TextField()
    signed_at = models.BigIntegerField()
    received_at = models.DateTimeField()


class SeatMapVersion(models.Model):
    """Per-event counter. Bumped last in a transaction, so numbers follow commit order, no gaps."""

    event = models.OneToOneField(Event, models.CASCADE, primary_key=True)
    seq = models.BigIntegerField(default=0)


class SeatChange(models.Model):
    """What changed at each version; lets a reconnecting browser catch up."""

    event = models.ForeignKey(Event, models.CASCADE)
    seq = models.BigIntegerField()
    changes = models.JSONField()
    created_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["event", "seq"], name="seat_change_seq")]
