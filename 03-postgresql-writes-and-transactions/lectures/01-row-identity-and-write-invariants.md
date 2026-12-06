# 01. Row identity and write invariants

A tool-lending service registers equipment at several depots. Each depot
assigns its own inventory numbers, so two depots can both have tool 17.
Technicians record several inspections for each tool, and a field system
can send the same export file again after a failed delivery. These operations
need different keys because they refer to different things.

By the end of this chapter, you should be able to name the key for each kind
of write, choose the constraints that protect the stored rows, and identify
which changes must commit together.

## Row grain and identity

The grain of a table describes what one row represents. A key identifies
one row at that grain. Write the grain in a sentence before choosing the
columns. Ask which values can repeat legitimately and which must stay stable
when the same item is seen again.

| Kind of key | What it identifies | Example |
| --- | --- | --- |
| Entity key | One registered tool | `(depot_code, asset_no)` because the asset number is local to a depot |
| Event key | One inspection of a tool | `(depot_code, asset_no, inspection_no)` because each tool has its own inspection sequence |
| Batch key | One export that a source can deliver more than once | `(source_id, export_id)` because the source assigns the export ID and keeps it stable across delivery attempts |

Several inspections can belong to one tool. An export can carry several
inspections, and two exports can contain the same inspection. The event key
lets the database recognize that overlap even when the batch keys differ.
This example models the tool and inspection rows. The export key describes
the delivery contract that would apply if the service kept a batch record.
[Row grain and join cardinality](../../01-sql-for-analytics/lectures/01-grain-joins-and-aggregation.md#row-grain-and-join-cardinality)

## Constraints that protect a write

Start PostgreSQL using the [lecture setup](../Lectures.md#run-the-lecture-examples).
From the module directory, open one session with
`docker compose exec postgres psql -X -U sandbox -d sandbox`. Run the example
with psql's default autocommit setting. The schema contains only the
chapter's example data.

```sql
CREATE SCHEMA lecture03_01;
SET search_path TO lecture03_01;

CREATE TABLE tool (
    depot_code text,
    asset_no integer,
    serial_no text NOT NULL UNIQUE,
    PRIMARY KEY (depot_code, asset_no)
);

CREATE TABLE inspection (
    depot_code text,
    asset_no integer,
    inspection_no integer CHECK (inspection_no > 0),
    duration_minutes integer NOT NULL CHECK (duration_minutes > 0),
    condition_score integer CHECK (condition_score BETWEEN 1 AND 5),
    PRIMARY KEY (depot_code, asset_no, inspection_no),
    FOREIGN KEY (depot_code, asset_no) REFERENCES tool (depot_code, asset_no)
);

INSERT INTO tool (depot_code, asset_no, serial_no) VALUES
    ('NTH', 17, 'S500'),
    ('STH', 17, 'S744');

INSERT INTO inspection (
    depot_code, asset_no, inspection_no, duration_minutes, condition_score
) VALUES
    ('NTH', 17, 1, 12, 4),
    ('NTH', 17, 2, 10, NULL),
    ('STH', 17, 1, 8, 5);
```

Each `PRIMARY KEY` makes the listed combination unique and requires a value
in every key column. The two tools can share asset number 17, and the two
inspection sequences can both start at 1. The database separately protects
the manufacturer serial number with `UNIQUE`. PostgreSQL normally treats
nulls as distinct for uniqueness checks. `NOT NULL` on `serial_no` also
requires every registered tool to have a recorded serial number.
[PostgreSQL 16 primary and unique keys](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-UNIQUE-CONSTRAINTS)

The inspection foreign key checks the whole `(depot_code, asset_no)` pair.
That pair must identify a tool that exists. The inspection primary key
already requires both columns to be non-null, so every inspection references
a tool. [PostgreSQL 16 foreign keys](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-FK)

The duration must be present and positive, so it has `NOT NULL` and `CHECK`.
The score is optional. When `condition_score` is `NULL`, the range expression
evaluates to unknown, which `CHECK` accepts. A supplied score of 6 makes the
expression false, so PostgreSQL rejects that write.
[PostgreSQL 16 CHECK and NOT NULL constraints](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-CHECK-CONSTRAINTS)

## Observe rejected writes

Run these `INSERT` statements one at a time. Each is designed to fail for a
different reason. In psql, run `\errverbose` after an error to see its
SQLSTATE. `23505` can come from either uniqueness rule in this example, so
use the reported constraint name to see which rule was violated.
[PostgreSQL 16 psql](https://www.postgresql.org/docs/16/app-psql.html)
[PostgreSQL 16 error codes](https://www.postgresql.org/docs/16/errcodes-appendix.html)

```sql
INSERT INTO tool (depot_code, asset_no, serial_no)
VALUES ('NTH', 17, 'S800');

INSERT INTO tool (depot_code, asset_no, serial_no)
VALUES ('NTH', 18, 'S744');

INSERT INTO inspection (
    depot_code, asset_no, inspection_no, duration_minutes, condition_score
) VALUES ('NTH', 17, 3, NULL, 4);

INSERT INTO inspection (
    depot_code, asset_no, inspection_no, duration_minutes, condition_score
) VALUES ('NTH', 17, 3, 10, 6);

INSERT INTO inspection (
    depot_code, asset_no, inspection_no, duration_minutes, condition_score
) VALUES ('NTH', 18, 1, 10, 4);
```

| Attempt | Rejected because | SQLSTATE |
| --- | --- | --- |
| Register `NTH` asset 17 | The depot and asset number already identify a tool | `23505` |
| Register `NTH` asset 18 with serial `S744` | The serial number belongs to a tool in `STH` | `23505` |
| Inspect `NTH` asset 17 without a duration | The duration is required | `23502` |
| Give `NTH` asset 17 a score of 6 | The score is outside the allowed range | `23514` |
| Inspect `NTH` asset 18 | The referenced tool was never registered | `23503` |

Query the stored rows after the failures.

```sql
SELECT depot_code, asset_no, inspection_no, duration_minutes, condition_score
FROM inspection
ORDER BY depot_code, asset_no, inspection_no;
```

| depot_code | asset_no | inspection_no | duration_minutes | condition_score |
| --- | ---: | ---: | ---: | ---: |
| NTH | 17 | 1 | 12 | 4 |
| NTH | 17 | 2 | 10 | `NULL` |
| STH | 17 | 1 | 8 | 5 |

These are the three original inspections. In psql's default output the
`NULL` score displays as an empty field.

## Invariants that cross rows

An invariant is a rule the database state should satisfy after every commit.
Keys and foreign keys enforce some conditions that span rows. Keep `CHECK`
expressions local to the row being inserted or updated. PostgreSQL evaluates
the check on that row's write, so it fits rules such as the valid range of an
inspection score.
[PostgreSQL 16 guidance on CHECK constraints](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-CHECK-CONSTRAINTS)

Suppose the service also stores a completed-inspection count for each depot.
The invariant is that the stored count agrees with the actual inspection rows.
If an operation records an inspection and increments the count in separate
commits, a crash between them can leave a valid new inspection and a valid
nonnegative count that disagrees with the history. A transaction makes the
two changes commit or roll back together. The statements still need to
increment the right depot's count exactly when they record a new inspection.
[PostgreSQL 16 transaction tutorial](https://www.postgresql.org/docs/16/tutorial-transactions.html)

## Self-check

1. Can `NTH` asset 17 and `STH` asset 17 both have inspection number 2?
   Explain which values make their inspection keys distinct.
2. The depot starts requiring a score for every inspection. Which existing
   row needs attention before that requirement can be enforced, and which
   constraint would enforce it?
3. A worker delivers the same inspection in two exports. Which key can
   identify the repeated event? Which key can identify a repeated delivery
   of the same export?

Clean up the example in the same session.

```sql
RESET search_path;
DROP TABLE lecture03_01.inspection, lecture03_01.tool;
DROP SCHEMA lecture03_01;
```
