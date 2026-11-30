# 05. As-of joins

An as-of join finds the reference version that applies when an event happened.
For each event, define its reference key, the time used for lookup, and the
rules that determine which versions are eligible. Resolve the reference row
while the data still has one row per event.

Read [Row grain and join cardinality](01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality),
[Date and timestamp semantics](03-dates-and-time-buckets.md#date-and-timestamp-semantics),
and [Selecting one row per key](04-windows-and-row-selection.md#selecting-one-row-per-key)
before working through this chapter.

## Equality and effective dates

A workshop estimates water use from pulse counts logged by its flow sensors.
A calibration gives liters per pulse for one sensor and takes effect at the
start of its stated workshop date. Each reading is an event with a unique
`reading_id`. The lookup key is `sensor_id` and the lookup time is
`reading_day`, the workshop date on which the pulses were measured. If
calibration varies by sensor and operating mode, both belong in the lookup
key. A later upload date would answer a different question. If calibrations
can change during a day, keep times precise enough to tell which version
was active.

Start PostgreSQL using the [module setup](../README.md#setup). From the module
directory, open one session with `docker compose exec postgres psql -U sandbox -d sandbox`.
Run the SQL blocks in order in that session. The example uses temporary
objects and needs no seed data.

```sql
BEGIN;

CREATE TEMP TABLE pulse_readings (
    reading_id integer PRIMARY KEY,
    sensor_id text NOT NULL,
    reading_day date NOT NULL,
    pulse_count integer NOT NULL
);

CREATE TEMP TABLE calibration_versions (
    sensor_id text NOT NULL,
    effective_from date NOT NULL,
    liters_per_pulse numeric(4, 2) NOT NULL,
    PRIMARY KEY (sensor_id, effective_from)
);

INSERT INTO pulse_readings VALUES
    (101, 'press-1', DATE '2026-01-01', 5),
    (102, 'press-1', DATE '2026-01-02', 10),
    (103, 'press-1', DATE '2026-01-05', 20),
    (104, 'press-1', DATE '2026-01-08', 40),
    (105, 'press-2', DATE '2026-01-05', 10),
    (106, 'press-3', DATE '2026-01-08', 10);

INSERT INTO calibration_versions VALUES
    ('press-1', DATE '2026-01-02', 0.50),
    ('press-1', DATE '2026-01-08', 0.25),
    ('press-2', DATE '2026-01-04', 0.80);
```

An exact-date join is appropriate when the reference supplies a value
specifically for each day and the contract requires a match for that date.
Here equality only matches readings that happened on a calibration's start
date. The reference table's primary key gives at most one such match per
reading. The left join keeps the other readings in the result.

```sql
SELECT r.reading_id, c.effective_from
FROM pulse_readings AS r
LEFT JOIN calibration_versions AS c
    ON c.sensor_id = r.sensor_id
   AND c.effective_from = r.reading_day
ORDER BY r.reading_id;
```

| reading_id | effective_from |
| ---: | --- |
| 101 | NULL |
| 102 | 2026-01-02 |
| 103 | NULL |
| 104 | 2026-01-08 |
| 105 | NULL |
| 106 | NULL |

The calibration log records changes. An effective-from version applies
until the next version for that sensor takes effect. A version is eligible
if its sensor matches and `effective_from <= reading_day`. Among eligible
versions, the latest start wins. Reading 103 therefore uses the January 2
version even though January 5 has no entry for its sensor. The January 8
version first applies on January 8. Reading 101 precedes the first version
for its sensor, and reading 106 has no version for its sensor at all.

### When a gap means no coverage

A certificate with an expiration date follows a different contract. Both
bounds matter. Write the validity period as `[valid_from, valid_until)`
and keep a match only when the reading date falls within it. If the January
2 certificate for press-1 expires at the start of January 5, reading 103
falls outside both certificates for that sensor.
[Half-open reporting intervals](03-dates-and-time-buckets.md#half-open-reporting-intervals)

This alternative reference lists non-overlapping certificates with finite
end dates. Keep the validity predicates in `ON` so unmatched readings
survive the left join.

```sql
WITH certificates (sensor_id, valid_from, valid_until) AS (
    VALUES
        ('press-1', DATE '2026-01-02', DATE '2026-01-05'),
        ('press-1', DATE '2026-01-08', DATE '2026-02-01'),
        ('press-2', DATE '2026-01-04', DATE '2026-02-01')
)
SELECT r.reading_id, c.valid_from
FROM pulse_readings AS r
LEFT JOIN certificates AS c
    ON c.sensor_id = r.sensor_id
   AND c.valid_from <= r.reading_day
   AND r.reading_day < c.valid_until
ORDER BY r.reading_id;
```

| reading_id | valid_from |
| ---: | --- |
| 101 | NULL |
| 102 | 2026-01-02 |
| 103 | NULL |
| 104 | 2026-01-08 |
| 105 | 2026-01-04 |
| 106 | NULL |

Overlapping certificates would give this join more than one match for some
readings. The reference contract should either prohibit overlaps per sensor
or state which overlapping version takes priority.
[PostgreSQL 16 range constraints](https://www.postgresql.org/docs/16/rangetypes.html#RANGETYPES-CONSTRAINT)
[PostgreSQL 16 joined tables](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-JOIN)

## Selecting and validating temporal matches

Return to the effective-from log. In a `LATERAL` lookup, the subquery can
use the sensor and date of the current reading. It sorts that reading's
eligible versions by start date and takes the first. `ON true` accepts
whatever the lookup returns, and `LEFT JOIN` supplies null reference
columns when there is no result. The primary key makes the start date unique
within the sensor, so the ordering identifies one winner.
[PostgreSQL 16 LATERAL subqueries](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-LATERAL)
[PostgreSQL 16 LIMIT and OFFSET](https://www.postgresql.org/docs/16/queries-limit.html)

```sql
CREATE TEMP VIEW calibrated_readings AS
SELECT r.reading_id, r.sensor_id, r.reading_day, c.effective_from,
       r.pulse_count * c.liters_per_pulse AS estimated_liters
FROM pulse_readings AS r
LEFT JOIN LATERAL (
    SELECT v.effective_from, v.liters_per_pulse
    FROM calibration_versions AS v
    WHERE v.sensor_id = r.sensor_id
      AND v.effective_from <= r.reading_day
    ORDER BY v.effective_from DESC
    LIMIT 1
) AS c ON true;

SELECT reading_id, effective_from, estimated_liters
FROM calibrated_readings
ORDER BY reading_id;
```

| reading_id | effective_from | estimated_liters |
| ---: | --- | ---: |
| 101 | NULL | NULL |
| 102 | 2026-01-02 | 5.00 |
| 103 | 2026-01-02 | 10.00 |
| 104 | 2026-01-08 | 10.00 |
| 105 | 2026-01-04 | 8.00 |
| 106 | NULL | NULL |

If the source allows several rows with the same start, check what they mean.
For example, if the contract says the highest accepted revision replaces
earlier revisions for that start, use `effective_from DESC, revision_no DESC`
after restricting the candidates to accepted revisions. The sort should
uniquely identify a winner within the reference key. With no defined
precedence, investigate conflicting rows before using a conversion factor.

### Selecting from candidate rows

You can also expose all eligible versions by joining first and numbering the
candidates. Partition by the event key. Several readings can share a sensor,
and each needs its own winner. The left join creates one row with null
reference columns for each reading with no candidates. For a reading with
matches, every candidate in its partition has a non-null start date.
[PostgreSQL 16 window function tutorial](https://www.postgresql.org/docs/16/tutorial-window.html)

```sql
CREATE TEMP VIEW ranked_calibrations AS
SELECT r.reading_id, c.effective_from,
       r.pulse_count * c.liters_per_pulse AS estimated_liters,
       ROW_NUMBER() OVER (
           PARTITION BY r.reading_id
           ORDER BY c.effective_from DESC
       ) AS position
FROM pulse_readings AS r
LEFT JOIN calibration_versions AS c
    ON c.sensor_id = r.sensor_id
   AND c.effective_from <= r.reading_day;

SELECT reading_id, effective_from, position
FROM ranked_calibrations
ORDER BY reading_id, position;

SELECT reading_id, effective_from, estimated_liters
FROM ranked_calibrations
WHERE position = 1
ORDER BY reading_id;
```

| reading_id | effective_from | position |
| ---: | --- | ---: |
| 101 | NULL | 1 |
| 102 | 2026-01-02 | 1 |
| 103 | 2026-01-02 | 1 |
| 104 | 2026-01-08 | 1 |
| 104 | 2026-01-02 | 2 |
| 105 | 2026-01-04 | 1 |
| 106 | NULL | 1 |

Filtering in the outer query produces the same six rows and estimates as
the lateral lookup. Reading 104 shows why an eligibility join alone can
multiply the event rows. Reading 101 shows why position 1 alone cannot
tell whether a match exists. Inspect the non-nullable reference start
column to check that.

### Checking event grain and converting before aggregation

Check the number of output rows against the input, test that each event key
appears once, and inspect unmatched readings. A count can look right when
a missing event and a duplicate cancel each other out. In this example all
output keys come from the input. For a pipeline that can introduce keys,
also compare the key sets in both directions.
[Checking query stages](01-grain-joins-and-aggregation.md#checking-query-stages)

```sql
SELECT (SELECT COUNT(*) FROM pulse_readings) AS input_rows,
       COUNT(*) AS output_rows,
       COUNT(effective_from) AS matched_rows,
       COUNT(*) FILTER (WHERE effective_from IS NULL) AS unmatched_rows
FROM calibrated_readings;

SELECT reading_id, COUNT(*) AS copies
FROM calibrated_readings
GROUP BY reading_id
HAVING COUNT(*) > 1
ORDER BY reading_id;

SELECT reading_id, sensor_id, reading_day
FROM calibrated_readings
WHERE effective_from IS NULL
ORDER BY reading_id;
```

| input_rows | output_rows | matched_rows | unmatched_rows |
| ---: | ---: | ---: | ---: |
| 6 | 6 | 4 | 2 |

The duplicate check returns zero rows. The last query returns two unmatched readings.

| reading_id | sensor_id | reading_day |
| ---: | --- | --- |
| 101 | press-1 | 2026-01-01 |
| 106 | press-3 | 2026-01-08 |

Convert each reading with its selected factor before aggregating. Press-1
has matches under two versions, so the total pulse count alone loses the
information needed to convert it. Derive any report period from the
reading date since the report describes when the readings happened.
`SUM` skips null estimates and yields null if there are no estimates.
Count all readings alongside the number matched so that a partial sum has
visible coverage.
[PostgreSQL 16 aggregate functions](https://www.postgresql.org/docs/16/functions-aggregate.html#FUNCTIONS-AGGREGATE-TABLE)

```sql
SELECT sensor_id,
       COUNT(*) AS reading_count,
       COUNT(effective_from) AS matched_readings,
       SUM(estimated_liters) AS liters_from_matched_readings
FROM calibrated_readings
GROUP BY sensor_id
ORDER BY sensor_id;
```

| sensor_id | reading_count | matched_readings | liters_from_matched_readings |
| --- | ---: | ---: | ---: |
| press-1 | 4 | 3 | 25.00 |
| press-2 | 1 | 1 | 8.00 |
| press-3 | 1 | 0 | NULL |

### Self-check

Suppose reading 104 happened on January 7. Which calibration and estimate
would it get under the effective-from rule? Would the certificate lookup
still match it? Explain how each result follows from its time bounds.

<details>
<summary>Check your reasoning</summary>

The January 2 version is the latest eligible entry in the effective-from
log. Reading 104 would yield `40 * 0.50 = 20.00` liters. January 7 falls
after the first certificate expires and before the second starts, so the
certificate lookup would leave the reading unmatched.

</details>

When you finish, roll back the fixture or close the session.

```sql
ROLLBACK;
```

[Back to the lecture index](../Lectures.md)
