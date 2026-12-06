# Reading guide for 03. Order Detail Join

- [Account for repeated work](../lectures/01-reading-query-plans.md#account-for-repeated-work). Read actual rows and repeat counts together to identify how much work each input performs.
- [Composite B-tree scan bounds](../lectures/02-table-scans-and-btree.md#composite-b-tree-scan-bounds). Check which leading conditions a lookup supplies to the existing index.
- [Nested loops and parameterized lookups](../lectures/03-join-plans-and-repeated-work.md#nested-loops-and-parameterized-lookups). Trace a key from the outer input into the inner scan and inspect the cost per lookup.
