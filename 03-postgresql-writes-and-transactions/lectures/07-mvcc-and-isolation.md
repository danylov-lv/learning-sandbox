# 07. MVCC snapshots and isolation levels

A museum catalog export reads exhibit labels in several queries. An editor
can revise a caption while the export is running. A preview can show new
copy as editors commit their work. The export needs a consistent view of
the catalog across all its reads. The transaction isolation level determines
when PostgreSQL refreshes the view of other transactions' writes.

By the end of this chapter, you should be able to predict which version of
a row a plain `SELECT` will see, choose a snapshot lifetime for a multi-query
read, and set isolation before the transaction starts reading data.
[Transaction boundaries](03-transaction-boundaries.md#choose-the-transaction-boundary)

## What a snapshot controls

PostgreSQL uses multiversion concurrency control (MVCC). An `UPDATE` creates
a new tuple version for the same logical row. While the editor's update is
in progress, the editor can see the new caption and an ordinary reader in
another session can still see the old one. PostgreSQL uses a snapshot to
decide which versions a statement can read. A transaction can also read
the effects of its own earlier writes before committing them.
[PostgreSQL 16 MVCC](https://www.postgresql.org/docs/16/mvcc-intro.html) · [Snapshots and the visibility map](../../02-sql-optimization/lectures/04-covering-indexes-and-visibility.md#snapshots-and-the-visibility-map)

These examples use plain `SELECT`. An `UPDATE` or `SELECT ... FOR UPDATE`
may wait on a writer even when a plain read can use an older version of
the row. [PostgreSQL 16 Read Committed](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED)

## Prepare two sessions

Follow the [lecture setup](../Lectures.md#run-the-lecture-examples) and
open two independent `psql` sessions. Label them Editor and Reader. Keep
psql's default autocommit setting. Explicit `BEGIN` and `COMMIT` will mark
the transactions that span several statements. Run each block in order
and in the named session.

In Editor, create the example table and its initial row.

```sql
CREATE SCHEMA lecture03_07;
CREATE TABLE lecture03_07.exhibit_label (
    exhibit_id integer PRIMARY KEY,
    caption text NOT NULL
);
INSERT INTO lecture03_07.exhibit_label (exhibit_id, caption)
VALUES (17, 'Arrival');
```

## Read Committed takes a new snapshot for each read

Under `READ COMMITTED`, a plain `SELECT` uses a snapshot from the start of
that statement. A commit in another session can become visible to the next
`SELECT` in the same transaction. [PostgreSQL 16 Read Committed](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED)

In Editor, change the caption and leave the transaction open. The read
returns `Arrival and trade` because Editor sees its own write.

```sql
BEGIN;
UPDATE lecture03_07.exhibit_label
SET caption = 'Arrival and trade'
WHERE exhibit_id = 17;
SELECT caption FROM lecture03_07.exhibit_label WHERE exhibit_id = 17;
```

In Reader, start a transaction and read the same row. It returns `Arrival`
because the new caption is still uncommitted in Editor.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
SELECT caption FROM lecture03_07.exhibit_label WHERE exhibit_id = 17;
```

In Editor, publish the change.

```sql
COMMIT;
```

In Reader, run the same query inside the existing transaction. Its new
snapshot includes Editor's commit, so the result is `Arrival and trade`.

```sql
SELECT caption FROM lecture03_07.exhibit_label WHERE exhibit_id = 17;
COMMIT;
```

## Repeatable Read keeps the first snapshot

In PostgreSQL's `REPEATABLE READ`, the normal snapshot is established by
the first statement that needs it. A `BEGIN` alone leaves that snapshot
unset. Once it is established, subsequent reads use the same visibility
of other transactions' writes. [PostgreSQL 16 Repeatable Read](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-REPEATABLE-READ)

In Reader, open a new transaction and set its isolation. Wait to run the
first query until after the next Editor block.

```sql
BEGIN;
SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
```

In Editor, revise the caption. This single `UPDATE` commits on success
under psql's autocommit setting.

```sql
UPDATE lecture03_07.exhibit_label
SET caption = 'Trade routes'
WHERE exhibit_id = 17;
```

In Reader, take the first snapshot by reading the label. The query returns
`Trade routes` because Editor's update committed before this query began,
even though Reader had already run `BEGIN`.

```sql
SELECT caption FROM lecture03_07.exhibit_label WHERE exhibit_id = 17;
```

In Editor, revise the caption again. This update also commits on success.

```sql
UPDATE lecture03_07.exhibit_label
SET caption = 'Maritime trade'
WHERE exhibit_id = 17;
```

In Reader, run the query again. The first query still returns `Trade routes`
from the existing snapshot. The query after `COMMIT` runs in a new
transaction and returns `Maritime trade`.

```sql
SELECT caption FROM lecture03_07.exhibit_label WHERE exhibit_id = 17;
COMMIT;
SELECT caption FROM lecture03_07.exhibit_label WHERE exhibit_id = 17;
```

## Choose and set the isolation level

Use `READ COMMITTED` when each separate query can work with the data
committed at its own start. Use `REPEATABLE READ` when several queries in
one transaction need a stable view of other sessions' changes. This also
applies to a query over a range of keys. A concurrent insert can add a
matching row to the second query under `READ COMMITTED`. PostgreSQL's
`REPEATABLE READ` keeps the same view of that range, while the reader's
own writes can still change the result.

A stable view alone leaves some multi-transaction write anomalies
possible. A `REPEATABLE READ` transaction that also writes can fail with
a serialization error when another transaction changes a row it tries to
modify. Choose the isolation level with both the read and write requirements
in mind. [PostgreSQL 16 isolation guarantees](https://www.postgresql.org/docs/16/transaction-iso.html)

Set isolation in `BEGIN ISOLATION LEVEL ...` or issue `SET TRANSACTION`
inside the transaction before its first query or data modification. In
Psycopg, this means issuing `SET TRANSACTION` at the start of the outer
transaction scope, before application queries execute. A statement that
already started a transaction on the connection can make it too late to
change isolation. `SHOW transaction_isolation` reports the active level.
[PostgreSQL 16 SET TRANSACTION](https://www.postgresql.org/docs/16/sql-set-transaction.html) · [Psycopg transaction ownership](03-transaction-boundaries.md#check-whether-the-connection-already-has-a-transaction)

## Clean up

After Reader finishes, remove the example from Editor.

```sql
DROP TABLE lecture03_07.exhibit_label;
DROP SCHEMA lecture03_07;
```

## Self-check

1. In the `READ COMMITTED` run, what would Reader see on its second query
   if Editor rolled back the caption change?
2. In the `REPEATABLE READ` run, what would Reader see before committing if
   it took its first snapshot before Editor wrote `Trade routes`?
3. Suppose an export first reads exhibit labels, then reads their region
   descriptions in a second query. Both queries need to reflect the same
   committed catalog state. Which isolation level would you choose, and
   when would you set it?
