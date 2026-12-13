-- Task 05: JSONB containment.
--
-- queries/q05.sql filters products.attrs with the @> containment operator.
-- No existing index supports that operator. Write the DDL that fixes it,
-- then apply it against the live database yourself (this file is not run
-- for you).
--
-- Constraints: order_items, products, reviews only. No DDL/DML on orders,
-- users, payments, inventory_events, sellers, categories.
explain (analyze, buffers) SELECT id, title, price, attrs
FROM products
WHERE attrs @> '{"brand": "Peakline"}'
  AND price < 150
ORDER BY created_at DESC
LIMIT 48;

create index idx_products_attrs on products using gin(attrs jsonb_path_ops);
