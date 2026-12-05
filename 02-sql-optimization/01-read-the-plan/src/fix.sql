-- Task 01: read the plan.
--
-- queries/q01.sql filters orders by user_id and orders by created_at, but
-- the only index on orders is on (status) alone. Write the DDL that lets
-- Postgres serve this query without scanning the whole table, then apply
-- it against the live database yourself (this file is not run for you).
--
-- Constraints: orders, users only. No DDL/DML on products, order_items,
-- reviews, payments, inventory_events, sellers, categories.
explain (analyze, buffers) SELECT id, status, total_amount, created_at
FROM orders
WHERE user_id = 42
ORDER BY created_at DESC
LIMIT 20;

-- for WHERE user_id filtering
create index idx_orders_user_id on orders(user_id);

-- for ORDER BY created_at ordering
create index idx_orders_created_at on orders(created_at);
