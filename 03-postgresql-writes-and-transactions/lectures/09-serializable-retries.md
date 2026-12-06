# 09. Serializable isolation and transaction retries

A makerspace has two pickup desks. Staff can close one desk for maintenance
only while the other desk is accepting pickups. Two staff members can each
check the other desk and then change their own. Every row can satisfy its
constraints while the two changes together leave both desks closed.

By the end of this chapter, you should be able to explain this form of
write skew, recognize a PostgreSQL serialization failure, and rerun the
whole decision in a new transaction.

## Reproduce write skew in two sessions

Follow the [lecture setup](../Lectures.md#run-the-lecture-examples) and open
two fresh psql sessions, A and B. Keep their default autocommit setting for
setup and observations outside the explicit transactions. Run this setup in A.

```sql
CREATE SCHEMA lecture03_09;
CREATE TABLE lecture03_09.desk (
    desk_code text PRIMARY KEY,
    accepting boolean NOT NULL
);
INSERT INTO lecture03_09.desk (desk_code, accepting)
VALUES ('east', true), ('west', true);
```

Run `BEGIN` at `REPEATABLE READ` in both sessions. Each transaction will
take a [snapshot on its first query](07-mvcc-and-isolation.md#repeatable-read-keeps-the-first-snapshot).

```sql
BEGIN ISOLATION LEVEL REPEATABLE READ;
```

A operates the east desk and checks whether the west desk can cover it.

```sql
SELECT accepting FROM lecture03_09.desk WHERE desk_code = 'west';
```

B operates the west desk and checks whether the east desk can cover it.
Run this read before either session updates a desk.

```sql
SELECT accepting FROM lecture03_09.desk WHERE desk_code = 'east';
```

Both reads return `t` in psql. Run A's update in A and B's update in B,
keeping both transactions open until the two updates have finished.

```sql
UPDATE lecture03_09.desk SET accepting = false WHERE desk_code = 'east';
```

```sql
UPDATE lecture03_09.desk SET accepting = false WHERE desk_code = 'west';
```

Run `COMMIT` in A, then in B. Under `REPEATABLE READ` both commits succeed.

```sql
COMMIT;
```

Read the committed rows from either session. Both desks are now closed.

```sql
SELECT desk_code, accepting FROM lecture03_09.desk ORDER BY desk_code;
```

| desk_code | accepting |
| --- | --- |
| east | `f` |
| west | `f` |

This is **write skew**. Each transaction made a decision using a condition
on the other row. Their updates targeted different rows, so ordinary
write-write conflict handling let both commit. In a serial execution, A
closing first would cause B to see east closed and keep west open. B closing
first would cause A to keep east open. The observed result is impossible
in either serial order.
[PostgreSQL 16 Repeatable Read](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-REPEATABLE-READ)

## Why Serializable rejects one transaction

Reset both desks to open in A outside an explicit transaction.

```sql
UPDATE lecture03_09.desk SET accepting = true;
```

Begin again in both sessions, this time at `SERIALIZABLE`.

```sql
BEGIN ISOLATION LEVEL SERIALIZABLE;
```

Repeat the same two reads, then the same two updates, then try to commit
A and B. One transaction commits and the other raises SQLSTATE `40001`
(`serialization_failure`). In this sequence you can see B get the error
at `COMMIT`, after both `UPDATE` statements succeeded. The session that
fails can depend on the schedule. Run `\errverbose` after the error. If a
statement fails before `COMMIT`, end its aborted transaction with `ROLLBACK`.
Read the final table from an idle session and check that exactly one desk
is still accepting pickups.

PostgreSQL uses **Serializable Snapshot Isolation** (SSI). It tracks
read/write dependencies between transactions and rejects a transaction
when concurrent activity could produce a result that no serial order would
allow. In this example A read the west row before B changed it, and B read
the east row before A changed it. In a serial history, A's result requires
A before B, and B's result requires B before A. Both requirements cannot
hold in a single serial order.

PostgreSQL uses predicate locks to track what concurrent writes could have
changed in a previous read. These appear as `SIReadLock` in `pg_locks`.
They record dependencies without making writers wait. Ordinary locks still
apply to writes, and [blocking and deadlocks](08-row-locks-and-deadlocks.md#create-and-resolve-a-deadlock)
can occur through those locks. SSI monitoring can reject a transaction when
it detects a combination of dependencies that could cause an anomaly.
Apply the maintenance rule to every transaction that can close a desk. The
serializability guarantee here is about concurrent `SERIALIZABLE`
transactions that each preserve the rule in a serial execution.
[PostgreSQL 16 Serializable isolation](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-SERIALIZABLE)

## Retry the whole transaction

Retry the failed desk operation manually. Start a fresh `SERIALIZABLE`
transaction in the failed session and repeat its read. The other desk now
reads `f`, so leave the local desk open, then commit. A retry repeats the
operation's reads and decisions. The decision on this attempt is to leave
the database as it is. Replaying the first attempt's `UPDATE` with its old
decision would close the last open desk.

For application code, give each attempt ownership of its own transaction.
The retry handler must surround the entire transaction context so it catches
`40001` from a statement or from the `COMMIT` on context exit. A normal return
from the operation body is still provisional until the context commits.
Handle only the expected retry class in this wrapper and let other errors
reach the caller. The [savepoint recovery pattern](04-savepoints-and-error-recovery.md#recover-from-a-specific-error-in-psycopg)
preserves its outer transaction. A serialization retry needs a fresh outer
transaction and a fresh snapshot.
[PostgreSQL 16 serialization failure handling](https://www.postgresql.org/docs/16/mvcc-serialization-failure-handling.html)
[Psycopg 3.2.3 SQLSTATE exception classes](https://github.com/psycopg/psycopg/blob/3.2.3/docs/api/errors.rst)

Put the two Python blocks in a scratch script and run it with
`uv run python <script>` from the module directory. The wrapper expects an
idle [connection whose transaction it can own](03-transaction-boundaries.md#check-whether-the-connection-already-has-a-transaction).
It sets isolation before the first query on every attempt. The attempt
budget includes the first attempt. When it runs out, the caller receives
the last serialization error.
[PostgreSQL 16 SET TRANSACTION](https://www.postgresql.org/docs/16/sql-set-transaction.html)

```python
from psycopg.errors import SerializationFailure
from psycopg.pq import TransactionStatus


def run_serializable(conn, operation, max_attempts):
    if max_attempts < 1:
        raise ValueError("max_attempts must be positive")
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("run_serializable needs an idle connection")

    for attempt in range(1, max_attempts + 1):
        try:
            with conn.transaction():
                conn.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
                result = operation(conn)
        except SerializationFailure:
            if attempt == max_attempts:
                raise
        else:
            return result
```

The caller below uses the wrapper to read the committed schedule after the
SQL example. Its expected result is one open desk. Which desk is open depends
on which earlier transaction succeeded.

```python
import os

import psycopg


def read_schedule(conn):
    return conn.execute("""
        SELECT desk_code, accepting
        FROM lecture03_09.desk
        ORDER BY desk_code
    """).fetchall()


with psycopg.connect(
    host="127.0.0.1",
    port=int(os.environ.get("SANDBOX_03_WRITES_PORT", "54321")),
    dbname="sandbox",
    user="sandbox",
    password="sandbox",
    autocommit=True,
) as conn:
    schedule = run_serializable(conn, read_schedule, max_attempts=3)
    print(schedule)
```

Under sustained contention, even repeated attempts can fail. If a caller
adds a delay between attempts, wait after the transaction has ended so the
delay holds no transaction open.

## Publish side effects after commit

If the pickup service notifies customers after a schedule change, build
the notification from the committed result after the retry wrapper returns.
An email or HTTP request sent during an attempt can outlive a rolled-back
transaction, and another attempt can send it again. When a notification must
also survive application failure between commit and send, store the intent
in an outbox row in the same transaction as the change. A separate publisher
delivers committed outbox entries. Use stable message IDs so a consumer can
handle repeat deliveries.
[Transactional outbox pattern](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html)

Clean up in either idle psql session after finishing the examples.

```sql
DROP TABLE lecture03_09.desk;
DROP SCHEMA lecture03_09;
```

## Self-check

1. Why can both desk updates succeed at `REPEATABLE READ` even when a
   transaction never sees its original snapshot change?
2. What would a retry handler around just `operation(conn)` miss?
3. A notification was sent and the subsequent `COMMIT` failed with `40001`.
   Which changes can PostgreSQL roll back? When should the application
   publish the notification?
