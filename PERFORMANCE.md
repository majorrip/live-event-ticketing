# Performance

Data: `python manage.py seed_big` creates one event with 480,000 seats and 200,000 paid bookings
(about 400,000 seats, 50,000 customers, 90 days of sales). It takes about 28 seconds.

Measure it yourself with `python manage.py bench_reports`. It goes through the real endpoint
(session, permissions, SQL, JSON), 15 times each, and flags anything over 300 ms.

## Result

Measured on 2 CPU cores, PostgreSQL 16 with default memory settings, warm cache, full 90-day range.

| Endpoint | Before, median ms | After, median ms | After, worst ms | SQL queries |
|---|---:|---:|---:|---:|
| Revenue per day | 99.9 | 22.7 | 31.3 | 4 |
| Sections, occupancy, refunds | 122.6 | 51.2 | 134.9 | 8 |
| Booking list, 10 rows | 87.6 | 9.9 | 13.0 | 9 |
| Booking list, 100 rows | 97.3 | 20.6 | 62.4 | 9 |
| Booking list, page 5,000 | 56.8 | 11.7 | 61.4 | 9 |
| Search by email, one person | 32.4 | 21.3 | 24.2 | 10 |
| Search by email, a third of all customers | 122.3 | 127.8 | 150.1 | 10 |

Everything was already below 300 ms on this machine, but two endpoints read whole tables, so they
would have crossed the line on a slower disk or with more events in the same tables. The query count
is the same for 10 and 100 rows; `tests/test_reports.py` checks that (TC-22).

"Before" was measured with 7 runs and "after" with 15, on two builds of the same generated data.

## The slowest query: revenue per business day

### Before: 121 ms

```sql
SELECT (paid_at AT TIME ZONE 'Asia/Dhaka')::date AS day, sum(payable), count(*)
  FROM ticketing_booking
 WHERE event_id = 3 AND paid_at >= '2026-09-26 00:00+06' AND paid_at < '2026-12-26 00:00+06'
 GROUP BY 1
```

```text
GroupAggregate  (rows=199966) (actual time=83.949..106.835 rows=91 loops=1)
  Buffers: shared hit=5414, temp read=638 written=641
  ->  Sort  (rows=199966) (actual time=83.846..95.589 rows=200000 loops=1)
        Sort Method: external merge  Disk: 5104kB
        ->  Seq Scan on ticketing_booking  (rows=199966) (actual time=0.008..55.765 rows=200000 loops=1)
              Rows Removed by Filter: 6
              Buffers: shared hit=5414
JIT: Total 11.909 ms
Execution Time: 121.232 ms      (whole report, with the calendar and refunds joined)
```

Three things are wrong here:

1. There is no index for "paid bookings of one event in time order", so it reads the whole table.
2. PostgreSQL has no statistics for the expression `(paid_at AT TIME ZONE ...)::date`. It expected
   199,966 groups and got 91, so it chose to sort 200,000 rows, on disk.
3. JIT compilation costs 12 ms and saves nothing.

### After: 30 ms

```sql
SELECT d::date, sales.revenue, sales.bookings
  FROM generate_series(first, last, interval '1 day') AS d
 CROSS JOIN LATERAL (SELECT d::date::timestamp       AT TIME ZONE 'Asia/Dhaka' AS starts,
                            (d::date + 1)::timestamp AT TIME ZONE 'Asia/Dhaka' AS ends) AS day
 CROSS JOIN LATERAL (SELECT coalesce(sum(payable), 0) AS revenue, count(*) AS bookings
                       FROM ticketing_booking
                      WHERE event_id = 3 AND paid_at >= day.starts AND paid_at < day.ends) AS sales
```

```text
Nested Loop  (actual time=0.106..27.383 rows=91 loops=1)
  Buffers: shared hit=2469
  ->  Function Scan on generate_series d  (actual time=0.014..0.024 rows=91 loops=1)
  ->  Aggregate  (actual time=0.300..0.300 rows=1 loops=91)
        ->  Index Only Scan using booking_sales  (actual time=0.004..0.200 rows=2198 loops=91)
              Heap Fetches: 0
Execution Time: 29.680 ms       (whole report, with refunds)
```

### What changed

- **Index `booking_sales`** on `(event_id, paid_at DESC, id DESC) INCLUDE (payable, status)
  WHERE paid_at IS NOT NULL`, 13 MB. It holds everything the report needs, so the table is not read.
- **One index range per day** instead of one large group. No sort and no guess about the number of
  groups. Days without sales come out as zero by themselves.
- **`jit=off` and `random_page_cost=1.1`** on our connections: short queries, SSD storage.

## Other changes

- **Booking list** uses the same index in page order and stops after one page.
- **Occupancy** counted 480,000 seats on every request. Each row now stores `seat_count`, written when
  the venue is loaded. Sold seats come from the small partial index `seat_sales`.
- **Email search** uses a trigram index. It looks up at most 1,001 people first: for a short list,
  PostgreSQL starts from their bookings, for a broad one it walks the bookings. My first version left
  the choice to the planner, and a search without any match took 300 ms because it walked all 200,000
  bookings.
- **The result count stops at 10,000** and the screen then says "more than 10,000".

## Limits

- The broad email search is the slowest endpoint now. It is mostly the capped count.
- Index-only scans depend on autovacuum. `seed_big` runs `VACUUM (ANALYZE)` itself.
- Past a few million bookings per event I would keep a table of daily totals.
