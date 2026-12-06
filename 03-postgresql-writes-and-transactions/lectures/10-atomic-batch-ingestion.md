# 10. Atomic batch ingestion and replay

A seed library receives delivery sheets from its branches. Processing a
sheet adds the reported envelopes to the branch's stock. A branch can send
the same sheet again if it is unsure whether the previous delivery
succeeded. Adding the envelopes twice would inflate the total.

By the end of this chapter, you should be able to explain what a committed
ledger row means, predict the outcome for two workers processing the same
batch, and identify where different batches can still contend.

## Bind an idempotency key to one input

Give each logical batch an ID that stays stable across delivery attempts.
The source assigns the ID when it issues the batch. Reconnecting,
renaming the file, or changing workers leaves the ID the same. If sheet
numbers are local to a branch, use the branch and sheet number together.
In this example the library assigns globally unique sheet IDs, and each
ID always identifies the same sheet contents.

The batch key identifies a unit of processing. A destination key
identifies an entity or event that the batch can change. Many different
sheets can increase stock at the same branch. If a source can attach
changed data to an existing ID, the ledger can also store an input
fingerprint or immutable source version so the loader can detect a
mismatch. Decide which inputs count as identical before using a match as
evidence of a replay.
[Entity, event, and batch keys](01-row-identity-and-write-invariants.md#row-grain-and-identity)
· [Identity and version contracts](05-idempotent-upserts.md#define-the-identity-and-version-contract)

## Commit the ledger and the effect together

The ledger records batches whose effects committed. When the loader inserts
a row into it before writing the data, that insert is a claim within the
open transaction. Other sessions can observe the committed ledger row
after the effects commit with it. If the loader has to roll back, both
the claim and the effect roll back. Committing the claim first risks
recording success when a later write fails. Committing the effect first
risks applying it twice when a worker retries after a failure.
[PostgreSQL 16 transactions](https://www.postgresql.org/docs/16/tutorial-transactions.html)
· [Choose the transaction boundary](03-transaction-boundaries.md#choose-the-transaction-boundary)

In practice a data write may follow a staging load or other validation.
An error in those steps must leave the batch available for a future
attempt. Keep the ledger's success state in the transaction that writes
the data.
[Trace a COPY error through rollback](06-copy-and-staging.md#trace-a-copy-error-through-rollback)

Use the [lecture setup](../Lectures.md#run-the-lecture-examples). Open
three `psql` sessions named A, B, and Observer. Leave Observer in
autocommit so each check gets a fresh view. Use the explicit
`READ COMMITTED` transactions shown below in A and B.
[Read Committed snapshots](07-mvcc-and-isolation.md#read-committed-takes-a-new-snapshot-for-each-read)

In Observer, create the example tables and prepare a query that reads the
stock and the ledger in one statement.

```sql
CREATE SCHEMA lecture03_10;

CREATE TABLE lecture03_10.branch_stock (
    branch_code text PRIMARY KEY,
    envelopes integer NOT NULL CHECK (envelopes >= 0)
);

CREATE TABLE lecture03_10.delivery_ledger (
    sheet_id text PRIMARY KEY
);

INSERT INTO lecture03_10.branch_stock (branch_code, envelopes)
VALUES ('central', 120);

PREPARE show_delivery_state AS
SELECT envelopes,
       ARRAY (
           SELECT sheet_id
           FROM lecture03_10.delivery_ledger
           ORDER BY sheet_id
       ) AS applied_sheets
FROM lecture03_10.branch_stock
WHERE branch_code = 'central';
```

In both A and B, prepare the statement that attempts to claim a sheet.
A row from `RETURNING` means this attempt inserted the claim. The ledger's
unique key arbitrates between concurrent inserts. A separate existence
check can miss another transaction's pending claim.
[PostgreSQL 16 ON CONFLICT](https://www.postgresql.org/docs/16/sql-insert.html#SQL-ON-CONFLICT)
· [Index uniqueness checks](https://www.postgresql.org/docs/16/index-unique-checks.html)

```sql
PREPARE claim_delivery (text) AS
INSERT INTO lecture03_10.delivery_ledger (sheet_id)
VALUES ($1)
ON CONFLICT (sheet_id) DO NOTHING
RETURNING sheet_id;
```

In A, set its application name and bound the time a lock request can wait.

```sql
SET application_name = 'lecture03_10_a';
SET lock_timeout = '60s';
```

In B, use a different name and the same timeout. If a lock request times
out, roll back both workers, run the cleanup, and start again from setup.

```sql
SET application_name = 'lecture03_10_b';
SET lock_timeout = '60s';
```

## Observe a replay after the first transaction commits

In A, claim a sheet for three envelopes and write its effect. The claim
returns `sheet-17`, and the update returns 123. Keep A open.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
EXECUTE claim_delivery('sheet-17');

UPDATE lecture03_10.branch_stock
SET envelopes = envelopes + 3
WHERE branch_code = 'central'
RETURNING envelopes;
```

In Observer, query the state. It returns 120 and an empty array `{}`.
Both of A's writes are pending.

```sql
EXECUTE show_delivery_state;
```

In B, submit the same sheet. Leave the claim statement running when it waits.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
EXECUTE claim_delivery('sheet-17');
```

In Observer, verify that A's backend is blocking B. Repeat the query if
needed until it returns `true`. The unique index checks for a conflicting
key even when B's ordinary snapshot cannot see A's row. B waits for the
outcome of A's insertion.
[PostgreSQL 16 Read Committed](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED)
· [Observe a lock wait](08-row-locks-and-deadlocks.md#lock-a-row-and-observe-the-wait)

```sql
SELECT writer_a.pid = ANY (pg_blocking_pids(writer_b.pid)) AS a_blocks_b
FROM pg_stat_activity AS writer_a
CROSS JOIN pg_stat_activity AS writer_b
WHERE writer_a.application_name = 'lecture03_10_a'
  AND writer_b.application_name = 'lecture03_10_b';
```

In A, commit.

```sql
COMMIT;
```

B wakes up and its statement returns zero rows. A's committed claim
accounts for this sheet. B ends its transaction and reports a replay.

```sql
COMMIT;
```

Run `EXECUTE show_delivery_state;` in Observer again. It returns 123 and
`{sheet-17}`. The transaction applied the increment once.

## Observe a new claim after the first transaction rolls back

In A, start a second delivery, now for five envelopes. The claim returns
`sheet-18` and the update returns 128. Leave the transaction open.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
EXECUTE claim_delivery('sheet-18');

UPDATE lecture03_10.branch_stock
SET envelopes = envelopes + 5
WHERE branch_code = 'central'
RETURNING envelopes;
```

In B, try the same sheet.

```sql
BEGIN ISOLATION LEVEL READ COMMITTED;
EXECUTE claim_delivery('sheet-18');
```

In Observer, rerun the blocker query and wait for it to return `true`.
`EXECUTE show_delivery_state;` still returns 123 and `{sheet-17}`.
In A, simulate a failure after the stock update by rolling back.

```sql
ROLLBACK;
```

B's pending statement now returns `sheet-18`. The unique index rechecks
the conflict after A rolls back. With A's claim gone, B can insert its own
claim. Before B commits, the stock and ledger reported by Observer still
show only the first sheet. In B, apply the second sheet and commit.
[PostgreSQL 16 index uniqueness checks](https://www.postgresql.org/docs/16/index-unique-checks.html)

```sql
UPDATE lecture03_10.branch_stock
SET envelopes = envelopes + 5
WHERE branch_code = 'central'
RETURNING envelopes;

COMMIT;
```

The update returns 128. Observer now sees 128 and `{sheet-17,sheet-18}`.
The five envelopes were applied once even though both workers attempted
the sheet.

## Keep a consistent order for overlapping batches

Two different IDs can each acquire their ledger claim and then compete
for destination rows. Suppose both sheets change stock at two branches.
One worker takes the Central row first, and the other takes the West row
first. If both then request the row the other holds, they form a deadlock.
Acquiring Central before West across both paths removes that cycle.
[Take locks in a consistent order](08-row-locks-and-deadlocks.md#take-locks-in-a-consistent-order)

For a batch with several shared write stages, inventory the conflicts in
each stage. Two batches may share a unique key during one insert and
converge on the same destination entity during a later update. Agree on
the order of the shared stages and on how workers acquire conflicting
keys within each one. An order chosen for one table leaves the other
stages free to introduce waits. Use the order the statements actually
acquire locks, including locks from constraints or triggers when present.
Check it with a controlled two-session run that introduces the second
worker at each stage. A file sorted by key still needs a write plan whose
lock order matches the protocol.
[PostgreSQL 16 deadlocks](https://www.postgresql.org/docs/16/explicit-locking.html#LOCKING-DEADLOCKS)

## Bound the guarantee to the database transaction

On this primary, a retry with the same ID can check which database
outcome survived even if the original worker lost its connection before
receiving the commit result. A remote acknowledgment or HTTP request
has its own delivery boundary. An acknowledgment sent after commit can
still be lost. The source must be able to deliver the same ID again.

When all worker transactions have ended, remove the example objects in
Observer.

```sql
DEALLOCATE show_delivery_state;
DROP TABLE lecture03_10.delivery_ledger, lecture03_10.branch_stock;
DROP SCHEMA lecture03_10;
```

Close the three sessions to clear their prepared statements and settings.

## Self-check

1. Which failures can leave the ledger and stock disagreeing if they use
   two separate commits?
2. While B waits for the same uncommitted sheet, what do you expect B's
   `RETURNING` to show after A commits? What after A rolls back?
3. Two sheets have different IDs and each touches Central and West. Which
   keys can still block a worker? How would you check the acquisition order?
