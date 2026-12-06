# Reading guide for 07. Row locks and deadlocks

- [Lock a row and observe the wait](../lectures/08-row-locks-and-deadlocks.md#lock-a-row-and-observe-the-wait). Compare an ordinary read and a locking read, then use `pg_blocking_pids()` to identify the holder and waiter.
- [Create and resolve a deadlock](../lectures/08-row-locks-and-deadlocks.md#create-and-resolve-a-deadlock). Draw the wait graph and identify the error PostgreSQL reports to the transaction it aborts.
- [Take locks in a consistent order](../lectures/08-row-locks-and-deadlocks.md#take-locks-in-a-consistent-order). Trace where the second worker waits and what both workers can commit afterward.
