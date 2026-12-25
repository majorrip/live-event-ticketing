"""Customer endpoints, sign-in and the payment webhook."""

import logging

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import AnonymousUser
from django.db.models import Min
from django.http import HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt, csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_POST
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from gateway.client import open_checkout

from .. import cancellations, clock, holds, payments
from ..errors import Problem
from ..limits import limit
from ..models import Booking, Event, Seat, SeatChange, User
from ..pricing import normalise_coupon
from ..quotes import price_seats
from ..seat_rules import suggest
from ..seats import load_rows, section_runs, taken_labels
from . import present
from .auth import IsCustomer

log = logging.getLogger(__name__)
MAX_CATCH_UP = 200


def visible_events(user: User | AnonymousUser):
    """Everyone sees the listed events, signed in or not; organizers see only their own."""
    if user.is_authenticated and user.role == User.Role.ORGANIZER:
        return Event.objects.filter(organizer=user)
    return Event.objects.filter(is_listed=True)


# --- session ------------------------------------------------------------------------------


class LoginInput(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


def _me(user) -> dict:
    if not user.is_authenticated:
        return {"user": None}
    return {"user": {"email": user.email, "name": user.name, "role": user.role}}


@method_decorator(ensure_csrf_cookie, name="dispatch")
class SessionView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(_me(request.user))

    # DRF only checks CSRF for signed-in users, so sign-in asks for it itself.
    @method_decorator(csrf_protect)
    def _login(self, request, email: str, password: str):
        user = authenticate(request, username=email, password=password)
        if user is None:
            raise Problem("Email or password is not right.", code="BAD_LOGIN", status=400)
        login(request, user)
        return Response(_me(user))

    def post(self, request):
        data = LoginInput(data=request.data)
        data.is_valid(raise_exception=True)
        email = data.validated_data["email"].lower()
        limit("login", email, 10)
        return self._login(request._request, email, data.validated_data["password"])

    def delete(self, request):
        logout(request)
        return Response(status=204)


# --- events and seat map ------------------------------------------------------------------


class PublicView(APIView):
    """Looking is free. Nothing here shows who holds or bought a seat; holding needs an account."""

    permission_classes = [AllowAny]


class EventsView(PublicView):
    """What is coming up, soonest first."""

    def get(self, request):
        events = (
            visible_events(request.user)
            .filter(starts_at__gt=clock.now())
            .annotate(price_from=Min("sections__price"))
            .order_by("starts_at", "pk")
        )
        return Response([present.event_summary(e) | {"price_from": e.price_from} for e in events])


class SeatMapView(PublicView):
    def get(self, request, event_id: int):
        event = get_object_or_404(visible_events(request.user), pk=event_id)
        return Response(present.seat_map(event, request.user))


class SeatChangesView(PublicView):
    """Catch-up after lost messages: everything after version `after`, or a full map."""

    def get(self, request, event_id: int):
        event = get_object_or_404(visible_events(request.user), pk=event_id)
        try:
            after = int(request.GET.get("after", ""))
        except ValueError:
            raise Problem("`after` must be a number.") from None
        current = present.map_version(event.pk)
        missing = current - after
        if 0 <= missing <= MAX_CATCH_UP:
            found = list(
                SeatChange.objects.filter(event=event, seq__gt=after, seq__lte=current)
                .order_by("seq")
                .values("seq", "changes")
            )
            if len(found) == missing:
                return Response({"seq": current, "changes": found})
        return Response({"seq": current, "map": present.seat_map(event, request.user)})


class SelectionInput(serializers.Serializer):
    seats = serializers.ListField(
        child=serializers.CharField(max_length=20), max_length=100, allow_empty=True
    )
    coupon = serializers.CharField(
        max_length=40, required=False, allow_blank=True, allow_null=True, default=""
    )


class QuoteView(PublicView):
    """What this selection costs and which rules it breaks, before holding it."""

    def post(self, request, event_id: int):
        event = get_object_or_404(visible_events(request.user), pk=event_id)
        data = SelectionInput(data=request.data)
        data.is_valid(raise_exception=True)
        chosen = sorted(set(data.validated_data["seats"]))
        coupon = normalise_coupon(data.validated_data["coupon"])
        seats = list(
            Seat.objects.filter(event=event, label__in=chosen)
            .select_related("row__section")
            .order_by("row__position", "position")
        )
        now = clock.now()
        violations = []
        try:
            holds.evaluate(event, chosen, seats, now)
        except Problem as problem:
            violations = [vars(v) for v in problem.violations]
        return Response(
            {
                "price": present.price(price_seats(event, seats, coupon, now)) if seats else None,
                "violations": violations,
            }
        )


class SuggestView(PublicView):
    """Good seats side by side, best first, that pass the same rules as a hold."""

    def get(self, request, event_id: int):
        event = get_object_or_404(visible_events(request.user), pk=event_id)
        try:
            count = int(request.GET.get("count", "2"))
        except ValueError:
            count = 0
        if not 1 <= count <= event.max_seats_per_booking:
            raise Problem(f"Choose 1 to {event.max_seats_per_booking} seats.")
        section = get_object_or_404(event.sections, name=request.GET.get("section", ""))
        now = clock.now()
        found = suggest(
            load_rows(Seat.objects.filter(row__section=section)),
            taken_labels(now, row__section=section),
            count,
            event.max_seats_per_booking,
            lambda: section_runs(section.pk, now),
        )
        return Response({"options": found[:12]})


# --- holds and bookings -------------------------------------------------------------------


class HoldInput(SelectionInput):
    event = serializers.IntegerField()


class HoldsView(APIView):
    permission_classes = [IsCustomer]

    def post(self, request):
        key = request.headers.get("Idempotency-Key", "").strip()
        if not key or len(key) > 100:
            raise Problem("Send an Idempotency-Key header of 1 to 100 characters.", code="NO_KEY")
        data = HoldInput(data=request.data)
        data.is_valid(raise_exception=True)
        event = get_object_or_404(visible_events(request.user), pk=data.validated_data["event"])
        booking = holds.create_hold(
            request.user, event, data.validated_data["seats"], data.validated_data["coupon"], key
        )
        return Response(_booking_json(booking.pk), status=201)


def _booking_json(pk) -> dict:
    return present.booking(present.booking_queryset().get(pk=pk))


class BookingView(APIView):
    """Someone else's booking is a 404, never a 403: we do not confirm that it exists."""

    permission_classes = [IsCustomer]

    def own(self, request, booking_id) -> Booking:
        return get_object_or_404(Booking, pk=booking_id, user=request.user)

    def get(self, request, booking_id):
        self.own(request, booking_id)
        return Response(_booking_json(booking_id))


class BookingsView(APIView):
    permission_classes = [IsCustomer]

    def get(self, request):
        mine = present.booking_queryset().filter(user=request.user).order_by("-created_at")[:50]
        return Response([present.booking(b) for b in mine])


class ReleaseView(BookingView):
    http_method_names = ["post"]

    def post(self, request, booking_id):
        self.own(request, booking_id)
        holds.release(booking_id)
        return Response(_booking_json(booking_id))


class CouponView(BookingView):
    http_method_names = ["post"]

    def post(self, request, booking_id):
        self.own(request, booking_id)
        coupon = request.data.get("coupon") or ""
        if not isinstance(coupon, str) or len(coupon) > 40:
            raise Problem("That is not a coupon code.")
        holds.change_coupon(booking_id, coupon)
        return Response(_booking_json(booking_id))


class PayView(BookingView):
    http_method_names = ["post"]

    def post(self, request, booking_id):
        booking = self.own(request, booking_id)
        payment = payments.start_payment(booking_id)
        url = open_checkout(
            payment_ref=payment.ref,
            amount=payment.amount_bdt,
            description=booking.event.name,
            return_url=f"/bookings/{booking_id}",
        )
        return Response({"pay_url": url})


class CancelInput(serializers.Serializer):
    seats = serializers.ListField(
        child=serializers.CharField(max_length=20), min_length=1, max_length=100
    )


class CancelView(BookingView):
    http_method_names = ["post"]

    def post(self, request, booking_id):
        self.own(request, booking_id)
        data = CancelInput(data=request.data)
        data.is_valid(raise_exception=True)
        refunds = cancellations.cancel_seats(booking_id, data.validated_data["seats"])
        return Response(
            {"refunded": sum(r.amount for r in refunds), "booking": _booking_json(booking_id)}
        )


# --- webhook ------------------------------------------------------------------------------


@csrf_exempt
@require_POST
def payment_webhook(request: HttpRequest) -> JsonResponse:
    """Authenticated by its signature alone. Any 2xx means: stored, do not send again."""
    try:
        outcome = payments.receive_webhook(
            request.headers.get("X-Timestamp", ""),
            request.headers.get("X-Signature", ""),
            request.body,
        )
    except payments.Rejected as error:
        log.warning("Webhook rejected: %s", error)
        status = 400 if str(error) == "unreadable body" else 401
        return JsonResponse({"error": str(error)}, status=status)
    return JsonResponse({"outcome": outcome})
