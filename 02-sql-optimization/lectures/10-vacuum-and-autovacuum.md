# 10. Diagnosing vacuum debt

A spectrometer archive deletes old sample annotations. The number of rows
falls, but the table still occupies the same space. During the next import,
the archive can reuse much of that space. If the dataset has permanently
shrunk, an operator may instead need to return space to the filesystem.
Those decisions require different measurements.

By the end of this chapter, you should be able to measure dead versions and
reusable space, decide when a rewrite is worth its lock and disk costs,
and identify why routine maintenance falls behind. Review the
[visibility map](04-covering-indexes-and-visibility.md#snapshots-and-the-visibility-map),
[planner statistics](06-selectivity-and-planner-statistics.md#inspect-single-column-statistics),
and [partition routing](09-range-partitioning.md#route-rows-with-half-open-bounds)
as needed.

## Set up the archive

Use a disposable PostgreSQL 16 instance with a role allowed to install
`pgstattuple`. The examples were run on PostgreSQL 16.10. Wait until
`pg_isready` reports that the server accepts connections. Run all SQL in
one `psql` session with autocommit enabled. Both forms of `VACUUM` must
run as standalone statements outside a transaction block. The temporary
tables disappear when you exit the session. [PostgreSQL 16 `VACUUM`](https://www.postgresql.org/docs/16/sql-vacuum.html)

```sh
docker run --rm -d --name sql02-vacuum-example -e POSTGRES_PASSWORD=lecture-local postgres:16
docker exec sql02-vacuum-example pg_isready -h 127.0.0.1
docker exec -it sql02-vacuum-example psql -X -U postgres -v ON_ERROR_STOP=1
```

```sql
CREATE EXTENSION IF NOT EXISTS pgstattuple;

CREATE TEMP TABLE spectrum_sample (
    sample_id bigint PRIMARY KEY,
    notes text NOT NULL
);

INSERT INTO spectrum_sample
SELECT n, repeat('s', 240)
FROM generate_series(1, 16000) AS ids(n);

DELETE FROM spectrum_sample WHERE sample_id % 4 <> 0;
```

This deletes 12,000 rows and leaves 4,000, with survivors spread through
the heap. Under MVCC, deleted and superseded versions can remain on heap
pages. PostgreSQL can reclaim their space when no transaction can still
need those versions. The free space left behind belongs to the heap and
can hold future inserts or updates. The heap file stays allocated unless
PostgreSQL truncates empty pages off its end or rewrites the relation into
a smaller file. [Recovering disk space](https://www.postgresql.org/docs/16/routine-vacuuming.html#VACUUM-FOR-SPACE-RECOVERY)

## Inspect estimates and measure the heap

Use `pg_stat_user_tables` to screen a workload. Its `n_live_tup` and
`n_dead_tup` fields are estimates. Check `last_vacuum`, `last_autovacuum`,
`last_analyze`, and `last_autoanalyze` for recent maintenance. Statistics
accumulate asynchronously and a transaction can reuse a cached view of the
counters. In this fixture `pg_stat_force_next_flush()` makes the session
publish its pending counters at the next opportunity before the read.
[PostgreSQL 16 cumulative statistics](https://www.postgresql.org/docs/16/monitoring-stats.html)

```sql
SELECT pg_stat_force_next_flush();

SELECT n_live_tup, n_dead_tup
FROM pg_stat_user_tables
WHERE relid = 'spectrum_sample'::regclass;
```

When a decision needs measured heap occupancy, `pgstattuple` scans the
relation and counts live versions, dead versions, and currently free
bytes on the pages it reads. On a quiet table it gives a direct count.
Concurrent writers can change later pages during the scan, so the report
can combine observations from different instants. Reading every page can
take substantial time and I/O on a large heap. `pgstattuple_approx` tries
to skip all-visible pages, reports exact dead-tuple statistics according to
the extension's visibility test, and estimates live space and free space.
The `pg_stat_scan_tables` role has permission to execute these functions
by default. [PostgreSQL 16 `pgstattuple`](https://www.postgresql.org/docs/16/pgstattuple.html)

Create a view that runs the scan each time. `heap_bytes` describes the main
heap file. `total_bytes` also includes indexes, auxiliary relation forks,
and TOAST storage when present. The counts and free bytes are heap
observations. Heap page headers, row pointers, and alignment also consume
space. [Database object size functions](https://www.postgresql.org/docs/16/functions-admin.html#FUNCTIONS-ADMIN-DBSIZE)

```sql
CREATE TEMP VIEW sample_space AS
SELECT table_len AS heap_bytes,
       pg_total_relation_size('spectrum_sample') AS total_bytes,
       tuple_count AS live_versions,
       dead_tuple_count AS dead_versions,
       free_space AS free_bytes
FROM pgstattuple('spectrum_sample'::regclass);

SELECT * FROM sample_space;
```

## Compare vacuum with a rewrite

Start with ordinary vacuum on the fixture. `TRUNCATE FALSE` keeps tail
truncation out of the comparison. By default, regular vacuum can try to
trim entirely empty pages from the end of a heap if it can obtain the
exclusive lock for that step. [PostgreSQL 16 `VACUUM` options](https://www.postgresql.org/docs/16/sql-vacuum.html)

```sql
VACUUM (TRUNCATE FALSE) spectrum_sample;
SELECT * FROM sample_space;
```

Now rewrite the same temporary table. The `ANALYZE` option also refreshes
the planner's column statistics. [PostgreSQL 16 `ANALYZE`](https://www.postgresql.org/docs/16/sql-analyze.html)

```sql
VACUUM (FULL, ANALYZE) spectrum_sample;
SELECT * FROM sample_space;
```

One run produced these measurements. Page layout and allocation can affect
the byte counts.

```text
Phase                    Heap bytes  Total bytes  Live versions  Dead versions  Free bytes
After DELETE                4685824      5095424           4000          12000      125808
After VACUUM                4685824      5103616           4000              0     3485808
After VACUUM FULL           1171456      1286144           4000              0       31452
```

Ordinary vacuum cleared the dead versions and exposed about 3.5 MB of
reusable heap space. The main heap stayed the same size. Auxiliary
storage can change independently of the heap, as the total in this run
shows. The rewrite packed the survivors into a much smaller heap and
rebuilt the index. The archive now occupies less disk space and has less
space immediately available for a new import.

On an active table, ordinary vacuum takes `SHARE UPDATE EXCLUSIVE`, which
allows normal reads and writes and conflicts with some schema or maintenance
operations. `VACUUM FULL` takes `ACCESS EXCLUSIVE`, which also blocks plain
reads. During the rewrite, the replacement table and indexes need disk
space while the old copies still exist. If the table will grow back, keep
the reusable space and let routine vacuum maintain it. Consider the
rewrite when the reduction is lasting, releasing disk space matters, and
there is time and free disk for the operation. [Table-level locks](https://www.postgresql.org/docs/16/explicit-locking.html#LOCKING-TABLES) · [Rewrite costs](https://www.postgresql.org/docs/16/routine-vacuuming.html#VACUUM-FOR-SPACE-RECOVERY)

## Find why cleanup falls behind

For a regular table in PostgreSQL 16, autovacuum uses a modification
threshold based on `pg_class.reltuples`, the estimated row count.

```text
vacuum threshold  = autovacuum_vacuum_threshold + autovacuum_vacuum_scale_factor * reltuples
analyze threshold = autovacuum_analyze_threshold + autovacuum_analyze_scale_factor * reltuples
```

The vacuum threshold is compared with the number of tuples made obsolete
since the last vacuum. Autoanalyze counts inserts, updates, and deletes
since the last analyze. The vacuum threshold for a table estimated at ten
million rows is 2,000,050 obsolete tuples with a base of 50 and a scale
factor of 0.2. With a scale factor of 0.02 it is 200,050. Changing the
factor changes when the table becomes eligible. Workers can still be busy
elsewhere, and a worker may need longer than the interval between bursts
of changes. PostgreSQL also has insert-triggered vacuum and vacuum runs
that prevent transaction ID wraparound. [Autovacuum thresholds](https://www.postgresql.org/docs/16/routine-vacuuming.html#AUTOVACUUM) · [Autovacuum settings](https://www.postgresql.org/docs/16/runtime-config-autovacuum.html)

Start by comparing the rate of modification, the effective per-table
settings, and the timestamps for completed maintenance. Use
`pg_stat_progress_vacuum` to see a regular vacuum in progress. A vacuum
can finish while old versions remain because a transaction may still read
them. Check `pg_stat_activity.xact_start` and `backend_xmin` for sessions
holding an old snapshot, and consider prepared transactions and replication
slots if application sessions fail to explain the observed horizon.
Resolve whichever dependency is keeping the versions visible before
repeating cleanup. A long-running `REPEATABLE READ` reader can hold its
snapshot even after its query has finished and the connection is waiting
for the next statement. When nothing pins the versions, vacuum can reclaim
space and update the visibility map. More all-visible pages can reduce the
heap fetches in a covering index plan. [Vacuum progress](https://www.postgresql.org/docs/16/progress-reporting.html#VACUUM-PROGRESS-REPORTING) · [Session activity](https://www.postgresql.org/docs/16/monitoring-stats.html#PG-STAT-ACTIVITY-VIEW) · [Visibility map maintenance](https://www.postgresql.org/docs/16/routine-vacuuming.html#VACUUM-FOR-VISIBILITY-MAP)

## Maintain partitions and parent statistics

In PostgreSQL 16, leaf partitions store rows and receive autovacuum like
ordinary tables. Check the hot leaves individually. A cold leaf can have
a different modification rate, maintenance history, and amount of free
heap space. A declaratively partitioned parent has no heap of its own.
Autovacuum skips the parent, so maintain its inherited planner statistics
with `ANALYZE` when the overall distribution changes, such as after loading
or replacing a large partition. A manual `ANALYZE` of the parent updates
parent and partition statistics. [Vacuuming partitioned tables](https://www.postgresql.org/docs/16/routine-vacuuming.html#AUTOVACUUM) · [Analyzing partitioned tables](https://www.postgresql.org/docs/16/sql-analyze.html)

The archive also summarizes outcomes by month. Inspect the statistics
for the outcome column after analyzing the leaves and again after
analyzing the parent. These temporary tables let the commands control
when statistics appear.

```sql
CREATE TEMP TABLE spectrum_summary (
    observed_on date NOT NULL,
    outcome text NOT NULL
) PARTITION BY RANGE (observed_on);

CREATE TEMP TABLE spectrum_summary_jan PARTITION OF spectrum_summary
FOR VALUES FROM ('2026-01-01') TO ('2026-02-01');

CREATE TEMP TABLE spectrum_summary_feb PARTITION OF spectrum_summary
FOR VALUES FROM ('2026-02-01') TO ('2026-03-01');

INSERT INTO spectrum_summary
SELECT DATE '2026-01-30' + n % 4,
       CASE WHEN n % 3 = 0 THEN 'flagged' ELSE 'verified' END
FROM generate_series(1, 120) AS ids(n);

ANALYZE spectrum_summary_jan, spectrum_summary_feb;

CREATE TEMP VIEW outcome_statistics AS
SELECT p.tablename, p.inherited
FROM pg_stats AS p
WHERE p.schemaname = pg_my_temp_schema()::regnamespace::text
  AND p.tablename IN (
      'spectrum_summary', 'spectrum_summary_jan', 'spectrum_summary_feb'
  )
  AND p.attname = 'outcome';

SELECT * FROM outcome_statistics ORDER BY tablename;

ANALYZE spectrum_summary;

SELECT * FROM outcome_statistics ORDER BY tablename;
```

```text
After ANALYZE on the leaves         After ANALYZE on the parent
tablename             inherited    tablename             inherited
spectrum_summary_feb  f            spectrum_summary      t
spectrum_summary_jan  f            spectrum_summary_feb  f
                                   spectrum_summary_jan  f
```

The parent entry with `inherited = t` describes the column across its
descendants. The leaf entries describe their local rows.
[Planner statistics](https://www.postgresql.org/docs/16/planner-stats.html)

Exit `psql` and stop the disposable instance when finished.

```sh
docker stop sql02-vacuum-example
```

## Self-check

A table's dead-version estimate falls after vacuum, its heap file size
stays steady, and the next import will use the same amount of space as
the deleted data. Would a rewrite help? A month later, the live version
count remains low but the newest partition keeps accumulating dead
versions despite completed vacuum runs. What evidence would you inspect?

<details>
<summary>Check your reasoning</summary>

The next import can reuse the free space, so a rewrite would pay lock and
I/O costs for a temporary disk saving. Inspect the busy leaf's modification
rate, vacuum history, and effective autovacuum settings. Check the cleanup
horizon for transactions or other dependencies that still need old
versions. Confirm suspected heap occupancy with a page-level measurement
if the operational decision warrants the scan.

</details>
