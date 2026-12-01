# Reading guide for 06. Top-N per group

- [Checking query stages](../lectures/01-grain-joins-and-aggregation.md#checking-query-stages). State what each row represents before ranking begins.
- [Fixed-depth self-joins](../lectures/02-hierarchies-and-recursive-ctes.md#fixed-depth-self-joins). Check the hierarchy level required by the grouping rule.
- [Ranking and deterministic row selection](../lectures/04-windows-and-row-selection.md#ranking-and-deterministic-row-selection). Compare a fixed number of positions with rankings that keep peers together.
- [Filtering a window result](../lectures/04-windows-and-row-selection.md#filtering-a-window-result). Decide which filters define the candidates and which use the resulting rank.
