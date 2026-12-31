-- Task 11: vacuum debt / autovacuum hygiene.
--
-- Your maintenance script. Must be runnable via psql against your own DB
-- (mixing DDL-ish maintenance commands like VACUUM / ALTER TABLE ... SET /
-- ALTER TABLE ... RESET is expected; this is not a single SELECT).
--
-- Constraints: orders, payments, inventory_events only. No DDL/DML on
-- products, order_items, reviews, users, sellers, categories.
-- Do not run this against the shared sandbox DB blindly -- read the README
-- for why VACUUM FULL needs a different decision than plain VACUUM here,
-- table by table.

alter table orders set (
    autovacuum_enabled = true,
    autovacuum_vacuum_scale_factor = 0.2,
    autovacuum_analyze_scale_factor = 0.1
);
alter table payments set (
    autovacuum_enabled = true,
    autovacuum_vacuum_scale_factor = 0.2,
    autovacuum_analyze_scale_factor = 0.1
);

vacuum orders;
vacuum payments;
vacuum inventory_events;
