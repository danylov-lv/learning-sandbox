# 05. Indexing JSONB and substring searches

A field archive records how each document was scanned and copied. Staff
search for a particular format at a particular position in the metadata.
They also search document labels by prefix, by substring, or by similarity
when they remember a label imperfectly. The condition answers the search
question. The index method, operator class, and indexed expression together
determine which work the index can do.

## Set up the example

Start PostgreSQL 16 using the [module setup](../README.md#setup). Open
`docker compose exec postgres psql -U sandbox -d sandbox` from the module
directory. Run the blocks in order in that session. The temporary table
uses its own data. The final rollback removes the table and any extension
installed during this example.

```sql
BEGIN;

CREATE TEMP TABLE archive_record (
    record_id integer PRIMARY KEY,
    label text COLLATE "C" NOT NULL,
    capture_info jsonb NOT NULL
);

INSERT INTO archive_record
SELECT n,
       CASE n
           WHEN 1 THEN 'wetland survey'
           WHEN 2 THEN 'wetland survy'
           WHEN 3 THEN 'coastal wetland survey'
           WHEN 4 THEN 'rewetland restoration'
           WHEN 5 THEN 'w.tland survey'
           ELSE 'box ' || md5(n::text)
       END,
       CASE
           WHEN n % 500 = 0
               THEN '{"scan":{"format":"tiff"},"copy":{"format":"jpeg"}}'::jsonb
           WHEN n % 100 = 0
               THEN '{"scan":{"format":"jpeg"},"copy":{"format":"tiff"}}'::jsonb
           ELSE '{"scan":{"format":"jpeg"},"copy":{"format":"png"}}'::jsonb
       END ||
       CASE
           WHEN n % 250 = 0 THEN jsonb_build_object('flagged', n % 500 = 0)
           ELSE '{}'::jsonb
       END
FROM generate_series(1, 30000) AS g(n);

ANALYZE archive_record;
```

Plans shown below are from PostgreSQL 16.10. Temporary table and index
accesses appear as `local` buffers when buffer reporting is enabled. Plan
choices can change with the distribution, table size, and planner settings.

## JSONB containment and existence

`jsonb` stores a parsed representation of JSON. The containment operator
`@>` checks whether the left document contains the right document's
structure and values. The right side can omit fields that are irrelevant
to the search. Here the path `scan.format` must contain the string
`"tiff"`. The test `? 'flagged'` answers a key-existence question. On an
object it reports whether a top-level key exists regardless of its value.
On a JSON array, `?` checks for a top-level string element. [JSONB containment and existence](https://www.postgresql.org/docs/16/datatype-json.html#JSON-CONTAINMENT)

```sql
SELECT record_id,
       capture_info @> '{"scan":{"format":"tiff"}}' AS scan_is_tiff,
       capture_info ? 'flagged' AS has_flag,
       capture_info -> 'flagged' AS flag_value
FROM archive_record
WHERE record_id IN (100, 250, 500)
ORDER BY record_id;
```

| record_id | scan_is_tiff | has_flag | flag_value |
| ---: | --- | --- | --- |
| 100 | false | false | SQL NULL |
| 250 | false | true | false |
| 500 | true | true | true |

Record 100 has `"tiff"` under `copy.format`. That satisfies a question
about the copy's format and leaves the scan predicate false. Record 250
has the `flagged` key with a JSON boolean value of `false`.

## GIN candidates and rechecks

An inverted index maps an extracted key to the rows that contain it.
GIN stores the row locations for each key in a posting list or, for a
larger set of locations, a posting tree. One document can contribute many
keys. An operator class defines which keys are extracted and which query
operators can use them. With the default JSONB class, `jsonb_ops`, the
keys representing the names `scan` and `format` and the value `"tiff"`
are stored independently. [GIN implementation](https://www.postgresql.org/docs/16/gin-implementation.html) · [Operator classes](https://www.postgresql.org/docs/16/indexes-opclass.html)

```sql
CREATE INDEX archive_capture_ops_idx
ON archive_record USING GIN (capture_info jsonb_ops);

EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT record_id
FROM archive_record
WHERE capture_info @> '{"scan":{"format":"tiff"}}';

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id
FROM archive_record
WHERE capture_info ? 'flagged';
```

The containment plan shows the work at each stage.

```text
Bitmap Heap Scan on archive_record (actual rows=60 loops=1)
  Recheck Cond: (capture_info @> '{"scan": {"format": "tiff"}}'::jsonb)
  Rows Removed by Index Recheck: 240
  Heap Blocks: exact=300
  ->  Bitmap Index Scan on archive_capture_ops_idx (actual rows=300 loops=1)
        Index Cond: (capture_info @> '{"scan": {"format": "tiff"}}'::jsonb)
```

The index found 300 documents containing all three keys it looked for.
For 240 of them, `"tiff"` was under `copy.format`. The heap scan read the
documents and kept the 60 with the requested structure. The bitmap tracks
exact tuple positions on all 300 visited heap pages. The operator class
still requires a recheck because those positions point to candidates.
A lossy page bitmap, covered in
[Chapter 02](02-table-scans-and-btree.md#bitmap-scans-and-rechecks), is a
separate source of extra recheck work. The existence query also used the
index and returned 120 rows.

## JSONB operator classes

`jsonb_path_ops` hashes each indexed value together with the keys on its
path. A containment predicate that names a particular path and value can
therefore retrieve a more specific candidate set. Both operator classes
can support `@>`, `@?`, and `@@`. For the JSONPath operators, the
conditions that can narrow the lookup depend on the path expression.
Standalone key-existence predicates `?`, `?|`, and `?&` use
`jsonb_ops`. Searches for structures such as `{"scan":{}}` are also a
poor fit for `jsonb_path_ops` because it creates no keys for a structure
with no values. [JSONB indexing](https://www.postgresql.org/docs/16/datatype-json.html#JSON-INDEXING)

Replace the first index in the example to compare plans with one class at
a time.

```sql
DROP INDEX archive_capture_ops_idx;

CREATE INDEX archive_capture_path_idx
ON archive_record USING GIN (capture_info jsonb_path_ops);

EXPLAIN (ANALYZE, BUFFERS, COSTS OFF, TIMING OFF)
SELECT record_id
FROM archive_record
WHERE capture_info @> '{"scan":{"format":"tiff"}}';

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id
FROM archive_record
WHERE capture_info ? 'flagged';
```

The containment bitmap dropped from 300 candidates to 60 and visited 60
heap pages. All 60 rows passed the recheck in this run. The existence
query still returned 120 rows, this time through a sequential scan.
Choose the class from the predicates your workload actually runs.
Inserts and updates can add many index entries per row. GIN can batch
some of that work in a pending list, which searches also have to consult.
[GIN fast update](https://www.postgresql.org/docs/16/gin-implementation.html#GIN-FAST-UPDATE)

## Index expressions and ordering

The next predicate applies `@>` to the result of
`capture_info -> 'scan'`. The existing path index is on the entire
document. If the workload repeatedly queries the extracted object, index
that expression with an operator class for the resulting type. For this
fixture the nested-object predicate and the full-document predicate
return the same records. Check equivalence on the data shapes your
application allows before rewriting one as the other. [JSONB expression indexes](https://www.postgresql.org/docs/16/datatype-json.html#JSON-INDEXING)

```sql
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id
FROM archive_record
WHERE (capture_info -> 'scan') @> '{"format":"tiff"}';

CREATE INDEX archive_scan_format_idx
ON archive_record USING GIN ((capture_info -> 'scan') jsonb_path_ops);

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id
FROM archive_record
WHERE (capture_info -> 'scan') @> '{"format":"tiff"}';
```

The first plan scanned the table and returned 60 rows. The second used
`archive_scan_format_idx` and returned the same 60 after the heap recheck.
If a query uses `->>` instead, the extracted value is text. Its operators
and suitable index classes follow from that type.

```sql
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id, label
FROM archive_record
WHERE capture_info @> '{"scan":{"format":"tiff"}}'
ORDER BY label
LIMIT 5;
```

Here the whole-document GIN index resolved the filter. The bitmap heap
scan still returned all 60 matches to an explicit `Sort`, which used
`top-N heapsort` to keep the first five labels. The bitmap heap scan
visits pages in physical order. An order-compatible B-tree can let the
planner scan in label order and stop after enough rows pass the filter.
Its usefulness depends on how many index entries the scan must visit to
find those matches. [Indexes and ORDER BY](https://www.postgresql.org/docs/16/indexes-ordering.html)

## Prefix and substring searches

A case-sensitive prefix such as `LIKE 'wetland%'` defines a range in a
compatible text index. The example uses the `"C"` collation so a regular
B-tree can establish that range. For other locales, a class such as
`text_pattern_ops` can provide the ordering needed for a prefix match.
A case-insensitive `ILIKE` prefix beginning with letters calls for an
access path that accounts for case, such as a trigram index.
A leading wildcard lets the matching text occur anywhere in a string,
so it supplies no starting prefix for the B-tree to seek to.
[PostgreSQL 16 B-tree index types](https://www.postgresql.org/docs/16/indexes-types.html#INDEXES-TYPES-BTREE) · [Pattern operator classes](https://www.postgresql.org/docs/16/indexes-opclass.html)

```sql
CREATE INDEX archive_label_btree_idx ON archive_record (label);

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id FROM archive_record WHERE label LIKE 'wetland%';

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id FROM archive_record WHERE label ILIKE '%WeTlAnD%';
```

The prefix plan used an index range starting at `wetland` and ending
before `wetlane`, then verified the pattern on the resulting two rows.
The substring plan scanned all 30,000 rows to return four. In these
plans `~~` denotes `LIKE`, and `~~*` denotes `ILIKE`.

A trigram is a sequence of three characters. `pg_trgm` ignores non-word
characters for its general trigram extraction and includes padded word
boundaries. For a pattern search it extracts trigrams that a matching
value must contain and searches the index for candidates. `CREATE
EXTENSION` makes the operators and operator classes available in the
current database. [Trigram concepts and index support](https://www.postgresql.org/docs/16/pgtrgm.html)

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;

SELECT show_trgm('lake') AS trigrams;

CREATE INDEX archive_label_trgm_gin_idx
ON archive_record USING GIN (label gin_trgm_ops);

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id FROM archive_record WHERE label ILIKE '%WeTlAnD%';

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id FROM archive_record WHERE label ILIKE '%we%';

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id
FROM archive_record
WHERE label COLLATE "POSIX" ILIKE '%WeTlAnD%';
```

The trigrams of `lake` include `"  l"`, `" la"`, `lak`, `ake`,
and `"ke "`, where the spaces show the boundary padding. In
`'%WeTlAnD%'` the literal run supplies interior trigrams, such as
`wet` and `etl`, for the candidate search. The
GIN bitmap produced four candidates and all four matched. The pattern
`'%we%'` has no usable trigram, and the planner chose a sequential scan
for its four matches. An index scan for a pattern with no extractable
trigrams would have to search the entire trigram index. The final query
returned four matches with a sequential scan because its explicit
collation differed from the index column's collation. The index follows
the collation of its definition even when two collations give the same
answers for the fixture's strings. [Trigram index support](https://www.postgresql.org/docs/16/pgtrgm.html#PGTRGM-INDEX) · [Indexes and collations](https://www.postgresql.org/docs/16/indexes-collations.html)

## Similarity filters and distance ordering

Substring matching asks whether the supplied characters appear in order
at a matching position. Similarity scores compare trigram sets. The
`%` operator tests the configured similarity threshold. It can match
`wetland survy` for the target `wetland survey` even though that label
has no exact occurrence of the full target. [Trigram operators and settings](https://www.postgresql.org/docs/16/pgtrgm.html#PGTRGM-FUNCS-OPS)

```sql
SET LOCAL pg_trgm.similarity_threshold = 0.4;

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT record_id FROM archive_record WHERE label % 'wetland survey';

SELECT record_id, label
FROM archive_record
WHERE label % 'wetland survey'
ORDER BY record_id;
```

The GIN scan yielded five candidates, and the heap rejected one at
recheck. Records 1, 2, 3, and 5 met the threshold. Record 4 matched
`%wetland%` and scored below the threshold for the longer target
`wetland survey`.

A nearest-neighbor query asks for a fixed number of the closest labels
even if their scores are low. The operator `<->` returns one minus
trigram similarity. Both `gin_trgm_ops` and `gist_trgm_ops` can help
with trigram filtering. For distance ordering, the GiST class supports
an ordered nearest-neighbor scan of the index. Its signatures are
approximations of the indexed trigram sets. A longer signature can
narrow the search at the cost of a larger index.
[Trigram GiST and GIN index support](https://www.postgresql.org/docs/16/pgtrgm.html#PGTRGM-INDEX)

```sql
EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT label, label <-> 'wetland survey' AS distance
FROM archive_record
ORDER BY distance
LIMIT 3;

CREATE INDEX archive_label_trgm_gist_idx
ON archive_record USING GiST (label gist_trgm_ops);

EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF)
SELECT label, label <-> 'wetland survey' AS distance
FROM archive_record
ORDER BY distance
LIMIT 3;

SELECT label, label <-> 'wetland survey' AS distance
FROM archive_record
ORDER BY distance
LIMIT 3;

ROLLBACK;
```

The first nearest-neighbor plan used a sequential scan of all 30,000 rows
and a top-N sort. After the GiST index was added, the plan used that
index with an `Order By` on the distance and returned three rows to the
`Limit` without a separate sort. The query returned these distances.

| label | distance (rounded) |
| --- | ---: |
| wetland survey | 0.000 |
| wetland survy | 0.294 |
| w.tland survey | 0.333 |

## Self-check

1. A query checks both whether a `reviewed` key exists and whether a
   nested value matches. Which whole-document GIN class supports both
   operators? How could you detect candidate rejections in the plan?
2. A search changes from "find every label that contains this text" to
   "return the three closest labels." Which part of the new plan shows
   that an index can supply the requested order?

<details>
<summary>Check your reasoning</summary>

1. `jsonb_ops` supports both `?` and `@>`. Inspect the bitmap scan and
   `Rows Removed by Index Recheck` for candidates discarded in the heap.
2. Use the distance operator with a compatible GiST index. Look for
   `Order By` under the GiST `Index Scan` and check that the plan has no
   separate `Sort` node.

</details>
