# 09. Report measures and reconciliation

A report makes three choices about each measure. It defines what contributes
one observation, which rows make up each group, and which values feed later
calculations. Use those choices to predict a few results before running the
query, then check that the stages reconcile.

Start with [row grain and join cardinality](01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality)
and [time buckets and partial periods](03-dates-and-time-buckets.md#time-buckets-and-partial-periods).
For comparisons, review [previous and next observations](04-windows-and-row-selection.md#previous-and-next-observations)
and [missing rows, zero counts, and undefined ratios](07-coverage-and-missing-observations.md#missing-rows-zero-counts-and-undefined-ratios).

A public print lab tracks how many minutes of staff intervention each completed
job required. A job completed without help has a recorded zero. A null duration
means the job was logged but its intervention time is unknown. The lab wants
one row per calendar day from July 7 through July 12 for regular jobs. The
daily change compares each day with the preceding calendar day. Dates are
already recorded in the lab's local calendar.

Run the blocks in order in one PostgreSQL 16 session. The temporary objects
use only the data below. A rollback at the end removes them.

```sql
BEGIN;

CREATE TEMP TABLE print_jobs (
    job_id integer PRIMARY KEY,
    printer text NOT NULL,
    completed_on date NOT NULL,
    intervention_minutes numeric CHECK (intervention_minutes >= 0),
    is_training boolean NOT NULL DEFAULT false
);

INSERT INTO print_jobs VALUES
    (1, 'A', DATE '2025-07-07', 2, false),
    (2, 'A', DATE '2025-07-07', 4, false),
    (3, 'A', DATE '2025-07-07', 8, false),
    (4, 'B', DATE '2025-07-07', 20, false),
    (5, 'B', DATE '2025-07-07', NULL, false),
    (6, 'A', DATE '2025-07-09', 0, false),
    (7, 'B', DATE '2025-07-10', 1.024, false),
    (8, 'A', DATE '2025-07-11', 1.026, false),
    (9, 'B', DATE '2025-07-12', NULL, false),
    (10, 'B', DATE '2025-07-10', 60, true),
    (11, 'A', DATE '2025-07-13', 6, false);

CREATE TEMP VIEW report_jobs AS
SELECT job_id, printer, completed_on, intervention_minutes
FROM print_jobs
WHERE completed_on >= DATE '2025-07-07'
  AND completed_on < DATE '2025-07-13'
  AND NOT is_training;
```

## Measurement grain and percentiles

How much intervention did a typical job need on July 7? At job grain each
measured job contributes one value. Printer A contributes three observations
and printer B contributes one. The unmeasured job contributes to the job
count. The percentiles use the four known durations.

```sql
SELECT COUNT(*) AS jobs,
       COUNT(intervention_minutes) AS measured_jobs,
       percentile_cont(0.5) WITHIN GROUP (
           ORDER BY intervention_minutes
       ) AS continuous_median,
       percentile_disc(0.5) WITHIN GROUP (
           ORDER BY intervention_minutes
       ) AS discrete_median
FROM report_jobs
WHERE completed_on = DATE '2025-07-07';
```

| jobs | measured_jobs | continuous_median | discrete_median |
| ---: | ---: | ---: | ---: |
| 5 | 4 | 6 | 4 |

The sorted values are 2, 4, 8, and 20. At the halfway point,
`percentile_cont(0.5)` interpolates between the two middle values and
returns 6 minutes. `percentile_disc(0.5)` returns 4 minutes, the first value
at which at least half of the observations have been counted in ascending
order. Use a continuous percentile when an interpolated value makes sense
for the measure. Use a discrete percentile when the result needs to be
one of the observed values. Both functions ignore null inputs and return
`NULL` when there are no non-null inputs.
[PostgreSQL 16 ordered-set aggregate functions](https://www.postgresql.org/docs/16/functions-aggregate.html#FUNCTIONS-ORDEREDSET-TABLE)

What is the median of the printers' typical job durations on that day?
Compute a median per printer and give each printer with measurements
one value. This answers a different question about the same data.

```sql
WITH printer_medians AS (
    SELECT printer,
           percentile_cont(0.5) WITHIN GROUP (
               ORDER BY intervention_minutes
           ) AS printer_median
    FROM report_jobs
    WHERE completed_on = DATE '2025-07-07'
    GROUP BY printer
)
SELECT COUNT(printer_median) AS measured_printers,
       percentile_cont(0.5) WITHIN GROUP (
           ORDER BY printer_median
       ) AS median_of_printer_medians
FROM printer_medians;
```

| measured_printers | median_of_printer_medians |
| ---: | ---: |
| 2 | 12 |

Printer A's median is 4 and printer B's is 20. The resulting 12
minutes weights the two printers equally. Recovering the pooled median
generally needs more information about each group's distribution than
its median and size. A join that repeats some jobs also changes
their weight in a percentile, even when the set of distinct job IDs
stays the same.

## Period comparisons and rounding

The lab's report uses job-grain measurements. First reduce those jobs to one
row per day with logged activity. For numeric durations,
`percentile_cont` uses the `double precision` overload. Cast its result to
`numeric` for subsequent decimal arithmetic and two-argument `round`.
Any error from floating-point interpolation carries into the decimal
calculation. If the contract requires an exact decimal median, select the
middle one or two observations by sorted row position and take their
average in `numeric`.
[PostgreSQL 16 ordered-set aggregate functions](https://www.postgresql.org/docs/16/functions-aggregate.html#FUNCTIONS-ORDEREDSET-TABLE)
[PostgreSQL 16 numeric types](https://www.postgresql.org/docs/16/datatype-numeric.html)

```sql
CREATE TEMP VIEW daily_measures AS
SELECT completed_on AS day,
       COUNT(*) AS jobs,
       COUNT(intervention_minutes) AS measured_jobs,
       percentile_cont(0.5) WITHIN GROUP (
           ORDER BY intervention_minutes
       )::numeric AS median_minutes
FROM report_jobs
GROUP BY completed_on;

SELECT day, median_minutes,
       LAG(day) OVER (ORDER BY day) AS previous_logged_day,
       LAG(median_minutes) OVER (ORDER BY day) AS previous_logged_median
FROM daily_measures
ORDER BY day;
```

| day | median_minutes | previous_logged_day | previous_logged_median |
| --- | ---: | --- | ---: |
| 2025-07-07 | 6 | NULL | NULL |
| 2025-07-09 | 0 | 2025-07-07 | 6 |
| 2025-07-10 | 1.024 | 2025-07-09 | 0 |
| 2025-07-11 | 1.026 | 2025-07-10 | 1.024 |
| 2025-07-12 | NULL | 2025-07-11 | 1.026 |

`LAG` reads the previous row in its order. On July 9 that row is July 7,
so this window answers a question about the previous day with logged jobs.
A row with a null median still counts as a row for `LAG`. For a calendar-day
comparison, match the exact preceding date by key. A dense calendar with
one row per day also makes the preceding row the preceding calendar day.
The same distinction applies to monthly reports, where a prior month key
can be derived from a month-start date and an interval of one month.
[PostgreSQL 16 window functions](https://www.postgresql.org/docs/16/functions-window.html#FUNCTIONS-WINDOW-TABLE)
[PostgreSQL 16 date and time operators](https://www.postgresql.org/docs/16/functions-datetime.html#FUNCTIONS-DATETIME-OPERATORS-TABLE)

The report's calendar preserves July 8 even though no jobs were logged.
The percentage uses the difference divided by the prior day's median,
multiplied by 100. `NULLIF` turns a zero baseline into a null denominator.
A missing baseline or a missing current median also gives a null change.
[PostgreSQL 16 `NULLIF`](https://www.postgresql.org/docs/16/functions-conditional.html#FUNCTIONS-NULLIF)

```sql
CREATE TEMP VIEW report_days AS
SELECT DATE '2025-07-07' + day_offset AS day
FROM generate_series(0, 5) AS offsets(day_offset);

CREATE TEMP VIEW daily_report AS
SELECT d.day,
       COALESCE(m.jobs, 0) AS jobs,
       COALESCE(m.measured_jobs, 0) AS measured_jobs,
       ROUND(m.median_minutes, 2) AS display_median_minutes,
       ROUND(
           100 * (m.median_minutes - p.median_minutes)
               / NULLIF(p.median_minutes, 0),
           2
       ) AS day_change_pct
FROM report_days AS d
LEFT JOIN daily_measures AS m ON m.day = d.day
LEFT JOIN daily_measures AS p ON p.day = d.day - 1;

SELECT *
FROM daily_report
ORDER BY day;
```

| day | jobs | measured_jobs | display_median_minutes | day_change_pct |
| --- | ---: | ---: | ---: | ---: |
| 2025-07-07 | 5 | 4 | 6.00 | NULL |
| 2025-07-08 | 0 | 0 | NULL | NULL |
| 2025-07-09 | 1 | 1 | 0.00 | NULL |
| 2025-07-10 | 1 | 1 | 1.02 | NULL |
| 2025-07-11 | 1 | 1 | 1.03 | 0.20 |
| 2025-07-12 | 1 | 0 | NULL | NULL |

July 9 has a measured zero and a missing July 8 baseline. July 10 has
a zero baseline. July 12 has a known baseline and no current
measurement. In the lab's report, the range starts with no prior day
available. When a report needs a comparison for its first displayed
period, include the preceding period in the measurement stage and
restrict displayed dates after the comparison.

The lab compares medians at working precision, then rounds the result
for display. On July 11, the percentage from 1.024 to 1.026 is about
0.1953%, which displays as 0.20%. Comparing the two displayed medians
1.02 and 1.03 would give 0.98%. A report can instead define its change
on published, rounded measures. Make the precision of the comparison
inputs part of the measure's definition, including the precision at
which zero is tested.
[PostgreSQL 16 mathematical operators and functions](https://www.postgresql.org/docs/16/functions-math.html)

## Report checks by stage

At the observation stage, the expected key is `job_id`. Out of the eleven
source jobs, the report includes nine. The training job and the job on
the exclusive end date fall outside its population. Seven eligible jobs
have measured durations. Check the counts and inspect the expected IDs.

```sql
SELECT COUNT(*) AS job_rows,
       COUNT(DISTINCT job_id) AS distinct_job_ids,
       COUNT(intervention_minutes) AS measured_rows,
       ARRAY_AGG(job_id ORDER BY job_id) AS job_ids
FROM report_jobs;
```

| job_rows | distinct_job_ids | measured_rows | job_ids |
| ---: | ---: | ---: | --- |
| 9 | 9 | 7 | `{1,2,3,4,5,6,7,8,9}` |

After any enrichment join, check the keys before aggregation. Counting rows
and distinct IDs can catch repeated keys. The list works for this small
fixture. For larger inputs, compare eligible input keys with stage output
keys in both directions to catch missing and unexpected jobs, even when the
counts match. If enrichment can leave an attribute unresolved, count those
rows separately. For join checks, see
[checking query stages](01-grain-joins-and-aggregation.md#checking-query-stages)
and [checking event grain](05-as-of-joins.md#checking-event-grain-and-converting-before-aggregation).

At the aggregate stage, the five logged days contain all nine eligible jobs
and all seven measurements. The final calendar adds one row for July 8 and
preserves both summed counts.

```sql
SELECT 'daily_measures' AS stage, COUNT(*) AS rows,
       COUNT(DISTINCT day) AS distinct_days,
       SUM(jobs) AS jobs, SUM(measured_jobs) AS measured_jobs
FROM daily_measures
UNION ALL
SELECT 'daily_report', COUNT(*), COUNT(DISTINCT day),
       SUM(jobs), SUM(measured_jobs)
FROM daily_report
ORDER BY stage;
```

| stage | rows | distinct_days | jobs | measured_jobs |
| --- | ---: | ---: | ---: | ---: |
| daily_measures | 5 | 5 | 9 | 7 |
| daily_report | 6 | 6 | 9 | 7 |

Check the date population and counts by day as well. Matching totals
can hide a job assigned to the wrong date. Compute the expected counts
directly from the fixture, at the final report grain.

```sql
WITH expected_counts AS (
    SELECT d.day, COUNT(j.job_id) AS jobs,
           COUNT(j.intervention_minutes) AS measured_jobs
    FROM report_days AS d
    LEFT JOIN print_jobs AS j
        ON j.completed_on = d.day AND NOT j.is_training
    GROUP BY d.day
)
SELECT day, e.jobs AS expected_jobs, r.jobs AS reported_jobs,
       e.measured_jobs AS expected_measured,
       r.measured_jobs AS reported_measured
FROM expected_counts AS e
FULL OUTER JOIN daily_report AS r USING (day)
WHERE e.day IS NULL OR r.day IS NULL
   OR e.jobs IS DISTINCT FROM r.jobs
   OR e.measured_jobs IS DISTINCT FROM r.measured_jobs
ORDER BY day;
```

This check returns zero rows. The full join exposes a day that appears on
either side alone, and `IS DISTINCT FROM` compares counts even if one side
contains a null. Keep the earlier uniqueness check because duplicate
report rows with matching counts can pass this comparison.
For non-additive measures, check representative groups against their
observations. In this fixture, the July 7 median should be 6.00, the
July 8 median should be `NULL`, and the July 9 median should be 0.00.
Check comparisons at both a gap and a measured zero, then verify one
defined change by hand. The checks test the measure's population and
meaning as well as the output shape.
[PostgreSQL 16 joined tables](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-JOIN)
[PostgreSQL 16 comparison predicates](https://www.postgresql.org/docs/16/functions-comparison.html)

### Self-check

1. Add a regular July 7 job at printer A with a recorded duration of
   2 minutes. What are the new continuous job median and median of printer
   medians?
2. Add a regular July 8 job with a duration of 0.004 minutes. What appears
   as the July 8 display median and the July 9 change?

<details>
<summary>Check your reasoning</summary>

1. The five measured jobs sort to 2, 2, 4, 8, 20, so their median is
   4. Printer A's median becomes 3 and printer B's stays 20. The median
   of those two values is 11.5.
2. July 8 displays 0.00 minutes. At working precision July 9 compares
   0 against a positive baseline of 0.004, so the change is -100.00%.

</details>

When you finish, roll back the fixture or close the session.

```sql
ROLLBACK;
```

[Back to the lecture index](../Lectures.md)
