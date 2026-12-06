# 11. Lock contention and concurrent work queues

A digital archive has several reviewers checking newly scanned maps. Two
reviewers opening the same map would duplicate work. If both wait for the
oldest map while other maps are ready, adding reviewers may leave throughput
unchanged.

By the end of this chapter, you should be able to find the transaction
blocking a worker, show how skipping a locked row changes which work a
second worker can pick, and explain what remains recoverable after a crash.
The example builds on [snapshots and row visibility](04-covering-indexes-and-visibility.md#snapshots-and-the-visibility-map).

## Run three sessions

Start a disposable PostgreSQL 16 container. Wait for `pg_isready` to report
that the server is accepting connections. Open the `psql` command below in
three terminals and label them A, B, and Observer. Run each block in the
named terminal. Keep the Observer in `psql`'s default autocommit mode so
each inspection takes a fresh view of activity. The results below were
observed on PostgreSQL 16.10.

```sh
docker run --rm -d --name sql02-lock-example -e POSTGRES_PASSWORD=lecture-local postgres:16
docker exec sql02-lock-example pg_isready -h 127.0.0.1
docker exec -it sql02-lock-example psql -X -U postgres -v ON_ERROR_STOP=1
```

In Observer, create a shared table with three maps awaiting review.

```sql
CREATE TABLE map_review (
    map_id integer PRIMARY KEY,
    checked boolean NOT NULL DEFAULT false
);

INSERT INTO map_review (map_id) VALUES (101), (102), (103);
```

## Snapshots and conflicting row locks

At `READ COMMITTED`, an ordinary `SELECT` sees committed data as of the
start of the statement and sees earlier changes made by its own transaction.
A row can be visible to an ordinary reader while another transaction holds
a row lock on it. `SELECT FOR UPDATE` requests a row lock that makes
concurrent transactions wait if they request a conflicting lock on the same
row. In this example the lock lasts until commit or rollback.
[PostgreSQL 16 Read Committed](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED) · [Row-level locks](https://www.postgresql.org/docs/16/explicit-locking.html#LOCKING-ROWS)

In A, start a transaction, lock the first unchecked map, and mark it
checked. Leave the transaction open after the update. The locking read
returns `101`.

```sql
SET application_name = 'archive_worker_a';
BEGIN ISOLATION LEVEL READ COMMITTED;

SELECT map_id
FROM map_review
WHERE NOT checked
ORDER BY map_id
LIMIT 1
FOR UPDATE;

UPDATE map_review SET checked = true WHERE map_id = 101;
```

In B, start a transaction and read the same table with an ordinary
`SELECT`. Its result is `101, 102, 103` because A's update is uncommitted.

```sql
SET application_name = 'archive_worker_b';
BEGIN ISOLATION LEVEL READ COMMITTED;

SELECT map_id FROM map_review WHERE NOT checked ORDER BY map_id;
```

Now run the locking read in B. B attempts to lock `101` and waits even
though maps `102` and `103` are available. Switch to Observer while B's
prompt is still waiting.

```sql
SELECT map_id
FROM map_review
WHERE NOT checked
ORDER BY map_id
LIMIT 1
FOR UPDATE;
```

## Find the blocking transaction

Use `pg_stat_activity` for the server's current activity and wait type.
Call `pg_blocking_pids()` for the waiting session and use the returned PIDs
to identify its blockers. The result can include holders of conflicting
locks and sessions ahead of the caller in a lock queue.
[PostgreSQL 16 activity view](https://www.postgresql.org/docs/16/monitoring-stats.html#MONITORING-PG-STAT-ACTIVITY-VIEW) · [Session information functions](https://www.postgresql.org/docs/16/functions-info.html#FUNCTIONS-INFO-SESSION-TABLE)

In Observer, run the following queries while B is waiting.

```sql
SELECT waiter.application_name AS waiter,
       waiter.state AS waiter_state,
       waiter.wait_event_type,
       waiter.wait_event,
       blocker.application_name AS blocker,
       blocker.state AS blocker_state
FROM pg_stat_activity AS waiter
CROSS JOIN LATERAL unnest(pg_blocking_pids(waiter.pid)) AS blocked_by(pid)
JOIN pg_stat_activity AS blocker ON blocker.pid = blocked_by.pid
WHERE waiter.datname = current_database()
  AND waiter.application_name = 'archive_worker_b';
```

| waiter | waiter_state | wait_event_type | wait_event | blocker | blocker_state |
| --- | --- | --- | --- | --- | --- |
| archive_worker_b | active | Lock | transactionid | archive_worker_a | idle in transaction |

The waiter is active because its statement is still running. The wait
event shows why the statement has made no progress. A is idle between
statements and still holds its lock because the transaction remains open.

```sql
SELECT activity.application_name, held.locktype, held.mode, held.granted
FROM pg_locks AS held
JOIN pg_stat_activity AS activity USING (pid)
WHERE activity.datname = current_database()
  AND activity.application_name = 'archive_worker_b'
  AND NOT held.granted;
```

| application_name | locktype | mode | granted |
| --- | --- | --- | --- |
| archive_worker_b | transactionid | ShareLock | f |

`pg_locks` reports the lock request. Here B is waiting for the transaction
that holds the row lock to finish. Held row locks typically do not appear
individually in `pg_locks`. Use `pg_blocking_pids()` to identify the
blocking transaction and the active statements to establish which row the
example is contending for. [PostgreSQL 16 lock view](https://www.postgresql.org/docs/16/view-pg-locks.html)

In A, roll back the change and release the lock.

```sql
ROLLBACK;
```

B's pending statement now returns `101`, which is unchecked again. In B,
roll back as well so the next run begins with no locks held by either worker.

```sql
ROLLBACK;
```

If A had committed its update while B waited, B's locking read would have
rechecked its predicate using the new row version. Map `101` would no longer
match because it was checked. [PostgreSQL 16 Read Committed](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED)

## Take other work with SKIP LOCKED

In A, lock map `101` and mark it checked again. Leave its transaction open.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SELECT map_id FROM map_review WHERE map_id = 101 FOR UPDATE;
UPDATE map_review SET checked = true WHERE map_id = 101;
```

In B, use `SKIP LOCKED` with the locking read. It skips map `101` and locks
map `102` while A's transaction is open. The result is `102`. Keep B's
transaction open.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;

SELECT map_id
FROM map_review
WHERE NOT checked
ORDER BY map_id
LIMIT 1
FOR UPDATE SKIP LOCKED;
```

In A, commit the completed review.

```sql
COMMIT;
```

In B, run a fresh read and then roll back. The read returns `102, 103`.
It sees A's committed change even though B's transaction started earlier.
B's rollback releases its lock on `102`.

```sql
SELECT map_id FROM map_review WHERE NOT checked ORDER BY map_id;
ROLLBACK;
```

In Observer, confirm that a new transaction can take `102`.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;

SELECT map_id
FROM map_review
WHERE NOT checked
ORDER BY map_id
LIMIT 1
FOR UPDATE SKIP LOCKED;

ROLLBACK;
```

The two workers reached different maps during the same interval. If record
locks were the throughput bottleneck, this allows useful work to overlap.
`ORDER BY` still controls the order of the candidates examined, but an
older locked row can be processed after a newer row. A short or empty
result can mean eligible rows are currently locked. Table-level conflicts
can still block, including an exclusive lock taken for some schema changes.
[PostgreSQL 16 locking clause](https://www.postgresql.org/docs/16/sql-select.html#SQL-FOR-UPDATE-SHARE)

Compare the two approaches with the same backlog, worker count, and work per
item. Measure committed completions per unit of time, claim latency, and the
age of the oldest waiting item. A higher completion rate can coexist with a
long delay on an item that is repeatedly skipped.

## Recover jobs and reason about side effects

A row lock protects a decision while its transaction stays open. The
rollback above releases the row for another attempt. A worker that only
needs to change database state can make the result and the completed flag
part of one transaction so they commit or roll back together.

Work that involves a slow external service needs a durable record of
ownership if the claim transaction commits before the work finishes. One
design uses a lease with an expiry and an attempt identifier. Commit the
lease before making the call, recover expired leases, and verify the attempt
identifier when recording completion so that a late worker cannot overwrite
a later owner's result. If a worker eventually becomes available and the
recovery process keeps retrying eligible work, each job can receive at least
one attempt, and some jobs may receive several.

Suppose an archive worker sends a publication request, the external service
accepts it, and the worker crashes before recording success. A retry can
send the request again, because PostgreSQL cannot roll back the external
operation. If the service supports deduplication, use an idempotency key
that identifies the publication operation and remains stable across
attempts. Give each new lease its own attempt identifier. The two identifiers
protect different parts of the workflow. [Making retries safe with idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)

## Self-check

All three maps match a fresh snapshot, but two other transactions hold row
locks on maps `101` and `102`. A worker requests up to two maps with
`SKIP LOCKED`. How many can it lock? If no worker changes map `101` and that
lock is released, could a later claim find it again?

<details>
<summary>Check your reasoning</summary>

It can lock map `103`, so it returns one row. When the lock on `101` is
released, the map remains eligible and a later claim can pick it.

</details>

Exit all three `psql` sessions. Stop the disposable server when finished.

```sh
docker stop sql02-lock-example
```
