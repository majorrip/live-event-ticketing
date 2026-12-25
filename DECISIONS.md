# Decisions

## Checkpoints

### C1. What goes wrong if you lock only the requested seats?
The two requests touch different seats, so neither waits for the other. Each one reads row E as empty and is
valid: E-1, E-2 leaves E-3 to E-12 free, and E-4, E-5 leaves E-1 to E-3 free. Both commit, and now E-3 is
alone between E-2 and E-4. No seat was sold twice, so a unique constraint does not notice either. The rule is
about the neighbours, so the neighbours must be locked too. I lock the **whole physical row**
(`SELECT ... FOR UPDATE` on `seatrow`, in id order) and read its seats only after I have the lock. The second
request then sees E-1 and E-2 as taken and is refused with "E-3 would be left on its own".

### C2. Why is money in a float risky, and how is TC-11 rounded?
A float stores binary fractions, so most decimal amounts are only approximated. `1002.50 * 1.05` is exactly
1,052.625 and must round up to 1,052.63, but Python's float gives 1052.62. One poisha is enough for the
webhook amount not to match, or for the seat prices not to add up. I use integer poisha everywhere.

TC-11, four SILVER seats at 31 December 2026, 23:59:59:

| Step | Working | Result |
|---|---|---:|
| Subtotal | 4 x (1,275.00 - 153.00) | 4,488.00 |
| Group | 8% of 4,488.00 | 359.04 |
| After discount | 4,488.00 - 359.04 | 4,128.96 |
| Service fee | 2.5% of 4,128.96 = 103.224, the third decimal is 4, so down | **103.22** |
| VAT | 5% of (4,128.96 + 103.22) = 5% of 4,232.18 = 211.609, so up | **211.61** |
| Payable | 4,128.96 + 103.22 + 211.61 = 4,443.79, to whole BDT | **4,444** |

In integers: `(412896 * 250 + 5000) // 10000 = 10322`.

### C3. The server commits the payment, then crashes
1. The commit saved four things together: the webhook event, the payment, the booking as PAID and the seats
   as sold. The ticket job was not queued and the gateway got no answer.
2. The customer's page keeps asking for the booking. When the server is back, it shows "Paid. Your tickets are
   being made."
3. The gateway sees no 2xx and sends the same `event_id` again, with a new timestamp and signature.
4. We find that event with an outcome already set. We store the delivery, change nothing and answer 200.
5. The worker looks every 15 seconds for paid bookings without tickets, finds this one and creates them.
6. If the first job had been queued after all, both run. The booking lock makes them take turns, the second
   finds `tickets_issued_at` set, and a unique key on the seat would refuse a second ticket.

If the crash came *before* the commit, nothing was saved, and the retry does all the work.

### C4. Why can page 5,000 be slow even with an index?
`OFFSET 124975` does not jump. PostgreSQL walks through 124,975 index entries and throws them away, so each
page is slower than the one before. New sales also shift the rows, so people see a booking twice or miss one.
I page by position instead: the "Older" button sends the time and id of the last row, and the query continues
from there (`paid_at, id < last seen`). Page 5,000 takes 12 ms, like page 2. The price is that you cannot jump
to a page number. For that there are the date range and the search. Counting is a second trap, so I stop at
10,000.

## Decision points

### D1. How does the database make a double sale impossible?
A mix, with one clear guarantee: a **partial unique index** allows only one `active = true` claim per seat, so
a second one fails whatever the code does. Before that come **row locks** on the physical seat row, because
they also protect the lonely-seat rule and let me answer with the exact list of taken seats. All code locks in
one order (seat rows, bookings, payment, map version), so requests cannot deadlock. I rejected `SERIALIZABLE`:
it is correct for both rules, but on a popular row it aborts transactions, and 49 of 50 customers would go
through retries only to learn that the seats are gone. As a check I removed the lock: five tests failed, but
the index still refused every double sale.

### D2. Two free seats remain and a customer wants one
They may buy it, but only when there is no better choice **in that section**. A single customer can always take
a lonely seat, or the end seat of three or more, so they are stuck exactly when every free group in the section
is a pair; only then may a pair be split. The rule exists to sell more seats, and at that point it would turn
away a paying customer for a couple that may never come. I look at the section and not the whole event, because
a free VIP seat for 3,500 is no answer to someone who wants 1,275. TC-02 and TC-03 still block, since other
seats are free there.

### D3. The payment succeeds one minute after the hold expired
**Seats still free:** the customer gets them, under the same row locks as a new hold, and sees a normal paid
booking. **Somebody else has at least one of them,** sold or on hold: the new owner keeps it, and the late
payment becomes `REFUND_DUE` for the full amount. I do not hand out the remaining seats, because a family of
four does not want three. The customer reads that the seats went to someone else, how much comes back and that
they need to do nothing, with a button to choose again. The organizer sees the payment on the dashboard and
marks it as refunded.

### D4. Booking states

```mermaid
stateDiagram-v2
    [*] --> HELD
    HELD --> PAID: webhook, right amount
    HELD --> EXPIRED: 8 minutes over
    HELD --> RELEASED: customer gives the seats back
    EXPIRED --> PAID: late payment, seats still free
    PAID --> CANCELLED: last seat cancelled
```

`RELEASED` and `CANCELLED` are final, and a booking with only some seats cancelled stays `PAID`. `states.move()`
is the only function that writes the status, and it checks this table while the booking is locked. A database
trigger has the same table, so an `UPDATE` typed into psql fails as well. Payments have their own states, so a
failed, wrong or late payment never has to be squeezed into the booking.

### D5. The seat map on a small phone
First comes one question, **how many seats?**, and then each section shows its price and a "Pick 2 together"
button that finds the best legal seats near the front and the centre. Most people never have to hit a small
seat; those who want to get 40 px seats, a map that starts at the centre, and row letters that stay in place
while swiping. The chosen seats, the full price and the Hold button stay at the bottom of the screen. Sold is a
cross, someone else's hold a dashed clock and your choice a tick, so nothing depends on colour. **Tried and
dropped:** fitting whole rows into 360 px, because a seat was then 18 px wide, too small to tap safely.

Screenshots: [mobile](docs/seat-map-mobile.png), [desktop](docs/seat-map-desktop.png).

### D6. A browser misses 20 messages
Every seat change gets the next number of its event, in the same transaction as the change, so there are no
holes in the numbers. If 17 is followed by 38, the browser knows that it missed something. It also pings every
5 seconds and the answer carries the current number, which covers a lost *last* message and a dead line. It then
asks `GET /api/events/1/changes?after=17` and gets the 20 changes, or a full map if it is more than 200 behind.
Repeated and old messages are ignored.

### D7. 20,000 people open the seat map in one minute
I have not load-tested this; it is reasoning, not measurement. The API processes and their database connections
break first: about 330 full maps per second, plus 4,000 version checks per second from the pings, on two
processes. Row locks come much later, since people only wait for others in the same row. I would change this, in
this order:

1. Cache the map in Redis per event for a second. The version number already repairs a slightly old copy.
2. Answer pings from Redis.
3. Run WebSockets in separate processes, so that viewers cannot slow down payments.
4. Collect seat changes for 200 ms and send them as one message.
5. Put a waiting room in front of the sale.
