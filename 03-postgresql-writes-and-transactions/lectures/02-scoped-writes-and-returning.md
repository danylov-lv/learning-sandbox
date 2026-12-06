# 02. Scoped writes and returned rows

Two community studios assign class session numbers independently. East and
West can both have a session 12. A coordinator needs to schedule a class,
correct one capacity, and remove a canceled class while preserving the other
studio's schedule.

By the end of this chapter, you should be able to predict which rows a
parameterized write will affect, choose the columns it returns, and check
that the resulting table matches the requested change.

## Identify the target row

One row represents one scheduled session at one studio. Its key is
`(studio_code, session_no)`. A predicate on `session_no` alone can match a
session at every studio. Equality on both columns identifies at most one
row because the primary key makes the pair unique.
[Row grain and identity](01-row-identity-and-write-invariants.md#row-grain-and-identity)

Use the [lecture setup](../Lectures.md#run-the-lecture-examples) and open
one `uv run python` session from the module directory. Run the Python blocks
in order in that session. The temporary table belongs to this connection.
Use autocommit so each successful statement commits on its own.

```python
import os

import psycopg

conn = psycopg.connect(
    host="127.0.0.1",
    port=int(os.environ.get("SANDBOX_03_WRITES_PORT", "54321")),
    dbname="sandbox",
    user="sandbox",
    password="sandbox",
    autocommit=True,
)
conn.execute("""
    CREATE TEMP TABLE lecture03_02_session (
        studio_code text,
        session_no integer,
        title text NOT NULL,
        seat_limit integer NOT NULL DEFAULT 8 CHECK (seat_limit > 0),
        PRIMARY KEY (studio_code, session_no)
    )
""")
conn.execute("""
    INSERT INTO lecture03_02_session (studio_code, session_no, title, seat_limit)
    VALUES
        ('east', 12, 'Woodcut Basics', 12),
        ('east', 14, 'Paper Marbling', 6),
        ('west', 12, 'Figure Drawing', 10),
        ('west', 14, 'Bookbinding', 9)
""")
```

Preview the two candidate predicates with a read. Omitting the studio code
would reach two rows.

```python
print(conn.execute("""
    SELECT studio_code, session_no
    FROM lecture03_02_session
    WHERE session_no = 12
    ORDER BY studio_code
""").fetchall())

print(conn.execute("""
    SELECT studio_code, session_no
    FROM lecture03_02_session
    WHERE studio_code = 'east' AND session_no = 12
""").fetchall())
```

```text
[('east', 12), ('west', 12)]
[('east', 12)]
```

A preview helps you spot an overly broad predicate in the current data.
The write still uses its own `WHERE` clause and executes against the state
available to that statement.
[PostgreSQL 16 UPDATE](https://www.postgresql.org/docs/16/sql-update.html)

## Bind values and insert a row

List the target columns in the `INSERT` so their mapping to supplied values
is visible. An omitted column uses its declared default, or null if it has
no default. Constraints still apply. List the output columns in
`RETURNING` in the order the caller expects. This gives the caller a stable
result shape even if the table gains other columns.
[PostgreSQL 16 INSERT](https://www.postgresql.org/docs/16/sql-insert.html)

Pass values to Psycopg as the second argument of `execute()`. The named
placeholder `%(title)s` is bound to the mapping's `title` value. Leave
placeholders unquoted and use them for values. The SQL text supplies table
names, column names, and operators. The apostrophe in the title remains part
of the value.
[Psycopg 3.2.3 parameter binding](https://github.com/psycopg/psycopg/blob/3.2.3/docs/basic/params.rst)

```python
inserted = conn.execute("""
    INSERT INTO lecture03_02_session (studio_code, session_no, title)
    VALUES (%(studio)s, %(number)s, %(title)s)
    RETURNING studio_code, session_no, title, seat_limit
""", {"studio": "east", "number": 13, "title": "Lia's Clay Class"}).fetchall()
print(inserted)
```

```text
[('east', 13, "Lia's Clay Class", 8)]
```

PostgreSQL fills the omitted capacity with the eight-seat default and
includes it in the returned row.
[PostgreSQL 16 RETURNING](https://www.postgresql.org/docs/16/dml-returning.html)

## Update a row by its full key

`SET` describes the change. `WHERE` describes its scope. Every matching row
can be updated, and omitting `WHERE` targets the entire table. The
projection in `RETURNING` uses the post-update values. Include the key when
the caller needs to verify which row changed.
[PostgreSQL 16 UPDATE](https://www.postgresql.org/docs/16/sql-update.html)

```python
updated = conn.execute("""
    UPDATE lecture03_02_session
    SET seat_limit = %(seats)s
    WHERE studio_code = %(studio)s AND session_no = %(number)s
    RETURNING studio_code, session_no, seat_limit
""", {"studio": "east", "number": 12, "seats": 16}).fetchall()
print(updated)
```

```text
[('east', 12, 16)]
```

The original East capacity was 12. The returned value is 16.

## Delete a row and handle no match

`DELETE` uses its predicate to choose rows in the same way. Its
`RETURNING` clause projects the contents of each removed row. Run the same
statement twice. The second call succeeds with an empty result because the
first removed the only matching row. The application decides whether an
already-absent row is an acceptable outcome.
[PostgreSQL 16 DELETE](https://www.postgresql.org/docs/16/sql-delete.html)

```python
delete_session = """
    DELETE FROM lecture03_02_session
    WHERE studio_code = %(studio)s AND session_no = %(number)s
    RETURNING studio_code, session_no, title
"""
canceled = {"studio": "east", "number": 14}

print(conn.execute(delete_session, canceled).fetchall())
print(conn.execute(delete_session, canceled).fetchall())
```

```text
[('east', 14, 'Paper Marbling')]
[]
```

## Verify the resulting table

For a one-row write, check the returned row's identity and values as well
as the number of returned rows. Then compare the actual table against the
expected state in the example. Include rows that share part of the target
key so a test can catch a write that reaches a neighbor. A table-wide count
can stay the same after an unintended update.

```python
print(conn.execute("""
    SELECT studio_code, session_no, title, seat_limit
    FROM lecture03_02_session
    ORDER BY studio_code, session_no
""").fetchall())
```

```text
[('east', 12, 'Woodcut Basics', 16), ('east', 13, "Lia's Clay Class", 8), ('west', 12, 'Figure Drawing', 10), ('west', 14, 'Bookbinding', 9)]
```

East 12 has the corrected capacity and East 13 has the default. The two
West rows match the fixture, and the row for East 14 is absent. In an
explicit transaction, the caller can receive rows from `RETURNING` before
commit. A later rollback discards the write.
[PostgreSQL 16 transactions](https://www.postgresql.org/docs/16/tutorial-transactions.html)

Close the connection to remove the temporary table.

```python
conn.close()
```

## Self-check

1. Which rows would the example's update return if its predicate only
   checked `session_no = 12`?
2. Which value would the insert return as `seat_limit` if the table default
   changed to 10 before the insert?
3. Would a final row count detect a capacity update to West 12? Which
   observation in the example would detect it?
