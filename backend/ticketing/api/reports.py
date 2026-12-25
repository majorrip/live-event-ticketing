"""Organizer endpoints. Role first (403), then ownership (404 for another organizer's event)."""

import secrets

from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import payments, reports
from ..errors import RuleBroken
from ..limits import limit
from ..models import Event, Payment
from ..seat_rules import Violation
from ..venue import load_event
from . import present
from .auth import IsOrganizer
from .new_event import EventInput, readable


class PeriodInput(serializers.Serializer):
    first = serializers.DateField()
    last = serializers.DateField()

    def validate(self, data):
        if data["last"] < data["first"]:
            raise serializers.ValidationError("`last` is before `first`.")
        if (data["last"] - data["first"]).days > 731:
            raise serializers.ValidationError("Choose at most two years.")
        return data


class OrganizerView(APIView):
    permission_classes = [IsOrganizer]

    def event(self, request, event_id: int) -> Event:
        return get_object_or_404(Event, pk=event_id, organizer=request.user)

    def period(self, request, event: Event) -> reports.Period:
        data = PeriodInput(data=request.GET)
        data.is_valid(raise_exception=True)
        return reports.Period(zone=event.timezone, **data.validated_data)


class EventsView(OrganizerView):
    def get(self, request):
        result = []
        for event in Event.objects.filter(organizer=request.user).order_by("starts_at", "pk"):
            sales = reports.sales_range(event)
            result.append(
                present.event_summary(event)
                | {
                    "first_sale": sales and sales[0],
                    "last_sale": sales and sales[1],
                    "is_listed": event.is_listed,
                }
            )
        return Response(result)

    def post(self, request):
        """Create an event with its venue, prices, limits and offers."""
        limit("new-event", request.user.pk, 10)
        data = EventInput(data=request.data)
        if not data.is_valid():
            problems = [Violation("FIELD", [], text) for text in readable(data.errors)]
            raise RuleBroken("Some details need another look.", violations=problems)
        slug = f"{slugify(data.validated_data['name'])[:40] or 'event'}-{secrets.token_hex(3)}"
        event = load_event({**data.validated_data, "slug": slug}, request.user)
        return Response(present.event_summary(event), status=201)


class DefaultsView(OrganizerView):
    """Limits, charges and refund rules of the organizer's latest event, to start a new one from.
    They come from the database because the web app must not know any such number itself."""

    def get(self, request):
        event = Event.objects.filter(organizer=request.user).order_by("-pk").first()
        if event is None:
            return Response({"defaults": None})
        defaults = {
            "timezone": event.timezone,
            "limits": {
                "max_seats_per_booking": event.max_seats_per_booking,
                "hold_seconds": event.hold_seconds,
                "holds_per_minute": event.holds_per_minute,
            },
            "charges": {
                "service_fee_percent": event.service_fee_bp / 100,
                "service_fee_min": event.service_fee_min / 100,
                "service_fee_max": event.service_fee_max / 100,
                "vat_percent": event.vat_bp / 100,
            },
            "refund_tiers": [
                {"hours_before": t.min_seconds_before // 3600, "percent": t.percent_bp / 100}
                for t in event.refund_tiers.all()
            ],
        }
        return Response({"defaults": defaults})


class ListedInput(serializers.Serializer):
    is_listed = serializers.BooleanField()


class ListedView(OrganizerView):
    """Show the event to customers, or take it off sale. Bookings made before stay valid."""

    def post(self, request, event_id: int):
        event = self.event(request, event_id)
        data = ListedInput(data=request.data)
        data.is_valid(raise_exception=True)
        event.is_listed = data.validated_data["is_listed"]
        event.save(update_fields=["is_listed"])
        return Response({"is_listed": event.is_listed})


class DailyView(OrganizerView):
    def get(self, request, event_id: int):
        event = self.event(request, event_id)
        return Response({"days": reports.daily(event, self.period(request, event))})


class SectionsView(OrganizerView):
    def get(self, request, event_id: int):
        event = self.event(request, event_id)
        return Response(reports.sections(event, self.period(request, event)))


class ListInput(serializers.Serializer):
    email = serializers.CharField(max_length=254, required=False, default="", allow_blank=True)
    status = serializers.ChoiceField(
        ["", "PAID", "CANCELLED", "partly_cancelled"], required=False, default=""
    )
    cursor = serializers.CharField(max_length=300, required=False, default="", allow_blank=True)
    size = serializers.IntegerField(min_value=1, max_value=100, required=False, default=25)


class BookingListView(OrganizerView):
    def get(self, request, event_id: int):
        event = self.event(request, event_id)
        data = ListInput(data=request.GET)
        data.is_valid(raise_exception=True)
        return Response(
            reports.booking_list(event, self.period(request, event), **data.validated_data)
        )


class AttentionView(OrganizerView):
    """Payments that need a person: wrong amount, or money to send back."""

    def get(self, request, event_id: int):
        event = self.event(request, event_id)
        found = (
            Payment.objects.filter(
                booking__event=event, status__in=["AMOUNT_MISMATCH", "REFUND_DUE"]
            )
            .select_related("booking__user")
            .order_by("-created_at")[:100]
        )
        return Response(
            [
                {
                    "id": p.pk,
                    "ref": p.ref,
                    "status": p.status,
                    "note": p.note,
                    "expected_bdt": p.amount_bdt,
                    "received_bdt": p.received_bdt,
                    "settled_at": p.settled_at,
                    "email": p.booking.user.email,
                    "booking": str(p.booking_id)[:8].upper(),
                }
                for p in found
            ]
        )


class RefundedView(OrganizerView):
    def post(self, request, payment_id: int):
        get_object_or_404(Payment, pk=payment_id, booking__event__organizer=request.user)
        payments.mark_refunded(payment_id)
        return Response(status=204)
