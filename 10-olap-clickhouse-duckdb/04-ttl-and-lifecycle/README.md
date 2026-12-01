# 04 -- TTL and Lifecycle

## Backstory

Every day the scraper adds another day of price history, and nobody has
ever deleted a row. Eighteen months in, `observations_raw` is mostly cold
data nobody queries -- the dashboards care about the last few months, not
a scrape from a year and a half ago -- but it's still sitting on the same
expensive hot storage as this morning's rows. You want a retention policy:
anything older than 15 months should be dropped automatically, without a
cron job, a DELETE statement, or a human remembering to run one.

ClickHouse has this built in: a table-level `TTL` clause lets you say
"delete rows once `scraped_at` is older than N" directly in the schema,
and ClickHouse enforces it for you. The catch is *when*. A TTL is not a
background daemon sweeping the table every few seconds, and it is not
checked on every `SELECT`. It is evaluated **as part of a merge** -- the
same background process that combines small parts into bigger ones. Insert
500k rows into a table with a 15-month TTL and query it one second later,
and you will almost certainly see all 500k rows still there: nothing has
merged yet, so nothing has been checked against the TTL, let alone
deleted. In production this is fine -- merges happen constantly on their
own schedule (`merge_with_ttl_timeout` throttles how eagerly ClickHouse
retries TTL merges specifically) -- but it makes TTL impossible to observe
deterministically in a short script unless you know how to force it.

This task is about both halves: writing the TTL clause correctly, and
learning the one or two commands that force ClickHouse to actually apply
it right now, instead of waiting.

## What's given

- `src/ttl.py` -- five functions to implement, all currently `raise
  NotImplementedError`, prefixed `t04_`-style through the table name
  `t04_observations_ttl`:
  - `create_table_with_ttl(client)` -- create the TTL-bearing table.
  - `load_from_raw(client)` -- copy all of `observations_raw` into it.
  - `force_ttl(client)` -- make ClickHouse apply the TTL right now.
  - `surviving_count_query()` / `oldest_surviving_query()` -- SQL strings
    the validator runs to check what's left.
- The live stack: ClickHouse HTTP on `localhost:8309`, DB `price_history`,
  user/password `sandbox`/`sandbox`, and `observations_raw` already
  loaded (500k rows at this box's current scale, dated Jan-Jun 2025).
  `harness/common.py` gives you `ch_client()`, `ch_query()`,
  `ch_command()`.
- The retention window is fixed by this README: **15 months**, evaluated
  against `now()` at the moment the TTL is applied -- not against a fixed
  calendar date.

## What's required

Implement all five functions in `src/ttl.py`:

1. **`create_table_with_ttl(client)`** -- `DROP TABLE IF EXISTS
   t04_observations_ttl` then create it fresh: same 8 columns as
   `observations_raw`, `ENGINE = MergeTree ORDER BY (category, product_id,
   scraped_at)`, plus a table-level `TTL scraped_at + INTERVAL 15 MONTH
   DELETE`. Idempotent -- safe to call repeatedly.
2. **`load_from_raw(client)`** -- copy all rows from `observations_raw`
   unchanged. Leave removal of expired rows to ClickHouse's TTL.
3. **`force_ttl(client)`** -- force ClickHouse to actually apply the TTL
   against the current parts, so expired rows are physically removed
   before you query anything. There is more than one way to do this; see
   the docstring for the two documented mechanisms.
4. **`surviving_count_query()` / `oldest_surviving_query()`** -- return
   SQL strings (not query results): a `count()` over
   `t04_observations_ttl`, and a `min(scraped_at)` over the same table.

Try it by hand before trusting the validator -- create the table, load it,
query the count BEFORE calling `force_ttl`, then again AFTER, and watch
the number change when there are expired observations. The shared corpus
has fixed dates, so all or none of it may expire when you try it by hand.

```bash
uv run python -c "
from harness.common import ch_client, ch_query
import sys; sys.path.insert(0, 'src')
import ttl
c = ch_client()
ttl.create_table_with_ttl(c)
ttl.load_from_raw(c)
print('before force_ttl:', ch_query(ttl.surviving_count_query(), client=c))
ttl.force_ttl(c)
print('after force_ttl:', ch_query(ttl.surviving_count_query(), client=c))
print('oldest surviving:', ch_query(ttl.oldest_surviving_query(), client=c))
"
```

## Completion criteria

Run, from this task's directory:

```bash
uv run python tests/validate.py
```

The validator checks the MergeTree definition and 15-month TTL. It pauses
background merges while checking that the raw copy preserves every
observation, then inserts two control rows that are already expired and
still live, respectively. This guarantees both cases regardless of the
dates in the shared corpus.

It resumes merges, calls `force_ttl()`, and checks directly that expired
rows are physically gone and that live rows were preserved. The count and
oldest-timestamp queries must report the actual remaining data in the
table. The validator prints `PASSED` or `NOT PASSED: <reason>` and drops
the test table after the run.

## Estimated evenings

1

## Topics to read up on

- Table-level `TTL ... DELETE` in ClickHouse: syntax and semantics
- Why TTL is evaluated on merges, not on INSERT or on SELECT
- `OPTIMIZE TABLE ... FINAL` vs `ALTER TABLE ... MATERIALIZE TTL` -- what
  each one forces, and how they differ
- `merge_with_ttl_timeout` -- why ClickHouse throttles retrying TTL merges
  on its own, and what that implies for production tables you never force
- Column-level TTL vs table-level TTL (dropping a column's value vs
  dropping the whole row)
- `TTL ... GROUP BY` for rollups (aggregating old rows down instead of
  deleting them outright) -- worth knowing exists, not required here

## Off-limits

`.authoring/` (at the module root) holds the full data contract, RNG draw
order, and design rationale for every task in this module -- spoilers.
Don't read it before finishing this task.
