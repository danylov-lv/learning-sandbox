-- Task 03: order detail join.
--
-- queries/q03.sql filters order_items by order_id, but the only composite
-- index on this table leads with product_id. Write the DDL that fixes this,
-- then apply it against the live database yourself (this file is not run
-- for you).
--
-- Constraints: order_items, products, reviews only. No DDL/DML on orders,
-- users, payments, inventory_events, sellers, categories.
explain (analyze, buffers) SELECT oi.id, oi.quantity, oi.unit_price, p.title
FROM order_items oi
JOIN products p ON p.id = oi.product_id
WHERE oi.order_id = 4242
ORDER BY oi.id;

create index idx_order_items_order_id on order_items(order_id);
