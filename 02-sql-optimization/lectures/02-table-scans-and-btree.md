# 02. Table scans and B-tree indexes

A greenhouse tracks soil samples by bed and inspection batch. Its reports
retrieve individual notes, count samples across many beds, and select the
wettest samples for review. The same table can support those queries through
different access paths. Use the measurements from [chapter 01](01-reading-query-plans.md)
to explain why the planner chose each path and how much work it did.

## Set up the example

Use the PostgreSQL 16 session described in [chapter 01](01-reading-query-plans.md#set-up-the-example).
Run the examples in order in one `psql` session. The temporary table holds
one sample for each combination of bed, moisture percentage, and batch.
The note gives each heap row a payload. The example plans come from
PostgreSQL 16.10 and omit costs and timings where they are irrelevant to
the comparison. Estimates and buffer counts can vary between runs.

```sql
CREATE TEMP TABLE soil_sample (
    sample_id integer PRIMARY KEY,
    bed_id integer NOT NULL,
    moisture_pct integer NOT NULL,
    batch_no integer NOT NULL,
    note text NOT NULL
);

INSERT INTO soil_sample
SELECT n + 1, n % 100 + 1, n / 100 % 100, n / 10000 + 1, repeat('x', 160)
FROM generate_series(0, 199999) AS g(n);

CREATE INDEX soil_sample_bed_idx ON soil_sample (bed_id);
CREATE INDEX soil_sample_moisture_idx ON soil_sample (moisture_pct);
ANALYZE soil_sample;
```

## Sequential scans and index scans

PostgreSQL stores rows of an ordinary table in a heap, which is an array of
fixed-size pages. A row location identifies a page and a slot within it.
A sequential scan visits the heap pages and evaluates any filter on the
visible rows it finds. A B-tree organizes keys in sorted order. PostgreSQL
can descend through the tree to the first relevant leaf page, follow the
entries in key order, and use their row locations to fetch candidate rows.
Those heap visits can be scattered when key order differs from heap order.
[Page layout](https://www.postgresql.org/docs/16/storage-page-layout.html) · [B-tree structure](https://www.postgresql.org/docs/16/btree-implementation.html)

Compare counting samples in 70 out of 100 beds with fetching one note by
its unique key.

```sql
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT count(*) FROM soil_sample WHERE bed_id <= 70;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT note FROM soil_sample WHERE sample_id = 817;
```

```text
Aggregate  (actual rows=1 loops=1)
  ->  Seq Scan on soil_sample  (actual rows=140000 loops=1)
        Filter: (bed_id <= 70)
        Rows Removed by Filter: 60000

Index Scan using soil_sample_pkey on soil_sample  (actual rows=1 loops=1)
  Index Cond: (sample_id = 817)
```

The sequential scan found 140,000 qualifying rows in its pass through the
heap. The aggregate emitted a single count. The second query used the
primary key's B-tree to locate the one row and fetched its note from the
heap. `Index Cond` displays a clause that the scan can apply through the
index. `Filter` displays a predicate tested on candidate tuples at the
plan node. To judge either path, consider the share of matching rows, the
number and locality of the heap pages those rows occupy, and any required
output order. [Scan choices in `EXPLAIN`](https://www.postgresql.org/docs/16/using-explain.html)

## Bitmap scans and rechecks

For a middle case, look up one bed across a short moisture range within a
particular batch. There are separate indexes for the bed and moisture
conditions. PostgreSQL can build a bitmap of candidate row locations from
each one, intersect the bitmaps, and visit heap pages in physical order.
It can also union bitmaps for suitable `OR` clauses. Bitmap scans give up
the ordering of the source B-trees. [Combining indexes](https://www.postgresql.org/docs/16/indexes-bitmap-scans.html)

```sql
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT sample_id
FROM soil_sample
WHERE bed_id = 8 AND moisture_pct BETWEEN 36 AND 39 AND batch_no = 5;
```

```text
Bitmap Heap Scan on soil_sample  (actual rows=4 loops=1)
  Recheck Cond: ((bed_id = 8) AND (moisture_pct >= 36) AND (moisture_pct <= 39))
  Filter: (batch_no = 5)
  Rows Removed by Filter: 76
  Heap Blocks: exact=80
  ->  BitmapAnd  (actual rows=0 loops=1)
        ->  Bitmap Index Scan on soil_sample_bed_idx  (actual rows=2000 loops=1)
              Index Cond: (bed_id = 8)
        ->  Bitmap Index Scan on soil_sample_moisture_idx  (actual rows=8000 loops=1)
              Index Cond: ((moisture_pct >= 36) AND (moisture_pct <= 39))
```

The two index searches found 2,000 and 8,000 candidate locations. Their
intersection produced 80 candidates on 80 heap pages. The heap scan
removed 76 candidates with `Filter: (batch_no = 5)` and emitted four.
PostgreSQL 16 displays zero for the actual row count of `BitmapAnd` and
`BitmapOr`. Read the heap scan and its removal counters to account for
the surviving rows. [`EXPLAIN` reporting caveats](https://www.postgresql.org/docs/16/using-explain.html#USING-EXPLAIN-CAVEATS)

`Recheck Cond` records the index predicates the heap scan can verify when
necessary. A bitmap with enough memory can record exact row locations. If
it switches to lossy entries under memory pressure, those entries identify
pages, and the heap scan must test the index condition on candidate tuples
on those pages. The presence of a `Recheck Cond` line by itself gives no
count of how many tuples failed a recheck. To see a recheck do work, give
the larger single-bed bitmap a smaller per-operation memory budget.

```sql
BEGIN;
SET LOCAL work_mem = '64kB';

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT note FROM soil_sample WHERE bed_id = 8;

ROLLBACK;
```

```text
Bitmap Heap Scan on soil_sample  (actual rows=2000 loops=1)
  Recheck Cond: (bed_id = 8)
  Rows Removed by Index Recheck: 38554
  Heap Blocks: exact=958 lossy=1042
  ->  Bitmap Index Scan on soil_sample_bed_idx  (actual rows=2000 loops=1)
        Index Cond: (bed_id = 8)
```

Here the heap scan rejected 38,554 tuples that shared a lossy page with a
match. The batch predicate in the preceding query was a separate filter.
Other index methods can also require a recheck when an index search returns
an approximation of the predicate. [Rechecks in `EXPLAIN ANALYZE`](https://www.postgresql.org/docs/16/using-explain.html#USING-EXPLAIN-ANALYZE) · [`work_mem`](https://www.postgresql.org/docs/16/runtime-config-resource.html#GUC-WORK-MEM)

## Composite B-tree scan bounds

Think of a B-tree on `(bed_id, moisture_pct, batch_no)` as keys sorted by
bed, then by moisture within each bed, then by batch within each moisture
value. For simple scalar comparisons in PostgreSQL 16, the leading
equalities and the range on the next key define the span of the scan. The
index can test predicates on keys farther to the right as it traverses
that span. In this example, the scan spans the range from moisture 36
through 39 within bed 8. PostgreSQL can check batch 5 at the index to avoid
heap visits to the other batches in that span. [Multicolumn index scan bounds](https://www.postgresql.org/docs/16/indexes-multicolumn.html)

```sql
CREATE INDEX soil_sample_bed_moisture_batch_idx
ON soil_sample (bed_id, moisture_pct, batch_no);

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT sample_id
FROM soil_sample
WHERE bed_id = 8 AND moisture_pct BETWEEN 36 AND 39 AND batch_no = 5;

SELECT sample_id
FROM soil_sample
WHERE bed_id = 8 AND moisture_pct BETWEEN 36 AND 39 AND batch_no = 5
ORDER BY sample_id;
```

```text
Bitmap Heap Scan on soil_sample  (actual rows=4 loops=1)
  Recheck Cond: ((bed_id = 8) AND (moisture_pct >= 36) AND (moisture_pct <= 39) AND (batch_no = 5))
  Heap Blocks: exact=4
  ->  Bitmap Index Scan on soil_sample_bed_moisture_batch_idx  (actual rows=4 loops=1)
        Index Cond: ((bed_id = 8) AND (moisture_pct >= 36) AND (moisture_pct <= 39) AND (batch_no = 5))
```

The query returns sample IDs `43608`, `43708`, `43808`, and `43908`. The
composite index supplies those four row locations to its bitmap, reducing
the heap scan from 80 page visits to four. All three
keys appear in `Index Cond`, even though the final equality is checked
within the span defined by the preceding keys. A moisture-only predicate
has no leading bed value to bound this composite index. The independent
moisture index can bound that search directly. Compare which access
patterns each index supports before adding or dropping an index.
[Multicolumn indexes](https://www.postgresql.org/docs/16/indexes-multicolumn.html) · [Single-column indexes and bitmap combinations](https://www.postgresql.org/docs/16/indexes-bitmap-scans.html)

## Index order and LIMIT

An ordered scan can produce the first few qualifying rows without a full
sort. In this example all qualifying entries share one bed value, so
within that slice a backward scan of the composite index yields moisture
and batch in descending order. Within a bed the pair `(moisture_pct,
batch_no)` is unique in the example data, so ties on moisture alone still
have a deterministic order.

```sql
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT sample_id, moisture_pct, batch_no
FROM soil_sample
WHERE bed_id = 8
ORDER BY moisture_pct DESC, batch_no DESC
LIMIT 3;

SELECT sample_id, moisture_pct, batch_no
FROM soil_sample
WHERE bed_id = 8
ORDER BY moisture_pct DESC, batch_no DESC
LIMIT 3;
```

```text
Limit  (actual rows=3 loops=1)
  ->  Index Scan Backward using soil_sample_bed_moisture_batch_idx on soil_sample  (actual rows=3 loops=1)
        Index Cond: (bed_id = 8)
```

| sample_id | moisture_pct | batch_no |
| ---: | ---: | ---: |
| 199908 | 99 | 20 |
| 189908 | 99 | 19 |
| 179908 | 99 | 18 |

The `Limit` node stops requesting rows after the third sample. A sort fed
by a bitmap path would need to consider every candidate in the bed before
it could return the first three for this order. An ordered scan may still
visit many entries if other filters reject candidates. Check the scan's
filters and page counts alongside the absence of a `Sort`.
[Planner behavior with `LIMIT`](https://www.postgresql.org/docs/16/using-explain.html)

Scan direction reverses the order of all varying keys together. An
ascending index on `(x, y)` delivers `(x ASC, y ASC)` forward and
`(x DESC, y DESC)` backward. For an order with one direction reversed,
such as `(x ASC, y DESC)`, a matching mixed-direction index preserves the
whole order when both keys vary. Null placement matters for nullable keys.
The default index is `ASC NULLS LAST`, which becomes `DESC NULLS FIRST`
in a backward scan. [Index order and null placement](https://www.postgresql.org/docs/16/indexes-ordering.html)

## Self-check

Consider a B-tree on `(zone, rack, level)` and a query with `zone = 2`,
`rack >= 5`, and `level = 3`. Which comparisons bound the PostgreSQL 16
scan? If all three appear in `Index Cond`, what does the third comparison
save? Could a backward scan supply `ORDER BY rack DESC, level ASC` when
both `rack` and `level` vary among the qualifying rows of another query
for the same zone?

<details>
<summary>Check your reasoning</summary>

The zone equality and rack range bound the scan. The level equality can
rule out heap visits for nonmatching keys inside that span. In the query
where both keys vary, a backward scan orders both in descending order.
The requested mixed order needs additional sorting or an index whose key
directions supply that order.

</details>
