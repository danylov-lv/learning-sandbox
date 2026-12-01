# SQL for Analytics lectures

This course assumes working knowledge of `SELECT`, `WHERE`, and basic joins.
By the end, you should be able to turn a reporting question into a sequence
of PostgreSQL 16 query stages, state what each row represents, and verify that
joins, time boundaries, and aggregation preserve the intended result. The
[module overview](README.md) describes the dataset, setup, and validators.
[SQL Optimization](../02-sql-optimization/README.md) follows this module and
covers execution plans and tuning.

## Chapter plan

The chapter numbers follow the prerequisites. Find each exercise's guide
in the reading map.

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

| Exercise | Reading guide | Status |
| --- | --- | --- |
| [01. Cross-source price spread](01-cross-source-price-spread/README.md) | [Reading guide](01-cross-source-price-spread/READING.md) | Ready |
| [02. Category tree rollup](02-category-tree-rollup/README.md) | [Reading guide](02-category-tree-rollup/READING.md) | Ready |
| [03. Currency-normalized revenue](03-currency-normalized-revenue/README.md) | [Reading guide](03-currency-normalized-revenue/READING.md) | Ready |
| [04. Price change detection](04-price-change-detection/README.md) | [Reading guide](04-price-change-detection/READING.md) | Ready |
| [05. Rolling price volatility](05-rolling-price-volatility/README.md) | [Reading guide](05-rolling-price-volatility/READING.md) | Ready |
| [06. Top-N per group](06-top-n-per-group/README.md) | [Reading guide](06-top-n-per-group/READING.md) | Ready |
| [07. Time-bucketed trends](07-time-bucketed-trends/README.md) | [Reading guide](07-time-bucketed-trends/READING.md) | Ready |
| [08. Scrape coverage](08-scrape-coverage/README.md) | [Reading guide](08-scrape-coverage/READING.md) | Ready |
| [09. Gaps and islands](09-gaps-and-islands/README.md) | [Reading guide](09-gaps-and-islands/READING.md) | Ready |
| [10. Dedup latest snapshot](10-dedup-latest-snapshot/README.md) | [Reading guide](10-dedup-latest-snapshot/READING.md) | Ready |
| [11. Capstone pricing report](11-capstone-pricing-report/README.md) | [Reading guide](11-capstone-pricing-report/READING.md) | Ready |

## Documentation plan

- Keep the module README as the entry point for setup, seed size, task order,
  and validator commands. Use this index to track chapters and guides.
- Plan `docs/schema.md` as a compact reference for the five tables. Describe
  their grains, keys, relationships, timestamp types, and rate units. Identify
  which properties the database enforces and which come from the seed or a
  specific exercise. Link to the schema and post-load constraints for details.
- Keep task requirements and checkpoint instructions in their exercise briefs.
  Publish reusable explanations in the chapters. Use independent datasets with
  stated intermediate and final outputs, and add short self-checks where a
  boundary case or a misleading aggregate would otherwise be hard to spot.

## Verification

All nine chapters and eleven exercise reading guides are available.
Chapter 01's examples were verified on PostgreSQL 16. Examples in chapters 02–09 were run on PostgreSQL 16.15,
and the results were checked against the displayed tables. The module CI
passed its required-file, solution-leak, and lock checks. The Compose
startup check is pending because the local Docker engine was unavailable.
