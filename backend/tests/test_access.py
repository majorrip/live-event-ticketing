"""Part E, TC-20, and the WebSocket."""

import asyncio

import pytest
from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from config.asgi import application
from ticketing.clock import freeze
from ticketing.models import Booking, Event, User
from ticketing.seed_data import load_appendix_b, read
from ticketing.venue import load_event

from .conftest import NOON, api, dhaka, hold

pytestmark = pytest.mark.django_db
PERIOD = "first=2026-12-30&last=2027-01-10"


def test_tc20_customers(event, customer, make_customer, at):
    with at(NOON):
        booking = hold(customer, event, "C-1 C-2").json()["id"]
    stranger = api(make_customer())
    url = f"/api/bookings/{booking}"
    assert api(customer).get(url).status_code == 200
    assert stranger.get(url).status_code == 404
    for action, data in (
        ("pay", {}),
        ("release", {}),
        ("coupon", {}),
        ("cancel", {"seats": ["C-1"]}),
    ):
        assert stranger.post(f"{url}/{action}", data, format="json").status_code == 404
    assert stranger.get("/api/bookings").json() == []
    for report in ("daily", "sections", "bookings", "attention"):
        r = stranger.get(f"/api/organizer/events/{event.pk}/{report}?{PERIOD}")
        assert r.status_code == 403


def test_organizers_see_only_their_events(event, organizer, customer):
    other = User.objects.create_user("other@test.dev", "pw", role="organizer")
    for report in ("daily", "sections", "bookings", "attention"):
        url = f"/api/organizer/events/{event.pk}/{report}?{PERIOD}"
        assert api(organizer).get(url).status_code == 200
        assert api(other).get(url).status_code == 404
    assert api(other).get("/api/organizer/events").json() == []
    assert api(other).get(f"/api/events/{event.pk}/map").status_code == 404
    assert hold(organizer, event, "C-1").status_code == 403


def test_signed_out_is_401(event):
    for url in (
        "/api/bookings",
        "/api/organizer/events",
        f"/api/organizer/events/{event.pk}/daily",
    ):
        assert api().get(url).status_code == 401
    assert hold(None, event, "C-1 C-2").status_code == 401
    assert not Booking.objects.exists()


def test_visitors_can_look_without_an_account(event, customer, at):
    visitor, base = api(), f"/api/events/{event.pk}"
    with at(NOON):
        hold(customer, event, "C-1 C-2")
        (listed,) = visitor.get("/api/events").json()
        assert (listed["name"], listed["price_from"]) == ("Dhaka Winter Concert", 127_500)
        assert listed["seats_left"] == 158 - 2
        assert listed["plan"] == [[10] * 2, [12] * 4, [15] * 6]
        seat_map = visitor.get(f"{base}/map")
        assert seat_map.json()["my_hold"] is None
        assert customer.email not in seat_map.content.decode()
        assert visitor.get(f"{base}/suggest?count=2&section=GOLD").json()["options"]
        quote = visitor.post(f"{base}/quote", {"seats": ["D-1", "D-2"]}, format="json").json()
        assert quote["price"]["gross"] == 450_000
        assert visitor.get(f"{base}/changes?after=0").json()["seq"] == 1
    with at(event.starts_at):
        assert visitor.get("/api/events").json() == []  # over, so not on the front page
    with at(dhaka(2026, 12, 28, 12, 9)):  # the hold is over, no worker has run
        assert visitor.get("/api/events").json()[0]["seats_left"] == 158
    event.is_listed = False
    event.save()
    assert visitor.get(f"{base}/map").status_code == 404


def test_sign_in_needs_csrf_and_sets_an_http_only_cookie(customer):
    browser = Client(enforce_csrf_checks=True)
    login = {"email": customer.email.upper(), "password": "pw"}
    assert browser.post("/api/session", login, "application/json").status_code == 403
    token = browser.get("/api/session").cookies["csrftoken"].value
    headers = {"X-CSRFToken": token}
    bad = browser.post(
        "/api/session", login | {"password": "x"}, "application/json", headers=headers
    )
    assert bad.status_code == 400
    good = browser.post("/api/session", login, "application/json", headers=headers)
    assert good.json()["user"]["role"] == "customer"
    assert good.cookies["sessionid"]["httponly"]
    assert browser.post("/holds", {}, "application/json").status_code == 403  # no CSRF token


def test_reports_have_the_right_numbers(event, organizer, make_customer):
    load_appendix_b(event, make_customer())
    get = lambda name, q="": (
        api(organizer).get(f"/api/organizer/events/{event.pk}/{name}?{PERIOD}{q}").json()
    )
    days = get("daily")["days"]
    assert len(days) == 12
    assert [d["bookings"] for d in days] == [1, 2, 1] + [0] * 8 + [2]
    page = get("bookings", "&size=4")
    rest = get("bookings", f"&size=4&cursor={page['next']}")
    assert (page["total"], len(page["results"]), len(rest["results"]), rest["next"]) == (
        6,
        4,
        2,
        None,
    )
    assert get("bookings", "&email=nobody")["results"] == []
    assert get("bookings", "&cursor=rubbish")["error"]["code"] == "INVALID"


def test_another_venue_needs_no_code(organizer, customer, at):
    event = load_event(read("riverside_theatre"), organizer)
    with at(NOON):
        r = hold(customer, event, "AA-5 AA-6 AA-7", "")
        assert r.json()["price"]["discount"] == 27_000  # 10% of 2,700
        assert r.json()["price"]["vat"] == (243_000 + 7_290) * 75 // 1000 + 1  # half-up
        r = hold(customer, event, "1-1 1-2 1-3 1-4 1-5")
        assert "at most 4" in r.json()["error"]["violations"][0]["message"]


# --- WebSocket ----------------------------------------------------------------------------


async def connect(event, user=None):
    headers = [(b"origin", b"http://localhost")]
    if user:
        client = await sync_to_async(api)(user)
        headers.append((b"cookie", f"sessionid={client.cookies['sessionid'].value}".encode()))
    ws = WebsocketCommunicator(application, f"/ws/events/{event.pk}", headers=headers)
    connected, _ = await ws.connect()
    assert connected
    return ws


@pytest.mark.django_db(transaction=True)
async def test_socket_refuses_strangers(event):
    ws = await connect(event)  # a visitor may watch a listed event
    assert (await ws.receive_json_from())["type"] == "hello"
    await ws.disconnect()
    await sync_to_async(Event.objects.update)(is_listed=False)
    ws = await connect(event)
    assert (await ws.receive_output())["code"] == 4404
    other = await sync_to_async(User.objects.create_user)("o2@test.dev", "pw", role="organizer")
    ws = await connect(event, other)
    assert (await ws.receive_output())["code"] == 4404


@pytest.mark.django_db(transaction=True)
async def test_seat_change_arrives_within_a_second_and_gaps_can_be_filled(event, customer, at):
    ws = await connect(event, customer)
    assert (await ws.receive_json_from())["type"] == "hello"
    with at(NOON):
        r = await sync_to_async(hold, thread_sensitive=False)(customer, event, "C-1 C-2")
        assert r.status_code == 201
        message = await asyncio.wait_for(ws.receive_json_from(), 1)
        assert message["seq"] == 1
        assert [(c["seat"], c["state"]) for c in message["changes"]] == [
            ("C-1", "held"),
            ("C-2", "held"),
        ]
        await ws.send_json_to({"type": "ping"})
        assert (await ws.receive_json_from())["seq"] == 1
        client = await sync_to_async(api)(customer)
        missed = await sync_to_async(client.get)(f"/api/events/{event.pk}/changes?after=0")
        assert missed.json()["changes"] == [{"seq": 1, "changes": message["changes"]}]
        far = await sync_to_async(client.get)(f"/api/events/{event.pk}/changes?after=-500")
        assert far.json()["map"]["seq"] == 1
    await ws.disconnect()


def test_a_map_too_big_to_draw_is_refused(event, customer):
    event.rows.update(seat_count=1_000)
    r = api(customer).get(f"/api/events/{event.pk}/map")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "MAP_TOO_BIG")


def test_event_cards_need_the_same_queries_for_any_number_of_events(event, organizer):
    def queries():
        with CaptureQueriesContext(connection) as found:
            assert api().get("/api/events").status_code == 200
        return len(found)

    with freeze(NOON):
        one = queries()
        for n in range(3):
            load_event(read("riverside_theatre") | {"slug": f"copy-{n}"}, organizer)
        assert queries() == one
