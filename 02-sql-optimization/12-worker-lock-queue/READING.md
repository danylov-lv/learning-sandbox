# Reading guide for 12. Worker Lock Queue

- [Snapshots and conflicting row locks](../lectures/11-lock-contention-and-queues.md#snapshots-and-conflicting-row-locks). Track which transaction owns the row lock and when that lock is released.
- [Find the blocking transaction](../lectures/11-lock-contention-and-queues.md#find-the-blocking-transaction). Distinguish a waiting worker from the session that is preventing it from progressing.
- [Take other work with SKIP LOCKED](../lectures/11-lock-contention-and-queues.md#take-other-work-with-skip-locked). Trace what a second worker can see and select while the first one holds a lock.
- [Recover jobs and reason about side effects](../lectures/11-lock-contention-and-queues.md#recover-jobs-and-reason-about-side-effects). Reason through a crash before commit and a crash after an external call.
