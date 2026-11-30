# SQL for Analytics lectures

This course assumes working knowledge of `SELECT`, `WHERE`, and basic joins.
By the end, you should be able to turn a reporting question into a sequence
of PostgreSQL 16 query stages, state what each row represents, and verify that
joins, time boundaries, and aggregation preserve the intended result. The
[module overview](README.md) describes the dataset, setup, and validators.
[SQL Optimization](../02-sql-optimization/README.md) follows this module and
covers execution plans and tuning.

## Chapter plan

The chapter numbers follow the prerequisites. The exercise map below identifies
the sections to read for each assignment.

| Chapter | Learning outcome and planned sections | Prerequisite reading | Status and path |
| --- | --- | --- | --- |
| [01. Row grain, joins, and aggregation](lectures/01-grain-joins-and-aggregation.md) | State the expected row key at each stage and check that a join or aggregate preserves the intended population. Sections cover row grain and join cardinality, counting and conditional aggregates, and checking query stages. | [Module overview](README.md) | Published |
| [02. Hierarchies and recursive CTEs](lectures/02-hierarchies-and-recursive-ctes.md) | Map nodes to ancestors and summarize subtrees at a defined grain. Sections cover fixed-depth self-joins, recursive tree traversal, structural leaves, and subtree totals. | 01 | Published |
| [03. Dates, timestamps, and time buckets](lectures/03-dates-and-time-buckets.md) | Define a reporting calendar and place boundary events in the intended hour, ISO week, or month. Sections cover date and timestamp semantics, half-open reporting intervals, and time buckets and partial periods. | 01 | Published |
| [04. Windows, ordering, and row selection](lectures/04-windows-and-row-selection.md) | Choose a partition and ordering for neighbor comparisons, shares of totals, ranking, and selecting a single row per key. Sections cover partitions and order, neighbors and totals, and deterministic selection. | 01 | Published |
| [05. As-of joins](lectures/05-as-of-joins.md) | Match an event to the applicable version of a reference row while preserving event grain. Sections cover equality and effective dates and selecting and validating temporal matches. | 01, 03, and 04 [Selecting one row per key](lectures/04-windows-and-row-selection.md#selecting-one-row-per-key) | Published |
| [06. Window frames and rolling statistics](lectures/06-window-frames-and-rolling-statistics.md) | Predict which rows contribute to a rolling measure on irregular data and explain its behavior with a short history. Sections cover frame modes, rolling statistics, and aggregation of window results. | 03 and 04 | Published |
| [07. Coverage and missing observations](lectures/07-coverage-and-missing-observations.md) | Build the expected reporting grid and distinguish a bucket with no events from a bucket with a measured zero. Sections cover expected keys and dense time series, and missing rows, zero counts, and undefined ratios. | 01 and 03 | Published |
| [08. Runs and gaps in ordered data](lectures/08-runs-and-gaps.md) | Define continuity for an ordered stream, group adjacent observations into runs, and summarize each run. Sections cover run boundaries, transition flags, and the row-number difference method. | 04 and 06 [Frame modes, peers, and boundaries](lectures/06-window-frames-and-rolling-statistics.md#frame-modes-peers-and-boundaries) | Published |
| [09. Report measures and reconciliation](lectures/09-report-measures-and-reconciliation.md) | Build a multi-stage report with a defensible median, period-over-period change, and verifiable intermediate outputs. Sections cover measurement grain, period comparisons, and stage checks. | 01–05 and 07’s section on missing observations | Published |

## Exercise reading map

Each row points to the lecture sections that support that exercise.
The exercise briefs contain the graded requirements.

| Practice | Reading and purpose |
| --- | --- |
| [01. Cross-source price spread](01-cross-source-price-spread/) | 01 [Row grain and join cardinality](lectures/01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality) and [Counting and conditional aggregates](lectures/01-grain-joins-and-aggregation.md#counting-and-conditional-aggregates), then 02 [Fixed-depth self-joins](lectures/02-hierarchies-and-recursive-ctes.md#fixed-depth-self-joins). Track the row key through the hierarchy and decide what each count measures. |
| [02. Category tree rollup](02-category-tree-rollup/) | 02 [Walking a tree with a recursive CTE](lectures/02-hierarchies-and-recursive-ctes.md#walking-a-tree-with-a-recursive-cte) and [Structural leaves and subtree totals](lectures/02-hierarchies-and-recursive-ctes.md#structural-leaves-and-subtree-totals), then 04 [Shares of a total](lectures/04-windows-and-row-selection.md#shares-of-a-total). Distinguish category counts from product counts and their denominators. |
| [03. Currency-normalized revenue](03-currency-normalized-revenue/) | 03 [Date and timestamp semantics](lectures/03-dates-and-time-buckets.md#date-and-timestamp-semantics) and [Time buckets and partial periods](lectures/03-dates-and-time-buckets.md#time-buckets-and-partial-periods), then 05 [Equality and effective dates](lectures/05-as-of-joins.md#equality-and-effective-dates) and [Selecting and validating temporal matches](lectures/05-as-of-joins.md#selecting-and-validating-temporal-matches). Distinguish the reference lookup date from the report's period key. |
| [04. Price change detection](04-price-change-detection/) | 04 [Partitions and window order](lectures/04-windows-and-row-selection.md#partitions-and-window-order) and [Previous and next observations](lectures/04-windows-and-row-selection.md#previous-and-next-observations). Interpret the previous observation within an irregular event sequence. |
| [05. Rolling price volatility](05-rolling-price-volatility/) | 06 [Frame modes, peers, and boundaries](lectures/06-window-frames-and-rolling-statistics.md#frame-modes-peers-and-boundaries), [Rolling statistics](lectures/06-window-frames-and-rolling-statistics.md#rolling-statistics), and [Aggregating window results](lectures/06-window-frames-and-rolling-statistics.md#aggregating-window-results). Compare the input frames and account for undefined sample statistics. |
| [06. Top-N per group](06-top-n-per-group/) | 01 [Checking query stages](lectures/01-grain-joins-and-aggregation.md#checking-query-stages), 02 [Fixed-depth self-joins](lectures/02-hierarchies-and-recursive-ctes.md#fixed-depth-self-joins), and 04 [Ranking and deterministic row selection](lectures/04-windows-and-row-selection.md#ranking-and-deterministic-row-selection). Identify the grain of the input to ranking and choose how ties affect the selected rows. |
| [07. Time-bucketed trends](07-time-bucketed-trends/) | 03 [Time buckets and partial periods](lectures/03-dates-and-time-buckets.md#time-buckets-and-partial-periods) and 01 [Counting and conditional aggregates](lectures/01-grain-joins-and-aggregation.md#counting-and-conditional-aggregates). Keep track of the population behind each measure within a week. |
| [08. Scrape coverage](08-scrape-coverage/) | 03 [Half-open reporting intervals](lectures/03-dates-and-time-buckets.md#half-open-reporting-intervals) and [Series endpoints](lectures/03-dates-and-time-buckets.md#series-endpoints) define the interval and the generated starts. Read 07 [Expected keys and dense time series](lectures/07-coverage-and-missing-observations.md#expected-keys-and-dense-time-series) for the report's key population and [Missing rows, zero counts, and undefined ratios](lectures/07-coverage-and-missing-observations.md#missing-rows-zero-counts-and-undefined-ratios) for the meaning of counts and shares in each bucket. |
| [09. Gaps and islands](09-gaps-and-islands/) | 04 [Partitions and window order](lectures/04-windows-and-row-selection.md#partitions-and-window-order) and 08 [What breaks a run](lectures/08-runs-and-gaps.md#what-breaks-a-run) and [Identifying and summarizing runs](lectures/08-runs-and-gaps.md#identifying-and-summarizing-runs). Check whether the definition of continuity matches what the event stream can establish. |
| [10. Dedup latest snapshot](10-dedup-latest-snapshot/) | 04 [Selecting one row per key](lectures/04-windows-and-row-selection.md#selecting-one-row-per-key) and 01 [Checking query stages](lectures/01-grain-joins-and-aggregation.md#checking-query-stages). Verify row selection on tied inputs and check the grain after deduplication. |
| [11. Capstone pricing report](11-capstone-pricing-report/) | CP1 uses 03 [Date and timestamp semantics](lectures/03-dates-and-time-buckets.md#date-and-timestamp-semantics) and [Time buckets and partial periods](lectures/03-dates-and-time-buckets.md#time-buckets-and-partial-periods) for time keys and 05 [Selecting and validating temporal matches](lectures/05-as-of-joins.md#selecting-and-validating-temporal-matches). CP2 uses 02 [Walking a tree with a recursive CTE](lectures/02-hierarchies-and-recursive-ctes.md#walking-a-tree-with-a-recursive-cte) for ancestor mapping and 09 [Measurement grain and percentiles](lectures/09-report-measures-and-reconciliation.md#measurement-grain-and-percentiles). CP3 uses 04 [Previous and next observations](lectures/04-windows-and-row-selection.md#previous-and-next-observations), 07 [Missing rows, zero counts, and undefined ratios](lectures/07-coverage-and-missing-observations.md#missing-rows-zero-counts-and-undefined-ratios) for undefined comparisons, and 09 [Period comparisons and rounding](lectures/09-report-measures-and-reconciliation.md#period-comparisons-and-rounding). Use 09 [Report checks by stage](lectures/09-report-measures-and-reconciliation.md#report-checks-by-stage) across all three checkpoints. |

## Documentation plan

- Keep the module README as the entry point for setup, seed size, task order,
  and validator commands. Keep the chapter status and reading guides here.
- Plan `docs/schema.md` as a compact reference for the five tables. Describe
  their grains, keys, relationships, timestamp types, and rate units. Identify
  which properties the database enforces and which come from the seed or a
  specific exercise. Link to the schema and post-load constraints for details.
- Keep task requirements and checkpoint instructions in their exercise briefs.
  Publish reusable explanations in the chapters. Use independent datasets with
  stated intermediate and final outputs, and add short self-checks where a
  boundary case or a misleading aggregate would otherwise be hard to spot.

## Verification

All nine chapters are available. Chapter 01's examples were verified on
PostgreSQL 16. Examples in chapters 02–09 were run on PostgreSQL 16.15,
and the results were checked against the displayed tables. The module CI
passed its required-file, solution-leak, and lock checks. The Compose
startup check is pending because the local Docker engine was unavailable.
