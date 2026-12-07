# Baseline schema defects (spoilers)

These labels are used in the task authoring notes. The baseline DDL is in
[`seed/schema.sql`](../seed/schema.sql).

| Label | Baseline condition |
| --- | --- |
| (a) | `orders` has a low-cardinality index on `status` and lacks an access path on `(user_id, created_at)` for order history. |
| (b) | The composite index on `order_items` leads with `product_id`. No index starts with `order_id`, which leaves order-detail lookups without a usable leading key. |
| (c) | `inventory_events` is an unpartitioned time series of about nine million rows. Recent-window queries share it with retention and correction workloads. |
| (d) | `products` lacks a GIN index for JSONB containment and a trigram index for substring matches on `title`. |
| (e) | `reviews` has overlapping indexes and an index on `review_text` that the documented workload does not use. |
| (f) | Autovacuum is disabled on `orders`, `payments`, and `inventory_events`. Updates during seeding leave dead tuples and affect visibility-map coverage. |
| (g) | The initial `ANALYZE` sees only the older order mix. The seeder then loads recent orders with a different status distribution and applies status changes without refreshing the statistics. The `orders.status` target is 10. [Task 07 measurements](tasks-w1.md) distinguish target size from stale samples. |
| (h) | `orders.user_id` is `bigint` while `users.id` is `integer`. Order totals and payment amounts use `numeric(30,10)`, and both tables use `varchar(10)` for status. |
| (i) | `payments.external_ref` stores UUIDs as text and has a B-tree index used for equality lookups. The representation and index footprint are part of the capstone review. |
