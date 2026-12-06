# Reading guide for 11. Vacuum Debt

- [Inspect estimates and measure the heap](../lectures/10-vacuum-and-autovacuum.md#inspect-estimates-and-measure-the-heap). Use the right measurements to compare obsolete versions, reusable space, and relation size.
- [Compare VACUUM with a rewrite](../lectures/10-vacuum-and-autovacuum.md#compare-vacuum-with-a-rewrite). Account for the space reclaimed, the lock taken, and the cost of each option.
- [Find why cleanup falls behind](../lectures/10-vacuum-and-autovacuum.md#find-why-cleanup-falls-behind). Review per-table settings and the conditions that let maintenance fall behind.
- [Maintain partitions and parent statistics](../lectures/10-vacuum-and-autovacuum.md#maintain-partitions-and-parent-statistics). Decide which measurements to collect on leaf partitions and which statistics belong to the parent.
- [Snapshots and the visibility map](../lectures/04-covering-indexes-and-visibility.md#snapshots-and-the-visibility-map). Connect any change in heap fetches to visibility metadata after vacuuming.
