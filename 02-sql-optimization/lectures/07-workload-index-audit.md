# 07. Designing and auditing indexes for a workload

A wind farm operator tracks inspection schedules. The coordinator opens a
turbine's inspection, lists the next checks for a farm, and searches by
inspector name. Field crews add checks and mark them complete. Every index
should have a documented role in this workload. A role can come from a
query, an integrity constraint, or maintenance work such as a foreign-key
check during a deletion.

By the end of the chapter, you should be able to identify indexes with
overlapping roles, measure the cost of retaining them, and test a change
against a documented workload.

## Inventory queries and constraints

Use a disposable PostgreSQL 16 database and run the SQL blocks in order in
one `psql` session. The example uses a temporary inspection table. Later you
will compare two regular tables inside a transaction to measure WAL. Each
farm has 1,000 checks and 50 are pending. [Connecting with `psql`](01-reading-query-plans.md#set-up-the-example)

```sql
CREATE TEMP TABLE turbine_check (
    check_id bigint PRIMARY KEY,
    farm_id integer NOT NULL,
    due_on date NOT NULL,
    completed boolean NOT NULL,
    inspector text NOT NULL
);

INSERT INTO turbine_check
SELECT n,
       (n - 1) % 40 + 1,
       DATE '2025-01-01' + ((n - 1) / 40) % 365,
       ((n - 1) / 40) % 20 <> 0,
       'Inspector-' || ((n - 1) % 253)
FROM generate_series(1, 40000) AS g(n);

CREATE INDEX turbine_check_farm_idx ON turbine_check (farm_id);
CREATE INDEX turbine_check_farm_due_idx
    ON turbine_check (farm_id, due_on, check_id);
CREATE INDEX turbine_check_pending_idx
    ON turbine_check (farm_id, due_on, check_id) WHERE NOT completed;
ANALYZE turbine_check;

SELECT i.indexrelid::regclass AS index_name,
       c.conname AS enforced_constraint,
       pg_relation_size(i.indexrelid) / 1024 AS kib
FROM pg_index AS i
LEFT JOIN pg_constraint AS c
    ON c.conindid = i.indexrelid AND c.contype IN ('p', 'u', 'x')
WHERE i.indrelid = 'turbine_check'::regclass
ORDER BY i.indexrelid::regclass::text;
```

The inventory shows four indexes. `turbine_check_pkey` backs the primary
key, so a separate path that can look up `check_id` would still leave a
constraint to enforce. In an audit, use `pg_indexes.indexdef` to get the
full definitions. Inspect uniqueness, keys, `INCLUDE` columns, predicates,
operator classes, collations, and ordering. Check dependencies and index
validity in the catalogs before deciding what can be dropped.
[Index definitions](https://www.postgresql.org/docs/16/view-pg-indexes.html) · [`pg_index`](https://www.postgresql.org/docs/16/catalog-pg-index.html) · [Constraint indexes](https://www.postgresql.org/docs/16/catalog-pg-constraint.html) · [Foreign keys](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-FK)

For each query, record the predicates, order, projection, and representative
parameters. Add the schedule and frequency of reports, any latency targets,
and which write paths maintain each index. The four prepared statements
below represent this example's read workload. The crewmember write workload
inserts new checks and marks pending checks complete.

```sql
PREPARE check_detail(bigint) AS
SELECT check_id, inspector FROM turbine_check WHERE check_id = $1;

PREPARE check_schedule(integer) AS
SELECT check_id, due_on FROM turbine_check
WHERE farm_id = $1 ORDER BY due_on, check_id LIMIT 3;

PREPARE check_pending(integer) AS
SELECT check_id, due_on FROM turbine_check
WHERE farm_id = $1 AND NOT completed
ORDER BY due_on, check_id LIMIT 3;

PREPARE check_inspector(text) AS
SELECT count(*) FROM turbine_check WHERE lower(inspector) = $1;

EXECUTE check_detail(27);
EXECUTE check_schedule(9);
EXECUTE check_pending(9);
EXECUTE check_inspector('inspector-27');
```

| Statement | Result in the example |
| --- | --- |
| `check_detail` | Check 27, assigned to `Inspector-26` |
| `check_schedule` | Check IDs 9, 14609, 29209 in that order |
| `check_pending` | Check IDs 9, 29609, 15209 in that order |
| `check_inspector` | 158 checks |

## Prove that a partial index applies

The pending index contains the 2,000 checks where `NOT completed` holds.
The planner can consider it when the query predicate implies that same
condition. In `check_pending`, the farm is a parameter and the pending
condition is fixed, so the implication holds for every parameter value.
A generic plan for `completed = $2` must serve both boolean values. A
custom plan for an execution with `false` can use that value in planning.
[Partial-index predicates](https://www.postgresql.org/docs/16/indexes-partial.html) · [Generic and custom plans](https://www.postgresql.org/docs/16/sql-prepare.html)

```sql
PREPARE check_by_state(integer, boolean) AS
SELECT check_id, due_on FROM turbine_check
WHERE farm_id = $1 AND completed = $2
ORDER BY due_on, check_id LIMIT 3;

BEGIN;
SET LOCAL plan_cache_mode = force_custom_plan;
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_by_state(9, false);
SET LOCAL plan_cache_mode = force_generic_plan;
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_by_state(9, false);
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_pending(9);
ROLLBACK;
DEALLOCATE check_by_state;
```

On PostgreSQL 16.10 the custom execution and the generic `check_pending`
used `turbine_check_pending_idx`. The generic `check_by_state` used
`turbine_check_farm_due_idx` and had a `Filter` for `completed = $2`.
It discarded 44 completed checks on the way to the same three rows.
The local settings expose the two planning cases. During an audit, check
plans under the application connection's actual preparation mode and
parameters.

## Match expressions and operators

PostgreSQL needs an index key, an operator supported by the index's
operator family, and a compatible comparison. The expression used for
the inspector search is `lower(inspector)`. A B-tree on that expression
can support this equality. It also has to maintain the indexed value
when the relevant data changes. [Expression indexes](https://www.postgresql.org/docs/16/indexes-expressional.html) · [Operator classes and families](https://www.postgresql.org/docs/16/indexes-opclass.html)

```sql
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_inspector('inspector-27');
CREATE INDEX turbine_check_inspector_idx ON turbine_check (lower(inspector));
ANALYZE turbine_check;
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_inspector('inspector-27');

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT check_id, inspector FROM turbine_check WHERE check_id::text = '27';
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_detail(27);
```

The inspector count still reads 158 matching rows. It now uses a bitmap
scan with `Index Cond: (lower(inspector) = 'inspector-27'::text)`. The
`check_id::text` comparison uses a sequential scan with a filter. The
typed detail lookup uses the primary-key index with `Index Cond: (check_id
= '27'::bigint)`. Inspect how the operator and casts apply before
changing the query, because text equality can have different semantics
from equality on the original type. PostgreSQL also has operator families
that support suitable comparisons across types.
[Operator type resolution](https://www.postgresql.org/docs/16/typeconv-oper.html) · [B-tree operator families](https://www.postgresql.org/docs/16/btree-behavior.html)

## Interpret usage and measure write cost

`pg_stat_user_indexes` gives useful observations for the server and the
period represented by its cumulative statistics. Take at least two
snapshots over a representative window, check for resets, and use the
counts alongside application workload and constraints. Include infrequent
reports and check read-serving replicas separately where applicable.
Counters can lag and can be cached within a transaction. An `idx_scan`
of zero supplies evidence about the observed window. It leaves open
whether an index enforces a constraint or serves a query outside that
window. A single statement can also start many index scans, as in a
parameterized join. [Cumulative statistics](https://www.postgresql.org/docs/16/monitoring-stats.html) · [Index statistics](https://www.postgresql.org/docs/16/monitoring-stats.html#MONITORING-PG-STAT-ALL-INDEXES-VIEW)

```sql
SELECT indexrelname, idx_scan
FROM pg_stat_user_indexes
WHERE relid = 'turbine_check'::regclass
ORDER BY indexrelname;
```

To isolate part of the write cost, insert the same 4,000 rows into two
new regular tables. Both have a primary key. The second table also has
an index on `farm_id`. Use `EXPLAIN` to compare the WAL written by
the two inserts, then compare index size. `ROLLBACK` removes the scratch
tables and inserted rows. The statements still write WAL during the
experiment. [PostgreSQL 16 `EXPLAIN`](https://www.postgresql.org/docs/16/sql-explain.html) · [Relation size functions](https://www.postgresql.org/docs/16/functions-admin.html#FUNCTIONS-ADMIN-DBSIZE)

```sql
BEGIN;

CREATE TABLE turbine_write_one (check_id integer PRIMARY KEY, farm_id integer NOT NULL);
CREATE TABLE turbine_write_two (LIKE turbine_write_one INCLUDING ALL);
CREATE INDEX turbine_write_two_farm_idx ON turbine_write_two (farm_id);

EXPLAIN (ANALYZE, BUFFERS, WAL, TIMING OFF, SUMMARY OFF)
INSERT INTO turbine_write_one
SELECT n, n % 40 + 1 FROM generate_series(1, 4000) AS g(n);

EXPLAIN (ANALYZE, BUFFERS, WAL, TIMING OFF, SUMMARY OFF)
INSERT INTO turbine_write_two
SELECT n, n % 40 + 1 FROM generate_series(1, 4000) AS g(n);

SELECT pg_indexes_size('turbine_write_one') / 1024 AS one_index_kib,
       pg_indexes_size('turbine_write_two') / 1024 AS two_indexes_kib;

ROLLBACK;
```

| Insert path | WAL records in one run | Total index size |
| --- | ---: | ---: |
| Primary key | 8,011 | 104 KiB |
| Primary key and farm index | 12,077 | 160 KiB |

Compare the `WAL` counters at the insert nodes. This isolates one cost of
an added B-tree for this insert pattern. Estimate the impact on production
using its actual mixture of inserts, updates, and deletes, since the
pattern of keys, indexed expression changes, and page state influence
the observed cost.

## Validate a candidate removal

The first key of `turbine_check_farm_due_idx` is `farm_id`, so it can
serve a farm equality and the schedule's ordering. That makes the
single-column farm index a candidate for removal. A narrower index can
still be faster for some workloads, and a shared prefix says little about
required suffix order, predicates, or uniqueness. The pending index has
the same keys as the schedule index but covers a different population.
Keep that distinction in the inventory. [Composite B-tree scan bounds](02-table-scans-and-btree.md#composite-b-tree-scan-bounds)

Capture the four baseline plans, remove the candidate inside a scratch
transaction, and replay the same statements and parameters. Use the same
plan mode on both sides of this trial. Compare the rows and the work done
on each path. The deterministic results should match the first execution
table, including schedule order.

```sql
BEGIN;
SET LOCAL plan_cache_mode = force_custom_plan;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_detail(27);
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_schedule(9);
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_pending(9);
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_inspector('inspector-27');

DROP INDEX turbine_check_farm_idx;

EXECUTE check_detail(27);
EXECUTE check_schedule(9);
EXECUTE check_pending(9);
EXECUTE check_inspector('inspector-27');

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_detail(27);
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_schedule(9);
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_pending(9);
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) EXECUTE check_inspector('inspector-27');
ROLLBACK;

SELECT to_regclass('turbine_check_farm_idx') AS restored_index;
```

The plans retained the primary-key, schedule, pending, and inspector
index paths for the four statements. `ROLLBACK` restored the candidate.
For a production change, include workload variants, lock and build costs,
and the original index definition in the change plan. `DROP INDEX
CONCURRENTLY` has restrictions, including use outside a transaction block
and a single index per command. Once committed, restoring the access path
requires a build. Agree on the regression conditions that justify that
build before removing the index. [PostgreSQL 16 `DROP INDEX`](https://www.postgresql.org/docs/16/sql-dropindex.html) · [Building indexes concurrently](https://www.postgresql.org/docs/16/sql-createindex.html#SQL-CREATEINDEX-CONCURRENTLY)

## Self-check

An index on `(farm_id)` has no observed scans for a day. A larger index on
`(farm_id, due_on)` contains only pending checks. A weekly report reads
both pending and completed checks for one farm. What would you verify
before removing the first index?

<details>
<summary>Check your reasoning</summary>

Include the weekly report in the observation window and test its actual
parameters. The report includes completed checks, so its condition alone
cannot imply the partial-index predicate. Check what full-table access
path would serve it, compare its measured work after a trial removal, and
check the candidate's dependencies before deciding.

</details>
