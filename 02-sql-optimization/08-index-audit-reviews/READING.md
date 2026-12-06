# Reading guide for 08. Index Audit for Reviews

- [Inventory queries and constraints](../lectures/07-workload-index-audit.md#inventory-queries-and-constraints). Map each documented read pattern and constraint to the indexes it relies on.
- [Composite B-tree scan bounds](../lectures/02-table-scans-and-btree.md#composite-b-tree-scan-bounds). Compare overlapping key prefixes against the predicates and ordering in the workload.
- [Interpret usage and measure write cost](../lectures/07-workload-index-audit.md#interpret-usage-and-measure-write-cost). Decide which conclusions the usage counters support and which need a representative observation window.
- [Validate a candidate removal](../lectures/07-workload-index-audit.md#validate-a-candidate-removal). Check the result and access path of each query after a candidate removal.
