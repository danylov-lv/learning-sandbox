# 03. Dates, timestamps, and time buckets

A library tracks book returns by hour for operations, by ISO week for staffing,
and by calendar month for branch reports. A return made just before midnight
at a branch can already fall in the next month in UTC. The report needs to
specify which clock defines its periods and which events each period includes.

By the end of this chapter, you should be able to define a reporting calendar
and place boundary events in the intended hour, ISO week, or month. The
examples use their own rows and run independently in PostgreSQL 16. Use the
[module setup](../README.md#setup) to start PostgreSQL and open a session
with `docker compose exec postgres psql -U sandbox -d sandbox`.

## Date and timestamp semantics

| Type | What it represents | Example use |
| --- | --- | --- |
| `date` | A calendar day | A branch's business date |
| `timestamp without time zone` (`timestamp`) | Date and clock fields without an associated zone | A local appointment or fields defined as UTC by the source |
| `timestamp with time zone` (`timestamptz`) | An instant, displayed in the session's `TimeZone` | The time an online return was recorded |

A `timestamp` literal keeps the date and clock fields even if the text
contains a UTC offset. The module stores `price_snapshots.captured_at` as
`timestamp`. A report can use those fields as stored when its contract
specifies that calendar. When a source documents that its `timestamp` fields
represent UTC, `AT TIME ZONE 'UTC'` interprets those fields as a UTC instant.
For an input of type `timestamptz`, `AT TIME ZONE` goes in the other
direction and gives the clock fields in the specified zone.
[Module schema](../seed/schema.sql)
[PostgreSQL 16 timestamp input](https://www.postgresql.org/docs/16/datatype-datetime.html#DATATYPE-DATETIME-INPUT-TIME-STAMPS)
[PostgreSQL 16 `AT TIME ZONE`](https://www.postgresql.org/docs/16/functions-datetime.html#FUNCTIONS-DATETIME-ZONECONVERT)

One system supplies timestamp fields defined as UTC. Another supplies a
timestamp with an explicit offset. Both describe the same return. The
branch uses Los Angeles dates in its reports.

```sql
WITH book_return (utc_fields, returned_at) AS (
    VALUES (TIMESTAMP '2021-01-01 07:30:00',
            TIMESTAMPTZ '2020-12-31 23:30:00-08')
)
SELECT (utc_fields AT TIME ZONE 'UTC') = returned_at AS same_instant,
       utc_fields::date AS utc_date,
       returned_at AT TIME ZONE 'America/Los_Angeles' AS branch_clock,
       (returned_at AT TIME ZONE 'America/Los_Angeles')::date AS branch_date
FROM book_return;
```

| same_instant | utc_date | branch_clock | branch_date |
| --- | --- | --- | --- |
| true | 2021-01-01 | 2020-12-31 23:30:00 | 2020-12-31 |

Casting a `timestamp` to `date` takes its calendar date as stored. A direct
`timestamptz::date` cast uses the session's calendar. Comparing a `timestamp`
directly with a `timestamptz` also uses the session's `TimeZone` to interpret
the `timestamp` fields. Choose the reporting zone explicitly for an instant
and use matching types for comparisons. To preserve the source's zone, store
it separately from the instant.
[PostgreSQL 16 date/time comparisons](https://www.postgresql.org/docs/16/functions-datetime.html)
[PostgreSQL 16 date/time types](https://www.postgresql.org/docs/16/datatype-datetime.html#DATATYPE-DATETIME-TABLE)

## Half-open reporting intervals

Write a reporting period as `[start, stop)`. The lower bound is included
and the upper bound is excluded. Two adjacent periods can then share a
boundary, and a return exactly on that boundary belongs to the period that
starts there. `BETWEEN` includes both endpoints, so neighboring periods
defined with `BETWEEN` can double-count their shared boundary. Using the
next boundary as the stop also works with fractional seconds.
[PostgreSQL 16 comparison predicates](https://www.postgresql.org/docs/16/functions-comparison.html#FUNCTIONS-COMPARISON-PRED-TABLE)

The library wants two hours of activity, from 16:00 up to 18:00 on
December 31. These rows and bounds are all branch clock values on that date.
First select the events in scope and then assign each selected event to its
hour. `date_trunc('hour', returned_at)` returns the starting timestamp of the
hour containing `returned_at`.

```sql
WITH returns (returned_at) AS (
    VALUES (TIMESTAMP '2020-12-31 15:59:59.999999'),
           (TIMESTAMP '2020-12-31 16:00:00'),
           (TIMESTAMP '2020-12-31 16:59:59.999999'),
           (TIMESTAMP '2020-12-31 17:00:00'),
           (TIMESTAMP '2020-12-31 18:00:00')
)
SELECT returned_at, date_trunc('hour', returned_at) AS hour_start
FROM returns
WHERE returned_at >= TIMESTAMP '2020-12-31 16:00:00'
  AND returned_at < TIMESTAMP '2020-12-31 18:00:00'
ORDER BY returned_at;
```

| returned_at | hour_start |
| --- | --- |
| 2020-12-31 16:00:00 | 2020-12-31 16:00:00 |
| 2020-12-31 16:59:59.999999 | 2020-12-31 16:00:00 |
| 2020-12-31 17:00:00 | 2020-12-31 17:00:00 |

The return at 18:00 belongs to the next period. For an instant-based
report with local calendar bounds, interpret each bound in the named
reporting zone and compare instants. In a zone with daylight saving
changes, a local clock hour can occur twice or be skipped. UTC hour keys
are useful when the report counts distinct elapsed hours.
[PostgreSQL 16 ambiguous timestamps](https://www.postgresql.org/docs/16/datetime-invalid-input.html)

## Time buckets and partial periods

Identify a time bucket by its calendar start. Use a `date` key for a day,
the Monday starting a week, or the first day of a month. Keep the time of
day in an hourly key. These typed keys support chronological
ordering, date arithmetic, and joins to other data at the same grain. A
return date and a month-start date can both have type `date` and serve
different purposes. Use the return date to match a daily reference and the
month start to identify a monthly group. Format labels for display after
grouping.

`date_trunc` on a `timestamp` uses its clock fields and produces a
`timestamp`. For a local date key derived from an instant, first project
the instant into the reporting zone and then truncate and cast the result.
When truncating a `timestamptz` directly, PostgreSQL uses the session zone
by default. Its optional third argument supplies an explicit zone and the
result remains a `timestamptz`.
[PostgreSQL 16 `date_trunc`](https://www.postgresql.org/docs/16/functions-datetime.html#FUNCTIONS-DATETIME-TRUNC)

ISO weeks start on Monday, and week 1 contains January 4. Around New
Year's Day, the ISO week can belong to a different year than the calendar
date. To display a week number, pair it with the ISO year. For a grouping
key, the Monday date identifies the week on its own.
[PostgreSQL 16 `EXTRACT`](https://www.postgresql.org/docs/16/functions-datetime.html#FUNCTIONS-DATETIME-EXTRACT)

```sql
WITH returns (returned_at) AS (
    VALUES (TIMESTAMP '2020-12-31 15:20:00'),
           (TIMESTAMP '2021-01-01 09:00:00'),
           (TIMESTAMP '2021-01-04 08:10:00')
)
SELECT returned_at::date AS return_date,
       date_trunc('week', returned_at)::date AS week_start,
       date_trunc('month', returned_at)::date AS month_start,
       EXTRACT(ISOYEAR FROM returned_at) AS iso_year,
       EXTRACT(WEEK FROM returned_at) AS iso_week
FROM returns
ORDER BY returned_at;
```

| return_date | week_start | month_start | iso_year | iso_week |
| --- | --- | --- | ---: | ---: |
| 2020-12-31 | 2020-12-28 | 2020-12-01 | 2020 | 53 |
| 2021-01-01 | 2020-12-28 | 2021-01-01 | 2020 | 53 |
| 2021-01-04 | 2021-01-04 | 2021-01-01 | 2021 | 1 |

A week has a fixed Monday-to-Monday calendar extent. The report window can
cut that week short, and returns may occur on only a few of the included
days. For the library's report from December 30 up to January 6, compare
the calendar week, the days in scope, and the first and last observed
return dates. The example starts with dates already assigned by the
branch calendar. Days in scope include the lower date and exclude the
upper date.

```sql
WITH report_window (start_date, stop_date) AS (
    VALUES (DATE '2020-12-30', DATE '2021-01-06')
),
returns (return_date) AS (
    VALUES (DATE '2020-12-29'), (DATE '2020-12-31'), (DATE '2021-01-01'),
           (DATE '2021-01-05'), (DATE '2021-01-06')
),
weekly AS (
    SELECT date_trunc('week', r.return_date::timestamp)::date AS week_start,
           MIN(r.return_date) AS first_return,
           MAX(r.return_date) AS last_return,
           COUNT(*) AS return_count
    FROM returns AS r
    CROSS JOIN report_window AS w
    WHERE r.return_date >= w.start_date AND r.return_date < w.stop_date
    GROUP BY week_start
)
SELECT b.week_start, b.week_start + 7 AS week_stop,
       GREATEST(b.week_start, w.start_date) AS included_from,
       LEAST(b.week_start + 7, w.stop_date) AS included_until,
       b.first_return, b.last_return, b.return_count
FROM weekly AS b
CROSS JOIN report_window AS w
ORDER BY b.week_start;
```

| week_start | week_stop | included_from | included_until | first_return | last_return | return_count |
| --- | --- | --- | --- | --- | --- | ---: |
| 2020-12-28 | 2021-01-04 | 2020-12-30 | 2021-01-04 | 2020-12-31 | 2021-01-01 | 2 |
| 2021-01-04 | 2021-01-11 | 2021-01-04 | 2021-01-06 | 2021-01-05 | 2021-01-05 | 1 |

The first bucket contributes five eligible calendar days and two returns.
The second contributes two days and one return. The first and last return
dates describe the observed rows. Keep the window dates when comparing
counts across periods with different numbers of days in scope.

### Series endpoints

For a positive step, `generate_series` starts at the given value and stops
before the first value greater than its stop argument. It emits the stop
when a step lands exactly there.
[PostgreSQL 16 series-generating functions](https://www.postgresql.org/docs/16/functions-srf.html#FUNCTIONS-SRF-SERIES)

```sql
SELECT tick_at
FROM generate_series(TIMESTAMP '2021-01-04 12:00:00',
                     TIMESTAMP '2021-01-06 12:00:00',
                     INTERVAL '1 day') AS calendar(tick_at)
ORDER BY tick_at;
```

| tick_at |
| --- |
| 2021-01-04 12:00:00 |
| 2021-01-05 12:00:00 |
| 2021-01-06 12:00:00 |

With a stop of January 6 at 11:59:59, the last tick would fall on January 5.
Check generated keys against the reporting interval when those keys represent
bucket starts. Chapter 07 covers how to use expected keys to report periods
with no observations.

### Self-check

1. A report runs from 09:30 up to 11:00. What is the hour key for a return
   at 09:45? Which part of that hour is in scope? Where does a return at
   11:00 belong?
2. December 30, 2024 is a Monday. What are that day's month key, ISO week
   start, and ISO year and week?

<details>
<summary>Check your reasoning</summary>

1. The key is 09:00. The part in scope is `[09:30, 10:00)`. The 11:00
   return belongs to the 11:00 bucket outside the report window.
2. The month key is 2024-12-01. The week starts on 2024-12-30 and contains
   January 4, so it is week 1 of ISO year 2025.

</details>

[Back to the lecture index](../Lectures.md)
