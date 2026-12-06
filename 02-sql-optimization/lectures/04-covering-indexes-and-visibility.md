# 04. Covering indexes and row visibility

A rendering farm's review screen lists frame numbers and render durations for
a slice of one run. A B-tree can locate the slice and supply its order. The
review screen still needs the duration of each frame, which the executor can
retrieve from the table or, if the index carries it, directly from the index.

The plan has two questions to answer. Are the required values available from
the index? Can PostgreSQL establish that each candidate row is visible to the
query without visiting the heap? Use the scan type and `Heap Fetches` to tell
which work remains. [PostgreSQL 16 index-only scans](https://www.postgresql.org/docs/16/indexes-index-only-scans.html)

## Set up the example

Use the [module setup](../README.md#setup) to start PostgreSQL 16. Open `psql`
with `docker compose exec postgres psql -U sandbox -d sandbox` from the module
directory. Run the blocks in order in one session with the default autocommit
setting. The example uses a temporary table and generates its own data. The
table reserves some space on each page for new row versions during the update
later in the chapter.

```sql
CREATE TEMP TABLE render_frame (
    run_id integer NOT NULL,
    frame_no integer NOT NULL,
    duration_ms integer NOT NULL,
    review_note text NOT NULL
) WITH (fillfactor = 75);

INSERT INTO render_frame
SELECT r, f, 20 + (r + f) % 31, 'queued'
FROM generate_series(1, 240) AS runs(r)
CROSS JOIN generate_series(1, 100) AS frames(f)
ORDER BY r, f;

CREATE INDEX render_frame_lookup ON render_frame (run_id, frame_no);
ANALYZE render_frame;

SELECT frame_no, duration_ms
FROM render_frame
WHERE run_id = 120 AND frame_no BETWEEN 31 AND 36
ORDER BY frame_no;
```

| frame_no | duration_ms |
| ---: | ---: |
| 31 | 47 |
| 32 | 48 |
| 33 | 49 |
| 34 | 50 |
| 35 | 20 |
| 36 | 21 |

## Index keys and included columns

The lookup index has two keys. `run_id` finds the run and `frame_no` narrows
the scan to the requested interval and supplies the order. Chapter 02
explains how the two key positions work together.
[Composite B-tree scan bounds](02-table-scans-and-btree.md#composite-b-tree-scan-bounds)

```sql
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY OFF)
SELECT frame_no, duration_ms
FROM render_frame
WHERE run_id = 120 AND frame_no BETWEEN 31 AND 36
ORDER BY frame_no;
```

The PostgreSQL 16.10 result shows an ordinary `Index Scan`. The lookup index
locates six candidates, and the scan obtains their durations from the heap.
Plan estimates and physical block numbers can vary across runs.

```text
Index Scan using render_frame_lookup on render_frame  (cost=0.29..17.17 rows=6 width=8) (actual rows=6 loops=1)
  Index Cond: ((run_id = 120) AND (frame_no >= 31) AND (frame_no <= 36))
```

Put columns that control the search or ordering in the key. Use `INCLUDE`
for payload the index can return after it finds a candidate. Included
columns contribute neither to the B-tree order nor to the uniqueness rule
of a unique index. A B-tree can return the values it stores, so carrying
`duration_ms` makes this query eligible for an index-only scan.
[PostgreSQL 16 `CREATE INDEX`](https://www.postgresql.org/docs/16/sql-createindex.html)

```sql
CREATE INDEX render_frame_cover
ON render_frame (run_id, frame_no) INCLUDE (duration_ms);

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY OFF)
SELECT frame_no, duration_ms
FROM render_frame
WHERE run_id = 120 AND frame_no BETWEEN 31 AND 36
ORDER BY frame_no;
```

```text
Index Only Scan using render_frame_cover on render_frame  (cost=0.29..17.17 rows=6 width=8) (actual rows=6 loops=1)
  Index Cond: ((run_id = 120) AND (frame_no >= 31) AND (frame_no <= 36))
  Heap Fetches: 6
```

The scan can now get all requested values from the index. It still made
six heap fetches to check row visibility. The plan node describes the access
method, and the counter shows what happened during this run.

## Snapshots and the visibility map

With MVCC, an update creates a new tuple version while older snapshots may
still need the old one. For example, a `SELECT` under `READ COMMITTED`
uses a snapshot taken when the statement starts. If another session commits
a frame correction while that `SELECT` is in progress, the `SELECT` keeps
its original view. A later statement can see the committed correction.
[PostgreSQL 16 transaction isolation](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED)

Regular B-tree entries carry indexed values and a heap tuple reference.
The heap tuple has the information needed to decide whether its version
belongs in the reader's snapshot. Checking each tuple in the heap would
give up much of the benefit of carrying the payload in the index, so the
executor consults a smaller structure first. The heap's visibility map
has an all-visible flag for each heap page. With the flag set, the tuple
on that page is visible to the query and the executor can skip the heap
visit. With the flag clear, it checks the tuple in the heap. A clear flag
leaves visibility unknown to the index-only scan.
[PostgreSQL 16 visibility map](https://www.postgresql.org/docs/16/storage-vm.html)

`VACUUM` can set the flag after determining that the tuples on a page
are visible to all relevant transactions. A write can clear it for the
whole page. This is page-level evidence, so one update can affect reads
of neighboring rows. A long-lived snapshot can delay the cleanup and
visibility changes that make heap-free reads possible.
[PostgreSQL 16 routine vacuuming](https://www.postgresql.org/docs/16/routine-vacuuming.html#VACUUM-FOR-VISIBILITY-MAP)

## Measure heap fetches before and after writes

Run `VACUUM` as a standalone statement. PostgreSQL's autovacuum workers
leave temporary tables to their owning session, so this example controls
when maintenance runs. [PostgreSQL 16 routine vacuuming](https://www.postgresql.org/docs/16/routine-vacuuming.html#AUTOVACUUM)

```sql
VACUUM render_frame;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY OFF)
SELECT frame_no, duration_ms
FROM render_frame
WHERE run_id = 120 AND frame_no BETWEEN 31 AND 36
ORDER BY frame_no;
```

The plan still uses `render_frame_cover`, with `Heap Fetches: 0`. Add a
duration condition to see what an included column can do during an
index-only scan.

```sql
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY OFF)
SELECT frame_no, duration_ms
FROM render_frame
WHERE run_id = 120 AND frame_no BETWEEN 31 AND 36
  AND duration_ms >= 48
ORDER BY frame_no;
```

```text
Index Only Scan using render_frame_cover on render_frame  (cost=0.29..4.44 rows=1 width=8) (actual rows=3 loops=1)
  Index Cond: ((run_id = 120) AND (frame_no >= 31) AND (frame_no <= 36))
  Filter: (duration_ms >= 48)
  Rows Removed by Filter: 3
  Heap Fetches: 0
```

The duration check is a `Filter`. The key still determines the six
candidates, and the executor can evaluate the filter using their index
payload. Now inspect which heap pages hold frame 30 and the six frames in
the original query. The number before the comma in `ctid` is the heap
block number. `ctid` represents a physical tuple location that can change
when the row is updated. [PostgreSQL 16 system columns](https://www.postgresql.org/docs/16/ddl-system-columns.html)

```sql
SELECT frame_no, ctid
FROM render_frame
WHERE run_id = 120 AND frame_no BETWEEN 30 AND 36
ORDER BY frame_no;

UPDATE render_frame
SET review_note = 'approved'
WHERE run_id = 120 AND frame_no = 30;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY OFF)
SELECT frame_no, duration_ms
FROM render_frame
WHERE run_id = 120 AND frame_no BETWEEN 31 AND 36
ORDER BY frame_no;

VACUUM render_frame;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY OFF)
SELECT frame_no, duration_ms
FROM render_frame
WHERE run_id = 120 AND frame_no BETWEEN 31 AND 36
ORDER BY frame_no;
```

In the example run, frames 30–34 were on block 101, and frames 35–36 on
block 102. Updating frame 30's note cleared visibility on block 101. The
scan needed four heap fetches for frames 31–34. The values returned by the
query stayed the same, as did its scan type. After the next vacuum pass,
both relevant pages were all-visible again.

| Table state | Scan for the original query | Heap Fetches |
| --- | --- | ---: |
| Key-only index | `Index Scan` | Inspect heap activity in `BUFFERS` |
| Covering index after the insert | `Index Only Scan` | 6 |
| After the first `VACUUM` | `Index Only Scan` | 0 |
| After updating the note for frame 30 | `Index Only Scan` | 4 |
| After the second `VACUUM` | `Index Only Scan` | 0 |

`Heap Fetches` counts candidate heap fetches. Four candidates can use the
same page, as they do here, so consult `BUFFERS` for block accesses.
Separate `hit` from `read` when deciding whether the extra work is mainly
in memory or requires loading blocks into PostgreSQL's buffer cache.
[Reading and measuring query plans](01-reading-query-plans.md#interpret-buffers-and-spills)

## Decide what to cover

Measure a covering index on the pages the workload actually reads. Queries
on old, stable data may find most pages already all-visible. Reads from a
frequently updated slice may see many heap fetches even when the table
overall has good visibility coverage. Compare repeated measurements with
the usual maintenance and write workload in effect.

Included data increases leaf-entry size, and B-tree deduplication is disabled
for indexes with included columns in PostgreSQL 16. Wider entries take more
space and can make reads and writes more expensive. Choose payload the read
path needs often enough to justify those costs.
[PostgreSQL 16 `CREATE INDEX`](https://www.postgresql.org/docs/16/sql-createindex.html)

## Self-check

A dashboard returns 100 rows from an `Index Only Scan`. Its plan reports
`Heap Fetches: 80`, and the transformed query kept the same output. What does
the heap counter establish? How would you test whether the candidate index
helps the dashboard under its usual read and write workload?

<details>
<summary>Check your reasoning</summary>

The plan made 80 candidate heap fetches to check visibility. The counter
alone gives neither the number of distinct heap pages nor the number of
physical reads. Compare plans, buffers, and timings on representative data
under normal write and maintenance conditions. Measure the index's size and
consider the data it duplicates when assessing its cost.

</details>
