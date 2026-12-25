"""The fake payment provider. It shares nothing with the ticketing app but an HTTP webhook."""

from django.db import models


class Charge(models.Model):
    payment_ref = models.CharField(max_length=40, unique=True)
    amount = models.BigIntegerField(help_text="Whole BDT")
    description = models.CharField(max_length=200)
    return_url = models.CharField(max_length=300)
    choice = models.CharField(max_length=20, blank=True)


class Delivery(models.Model):
    charge = models.ForeignKey(Charge, models.PROTECT)
    event_id = models.CharField(max_length=60)
    type = models.CharField(max_length=40)
    attempts = models.PositiveIntegerField(default=0)
    last_status = models.CharField(max_length=60, blank=True)
    delivered = models.BooleanField(default=False)
