"""Part D in a real browser."""

import os
import re
import time

from playwright.sync_api import Page, expect

from conftest import manage


def seat(page: Page, label: str):
    return page.locator(f'[data-seat="{label}"]')


def look(page: Page, label: str) -> str:
    return seat(page, label).get_attribute("class").split()[1]


def wait_live(page: Page):
    expect(page.locator(".link-live")).to_be_visible()


def hold(page: Page, *labels: str):
    for label in labels:
        seat(page, label).click()
    page.get_by_role("button", name=re.compile("^Hold")).click()
    page.wait_for_url("**/checkout/**")


def pay(page: Page, button: str):
    page.get_by_role("button", name=re.compile("^Pay BDT")).click()
    page.get_by_role("button", name=button, exact=True).click()


def test_tc21_live_updates_and_catching_up_after_30_seconds_offline(event, open_as):
    a = open_as("customer", f"/events/{event}")
    b = open_as("customer2", f"/events/{event}")
    c = open_as("customer2", f"/events/{event}")
    for page in (a, b, c):
        wait_live(page)
    a.evaluate("window.notReloaded = true")

    a.context.set_offline(True)
    expect(a.locator(".link-reconnecting")).to_be_visible()
    seat(b, "C-1").click()
    seat(b, "C-2").click()
    started = time.monotonic()
    b.get_by_role("button", name=re.compile("^Hold")).click()
    expect(seat(c, "C-2")).to_have_class(re.compile("held"), timeout=2_000)
    # Measured from the click, so the hold itself is included.
    assert time.monotonic() - started < 1
    b.wait_for_url("**/checkout/**")
    b.goto(b.url.split("/checkout")[0] + f"/events/{event}")
    wait_live(b)
    hold(b, "D-1", "D-2")
    b.get_by_role("button", name="Give the seats back").click()
    expect(seat(b, "D-1")).to_have_class(re.compile("free"))
    a.wait_for_timeout(30_000)
    assert look(a, "C-1") == "free"  # still the old picture, and the page says so

    a.context.set_offline(False)
    wait_live(a)
    expect(seat(a, "C-1")).to_have_class(re.compile("held"))
    assert (look(a, "C-2"), look(a, "D-1")) == ("held", "free")
    assert a.evaluate("window.notReloaded")


def test_a_silent_dead_connection_is_noticed(event, open_as):
    """No close event and no error, just silence. This is what a dying phone network looks like."""
    page = open_as("customer")
    page.add_init_script(
        "const S = WebSocket.prototype.send;"
        "WebSocket.prototype.send = function (d) { if (!window.mute) S.call(this, d) }"
    )
    page.goto(page.url.rstrip("/") + f"/events/{event}")
    wait_live(page)
    page.evaluate("window.mute = true")
    expect(page.locator(".link-reconnecting")).to_be_visible(timeout=12_000)
    page.evaluate("window.mute = false")
    wait_live(page)


def test_a_selected_seat_taken_by_someone_else(event, open_as):
    a = open_as("customer", f"/events/{event}")
    b = open_as("customer2", f"/events/{event}")
    wait_live(a)
    for label in ("C-1", "C-2", "C-3"):
        seat(a, label).click()
    hold(b, "C-1")
    expect(
        a.get_by_text("C-1 was just taken by someone else. You still have C-2 and C-3.")
    ).to_be_visible()
    assert [look(a, s) for s in ("C-1", "C-2", "C-3")] == ["held", "selected", "selected"]


def test_pay_get_tickets_and_cancel(event, open_as):
    page = open_as("customer", f"/events/{event}")
    hold(page, "G-1", "G-2")
    pay(page, "Succeed but send the webhook twice")
    expect(page.get_by_text("Show the ticket code")).to_be_visible(timeout=20_000)
    assert page.locator(".ticket").count() == 2
    page.get_by_text("Cancel seats", exact=True).click()
    page.get_by_label("G-1").check()
    page.get_by_role("button", name=re.compile("^Cancel 1 seat")).click()
    page.get_by_role("button", name="Cancel 1 seat", exact=True).click()
    expect(page.get_by_text(re.compile("Cancelled G-1. You get BDT"))).to_be_visible()
    assert page.locator(".ticket.void").count() == 1


def test_failed_payment_can_be_tried_again(event, open_as):
    page = open_as("customer", f"/events/{event}")
    hold(page, "G-1", "G-2")
    pay(page, "Fail")
    page.get_by_role("link", name="Try the payment again").click()
    pay(page, "Succeed")
    expect(page.get_by_text("You are going!")).to_be_visible()


def test_countdown_survives_a_refresh_and_the_end_is_explained(event, open_as):
    page = open_as("customer", f"/events/{event}")
    hold(page, "C-1", "C-2")

    def left() -> int:
        minutes, seconds = page.locator(".countdown strong").inner_text().split(":")
        return int(minutes) * 60 + int(seconds)

    assert 470 <= left() <= 480
    manage("testclock", "shift", "120")
    page.reload()
    assert 340 <= left() <= 360  # the server clock counts, not the browser's
    manage("testclock", "shift", "400")
    page.reload()
    expect(page.get_by_text("Your hold has ended", exact=True)).to_be_visible()
    page.get_by_role("link", name="Choose seats again").click()
    expect(seat(page, "C-1")).to_have_class(re.compile("free"))


def test_expired_hold_becomes_free_on_an_open_map_without_a_message(event, open_as):
    a = open_as("customer", f"/events/{event}")
    b = open_as("customer2", f"/events/{event}")
    hold(b, "C-1", "C-2")
    expect(seat(a, "C-1")).to_have_class(re.compile("held"))
    manage("testclock", "shift", "481")
    expect(seat(a, "C-1")).to_have_class(re.compile("free"))


def test_late_webhook_with_the_test_hook(event, open_as):
    page = open_as("customer", f"/events/{event}")
    hold(page, "C-1", "C-2")
    page.get_by_role("button", name=re.compile("^Pay BDT")).click()
    page.get_by_role("button", name=re.compile("^Test hook")).click()
    expect(page.get_by_text("You are going!")).to_be_visible(timeout=20_000)


def test_keyboard_only(event, open_as):
    page = open_as("customer", f"/events/{event}")
    wait_live(page)
    seat(page, "A-1").focus()
    for key in ("ArrowDown", "ArrowRight", "ArrowLeft", "Space", "ArrowRight", "Enter"):
        page.keyboard.press(key)
    assert [look(page, s) for s in ("B-1", "B-2")] == ["selected", "selected"]
    button = page.get_by_role("button", name=re.compile("^Hold 2 seats"))
    expect(button).to_be_enabled()
    for _ in range(20):
        page.keyboard.press("Tab")
        if button.evaluate("e => e === document.activeElement"):
            break
    else:
        raise AssertionError("Tab never reached the Hold button")
    page.keyboard.press("Enter")
    page.wait_for_url("**/checkout/**")


def test_lonely_seat_is_explained_and_can_be_added(event, open_as):
    page = open_as("customer", f"/events/{event}")
    seat(page, "C-2").click()
    expect(page.get_by_text("Seat C-1 would be left on its own.")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("^Hold"))).to_be_disabled()
    page.get_by_role("button", name="Add C-1").click()
    expect(page.get_by_role("button", name=re.compile("^Hold"))).to_be_enabled()


CONTRAST = """() => {
  const rgb = c => c.match(/[\\d.]+/g).map(Number);
  const lum = ([r, g, b]) => [r, g, b].map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4)
    .reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
  const bad = [];
  for (const el of document.querySelectorAll('body *')) {
    if (![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) || !el.offsetParent) continue;
    if (el.closest('.sr, :disabled, svg')) continue;
    let p = el, back = [0, 0, 0, 0];
    while (p && back[3] === 0) { const c = rgb(getComputedStyle(p).backgroundColor); back = c.length < 4 ? [...c, 1] : c; p = p.parentElement; }
    const [a, b] = [lum(rgb(getComputedStyle(el).color)), lum(back)].sort((x, y) => y - x);
    if ((a + .05) / (b + .05) < 4.5) bad.push(el.className + ': ' + el.textContent.slice(0, 40));
  }
  return bad;
}"""


def test_360px_has_no_sideways_scroll_and_text_has_contrast(event, open_as):
    page = open_as("customer", f"/events/{event}", width=360, height=740)

    def check():
        assert page.evaluate("document.documentElement.scrollWidth") == 360, page.url
        assert page.evaluate(CONTRAST) == [], page.url

    wait_live(page)
    page.get_by_role("button", name="Pick 2 together").first.click()
    expect(page.get_by_role("button", name=re.compile("^Hold 2 seats"))).to_be_enabled()
    size = seat(page, "A-5").bounding_box()
    assert min(size["width"], size["height"]) >= 40
    check()
    page.get_by_role("button", name=re.compile("^Hold")).click()
    expect(page.locator(".countdown")).to_be_visible()
    check()
    pay(page, "Succeed")
    expect(page.get_by_text("You are going!")).to_be_visible()
    check()
    page.goto(page.url.split("/bookings")[0] + "/bookings")
    expect(page.get_by_role("heading", name="My bookings")).to_be_visible()
    check()
    page = open_as("organizer", width=360, height=740)
    expect(page.locator(".chart")).to_be_visible()
    expect(page.get_by_role("region", name="Bookings")).to_be_visible()
    check()


def test_organizer_sees_the_sales_of_appendix_b(open_as):
    page = open_as("organizer")
    expect(page.get_by_text("BDT 51,410")).to_be_visible()
    page.get_by_label("Customer email").fill("nobody")
    expect(page.get_by_text("No bookings match.")).to_be_visible()


def test_server_errors_have_a_way_out(event, open_as):
    page = open_as("customer")
    page.route("**/map", lambda route: route.fulfill(status=500, body="boom"))
    page.goto(page.url.rstrip("/") + f"/events/{event}")
    expect(page.get_by_role("alert")).to_contain_text("The server could not answer")
    page.unroute("**/map")
    page.get_by_role("button", name="Try again").click()
    wait_live(page)


def sign_in(page: Page, who: str = "customer"):
    page.get_by_label("Email").fill(f"{who}@example.com")
    page.get_by_label("Password").fill("concert-demo")
    page.get_by_role("button", name="Sign in", exact=True).click()


def test_a_visitor_browses_and_signs_in_only_to_hold(event, open_as):
    page = open_as(None, width=360, height=740)
    expect(page.get_by_role("heading", name="Upcoming events")).to_be_visible()
    expect(page.get_by_text("Seats from BDT 1,275").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth") == 360
    assert page.evaluate(CONTRAST) == []
    if shots := os.environ.get("SHOTS"):
        page.screenshot(path=f"{shots}/landing.png")

    page.goto(page.url.rstrip("/") + f"/events/{event}")
    wait_live(page)
    seat(page, "C-6").click()
    seat(page, "C-7").click()
    page.get_by_role("button", name=re.compile("^Hold 2 seats")).click()
    expect(page.get_by_role("heading", name="Sign in to hold C-6 and C-7")).to_be_visible()
    assert page.evaluate(CONTRAST) == []
    if shots := os.environ.get("SHOTS"):
        page.screenshot(path=f"{shots}/dialog.png")
    page.keyboard.press("Escape")
    assert look(page, "C-6") == "selected"
    page.get_by_role("button", name=re.compile("^Hold 2 seats")).click()
    sign_in(page)
    page.wait_for_url("**/checkout/**")
    expect(page.locator(".lines")).to_contain_text("C-6")


def test_a_booking_link_returns_after_sign_in(open_as):
    page = open_as(None, "/bookings")
    sign_in(page)
    expect(page.get_by_role("heading", name="My bookings")).to_be_visible()
    page.get_by_role("button", name="Sign out").click()
    expect(page.get_by_role("heading", name="Upcoming events")).to_be_visible()


def test_an_organizer_signing_in_on_the_map_is_told_why_they_cannot_book(event, open_as):
    page = open_as(None, f"/events/{event}")
    seat(page, "C-1").click()
    page.get_by_role("button", name=re.compile("^Hold 1 seat")).click()
    sign_in(page, "organizer")
    expect(page.get_by_text("only customers can book")).to_be_visible()


def test_sign_in_never_leads_to_another_site(open_as):
    page = open_as(None, "/sign-in?next=//example.com")
    sign_in(page)
    expect(page.get_by_role("heading", name="Upcoming events")).to_be_visible()
