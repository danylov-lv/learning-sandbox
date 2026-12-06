# 09. Range partitioning, pruning, and retention

A river monitoring network stores daily readings from eight stations. Most
reports cover a few days, and the team archives whole quarters. A partition
boundary can serve both needs if it lines up with the date filters and the
retention policy. A B-tree can make a narrow query fast on a single table.
Partitioning also gives the team a way to remove a whole period without
deleting its rows individually.

## Route rows with half-open bounds

Start PostgreSQL 16 using the [module setup](../README.md#setup), then open
`docker compose exec postgres psql -U sandbox -d sandbox` from the module
directory. Run the SQL blocks in order in one session. They use temporary
tables and their own data.

```sql
CREATE TEMP TABLE river_reading (
    reading_day date NOT NULL,
    station_id integer NOT NULL,
    level_cm integer NOT NULL,
    PRIMARY KEY (reading_day, station_id)
) PARTITION BY RANGE (reading_day);

CREATE TEMP TABLE river_reading_q1 PARTITION OF river_reading
    FOR VALUES FROM ('2025-01-01') TO ('2025-04-01');
CREATE TEMP TABLE river_reading_q2 PARTITION OF river_reading
    FOR VALUES FROM ('2025-04-01') TO ('2025-07-01');
CREATE TEMP TABLE river_reading_q3 PARTITION OF river_reading
    FOR VALUES FROM ('2025-07-01') TO ('2025-10-01');
CREATE TEMP TABLE river_reading_q4 PARTITION OF river_reading
    FOR VALUES FROM ('2025-10-01') TO ('2026-01-01');

INSERT INTO river_reading
SELECT DATE '2025-01-01' + g.day_no, s.station_id,
       100 + (g.day_no + 7 * s.station_id) % 50
FROM generate_series(0, 272) AS g(day_no)
CROSS JOIN generate_series(1, 8) AS s(station_id);

ANALYZE river_reading;

SELECT reading_day, tableoid::regclass AS leaf
FROM river_reading
WHERE station_id = 1
  AND reading_day >= DATE '2025-03-31'
  AND reading_day < DATE '2025-04-02'
ORDER BY reading_day;
```

| `reading_day` | `leaf` |
| --- | --- |
| 2025-03-31 | `river_reading_q1` |
| 2025-04-01 | `river_reading_q2` |

The parent supplies one name for inserts and queries. Its leaf tables store
the rows. A range is inclusive at its lower bound and exclusive at its
upper bound, so April 1 belongs to Q2 exactly once. Use the same convention
in queries. For a `timestamptz` key, choose a calendar and time zone before
generating the boundary instants. [PostgreSQL 16 range partitioning](https://www.postgresql.org/docs/16/ddl-partitioning.html) · [Half-open reporting intervals](../../01-sql-for-analytics/lectures/03-dates-and-time-buckets.md#half-open-reporting-intervals)

Q4 is empty and already available for inserts. A date outside every
declared range causes an insert error unless a `DEFAULT` partition catches
it. Try adding that partition and inspecting where January 1 goes. The
rollback keeps the original four partitions for the pruning examples.

```sql
BEGIN;
CREATE TEMP TABLE river_reading_default PARTITION OF river_reading DEFAULT;
INSERT INTO river_reading VALUES (DATE '2026-01-01', 1, 132);
SELECT reading_day, tableoid::regclass AS leaf
FROM river_reading
WHERE reading_day = DATE '2026-01-01';
ROLLBACK;
```

The row appears in `river_reading_default`. A default can absorb unexpected
dates while regular writes continue. Monitor it and decide how to reclassify
those rows. When you add a new range, existing default rows that belong in
it must be moved before the new range can attach. PostgreSQL may scan the
default under an `ACCESS EXCLUSIVE` lock to validate its new bounds. A valid
constraint proving the rows are outside the new range can avoid the scan.
[PostgreSQL 16 partition maintenance](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-MAINTENANCE)

## Read pruning in the plan

Pruning uses partition bounds to skip leaves that cannot satisfy the
predicate. After selecting the candidate leaves, the planner can choose
different scan methods for each. The observations below come from
PostgreSQL 16.10. Focus on the leaf names and loop counts if your scan
methods differ. [PostgreSQL 16 partition pruning](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITION-PRUNING)

### Planning time

The planner can compare both literal dates with the declared bounds.

```sql
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF)
SELECT count(*)
FROM river_reading
WHERE reading_day >= DATE '2025-04-10'
  AND reading_day < DATE '2025-04-13';

EXPLAIN (COSTS OFF)
SELECT count(*)
FROM river_reading
WHERE reading_day >= DATE '2025-04-01';
```

The first plan has a single `Bitmap Heap Scan on river_reading_q2` with
`actual rows=24 loops=1`. The other three leaves are absent from the plan
because their bounds exclude every qualifying date. The second plan
includes Q2, Q3, and Q4 under `Append`. Its open-ended predicate includes
the dates in Q4 even while that partition happens to be empty. Supply an
upper bound when the report has one.

### Executor initialization

A generic prepared plan is shared across parameter values. Force it for
this demonstration so the planner leaves the bounds as `$1` and `$2`.
Both dates are available when the executor initializes this run.
[PostgreSQL 16 prepared statements](https://www.postgresql.org/docs/16/sql-prepare.html)

```sql
BEGIN;
SET LOCAL plan_cache_mode = force_generic_plan;
PREPARE readings_in_window(date, date) AS
SELECT count(*)
FROM river_reading
WHERE reading_day >= $1 AND reading_day < $2;

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF)
EXECUTE readings_in_window(DATE '2025-04-10', DATE '2025-04-13');

EXECUTE readings_in_window(DATE '2025-04-10', DATE '2025-04-13');
DEALLOCATE readings_in_window;
ROLLBACK;
```

The `Append` reports `Subplans Removed: 3`. It shows Q2 with `actual rows=24
loops=1`, and the query returns a count of 24. Leaves removed at
initialization are still locked at the start of execution. A custom plan
may instead use the concrete parameters during planning. [PostgreSQL 16 pruning stages](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITION-PRUNING)

### During execution

Now the range changes for each input row. The first window is entirely in
Q1. The second contains the last two dates in Q1 and the first date of Q2.
The `LATERAL` subquery uses those dates to count each window separately.

```sql
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF)
SELECT w.window_id, r.n
FROM (VALUES
    (1, DATE '2025-03-01', DATE '2025-03-02'),
    (2, DATE '2025-03-30', DATE '2025-04-02')
) AS w(window_id, day_from, day_to)
CROSS JOIN LATERAL (
    SELECT count(*) AS n
    FROM river_reading
    WHERE reading_day >= w.day_from AND reading_day < w.day_to
) AS r
ORDER BY w.window_id;
```

The inner `Append` executes twice. Compare the children with their parent.

| Leaf | Observed in the plan | Why |
| --- | --- | --- |
| Q1 | `actual rows=12 loops=2` | Both windows need it. Across the two loops it emits 8 and 16 rows, which average to 12. |
| Q2 | `actual rows=8 loops=1` | Only the second window needs it. |
| Q3 and Q4 | `(never executed)` | Neither window overlaps their bounds. |

The counts are 8 for window 1 and 24 for window 2. Read the loop counts
together with the plan shape and the input windows. An unexecuted node can
also result from early termination elsewhere in a plan.
[PostgreSQL 16 pruning during execution](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITION-PRUNING) · [Account for repeated work](01-reading-query-plans.md#account-for-repeated-work)

## Indexes and uniqueness on the leaves

The primary key indexes already start with `reading_day` on each leaf.
For a frequent station-first lookup, a station-first B-tree is another
candidate. Declaring it on the parent creates or attaches matching indexes
on the leaves. Inspect the index hierarchy to see where the entries live.
[PostgreSQL 16 partitioned indexes](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-MAINTENANCE)

```sql
CREATE INDEX river_reading_by_station ON river_reading (station_id, reading_day);

SELECT relid::regclass AS leaf_index
FROM pg_partition_tree('river_reading_by_station')
WHERE isleaf
ORDER BY relid::regclass::text;
```

The query returns four leaf indexes, including one for Q4. Pruning by date
can work without the station index. A query that filters only on a station
may use the station index on several leaves, because the station ID says
nothing about which dates might match. Compare both query shapes before
choosing a partition key or adding indexes. Smaller periods let you retain
data in finer units. More leaves also increase planning and memory costs
when queries keep many of them in the plan. [PostgreSQL 16 partitioning design](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-BEST-PRACTICES)

PostgreSQL 16 requires a parent `UNIQUE` or `PRIMARY KEY` constraint to
include every partition key column. Partition key expressions also prevent
declaring such a constraint on the parent. Here two rows with the same
`(reading_day, station_id)` must route to the same leaf, where its local
index can reject the duplicate. A station-specific rule that requires
uniqueness across different dates would need a different design.
[PostgreSQL 16 partitioning limitations](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-LIMITATIONS)

## Retention and locking

Detach a leaf to exclude it from parent queries while keeping a table that
you can check or archive. Drop the leaf when its data can be discarded.
Both operations avoid the row-by-row work of a bulk delete. Plain detach
and dropping an attached leaf require `ACCESS EXCLUSIVE` on the parent,
which can wait for readers and block new reads and writes. Choose a bound
that removes only complete periods eligible for retention. [PostgreSQL 16 partition maintenance](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-MAINTENANCE)

```sql
BEGIN;
ALTER TABLE river_reading DETACH PARTITION river_reading_q1;
SELECT (SELECT count(*) FROM river_reading) AS remaining,
       (SELECT count(*) FROM river_reading_q1) AS detached;
ROLLBACK;
```

The parent exposes 1,464 remaining rows while the detached table exposes
720. In a live database, `DETACH PARTITION CONCURRENTLY` uses
`SHARE UPDATE EXCLUSIVE` on the parent and waits for transactions using
the partitioned table between phases. The final phase still needs
`ACCESS EXCLUSIVE` on the leaf. Run it outside an explicit transaction
block, on a parent without a default partition. If it is interrupted
after marking the leaf for detach, `FINALIZE` completes the operation.
[PostgreSQL 16 `ALTER TABLE`](https://www.postgresql.org/docs/16/sql-altertable.html)

For a preloaded leaf, `ATTACH PARTITION` uses `SHARE UPDATE EXCLUSIVE`
on the parent. It still takes `ACCESS EXCLUSIVE` on the incoming table.
A validated `CHECK` that implies the incoming bounds can let PostgreSQL
skip scanning that table under the lock. Prepare future ranges in advance
so a missing partition does not put this work on the write path.
[PostgreSQL 16 attaching partitions](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-MAINTENANCE)

## Choose a migration and verify parity

A regular heap cannot become a partitioned parent through a toggle.
Choose an approach based on how long writes may pause, how long the
exclusive locks can be held, and how much disk is available for old and
new data, indexes, and WAL. Include adjacent objects such as grants,
triggers, foreign keys, and views in the cutover plan. A rename preserves
the identity of a table, so a view tied to the original table can continue
reading it after the name changes. [PostgreSQL 16 table partitioning](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE) · [Dependency tracking](https://www.postgresql.org/docs/16/ddl-depend.html)

| Approach | Write availability and verification |
| --- | --- |
| Quiesced copy and cutover | Pause writes while the source is copied and validated. The target and its indexes need additional space while the source is retained. Schedule exclusive locks for the name or application switch. |
| Backfill and continuous change capture | Keep the source as the writer while backfilling. A trigger or replication stream carries inserts, updates, and deletes. Define how the baseline and captured changes fit together, then catch up to a known point before switching writers. Budget for dual storage, additional write work or replication lag, and a coordinated final cutover. |

Logical replication needs the target schema created separately and the
target sequence state checked before it serves writes. For updates and
deletes, also check the publishing table's replica identity.
[PostgreSQL 16 logical replication restrictions](https://www.postgresql.org/docs/16/logical-replication-restrictions.html) · [Replica identity](https://www.postgresql.org/docs/16/logical-replication-publication.html)

Compare the source and target at the same logical point. A row count and
date range catch missing periods or a large count mismatch. Compare content
as well, for example with a deterministic fingerprint per range or an
exact difference in both directions. These two samples have matching keys,
counts, and date ranges. An exact comparison exposes the changed value.

```sql
WITH source_rows(reading_day, station_id, level_cm) AS (
    VALUES (DATE '2025-04-10', 1, 106), (DATE '2025-04-11', 1, 107)
), target_rows(reading_day, station_id, level_cm) AS (
    VALUES (DATE '2025-04-10', 1, 106), (DATE '2025-04-11', 1, 108)
), missing AS (
    SELECT * FROM source_rows EXCEPT ALL SELECT * FROM target_rows
), extra AS (
    SELECT * FROM target_rows EXCEPT ALL SELECT * FROM source_rows
)
SELECT 'missing from target' AS difference, * FROM missing
UNION ALL
SELECT 'extra in target', * FROM extra
ORDER BY difference;
```

| `difference` | `reading_day` | `station_id` | `level_cm` |
| --- | --- | ---: | ---: |
| extra in target | 2025-04-11 | 1 | 108 |
| missing from target | 2025-04-11 | 1 | 107 |

`EXCEPT ALL` accounts for duplicate multiplicities. For large tables,
reconcile in bounded chunks so a mismatch points to a manageable range.
After cutover, verify constraints, representative query results, and plan
behavior under the intended workload. [PostgreSQL 16 set operations](https://www.postgresql.org/docs/16/queries-union.html)

## Self-check

Which leaves can a query over `[2025-06-30, 2025-07-02)` prune? How many
readings should remain? Can the team detach Q2 to retire only April's data?

<details>
<summary>Check your reasoning</summary>

The window needs Q2 for June 30 and Q3 for July 1. It prunes Q1 and Q4 and
returns 16 readings. Detaching Q2 removes all three months in that leaf.
Keeping May and June calls for row-level deletion or a partition layout
with a finer retention unit.

</details>
