# Live event ticketing

Seat holds, pricing, payments, a live seat map and sales reports for events with numbered seats.
Django, DRF, Channels and Celery on PostgreSQL and Redis, with a React and TypeScript web app.

## Start it

```
docker compose up
```

Open <http://localhost:8080>. The first start builds the images, creates random secrets in a volume, and loads
the seed data: the Dhaka Winter Concert with bookings B1 to B6, and a second venue.

Anyone can look at the events and the live seat maps. You sign in when you hold seats.

| Login | Password | Role |
|---|---|---|
| `customer@example.com` | `concert-demo` | customer |
| `customer2@example.com` | `concert-demo` | customer (owns B1 to B6) |
| `organizer@example.com` | `concert-demo` | organizer of all seeded events |
| `organizer2@example.com` | `concert-demo` | organizer without events, to check access |

Useful commands, each after `docker compose exec api python manage.py`:

| Command | What it does |
|---|---|
| `answers` | Prints every answer of [ANSWERS.md](ANSWERS.md) |
| `load_event seed/riverside_theatre.json --slug another` | Loads a venue from JSON; copy that file for your own |
| `seed_big` | Creates 200,000 paid bookings, about 30 seconds |
| `bench_reports` | Times every report on them |
| `testclock shift 540` | Moves the server clock 9 minutes ahead, for every process |
| `testclock set 2027-01-12T19:00:01+06:00` | Sets it to a moment; `reset` goes back to real time |

For a real deployment, copy `.env.example` to `.env`, fill it in, set `ALLOW_TEST_CLOCK=0`, and put HTTPS in
front with `COOKIE_SECURE=1`.

## Tests

```
docker compose run --rm --build tests
```

This one command (or `make test`) runs everything: the backend tests on real PostgreSQL with real parallel
connections, the web app's unit tests, and the browser tests in Chromium. It uses its own databases, so the running
app is not touched. `make test-local` does the same without Docker. GitHub Actions runs both on every push.

| Tests | Cases of Section 9 |
|---|---|
| `backend/tests/test_seat_rules.py`, `test_holds.py` | TC-01 to TC-07, TC-14, TC-15 |
| `backend/tests/test_pricing.py`, `test_payments.py` | TC-08 to TC-13, TC-16 to TC-19 |
| `backend/tests/test_access.py` | TC-20, and the WebSocket |
| `backend/tests/test_gateway.py` | Appendix C: buttons, five retries, signatures |
| `backend/tests/test_reports.py` | TC-22, number of queries. Times: `bench_reports` |
| `e2e/test_browser.py` | TC-21, 360 px, keyboard only, contrast, countdown, late payment |

## Architecture

```mermaid
flowchart LR
    B[Browser] -->|HTTP and WebSocket| W[web: nginx and React files]
    W --> A[api: Django, DRF, Channels]
    A --> P[(PostgreSQL)]
    A <-->|seat changes| R[(Redis)]
    A -->|jobs| R
    R --> K[worker: Celery]
    K --> P
    K -->|signed webhook| A
    B -.->|pay page| G[fake gateway, same Django project]
    G -->|queue webhook| R
```

- **PostgreSQL decides.** Redis carries messages and jobs. If it is down, seats can still be held and nothing is
  sold twice; the worker and the browsers catch up later.
- **The browser decides nothing.** Prices, rules, time and "is it paid" all come from the server.
- **Rules are pure functions** in `pricing.py` and `seat_rules.py`: no database and no clock. `holds.py`,
  `payments.py` and `cancellations.py` do the locking around them.
- **One clock**, `ticketing/clock.py`. Nothing else reads the time.

## Database

```mermaid
erDiagram
    EVENT ||--o{ SECTION : has
    SECTION ||--o{ SEATROW : has
    SEATROW ||--o{ SEAT : has
    EVENT ||--o{ PROMOTION : offers
    EVENT ||--o{ REFUNDTIER : has
    EVENT ||--|| SEATMAPVERSION : counts
    EVENT ||--o{ SEATCHANGE : logs
    USER ||--o{ BOOKING : makes
    EVENT ||--o{ BOOKING : for
    BOOKING ||--|{ BOOKINGSEAT : claims
    SEAT ||--o{ BOOKINGSEAT : "claimed by"
    BOOKINGSEAT ||--o| TICKET : gets
    BOOKING ||--o{ PAYMENT : "paid by"
    BOOKING ||--o{ REFUND : has
    WEBHOOKEVENT ||--|{ WEBHOOKDELIVERY : "arrived as"
```

Sections, rows, prices, limits, fees, offers and refund tiers are rows in these tables. Money is `bigint` poisha,
time is `timestamptz`.

| Constraint or trigger | What it makes impossible |
|---|---|
| `one_active_claim_per_seat`, unique (seat) where active | Selling or holding a seat twice |
| `one_hold_per_key`, unique (user, idempotency_key) | A double click making two holds |
| `booking_paid_once`, unique (booking) where succeeded | Counting two payments for one booking |
| `one_open_payment`, unique (booking) where pending | Two open payments at once |
| Ticket and Refund unique per booked seat | A second ticket or refund for a seat |
| `unused_payment_refunded_once` | Refunding a late payment twice |
| WebhookEvent unique `event_id` | Applying an event twice |
| Trigger `booking_transition` | An illegal change of state |
| Triggers `keep_webhook_*` | Deleting received webhooks |
| Checks on status, `paid_at` and whole-BDT payable | Rows that contradict themselves |

| Index | Used for |
|---|---|
| `booking_sales` (event, paid_at desc, id desc) + payable, status | Daily report, booking list |
| `seat_sales` (section, sold_at) where active | Occupancy |
| `seat_cancelled` (booking) where cancelled | "Some seats cancelled" filter |
| `refund_by_event_day` (event, paid_at) | Refund reports |
| `user_email_trgm`, trigram | Search by part of an email |
| `booking_open_holds`, `booking_missing_tickets` | The two background sweeps |
| `booking_by_user`, `payment_needs_attention` | "My bookings", organizer's to-do list |

## Sign-in: sessions, not JWT

The web app and the API share one origin, so a session cookie is the simpler and safer choice. It is `HttpOnly`,
so a script injected into the page cannot read it, it is sent with the WebSocket handshake by itself, and
signing out works at once. The session is stored in PostgreSQL and the browser keeps only the cookie, nothing in
localStorage. The price is one small query per request, and CSRF protection: `SameSite=Lax` plus a token.

## Who can see what

| | Visitor | Customer | Organizer |
|---|---|---|---|
| Events, live seat map, prices | yes | yes | own events only |
| Hold, pay, cancel | asked to sign in (401) | yes | no (403) |
| A booking | no (401) | own only, others 404 | in the list of own events |
| Reports | no (401) | no (403) | own events, others 404 |
| Add an event, hide or show it | no (401) | no (403) | yes, own events |

The server checks this for REST and for the WebSocket. A seat map never says who holds or bought a seat.

## Adding an event

Sign in as the organizer and choose **Add event**: sections, rows, prices, aisles, offers, fees, limits and refund
rules. The form and the `load_event` command create events through the same code. The form starts with the fees and
limits of the organizer's latest event, which come from the database. A new event is on sale at once, and
**Hide from customers** on the Sales page takes it off again.

## Trade-offs

- **Seat maps are public**, so people can look before they need an account. In return, the busiest pages are open
  to everyone: a real sale would need a limit per network address in front of them.
- **Whole rows are locked.** Two people in the same row wait for each other for a few milliseconds. In return the
  lonely-seat rule always holds.
- **Each event has one version counter**, locked at the end of every seat change. This limits how fast one event
  can sell, but makes a lost message certain to be noticed.
- **An expired hold needs no worker.** Every query treats it as free. The worker only tidies up.
- **The section report** counts seats sold in the chosen days and not cancelled since. **Revenue** is what
  customers paid; refunds are shown beside it and not subtracted.
- **`price_booking`** keeps the four parameters of the brief. Fee and VAT rates come in with `promotions`, so that
  no number is written in the engine.
- **A wrong amount** is shown to the organizer and not refunded automatically: a person should look at it.

More in [DECISIONS.md](DECISIONS.md), [PERFORMANCE.md](PERFORMANCE.md) and [REVIEW.md](REVIEW.md).

## Unfinished

- No sign-up screen. Accounts come from the seed command.
- An event cannot be edited after it is added, only hidden and added again.
- Refunds are recorded but not sent, since the fake gateway has no refund call. A cancellation counts as refunded
  at once; a late payment waits until the organizer marks it.
- Seat maps stop at 5,000 seats. A larger venue needs a map per section.
- One account can hold several bookings at once. Only the rate limit (10 per minute) stands against that.
- No emails: tickets are shown on the booking page.
- Not load-tested; D7 is reasoning.
- From the bonus list: no live demo and no waiting list.

## Hours spent

TODO: fill in the actual hours.
