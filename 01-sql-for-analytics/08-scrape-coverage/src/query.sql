-- Write your query below.

with reporting_window as (
    select * from generate_series('2025-01-01 00:00:00'::timestamp, '2025-01-03 00:00:00'::timestamp - interval '1 hour', '1 hour') as t(captured_at)
),
monitored_sources as (
    select s.id as source_id from sources s where s.id in (1, 6, 9, 12)
),
report_entries as (
    select ms.source_id, rw.captured_at
    from reporting_window rw
    cross join monitored_sources ms
)
select 
    re.source_id as "source_id",
    re.captured_at as "hour_start",
    count(ps.id) as "snapshot_count",
    round(count(in_stock) filter (where ps.in_stock = true)::numeric / nullif(count(ps.id), 0), 4) as "in_stock_share"
from report_entries re
left join price_snapshots ps on re.source_id = ps.source_id and re.captured_at = date_trunc('hour', ps.captured_at)
group by re.source_id, re.captured_at
order by re.source_id, re.captured_at;
