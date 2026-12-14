-- Task 06: trigram search.
--
-- queries/q06.sql does ILIKE '%titanium%' against products.title, a
-- leading-wildcard pattern no B-tree index can accelerate. Write the DDL
-- that fixes it (extension + index), then apply it against the live
-- database yourself (this file is not run for you).
--
-- Constraints: order_items, products, reviews only. No DDL/DML on orders,
-- users, payments, inventory_events, sellers, categories.
explain (analyze, buffers) SELECT id, title, price
FROM products
WHERE title ILIKE '%titanium%'
ORDER BY price ASC
LIMIT 50;

create extension if not exists pg_trgm;

create index idx_products_title_trgm_gin on products using gin(title gin_trgm_ops);
