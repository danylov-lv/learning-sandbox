# 13. Auditing a database workload

A ferry terminal stores berth visits. Dispatchers list the latest arrivals,
finance aggregates fees over selected date ranges, and support opens a
single visit by its receipt number. The first two requests have slowed as
the archive has grown. Support lookups still meet their latency target.

An audit turns these observations into decisions the next engineer can
reproduce. Record the workload and its starting state, rank changes by
the benefit and risk they share across queries, and verify the changed
workload and maintenance state.

## Inventory and baseline the workload

In a disposable PostgreSQL 16 database, run the examples in order in one
`psql` session. The two tables are temporary. The maintenance example
installs `pgstattuple` in the disposable database and needs permission to
create the extension and call its functions.
[Connecting with `psql`](01-reading-query-plans.md#set-up-the-example) · [`pgstattuple`](https://www.postgresql.org/docs/16/pgstattuple.html)

```sql
CREATE TEMP TABLE berth (
    berth_id integer PRIMARY KEY,
    berth_name text NOT NULL
);

CREATE TEMP TABLE ferry_visit (
    visit_id bigint PRIMARY KEY,
    berth_id bigint NOT NULL REFERENCES berth,
    arrived_on date NOT NULL,
    fee numeric(12, 2) NOT NULL,
    state varchar(12) NOT NULL
);

INSERT INTO berth
SELECT n, 'Berth ' || n FROM generate_series(1, 100) AS g(n);

INSERT INTO ferry_visit
SELECT n, (n - 1) % 100 + 1, DATE '2024-01-01' + (n - 1) / 100,
       10 + (n % 500) * 0.01,
       CASE WHEN n = 1 THEN 'confirmd'
            WHEN n % 5 = 0 THEN 'tentative'
            ELSE 'confirmed' END
FROM generate_series(1, 120000) AS g(n);

ANALYZE berth;
ANALYZE ferry_visit;
```

The inventory starts with 120,000 visits, 100 berths, and one primary-key
index per table. The foreign key enforces the berth reference. In
PostgreSQL 16, declaring it leaves the choice of an index on the
referencing columns to the schema designer. In a production inventory,
record table and index sizes, constraints, statistics freshness and
maintenance settings. Add request frequency and latency targets from
application data so the audit can distinguish frequent slow paths from
occasional large reports. [Foreign keys](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-FK) · [Index inventory](07-workload-index-audit.md#inventory-queries-and-constraints)

Save representative parameters and the expected outputs. The named
statements below keep the SQL fixed while you change the schema. `TIMING
OFF` keeps row and buffer measurements. To verify a latency target, also
time ordinary executions using the same baseline procedure before and
after each change.
[Capture a comparable baseline](01-reading-query-plans.md#capture-a-comparable-baseline)

```sql
PREPARE latest_visits AS
SELECT visit_id, arrived_on
FROM ferry_visit WHERE berth_id = 8
ORDER BY arrived_on DESC, visit_id DESC LIMIT 5;

PREPARE fee_window AS
SELECT count(*) AS visits, sum(fee) AS total_fee
FROM ferry_visit
WHERE berth_id = 8
  AND arrived_on >= DATE '2024-01-11' AND arrived_on < DATE '2024-01-19';

PREPARE receipt(integer) AS
SELECT fee, state FROM ferry_visit WHERE visit_id = $1;

EXECUTE latest_visits;
EXECUTE fee_window;
EXECUTE receipt(20208);

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE latest_visits;
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE fee_window;
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE receipt(20208);
```

| Request | Expected result | Baseline evidence |
| --- | --- | --- |
| Latest visits | IDs `119908`, `119808`, `119708`, `119608`, `119508` in that order. | Sequential scan emits 1,200 rows and filters 118,800. A sort supplies the first five rows. |
| Fees in the date window | Eight visits, `93.64` in fees. | Sequential scan emits eight rows and filters 119,992 before aggregation. |
| Receipt | Fee `12.08` and state `confirmed`. | Primary-key index scan emits one row. |

## Link symptoms to causes and rank changes

The sort in the latest-visits plan has to consider all 1,200 rows for the
requested berth, but the preceding scan examines the entire archive to
find those rows. The fees query also examines the archive to find eight
rows. Their shared access pattern is an equality on berth followed by
either ordering or a date range. The primary-key receipt query already
has a narrow access path and serves as a regression check.

Start with a single candidate that can support both slow requests. A
composite B-tree on berth, date, and visit ID can supply order within a
berth and bound the date-window scan. Test that hypothesis with all three
queries before considering another index or including the fee as payload.
Keep the candidate only if the measured improvement justifies build and
ongoing write costs. Rank other findings by documenting their affected
requests, observed evidence, proposed change, expected effect, risk, and
the test that would change the decision.
[Composite scan bounds](02-table-scans-and-btree.md#composite-b-tree-scan-bounds) · [Measure index write cost](07-workload-index-audit.md#interpret-usage-and-measure-write-cost)

## Apply one change and check regressions

```sql
CREATE INDEX ferry_visit_berth_date_idx
ON ferry_visit (berth_id, arrived_on, visit_id);

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE latest_visits;
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE fee_window;
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE receipt(20208);

EXECUTE latest_visits;
EXECUTE fee_window;
EXECUTE receipt(20208);
```

The following changes were observed on PostgreSQL 16.10. Each of the
two sequential scans previously accessed 1,000 local heap buffers.

| Request | Plan after the change | Work after the change |
| --- | --- | --- |
| Latest visits | Backward index-only scan with no sort. | The scan emits five rows and reports five heap fetches. |
| Fees in the date window | Bitmap index scan with berth and date conditions, followed by a bitmap heap scan. | The index emits eight row locations and the heap scan accesses seven exact heap blocks. |
| Receipt | Primary-key index scan. | One returned row, with three local buffer hits both before and after the change. |

All results match the starting state. The ordered scan's value here is
that it can stop after five rows. Its heap fetches confirm that even an
index-only plan may need to check visibility in the heap.
[Index order and limits](02-table-scans-and-btree.md#index-order-and-limit) · [Visibility and heap fetches](04-covering-indexes-and-visibility.md#measure-heap-fetches-before-and-after-writes)

Test more than the parameters shown here. A peak-season berth or a much
wider window can touch many more pages. Include typical and extreme
parameters, the write workload, and result parity in the acceptance
criteria. Record median latencies from repeated comparable runs and check
any latency percentile that the workload actually commits to. The fixture
demonstrates work reduction and result parity. A production latency or
capacity claim requires representative data and concurrency.

For rollout, estimate index space, write overhead, and the effect of the
build on concurrent traffic. On a busy permanent table, consider `CREATE
INDEX CONCURRENTLY` and monitor the build and write latency. A failed
concurrent build can leave an invalid index that occupies storage and
adds write work. Check index validity after the build. If the candidate
fails the agreed read or write criteria, remove it once you have checked
its dependencies and the lock requirements of removal.
[Concurrent index builds](https://www.postgresql.org/docs/16/sql-createindex.html#SQL-CREATEINDEX-CONCURRENTLY) · [Index removal](https://www.postgresql.org/docs/16/sql-dropindex.html)

## Verify maintenance after write churn

A separate retention job deletes old test visits from other berths. This
changes the table without touching any of the three audit requests. Take
the same measurements before and after maintenance. Temporary tables rely
on manual vacuum and analyze, so the example can control when each runs.
Run `VACUUM` as a standalone statement.
[Autovacuum behavior](https://www.postgresql.org/docs/16/routine-vacuuming.html#AUTOVACUUM)

```sql
CREATE EXTENSION IF NOT EXISTS pgstattuple;

DELETE FROM ferry_visit
WHERE visit_id BETWEEN 30001 AND 40000 AND berth_id <> 8;

SELECT tuple_count, dead_tuple_count, table_len
FROM pgstattuple('ferry_visit');

VACUUM (ANALYZE, TRUNCATE FALSE) ferry_visit;

SELECT tuple_count, dead_tuple_count, table_len
FROM pgstattuple('ferry_visit');

EXECUTE latest_visits;
EXECUTE fee_window;
EXECUTE receipt(20208);
```

The scan sees 110,100 live tuples and 9,900 dead tuples after the deletion.
Vacuum clears the dead tuples and the heap file remains 8,192,000 bytes.
The three requests still return the expected values. In a live audit,
first inspect inexpensive estimates and maintenance history. A direct
`pgstattuple` scan reads the whole relation and can cost I/O. Compare dead
versions, reusable space, file size, and the observed access paths.
Reports of dead versions and reports of disk consumption answer different
questions. [Diagnose vacuum debt](10-vacuum-and-autovacuum.md#inspect-estimates-and-measure-the-heap) · [`pgstattuple` scans](https://www.postgresql.org/docs/16/pgstattuple.html)

## Assess schema types with evidence

Keep type findings distinct from performance changes you have measured.
For each proposed type change, identify the intended constraint, inspect
the current values and query plans, and estimate the migration's cost and
effects on callers.

```sql
SELECT 12.345::numeric(6, 2) AS rounded_fee,
       pg_column_size(12.34::numeric(6, 2)) AS narrow_bytes,
       pg_column_size(12.34::numeric(12, 2)) AS wide_bytes,
       pg_column_size(20208::integer) AS integer_bytes,
       pg_column_size(20208::bigint) AS bigint_bytes;

SELECT state, count(*) FROM ferry_visit GROUP BY state ORDER BY state;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE receipt(20208);

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT fee, state FROM ferry_visit WHERE visit_id::numeric = 20208::numeric;
```

- **Fee precision and scale.** The cast rounds `12.345` to `12.35`. The
  two `12.34` values occupy the same number of bytes in the test. Precision
  and scale set the allowed size and rounding of values. Check required
  decimal places, historical extremes, and future amounts before narrowing
  a column. Measure storage on representative rows to estimate savings.
  [Exact numeric types](https://www.postgresql.org/docs/16/datatype-numeric.html#DATATYPE-NUMERIC-DECIMAL)
- **Allowed states.** One `confirmd` row fits inside `varchar(12)`. If the
  workflow requires a known set, confirm the meaning of existing outliers
  with the owner. Then consider a check constraint for a stable list or a
  reference table when the list is managed as data. Decide explicitly
  whether a missing state is allowed. [Character types](https://www.postgresql.org/docs/16/datatype-character.html) · [Check constraints](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-CHECK-CONSTRAINTS)
- **Key width and comparisons.** The integer takes four bytes and the
  bigint takes eight in this scalar test. The receipt uses a bigint index
  with an integer parameter. Applying a `numeric` cast to the indexed
  column produces a sequential scan in the fixture. Inspect the actual
  operators and expressions before attributing a slow key lookup to a
  type mismatch. For the mixed-width berth reference, assess key growth,
  dependent foreign keys, client parameter types, whole-index size, and
  the rewrite and lock costs before changing either side.
  [Integer types](https://www.postgresql.org/docs/16/datatype-numeric.html#DATATYPE-INT) · [Operator families](https://www.postgresql.org/docs/16/indexes-opclass.html)

Close the audit with the before and after evidence, observed maintenance
state, and outstanding checks. In this example, the shared index passes
the fixture's plan and result checks. Live latency and write overhead
remain rollout checks. The state typo is a separate data-quality finding
that needs an owner before editing historical visits.

## Self-check

Suppose a peak-season fees request scans a berth's full history after the
change. Its result is correct, but timing still misses the target. What
would you measure before adding a covering index, and which workload
checks would you repeat?

<details>
<summary>Check your reasoning</summary>

Measure the share of rows and heap pages visited, which work reads the
fee column, and whether visibility allows heap fetches to fall with a
covering path. Compare repeated timings and page accesses for typical and
peak requests. Recheck latest visits, receipt lookups, fee totals, and
write cost so that a second index earns its place across the workload.

</details>
