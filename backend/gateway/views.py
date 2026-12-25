import secrets

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from ticketing import clock
from ticketing.queue import enqueue

from .models import Charge, Delivery

LATE = 9 * 60


@require_http_methods(["GET", "POST"])
def pay(request: HttpRequest, payment_ref: str) -> HttpResponse:
    """The provider's page. It never tells the ticketing app anything through the browser: the
    customer is only sent back, and the webhook carries the news."""
    charge = get_object_or_404(Charge, payment_ref=payment_ref)
    choice = request.POST.get("choice", "")
    # The filter makes a double click count once.
    if choice in {"succeed", "fail", "twice", "late", "late_now"} and (
        Charge.objects.filter(pk=charge.pk, choice="").update(choice=choice)
    ):
        if choice == "late_now":
            clock.shift(LATE)  # refuses unless ALLOW_TEST_CLOCK=1
        delivery = Delivery.objects.create(
            charge=charge,
            event_id=f"evt_{secrets.token_hex(8)}",
            type="payment.failed" if choice == "fail" else "payment.succeeded",
        )
        enqueue("gateway.tasks.deliver", delivery.pk, countdown=LATE if choice == "late" else 0)
        if choice == "twice":
            copy = Delivery.objects.create(
                charge=charge, event_id=delivery.event_id, type=delivery.type
            )
            enqueue("gateway.tasks.deliver", copy.pk)
    if request.method == "POST":
        return redirect(charge.return_url)
    return render(
        request, "gateway/pay.html", {"charge": charge, "can_skip": settings.ALLOW_TEST_CLOCK}
    )
