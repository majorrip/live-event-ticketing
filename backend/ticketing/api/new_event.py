"""Checks an event that an organizer describes in the browser. The result has the same shape as
seed/*.json, so the form and the load_event command create events through the same code."""

import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rest_framework import serializers

from .. import clock
from .present import MAX_MAP_SEATS

MOST_BDT = Decimal(10_000_000)


class LocalTime(serializers.CharField):
    """A wall-clock time at the venue, without offset: 2027-03-20T19:00."""

    def to_internal_value(self, data) -> str:
        text = super().to_internal_value(data)
        try:
            if datetime.fromisoformat(text).tzinfo is not None:
                raise ValueError
        except ValueError:
            raise serializers.ValidationError("Enter a date and time.") from None
        return text


def Money(**extra) -> serializers.DecimalField:
    return serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal(0), max_value=MOST_BDT, **extra
    )


def Percent(smallest: str = "0", **extra) -> serializers.DecimalField:
    return serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal(smallest), max_value=Decimal(100), **extra
    )


class SectionInput(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    price = Money()
    seats_per_row = serializers.IntegerField(min_value=1, max_value=100)
    rows = serializers.ListField(
        child=serializers.RegexField(
            r"^[A-Za-z0-9]{1,6}$", error_messages={"invalid": "Use 1 to 6 letters or digits."}
        ),
        min_length=1,
        max_length=200,
    )
    aisles_after = serializers.ListField(
        child=serializers.IntegerField(min_value=1), max_length=20, required=False, default=list
    )

    def validate(self, data):
        if any(a >= data["seats_per_row"] for a in data["aisles_after"]):
            raise serializers.ValidationError("An aisle must be between two seats of the row.")
        data["aisles_after"] = sorted(set(data["aisles_after"]))
        return data


class LimitsInput(serializers.Serializer):
    max_seats_per_booking = serializers.IntegerField(min_value=1, max_value=50)
    hold_seconds = serializers.IntegerField(min_value=60, max_value=3600)
    holds_per_minute = serializers.IntegerField(min_value=1, max_value=1000)


class ChargesInput(serializers.Serializer):
    service_fee_percent = Percent()
    service_fee_min = Money()
    service_fee_max = Money()
    vat_percent = Percent()

    def validate(self, data):
        if data["service_fee_min"] > data["service_fee_max"]:
            raise serializers.ValidationError("The lowest service fee is above the highest.")
        return data


class PromotionInput(serializers.Serializer):
    label = serializers.CharField(max_length=80)
    scope = serializers.ChoiceField(["seat", "booking"])
    percent = Percent("0.01")
    sections = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    coupon_code = serializers.RegexField(
        r"^[A-Za-z0-9-]*$",
        max_length=40,
        required=False,
        default="",
        allow_blank=True,
        error_messages={"invalid": "Use letters, digits and dashes."},
    )
    min_seats = serializers.IntegerField(min_value=1, required=False, default=1)
    min_subtotal = Money(required=False, default=Decimal(0))
    max_discount = Money(required=False, allow_null=True, default=None)
    ends_at = LocalTime(required=False, allow_null=True, default=None)

    def validate(self, data):
        data["coupon_code"] = data["coupon_code"].upper()
        if data["scope"] == "seat" and (data["coupon_code"] or data["min_seats"] > 1):
            raise serializers.ValidationError("An offer per seat cannot ask for a coupon or group.")
        return {k: v for k, v in data.items() if v is not None}


class RefundTierInput(serializers.Serializer):
    hours_before = serializers.IntegerField(min_value=0, max_value=24 * 365)
    percent = Percent()


class EventInput(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    venue = serializers.CharField(max_length=200, allow_blank=True, default="")
    starts_at = LocalTime()
    timezone = serializers.CharField(max_length=60)
    limits = LimitsInput()
    charges = ChargesInput()
    sections = SectionInput(many=True, allow_empty=False, max_length=30)
    promotions = PromotionInput(many=True, required=False, default=list, max_length=20)
    refund_tiers = RefundTierInput(many=True, required=False, default=list, max_length=10)

    def validate_timezone(self, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise serializers.ValidationError("Unknown time zone.") from None
        return value

    def validate(self, data):
        starts = datetime.fromisoformat(data["starts_at"]).replace(
            tzinfo=ZoneInfo(data["timezone"])
        )
        if starts <= clock.now():
            raise serializers.ValidationError({"starts_at": "The event must start in the future."})
        names = [s["name"] for s in data["sections"]]
        _no_repeats(names, "sections", "Two sections are called {}.")
        _no_repeats(
            [r for s in data["sections"] for r in s["rows"]], "sections", "Row {} exists twice."
        )
        seats = sum(len(s["rows"]) * s["seats_per_row"] for s in data["sections"])
        if seats > MAX_MAP_SEATS:
            problem = f"{seats:,} seats are too many. The seat map can show {MAX_MAP_SEATS:,}."
            raise serializers.ValidationError({"sections": problem})
        coupons = [p["coupon_code"] for p in data["promotions"] if p["coupon_code"]]
        _no_repeats(coupons, "promotions", "Coupon {} exists twice.")
        for number, offer in enumerate(data["promotions"], 1):
            if unknown := set(offer["sections"]) - set(names):
                raise serializers.ValidationError(
                    {"promotions": f"{offer['label']}: no section {', '.join(sorted(unknown))}."}
                )
            offer["key"] = f"P{number}"
            offer["tie_rank"] = number
        hours = [str(t["hours_before"]) for t in data["refund_tiers"]]
        _no_repeats(hours, "refund_tiers", "There are two refund rules for {} hours.")
        return data


def _no_repeats(values: list[str], field: str, message: str) -> None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            raise serializers.ValidationError({field: message.format(value)})
        seen.add(value)


def readable(errors, path: str = "") -> list[str]:
    """DRF's nested errors as sentences: "Sections 2, price: A valid number is required." """
    if isinstance(errors, dict):
        found = []
        for key, value in errors.items():
            step = str(key + 1) if isinstance(key, int) else re.sub("_+", " ", str(key))
            if key == "non_field_errors":
                here = path
            elif not path:
                here = step.capitalize()
            else:
                here = f"{path} {step}" if step.isdigit() else f"{path}, {step}"
            found += readable(value, here)
        return found
    if isinstance(errors, list):
        if any(isinstance(e, dict) for e in errors):
            return readable({i: e for i, e in enumerate(errors) if e}, path)
        return [f"{path}: {e}" if path else str(e) for e in errors]
    return [f"{path}: {errors}" if path else str(errors)]
