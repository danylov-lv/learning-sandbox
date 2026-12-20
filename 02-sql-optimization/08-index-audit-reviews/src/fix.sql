-- Task 08: index audit on reviews.
--
-- src/workload.md documents every read pattern that actually runs against
-- reviews. Cross-reference it against the five existing indexes and write
-- the DROP INDEX statements you can justify. Apply this against the live
-- database yourself (this file is not run for you).
--
-- Constraints: order_items, products, reviews only. No DDL/DML on orders,
-- users, payments, inventory_events, sellers, categories.
select *
from pg_indexes
where tablename = 'reviews';

explain (analyze, buffers) SELECT count(*)
FROM reviews
WHERE product_id = $1;

-- no feature / query for full text search
drop index idx_reviews_review_text;

-- covered by other 2 composite indexes (product_id + created_at/rating)
drop index idx_reviews_product_id;
