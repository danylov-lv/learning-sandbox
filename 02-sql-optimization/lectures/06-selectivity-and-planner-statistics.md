# 06. Selectivity and planner statistics

A monitoring station records captures from weather instruments and a
spectrometer. A daily report joins flagged captures to a lookup table. The
report becomes slow after a review flags thousands of existing records. Its
SQL, indexes, and total row count stay the same. The planner's picture of
how many rows pass the filter is now out of date.

Trace the first large mismatch between estimated and actual rows before
changing indexes or tuning a join. This chapter distinguishes a stale
distribution, a fresh distribution summarized too coarsely, and a
dependence between filters on different columns. Follow the plan-reading
method in [chapter 01](01-reading-query-plans.md#read-the-plan-tree) and the
join diagnosis in [chapter 03](03-join-plans-and-repeated-work.md#diagnose-the-join-inputs).

## Set up the station archive

Use one PostgreSQL 16 `psql` session as in [chapter 01](01-reading-query-plans.md#set-up-the-example).
Run the blocks in order. The tables are temporary. Their rows and indexes
are separate from the module's exercise data. A run on PostgreSQL 16.10
produced the results shown below. Statistics gathered from samples and the
resulting plan choices can vary.

```sql
SET default_statistics_target = 100;

CREATE TEMP TABLE station_capture (
    capture_id integer PRIMARY KEY,
    status text NOT NULL,
    delay_us integer NOT NULL,
    source text NOT NULL,
    encoding text NOT NULL
);

INSERT INTO station_capture
SELECT n,
       CASE WHEN n % 500 = 0 THEN 'flagged' ELSE 'accepted' END,
       CASE WHEN n <= 16000 THEN n ELSE (n - 16000) * 100000 END,
       CASE WHEN n % 5 = 0 THEN 'spectrometer' ELSE 'weather' END,
       CASE WHEN n % 5 = 0 THEN 'spectrum' ELSE 'summary' END
FROM generate_series(1, 20000) AS series(n);

CREATE TEMP TABLE station_profile (delay_us integer PRIMARY KEY, label text NOT NULL);

INSERT INTO station_profile
SELECT delay_us, CASE WHEN delay_us < 17000 THEN 'nominal' ELSE 'late' END
FROM station_capture;

CREATE INDEX station_capture_status_idx ON station_capture (status);
ANALYZE station_capture;
ANALYZE station_profile;
```

## Inspect single-column statistics

*Selectivity* is the fraction of candidate rows expected to satisfy a
condition. For a simple base-table filter, the planner combines a table row
estimate with the estimated selectivity. It can scale the table estimate
from `pg_class.reltuples` and `relpages` based on the current physical size.
It gets evidence about the fraction from column statistics such as these.
[PostgreSQL 16 planner statistics](https://www.postgresql.org/docs/16/planner-stats.html#PLANNER-STATS-SINGLE-COLUMN)

```sql
SELECT attname, n_distinct, most_common_vals, most_common_freqs,
       cardinality(histogram_bounds::text::integer[]) AS histogram_bounds_count
FROM pg_stats
WHERE schemaname = (SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema())
  AND tablename = 'station_capture'
  AND attname IN ('status', 'delay_us')
ORDER BY attname;
```

| Column | `n_distinct` | Most common values | Frequencies | Histogram bounds |
| --- | ---: | --- | --- | ---: |
| `delay_us` | -1 | — | — | 101 |
| `status` | 2 | `{accepted,flagged}` | `{0.998,0.002}` | — |

Read the value and its frequency at the same array position. `flagged`
occurs in about `0.002 × 20,000 = 40` rows. A positive `n_distinct` is an
estimated count. A negative value encodes the estimated number of distinct
values as a fraction of the total, so `-1` represents about one distinct
value per row. `null_frac` records the fraction of nulls separately. The
`delay_us` values are unique, and its histogram describes the distribution
using roughly equal-population bins. The planner can interpolate within a
bin for a range comparison. The values in a most-common-values list are
excluded from the histogram and contribute separately to selectivity.
[`pg_stats` fields](https://www.postgresql.org/docs/16/view-pg-stats.html) · [Row estimation examples](https://www.postgresql.org/docs/16/row-estimation-examples.html)

The `correlation` field in `pg_stats` describes how closely a column's
value order follows the physical row order. The planner can use it to
estimate the cost of heap visits from an index scan. Dependence between
two filter columns is a property of their joint values.
[`pg_stats` correlation](https://www.postgresql.org/docs/16/view-pg-stats.html)

## Refresh stale statistics

Measure the filter before and after the review. The same index is present
through both measurements.

```sql
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT delay_us FROM station_capture WHERE status = 'flagged';

UPDATE station_capture SET status = 'flagged'
WHERE capture_id <= 12000 AND status = 'accepted';

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT delay_us FROM station_capture WHERE status = 'flagged';

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT profile.label
FROM station_capture AS capture
JOIN station_profile AS profile USING (delay_us)
WHERE capture.status = 'flagged';
```

The initial filter estimated and returned 40 rows. After the update,
the filter still estimated roughly 60 rows and returned 12,016. The
planner could see that the heap had gained pages after the update and
scale its base row estimate, but it still used the old fraction of
flagged rows. The outer index scan of the join underestimated the number
of matches, and the nested loop ended up probing `station_profile`
12,016 times.

```sql
SELECT status, count(*) AS rows,
       round(count(*)::numeric / sum(count(*)) OVER (), 4) AS fraction
FROM station_capture
GROUP BY status
ORDER BY status;

ANALYZE station_capture;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT delay_us FROM station_capture WHERE status = 'flagged';

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT profile.label
FROM station_capture AS capture
JOIN station_profile AS profile USING (delay_us)
WHERE capture.status = 'flagged';
```

| Status | Actual rows | Fraction |
| --- | ---: | ---: |
| `accepted` | 7,984 | 0.3992 |
| `flagged` | 12,016 | 0.6008 |

After `ANALYZE`, the index scan estimated 12,016 rows. PostgreSQL kept the
index scan as the outer input and changed the join to a hash join. It read
the profile table once to build the hash table. Confirm both the estimate
and the downstream work. An equally useful diagnostic outcome is a better
estimate with the same plan. [PostgreSQL 16 `ANALYZE`](https://www.postgresql.org/docs/16/sql-analyze.html)

Autovacuum can run `ANALYZE` on regular tables when enough rows have
changed. The threshold includes a fixed term and a term proportional to
table size. A change in an important rare value's frequency may matter
before the whole table reaches that threshold. In a regular workload,
compare `last_analyze`, `last_autoanalyze`, and `n_mod_since_analyze` in
`pg_stat_user_tables` with the history of loads and updates. Check for
changes in the distribution directly when these indicators suggest a
refresh. Temporary tables rely on a manual `ANALYZE` in their own session.
[Automatic maintenance](https://www.postgresql.org/docs/16/routine-vacuuming.html#AUTOVACUUM) · [Table activity counters](https://www.postgresql.org/docs/16/monitoring-stats.html#MONITORING-PG-STAT-ALL-TABLES-VIEW)

## Choose a statistics target

Of the 20,000 delay values, 16,000 occupy a short interval. The remaining
4,000 are spaced widely apart. A small target gives the planner a coarse
histogram. A bin that spans both regions can yield a poor estimate near
their boundary. Compare two targets on the same data, collecting fresh
statistics after each change.

```sql
ALTER TABLE station_capture ALTER COLUMN delay_us SET STATISTICS 2;
ANALYZE station_capture (delay_us);

SELECT cardinality(histogram_bounds::text::integer[]) AS bounds
FROM pg_stats
WHERE schemaname = (SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema())
  AND tablename = 'station_capture'
  AND attname = 'delay_us';

EXPLAIN (ANALYZE, TIMING OFF)
SELECT delay_us FROM station_capture WHERE delay_us < 17000;

ALTER TABLE station_capture ALTER COLUMN delay_us SET STATISTICS 100;
ANALYZE station_capture (delay_us);

SELECT cardinality(histogram_bounds::text::integer[]) AS bounds
FROM pg_stats
WHERE schemaname = (SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema())
  AND tablename = 'station_capture'
  AND attname = 'delay_us';

EXPLAIN (ANALYZE, TIMING OFF)
SELECT delay_us FROM station_capture WHERE delay_us < 17000;
```

| Target | Bounds | Estimated rows in this run | Actual rows |
| ---: | ---: | ---: | ---: |
| 2 | 3 | About 10,000 | 16,000 |
| 100 | 101 | 15,999 | 16,000 |

The lower target permits two bins. Their three bounds leave most of the
dense region and the sparse tail inside a single bin. The higher target
gives much finer resolution around the cutoff in this data. It can also
permit more entries in a most-common-values list and increase the sample
size. A higher target costs more analysis time and catalog space. Start
with a fresh sample at the current target. Increase the target for a
relevant column if finer detail can explain a persistent error across
representative values. [Statistics targets and sampling](https://www.postgresql.org/docs/16/sql-analyze.html)

## Measure dependence between filters

In this archive, every spectrometer capture uses the spectrum encoding.
Each condition on its own matches 20% of rows. Under the assumption that
the conditions are independent, the planner estimates
`0.2 × 0.2 × 20,000 = 800` rows. The overlap is all 4,000 spectrometer
rows. Refreshing ordinary column statistics still gives two marginal
frequencies of 20% each.

```sql
EXPLAIN (ANALYZE, TIMING OFF)
SELECT delay_us FROM station_capture
WHERE source = 'spectrometer' AND encoding = 'spectrum';

CREATE STATISTICS pg_temp.capture_source_encoding (mcv)
ON source, encoding FROM station_capture;
ANALYZE station_capture;

SELECT most_common_vals, most_common_freqs, most_common_base_freqs
FROM pg_stats_ext
WHERE statistics_name = 'capture_source_encoding'
  AND schemaname = (SELECT nspname FROM pg_namespace WHERE oid = pg_my_temp_schema());

EXPLAIN (ANALYZE, TIMING OFF)
SELECT delay_us FROM station_capture
WHERE source = 'spectrometer' AND encoding = 'spectrum';
```

The extended list records the two pairs below. The base frequency shows
the estimate under independence. The scan still returns 4,000 rows and
its estimate improves from 800 to 4,000.

| `source`, `encoding` | Observed frequency | Base frequency |
| --- | ---: | ---: |
| `weather`, `summary` | 0.80 | 0.64 |
| `spectrometer`, `spectrum` | 0.20 | 0.04 |

Choose a statistics kind that corresponds to the query being estimated.
`mcv` records common combinations and their frequencies. `dependencies`
describes how strongly one column predicts another and can help with
compatible equality-to-constant and constant `IN` filters. It lacks the
specific value pairs needed to establish that two values are incompatible.
`ndistinct` estimates how many distinct combinations exist, which helps
estimate the size of multi-column `GROUP BY` results. `ANALYZE` collects
these statistics after you create the object. [`pg_stats_ext`](https://www.postgresql.org/docs/16/view-pg-stats-ext.html) · [Extended statistics](https://www.postgresql.org/docs/16/planner-stats.html#PLANNER-STATS-EXTENDED)

In PostgreSQL 16, extended statistics can estimate filters within one
input of a join. The selectivity of the join condition itself uses other
statistics. A better estimate for the filtered input can change the join
plan, as the corrected base filter did earlier. Inspect the inputs before
attributing a row estimate error to the join condition.
[PostgreSQL 16 `CREATE STATISTICS` notes](https://www.postgresql.org/docs/16/sql-createstatistics.html)

## Diagnose estimate errors

1. Find the lowest relevant node where estimated and actual rows diverge.
   Compare estimates and actuals per invocation and check whether a parent
   stopped the node early. Use `loops` to see what the mismatch costs over
   the whole execution.
2. For a single-column filter, inspect `pg_stats` and the table's recent
   changes. Refresh stale statistics first. If fresh statistics still
   smooth over a significant spike or cutoff, try a targeted increase.
3. If each filter is estimated well on its own and the combination is
   estimated poorly, check the joint distribution. Choose a statistic for
   the relevant combination or investigate the join directly when the
   mismatch first appears there.
4. Compare the plans on the same query and data. Check that the estimate
   improved, then use the observed scans, loop counts, and repeated timings
   to decide whether it mattered to the workload.

## Self-check

After a recent `ANALYZE`, the planner accurately estimates that 5% of rows
match a device type and that 5% match a decoding format. Every row of that
device type has that format, and each format match belongs to that device
type. What would the independence estimate be for 100,000 rows? Which
additional statistics would address the mismatch?

<details>
<summary>Check your reasoning</summary>

Independence predicts `0.05 × 0.05 × 100,000 = 250` rows. Full overlap
gives 5,000 rows. An `mcv` statistic on the two columns can record the
common pair, and a dependency statistic can account for the compatible
equality filters. Increasing the target on either column alone still
leaves two separate frequencies.

</details>
