# 04. Savepoints and error recovery

A parcel depot places one parcel in each locker. The intake clerk can try a
preferred locker and use another if that locker is occupied. When relocating
an existing parcel, the clerk also needs to preserve its previous placement
if an attempt fails. A savepoint lets the clerk recover that part of a
transaction while keeping earlier assignments pending.

By the end of this chapter, you should be able to recover from a known
statement failure inside a transaction, preserve work outside that recovery
boundary, and identify which errors the caller should handle.

## Recognize a failed transaction

Use the [lecture setup](../Lectures.md#run-the-lecture-examples) and open one
fresh psql session with its default autocommit setting. Create the fixture
and register two initial placements. The two uniqueness rules protect
different facts. Each locker holds at most one parcel, and each parcel has
at most one current placement.
[Constraints that protect a write](01-row-identity-and-write-invariants.md#constraints-that-protect-a-write)

```sql
CREATE SCHEMA lecture03_04;
CREATE TABLE lecture03_04.locker (
    slot_code text PRIMARY KEY
);
CREATE TABLE lecture03_04.placement (
    slot_code text REFERENCES lecture03_04.locker (slot_code),
    parcel_code text NOT NULL,
    CONSTRAINT placement_slot_taken PRIMARY KEY (slot_code),
    CONSTRAINT placement_parcel_assigned UNIQUE (parcel_code)
);

INSERT INTO lecture03_04.locker (slot_code)
VALUES ('A1'), ('B1'), ('C1'), ('D1'), ('E1'), ('F1'), ('G1');
INSERT INTO lecture03_04.placement (slot_code, parcel_code)
VALUES ('A1', 'P100'), ('D1', 'P200');
```

In one transaction, place the arriving parcel `P110` in `B1`, then try to
move `P200` from `D1` to the occupied locker `A1`. Run the statements one at
a time. Use `\errverbose` in psql immediately after each error to see its
SQLSTATE.

```sql
BEGIN;

INSERT INTO lecture03_04.placement (slot_code, parcel_code)
VALUES ('B1', 'P110');
DELETE FROM lecture03_04.placement WHERE parcel_code = 'P200';
INSERT INTO lecture03_04.placement (slot_code, parcel_code)
VALUES ('A1', 'P200');

SELECT slot_code, parcel_code
FROM lecture03_04.placement
ORDER BY slot_code;

ROLLBACK;
```

The last `INSERT` first raises `23505` on `placement_slot_taken`. The
transaction is now in the failed state. The following `SELECT` raises
`25P02` (`in_failed_sql_transaction`) because PostgreSQL is waiting for
recovery. The first error tells you why the operation failed. `25P02` tells
you that the transaction has yet to recover. With no savepoint in this
attempt, `ROLLBACK` discards the whole transaction, including the new
placement in `B1`, and leaves the original placements in `A1` and `D1`.
[Observed constraint errors](01-row-identity-and-write-invariants.md#observe-rejected-writes)
[PostgreSQL 16 SQLSTATEs](https://www.postgresql.org/docs/16/errcodes-appendix.html)
[PostgreSQL 16 transactions](https://www.postgresql.org/docs/16/tutorial-transactions.html)

## Recover to a savepoint

Create a savepoint before the series of statements you may need to undo.
The attempt below puts the removal of the old placement and the insertion
of the proposed placement inside that boundary. The arrival placed in `B1`
is earlier work and belongs to the outer transaction.

```sql
BEGIN;

INSERT INTO lecture03_04.placement (slot_code, parcel_code)
VALUES ('B1', 'P110');
SAVEPOINT preferred_locker;

DELETE FROM lecture03_04.placement WHERE parcel_code = 'P200';
INSERT INTO lecture03_04.placement (slot_code, parcel_code)
VALUES ('A1', 'P200');
```

After `23505` on `placement_slot_taken`, use `ROLLBACK TO SAVEPOINT` to
discard the changes since the marker and resume the outer transaction.
The named savepoint remains available. Observe that the rollback has restored
the deleted placement in `D1` and retained the earlier placement in `B1`.
[PostgreSQL 16 SAVEPOINT](https://www.postgresql.org/docs/16/sql-savepoint.html)
[PostgreSQL 16 ROLLBACK TO SAVEPOINT](https://www.postgresql.org/docs/16/sql-rollback-to.html)

```sql
ROLLBACK TO SAVEPOINT preferred_locker;

SELECT slot_code, parcel_code
FROM lecture03_04.placement
ORDER BY slot_code;
```

| slot_code | parcel_code |
| --- | --- |
| A1 | P100 |
| B1 | P110 |
| D1 | P200 |

`RELEASE SAVEPOINT` removes the marker and keeps the surviving work pending
inside the outer transaction. Move the parcel to `C1` and commit the outer
transaction. Reading the table again shows that `P200` now occupies `C1`
and the placement of `P110` in `B1` has committed too.
[PostgreSQL 16 RELEASE SAVEPOINT](https://www.postgresql.org/docs/16/sql-release-savepoint.html)

```sql
RELEASE SAVEPOINT preferred_locker;

UPDATE lecture03_04.placement
SET slot_code = 'C1'
WHERE parcel_code = 'P200';

COMMIT;

SELECT slot_code, parcel_code
FROM lecture03_04.placement
ORDER BY slot_code;
```

| slot_code | parcel_code |
| --- | --- |
| A1 | P100 |
| B1 | P110 |
| C1 | P200 |

## Recover from a specific error in Psycopg

When a transaction is already active, an inner `conn.transaction()` context
uses a savepoint. Put the handler outside the inner `with` so the exception
first triggers the savepoint rollback. The handler then runs while the
outer transaction can accept statements. Its caller decides when to commit
or roll back.
[Transaction ownership in Psycopg](03-transaction-boundaries.md#check-whether-the-connection-already-has-a-transaction)
[Psycopg 3.2.3 nested transactions](https://github.com/psycopg/psycopg/blob/3.2.3/docs/basic/transactions.rst)

The handler can choose a fallback locker when `placement_slot_taken`
reports that the requested locker is occupied. A duplicate parcel violates
`placement_parcel_assigned` and also raises `23505`. In that case a different
locker is no remedy, so the handler re-raises the error. `UniqueViolation`
selects the SQLSTATE and `error.diag.constraint_name` selects the rule.
[Psycopg 3.2.3 error diagnostics and classes](https://github.com/psycopg/psycopg/blob/3.2.3/docs/api/errors.rst)

Save this block as a scratch script and run it with `uv run python <script>`
from the module directory. It reuses the placements committed above.

```python
import os

import psycopg
from psycopg.errors import UniqueViolation

connection_settings = {
    "host": "127.0.0.1",
    "port": int(os.environ.get("SANDBOX_03_WRITES_PORT", "54321")),
    "dbname": "sandbox",
    "user": "sandbox",
    "password": "sandbox",
    "autocommit": True,
}

assign = """
    INSERT INTO lecture03_04.placement (slot_code, parcel_code)
    VALUES (%s, %s)
"""


def placements(conn):
    return conn.execute("""
        SELECT slot_code, parcel_code
        FROM lecture03_04.placement
        ORDER BY slot_code
    """).fetchall()


def place_parcel(conn, parcel, preferred, fallback):
    try:
        with conn.transaction():
            conn.execute(assign, (preferred, parcel))
    except UniqueViolation as error:
        if error.diag.constraint_name != "placement_slot_taken":
            raise
        print("Recovered", error.sqlstate, conn.info.transaction_status.name)
        conn.execute(assign, (fallback, parcel))


with (
    psycopg.connect(**connection_settings) as writer,
    psycopg.connect(**connection_settings) as reader,
):
    with writer.transaction():
        place_parcel(writer, "P300", "A1", "D1")
        print("Writer", placements(writer))
        print("Reader before commit", placements(reader))
    print("Reader after commit", placements(reader))

    try:
        with writer.transaction():
            writer.execute(assign, ("E1", "P301"))
            place_parcel(writer, "P100", "F1", "G1")
    except UniqueViolation as error:
        print("Outer rollback", error.sqlstate, error.diag.constraint_name)
    print("Writer state", writer.info.transaction_status.name)
    print("Reader after rollback", placements(reader))
```

```text
Recovered 23505 INTRANS
Writer [('A1', 'P100'), ('B1', 'P110'), ('C1', 'P200'), ('D1', 'P300')]
Reader before commit [('A1', 'P100'), ('B1', 'P110'), ('C1', 'P200')]
Reader after commit [('A1', 'P100'), ('B1', 'P110'), ('C1', 'P200'), ('D1', 'P300')]
Outer rollback 23505 placement_parcel_assigned
Writer state IDLE
Reader after rollback [('A1', 'P100'), ('B1', 'P110'), ('C1', 'P200'), ('D1', 'P300')]
```

`INTRANS` after the expected error shows that the outer transaction remains
open. The fallback is visible to the writer while the reader still sees the
earlier committed placements. In the second attempt the duplicate parcel
error leaves both contexts. Exiting the outer context rolls back the
placement of `P301` in `E1`, and the writer returns to `IDLE`.

Clean up in the psql session when you are done.

```sql
DROP TABLE lecture03_04.placement, lecture03_04.locker;
DROP SCHEMA lecture03_04;
```

## Self-check

1. If the `DELETE` moves before `SAVEPOINT preferred_locker`, what has
   happened to the original placement after `ROLLBACK TO SAVEPOINT`?
2. Where does the exception go if the fallback locker is also occupied?
3. Which session can see the fallback placement after savepoint recovery
   and before the caller commits?
