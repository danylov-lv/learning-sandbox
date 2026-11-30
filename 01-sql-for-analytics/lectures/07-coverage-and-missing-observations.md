# 07. Coverage and missing observations

A greenhouse team reviews daily irrigation tests for each greenhouse in
service. It wants to see how many routine tests were logged, how many
produced a measurement, and what share of those measurements fell below
the test target of 10 liters. The report needs to show days with no tests
so the team can see where it has no evidence about irrigation performance.

By the end of this chapter, you should be able to build the expected
reporting grid and distinguish a bucket with no events from a bucket with
a measured zero. Use the [module setup](../README.md#setup) to start
PostgreSQL 16 and open a session with
`docker compose exec postgres psql -U sandbox -d sandbox`.
Run the examples in order in one session. The temporary fixture works
without the module seed data.

## Expected keys and dense time series

Start with the report's eligibility rule. The operations roster says when
each greenhouse enters service, and the reporting window specifies which
dates to review. East was already in service when the report started.
West entered service on June 3 and has no logged tests. The report covers
June 2 through June 4. It needs one row for each eligible
`(greenhouse, test_day)` pair, including both days for West. A time series
is dense across the dates when an entity is expected to report.

The test log tells you which greenhouse and day pairs have tests.
Grouping the log yields only those observed pairs. Even a list of
greenhouses selected from the whole log would omit West. Use a roster
for the expected entities and a calendar or schedule for the expected
periods. If every entity is eligible on every date, their Cartesian
product gives the expected keys. Here eligibility starts on a different
date for each greenhouse, so restrict the product using the roster.
[PostgreSQL 16 cross joins](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-JOIN)

```sql
BEGIN;

CREATE TEMP TABLE greenhouse_roster (
    greenhouse text PRIMARY KEY,
    in_service_from date NOT NULL
);

CREATE TEMP TABLE irrigation_tests (
    test_id integer PRIMARY KEY,
    greenhouse text NOT NULL REFERENCES greenhouse_roster (greenhouse),
    test_day date NOT NULL,
    test_kind text NOT NULL,
    liters_delivered integer
);

INSERT INTO greenhouse_roster VALUES
    ('East', DATE '2025-06-01'),
    ('West', DATE '2025-06-03');

INSERT INTO irrigation_tests VALUES
    (1, 'East', DATE '2025-06-02', 'routine', 8),
    (2, 'East', DATE '2025-06-02', 'routine', 12),
    (3, 'East', DATE '2025-06-02', 'routine', NULL),
    (4, 'East', DATE '2025-06-03', 'routine', 12),
    (5, 'East', DATE '2025-06-03', 'training', 4),
    (6, 'East', DATE '2025-06-04', 'training', 4),
    (7, 'East', DATE '2025-06-05', 'routine', 4);
```

The interval is `[2025-06-02, 2025-06-05)`. It has three dates, so
generate integer offsets 0 through 2 and add each offset to the start
date. Subtracting two dates gives a count of days, and adding an integer
to a date gives another date. With its default step of 1,
`generate_series` includes its integer stop, so the last offset is the
number of days minus one. This keeps the June 5 boundary out of the grid.
See [Series endpoints](03-dates-and-time-buckets.md#series-endpoints)
for the timestamp form and how its stop works.
[PostgreSQL 16 date operators](https://www.postgresql.org/docs/16/functions-datetime.html#OPERATORS-DATETIME-TABLE)
[PostgreSQL 16 series-generating functions](https://www.postgresql.org/docs/16/functions-srf.html#FUNCTIONS-SRF-SERIES)

```sql
CREATE TEMP VIEW expected_greenhouse_days AS
WITH report_window (start_date, stop_date) AS (
    VALUES (DATE '2025-06-02', DATE '2025-06-05')
),
report_days AS (
    SELECT w.start_date + s.day_offset AS test_day
    FROM report_window AS w
    CROSS JOIN generate_series(0, w.stop_date - w.start_date - 1) AS s(day_offset)
)
SELECT r.greenhouse, d.test_day
FROM greenhouse_roster AS r
CROSS JOIN report_days AS d
WHERE d.test_day >= r.in_service_from;

SELECT greenhouse, test_day
FROM expected_greenhouse_days
ORDER BY greenhouse, test_day;
```

| greenhouse | test_day |
| --- | --- |
| East | 2025-06-02 |
| East | 2025-06-03 |
| East | 2025-06-04 |
| West | 2025-06-03 |
| West | 2025-06-04 |

Read and check the grid before attaching facts. Each greenhouse appears
once in the roster and each date appears once in the series, so the
eligible pairs are unique. The five rows comprise three days for East
and two for West. West on June 2 falls outside the eligibility rule.
West on June 3 is expected and will remain in the report even with no
test. Use the [key checks from chapter 01](01-grain-joins-and-aggregation.md#checking-query-stages)
when the roster or schedule can supply more than one row per expected key.

## Missing rows, zero counts, and undefined ratios

Keep the grid on the left of a `LEFT JOIN`. Match on both parts of the key
and put the routine-test condition in `ON` so it determines which tests
can match. A day with no routine tests then has one row with null columns
from the test table. The same condition in `WHERE` would discard that row
because `WHERE` keeps only rows for which the predicate is true. Even a
day with only training tests would disappear if you first joined all
tests and then filtered on their kind. A predicate on the grid itself
can go in `WHERE` when it specifies which expected keys to keep.
[PostgreSQL 16 joined tables and join conditions](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-JOIN)
[PostgreSQL 16 `WHERE`](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-WHERE)

```sql
CREATE TEMP VIEW greenhouse_day_tests AS
SELECT d.greenhouse, d.test_day, t.test_id, t.liters_delivered
FROM expected_greenhouse_days AS d
LEFT JOIN irrigation_tests AS t
    ON t.greenhouse = d.greenhouse
   AND t.test_day = d.test_day
   AND t.test_kind = 'routine';

SELECT greenhouse, test_day, test_id, liters_delivered
FROM greenhouse_day_tests
ORDER BY greenhouse, test_day, test_id;
```

| greenhouse | test_day | test_id | liters_delivered |
| --- | --- | ---: | ---: |
| East | 2025-06-02 | 1 | 8 |
| East | 2025-06-02 | 2 | 12 |
| East | 2025-06-02 | 3 | NULL |
| East | 2025-06-03 | 4 | 12 |
| East | 2025-06-04 | NULL | NULL |
| West | 2025-06-03 | NULL | NULL |
| West | 2025-06-04 | NULL | NULL |

At this stage an expected day can repeat once per matching test. Look at
the test ID to distinguish an actual test with a missing reading (test 3)
from the row the join emits for a day without a match (East on June 4).
The test ID is a primary key and is non-null on real test rows.
`COUNT(*)` would count the join's placeholder for the empty day as one
row. Use `COUNT(test_id)` to count logged tests and
`COUNT(liters_delivered)` to count recorded measurements. Use a
`FILTER` on one aggregate when a condition should affect that measure
alone. Here `liters_delivered < 10` is true only for a measured
below-target test.
[PostgreSQL 16 aggregate functions](https://www.postgresql.org/docs/16/functions-aggregate.html)
[PostgreSQL 16 aggregate expressions](https://www.postgresql.org/docs/16/sql-expressions.html#SYNTAX-AGGREGATES)

Name the population in the question before choosing the denominator.
The team asks for the share of **recorded measurements** below target,
so East on June 2 has a share of one out of two. Dividing by the three
logged tests would answer a different question, the fraction of logged
tests known to be below target. To measure coverage against a required
number of tests, you would need that number from the schedule.

```sql
WITH daily_counts AS (
    SELECT greenhouse, test_day,
           COUNT(test_id) AS logged_tests,
           COUNT(liters_delivered) AS measured_tests,
           COUNT(*) FILTER (WHERE liters_delivered < 10) AS below_target_tests
    FROM greenhouse_day_tests
    GROUP BY greenhouse, test_day
)
SELECT greenhouse, test_day, logged_tests, measured_tests, below_target_tests,
       ROUND(below_target_tests::numeric / NULLIF(measured_tests, 0), 2)
           AS below_target_share
FROM daily_counts
ORDER BY greenhouse, test_day;
```

| greenhouse | test_day | logged_tests | measured_tests | below_target_tests | below_target_share |
| --- | --- | ---: | ---: | ---: | ---: |
| East | 2025-06-02 | 3 | 2 | 1 | 0.50 |
| East | 2025-06-03 | 1 | 1 | 0 | 0.00 |
| East | 2025-06-04 | 0 | 0 | 0 | NULL |
| West | 2025-06-03 | 0 | 0 | 0 | NULL |
| West | 2025-06-04 | 0 | 0 | 0 | NULL |

Casting the numerator to `numeric` before division keeps the fraction.
Division of two integral values would truncate it before rounding.
`NULLIF(measured_tests, 0)` gives the division a null denominator when
there are no measurements, so the result is `NULL`. East on June 3 has
a measured zero share because its one measurement met the target.
East on June 4 has zero routine tests and an undefined share. Keeping the
counts alongside the share also exposes a day with logged tests whose
measurements are all missing.
[PostgreSQL 16 mathematical operators and functions](https://www.postgresql.org/docs/16/functions-math.html)
[PostgreSQL 16 `NULLIF`](https://www.postgresql.org/docs/16/functions-conditional.html#FUNCTIONS-NULLIF)

### Self-check

1. West logs a routine test on June 3, and its reading is still pending.
   What happens to that day's three counts and share?
2. If the report extends through June 5 under the same roster, which new
   keys appear? What does the existing log say about each new day?

<details>
<summary>Check your reasoning</summary>

1. West has one logged test, zero measured tests, and zero below-target
   tests. Its share is still `NULL` because the denominator is zero.
2. With June 6 as the exclusive stop, both greenhouses gain a June 5 row.
   East has one measured routine test below target and a share of 1.00.
   West has no tests and an undefined share.

</details>

When you finish, roll back the fixture or close the session.

```sql
ROLLBACK;
```

[Back to the lecture index](../Lectures.md)
