# Reading guide for 03. Savepoints

- [Observe rejected writes](../lectures/01-row-identity-and-write-invariants.md#observe-rejected-writes). Identify the error codes for the three constraint failures the exercise distinguishes.
- [Check whether the connection already has a transaction](../lectures/03-transaction-boundaries.md#check-whether-the-connection-already-has-a-transaction). Trace who owns the final commit when a function receives an active connection.
- [Recover to a savepoint](../lectures/04-savepoints-and-error-recovery.md#recover-to-a-savepoint) and [recover from a specific error in Psycopg](../lectures/04-savepoints-and-error-recovery.md#recover-from-a-specific-error-in-psycopg). Mark where recovery happens and which errors the caller should still receive.
