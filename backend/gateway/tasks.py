"""Sends webhooks the way Appendix C describes."""

import json
import urllib.error
import urllib.request

from celery import shared_task
from django.conf import settings

from ticketing import clock
from ticketing.payments import sign
from ticketing.queue import enqueue

from .models import Delivery

RETRY_DELAYS = [5, 15, 60, 180, 600]  # seconds before retry 1 to 5


def body_of(delivery: Delivery) -> bytes:
    return json.dumps(
        {
            "event_id": delivery.event_id,
            "type": delivery.type,
            "payment_ref": delivery.charge.payment_ref,
            "amount": delivery.charge.amount,
        },
        separators=(",", ":"),
    ).encode()


@shared_task
def deliver(delivery_id: int) -> str:
    delivery = Delivery.objects.select_related("charge").get(pk=delivery_id)
    if delivery.delivered:
        return "already delivered"
    body = body_of(delivery)
    timestamp = int(clock.now().timestamp())  # a retry is signed again
    request = urllib.request.Request(
        settings.GATEWAY_WEBHOOK_URL,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Timestamp": str(timestamp),
            "X-Signature": sign(timestamp, body),
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            status = str(answer.status)
            delivery.delivered = 200 <= answer.status < 300
    except urllib.error.HTTPError as error:
        status = str(error.code)
    except OSError as error:
        status = type(error).__name__
    delivery.last_status = status
    delivery.attempts += 1
    delivery.save()
    if not delivery.delivered and delivery.attempts <= len(RETRY_DELAYS):
        enqueue("gateway.tasks.deliver", delivery.pk, countdown=RETRY_DELAYS[delivery.attempts - 1])
    return status
