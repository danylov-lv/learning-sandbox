-- Task 11: capstone-pricing-report
-- Expected output columns (in order): month, root_name, distinct_products, snapshot_count, median_price_usd, mom_median_change_pct, in_stock_share
-- Write your query below.
with recursive category_tree as (
    select
        c.*,
        c.id as "root_id",
        c.name as "root_name"
    from categories c
    where c.level = 0

    union all

    select
        cc.*,
        ct.root_id,
        ct.root_name
    from categories cc
    join category_tree ct on ct.id = cc.parent_id
),
normalized_snapshots as (
    select
        ps.id, ps.product_id, ps.source_id, ps.captured_at, ps.price, ps.currency, ps.in_stock,
        ps.price * r.rate_to_usd as "price_usd",
        date_trunc('month', ps.captured_at)::date as "month"
    from price_snapshots ps
    left join lateral (
        select *
        from exchange_rates er
        where er.currency = ps.currency
        and er.rate_date <= ps.captured_at::date
        order by er.rate_date desc
        limit 1
    ) as r on true
),
root_category_snapshots as (
    select
        ns.*,
        ct.root_id,
        ct.root_name
    from normalized_snapshots ns
    join products p on p.id = ns.product_id
    join category_tree ct on p.category_id = ct.id
),
month_root_grouped as (
    select
        rcs.month,
        rcs.root_name,
        count(distinct rcs.product_id) as "distinct_products",
        count(*) as "snapshot_count",
        round((percentile_cont(0.5) within group (order by rcs.price_usd))::numeric, 2) as "median_price_usd",
        lag(round((percentile_cont(0.5) within group (order by rcs.price_usd))::numeric, 2), 1, null) over (
            partition by rcs.root_name
            order by rcs.month
        ) as "prev_median_price_usd",
        round((count(*) filter (where rcs.in_stock = true))::numeric / nullif(count(*), 0), 4) as "in_stock_share"
    from root_category_snapshots rcs
    group by rcs.month, rcs.root_name
    order by rcs.month, rcs.root_name
)
select
    mrg.month,
    mrg.root_name,
    mrg.distinct_products,
    mrg.snapshot_count,
    mrg.median_price_usd,
    round((mrg.median_price_usd - mrg.prev_median_price_usd) / nullif(mrg.prev_median_price_usd, 0) * 100, 2) as "mom_median_change_pct",
    mrg.in_stock_share
from month_root_grouped mrg;
