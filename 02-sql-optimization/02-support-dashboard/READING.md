# Reading guide for 02. Support Dashboard

- [Capture a comparable baseline](../lectures/01-reading-query-plans.md#capture-a-comparable-baseline). Use the original measurement to compare the full query under the same conditions.
- [Composite B-tree scan bounds](../lectures/02-table-scans-and-btree.md#composite-b-tree-scan-bounds). Compare how the equality and range predicates use indexes you already have.
- [Bitmap scans and rechecks](../lectures/02-table-scans-and-btree.md#bitmap-scans-and-rechecks). Identify which candidate rows reach the heap, and account for the work of producing the aggregate.
