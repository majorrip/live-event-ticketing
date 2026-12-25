"""What the ticketing app calls to start a payment, as it would call a provider's API."""

from .models import Charge


def open_checkout(payment_ref: str, amount: int, description: str, return_url: str) -> str:
    Charge.objects.get_or_create(
        payment_ref=payment_ref,
        defaults={"amount": amount, "description": description, "return_url": return_url},
    )
    return f"/gateway/pay/{payment_ref}"
