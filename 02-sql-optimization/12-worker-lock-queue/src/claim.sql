-- Claim contract (see README "What's given" for the full spec):
--   Claim up to %(batch_size)s pending rows from payments_queue_arena for
--   worker %(worker_id)s: move them to status = 'claimed', record who
--   claimed them, and RETURN the claimed ids.
--
-- This is the STOCK starting point, not a solution. Rewrite this file.

update payments_queue_arena
set status = 'claimed',
    claimed_by = %(worker_id)s,
    claimed_at = now()
where id in (
    select id
    from payments_queue_arena
    where status = 'pending'
    order by id
    limit %(batch_size)s
    for update skip locked
)
returning id
