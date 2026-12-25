"""Organizers add events in the browser."""

import copy

import pytest

from ticketing.models import Event, User
from ticketing.seed_data import read

from .conftest import NOON, api, hold

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def noon(at):
    with at(NOON):
        yield


def described(**changes):
    data = copy.deepcopy(read("winter_concert"))
    for offer in data["promotions"]:
        offer.pop("key"), offer.pop("tie_rank", None)
    return data | changes


def create(user, data):
    return api(user).post("/api/organizer/events", data, format="json")


def messages(response):
    assert response.status_code == 422, response.content
    assert Event.objects.count() == 0
    return " ".join(v["message"] for v in response.json()["error"]["violations"])


def test_a_new_event_sells_with_the_same_prices_as_a_loaded_one(organizer, customer):
    r = create(organizer, described())
    assert r.status_code == 201
    event = Event.objects.get(pk=r.json()["id"])
    assert event.organizer == organizer
    assert api().get("/api/events").json()[0]["seats_left"] == 158
    booking = hold(customer, event, "C-1 C-2 G-1 G-2 G-3", "stage15").json()
    assert booking["price"]["payable"] == 722_000  # TC-08
    assert booking["price"]["coupon_result"] == "applied"


def test_only_organizers_can_add_events(customer):
    assert create(customer, described()).status_code == 403
    assert create(None, described()).status_code == 401
    assert not Event.objects.exists()


def test_problems_are_named_and_nothing_is_saved(organizer):
    data = described(name="", starts_at="2020-01-01T19:00")
    data["sections"][1]["price"] = "abc"
    text = messages(create(organizer, data))
    assert "Name:" in text and "Sections 2, price:" in text

    assert "future" in messages(create(organizer, described(starts_at="2020-01-01T19:00")))
    twice = described()
    twice["sections"][1]["rows"] = ["A", "D"]
    assert "Row A exists twice" in messages(create(organizer, twice))
    huge = described()
    huge["sections"][0] |= {"rows": [f"X{n}" for n in range(100)], "seats_per_row": 100}
    assert "too many" in messages(create(organizer, huge))
    fee = described()
    fee["charges"]["service_fee_min"] = "500"
    assert "above the highest" in messages(create(organizer, fee))
    offer = described()
    offer["promotions"][0]["sections"] = ["BRONZE"]
    assert "no section BRONZE" in messages(create(organizer, offer))
    aisle = described()
    aisle["sections"][0]["aisles_after"] = [10]
    assert "between two seats" in messages(create(organizer, aisle))
    for percent in ("101", "0", "7.555"):
        offer = described()
        offer["promotions"][0]["percent"] = percent
        assert "Promotions 1, percent" in messages(create(organizer, offer))


def test_the_form_starts_from_the_latest_event(event, organizer):
    defaults = api(organizer).get("/api/organizer/event-defaults").json()["defaults"]
    assert defaults["limits"]["max_seats_per_booking"] == 6
    assert defaults["charges"]["service_fee_percent"] == 2.5
    assert [t["percent"] for t in defaults["refund_tiers"]] == [90, 50]
    new = User.objects.create_user("new@test.dev", "pw", role="organizer")
    assert api(new).get("/api/organizer/event-defaults").json() == {"defaults": None}


def test_an_event_can_be_taken_off_sale(event, organizer, customer):
    url = f"/api/organizer/events/{event.pk}/listed"
    booking = hold(customer, event, "C-1 C-2").json()["id"]
    assert api(customer).post(url, {"is_listed": False}, format="json").status_code == 403
    other = User.objects.create_user("o@test.dev", "pw", role="organizer")
    assert api(other).post(url, {"is_listed": False}, format="json").status_code == 404
    assert api(organizer).post(url, {"is_listed": False}, format="json").status_code == 200
    assert api().get("/api/events").json() == []
    assert hold(customer, event, "D-1").status_code == 404
    assert api(customer).get(f"/api/bookings/{booking}").status_code == 200
    api(organizer).post(url, {"is_listed": True}, format="json")
    assert len(api().get("/api/events").json()) == 1
