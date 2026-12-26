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
The final failsafe is the database: for every hold or sale the row is marked active, and a partial unique index allows only one active row per seat. I also lock the whole seat row before checking, because the lonely seat rule depends on the neighboring seats and an index can't check that. That lock also means the second customer gets a clear list of the taken seats instead of a database error. I rejected SERIALIZABLE isolation because on a busy row it cancels transactions, and people would sit through retries just to find out that the seat is gone.

### D2. Two free seats remain and a customer wants one
I would let them buy it, but only if they have no better choice in that section. A single person can always take a seat that is already alone, or the end seat of three or more. They are only stuck when every free group in the section is a pair, and only then can a pair be split. The rule is there to help sell more seats, and at that point it would turn away a real buyer for a couple who may never come.

### D3. The payment succeeds one minute after the hold expired
If all the seats are still free, the customer gets them and sees a normal paid booking. If someone else has taken even one of them, the new owner keeps it and the late payment is marked for a full refund. I don't give out the remaining seats, because a group of four doesn't want three. The customer sees that the seats went to someone else, how much is coming back, and a button to choose again.

### D4. Booking states
The booking starts as HELD. Then it can become PAID, EXPIRED or RELEASED. EXPIRED can still become PAID if a late payment arrives and the seats are free, and PAID becomes CANCELLED when the last seat is cancelled. In RELEASED or CANCELLED the seats go back on sale, and those two states are final. Only one function in the code changes the status, and it checks the allowed moves while the booking is locked. A database trigger checks the same list, so even a manual UPDATE can't make an illegal move.

```mermaid
stateDiagram-v2
    [*] --> HELD
    HELD --> PAID: webhook, right amount
    HELD --> EXPIRED: 8 minutes over
    HELD --> RELEASED: customer gives the seats back
    EXPIRED --> PAID: late payment, seats still free
    PAID --> CANCELLED: last seat cancelled
```

### D5. The seat map on a small phone
This honestly depends on how many seats you want, since most people prioritize sitting together, so that is the first question on the screen. Each section then has a button that picks the best seats together, near the front and the center. You can still tap seats yourself: they are 40 px wide, and the row letters stay in place when you swipe. I dropped the idea of fitting a whole row on the screen, because each seat was only 18 px wide and too small to tap.

Screenshots: [mobile](docs/seat-map-mobile.png), [desktop](docs/seat-map-desktop.png).

### D6. A browser misses 20 messages
Every seat change gets the next number for that event, and there are no gaps. If the browser has 17 and the next message is 38, then it knows it missed something. The browser pings the server every 5 seconds and the answer carries the latest number, so it notices even if the lost message was the last one. Then it asks for everything after 17 and gets those 20 changes. If it is more than 200 behind, it gets the whole map again.

### D7. 20,000 people open the seat map in one minute
The API and its database connections would break first, because every visitor loads the full map and then pings every 5 seconds. That is about 330 maps and 4,000 pings per second on two processes. First I would keep the map in Redis for about a second, then answer the pings from Redis too. After that I would run the WebSockets separately from payments and send seat changes in small batches. Last, I would add a waiting room, so people reach the sale at a speed the system can handle. This is my reasoning; it has not been load-tested.
