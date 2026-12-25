# Review of the code in Appendix D

**I would not approve this.** It can sell a seat twice, it lets anyone book as another customer, and one
of its queries can be used to read the whole database. Line numbers refer to the listing at the end.

## Must be fixed before merge

### 1. SQL injection in the report (lines 29-32)
`date` goes straight into the SQL text. `?date=2027-01-01' OR 1=1 --` returns the bookings of every event. A
subquery in its place can read any table, and `'; UPDATE ...` may change one.
**Fix:** `cur.execute("... WHERE event_id = %s AND ...", [event_id, day])`, and parse `day` as a date first.

### 2. Anyone can book as anyone (line 3)
The user comes from `request.data["user_id"]`. Customer 7 sends `{"user_id": 8}` and the hold belongs to
customer 8. Nothing requires a sign-in either.
**Fix:** use `request.user` and require authentication.

### 3. Two customers can hold the same seat (lines 5-9)
The check and the insert are two steps with nothing between them. A and B both ask for C-1, both run
`exists()`, both get `False`, both insert.
**Fix:** run in a transaction, lock the seats' rows, then check, and add a constraint so that the database
itself refuses a second active claim. The constraint is what guarantees it.

### 4. The report has no access control (lines 27-39)
Any visitor can call it with any `event_id` and get customers' email addresses and what they paid.
**Fix:** require the organizer role (403) and check that the event belongs to this organizer (404).

### 5. A late "failed" event cancels a paid booking (line 21)
The status is overwritten whatever it was. `payment.succeeded` arrives, then a delayed `payment.failed` for
the same payment: the booking goes from PAID to FAILED although the money was taken. Every other event type,
such as `payment.pending`, also ends in FAILED.
**Fix:** lock the booking, allow only legal transitions, and ignore types you do not know.

### 6. The amount is never compared (lines 20-22)
A `payment.succeeded` with `"amount": 1` confirms a booking of 7,220 BDT.
**Fix:** compare it with the stored payable. If it differs, do not confirm, and show it to the organizer.

### 7. The signature is checked on the wrong bytes (lines 17-18)
`json.dumps(body)` is not what was sent: Python writes `{"a": 1}` with a space after the colon, the gateway
sent `{"a":1}`. Correct webhooks fail. The answer is still "ok" (problem 8), so paid customers never get
their booking.
**Fix:** HMAC over `request.body`. For this gateway: `{timestamp}.{raw body}`.

### 8. A rejected webhook is answered with 200 (line 24)
With a bad signature the code does nothing and returns "ok". The gateway believes it was delivered and never
retries. After a wrong secret is deployed, every payment of that period is lost without a trace.
**Fix:** answer 401 and log it. Answer 2xx only when the event is stored.

### 9. A late payment takes seats that were sold to someone else (lines 20-22)
Nothing checks whether the hold is still valid. A's hold ends, B buys the same seats, then A's payment
arrives and A's booking becomes PAID too: two tickets for one seat.
**Fix:** in one transaction, lock the seats and check who has them. If they are gone, mark the payment for
refund.

## Should be fixed

### 10. Half a selection can be held (lines 5-9)
Seats are inserted one by one without a transaction. For C-1, C-2, C-3 with C-3 taken, the customer gets
"Seat taken" while C-1 and C-2 stay blocked for 8 minutes.
**Fix:** `transaction.atomic()`, check every seat first, then insert all.

### 11. Replayed webhooks are accepted (lines 16-24)
There is no timestamp in the signature and no `event_id` check. Someone who recorded one valid request can
send it again next month. An ordinary second delivery also sends the ticket email twice (line 23).
**Fix:** sign and check a timestamp (5 minutes), store `event_id` with a unique constraint, and create tickets
in a job that is safe to run twice.

### 12. Sending email inside the webhook (line 23)
If the mail server is slow, the gateway times out and retries, and the customer gets several emails. If it is
down, the webhook answers 500 although the booking is already saved as paid. The email is also sent for a
**failed** payment, because line 23 does not look at the status.
**Fix:** save, commit, then queue a background job, only for PAID.

### 13. Seats are announced before they are saved (line 10)
`broadcast_seat` runs inside the loop. If a later seat is taken or an insert fails, every open map shows
seats as held that should not be. Once problem 10 is fixed with a transaction, this gets worse: a rollback
cannot take the message back.
**Fix:** `transaction.on_commit(...)`.

### 14. Seats of another event, or that do not exist, are accepted (line 4)
`event_id` is never compared with the seats. Someone can hold seats of event 2 through the URL of event 1. If
one of three ids does not exist, the filter drops it silently and the customer holds two seats.
**Fix:** filter by `event_id` and compare the number of seats found with the number requested.

### 15. None of the booking rules are applied (lines 2-12)
No limit of 6 seats, no lonely-seat rule, no check that the event has not started, no rate limit. One request
with every seat id blocks the whole event for 8 minutes, and can be repeated forever.
**Fix:** check the rules on the server, under the same lock.

### 16. Money as float, and the wrong price (lines 11-12)
A seat of 1,002.50 with 5% on top is 1,052.625, which rounds half-up to 1,052.63. This code returns 1052.62.
The formula also leaves out the service fee and every discount, so the customer sees a price that is not the one charged.
**Fix:** integer poisha and one shared price function.

### 17. Bookings land on the wrong day (line 32)
`created_at::date` uses the time zone of the database session, normally UTC. A booking at 00:15 in Dhaka on
31 December is 18:15 UTC on the 30th and is counted there. It also counts unpaid and expired bookings, since
there is no filter on status, and uses the creation time instead of the payment time.
**Fix:** compare `paid_at` with the start and end of the Dhaka day. That can use an index too, which `::date`
cannot.

### 18. The number of queries grows with the bookings (lines 35-38)
For each booking: one query for the user, one for the seats, one per seat for its label. 1,000 bookings with
3 seats are about 5,000 queries. There is no pagination either.
**Fix:** `select_related("user")`, `prefetch_related("seats__seat")`, and pages.

### 19. "Seat taken" is answered with 200, and not which seat (line 7)
The browser treats it as success. The customer cannot tell which seat to change.
**Fix:** 409 with the list of all taken seats.

### 20. A retry holds again or fails (lines 2-12)
There is no Idempotency-Key. After a double click or a lost answer, the second request finds the seats taken,
by the customer's own first request, and says "Seat taken".
**Fix:** store the key with a unique constraint per user and return the same hold.

### 21. `datetime.now()` has no time zone (lines 6 and 9)
With `USE_TZ` on, Django warns and assumes the default zone. If the server's local time differs from
`TIME_ZONE`, a hold ends hours too late or is over at once.
**Fix:** `timezone.now()`, or one clock function that tests can set.

### 22. Two smaller ways the webhook can break (lines 17, 19 and 20)
- `==` on the signature stops at the first different character, so response times leak information.
  Use `hmac.compare_digest`.
- A missing header, a body that is not JSON or an unknown `payment_ref` raises an exception. The gateway gets
  a 500 and retries a request that can never work. Use 401 or 400, and keep the event for the unknown payment.

## The code with line numbers

```text
 1  @api_view(["POST"])
 2  def create_hold(request, event_id):
 3      user = User.objects.get(id=request.data["user_id"])
 4      seats = Seat.objects.filter(id__in=request.data["seats"])
 5      for seat in seats:
 6          if Hold.objects.filter(seat=seat, expires_at__gt=datetime.now()).exists():
 7              return Response({"error": "Seat taken"})
 8          Hold.objects.create(seat=seat, user=user,
 9                              expires_at=datetime.now() + timedelta(minutes=8))
10          broadcast_seat(event_id, seat.id, "HELD")
11      total = sum(float(s.section.price) for s in seats)
12      return Response({"total": round(total * 1.05, 2)})
13
14
15  @csrf_exempt
16  def payment_webhook(request):
17      body = json.loads(request.body)
18      expected = hmac.new(SECRET, json.dumps(body).encode(), hashlib.sha256).hexdigest()
19      if expected == request.headers["X-Signature"]:
20          booking = Booking.objects.get(payment_ref=body["payment_ref"])
21          booking.status = "PAID" if body["type"] == "payment.succeeded" else "FAILED"
22          booking.save()
23          send_ticket_email(booking)
24      return HttpResponse("ok")
25
26
27  @api_view(["GET"])
28  def sales_report(request, event_id):
29      day = request.GET["date"]
30      with connection.cursor() as cur:
31          cur.execute(f"SELECT id FROM booking WHERE event_id = {event_id} "
32                      f"AND created_at::date = '{day}'")
33          ids = [r[0] for r in cur.fetchall()]
34      rows = []
35      for booking in Booking.objects.filter(id__in=ids):
36          rows.append({"customer": booking.user.email,
37                       "seats": [s.seat.label for s in booking.seats.all()],
38                       "total": booking.total})
39      return Response(rows)
```
