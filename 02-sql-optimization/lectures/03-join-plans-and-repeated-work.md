# 03. Join plans and repeated work

A sound archive copies recordings to several storage sites. Its dashboard
shows the duration of a few recent transfers, while a capacity report adds up
the duration of every copy. Both queries join transfers to recordings on the
same key. How many rows they need determines which work is worth doing up
front and which work is cheaper to repeat.

Review [repeated work in a plan](01-reading-query-plans.md#account-for-repeated-work)
and [ordered index scans](02-table-scans-and-btree.md#index-order-and-limit)
before reading the examples.

## Set up the archive

Start PostgreSQL 16 with the [module setup](../README.md#setup). From the
module directory, connect with `docker compose exec postgres psql -U sandbox
-d sandbox`. Run all examples in the same session. The temporary tables
contain 20,000 clips and 120,000 transfers, with six copies of each clip.

```sql
SET work_mem = '32MB';

CREATE TEMP TABLE sound_clip (
    clip_id integer PRIMARY KEY,
    duration_seconds integer NOT NULL
);

CREATE TEMP TABLE archive_transfer (
    transfer_id integer PRIMARY KEY,
    clip_id integer NOT NULL REFERENCES sound_clip (clip_id)
);

INSERT INTO sound_clip
SELECT n, 30 + n % 100
FROM generate_series(1, 20000) AS g(n);

INSERT INTO archive_transfer
SELECT n, (n - 1) % 20000 + 1
FROM generate_series(1, 120000) AS g(n);

CREATE INDEX archive_transfer_clip_idx ON archive_transfer (clip_id);

ANALYZE sound_clip;
ANALYZE archive_transfer;
```

Each qualifying transfer contributes one row to the join because it points to
a single clip. A join between two inputs with repeated keys can contribute
several rows per key. Establish the expected grain before looking at plan
costs. [Row grain and join cardinality](../../01-sql-for-analytics/lectures/01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality)

## Nested loops and parameterized lookups

Fetch four transfers and look up their clip durations. The four rows returned
have durations of 31, 32, 33, and 34 seconds in transfer ID order.

```sql
SELECT t.transfer_id, c.duration_seconds
FROM archive_transfer AS t
JOIN sound_clip AS c ON c.clip_id = t.clip_id
WHERE t.transfer_id <= 4
ORDER BY t.transfer_id;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT t.transfer_id, c.duration_seconds
FROM archive_transfer AS t
JOIN sound_clip AS c ON c.clip_id = t.clip_id
WHERE t.transfer_id <= 4;
```

Here and below, plan excerpts come from PostgreSQL 16.10. Row counts follow
from the fixture. Plan shapes and buffer counts can vary with settings and
cache state.

```text
Nested Loop  (cost=0.58..41.58 rows=4 width=8) (actual rows=4 loops=1)
  ->  Index Scan using archive_transfer_pkey on archive_transfer t  (cost=0.29..8.36 rows=4 width=8) (actual rows=4 loops=1)
        Index Cond: (transfer_id <= 4)
  ->  Index Scan using sound_clip_pkey on sound_clip c  (cost=0.29..8.30 rows=1 width=8) (actual rows=1 loops=4)
        Index Cond: (clip_id = t.clip_id)
```

The first child is the outer input. Each row from it supplies `t.clip_id`
as the parameter for the inner index scan, so `loops=4` on the inner child
means four lookups. The estimate of one emitted row per lookup comes from
the unique clip key. The estimator also accounts for the expected cost of
reusing pages on repeated scans. An underestimated outer input can turn a
few inexpensive lookups into many, even when the estimate of one row per
lookup remains accurate. [Using `EXPLAIN` to read joins](https://www.postgresql.org/docs/16/using-explain.html)

## Hash joins and batches

The capacity report needs every transfer. It returns `120000` transfers
and `9540000` total seconds. Repeated copies each count toward the total.

```sql
SELECT count(*) AS transfers, sum(c.duration_seconds) AS total_seconds
FROM archive_transfer AS t
JOIN sound_clip AS c ON c.clip_id = t.clip_id;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT count(*) AS transfers, sum(c.duration_seconds) AS total_seconds
FROM archive_transfer AS t
JOIN sound_clip AS c ON c.clip_id = t.clip_id;
```

```text
Hash Join  (cost=539.00..2585.07 rows=120000 width=4) (actual rows=120000 loops=1)
  Hash Cond: (t.clip_id = c.clip_id)
  ->  Seq Scan on archive_transfer t  (cost=0.00..1731.00 rows=120000 width=4) (actual rows=120000 loops=1)
  ->  Hash  (cost=289.00..289.00 rows=20000 width=8) (actual rows=20000 loops=1)
        Buckets: 32768  Batches: 1  Memory Usage: 1038kB
        ->  Seq Scan on sound_clip c  (cost=0.00..289.00 rows=20000 width=8) (actual rows=20000 loops=1)
```

The child under `Hash` supplies the build rows. PostgreSQL builds a hash
table keyed by `clip_id`, then scans the probe input and looks up matching
keys. The build has a startup cost. With 120,000 probe rows, that cost can
pay for itself by replacing repeated index probes. The estimated size and
width of the build input matter because they determine how much data the
hash table needs to hold. The node above the join is an `Aggregate` that
reduces the 120,000 joined rows to one report row. [Hash joins in `EXPLAIN`](https://www.postgresql.org/docs/16/using-explain.html)

Use a smaller memory allowance for a controlled experiment with the same
query. `SET LOCAL` keeps the change within the experiment's transaction.

```sql
BEGIN;
SET LOCAL work_mem = '64kB';
SET LOCAL hash_mem_multiplier = 2;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT count(*) AS transfers, sum(c.duration_seconds) AS total_seconds
FROM archive_transfer AS t
JOIN sound_clip AS c ON c.clip_id = t.clip_id;

ROLLBACK;
```

```text
Hash Join  (cost=618.00..3681.07 rows=120000 width=4) (actual rows=120000 loops=1)
  Buffers: local hit=620, temp read=411 written=411
  ...
  ->  Hash  (cost=289.00..289.00 rows=20000 width=8) (actual rows=20000 loops=1)
        Buckets: 4096  Batches: 16  Memory Usage: 82kB
        Buffers: local hit=89, temp written=60
```

The hash operation can use `work_mem × hash_mem_multiplier` as its memory
budget. Here the hash join split the work into 16 batches and used temporary
files for batches it could not process immediately. Compare `Batches` and
temporary block counters alongside row counts. Account for concurrent
sessions and multiple memory-consuming nodes in each query when evaluating
memory settings. [PostgreSQL 16 memory settings](https://www.postgresql.org/docs/16/runtime-config-resource.html#GUC-WORK-MEM)

## Merge joins and ordered inputs

A merge join advances through two inputs ordered by the join key. When one
key is lower than the other, it can advance the lower side. When keys match,
it emits the matching pairs. Each input can get its ordering from an index
or a sort. The cost of getting that order affects whether the merge is an
attractive choice. [Merge joins in `EXPLAIN`](https://www.postgresql.org/docs/16/using-explain.html)

The capacity report used a hash join under normal settings. To inspect the
merge alternative for the same report, discourage hash joins and nested
loops for one transaction. Then discourage ordered index scans and lower
`work_mem` to see what a merge can cost when it has to sort. These switches
expose alternatives for the experiment. Use the original workload and settings
when deciding what to change. [Planner method settings](https://www.postgresql.org/docs/16/runtime-config-query.html#RUNTIME-CONFIG-QUERY-ENABLE)

```sql
BEGIN;
SET LOCAL enable_hashjoin = off;
SET LOCAL enable_nestloop = off;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT count(*) AS transfers, sum(c.duration_seconds) AS total_seconds
FROM archive_transfer AS t
JOIN sound_clip AS c ON c.clip_id = t.clip_id;

SET LOCAL enable_indexscan = off;
SET LOCAL work_mem = '128kB';

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT count(*) AS transfers, sum(c.duration_seconds) AS total_seconds
FROM archive_transfer AS t
JOIN sound_clip AS c ON c.clip_id = t.clip_id;

ROLLBACK;
```

The first merge used `archive_transfer_clip_idx` and `sound_clip_pkey` to
supply ordered inputs. Both scans ran once and the join emitted 120,000
rows. In the second merge, both inputs used sequential scans and sorted
the output. These were the sort diagnostics from that run.

```text
Sort Key: t.clip_id
Sort Method: external merge  Disk: 1448kB

Sort Key: c.clip_id
Sort Method: external merge  Disk: 384kB
```

`Merge Join` names the operation that matches the two streams. The `external
merge` sort method shows that a sort used temporary files. A merge plan with
ordered index scans can avoid those sorts while still paying to access
index and heap pages. [Sort and buffer diagnostics](https://www.postgresql.org/docs/16/using-explain.html)

## Memoize and repeated keys

The archive has 5,000 retries for ten clips. Many outer rows will ask an
inner scan for the same result. Add a separate retry list to make the
repetition visible.

```sql
CREATE TEMP TABLE retry_transfer (
    retry_id integer PRIMARY KEY,
    clip_id integer NOT NULL REFERENCES sound_clip (clip_id)
);

INSERT INTO retry_transfer
SELECT n, (n - 1) % 10 + 1
FROM generate_series(1, 5000) AS g(n);

ANALYZE retry_transfer;

SELECT count(*) AS retries, sum(c.duration_seconds) AS total_seconds
FROM retry_transfer AS r
JOIN sound_clip AS c ON c.clip_id = r.clip_id;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT count(*) AS retries, sum(c.duration_seconds) AS total_seconds
FROM retry_transfer AS r
JOIN sound_clip AS c ON c.clip_id = r.clip_id;
```

The report returns `5000` retries and `177500` seconds. The planner chooses
a nested loop whose inner child caches the lookup results by `r.clip_id`.

```text
Nested Loop  (cost=0.30..202.63 rows=5000 width=4) (actual rows=5000 loops=1)
  ->  Seq Scan on retry_transfer r  (cost=0.00..73.00 rows=5000 width=4) (actual rows=5000 loops=1)
  ->  Memoize  (cost=0.30..0.43 rows=1 width=8) (actual rows=1 loops=5000)
        Cache Key: r.clip_id
        Cache Mode: logical
        Hits: 4990  Misses: 10  Evictions: 0  Overflows: 0  Memory Usage: 2kB
        ->  Index Scan using sound_clip_pkey on sound_clip c  (cost=0.29..0.42 rows=1 width=8) (actual rows=1 loops=10)
              Index Cond: (clip_id = r.clip_id)
```

`Memoize` received 5,000 requests. Ten misses ran the underlying index
scan, and the other 4,990 requests reused cached rows. Look at the loops on
the scan below `Memoize` to count probes of the index. With many distinct
outer keys, there are fewer opportunities for hits. If the cache runs out
of room, it can evict older entries, so a previously seen key may need
another lookup. [Memoize planner setting](https://www.postgresql.org/docs/16/runtime-config-query.html#GUC-ENABLE-MEMOIZE)

## Diagnose the join inputs

Start by checking how many rows each child returns and whether that count
matches its estimate. For a nested loop, compare the outer row count with
the inner scan's `loops` and its work per lookup. For a hash join, find the
build input beneath `Hash`, then inspect its row count, width estimate, and
batches. For a merge join, identify what orders each input and whether a
sort used temporary files. This gives you a specific hypothesis to test
before comparing timing baselines. [Capture a comparable baseline](01-reading-query-plans.md#capture-a-comparable-baseline)

## Self-check

A nested loop's outer input is estimated at 80 rows and emits 8,000. An
inner index scan without a cache reports `actual rows=1 loops=8000`. The
underlying table has a unique index on the lookup key. Which estimate would
you investigate first, and how many rows did the inner scan supply across
the whole run?

<details>
<summary>Check your reasoning</summary>

Start with the outer input. It produced 100 times the estimated row count,
causing 8,000 inner invocations. The scan supplied approximately 8,000
rows in total. Check the outer filter and its selectivity estimate before
comparing the work of alternative join plans.

</details>
