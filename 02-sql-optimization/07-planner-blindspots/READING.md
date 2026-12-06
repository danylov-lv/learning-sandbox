# Reading guide for 07. Planner Blindspots

- [Account for repeated work](../lectures/01-reading-query-plans.md#account-for-repeated-work). Find the earliest large estimate error before accounting for repeated probes.
- [Refresh stale statistics](../lectures/06-selectivity-and-planner-statistics.md#refresh-stale-statistics). Use the current data and the recorded statistics to investigate whether they describe the same distribution.
- [Choose a statistics target](../lectures/06-selectivity-and-planner-statistics.md#choose-a-statistics-target). Separate the age of the statistics from the detail available in a current sample.
- [Diagnose the join inputs](../lectures/03-join-plans-and-repeated-work.md#diagnose-the-join-inputs). Trace how the estimate changes the planner's assessment of the join.
