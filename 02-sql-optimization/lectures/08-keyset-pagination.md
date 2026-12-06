# 08. Ordering and keyset pagination

A museum catalog lists objects by display case. Each page shows three
objects, and several objects can share a case. Page 1 ends halfway through
a case, so continuing from the case number alone would lose an object. A
keyset cursor stores the full sort key of the last displayed row and uses
that key as the boundary for the next query.

## Set up the example

Start PostgreSQL 16 with the [module setup](../README.md#setup). From the
module directory, open `docker compose exec postgres psql -U sandbox -d sandbox`
and run the examples in the same session. The fixture uses a temporary
table and four objects per display case.

```sql
CREATE TEMP TABLE gallery_object (
    accession_no integer PRIMARY KEY,
    case_no integer NOT NULL,
    object_label text NOT NULL
);

INSERT INTO gallery_object (accession_no, case_no, object_label)
SELECT n, 1 + (n - 1) / 4, 'Object ' || n
FROM generate_series(1, 100000) AS source(n);

CREATE INDEX gallery_object_case_accession_idx
ON gallery_object (case_no, accession_no);

ANALYZE gallery_object;
```

## Define a unique order

Use `case_no` for the display order and the unique `accession_no` to fix
the order within each case. The pair identifies a row's position even
inside a group of ties. Keep the same filters and sort order when following
a cursor. [PostgreSQL 16 `LIMIT` and `OFFSET`](https://www.postgresql.org/docs/16/queries-limit.html)

```sql
SELECT case_no, accession_no, object_label
FROM gallery_object
ORDER BY case_no, accession_no
LIMIT 3;
```

| case_no | accession_no | object_label |
| ---: | ---: | --- |
| 1 | 1 | Object 1 |
| 1 | 2 | Object 2 |
| 1 | 3 | Object 3 |

Page 1 ends at `(1, 3)`. Using `case_no > 1` for the next page skips
object 4. Using `case_no >= 1` allows the page to start again at object 1.

## Resume after a tied boundary

Store `(1, 3)` as the continuation cursor. With both keys ascending, the
next row has a greater case number or has the same case number and a
greater accession number. The strict `>` excludes the boundary row itself.

```sql
SELECT case_no, accession_no, object_label
FROM gallery_object
WHERE (case_no, accession_no) > (1, 3)
ORDER BY case_no, accession_no
LIMIT 3;
```

| case_no | accession_no | object_label |
| ---: | ---: | --- |
| 1 | 4 | Object 4 |
| 2 | 5 | Object 5 |
| 2 | 6 | Object 6 |

PostgreSQL compares the two row constructors from left to right. It uses
the first unequal field, so `(2, 5)` comes after `(1, 3)` on case number
alone, while `(1, 4)` comes after it on accession number. If a comparison
reaches a null field before finding a difference, the result is unknown.
For nullable keys, define the position of nulls in both the sort and the
continuation predicate. The two keys here are non-null.
[PostgreSQL 16 row constructor comparison](https://www.postgresql.org/docs/16/functions-comparisons.html#ROW-WISE-COMPARISON)

## Measure work at page depth

An `OFFSET` page consumes and discards rows preceding the page. With both
queries using the same ordered index, the difference comes from where the
scan starts. Try both forms on the page after 80,000 rows. In this fixture
the 80,000th row has sort key `(20000, 80000)`.
[PostgreSQL 16 `LIMIT` and `OFFSET`](https://www.postgresql.org/docs/16/queries-limit.html)

```sql
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT case_no, accession_no, object_label
FROM gallery_object
ORDER BY case_no, accession_no
LIMIT 3 OFFSET 80000;

EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)
SELECT case_no, accession_no, object_label
FROM gallery_object
WHERE (case_no, accession_no) > (20000, 80000)
ORDER BY case_no, accession_no
LIMIT 3;
```

Both queries return case 20001 and objects 80001, 80002, and 80003 in
that order. Remove `EXPLAIN` from either query to inspect the rows. These
are excerpts from the plans observed on PostgreSQL 16.10.

```text
Limit  (cost=3263.29..3263.41 rows=3 width=20) (actual rows=3 loops=1)
  Buffers: local hit=512 read=218
  ->  Index Scan using gallery_object_case_accession_idx on gallery_object
        (cost=0.29..4079.04 rows=100000 width=20) (actual rows=80003 loops=1)
```

```text
Limit  (cost=0.29..0.56 rows=3 width=20) (actual rows=3 loops=1)
  Buffers: local hit=3
  ->  Index Scan using gallery_object_case_accession_idx on gallery_object
        (cost=0.29..1763.59 rows=20049 width=20) (actual rows=3 loops=1)
        Index Cond: (ROW(case_no, accession_no) > ROW(20000, 80000))
```

Both `Limit` nodes return three rows. Their inputs tell the performance
story. The first index scan supplies 80,003 rows, including the 80,000
that `Limit` discards. The second uses the full boundary as an `Index Cond`
and supplies three rows immediately after the boundary. The B-tree matches
the boundary and emits rows in the requested order, so the scan can stop
when the page fills. Extra filters can still make a keyset scan examine
many candidates. Inspect the condition and row counts before drawing a
conclusion from execution time. [PostgreSQL 16 indexes and ordering](https://www.postgresql.org/docs/16/indexes-ordering.html)

The same scan supplied three rows for the first page with `OFFSET 0` and
for the continuation from `(1, 3)`. To request an arbitrary numbered
page, you need its boundary from another source or an offset. Finding the
boundary with a deep offset on every request keeps the offset cost.

## Move in either direction

For the preceding page, use the **first** key of the current page. Find
rows strictly before `(1, 4)`, read the nearest three in reverse order,
and restore the display order for the result.

```sql
SELECT case_no, accession_no, object_label
FROM (
    SELECT case_no, accession_no, object_label
    FROM gallery_object
    WHERE (case_no, accession_no) < (1, 4)
    ORDER BY case_no DESC, accession_no DESC
    LIMIT 3
) AS previous_page
ORDER BY case_no, accession_no;
```

The result is objects 1, 2, and 3 in that order. A backward scan of the
same B-tree reverses both keys. If you choose mixed directions such as
`case_no ASC, accession_no DESC`, the forward boundary must allow a greater
case number or, within the same case, a **smaller** accession number. A
B-tree that supplies this mixed order needs matching key directions, or
the complete reverse of those directions. [PostgreSQL 16 indexes and ordering](https://www.postgresql.org/docs/16/indexes-ordering.html)

## Account for writes between requests

At Read Committed, each page query gets a fresh snapshot. An insertion
before the cursor stays behind the boundary, and an insertion after the
cursor can appear on a later page. Deletions remove rows from subsequent
results. An update to a sort key can move a row across the boundary and
make it repeat or disappear from a traversal.
[PostgreSQL 16 transaction isolation](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-READ-COMMITTED)

Simulate changes between page requests by modifying the temporary table
inside a transaction. Keep the cursor from the first page at `(1, 3)`.

```sql
BEGIN;

INSERT INTO gallery_object (accession_no, case_no, object_label)
VALUES (100001, 0, 'New object');

SELECT accession_no
FROM gallery_object
ORDER BY case_no, accession_no
LIMIT 3 OFFSET 3;

SELECT accession_no
FROM gallery_object
WHERE (case_no, accession_no) > (1, 3)
ORDER BY case_no, accession_no
LIMIT 3;

UPDATE gallery_object
SET case_no = 2
WHERE accession_no = 1;

SELECT accession_no
FROM gallery_object
WHERE (case_no, accession_no) > (1, 3)
ORDER BY case_no, accession_no
LIMIT 3;

ROLLBACK;
```

| Request after change | Returned accession numbers |
| --- | --- |
| Offset after insertion | 3, 4, 5 |
| Keyset after insertion | 4, 5, 6 |
| Keyset after moving object 1 | 4, 1, 5 |

The insertion shifted the offsets and repeated object 3 in the offset
page. The keyset boundary still produced the original next page until
object 1 moved across it. For a changing catalog, choose stable sort keys
when the product permits them. For an export that requires a single
consistent view, run its reads in one bounded `REPEATABLE READ` transaction.
[PostgreSQL 16 repeatable read](https://www.postgresql.org/docs/16/transaction-iso.html#XACT-REPEATABLE-READ)

## Self-check

After page 2 ends at `(2, 6)`, which three accession numbers come next in
the original fixture? If the first page has a fast plan, what should you
compare to see how the same plan behaves at a much larger offset?

<details>
<summary>Check your reasoning</summary>

Objects 7 and 8 are still in case 2. Object 9 starts case 3. Compare rows
emitted by the node feeding `Limit` and its buffer accesses. The output
page can stay at three rows while the scan supplies thousands more.

</details>
