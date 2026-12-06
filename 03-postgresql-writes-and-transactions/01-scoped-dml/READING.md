# Reading guide for 01. Scoped DML

- [Row grain and identity](../lectures/01-row-identity-and-write-invariants.md#row-grain-and-identity). Identify the values that distinguish one observation from its neighbors.
- [Constraints that protect a write](../lectures/01-row-identity-and-write-invariants.md#constraints-that-protect-a-write). Trace how a `CHECK` rejects an invalid value and how the key defines which rows can coexist.
- [Bind values and insert a row](../lectures/02-scoped-writes-and-returning.md#bind-values-and-insert-a-row). Match the named parameters to the values you write and the `RETURNING` projection to the expected result.
- [Update a row by its full key](../lectures/02-scoped-writes-and-returning.md#update-a-row-by-its-full-key) and [delete a row and handle no match](../lectures/02-scoped-writes-and-returning.md#delete-a-row-and-handle-no-match). Check the scope of each statement and predict what it returns when the target is present or absent.
