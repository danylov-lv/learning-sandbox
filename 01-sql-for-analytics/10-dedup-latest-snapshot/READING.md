# Reading guide for 10. Dedup latest snapshot

- [Selecting one row per key](../lectures/04-windows-and-row-selection.md#selecting-one-row-per-key). Check that the order selects one repeatable winner when observation times tie.
- [Checking query stages](../lectures/01-grain-joins-and-aggregation.md#checking-query-stages). Verify the output key and compare its population with the eligible observation keys.
