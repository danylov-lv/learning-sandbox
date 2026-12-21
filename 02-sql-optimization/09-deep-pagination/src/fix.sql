-- Task 09: deep pagination -- optional supporting index.
--
-- The keyset rewrite in src/page_query.sql may or may not need a new index
-- to hit an efficient plan -- that depends on how well the existing
-- single-column idx_inventory_events_occurred_at serves the (occurred_at,
-- id) row-comparison predicate. Investigate with EXPLAIN (ANALYZE, BUFFERS)
-- before assuming you need this file at all.
--
-- If you do need an index, write it here and apply it against the live
-- database yourself (this file is not run for you).
--
-- Constraints: inventory_events only. No DDL/DML on any other table.
explain (analyze, buffers) SELECT id, product_id, event_type, qty_delta, occurred_at
FROM inventory_events
WHERE (occurred_at, id) < ('2025-06-12', 120000)
ORDER BY occurred_at DESC, id DESC
LIMIT 100;
