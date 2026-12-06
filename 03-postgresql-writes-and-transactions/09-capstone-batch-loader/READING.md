# Reading guide for 09. Capstone batch loader

## Checkpoint 1

- [Bind an idempotency key to one input](../lectures/10-atomic-batch-ingestion.md#bind-an-idempotency-key-to-one-input) and [commit the ledger and the effect together](../lectures/10-atomic-batch-ingestion.md#commit-the-ledger-and-the-effect-together). Trace the database state after either a successful commit or a failure before commit, and explain what a later replay can observe.
- [Manage a transaction with Psycopg](../lectures/03-transaction-boundaries.md#manage-a-transaction-with-psycopg) and [trace a COPY error through rollback](../lectures/06-copy-and-staging.md#trace-a-copy-error-through-rollback). Compare an application exception with a database input error and identify the work pending in each transaction.
- [Shape rows by the destination key](../lectures/06-copy-and-staging.md#shape-rows-by-the-destination-key) and [apply only newer revisions](../lectures/05-idempotent-upserts.md#apply-only-newer-revisions). Check that each destination preserves its own grain and version rule.

## Checkpoint 2

- [Observe a replay after the first transaction commits](../lectures/10-atomic-batch-ingestion.md#observe-a-replay-after-the-first-transaction-commits) and [observe a new claim after the first transaction rolls back](../lectures/10-atomic-batch-ingestion.md#observe-a-new-claim-after-the-first-transaction-rolls-back). Trace both outcomes for workers with the same batch ID.
- [Read Committed takes a new snapshot for each read](../lectures/07-mvcc-and-isolation.md#read-committed-takes-a-new-snapshot-for-each-read) and [lock a row and observe the wait](../lectures/08-row-locks-and-deadlocks.md#lock-a-row-and-observe-the-wait). Use a separate observer to distinguish visibility from blocking while writes are pending.
- [Keep a consistent order for overlapping batches](../lectures/10-atomic-batch-ingestion.md#keep-a-consistent-order-for-overlapping-batches). For workers with different batch IDs, identify which keys can conflict in each write stage and check the lock order in both paths.
