# 12. Application round trips and N+1 queries

A trail crew opens a report of the highest-priority sections in its district.
For each section it needs the latest reported condition for each inspection
aspect, such as signs or drainage. The report keeps sections with no
observations and displays their conditions as an empty list.

When each section triggers another query, even a fast lookup can make the
report slow. By the end of this chapter, you should be able to measure that
growth and batch the fetch while preserving the report's rows, values, and
order. Review [client and server measurements](01-reading-query-plans.md#capture-a-comparable-baseline)
and [repeated work inside a plan](03-join-plans-and-repeated-work.md#nested-loops-and-parameterized-lookups).

## Count statements per request

Suppose a request selects the first `N` sections and then runs a lookup once
for each section. The database sees `1 + N` statements. With sequential
blocking calls, the client waits for the response each time before making
the next call. An ORM can produce the same pattern by loading a relationship
when code accesses it inside the loop.

Count application statements for one request at the point where the code
executes SQL. Compare requests that produce different numbers of parent rows.
Count a nested loop inside PostgreSQL as one client statement when it is
part of a single submitted query. Drivers can also pipeline several
statements in fewer network exchanges, so state how the client runs the
statements when reporting round trips. [Psycopg pipeline mode](https://www.psycopg.org/psycopg3/docs/advanced/pipeline.html)

When `pg_stat_statements` is enabled, sustained growth in `calls` for a
normalized lookup can help find a candidate. Its counters aggregate across
executions. Use a request-level trace or client instrumentation to confirm
that those calls occurred on the same application path. Compare the server's
execution time with client latency, which also includes network wait, result
transfer and decoding, and application work. A request measured outside the
data-access layer may also include connection-pool wait and response
serialization. [PostgreSQL 16 `pg_stat_statements` counters](https://www.postgresql.org/docs/16/pgstatstatements.html#PGSTATSTATEMENTS-PG-STAT-STATEMENTS)

## Set up the trail report

Start PostgreSQL 16 with the [module setup](../README.md#setup) and connect
with `docker compose exec postgres psql -U sandbox -d sandbox`. Run the SQL
examples in a single session so they share the same temporary tables. For the
Python example, also save this first SQL block as `trail_fixture.sql`. The
Python script creates its own copy of the temporary tables in its connection.

```sql
CREATE TEMP TABLE trail_section (
    section_id integer PRIMARY KEY,
    district text NOT NULL,
    priority integer NOT NULL
);

CREATE TEMP TABLE trail_observation (
    observation_id integer PRIMARY KEY,
    section_id integer NOT NULL REFERENCES trail_section (section_id),
    aspect text NOT NULL,
    observed_at timestamptz NOT NULL,
    condition text NOT NULL
);

INSERT INTO trail_section (section_id, district, priority) VALUES
    (31, 'west', 10), (17, 'west', 7), (45, 'west', 7), (82, 'east', 9);

INSERT INTO trail_observation VALUES
    (101, 31, 'drainage', '2026-08-01 09:00+00', 'clear'),
    (102, 31, 'drainage', '2026-08-03 09:00+00', 'blocked'),
    (103, 31, 'drainage', '2026-08-03 09:00+00', 'cleared'),
    (104, 31, 'signs',    '2026-08-02 11:00+00', 'missing'),
    (106, 17, 'signs',    '2026-08-01 12:00+00', 'faded'),
    (107, 17, 'signs',    '2026-08-02 12:00+00', 'readable'),
    (111, 82, 'drainage', '2026-08-02 12:00+00', 'clear');
```

There is one report entry per selected section and one condition per aspect
within it. Sort sections by descending priority, then by section ID. Sort
the conditions within each section by aspect. Section `45` must still
appear. Determine the latest observation by descending timestamp and use the
larger observation ID when timestamps tie. The tie-breaker is a rule for
this report. [PostgreSQL 16 sort order](https://www.postgresql.org/docs/16/queries-order.html)

## Fetch a set of keys and choose the latest row

Fetch the ordered parent rows once and pass their keys to one child query.
For a small batch, Psycopg can bind a Python list as a PostgreSQL array.
`= ANY(%s::integer[])` tests membership in that array. The parameter carries
values, while the SQL text keeps its shape. Large batches can raise memory,
sort, and transfer costs. Measure those costs with expected request sizes
before choosing between one batch, chunks, or a server-side join.
[PostgreSQL 16 array comparisons](https://www.postgresql.org/docs/16/functions-comparisons.html#FUNCTIONS-COMPARISONS-ANY-SOME) · [Psycopg array adaptation](https://www.psycopg.org/psycopg3/docs/basic/from_pg2.html#you-cannot-use-in-s-with-a-tuple)

Here is the child query with a literal array so it can run in `psql`.

```sql
SELECT DISTINCT ON (section_id, aspect)
       section_id, aspect, condition, observation_id
FROM trail_observation
WHERE section_id = ANY(ARRAY[31, 17, 45])
ORDER BY section_id, aspect, observed_at DESC, observation_id DESC;
```

| section_id | aspect | condition | observation_id |
| ---: | --- | --- | ---: |
| 17 | signs | readable | 107 |
| 31 | drainage | cleared | 103 |
| 31 | signs | missing | 104 |

`DISTINCT ON` keeps the first row of each `(section_id, aspect)` group. Put
the group expressions first in `ORDER BY`, then the preference within each
group. A timestamp alone leaves rows `102` and `103` tied. The observation ID
selects `103`. The child query's section order serves the grouping operation.
Reassemble the report from its ordered parent list to keep its priority order.
[PostgreSQL 16 `DISTINCT ON`](https://www.postgresql.org/docs/16/sql-select.html#SQL-DISTINCT) · [Selecting one row per key](../../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#selecting-one-row-per-key)

## Verify grouping and measure client latency

Save this block as `trail_report.py` alongside `trail_fixture.sql`. From
the module directory run `uv run python trail_report.py trail_fixture.sql`,
using the paths where you saved the two files. The example uses the module's
local database defaults and accepts libpq's `PGHOST`, `PGPORT`, `PGDATABASE`,
`PGUSER`, and `PGPASSWORD` environment variables.

```python
import os
import sys
from pathlib import Path
from statistics import median
from time import perf_counter

import psycopg

PARENTS = """
    SELECT section_id
    FROM trail_section
    WHERE district = 'west'
    ORDER BY priority DESC, section_id
    LIMIT %s
"""

LATEST = """
    SELECT DISTINCT ON (section_id, aspect) section_id, aspect, condition
    FROM trail_observation
    WHERE section_id = ANY(%s::integer[])
    ORDER BY section_id, aspect, observed_at DESC, observation_id DESC
"""

EXPECTED = [
    (31, [("drainage", "cleared"), ("signs", "missing")]),
    (17, [("signs", "readable")]),
    (45, []),
]


def section_ids(rows, limit):
    return [section_id for (section_id,) in rows(PARENTS, (limit,))]


def serial_report(rows, limit):
    report = []
    for section_id in section_ids(rows, limit):
        latest = rows(LATEST, ([section_id],))
        report.append((section_id, [(aspect, condition) for _, aspect, condition in latest]))
    return report


def batched_report(rows, limit):
    selected = section_ids(rows, limit)
    if not selected:
        return []

    by_section = {section_id: [] for section_id in selected}
    for section_id, aspect, condition in rows(LATEST, (selected,)):
        by_section[section_id].append((aspect, condition))
    return [(section_id, by_section[section_id]) for section_id in selected]


def measure(connection, report, limit):
    statements = 0

    def rows(query, params):
        nonlocal statements
        statements += 1
        return connection.execute(query, params).fetchall()

    started = perf_counter()
    result = report(rows, limit)
    elapsed_ms = (perf_counter() - started) * 1_000
    return result, statements, elapsed_ms


with psycopg.connect(
    host=os.environ.get("PGHOST", "localhost"),
    port=os.environ.get("PGPORT", "54302"),
    dbname=os.environ.get("PGDATABASE", "sandbox"),
    user=os.environ.get("PGUSER", "sandbox"),
    password=os.environ.get("PGPASSWORD", "sandbox"),
) as connection:
    connection.execute(Path(sys.argv[1]).read_text(encoding="utf-8"))
    for limit in (0, 1, 2, 3):
        serial, serial_count, _ = measure(connection, serial_report, limit)
        batch, batch_count, _ = measure(connection, batched_report, limit)
        assert serial == batch == EXPECTED[:limit]
        print(f"sections={len(batch)} serial={serial_count} batch={batch_count}")

    for report in (serial_report, batched_report):
        measure(connection, report, 3)
        samples = [measure(connection, report, 3)[2] for _ in range(9)]
        print(f"{report.__name__} median_ms={median(samples):.3f}")
```

The count lines from PostgreSQL 16.10 show how the two methods scale over
the fixture. The two timing lines depend on where the client and database
run and what else is using them.

```text
sections=0 serial=1 batch=1
sections=1 serial=2 batch=2
sections=2 serial=3 batch=2
sections=3 serial=4 batch=2
```

Initialize a group for every parent, including those with no child rows.
The final iteration walks `selected`, so the output order is independent of
the child query's section order. The assertions compare both paths to known
results, including an empty request, a section with an empty group, a tie
in section priority, and the timestamp tie. In an application, also compare
data types and the serialized response if callers depend on them.

The timer includes SQL, fetches, and Python grouping for one ready connection.
Database setup and connection creation are outside the timed function. In a
real request, compare a distribution of end-to-end times for both small and
large responses under comparable load. If latency stays high after calls
fall, inspect how many rows the remaining statements scan and transfer.

## Build the nested result in SQL

One statement can select the section page, identify its latest observations,
and aggregate those observations before joining them back. The intermediate
`packed` relation has one row per section with observations. The final
`LEFT JOIN` keeps the rest. If a report needs two independent child
collections, joining both raw collections to the parent can multiply rows.
For example, two observations and three open hazards on a section would
produce six combinations. Reduce each child to the intended grain before
combining the collections. [PostgreSQL 16 join semantics](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-JOIN)

```sql
WITH selected AS (
    SELECT section_id, priority
    FROM trail_section
    WHERE district = 'west'
    ORDER BY priority DESC, section_id
    LIMIT 3
), latest AS (
    SELECT DISTINCT ON (o.section_id, o.aspect)
           o.section_id, o.aspect, o.condition
    FROM trail_observation AS o
    JOIN selected AS s USING (section_id)
    ORDER BY o.section_id, o.aspect, o.observed_at DESC, o.observation_id DESC
), packed AS (
    SELECT section_id,
           jsonb_agg(jsonb_build_array(aspect, condition) ORDER BY aspect) AS conditions
    FROM latest
    GROUP BY section_id
)
SELECT s.section_id, COALESCE(p.conditions, '[]'::jsonb) AS conditions
FROM selected AS s
LEFT JOIN packed AS p USING (section_id)
ORDER BY s.priority DESC, s.section_id;
```

| section_id | conditions |
| ---: | --- |
| 31 | `[["drainage", "cleared"], ["signs", "missing"]]` |
| 17 | `[["signs", "readable"]]` |
| 45 | `[]` |

Put the condition order inside `jsonb_agg`. The outer `ORDER BY` controls
only the order of report rows. Here the `COALESCE` converts the missing
joined value to an empty array. In a write-heavy application, the one
statement also reads from one snapshot. Under `READ COMMITTED`, the two
statements in the batched approach can see commits at different times. If
the report requires a stable view across both reads, an appropriate
transaction isolation level can provide it. Compare database CPU, response
size, and caller-facing values before choosing where to aggregate.
[PostgreSQL 16 aggregate ordering](https://www.postgresql.org/docs/16/functions-aggregate.html) · [PostgreSQL 16 transaction snapshots](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED)

## Self-check

An application request reads 40 sections. For each section it runs one
query for reports and one for open hazards. A trace shows each child query
is quick on the server. How many statements does the request execute? What
two checks would distinguish a reduction in client waits from a change in
the report's contents?

<details>
<summary>Check your reasoning</summary>

It executes `1 + 2 × 40 = 81` statements. Compare request-level statement
counts and elapsed times under the same conditions. Check the two reports
against expected output that includes parent order, the order and contents
of both collections, and a section missing one collection.

</details>
