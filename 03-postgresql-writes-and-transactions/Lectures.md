# PostgreSQL Writes and Transactions lectures

This course assumes basic joins, CTEs, and primary and foreign keys. Review
[row grain and join cardinality](../01-sql-for-analytics/lectures/01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality)
as needed. The [module overview](README.md) covers setup for PostgreSQL 16
and the PriceWatch data contract.

By the end, you should be able to define the invariants a write must preserve,
choose a transaction boundary, and predict what concurrent sessions can see
and which writes can block. You will apply these skills to batch ingestion
that handles duplicate input, late events, and failures before commit.

## Run the lecture examples

From the module directory, start PostgreSQL and install the pinned Python
dependencies.

```shell
docker compose up -d --wait
uv sync --locked
```

For SQL examples, open a fresh `psql` session in the service container. Open
one terminal per session when a chapter uses concurrent transactions.

```shell
docker compose exec postgres psql -X -U sandbox -d sandbox
```

For Python examples, run `uv run python` from the module directory. If a
chapter presents one script in several blocks, you can save those blocks in
order and run them together with `uv run python example.py`. The host
connection uses database `sandbox`, user `sandbox`, and password `sandbox`
at `127.0.0.1` on port `54321` by default. Use the port set in
`SANDBOX_03_WRITES_PORT` if you changed it for Compose.

## Chapters

| Chapter | Learning outcome and topics | Prerequisite reading | Status |
| --- | --- | --- | --- |
| [01. Row identity and write invariants](lectures/01-row-identity-and-write-invariants.md) | State what one row represents and which facts must hold after every committed change. Cover composite keys, `PRIMARY KEY`, `UNIQUE`, `NOT NULL`, `CHECK`, and foreign keys. Distinguish an entity key, a versioned event key, and a batch key. Identify how row constraints and transaction boundaries protect different invariants. | [Module overview](README.md) and [row grain](../01-sql-for-analytics/lectures/01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality) as needed | Published |
| [02. Scoped writes and returned rows](lectures/02-scoped-writes-and-returning.md) | Predict which rows a parameterized `INSERT`, `UPDATE`, or `DELETE` will change and which values `RETURNING` will expose. Cover explicit column lists, full-key predicates, empty results, and verifying both returned rows and final table state. | 01 | Published |
| [03. Transaction boundaries in SQL and Psycopg](lectures/03-transaction-boundaries.md) | Put related writes under one commit and trace their visibility from the writer and another connection. Cover `BEGIN`, `COMMIT`, `ROLLBACK`, autocommit, implicit transactions, `Connection.transaction()`, and cleanup when application code raises an exception. | 01–02 | Published |
| [04. Savepoints and error recovery](lectures/04-savepoints-and-error-recovery.md) | Recover from a selected statement failure while preserving valid work in the outer transaction. Cover the failed transaction state, `SAVEPOINT`, `ROLLBACK TO SAVEPOINT`, `RELEASE SAVEPOINT`, nested Psycopg contexts, and which SQLSTATEs a caller can handle locally. | 01 and 03 | Published |
| [05. Idempotent writes and late events](lectures/05-idempotent-upserts.md) | Design a write whose repeated execution preserves the same logical state and whose latest state cannot move backward. Cover conflict targets, `DO NOTHING`, `DO UPDATE`, `EXCLUDED`, conditional updates, and the meaning of equal versions under an explicit input contract. | 01–03 | Published |
| [06. COPY, staging, and set-based writes](lectures/06-copy-and-staging.md) | Load a CSV into typed staging and shape the source rows for each target key. Cover `COPY FROM STDIN`, streaming existing CSV with Psycopg, temporary table lifetimes, malformed input and rollback, `INSERT ... SELECT`, deduplication by event key, and deterministic latest-row selection by entity key. | 03 and 05, plus [selecting one row per key](../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#selecting-one-row-per-key) | Published |
| [07. MVCC snapshots and isolation levels](lectures/07-mvcc-and-isolation.md) | Predict what successive reads in a transaction will see as another session writes and commits. Cover tuple versions, own writes, statement snapshots in `READ COMMITTED`, snapshot acquisition in `REPEATABLE READ`, and when to set transaction isolation. | 03 and [snapshots and the visibility map](../02-sql-optimization/lectures/04-covering-indexes-and-visibility.md#snapshots-and-the-visibility-map) | Published |
| [08. Row locks, lock order, and deadlocks](lectures/08-row-locks-and-deadlocks.md) | Trace who holds a lock and who is waiting, recognize a deadlock cycle, and choose a consistent acquisition order. Cover implicit locks from writes, `SELECT ... FOR UPDATE`, lock lifetime, SQLSTATE `40P01`, `pg_blocking_pids()`, and ordering across keys and write stages. | 03 and 07, plus [finding a blocking transaction](../02-sql-optimization/lectures/11-lock-contention-and-queues.md#find-the-blocking-transaction) | Published |
| [09. Serializable isolation and transaction retries](lectures/09-serializable-retries.md) | Explain how write skew can break an invariant across rows and how PostgreSQL's Serializable Snapshot Isolation detects conflicting dependencies. Cover SQLSTATE `40001`, failures during a statement or at commit, fresh reads and decisions on each attempt, bounded retries, and the placement of external side effects. | 03–04 and 07–08 | Published |
| [10. Atomic batch ingestion and replay](lectures/10-atomic-batch-ingestion.md) | Reason about the committed outcome of processing, replaying, or interrupting a batch on one PostgreSQL primary. Cover a stable batch ID, a processing ledger in the data transaction, a pre-commit failure, concurrent claims of one ID, and contention between distinct batches with shared target keys. | 03 and 05–08 | Published |

## Exercise reading map

| Exercise | Chapters to use | Reading guide | Status |
| --- | --- | --- | --- |
| [01. Scoped DML](01-scoped-dml/README.md) | 01–02 | [Reading guide](01-scoped-dml/READING.md) | Ready |
| [02. Atomic price write](02-atomic-price-write/README.md) | 03 | [Reading guide](02-atomic-price-write/READING.md) | Ready |
| [03. Savepoints](03-savepoints/README.md) | 01, 03, and 04 | [Reading guide](03-savepoints/READING.md) | Ready |
| [04. Idempotent upsert](04-idempotent-upsert/README.md) | 05 | [Reading guide](04-idempotent-upsert/READING.md) | Ready |
| [05. COPY and staging](05-copy-staging/README.md) | 05–06 | [Reading guide](05-copy-staging/READING.md) | Ready |
| [06. Isolation and snapshots](06-isolation-snapshots/README.md) | 03 and 07 | [Reading guide](06-isolation-snapshots/READING.md) | Ready |
| [07. Row locks and deadlocks](07-row-locks-and-deadlocks/README.md) | 08 | [Reading guide](07-row-locks-and-deadlocks/READING.md) | Ready |
| [08. Serializable retries](08-serializable-retries/README.md) | 03, 07, and 09 | [Reading guide](08-serializable-retries/READING.md) | Ready |
| [09. Capstone batch loader](09-capstone-batch-loader/README.md) | 03, 05–06, and 10 for checkpoint 1. Revisit 07–08 and 10 for checkpoint 2. | [Reading guide](09-capstone-batch-loader/READING.md) | Ready |

## Verification

The executable examples in all ten chapters ran on PostgreSQL 16.10 using
psql or the module's pinned Psycopg 3.2.3. Each chapter uses its own fixture.

- Transaction examples checked visibility, rollback, savepoint recovery, and
  connection ownership. Write examples checked returned rows, conditional
  conflicts, and rollback after malformed CSV input.
- Concurrent examples checked snapshot timing, a deadlock followed by
  success with a consistent lock order, and a real `40001` followed by a
  retry using fresh data. Serialization failures were observed during a
  statement and at commit.
- The batch example checked that a waiting duplicate recognizes a replay
  after the first worker commits and can acquire the claim after the first
  worker rolls back.

All nine reading guides link to sections of the published chapters.
