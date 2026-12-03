-- Task 10: dedup-latest-snapshot
-- Expected output columns (in order): tier, currency, pair_count, avg_latest_price, in_stock_share
-- Write your query below.
with ordered_snapshots as (
    select
        *,
        row_number() over (
            partition by ps.product_id, ps.source_id
            order by ps.captured_at desc, ps.id desc
        ) as "snapshot_number"
    from price_snapshots ps
),
latest_snapshots as (
    select *
    from ordered_snapshots os
    where os.snapshot_number = 1
)
select
    s.tier,
    s.currency,
    count(*) as "pair_count",
    round(avg(ls.price), 2) as "avg_latest_price",
    round((count(*) filter (where ls.in_stock = true))::numeric / nullif(count(*), 0), 4) as "in_stock_share"
from latest_snapshots ls
right join sources s on s.id = ls.source_id
group by s.tier, s.currency
order by s.tier, s.currency;
