# SQL Optimization lectures

This course assumes you can write joins and aggregates, explain what each
output row represents, and check that a rewrite preserves the result. Review
[row grain and join cardinality](../01-sql-for-analytics/lectures/01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality)
as needed. The [module overview](README.md) covers the PostgreSQL 16 setup and
the commands for recording stock baselines before changing indexes.

By the end, you should be able to identify the work behind a slow query,
measure an improvement against a reproducible baseline, and evaluate its
effects on the rest of the workload. You will also diagnose maintenance debt,
lock waits, and excess application round trips, then use that evidence to
prioritize a database audit.

## Chapters

| Chapter | Learning outcome and planned sections | Prerequisite reading | Status and path |
| --- | --- | --- | --- |
| [01. Reading and measuring query plans](lectures/01-reading-query-plans.md) | Use `EXPLAIN (ANALYZE, BUFFERS)` to locate work and capture comparable before and after measurements. Read the plan tree, startup and total cost, estimated and actual rows, `loops`, buffer hits and reads, and temporary I/O. Compare repeated timings under stated cache conditions and distinguish instrumentation from baseline timing. Cover the execution and side effects of `EXPLAIN ANALYZE`. | [Module overview](README.md) | Published |
| [02. Table scans and B-tree indexes](lectures/02-table-scans-and-btree.md) | Predict which access paths can support a filter and its ordering. Cover heap pages, sequential, index, and bitmap scans, `Index Cond` versus `Filter`, leading equalities and ranges, and ordered scans with `LIMIT`. Compare a composite index with separate indexes for the same workload. | 01 | Published |
| [03. Join plans and repeated work](lectures/03-join-plans-and-repeated-work.md) | Trace the work done by each join input and explain when additional rows change the best join strategy. Compare nested loops, hash joins, and merge joins. Examine parameterized index scans, `Memoize`, and signs of sort or hash spill. | 01–02 and [join cardinality](../01-sql-for-analytics/lectures/01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality) | Published |
| [04. Covering indexes and row visibility](lectures/04-covering-indexes-and-visibility.md) | Design a covering index and explain the heap work its plan still reports. Cover key versus `INCLUDE` columns, MVCC snapshots and tuple versions, the visibility map, and `Heap Fetches` before and after writes and vacuuming. | 01–02 | Published |
| [05. Indexing JSONB and substring searches](lectures/05-jsonb-and-substring-indexes.md) | Match an operator and expression to an index method and operator class. Cover JSONB containment and existence, GIN posting lists and bitmap rechecks, `jsonb_ops` versus `jsonb_path_ops`, and `pg_trgm` for substring and similarity search. Compare GIN and GiST for trigram search and identify remaining sort work. | 01–02 | Published |
| [06. Selectivity and planner statistics](lectures/06-selectivity-and-planner-statistics.md) | Trace an estimate error to stale statistics, limited detail, or an independence assumption. Read `pg_stats` frequencies, distinct counts, and histograms. Compare `ANALYZE`, statistics targets, and extended statistics, then recheck affected scan and join choices. | 01–03 | Published |
| [07. Designing and auditing indexes for a workload](lectures/07-workload-index-audit.md) | Explain which queries and constraints justify an index and measure the cost of keeping it. Cover workload inventory, partial and expression indexes, predicate and operator compatibility, overlapping indexes, write amplification, and the limits of usage counters. Validate candidate changes against the full documented workload. | 02 and 04–06 | Published |
| [08. Ordering and keyset pagination](lectures/08-keyset-pagination.md) | Define a cursor that can resume a page through tied sort keys and measure how a matching index affects scan work at different depths. Cover `OFFSET`, unique ordering, row-value comparisons, and the effect of writes between page requests. | 01–02 and [deterministic row selection](../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#ranking-and-deterministic-row-selection) | Published |
| [09. Range partitioning, pruning, and retention](lectures/09-range-partitioning.md) | Choose time bounds and verify which partitions a query visits. Cover routing and default partitions, pruning during planning and execution, per-partition indexes and uniqueness constraints, and retention with detach or drop. Compare copy-and-swap with approaches that keep writes available, including lock and disk costs and data parity checks. | 01–02 and [half-open time intervals](../01-sql-for-analytics/lectures/03-dates-and-time-buckets.md#half-open-reporting-intervals) | Published |
| [10. Diagnosing vacuum debt](lectures/10-vacuum-and-autovacuum.md) | Distinguish dead tuples, reusable space, and space that can be returned to the filesystem. Compare catalog estimates with `pgstattuple`, choose between `VACUUM` and `VACUUM FULL`, and assess lock and disk costs. Cover autovacuum thresholds, long-running transactions, visibility, and maintenance of leaves and parent statistics. | 04, 06, and 09 | Published |
| [11. Lock contention and concurrent work queues](lectures/11-lock-contention-and-queues.md) | Use multiple sessions to identify blockers and explain how transaction boundaries affect queue throughput. Cover commit and rollback, row locks, `pg_stat_activity`, `pg_locks`, `pg_blocking_pids()`, and concurrent claims with `SKIP LOCKED`. Trace crash and retry behavior across the database and external side effects. | 04 | Published |
| [12. Application round trips and N+1 queries](lectures/12-application-round-trips.md) | Measure how query count grows with the parent result and replace repeated calls with set-based fetching. Cover key batches, latest-row selection, application-side grouping and SQL aggregation, and checks for equivalent order, nesting, and values. Measure statement count and end-to-end latency. | 01, 03, and [selecting one row per key](../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#selecting-one-row-per-key) | Published |
| [13. Auditing a database workload](lectures/13-database-workload-audit.md) | Produce an audit that ties each proposed change to observed symptoms, shared causes, expected impact, and deployment risk. Cover inventory and baseline, cross-query prioritization, plan and latency regression checks, maintenance, and remaining risks. Evaluate numeric precision and scale, status domains, and key type mismatches using correctness, storage, and plan evidence. | 01–12 | Published |

## Exercise reading map

| Exercise | Chapters to use | Reading guide | Status |
| --- | --- | --- | --- |
| [01. Read the Plan](01-read-the-plan/README.md) | 01–02 | [Reading guide](01-read-the-plan/READING.md) | Ready |
| [02. Support Dashboard](02-support-dashboard/README.md) | 01–02 | [Reading guide](02-support-dashboard/READING.md) | Ready |
| [03. Order Detail Join](03-order-detail-join/README.md) | 01–03 | [Reading guide](03-order-detail-join/READING.md) | Ready |
| [04. Index-Only Scan](04-index-only-scan/README.md) | 01–02 and 04 | [Reading guide](04-index-only-scan/READING.md) | Ready |
| [05. JSONB Containment](05-jsonb-containment/README.md) | 02 and 05 (JSONB and GIN) | [Reading guide](05-jsonb-containment/READING.md) | Ready |
| [06. Trigram Search](06-trigram-search/README.md) | 02 and 05 (text operator classes and `pg_trgm`) | [Reading guide](06-trigram-search/READING.md) | Ready |
| [07. Planner Blindspots](07-planner-blindspots/README.md) | 01, 03, and 06 | [Reading guide](07-planner-blindspots/READING.md) | Ready |
| [08. Index Audit: Reviews](08-index-audit-reviews/README.md) | 02 and 07 | [Reading guide](08-index-audit-reviews/READING.md) | Ready |
| [09. Deep Pagination](09-deep-pagination/README.md) | 01–02 and 08 | [Reading guide](09-deep-pagination/READING.md) | Ready |
| [10. Partition the Firehose](10-partition-the-firehose/README.md) | 01 and 09 | [Reading guide](10-partition-the-firehose/READING.md) | Ready |
| [11. Vacuum Debt](11-vacuum-debt/README.md) | 04, 06, and 09–10 | [Reading guide](11-vacuum-debt/READING.md) | Ready |
| [12. Worker Lock Queue](12-worker-lock-queue/README.md) | 11 | [Reading guide](12-worker-lock-queue/READING.md) | Ready |
| [13. Kill the N+1](13-kill-the-n-plus-one/README.md) | 03 and 12 | [Reading guide](13-kill-the-n-plus-one/READING.md) | Ready |
| [14. Capstone: Full Database Audit](14-capstone-full-audit/README.md) | 13 throughout. Revisit 01 and 07 for inventory and triage, 02–07 and 09 for plan changes, and 06–07 and 10 for maintenance. | [Reading guide](14-capstone-full-audit/READING.md) | Ready |

## Verification

Executable examples in all 13 chapters ran on PostgreSQL 16.10 with
independent fixture data, including the three-session lock demonstration
and the Python statement-count comparison. The verification server used
`shared_buffers = 128MB`, `work_mem = 32MB`,
`maintenance_work_mem = 256MB`, `effective_cache_size = 4GB`, and
`track_io_timing = on`. Chapters state session-level overrides where used.
Verification covers the lecture fixtures and all 14 exercise reading guides.
