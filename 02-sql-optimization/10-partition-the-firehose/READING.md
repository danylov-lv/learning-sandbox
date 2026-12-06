# Reading guide for 10. Partition the Firehose

- [Route rows with half-open bounds](../lectures/09-range-partitioning.md#route-rows-with-half-open-bounds). Check the current data span and the next boundary against the range contract.
- [Read pruning in the plan](../lectures/09-range-partitioning.md#read-pruning-in-the-plan). Identify which partitions the query can eliminate, and which it actually scans.
- [Indexes and uniqueness on the leaves](../lectures/09-range-partitioning.md#indexes-and-uniqueness-on-the-leaves). Check which index and constraint properties the partitioned table can preserve.
- [Choose a migration and verify parity](../lectures/09-range-partitioning.md#choose-a-migration-and-verify-parity). Record the source state before migrating and use it to check the moved data.
