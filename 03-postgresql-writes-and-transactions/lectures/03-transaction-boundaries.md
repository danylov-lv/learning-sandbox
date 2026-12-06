# 03. Transaction boundaries in SQL and Psycopg

A packing station sends reusable crates to a storage station. A transfer
changes two counts. After a completed transfer the total must stay the same,
and after a failed transfer both stations should keep their original counts.

By the end of this chapter, you should be able to choose a commit boundary,
predict what the writer and an independent reader can see, and tell whether
a Psycopg block owns a transaction or runs inside its caller's transaction.

## Choose the transaction boundary

Start with the [invariant](01-row-identity-and-write-invariants.md#invariants-that-cross-rows).
Reducing the packing count and increasing the storage count together preserve
the total. Committing either write alone can leave the total wrong if the
process fails before the other write. Put both changes in the same database
transaction and give one part of the application responsibility for ending it.

`BEGIN` opens a transaction block. `COMMIT` makes the transaction's changes
available to other sessions according to their isolation level. `ROLLBACK`
discards the transaction's changes. With autocommit enabled, a standalone
statement outside an explicit block has a transaction of its own. A successful
statement commits automatically. Open an explicit transaction when the unit
of work spans multiple statements.
[PostgreSQL 16 transactions](https://www.postgresql.org/docs/16/tutorial-transactions.html)
[PostgreSQL 16 BEGIN](https://www.postgresql.org/docs/16/sql-begin.html)

## Observe commit and rollback in two sessions

Follow the [lecture setup](../Lectures.md#run-the-lecture-examples) and open
two fresh psql sessions, a writer and a reader. Leave psql in its default
autocommit mode. Run this setup in the writer.

```sql
CREATE SCHEMA lecture03_03;
CREATE TABLE lecture03_03.station (
    station_code text PRIMARY KEY,
    crates integer NOT NULL CHECK (crates >= 0)
);

INSERT INTO lecture03_03.station (station_code, crates)
VALUES ('packing', 8), ('storage', 2);
```

In the writer, start a transfer of two crates. The
[key predicate](02-scoped-writes-and-returning.md#identify-the-target-row)
identifies the station to debit.

```sql
BEGIN;

UPDATE lecture03_03.station
SET crates = crates - 2
WHERE station_code = 'packing';
```

Run this query in each session while the writer's transaction is open. Reuse
the same query to observe each of the later checkpoints.

```sql
SELECT station_code, crates
FROM lecture03_03.station
ORDER BY station_code;
```

The writer sees packing at 6 and storage at 2. Its query sees the debit made
earlier in the same transaction. The reader still sees 8 and 2. Its plain
`SELECT` sees committed counts as of the start of the statement at the default
`READ COMMITTED` isolation level.
[PostgreSQL 16 Read Committed isolation](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED)

In the writer, finish the transfer. Pause after the update to run the read
query again in both sessions, then run `COMMIT` in the writer.

```sql
UPDATE lecture03_03.station
SET crates = crates + 2
WHERE station_code = 'storage';
```

```sql
COMMIT;
```

| Checkpoint | Writer sees packing / storage | Reader sees packing / storage |
| --- | --- | --- |
| After the debit | 6 / 2 | 8 / 2 |
| After the credit, before `COMMIT` | 6 / 4 | 8 / 2 |
| After `COMMIT` | 6 / 4 | 6 / 4 |

Now start a second transfer in the writer and cancel it after the debit.
Pause and run the read query in both sessions before you issue `ROLLBACK`.

```sql
BEGIN;

UPDATE lecture03_03.station
SET crates = crates - 1
WHERE station_code = 'packing';
```

```sql
ROLLBACK;
```

Before `ROLLBACK`, the writer sees 5 and 4 while the reader sees 6 and 4.
After `ROLLBACK`, both see 6 and 4. Keep this fixture for the Python example.

## Manage a transaction with Psycopg

Put the two Python blocks in a scratch script in the order shown. From the
module directory, run the script with `uv run python <script>`. The first
block uses two autocommit connections and opens an
explicit transaction on the writer for each attempt. The reader uses a
separate connection to observe what has committed.

```python
import os

import psycopg

connection_settings = {
    "host": "127.0.0.1",
    "port": int(os.environ.get("SANDBOX_03_WRITES_PORT", "54321")),
    "dbname": "sandbox",
    "user": "sandbox",
    "password": "sandbox",
}


def counts(conn):
    rows = conn.execute("""
        SELECT station_code, crates
        FROM lecture03_03.station
        ORDER BY station_code
    """).fetchall()
    return dict(rows)


debit = """
    UPDATE lecture03_03.station
    SET crates = crates - 1
    WHERE station_code = 'packing'
"""
credit = """
    UPDATE lecture03_03.station
    SET crates = crates + 1
    WHERE station_code = 'storage'
"""

with (
    psycopg.connect(**connection_settings, autocommit=True) as writer,
    psycopg.connect(**connection_settings, autocommit=True) as reader,
):
    with writer.transaction():
        writer.execute(debit)
        writer.execute(credit)
        print("Writer before commit", counts(writer))
        print("Reader before commit", counts(reader))
    print("After commit", writer.info.transaction_status.name, counts(reader))

    try:
        with writer.transaction():
            writer.execute(debit)
            raise RuntimeError("transfer canceled")
    except RuntimeError as error:
        print(error)
    print("After rollback", writer.info.transaction_status.name, counts(reader))

print("Connections closed", writer.closed, reader.closed)
```

```text
Writer before commit {'packing': 5, 'storage': 5}
Reader before commit {'packing': 6, 'storage': 4}
After commit IDLE {'packing': 5, 'storage': 5}
transfer canceled
After rollback IDLE {'packing': 5, 'storage': 5}
Connections closed True True
```

Entering `writer.transaction()` on an idle connection starts a transaction.
Normal exit attempts to commit. If an exception from SQL or application code
leaves the block, the context rolls back. Catch the exception outside the
block when you need to observe or handle it after rollback. Both outcomes
above leave the writer open and idle until the surrounding connection
context exits. A connection context completes any active transaction by
committing on normal exit or rolling back on exceptional exit, then closes
the connection.
[Psycopg 3.2.3 transaction management](https://github.com/psycopg/psycopg/blob/3.2.3/docs/basic/transactions.rst)
[Psycopg 3.2.3 connection contexts](https://github.com/psycopg/psycopg/blob/3.2.3/docs/api/connections.rst)

## Check whether the connection already has a transaction

Psycopg defaults to `autocommit=False`. An ordinary `SELECT` on an idle
connection then starts a transaction implicitly. The connection remains
in that transaction after the read. Entering `conn.transaction()` now uses
a savepoint inside the active transaction. The outer transaction controls
when these changes can become visible to another connection.
[Psycopg 3.2.3 implicit and nested transactions](https://github.com/psycopg/psycopg/blob/3.2.3/docs/basic/transactions.rst)

The second block reuses the definitions above. It compares the connection
state before the first read, after it, and after the inner block exits.

```python
with (
    psycopg.connect(**connection_settings) as conn,
    psycopg.connect(**connection_settings, autocommit=True) as reader,
):
    print("Fresh connection", conn.info.transaction_status.name)
    counts(conn)
    print("After SELECT", conn.info.transaction_status.name)

    with conn.transaction():
        conn.execute(debit)
        conn.execute(credit)

    print("After inner block", conn.info.transaction_status.name)
    print("Writer", counts(conn))
    print("Reader", counts(reader))
    conn.rollback()
    print("After outer rollback", conn.info.transaction_status.name, counts(reader))
```

```text
Fresh connection IDLE
After SELECT INTRANS
After inner block INTRANS
Writer {'packing': 4, 'storage': 6}
Reader {'packing': 5, 'storage': 5}
After outer rollback IDLE {'packing': 5, 'storage': 5}
```

`IDLE` means the connection has no transaction in progress. `INTRANS` means
it has an open transaction and is ready for another command. Check the
transaction contract at the call site. An operation that owns the commit
can take an idle connection and open its transaction before the first query.
A helper that receives an active connection works under the caller's commit
boundary. Use transaction status to verify which contract your example has
exercised.
[Psycopg 3.2.3 connection information](https://github.com/psycopg/psycopg/blob/3.2.3/docs/api/objects.rst)

Clean up in either psql session after both Python blocks finish.

```sql
DROP TABLE lecture03_03.station;
DROP SCHEMA lecture03_03;
```

## Self-check

1. What would the reader see if the debit ran in autocommit mode outside an
   explicit block and the process failed before submitting the credit?
2. In the Python example, what would normal exit from the transaction block
   do if code caught the application exception inside the block?
3. Why does a prior `SELECT` on the default connection change the commit
   boundary of the subsequent `conn.transaction()` block?
