# Reading guide for 11. Capstone pricing report

## CP1 — As-of converted monthly base

- [Date and timestamp semantics](../lectures/03-dates-and-time-buckets.md#date-and-timestamp-semantics). Identify the observation date used for the reference lookup.
- [Time buckets and partial periods](../lectures/03-dates-and-time-buckets.md#time-buckets-and-partial-periods). Choose the typed period key independently of the lookup date.
- [Selecting and validating temporal matches](../lectures/05-as-of-joins.md#selecting-and-validating-temporal-matches). Check the grain and the conversion before later aggregation.

## CP2 — Root category rollup and median

- [Walking a tree with a recursive CTE](../lectures/02-hierarchies-and-recursive-ctes.md#walking-a-tree-with-a-recursive-cte). Check that each starting category maps to the intended root.
- [Measurement grain and percentiles](../lectures/09-report-measures-and-reconciliation.md#measurement-grain-and-percentiles). Specify which observations each median weights and how the percentile is defined.

## CP3 — Month-over-month comparison

- [Previous and next observations](../lectures/04-windows-and-row-selection.md#previous-and-next-observations). Distinguish the previous observed row from the previous calendar period.
- [Missing rows, zero counts, and undefined ratios](../lectures/07-coverage-and-missing-observations.md#missing-rows-zero-counts-and-undefined-ratios). Interpret missing or zero baselines before computing a change.
- [Period comparisons and rounding](../lectures/09-report-measures-and-reconciliation.md#period-comparisons-and-rounding). Identify the comparison periods and the stage at which precision is applied.

## Across checkpoints

- [Report checks by stage](../lectures/09-report-measures-and-reconciliation.md#report-checks-by-stage). Check row keys, coverage, and reconciliation at each intermediate grain.
