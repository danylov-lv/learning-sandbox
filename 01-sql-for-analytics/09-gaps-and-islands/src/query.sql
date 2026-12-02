-- Task 09: gaps-and-islands
-- Expected output columns (in order): product_id, source_id, streak_snapshots, streak_start, streak_end
-- Write your query below.
with ordered_snapshots as (
    select
        ps.product_id,
        ps.source_id,
        ps.captured_at,
        ps.in_stock,
        lag(ps.in_stock, 1, null) over (
            partition by ps.product_id, ps.source_id
            order by ps.captured_at
        ) as "previous_in_stock"
    from price_snapshots ps
    order by ps.product_id, ps.source_id, ps.captured_at
),
streak_starts as (
    select
        os.*,
        case when (os.previous_in_stock is null or os.previous_in_stock = true) and os.in_stock = false then true else false end as "is_streak_start"
    from ordered_snapshots os
),
streak_groups as (
    select 
        ss.*,
        sum(ss.is_streak_start::int) over (
            partition by ss.product_id, ss.source_id
            order by ss.captured_at
            rows between unbounded preceding and current row
        ) as "streak_group_id"
    from streak_starts ss
    where ss.in_stock = false
),
grouped_streaks as (
    select
        sg.product_id,
        sg.source_id,
        sg.streak_group_id,
        count(sg.in_stock) as "streak_snapshots",
        min(sg.captured_at) as "streak_start",
        max(sg.captured_at) as "streak_end"
    from streak_groups sg
    where sg.streak_group_id > 0
    group by sg.product_id, sg.source_id, sg.streak_group_id
)
select 
    gs.product_id,
    gs.source_id,
    gs.streak_snapshots,
    gs.streak_start,
    gs.streak_end
from grouped_streaks gs
order by gs.streak_snapshots desc, gs.product_id, gs.source_id, gs.streak_start
limit 25
