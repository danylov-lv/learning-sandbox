# 08. Reviewing a data model at scale

A recycling operator stores one receipt per truck weighing. Daily reports
sum kilograms handled at the site. As the operator adds sites, the team
considers copying reference attributes into a reporting table, partitioning
old receipts by month, and replacing full refreshes with incremental loads.

By the end of this chapter, you should be able to defend the ownership and
retention of each layer, choose what to measure before changing the design,
and show that a physical change preserves business invariants.

## Assign ownership and make rebuilds explicit

Start with the facts and rules that must survive a rebuild. Identify which
layer can authorize a correction, how to reconstruct downstream rows, and
what inputs a replacement needs. The answer depends on what the system
retains and which historical questions it promises to answer.

| Layer | Responsibility | What a rebuild requires |
| --- | --- | --- |
| Accepted receipts | Own the identity and values of weighings, including corrected receipt dates | A retained source snapshot and its ordered corrections |
| Site registry | Own site identity and effective classifications | An initial state and authorized changes sufficient for the requested dates |
| Reporting facts and aggregates | Project the receipts and applicable site versions for report queries | Input and dimension revisions, transformation rules, and a reproducible grain |
| Publication record | Identify what readers received and the known inputs used | The saved output, or the inputs and report definition needed to reproduce it |

One way to denormalize is to store the site's historical classification in
a prepared reporting table. Specify who refreshes that copy and how far a
retroactive correction can propagate. A normalized edit path can keep one
authoritative site record while the reporting table avoids repeated
temporal lookup. Measure the benefit on affected queries and weigh it
against extra storage, refresh work, and the risk of stale classifications.
[Fact loading](06-loading-and-reconciling-a-mart.md#load-the-facts-and-reconcile-by-source-key)
and [reproducing a publication](07-late-data-and-bitemporal-reporting.md#reproduce-a-publication).

Set retention from the longest required replay, correction, and publication
horizons. A receipt archive needs enough history and reference data to
rebuild the reports in scope. A deduplication register has its own horizon,
which depends on how long an old receipt can be submitted again. Record
whether archived periods can still change and where a late receipt for
such a period goes. Deleting a derived partition is recoverable only while
its rebuild inputs remain available.
[Range partitioning and retention](../../02-sql-optimization/lectures/09-range-partitioning.md#retention-and-locking).

## Measure the workload before changing the model

State what grows by 100 times. A longer history at the same arrival rate
puts different pressure on reads and storage than a larger peak arrival
rate. Reproduce the expected date ranges, data distribution, write
concurrency, and share of late arrivals. Compare the baseline and one
candidate against the same input and report contract.

| What to observe | What the result can justify testing |
| --- | --- |
| Query frequency, latency distribution, and scanned buffers for representative reports | Add or change an index, test a prepared projection, or test pruning for narrow time windows |
| Accepted write throughput, batch runtime, and age of the oldest unpublished receipt | Change batch boundaries or limit refresh work to the affected keys and periods |
| Heap, indexes, temporary space, and WAL during steady loading and catch-up | Budget room for a replacement copy, or test a retention or partitioning change |
| Runtime and reconciliation results for rebuilding and repairing the same revision | Choose a rebuild cadence or an incremental repair policy that meets the recovery budget |

Collect latency percentiles from request or benchmark samples. PostgreSQL's
`pg_stat_statements` helps identify frequent and expensive query shapes
through its counts and aggregate statistics. Use execution plans and
buffer information to investigate a representative execution. Include
burst traffic and a concurrent workload in the baseline when reports run
during ingestion.
[PostgreSQL 16 statement statistics](https://www.postgresql.org/docs/16/pgstatstatements.html#PGSTATSTATEMENTS-PG-STAT-STATEMENTS),
[EXPLAIN](https://www.postgresql.org/docs/16/using-explain.html),
and [I/O and WAL statistics](https://www.postgresql.org/docs/16/monitoring-stats.html).

For example, suppose a representative catch-up test sustains 900 receipts
per second while 600 receipts per second continue arriving. A backlog of
1.8 million receipts would take about 100 minutes to drain at those
steady rates. If the recovery budget is 45 minutes, quantify how much
work a smaller repair avoids or how much additional throughput is needed.
The estimate depends on measured sustained rates and the size of the
backlog.

## Check partition pruning and preserve event identity

Open a fresh `psql` session using the [lecture setup](../Lectures.md#run-the-lecture-examples)
and run the blocks in order. The fixture compares an authoritative receipt
table with a partitioned reporting copy. A receipt code remains the same
when the operator corrects its weighing date.

```sql
CREATE TEMP TABLE scale_receipt (
    receipt_code text PRIMARY KEY,
    weighed_on date NOT NULL,
    kilograms integer NOT NULL CHECK (kilograms >= 0)
);

CREATE TEMP TABLE receipt_projection (
    receipt_code text NOT NULL,
    weighed_on date NOT NULL,
    kilograms integer NOT NULL CHECK (kilograms >= 0),
    PRIMARY KEY (weighed_on, receipt_code)
) PARTITION BY RANGE (weighed_on);

CREATE TEMP TABLE receipt_projection_apr PARTITION OF receipt_projection
    FOR VALUES FROM ('2025-04-01') TO ('2025-05-01');

CREATE TEMP TABLE receipt_projection_may PARTITION OF receipt_projection
    FOR VALUES FROM ('2025-05-01') TO ('2025-06-01');

INSERT INTO scale_receipt VALUES
    ('R11', '2025-04-02', 125),
    ('R12', '2025-04-30', 220),
    ('R13', '2025-05-01', 80),
    ('R14', '2025-05-05', 115),
    ('R15', '2025-05-31', 210);

INSERT INTO receipt_projection (receipt_code, weighed_on, kilograms)
SELECT receipt_code, weighed_on, kilograms
FROM scale_receipt;

SELECT tableoid::regclass AS leaf, count(*) AS receipts,
       sum(kilograms) AS kilograms
FROM receipt_projection
GROUP BY tableoid
ORDER BY tableoid::regclass::text;

WITH missing AS (
    SELECT receipt_code, weighed_on, kilograms FROM scale_receipt
    EXCEPT ALL
    SELECT receipt_code, weighed_on, kilograms FROM receipt_projection
), extra AS (
    SELECT receipt_code, weighed_on, kilograms FROM receipt_projection
    EXCEPT ALL
    SELECT receipt_code, weighed_on, kilograms FROM scale_receipt
)
SELECT (SELECT count(*) FROM missing) AS missing,
       (SELECT count(*) FROM extra) AS extra;
```

| Leaf | Receipts | Kilograms |
| --- | ---: | ---: |
| `receipt_projection_apr` | 2 | 345 |
| `receipt_projection_may` | 3 | 405 |

The exact comparison returns zero missing and zero extra rows. Checking
both directions with `EXCEPT ALL` covers the values and multiplicity at this
source revision. A live rebuild also needs to account for changes after
that revision. [PostgreSQL 16 set operations](https://www.postgresql.org/docs/16/queries-union.html).

```sql
SET enable_partition_pruning = on;

EXPLAIN (COSTS OFF)
SELECT count(*), sum(kilograms)
FROM receipt_projection
WHERE weighed_on >= DATE '2025-05-01'
  AND weighed_on < DATE '2025-06-01';

EXPLAIN (COSTS OFF)
SELECT kilograms
FROM receipt_projection
WHERE receipt_code = 'R13';
```

The May report's plan scans only `receipt_projection_may`. The receipt-code
lookup has no date bound and includes both partitions. Inspect the leaf
names to verify pruning. These plans establish which partitions the
queries need on this fixture. A performance decision needs measurements
at representative data volumes and access patterns.
[PostgreSQL 16 partition pruning](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITION-PRUNING).

PostgreSQL 16 requires a parent primary or unique key to include all
partition-key columns. Its partition key must use simple columns for
those constraints. The projection's primary key therefore enforces
uniqueness of `(weighed_on, receipt_code)`. The authoritative table enforces
a single weighing per receipt code across all dates.
The difference matters when a correction crosses a partition boundary.
[PostgreSQL 16 partitioning limitations](https://www.postgresql.org/docs/16/ddl-partitioning.html#DDL-PARTITIONING-DECLARATIVE-LIMITATIONS).

```sql
BEGIN;

INSERT INTO receipt_projection (receipt_code, weighed_on, kilograms)
VALUES ('R12', DATE '2025-05-01', 220);

SELECT receipt_code, count(*) AS copies
FROM receipt_projection
WHERE receipt_code = 'R12'
GROUP BY receipt_code;

ROLLBACK;
```

The projection accepts the second row and returns two copies of `R12`
inside the transaction. Rollback restores the checked copy. Keep global
identity in an authoritative relation or in a transactionally maintained
register when you need date-partitioned facts. Updating a projection for a
corrected receipt may need to remove a row from the old period and write
one into the new period. If facts arrive late, the chosen time axis also
determines which older partitions still receive writes.

## Choose an incremental repair or a rebuild

For a bounded correction, identify affected source keys and valid
intervals from the changes. Recompute the impacted facts and dependent
totals, including old and new periods when a receipt moves. Reconcile
the result at the [source event grain](06-loading-and-reconciling-a-mart.md#load-the-facts-and-reconcile-by-source-key).
Commit the new state with its processing checkpoint so retrying the same
revision leaves the same logical result.
[Module 03 batch loader capstone](../../03-postgresql-writes-and-transactions/09-capstone-batch-loader/README.md).

When dependency changes are broad or a targeted repair would be harder to
verify, build a replacement from a known input revision. Compare exact
rows in bounded ranges and check representative reports. Catch up through
a known cutover point or pause writes for the final reconciliation, then
switch readers to the verified revision. Include storage for the
replacement, catch-up time, and any lock window in the plan.
[Migration and parity checks](../../02-sql-optimization/lectures/09-range-partitioning.md#choose-a-migration-and-verify-parity).

## Self-check

- A dashboard keeps its date filter, but a receipt lookup uses only the
  receipt code. What would you measure before choosing monthly partitions?
- The site registry corrects a past classification. Which layers and
  date ranges need a refresh, and what would you keep for an earlier
  published report?
- A correction moves a receipt from April to May. Which key remains stable,
  and what check would catch a repair that only inserted the May row?
