# Reading guide for 03. Currency-normalized revenue

- [Date and timestamp semantics](../lectures/03-dates-and-time-buckets.md#date-and-timestamp-semantics). Identify the calendar date represented by an observation timestamp.
- [Time buckets and partial periods](../lectures/03-dates-and-time-buckets.md#time-buckets-and-partial-periods). Distinguish the observation date from the typed month key that groups the report.
- [Equality and effective dates](../lectures/05-as-of-joins.md#equality-and-effective-dates). Compare exact-date matches with rates that remain applicable between reference dates.
- [Selecting and validating temporal matches](../lectures/05-as-of-joins.md#selecting-and-validating-temporal-matches). Check that each observation contributes at its own applicable rate before aggregation.
