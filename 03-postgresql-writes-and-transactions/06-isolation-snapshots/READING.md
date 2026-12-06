# Reading guide for 06. Isolation and snapshots

- [Manage a transaction with Psycopg](../lectures/03-transaction-boundaries.md#manage-a-transaction-with-psycopg). Identify where the reader's transaction starts and ends.
- [Read Committed takes a new snapshot for each read](../lectures/07-mvcc-and-isolation.md#read-committed-takes-a-new-snapshot-for-each-read) and [Repeatable Read keeps the first snapshot](../lectures/07-mvcc-and-isolation.md#repeatable-read-keeps-the-first-snapshot). Mark the writer's commit on a timeline and work out which snapshot each reader query uses.
- [Choose and set the isolation level](../lectures/07-mvcc-and-isolation.md#choose-and-set-the-isolation-level). Check when the requested level must be set and how PostgreSQL reports it.
