# 08. Row locks, lock order, and deadlocks

An archive logs maintenance passes for its film scanners. Recording a pass
involves the scanner and its calibration station. If workers start by
claiming different resources, each can end up waiting for the other to
release the resource it already holds.

By the end of this chapter, you should be able to tell a one-way lock wait
from a deadlock, find the blocking session, and choose a lock order that
allows both transactions in the example to finish.
[Transaction boundaries](03-transaction-boundaries.md#choose-the-transaction-boundary) · [MVCC snapshots](07-mvcc-and-isolation.md#what-a-snapshot-controls)

## Prepare three sessions

Use the [lecture setup](../Lectures.md#run-the-lecture-examples) and open
three independent `psql` sessions. Label them A, B, and Observer. Keep
psql's default autocommit setting and leave Observer outside an explicit
transaction. Run each block in the named session. Whenever a query waits,
leave that terminal alone and switch to the next named session.

In A, set the following session options.

```sql
SET application_name = 'lecture03_08_a';
SET lock_timeout = '60s';
SET statement_timeout = '75s';
SET deadlock_timeout = '8s';
```

In B, use the same timings with its own application name.

```sql
SET application_name = 'lecture03_08_b';
SET lock_timeout = '60s';
SET statement_timeout = '75s';
SET deadlock_timeout = '8s';
```

The first two timeouts bound a lock acquisition and a whole statement,
respectively. The third gives you time to observe a cycle before PostgreSQL
checks for a deadlock. The module's local database role can set it for this
session. If a timeout interrupts a phase, roll back any open transaction in
both workers, run the cleanup, and start again from setup.
[PostgreSQL 16 statement and lock timeouts](https://www.postgresql.org/docs/16/runtime-config-client.html#GUC-STATEMENT-TIMEOUT) · [Deadlock timeout](https://www.postgresql.org/docs/16/runtime-config-locks.html#GUC-DEADLOCK-TIMEOUT)

In Observer, create the two resource records. Only the scanner stores a
count of completed inspections.

```sql
CREATE SCHEMA lecture03_08;
CREATE TABLE lecture03_08.scanner (
    scanner_id integer PRIMARY KEY,
    inspections integer NOT NULL
);
CREATE TABLE lecture03_08.calibration_station (
    station_id integer PRIMARY KEY
);
INSERT INTO lecture03_08.scanner (scanner_id, inspections) VALUES (7, 0);
INSERT INTO lecture03_08.calibration_station (station_id) VALUES (4);
```

## Lock a row and observe the wait

An `UPDATE` takes a row lock implicitly. A locking read such as
`SELECT ... FOR UPDATE` explicitly asks for a row lock. If the lock modes
conflict, the later request waits. For the top-level transactions in this
example, a row lock is held until the transaction ends. A plain `SELECT`
can still read a version allowed by its snapshot while a writer holds a
row lock. [PostgreSQL 16 row-level locks](https://www.postgresql.org/docs/16/explicit-locking.html#LOCKING-ROWS)

In A, increment the scanner inspection count. The statement returns `1`.
Leave A's transaction open so it holds the row lock.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
UPDATE lecture03_08.scanner
SET inspections = inspections + 1
WHERE scanner_id = 7
RETURNING inspections;
```

In B, lock and read the same scanner in a separate transaction. Its
`SELECT ... FOR UPDATE` waits for A.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SELECT inspections FROM lecture03_08.scanner
WHERE scanner_id = 7 FOR UPDATE;
```

In Observer, use `pg_blocking_pids()` to turn the workers' current waits
into pairs of session names. Keep this query available for the rest of
the chapter.

```sql
SELECT waiter.application_name AS waiting,
       blocker.application_name AS blocking
FROM pg_stat_activity AS waiter
CROSS JOIN LATERAL unnest(pg_blocking_pids(waiter.pid)) AS edge(pid)
JOIN pg_stat_activity AS blocker ON blocker.pid = edge.pid
WHERE waiter.application_name IN ('lecture03_08_a', 'lecture03_08_b')
ORDER BY waiting, blocking;
```

The query shows `lecture03_08_b` waiting for `lecture03_08_a`. A can
still make progress, so the edge `B -> A` describes ordinary blocking.
[PostgreSQL 16 session information functions](https://www.postgresql.org/docs/16/functions-info.html#FUNCTIONS-INFO-SESSION) · [Finding a blocking transaction](../../02-sql-optimization/lectures/11-lock-contention-and-queues.md#find-the-blocking-transaction)

In A, commit.

```sql
COMMIT;
```

B acquires the row lock and reads the committed count `1`. Commit B too.
The observer query then returns no wait between the workers.

```sql
COMMIT;
```

## Create and resolve a deadlock

Start with A acquiring the scanner and B acquiring the calibration
station. In A, increment the counter again and leave the transaction open.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
UPDATE lecture03_08.scanner
SET inspections = inspections + 1
WHERE scanner_id = 7
RETURNING inspections;
```

In B, acquire the station row lock and leave the transaction open.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SELECT station_id FROM lecture03_08.calibration_station
WHERE station_id = 4 FOR UPDATE;
```

In A, request the station. The request waits while A still holds the
scanner. The Observer query now shows the edge `A -> B`.

```sql
SELECT station_id FROM lecture03_08.calibration_station
WHERE station_id = 4 FOR UPDATE;
```

While A is waiting, try to increment the scanner count in B. B waits for
A while holding the station, so there is a cycle `A -> B -> A`.

```sql
UPDATE lecture03_08.scanner
SET inspections = inspections + 1
WHERE scanner_id = 7
RETURNING inspections;
```

Run the Observer query again before the deadlock check if you have time.
While both requests are waiting, it shows one row for each direction.
PostgreSQL detects the cycle and aborts one transaction. Either worker
can be chosen. Its error details list the two processes and identify
their waits. The other worker's pending statement can now finish.
[PostgreSQL 16 deadlocks](https://www.postgresql.org/docs/16/explicit-locking.html#LOCKING-DEADLOCKS)

In the session that reports the error, print the SQLSTATE before issuing
another SQL statement. It should be `40P01` (`deadlock_detected`).
[PostgreSQL 16 error codes](https://www.postgresql.org/docs/16/errcodes-appendix.html)

```text
\echo :SQLSTATE
```

Run this block in both sessions after their statements return. The
aborted session can then start a fresh transaction, and rolling back
the other worker keeps the initial count of `1` for the final run.

```sql
ROLLBACK;
```

## Take locks in a consistent order

Give both workers the same order. Here the scanner comes before the
station. A common order across resource types matters even when a
transaction issues several statements against different tables.

Run this block in A first and leave its transaction open. Then run the
same block in B. B waits at the scanner step before it can lock the
station. Observer again sees only `B -> A`.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SELECT scanner_id FROM lecture03_08.scanner
WHERE scanner_id = 7 FOR UPDATE;
SELECT station_id FROM lecture03_08.calibration_station
WHERE station_id = 4 FOR UPDATE;
```

Run the next block in A. Its inspection count becomes `2`. After A
commits, B can finish acquiring both locks. Run the same block in B.
Its update sees A's committed value and returns `3`.

```sql
UPDATE lecture03_08.scanner
SET inspections = inspections + 1
WHERE scanner_id = 7
RETURNING inspections;
COMMIT;
```

A consistent order prevents the cycle between these two workers and
leaves the usual wait on a shared row. For a write path with more stages,
trace when it actually acquires each lock, including locks taken by
writes. Compare that order with other paths that can touch the same
resources. [PostgreSQL 16 deadlock avoidance](https://www.postgresql.org/docs/16/explicit-locking.html#LOCKING-DEADLOCKS)

## Check the final state and clean up

In Observer, the scanner row should have `scanner_id = 7` and
`inspections = 3`. After checking the row, remove the example and
close the three sessions.

```sql
SELECT scanner_id, inspections FROM lecture03_08.scanner;
```

```sql
DROP TABLE lecture03_08.calibration_station, lecture03_08.scanner;
DROP SCHEMA lecture03_08;
```

## Self-check

1. What could an ordinary `SELECT` see while A's first increment is still
   uncommitted? What makes B's locking read wait?
2. Which row lock does each worker hold when the deadlock forms, and why
   does PostgreSQL need to abort one transaction?
3. If a reporting path starts by locking the station and then updates the
   scanner, what order would it need to share with the maintenance path?
