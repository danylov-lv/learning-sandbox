# Reading guide for 05. COPY and staging

- [Put staging inside the import transaction](../lectures/06-copy-and-staging.md#put-staging-inside-the-import-transaction) and [stream formatted CSV with `COPY FROM STDIN`](../lectures/06-copy-and-staging.md#stream-formatted-csv-with-copy-from-stdin). Follow the lifetime of the temporary table and the flow of the existing CSV bytes into PostgreSQL.
- [Shape rows by the destination key](../lectures/06-copy-and-staging.md#shape-rows-by-the-destination-key) and [apply only newer revisions](../lectures/05-idempotent-upserts.md#apply-only-newer-revisions). Compare the two target grains and work out which version rule applies when a target row already exists.
- [Trace a COPY error through rollback](../lectures/06-copy-and-staging.md#trace-a-copy-error-through-rollback). Separate changes pending in the caller's transaction from rows that an earlier transaction committed.
