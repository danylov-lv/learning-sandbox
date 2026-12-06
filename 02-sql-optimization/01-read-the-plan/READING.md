# Reading guide for 01. Read the Plan

- [Read the plan tree](../lectures/01-reading-query-plans.md#read-the-plan-tree). Trace the evidence from the root to the operation that reads the rows. Compare estimated and actual rows at that operation.
- [Capture a comparable baseline](../lectures/01-reading-query-plans.md#capture-a-comparable-baseline). Record the stock measurements specified in the module setup before changing the schema.
- [Composite B-tree scan bounds](../lectures/02-table-scans-and-btree.md#composite-b-tree-scan-bounds). Check which conditions restrict how much of the index is scanned.
- [Index order and LIMIT](../lectures/02-table-scans-and-btree.md#index-order-and-limit). Compare the requested ordering with the order an index can provide.
