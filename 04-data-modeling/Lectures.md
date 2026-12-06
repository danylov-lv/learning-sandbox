# Data Modeling lectures

By the end of this module, you should be able to design a relational model
from an event contract, reconstruct historical state, build a dimensional
mart, and explain how late data affects the reproducibility of reports.
The [module overview](README.md) describes the PriceWatch project and its
PostgreSQL 16 environment. Each chapter uses an independent fixture.

## Run the lecture examples

From the module directory, start PostgreSQL and open a `psql` session.

```shell
docker compose up -d --wait
docker compose exec postgres psql -X -v ON_ERROR_STOP=1 -U sandbox -d sandbox
```

Use a fresh session for each chapter and run its SQL blocks in order. Close
the session when you finish so PostgreSQL drops the temporary tables.

## Chapters

| Chapter | Learning outcome and topics | Prerequisite reading | Status |
| --- | --- | --- | --- |
| [01. Relational modeling and normalization](lectures/01-relational-modeling.md) | Derive table grains, keys, and relationships from business rules. Identify functional dependencies, use 1NF through 3NF to prevent update anomalies, and model many-to-many relationships with their own attributes and constraints. | [Module overview](README.md) and [row grain and join cardinality](../01-sql-for-analytics/lectures/01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality) | Published |
| [02. Event identity and lossless ingestion](lectures/02-event-identity-and-ingestion.md) | Design a typed load that is repeatable and preserves what downstream models need. Cover event identity, duplicate retention rules, business and arrival ordering, JSON extraction, original money and currency, and where to perform reproducible conversion. | 01, plus [PostgreSQL 16 bulk loading](https://www.postgresql.org/docs/16/populate.html) | Published |
| [03. Current state and entity lifecycles](lectures/03-current-state-and-lifecycles.md) | Model an entity's current state, repeated lifecycle transitions, and relationships that start at a specific time. Compare the cost of replaying events with maintaining derived state. Trace how a reporting window can affect access to a preceding observation. | 01–02, plus [previous and next observations](../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#previous-and-next-observations) | Published |
| [04. SCD Type 2 and point-in-time state](lectures/04-scd2-and-point-in-time-state.md) | Turn a sequence of changes into validity intervals and validate each as-of lookup. Cover initial state, partial updates, Type 1 overwrites and Type 2 versions, half-open bounds, open ends, gaps, and overlaps. | 02–03, plus [as-of joins](../01-sql-for-analytics/lectures/05-as-of-joins.md) | Published |
| [05. Facts, dimensions, and the star schema](lectures/05-facts-dimensions-and-star-schema.md) | Declare the business process and atomic fact grain before choosing measures and dimensions. Cover transaction facts, calendar dimensions, conformed dimensions, key identity across dimension versions, and how grain affects counts and averages. | 01 and 04, plus [measurement grain](../01-sql-for-analytics/lectures/09-report-measures-and-reconciliation.md#measurement-grain-and-percentiles) | Published |
| [06. Loading and reconciling a dimensional mart](lectures/06-loading-and-reconciling-a-mart.md) | Resolve the effective dimension version during fact loading. Check for missing or multiple matches, reconcile fact counts and aggregates against upstream data, and trace the effects of a late fact or a retroactive dimension change. | 02 and 04–05 | Published |
| [07. Late data and bitemporal reporting](lectures/07-late-data-and-bitemporal-reporting.md) | Apply a business-time window and a separate knowledge-time cutoff. Measure ingest lag and explain which input, dimension, and report versions are needed to reproduce a publication when corrections can arrive later. | 02, 04, and 06 | Published |
| [08. Reviewing a data model at scale](lectures/08-reviewing-a-data-model-at-scale.md) | Defend the boundaries between source data and rebuildable projections. Evaluate normalization, denormalization, history retention, and rebuild cost. Use measured write and query patterns to assess partitioning and incremental maintenance at higher volume. | 03 and 06–07, plus [range partitioning and retention](../02-sql-optimization/lectures/09-range-partitioning.md) | Published |

## Exercise reading map

| Exercise | Chapters to use | Reading guide | Status |
| --- | --- | --- | --- |
| [01. Relational Core](01-relational-core/README.md) | 01–03 for schema design, ingestion, and current-state queries. Revisit row selection and time buckets from module 01 for observation reports. | [Reading guide](01-relational-core/READING.md) | Ready |
| [02. SCD2 History](02-scd2-history/README.md) | 04 for modeling and querying validity intervals. Revisit 02–03 for event ordering and initial state. | [Reading guide](02-scd2-history/READING.md) | Ready |
| [03. Star Schema](03-star-schema/README.md) | 05–06 for dimensional design and loading. Revisit 04 for effective-version lookup. | [Reading guide](03-star-schema/READING.md) | Ready |
| [04. Bitemporal capstone](04-capstone-bitemporal/README.md) | 07 for checkpoint 1. Revisit 02–04 and 06 for checkpoint 2 on lifecycle, tracked relationships, and report consistency. Use 08 for the checkpoint 3 design review. | [Reading guide](04-capstone-bitemporal/READING.md) | Ready |

## Verification

The SQL examples in all eight chapters ran on PostgreSQL 16.10 using `psql`.

- The relational and event examples checked lossless joins, duplicate
  deliveries, receipt cutoffs, and lifecycle transitions.
- The history and mart examples checked adjacent and open-ended validity
  intervals, exclusion of overlapping versions, UTC and local calendar dates,
  and reconciliation when version lookup returned zero or multiple matches.
- The reporting example reproduced an earlier result after a retroactive
  correction and applied the correction when rerun at a later cutoff.
- The partitioning example checked row parity, partition pruning, and the
  uniqueness implications of a date-based partition key on a small fixture.

All four exercise guides are linked from the index and their exercise READMEs.
