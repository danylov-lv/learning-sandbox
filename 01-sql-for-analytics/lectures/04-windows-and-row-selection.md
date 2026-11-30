# 04. Windows, ordering, and row selection

A tool library logs each batch of tools repaired at one of its workbenches.
The coordinator wants to compare each batch with the previous batch at the
same bench, measure each batch's share of that bench's work, and select the
strongest batches for a training session. All three questions start from the
same batch rows.

By the end of this chapter, you should be able to describe the input to a
window, choose an order for neighbor comparisons or ranking, and define a
tie policy before selecting rows. Review
[Row grain, joins, and aggregation](01-grain-joins-and-aggregation.md) for
how to identify the row key at each stage.

## Partitions and window order

Start PostgreSQL using the [module setup](../README.md#setup). From the module
directory, open one session with `docker compose exec postgres psql -U sandbox -d sandbox`.
Run the blocks in order in that session. The temporary fixture works without
the module seed data.

```sql
BEGIN;

CREATE TEMP TABLE repair_batches (
    batch_id integer PRIMARY KEY,
    bench text NOT NULL,
    processed_on date NOT NULL,
    repaired_tools integer NOT NULL CHECK (repaired_tools >= 0)
);

INSERT INTO repair_batches VALUES
    (101, 'East', '2026-02-03', 9),
    (102, 'East', '2026-02-07', 6),
    (103, 'East', '2026-02-07', 3),
    (104, 'East', '2026-02-14', 6),
    (201, 'North', '2026-02-04', 5),
    (202, 'North', '2026-02-11', 5),
    (301, 'West', '2026-02-09', 0);
```

Each row describes one batch and has the key `batch_id`. For one output row
per bench, `GROUP BY bench` collapses all batch rows at that bench into a
group. A window expression with `OVER (PARTITION BY bench)` computes a value
for each input row and keeps the batch grain. It can also run over grouped
rows. If a query first groups rows by bench and day, its windows see one
row per bench and day. Determine that input grain before choosing a window.
[PostgreSQL 16 window function tutorial](https://www.postgresql.org/docs/16/tutorial-window.html)

- `PARTITION BY` determines which rows can contribute to a calculation for
  the current row. Omitting it creates a single partition.
- An `ORDER BY` inside `OVER` defines the sequence for that window. For
  example, a chronological sequence can use the processing date first and
  a second sort key for batches on the same date.
- The query's final `ORDER BY` controls how rows appear in the result. A
  report can display the newest batches first even while a window walks
  the batches from oldest to newest.

Rows that compare equal on every window sort expression are **peers**. East
batches 102 and 103 are peers if the window orders by `processed_on` alone.
If a calculation needs a single predecessor, the window order must specify
which batch comes first. The library logs batches with increasing IDs within
each bench and date, so adding `batch_id` as the second sort key defines the
sequence within each day. If your data lacks a key that records event order,
a unique key can make the order repeatable. Treat that order as a
reporting convention unless the key is documented to preserve event order.
[PostgreSQL 16 window functions](https://www.postgresql.org/docs/16/functions-window.html)
[PostgreSQL 16 sorting rows](https://www.postgresql.org/docs/16/queries-order.html)

## Neighbors and totals

### Previous and next observations

`LAG(value)` reads the value from the preceding row in the ordered
partition. `LEAD(value)` reads from the next row. The default offset is
one row. When there is no row at that offset, the default result is
`NULL`. A nullable value can also produce `NULL` even when the
neighbor exists. Looking up a non-null row key alongside the value
distinguishes these cases.
[PostgreSQL 16 window functions](https://www.postgresql.org/docs/16/functions-window.html)

Use the named window `bench_sequence` to calculate both previous values
with the same partition and order.

```sql
SELECT bench, batch_id, processed_on, repaired_tools,
       LAG(batch_id) OVER bench_sequence AS previous_batch_id,
       LAG(repaired_tools) OVER bench_sequence AS previous_repaired_tools
FROM repair_batches
WINDOW bench_sequence AS (PARTITION BY bench ORDER BY processed_on, batch_id)
ORDER BY bench, processed_on DESC, batch_id DESC;
```

| bench | batch_id | processed_on | repaired_tools | previous_batch_id | previous_repaired_tools |
| --- | ---: | --- | ---: | ---: | ---: |
| East | 104 | 2026-02-14 | 6 | 103 | 3 |
| East | 103 | 2026-02-07 | 3 | 102 | 6 |
| East | 102 | 2026-02-07 | 6 | 101 | 9 |
| East | 101 | 2026-02-03 | 9 | NULL | NULL |
| North | 202 | 2026-02-11 | 5 | 201 | 5 |
| North | 201 | 2026-02-04 | 5 | NULL | NULL |
| West | 301 | 2026-02-09 | 0 | NULL | NULL |

The East sequence is 101, 102, 103, 104, so batch 104 shows 103 as its
predecessor even though 104 appears first in the result. The one-week
gap between 103 and 104 and the same-day tie between 102 and 103 each
span one row in that sequence. If a comparison requires the previous
calendar day, check the predecessor's date or supply a row for each day,
depending on what a missing day means.

### Shares of a total

Start with the denominator's population. To calculate a batch's share of
work at its bench, total every batch at that bench. To use the library's
work as the denominator, total across all benches with `OVER ()`. These
sums repeat on each applicable batch row. Both windows omit ordering so
each sum covers its whole partition. Adding a window `ORDER BY` gives
`SUM` a default frame that ends at the current row's last peer. That
produces a cumulative total, which chapter 06 develops in detail.
[PostgreSQL 16 window functions](https://www.postgresql.org/docs/16/functions-window.html)

```sql
WITH batch_totals AS (
    SELECT bench, batch_id, repaired_tools,
           SUM(repaired_tools) OVER (PARTITION BY bench) AS bench_total,
           SUM(repaired_tools) OVER () AS library_total
    FROM repair_batches
)
SELECT bench, batch_id, repaired_tools, bench_total, library_total,
       ROUND(100.0 * repaired_tools / NULLIF(bench_total, 0), 2) AS bench_share_pct
FROM batch_totals
ORDER BY bench, batch_id;
```

| bench | batch_id | repaired_tools | bench_total | library_total | bench_share_pct |
| --- | ---: | ---: | ---: | ---: | ---: |
| East | 101 | 9 | 24 | 34 | 37.50 |
| East | 102 | 6 | 24 | 34 | 25.00 |
| East | 103 | 3 | 24 | 34 | 12.50 |
| East | 104 | 6 | 24 | 34 | 25.00 |
| North | 201 | 5 | 10 | 34 | 50.00 |
| North | 202 | 5 | 10 | 34 | 50.00 |
| West | 301 | 0 | 0 | 34 | NULL |

The decimal literal `100.0` keeps the division fractional. West's share is
undefined because its total is zero, so `NULLIF` makes the denominator
`NULL`. A `WHERE` inside `batch_totals` changes both totals. To display a
subset of batches with their original shares, filter in the outer query
after the totals have been calculated.
[PostgreSQL 16 arithmetic operators](https://www.postgresql.org/docs/16/functions-math.html)
[PostgreSQL 16 conditional expressions](https://www.postgresql.org/docs/16/functions-conditional.html#FUNCTIONS-NULLIF)
[PostgreSQL 16 window function tutorial](https://www.postgresql.org/docs/16/tutorial-window.html)

## Ranking and deterministic row selection

For training, the library can reserve up to two slots per bench or invite
every batch tied at a qualifying score. Define the tie policy before
choosing the function. Here the score is the number of repaired tools.

- `ROW_NUMBER()` assigns each row a different position, starting at one.
  Include a tie-breaker that produces a unique order within the partition
  when you need a repeatable choice of rows.
- `RANK()` gives peer rows the position of the first row in their peer
  group. After a tie, the next rank advances by the size of that group.
- `DENSE_RANK()` gives peer rows the same rank and advances by one at the
  next peer group.

The library awards shared ranks on the repair count alone. For a fixed
number of slots, it gives the smaller batch ID priority when counts tie.
Adding `batch_id` to either shared rank's window order would split its
score ties. Use the final `ORDER BY` to order rows with equal displayed
ranks without changing their rank values.
[PostgreSQL 16 window functions](https://www.postgresql.org/docs/16/functions-window.html)

```sql
SELECT bench, batch_id, repaired_tools,
       ROW_NUMBER() OVER (
           PARTITION BY bench ORDER BY repaired_tools DESC, batch_id
       ) AS slot_number,
       RANK() OVER (
           PARTITION BY bench ORDER BY repaired_tools DESC
       ) AS score_rank,
       DENSE_RANK() OVER (
           PARTITION BY bench ORDER BY repaired_tools DESC
       ) AS score_level
FROM repair_batches
ORDER BY bench, slot_number;
```

| bench | batch_id | repaired_tools | slot_number | score_rank | score_level |
| --- | ---: | ---: | ---: | ---: | ---: |
| East | 101 | 9 | 1 | 1 | 1 |
| East | 102 | 6 | 2 | 2 | 2 |
| East | 104 | 6 | 3 | 2 | 2 |
| East | 103 | 3 | 4 | 4 | 3 |
| North | 201 | 5 | 1 | 1 | 1 |
| North | 202 | 5 | 2 | 1 | 1 |
| West | 301 | 0 | 1 | 1 | 1 |

Filtering to `score_rank <= 2` includes both East batches tied at
second place. Filtering to `score_level <= 2` keeps every batch at the
two highest distinct scores per bench. For North, both batches share
first place and a batch at a lower score would have rank 3 and level 2.

### Filtering a window result

Compute the window value in a CTE or subquery and apply the cutoff in
the next query level. At the same level, `WHERE` has already determined
which rows the window can see, so a window function cannot appear there.
Put a filter inside the ranking query if it defines eligibility for the
slots. Apply it after ranking if it only controls which ranked rows the
report displays.
[PostgreSQL 16 window function tutorial](https://www.postgresql.org/docs/16/tutorial-window.html)

```sql
WITH numbered AS (
    SELECT bench, batch_id, repaired_tools,
           ROW_NUMBER() OVER (
               PARTITION BY bench ORDER BY repaired_tools DESC, batch_id
           ) AS slot_number
    FROM repair_batches
)
SELECT bench, batch_id, repaired_tools, slot_number
FROM numbered
WHERE slot_number <= 2
ORDER BY bench, slot_number;
```

| bench | batch_id | repaired_tools | slot_number |
| --- | ---: | ---: | ---: |
| East | 101 | 9 | 1 |
| East | 102 | 6 | 2 |
| North | 201 | 5 | 1 |
| North | 202 | 5 | 2 |
| West | 301 | 0 | 1 |

### Selecting one row per key

For a single batch per bench, use `slot_number = 1` in the outer
query, or use PostgreSQL's `DISTINCT ON`. It chooses the first row for
each key present in the input. The key expressions must match the
leftmost `ORDER BY` expressions. The remaining expressions decide
which row comes first within that key. Keep enough sort keys to make
that choice unique. A key with no input rows has no winner. These examples
use non-null scores. For nullable scores, decide whether to exclude those
rows from eligibility or include them with an explicit null placement
such as `DESC NULLS LAST`.
[PostgreSQL 16 SELECT DISTINCT clause](https://www.postgresql.org/docs/16/sql-select.html#SQL-DISTINCT)
[PostgreSQL 16 sorting rows](https://www.postgresql.org/docs/16/queries-order.html)

For the library, `bench` is the selection key and
`repaired_tools DESC, batch_id` chooses the winner. The outer query can
display winners from fewest to most repaired tools, independently of
the order used to select them.

```sql
SELECT bench, batch_id, repaired_tools
FROM (
    SELECT DISTINCT ON (bench) bench, batch_id, repaired_tools
    FROM repair_batches
    ORDER BY bench, repaired_tools DESC, batch_id
) AS winners
ORDER BY repaired_tools, bench;
```

| bench | batch_id | repaired_tools |
| --- | ---: | ---: |
| West | 301 | 0 |
| North | 201 | 5 |
| East | 101 | 9 |

Check the selected rows against the keys in the eligible input and
inspect tied candidates, such as the two North batches. This stage
has one row per bench. Aggregates over it describe only the winning
batches.
[Checking query stages](01-grain-joins-and-aggregation.md#checking-query-stages)

### Self-check

1. Which batch precedes East batch 104 if you filter out dates before
   February 10 inside the neighbor query? What if you apply that filter
   outside the query that calculates the predecessor?
2. If you keep only East batches with six or more repaired tools, what
   is the denominator for East batch 101 when you filter before the
   window total? What is it when you filter after?
3. What changes if the library gives the larger batch ID priority
   whenever scores tie? Check the two training slots in East and the
   single winner in North.

<details>
<summary>Check your reasoning</summary>

1. Inside the neighbor query, 104 is the first East row and has no
   predecessor. Outside it, 104 retains 103 as its predecessor.
2. Filtering before the window gives a total of 21. Filtering after
   it preserves the total of 24.
3. East's slots go to 101 and 104, and North's winner is 202. The
   shared score ranks stay the same because they order by count alone.

</details>

When you finish, roll back the fixture or close the session.

```sql
ROLLBACK;
```

[Back to the lecture index](../Lectures.md)
