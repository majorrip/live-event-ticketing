# Answers

Every answer below is printed by the project's own code, from a fresh copy of the event that is rolled
back afterwards:

```
docker compose exec api python manage.py answers
```

The Appendix B bookings go through the real hold, the signed webhook and the ticket job
(`backend/ticketing/seed_data.py`).

## Q1. Payable of each booking

| Booking | Payable (BDT) | Booking discount | Coupon |
|---|---:|---|---|
| B1 | 7,508 | none | none entered |
| B2 | 7,808 | Group, 633.60 | Valid, but 600.00 is less than the group discount |
| B3 | 3,623 | none | Subtotal 3,366.00 is below 5,000 |
| B4 | 4,117 | none | Subtotal 3,825.00 is below 5,000 |
| B5 | 7,910 | Group, 642.00 | Ended at that very second |
| B6 | 20,444 | Group, 1,680.00 | none entered |
| **Total** | **51,410** | | |

## Q2. Revenue per business day in Asia/Dhaka

| Day | Revenue (BDT) | Bookings |
|---|---:|---|
| 2026-12-30 | 7,508 | B1 |
| 2026-12-31 | 11,431 | B2, B3 |
| 2027-01-01 | 4,117 | B4 |
| 2027-01-02 to 2027-01-09 | 0 | none |
| 2027-01-10 | 28,354 | B5, B6 |

Grouping by UTC date puts **B2, B4 and B5** on the wrong day, each one day too early. All three were
paid between 18:00 and 24:00 UTC, which is already the next day in Dhaka (UTC+6).

## Q3. B5 step by step

Seats D-5, D-6, D-7 (GOLD) and H-8 (SILVER), at 2027-01-09T18:00:00Z = 10 January 2027, 00:00:00 in Dhaka.

| Step | Working | BDT |
|---|---|---:|
| Gross | 3 x 2,250.00 + 1,275.00 | 8,025.00 |
| Early bird | ended on 1 January | 0.00 |
| Subtotal | | 8,025.00 |
| Group discount, 4 seats | 8% x 8,025.00, exact | 642.00 |
| After discount | 8,025.00 - 642.00 | 7,383.00 |
| Service fee | 2.5% x 7,383.00 = 184.575, half-up to 184.58, above the maximum | 150.00 |
| VAT | 5% x (7,383.00 + 150.00) = 5% x 7,533.00, exact | 376.65 |
| Sum | 7,383.00 + 150.00 + 376.65 | 7,909.65 |
| **Payable** | half-up to whole BDT | **7,910** |

**Why no STAGE15?** It is valid only *before* 10 January 2027, 00:00 in Dhaka. The hold was created at
exactly that moment, so it is one second too late. The coupon would also have lost: it is capped at
600.00 and the group discount is 642.00.

## Q4. B2 cancels C-3 and C-4 at 2027-01-12T13:00:01Z

The refund is **1,821.60 BDT**, in the **50% tier**.

- In Dhaka this is 12 January, 19:00:01. The event starts 2 days, 23 hours, 59 minutes and 59 seconds
  later, one second short of the 72 hours needed for 90%.
- Net price per seat: (7,920.00 - 633.60) / 4 = 1,821.60.
- 1,821.60 x 50% = 910.80 per seat, two seats.

## Q5. Occupancy after Q4

| Section | Sold | Seats | Occupancy |
|---|---:|---:|---:|
| VIP | 8 | 20 | 40.00% |
| GOLD | 5 | 48 | 10.42% |
| SILVER | 7 | 90 | 7.78% |

## Q6. Fewest single seats before row C is stuck

**4 seats.** One arrangement (X = sold, . = free):

```
 1  2  3  4  5  6  7  8  9 10 11 12
 X  .  .  X  .  .  X  .  .  X  .  .
```

**When is a single seat bookable?** Look at a group of neighbouring free seats:

- One seat: bookable, it was already alone.
- Two seats: blocked, taking either leaves the other one alone.
- Three or more: bookable, take the seat at the end and two or more stay together.

So the row is stuck only when every free group has exactly two seats.

**Why not fewer?** Three sold seats leave 9 free seats in at most 4 groups. Four groups of two hold only
8, so some group has at least 3 seats, and its end seat can be booked. With fewer sold seats there are
more free seats in fewer groups, so the same holds.

The command also checks this by brute force: it follows every legal order of single bookings and finds
no stuck row at 0, 1, 2 or 3 sold seats, and 5 stuck arrangements at 4.

## Q7. Signature of the second example

```
122db64ebf4ce33508c07469890222bfa31bc97269f8592d17cc77e9f5589b88
```

The same function reproduces the signature of the first example
(`tests/test_payments.py::test_example_signature_of_appendix_c`).
