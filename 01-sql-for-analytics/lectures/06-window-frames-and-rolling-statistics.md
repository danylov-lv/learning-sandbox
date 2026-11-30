# 06. Window frames and rolling statistics

A river monitoring team collects turbidity samples at several stations.
Two probes at the same station can report at the same time. Sometimes
a collection is logged but yields no usable measurement. The readings
are in nephelometric turbidity units (NTU). The team wants to see how
the readings vary over the two hours ending at each sample and to
summarize recent conditions at each station.

By the end of this chapter, you should be able to identify which rows
contribute to a rolling statistic, explain when that statistic is
undefined, and state what gets equal weight in a summary of the results.
Review [Partitions and window order](04-windows-and-row-selection.md#partitions-and-window-order)
and [Date and timestamp semantics](03-dates-and-time-buckets.md#date-and-timestamp-semantics).

## Frame modes, peers, and boundaries

Start PostgreSQL using the [module setup](../README.md#setup). From the module
directory, open one session with `docker compose exec postgres psql -U sandbox -d sandbox`.
Run the blocks in order in that session. The temporary fixture works without
the module seed data. The timestamps in this fixture all use the same clock.

```sql
BEGIN;

CREATE TEMP TABLE river_samples (
    sample_id integer PRIMARY KEY,
    station text NOT NULL,
    sampled_at timestamp NOT NULL,
    turbidity_ntu numeric
);

INSERT INTO river_samples VALUES
    (101, 'Alder', '2026-05-12 07:59', 8),
    (102, 'Alder', '2026-05-12 08:00', 10),
    (103, 'Alder', '2026-05-12 08:45', 12),
    (104, 'Alder', '2026-05-12 10:00', 14),
    (105, 'Alder', '2026-05-12 10:00', 16),
    (106, 'Alder', '2026-05-12 10:01', NULL),
    (107, 'Alder', '2026-05-12 14:30', NULL),
    (201, 'Birch', '2026-05-12 08:00', 20),
    (202, 'Birch', '2026-05-12 10:00', 24);
```

The input grain is one row per sample, identified by `sample_id`.
`PARTITION BY station` sets the pool of eligible rows for each sample.
A **frame** selects rows within that partition for the current calculation.
The frame can change as the window advances from one sample to the next.
An aggregate such as `COUNT(*) OVER (...)` counts the rows in the frame.
`LAG` and `LEAD` find neighbors using the partition's order.

With no window `ORDER BY`, the default frame covers the partition.
With a window `ORDER BY`, the default is
`RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`. It starts at the
first row of the partition and ends at the last peer of the current row.
Peers have equal values across the window's sort expressions. Ordering
by `sampled_at` alone makes samples 104 and 105 peers. An explicit `ROWS`
frame with a unique sort order advances the running count one sample
at a time. Here `sample_id` defines a repeatable order inside a timestamp.
[PostgreSQL 16 window function calls](https://www.postgresql.org/docs/16/sql-expressions.html#SYNTAX-WINDOW-FUNCTIONS)
[PostgreSQL 16 window functions](https://www.postgresql.org/docs/16/functions-window.html)

```sql
SELECT station, sample_id,
       COUNT(*) OVER (PARTITION BY station) AS partition_rows,
       COUNT(*) OVER (
           PARTITION BY station ORDER BY sampled_at
       ) AS through_timestamp,
       COUNT(*) OVER (
           PARTITION BY station ORDER BY sampled_at, sample_id
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
       ) AS through_sample
FROM river_samples
ORDER BY station, sampled_at, sample_id;
```

| station | sample_id | partition_rows | through_timestamp | through_sample |
| --- | ---: | ---: | ---: | ---: |
| Alder | 101 | 7 | 1 | 1 |
| Alder | 102 | 7 | 2 | 2 |
| Alder | 103 | 7 | 3 | 3 |
| Alder | 104 | 7 | 5 | 4 |
| Alder | 105 | 7 | 5 | 5 |
| Alder | 106 | 7 | 6 | 6 |
| Alder | 107 | 7 | 7 | 7 |
| Birch | 201 | 2 | 1 | 1 |
| Birch | 202 | 2 | 2 | 2 |

For a cumulative calculation that must advance at each row, specify
`ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW` and define a complete
window order. For a cumulative calculation through each timestamp, the
ordered default gives all peers the same count.

With explicit frame bounds, choose a mode based on what the offset measures.

| Mode | Meaning of an offset | Meaning of `CURRENT ROW` at the end |
| --- | --- | --- |
| `ROWS` | Number of rows in the window order | The current row |
| `GROUPS` | Number of peer groups in the window order | The last peer of the current row |
| `RANGE` | Distance along the window's sort value | The last peer of the current row |

A frame can begin at `UNBOUNDED PRECEDING` or end at `UNBOUNDED FOLLOWING`
to reach the corresponding end of the partition. An offset bound uses
`PRECEDING` or `FOLLOWING` relative to the window's sort direction.
`ROWS` and `GROUPS` offsets use nonnegative integers. `GROUPS` needs a
window `ORDER BY`. `RANGE` with an offset needs exactly one window sort
expression. The expression's type determines the offset type. A
timestamp takes an `interval`, and a numeric sort expression generally
takes an offset of the same type. An outer `ORDER BY` can still use
multiple expressions to display ties consistently.
[PostgreSQL 16 window frame syntax](https://www.postgresql.org/docs/16/sql-expressions.html#SYNTAX-WINDOW-FUNCTIONS)

Compare three trailing frames on the same observations.

```sql
SELECT station, sample_id,
       COUNT(*) OVER (
           PARTITION BY station ORDER BY sampled_at, sample_id
           ROWS BETWEEN 1 PRECEDING AND CURRENT ROW
       ) AS two_samples,
       COUNT(*) OVER (
           PARTITION BY station ORDER BY sampled_at
           GROUPS BETWEEN 1 PRECEDING AND CURRENT ROW
       ) AS two_sample_times,
       COUNT(*) OVER (
           PARTITION BY station ORDER BY sampled_at
           RANGE BETWEEN INTERVAL '2 hours' PRECEDING AND CURRENT ROW
       ) AS samples_in_two_hours
FROM river_samples
ORDER BY station, sampled_at, sample_id;
```

| station | sample_id | two_samples | two_sample_times | samples_in_two_hours |
| --- | ---: | ---: | ---: | ---: |
| Alder | 101 | 1 | 1 | 1 |
| Alder | 102 | 2 | 2 | 2 |
| Alder | 103 | 2 | 2 | 3 |
| Alder | 104 | 2 | 3 | 4 |
| Alder | 105 | 2 | 3 | 4 |
| Alder | 106 | 2 | 3 | 4 |
| Alder | 107 | 2 | 2 | 1 |
| Birch | 201 | 1 | 1 | 1 |
| Birch | 202 | 2 | 2 | 2 |

For Alder sample 104, `ROWS` includes 103 and 104. `GROUPS` includes
103, 104, and 105 from the two most recent distinct sample times. Each
member of a peer group still contributes a row. The ascending `RANGE`
frame includes 102 through 105. Its endpoints are 08:00 and 10:00,
both inclusive. Sample 102 is exactly on the lower bound. Sample 101
is one minute too early, sample 106 is one minute in the future, and
the Birch samples belong to a different partition. Sample 105 shares
the upper endpoint and contributes even when the current row is 104.

At sample 107 the previous Alder sample is more than four hours old.
The two-sample frame still includes it, while the two-hour frame has
only the current row. A row offset gives a fixed number of positions in
the observed sequence, within the limits of the available history.
A time offset gives a fixed interval whose row count depends on how
densely samples arrived.

## Rolling statistics

The team can take a mean or standard deviation over the same frame.
`COUNT(*)` counts every sample row. `COUNT(turbidity_ntu)` counts only
usable values, which are the inputs to `AVG`, `STDDEV_SAMP`, and
`STDDEV_POP`. Choose the standard deviation that fits the question.
`STDDEV_POP` describes variation in the observed values treated as the
whole population. Its variance divides the sum of squared deviations
from their mean by the number of usable values, `n`. `STDDEV_SAMP`
takes the square root of the sample variance, which uses `n - 1`. It
fits a measurement treated as a sample of a larger process.
[PostgreSQL 16 general-purpose aggregates](https://www.postgresql.org/docs/16/functions-aggregate.html#FUNCTIONS-AGGREGATE-TABLE)
[PostgreSQL 16 statistical aggregates](https://www.postgresql.org/docs/16/functions-aggregate.html#FUNCTIONS-AGGREGATE-STATISTICS-TABLE)

With a single usable value the population standard deviation is zero
and the sample standard deviation is undefined (`NULL`). With no
usable values both deviations and the mean are `NULL`. A frame can
contain several sample rows and still have too few usable readings
for a sample standard deviation. A null at the current row can also
coexist with a defined statistic from earlier readings.

Use a named window so each statistic uses the same frame. The temporary
view keeps the sample key and the unrounded rolling values for the
next query.

```sql
CREATE TEMP VIEW rolling_turbidity AS
SELECT station, sample_id, sampled_at, turbidity_ntu,
       COUNT(*) OVER recent AS sample_rows,
       COUNT(turbidity_ntu) OVER recent AS usable_readings,
       AVG(turbidity_ntu) OVER recent AS rolling_mean,
       STDDEV_SAMP(turbidity_ntu) OVER recent AS sample_sd,
       STDDEV_POP(turbidity_ntu) OVER recent AS population_sd
FROM river_samples
WINDOW recent AS (
    PARTITION BY station ORDER BY sampled_at
    RANGE BETWEEN INTERVAL '2 hours' PRECEDING AND CURRENT ROW
);

SELECT station, sample_id, sample_rows, usable_readings,
       ROUND(rolling_mean, 2) AS mean_ntu,
       ROUND(sample_sd, 2) AS sample_sd_ntu,
       ROUND(population_sd, 2) AS population_sd_ntu
FROM rolling_turbidity
ORDER BY station, sampled_at, sample_id;
```

| station | sample_id | sample_rows | usable_readings | mean_ntu | sample_sd_ntu | population_sd_ntu |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Alder | 101 | 1 | 1 | 8.00 | NULL | 0.00 |
| Alder | 102 | 2 | 2 | 9.00 | 1.41 | 1.00 |
| Alder | 103 | 3 | 3 | 10.00 | 2.00 | 1.63 |
| Alder | 104 | 4 | 4 | 13.00 | 2.58 | 2.24 |
| Alder | 105 | 4 | 4 | 13.00 | 2.58 | 2.24 |
| Alder | 106 | 4 | 3 | 14.00 | 2.00 | 1.63 |
| Alder | 107 | 1 | 0 | NULL | NULL | NULL |
| Birch | 201 | 1 | 1 | 20.00 | NULL | 0.00 |
| Birch | 202 | 2 | 2 | 22.00 | 2.83 | 2.00 |

For sample 106 the frame has four rows but only the values 12, 14, and 16
enter the statistics. Their mean is 14 and their sum of squared
deviations from that mean is 8. The sample standard deviation is
the square root of `8 / 2`, or 2.

**Self-check.** If the report displays Alder samples starting at 10:00,
how many usable readings should sample 104's frame contain? Filtering the
output of `rolling_turbidity` keeps all four readings. Putting the same
time filter in the `WHERE` clause of the query that defines the window
would leave only the two readings at 10:00 in that frame. That query
would remove earlier samples before the window ran.
[PostgreSQL 16 window function tutorial](https://www.postgresql.org/docs/16/tutorial-window.html)

## Aggregating window results

The window stage still returns one row per sample. To summarize its
results, use a second query level. Here the temporary view supplies
that level. A CTE or a subquery can hold the same first-stage calculation.
Within one query level, the ordinary aggregates run before the window
calculations, so the outer query is where `AVG` can consume the rolling
values.
[PostgreSQL 16 window function tutorial](https://www.postgresql.org/docs/16/tutorial-window.html)

```sql
SELECT station,
       COUNT(*) AS logged_samples,
       COUNT(rolling_mean) AS defined_rolling_means,
       ROUND(AVG(rolling_mean), 2) AS mean_of_rolling_means_ntu,
       ROUND(AVG(turbidity_ntu), 2) AS mean_reading_ntu
FROM rolling_turbidity
GROUP BY station
ORDER BY station;
```

| station | logged_samples | defined_rolling_means | mean_of_rolling_means_ntu | mean_reading_ntu |
| --- | ---: | ---: | ---: | ---: |
| Alder | 7 | 6 | 11.17 | 12.00 |
| Birch | 2 | 2 | 21.00 | 22.00 |

The output grain is now one row per station. Alder has seven logged
samples and six defined rolling means. `AVG(rolling_mean)` gives each
defined per-sample result equal weight and uses six as its denominator.
The two results at 10:00 each contribute. In addition, a raw reading
can enter several overlapping frames. Alder's 08:00 reading contributes
to the means for 08:00, 08:45, and both 10:00 samples.
`AVG(turbidity_ntu)` gives each usable raw reading equal weight once.
A report that gives each distinct sample time one vote needs one
rolling result per station and timestamp before taking its outer
average. That change addresses the weighting of the reported results.
If the inputs within each frame also need one value per timestamp,
define and apply that input grain before computing the window.

```sql
ROLLBACK;
```

[Back to the lecture index](../Lectures.md)
