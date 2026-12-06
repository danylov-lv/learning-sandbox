# Reading guide for 04. Index-Only Scan

- [Capture a comparable baseline](../lectures/01-reading-query-plans.md#capture-a-comparable-baseline). Compare with the stock run and retain the plans alongside the timings.
- [Index order and LIMIT](../lectures/02-table-scans-and-btree.md#index-order-and-limit). Check that a covering candidate can still support the access order.
- [Index keys and included columns](../lectures/04-covering-indexes-and-visibility.md#index-keys-and-included-columns). Distinguish the columns that locate rows from the columns supplied as payload.
- [Measure heap fetches before and after writes](../lectures/04-covering-indexes-and-visibility.md#measure-heap-fetches-before-and-after-writes). Read the node type and its heap fetch count together when explaining the measured result.
