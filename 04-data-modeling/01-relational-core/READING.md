# Reading guide for 01. Relational Core

- [Start with grain and business rules](../lectures/01-relational-modeling.md#start-with-grain-and-business-rules). Identify what one row represents and which facts belong to a relationship between entities.
- [Preserve the source and extract typed fields](../lectures/02-event-identity-and-ingestion.md#preserve-the-source-and-extract-typed-fields). Trace what the typed records retain from the source, including the original amount, currency, and both timestamps.
- [Validate identities and keep the first receipt](../lectures/02-event-identity-and-ingestion.md#validate-identities-and-keep-the-first-receipt). Follow how the example distinguishes a repeated delivery from conflicting data and retains the original arrival time on replay.
- [Maintain and reconcile a current-state projection](../lectures/03-current-state-and-lifecycles.md#maintain-and-reconcile-a-current-state-projection). Compare the information needed for a current status lookup with the information needed to reconstruct past transitions.
- [Selecting one row per key](../../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#selecting-one-row-per-key). Check how the grouping key and the ordering within a group determine what a report means by its latest observation.
- [Half-open reporting intervals](../../01-sql-for-analytics/lectures/03-dates-and-time-buckets.md#half-open-reporting-intervals). Trace which observations belong to a reporting window when their timestamps fall on its boundaries.
