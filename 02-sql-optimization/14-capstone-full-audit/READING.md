# Reading guide for 14. Full Database Audit

## Checkpoint 1 — Diagnose and baseline

- [Inventory and baseline the workload](../lectures/13-database-workload-audit.md#inventory-and-baseline-the-workload). Record the schema, query parameters, and evidence for the initial diagnosis.
- [Capture a comparable baseline](../lectures/01-reading-query-plans.md#capture-a-comparable-baseline). Use the same measurement conditions for the stock and follow-up runs.
- [Link symptoms to causes and rank changes](../lectures/13-database-workload-audit.md#link-symptoms-to-causes-and-rank-changes). Group queries by the cause you can substantiate and rank changes by expected impact and risk.

## Checkpoint 2 — Fix the hot paths

- [Apply one change and check regressions](../lectures/13-database-workload-audit.md#apply-one-change-and-check-regressions). Rerun the workload after each change and compare plan work and latency with the baseline.
- [Validate a candidate removal](../lectures/07-workload-index-audit.md#validate-a-candidate-removal). Record what each index change costs and check the queries that depend on the current access paths.

## Checkpoint 3 — Close the audit

- [Verify maintenance after write churn](../lectures/13-database-workload-audit.md#verify-maintenance-after-write-churn). Record observable changes in cleanup, statistics, and visibility.
- [Compare `VACUUM` with a rewrite](../lectures/10-vacuum-and-autovacuum.md#compare-vacuum-with-a-rewrite). Distinguish space that becomes reusable from space returned to the filesystem.
- [Assess schema types with evidence](../lectures/13-database-workload-audit.md#assess-schema-types-with-evidence). Support type recommendations with data requirements, measurements, or plan behavior, and record the risks of changing them.
