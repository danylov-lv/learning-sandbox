# Reading guide for 09. Deep Pagination

- [Read the plan tree](../lectures/01-reading-query-plans.md#read-the-plan-tree). Compare the number of rows produced beneath the limit with the number returned.
- [Index order and LIMIT](../lectures/02-table-scans-and-btree.md#index-order-and-limit). Use the actual plan to evaluate whether the existing access path supports the requested ordering.
- [Resume after a tied boundary](../lectures/08-keyset-pagination.md#resume-after-a-tied-boundary). Check your cursor contract by putting a page boundary inside a group of equal sort keys.
