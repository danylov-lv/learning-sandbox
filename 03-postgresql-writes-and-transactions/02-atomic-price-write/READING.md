# Reading guide for 02. Atomic price write

- [Choose the transaction boundary](../lectures/03-transaction-boundaries.md#choose-the-transaction-boundary). Identify the writes that must become visible together.
- [Observe commit and rollback in two sessions](../lectures/03-transaction-boundaries.md#observe-commit-and-rollback-in-two-sessions). Trace what the writer and an independent reader can see before commit, after commit, and after rollback.
- [Manage a transaction with Psycopg](../lectures/03-transaction-boundaries.md#manage-a-transaction-with-psycopg). Follow normal exit and an application exception through the context and check the connection state after each.
