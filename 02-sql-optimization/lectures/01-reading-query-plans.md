# 01. Reading and measuring query plans

A laboratory dashboard counts high readings for three instruments. It shows
three numbers and takes longer as the instruments collect more readings. The
query result tells you what the application received. The execution plan
shows the work PostgreSQL did to produce those numbers.

By the end of this chapter, you should be able to trace work through a plan,
tell which operations repeat, and measure an improvement against a baseline
you can reproduce.

## Set up the example

Start PostgreSQL 16 using the [module setup](../README.md#setup). From the
module directory, open a session with
`docker compose exec postgres psql -U sandbox -d sandbox`. Run the examples
in that session so they share the temporary tables. The module seed data is
optional for these examples.

```sql
CREATE TEMP TABLE lab_instrument (
    instrument_id integer PRIMARY KEY
);

CREATE TEMP TABLE lab_reading (
    reading_id integer PRIMARY KEY,
    instrument_id integer NOT NULL,
    reading_value integer NOT NULL
);

INSERT INTO lab_instrument
SELECT instrument_id FROM generate_series(1, 20) AS g(instrument_id);

INSERT INTO lab_reading
SELECT n,
       (n - 1) % 20 + 1,
       ((n - 1) / 20) % 100 + (n - 1) % 20
FROM generate_series(1, 20000) AS g(n);

CREATE INDEX lab_reading_instrument_idx ON lab_reading (instrument_id);

ANALYZE lab_instrument;
ANALYZE lab_reading;
```

Each instrument has 1,000 readings. The query passes an instrument ID into
the lateral subquery, which returns a single count for that instrument.

```sql
SELECT i.instrument_id, r.high_readings
FROM lab_instrument AS i
CROSS JOIN LATERAL (
    SELECT count(*) AS high_readings
    FROM lab_reading AS lr
    WHERE lr.instrument_id = i.instrument_id
      AND lr.reading_value >= 95
) AS r
WHERE i.instrument_id BETWEEN 7 AND 9
ORDER BY i.instrument_id;
```

| instrument_id | high_readings |
| ---: | ---: |
| 7 | 110 |
| 8 | 120 |
| 9 | 130 |

## Read the plan tree

Plain `EXPLAIN` shows the plan and its estimates. `EXPLAIN (ANALYZE, BUFFERS)`
runs the statement and adds measurements from the actual execution. Use the
same input values you want to investigate. [PostgreSQL 16 `EXPLAIN`](https://www.postgresql.org/docs/16/sql-explain.html)

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT i.instrument_id, r.high_readings
FROM lab_instrument AS i
CROSS JOIN LATERAL (
    SELECT count(*) AS high_readings
    FROM lab_reading AS lr
    WHERE lr.instrument_id = i.instrument_id
      AND lr.reading_value >= 95
) AS r
WHERE i.instrument_id BETWEEN 7 AND 9
ORDER BY i.instrument_id;
```

This excerpt comes from PostgreSQL 16.10. Your machine may show different
timings, buffer counts, or plan choices.

```text
Sort  (cost=409.95..409.96 rows=3 width=12) (actual time=0.378..0.379 rows=3 loops=1)
  Sort Key: i.instrument_id
  Buffers: local hit=336
  ->  Nested Loop  (cost=136.19..409.93 rows=3 width=12) (actual time=0.135..0.376 rows=3 loops=1)
        Buffers: local hit=336
        ->  Seq Scan on lab_instrument i  (cost=0.00..1.30 rows=3 width=4) (actual time=0.003..0.004 rows=3 loops=1)
              Filter: ((instrument_id >= 7) AND (instrument_id <= 9))
              Rows Removed by Filter: 17
              Buffers: local hit=1
        ->  Aggregate  (cost=136.19..136.20 rows=1 width=8) (actual time=0.123..0.124 rows=1 loops=3)
              Buffers: local hit=335
              ->  Bitmap Heap Scan on lab_reading lr  (cost=11.82..135.82 rows=146 width=0) (actual time=0.028..0.118 rows=120 loops=3)
                    Recheck Cond: (instrument_id = i.instrument_id)
                    Filter: (reading_value >= 95)
                    Rows Removed by Filter: 880
                    Buffers: local hit=335
                    ->  Bitmap Index Scan on lab_reading_instrument_idx  (cost=0.00..11.79 rows=1000 width=0) (actual time=0.014..0.014 rows=1000 loops=3)
                          Index Cond: (instrument_id = i.instrument_id)
                          Buffers: local hit=8
Planning Time: 0.049 ms
Execution Time: 0.391 ms
```

The first line is the root. Indented lines that start with `->` are nodes
that feed a parent. Read from the root to find the operations that produce
the result, then trace the input of an expensive branch. Here the first
scan reads a 20-row table and emits the three requested instruments. The
nested loop runs the count for each of them. `Aggregate` returns one row per
invocation even when its input contains many rows. The root sorts the three
results for display. [PostgreSQL 16 plan trees](https://www.postgresql.org/docs/16/using-explain.html)

The values on a node's line answer different questions.

| Field | Meaning |
| --- | --- |
| `cost=a..b` | Estimated startup cost before the first row and total cost if the node runs to completion. These are planner cost units. A parent estimate includes its children's work. |
| `rows` and `width` under `cost` | Estimated rows emitted per invocation and estimated average row size in bytes. |
| `actual time=a..b` | Measured time in milliseconds to the first row and to completion, averaged across invocations. The time includes work in the node's children. |
| `rows` under `actual time` | Actual rows emitted per invocation, displayed as a rounded average. |
| `loops` | Number of invocations. A node marked `never executed` supplied no measurements for that run. |

An outer `LIMIT` can stop a child after it emits enough rows. Compare
estimates and actuals in the context of what was executed. A child's
estimate can describe a complete scan when execution stopped it partway.
[PostgreSQL 16 `EXPLAIN` examples](https://www.postgresql.org/docs/16/using-explain.html)

## Account for repeated work

The reading scan runs three times. It emits 110, 120, and 130 rows in those
invocations, which the plan displays as `rows=120 loops=3`. Multiplying gives
about 360 emitted rows across all invocations. The aggregate above it shows
`rows=1 loops=3`. The root emits those same three counts once.

The reading scan looks up 1,000 candidate readings per instrument. Its
value filter rejects 890, 880, and 870 rows, so the plan reports
`Rows Removed by Filter: 880` per invocation. The child that finds the
candidates can emit about 3,000 row locations over the full run even though
the root emits three rows. Compare estimate to actual per invocation before
using `loops` to account for total work. When a per-loop average has been
rounded, its product with `loops` is approximate.
[PostgreSQL 16 `EXPLAIN ANALYZE`](https://www.postgresql.org/docs/16/using-explain.html)

To estimate the elapsed time accumulated in a branch, multiply its
displayed completion time by `loops`. Here the reading scan accounts for
about `0.118 × 3 = 0.354 ms`. Work in parallel workers can overlap in wall
time. Timings on parent nodes already include their children. To locate a
cause, compare the time, row counts, and buffer
counters of a branch with its immediate inputs. In this run the sort's
timeline includes the rest of the tree and adds little elapsed time of its
own. A large estimate error is worth tracing to the first input where it
appears, since that estimate informs later choices.

## Interpret buffers and spills

`BUFFERS` counts block accesses. A hit means PostgreSQL found a block in
its buffer cache. A read means PostgreSQL had to bring the block into that
cache. The operating system may still have served the request from its own
cache. Ordinary tables and indexes use `shared` buffers. This example uses
`local` buffers because the tables and indexes are temporary. Reported
hits can include many visits to the same block. Parent counters include
their children and already cover all loops, so adding the counters down
the tree or multiplying them by `loops` overcounts the work. The `335`
hits on the reading scan include the index scan's `8` hits.
[PostgreSQL 16 buffer reporting](https://www.postgresql.org/docs/16/sql-explain.html)

`temp read` and `temp written` describe working files used by operations
such as sorting and hashing. To make a sort spill in a separate experiment,
lower `work_mem` for this transaction and inspect the plan.

```sql
BEGIN;
SET LOCAL work_mem = '64kB';

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT reading_id, reading_value
FROM lab_reading
ORDER BY reading_value, reading_id;

ROLLBACK;
```

```text
Sort  (cost=2290.77..2340.77 rows=20000 width=8) (actual rows=20000 loops=1)
  Sort Key: reading_value, reading_id
  Sort Method: external merge  Disk: 368kB
  Buffers: local hit=109, temp read=92 written=108
  I/O Timings: temp read=0.098 write=0.240
  ->  Seq Scan on lab_reading  (cost=0.00..309.00 rows=20000 width=8) (actual rows=20000 loops=1)
        Buffers: local hit=109
```

The sort processes 20,000 rows. The `external merge` line and `temp` block
counters show that it used working files. The scan accounts for all `109`
local hits. With `track_io_timing` enabled, as in the module environment,
the plan also reports time spent on I/O.
[PostgreSQL 16 sort instrumentation](https://www.postgresql.org/docs/16/using-explain.html)

## Capture a comparable baseline

Decide whether you are measuring server execution or the application's
wait for results. `EXPLAIN ANALYZE` adds instrumentation overhead and
discards the query's result rows. `TIMING OFF` keeps row counts and the
overall execution time while disabling the clock calls for individual
nodes. The module's [baseline tool](../README.md#shared-tooling) measures a
normal SQL execution from the client, including fetching the result and
excluding the later rollback. That timing and the plan answer different
questions. [PostgreSQL 16 `EXPLAIN` timing options](https://www.postgresql.org/docs/16/sql-explain.html)

1. Record the original SQL and parameters, data and schema state, PostgreSQL
   version, and relevant settings. Preserve the original measurements while
   you make changes.
2. Keep hardware, client, and load comparable. For a warmed comparison,
   use the same warmup and measured run counts on both sides. Report the
   cache regime and the individual runs along with the median.
3. Check that the query still returns the intended rows and values. Compare
   the plan structure and work counters to explain the timing difference.
   Repeat the trial if a noisy run would change your conclusion.

For example, baseline runs of 12, 19, 11, 13, and 12 ms have a median of
12 ms. Follow-up runs of 4, 6, 5, 5, and 5 ms have a median of 5 ms. The
speedup on this measure is `12 / 5 = 2.4×`. Use the plan to test an
explanation, such as fewer candidate rows examined or a sort that stayed in
memory. If only buffer hits and reads shifted, cache state may explain
part of the change.

## Measure writes without keeping the changes

`EXPLAIN ANALYZE` executes writes and functions that have side effects.
In a scratch session, wrap rollbackable data changes in a transaction.
This command increments a known value and then rolls the change back.

```sql
BEGIN;

EXPLAIN (ANALYZE, BUFFERS)
UPDATE lab_reading
SET reading_value = reading_value + 100
WHERE reading_id = 1;

SELECT reading_value FROM lab_reading WHERE reading_id = 1;

ROLLBACK;

SELECT reading_value FROM lab_reading WHERE reading_id = 1;
```

The first `SELECT` returns `100`. The second returns the original value of
`0`. The observed `Update` node emitted zero rows because the statement
had no `RETURNING` clause. Its child produced the row to change. Locks and
I/O can still affect other sessions while the statement runs. Sequence
advances survive a rollback, as can external actions performed by functions
or triggers. Use a disposable database when measuring statements with these
effects. [PostgreSQL 16 `EXPLAIN` side effects](https://www.postgresql.org/docs/16/sql-explain.html) · [PostgreSQL 16 sequences](https://www.postgresql.org/docs/16/functions-sequence.html)

## Self-check

Suppose a plan shows an inner scan with `rows=6 loops=40`, an estimated
`rows=300`, and `Buffers: shared hit=410`. Approximately how many rows did
the scan emit across the run? What is the estimate error per invocation?
What happens to the buffer count when you account for the 40 invocations?

<details>
<summary>Check your reasoning</summary>

The scan emitted about 240 rows. Its estimate was 50 times the actual rows
per invocation. The 410 hits already cover all 40 invocations.

</details>
