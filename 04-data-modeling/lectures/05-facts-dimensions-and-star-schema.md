# 05. Facts, dimensions, and the star schema

A distribution centre logs each completed trailer unload. Operations wants
to compare throughput by business date and dock handling zone. A dock can
switch from general freight to chilled freight. Reports should use the
handling zone in effect when the unload completed.

By the end of this chapter, you should be able to declare the grain of a
fact table, choose compatible dimensions and measures, and predict how
joining and aggregating a star schema will affect a report.

## Start with the business process and grain

Kimball's design sequence begins with the business process and then the
grain. Dimensions and facts follow from those two decisions. Write a
grain statement that names the measurement event in business language.
[Kimball's four-step design process](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/four-4-step-design-process/)

| Decision | Unload example |
| --- | --- |
| Business process | Completing an inbound trailer unload |
| Grain | One completed unload identified by an unload code |
| Dimensions | The dock version and business date at completion |
| Facts | The pallets handled and minutes elapsed for that unload |

This is an atomic transaction fact table for the captured unload process.
Two completed unloads can share a dock and date, so their dimension keys
can match. `unload_code` still identifies each individual event. A row per
pallet or a row per dock per day would have a different grain and support
different questions. Mixing daily totals with individual events would make
an ordinary sum count the same work twice. [Kimball on grain](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/grain/)

## Choose dimension keys and shared definitions

The `dock_code` identifies a physical dock. The dimension may contain
several rows with that code because each row describes one version of the
dock. Give every version its own surrogate key. If `D07` changes zones,
one key can still point to the general freight version and a different
key can point to the chilled freight version. An equality join from the
fact to the version key returns at most one dimension row. Joining to
the natural code alone could duplicate every fact for that dock.
[SCD Type 2 validity intervals](04-scd2-and-point-in-time-state.md#store-nonoverlapping-validity-intervals)
and [Kimball on dimension surrogate keys](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/dimension-surrogate-key/).

The fact stores a resolved key. Its meaning is that the loader selected
the dimension version effective at the unload's completion instant. A
foreign key establishes that the referenced version exists. Correctness
of the temporal match still depends on the load. Reports can group by
the dimension's handling zone without repeating a temporal lookup. The
next chapter covers how to check and assign those keys.

Give the calendar dimension one row per business date, including dates
with no unloads. Store attributes such as the week start, fiscal period,
or fulfilment holiday when reports use those definitions. The unload fact
keeps the exact timestamp for audit and carries a separate date key for
reporting. This centre uses the local calendar day at completion in
`America/Chicago`. A company that closes its operating day at a shift
boundary would define that boundary before assigning date keys.
[Kimball on calendar dimensions](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/calendar-date-dimension/)
and [PostgreSQL 16 time zone conversion](https://www.postgresql.org/docs/16/functions-datetime.html#FUNCTIONS-DATETIME-ZONECONVERT).

Conformed dimensions use consistent attribute definitions and values
across business processes. An inventory receipts mart and the unload mart
could reuse this calendar if they agree on business dates and week starts.
Then separate reports can align on those attributes. Naming two fields
`business_date` gives no such guarantee if one process uses UTC days and
the other uses site-local days. [Kimball on conformed dimensions](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/conformed-dimension/)

## Read an already populated star

Open a fresh `psql` session on the [module database](../README.md#quick-start)
and run the blocks in order with autocommit enabled. The example inserts
three facts with the appropriate version and date keys already selected.

```sql
SET TIME ZONE 'UTC';

CREATE TEMP TABLE dim_dock (
    dock_version_key integer PRIMARY KEY,
    dock_code text NOT NULL,
    handling_zone text NOT NULL,
    valid_from timestamptz NOT NULL,
    valid_to timestamptz CHECK (valid_from < valid_to)
);

CREATE TEMP TABLE dim_operating_date (
    date_key integer PRIMARY KEY,
    business_date date NOT NULL UNIQUE,
    week_start date NOT NULL
);

CREATE TEMP TABLE fact_unload (
    unload_code text PRIMARY KEY,
    completed_at timestamptz NOT NULL,
    dock_version_key integer NOT NULL REFERENCES dim_dock,
    date_key integer NOT NULL REFERENCES dim_operating_date,
    pallet_count integer NOT NULL CHECK (pallet_count >= 0),
    unload_minutes integer NOT NULL CHECK (unload_minutes > 0)
);

INSERT INTO dim_dock VALUES
    (81, 'D07', 'general', '2025-06-01 05:00+00', '2025-06-02 05:00+00'),
    (82, 'D07', 'chilled', '2025-06-02 05:00+00', NULL);

INSERT INTO dim_operating_date VALUES
    (20250601, '2025-06-01', '2025-05-26'),
    (20250602, '2025-06-02', '2025-06-02'),
    (20250603, '2025-06-03', '2025-06-02');

INSERT INTO fact_unload VALUES
    ('U100', '2025-06-01 20:00+00', 81, 20250601, 10, 10),
    ('U101', '2025-06-02 02:00+00', 81, 20250601, 30, 60),
    ('U102', '2025-06-02 15:00+00', 82, 20250602, 30, 30);

SELECT f.unload_code, f.completed_at::date AS utc_date,
       (f.completed_at AT TIME ZONE 'America/Chicago')::date AS local_date,
       d.business_date, k.dock_code, k.handling_zone
FROM fact_unload AS f
JOIN dim_dock AS k USING (dock_version_key)
JOIN dim_operating_date AS d USING (date_key)
ORDER BY f.unload_code;
```

| Unload | UTC date | Local date | Business date | Dock | Handling zone |
| --- | --- | --- | --- | --- | --- |
| `U100` | `2025-06-01` | `2025-06-01` | `2025-06-01` | `D07` | `general` |
| `U101` | `2025-06-02` | `2025-06-01` | `2025-06-01` | `D07` | `general` |
| `U102` | `2025-06-02` | `2025-06-02` | `2025-06-02` | `D07` | `chilled` |

`U101` completed on June 2 in UTC and June 1 at the site. The cast to
`utc_date` uses the UTC setting at the start of the example. The stored
business date stays the same in any session because the date key already
points to the selected calendar row. The calendar has June 3, but the
fact-driven query has no unload for that date.

## Aggregate at the declared grain

Pallet counts and unload durations are additive across these distinct
events. Concurrent unloads contribute duration separately, so summing
minutes measures unload effort in time units. A throughput rate is
non-additive. To report pallets per unload-hour for a group, first sum
pallets and minutes and then divide. That gives each unload's individual
rate a weight proportional to its duration. An arithmetic mean of
individual rates gives every unload equal weight and answers a different
question. A daily inventory balance is an example of a semi-additive
measure. Balances at the same time can be summed across independent
locations. Summing a location's balance across days does not give its
inventory balance at any point in time. [Kimball on additive, semi-additive,
and non-additive facts](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/additive-semi-additive-non-additive-fact/)

```sql
SELECT d.business_date, k.handling_zone,
       count(*) AS unloads,
       sum(f.pallet_count) AS pallets,
       sum(f.unload_minutes) AS minutes,
       round(60.0 * sum(f.pallet_count) / sum(f.unload_minutes), 2) AS throughput,
       round(avg(60.0 * f.pallet_count / f.unload_minutes), 2) AS mean_unload_rate
FROM fact_unload AS f
JOIN dim_dock AS k USING (dock_version_key)
JOIN dim_operating_date AS d USING (date_key)
GROUP BY GROUPING SETS ((d.business_date, k.handling_zone), ())
ORDER BY d.business_date NULLS LAST, k.handling_zone;
```

| Business date | Handling zone | Unloads | Pallets | Minutes | Throughput | Mean unload rate |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `2025-06-01` | `general` | 2 | 40 | 70 | 34.29 | 45.00 |
| `2025-06-02` | `chilled` | 1 | 30 | 30 | 60.00 | 60.00 |
| All dates | All zones | 3 | 70 | 100 | 42.00 | 50.00 |

The total row uses the ungrouped set `()` and prints null grouping
columns. Both rate columns have units of pallets per unload-hour. The two
events on June 1 have rates of 60 and 30. The 30-pallet rate applies for
six times as long, so the group throughput is closer to 30. The event
count stays three because each fact joins to one row in each dimension.
[PostgreSQL 16 grouping sets](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-GROUPING-SETS)

## Self-check

1. A single unload includes pallets of several temperature classes. How
   would that affect the grain of a report by pallet temperature class?
2. A new report should include June 3 with an unload count of zero. Which
   table supplies the complete list of dates, and which column can be
   counted after joining to the unloads?
