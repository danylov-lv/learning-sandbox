-- Task 07: planner blindspots.
--
-- Write and apply your fix for src/given_query.sql. See README.md.
--
-- Constraints: orders, users only. No DDL/DML on products, order_items,
-- reviews, payments, inventory_events, sellers, categories.
explain (analyze, buffers) SELECT o.id, o.created_at, o.total_amount, u.email, u.full_name
FROM orders o
JOIN users u ON u.id = o.user_id
WHERE o.status = 'processing'
  AND o.created_at >= now() - interval '30 days'
ORDER BY o.created_at
LIMIT 200;

analyze orders;
