# Hint 2

The planner estimates `status = 'processing'` selectivity from
`pg_stats.most_common_vals`/`most_common_freqs` for `orders.status`. Query
`pg_stats` for that column and compare the frequencies it reports against
the frequencies you get from `SELECT status, count(*) FROM orders GROUP BY
status` — for the *whole* table, and then again restricted to just the
last 30-90 days. Do the numbers for "processing" match, for either
window?

Check `pg_class.reloptions` for `orders` and compare the last manual and
automatic analysis times in `pg_stat_user_tables` with the latest data.
What do the settings and timestamps imply about the freshness of
`pg_stats`?
