-- Task 04: index-only scan.
--
-- queries/q04.sql needs created_at, status, total_amount for one user's
-- most recent rows. Write the DDL that lets Postgres answer this entirely
-- from an index, then apply it against the live database yourself (this
-- file is not run for you).
--
-- Constraints: orders, users only. No DDL/DML on products, order_items,
-- reviews, payments, inventory_events, sellers, categories.
explain (analyze, buffers) SELECT created_at, status, total_amount
FROM orders
WHERE user_id = 42
  AND created_at >= now() - interval '365 days'
ORDER BY created_at DESC
LIMIT 25;


-- drop raw orders(user_id, created_at) index
drop index idx_orders_user_id_created_at;

-- include extra columns to fetch from index
create index idx_orders_user_id_created_at
on orders(user_id, created_at)
include (status, total_amount);
