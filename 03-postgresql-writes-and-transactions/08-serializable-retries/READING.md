# Reading guide for 08. Serializable retries

- [Choose and set the isolation level](../lectures/07-mvcc-and-isolation.md#choose-and-set-the-isolation-level) and [reproduce write skew in two sessions](../lectures/09-serializable-retries.md#reproduce-write-skew-in-two-sessions). Identify the condition both transactions read and explain how updates to separate rows can violate it.
- [Why Serializable rejects one transaction](../lectures/09-serializable-retries.md#why-serializable-rejects-one-transaction) and [manage a transaction with Psycopg](../lectures/03-transaction-boundaries.md#manage-a-transaction-with-psycopg). Follow the distinction between a successful statement and a successful commit.
- [Retry the whole transaction](../lectures/09-serializable-retries.md#retry-the-whole-transaction). Trace which decisions are recalculated from the new snapshot, which errors pass through, and what happens when the attempt budget runs out.
