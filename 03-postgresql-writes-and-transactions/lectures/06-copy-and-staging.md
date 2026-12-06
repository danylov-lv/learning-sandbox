# 06. COPY, staging, and set-based writes

A water utility receives a CSV of meter readings. One row describes the
volume recorded during one sampling interval. The file can contain a
repeated reading, and its delivery order can differ from the order in
which readings were taken. An archive keeps each distinct reading. A
dashboard asking for the latest reading has a different grain.

By the end of this chapter, you should be able to stream a CSV into a
temporary table, shape the staged rows to match a destination's key, and
predict the effect of a malformed input row on the transaction.

## Put staging inside the import transaction

A staging table holds input during a load. Defining the input columns as
`text` and `integer` lets PostgreSQL convert the CSV fields as they arrive.
The staging table in this example can hold repeated readings. The archive
enforces uniqueness on `(meter_id, reading_no)`.

Keep creation, loading, and reads of the temporary table on the same
connection. A temporary table belongs to its database session. PostgreSQL
normally keeps its rows across commits and drops the table when the session
ends. With `ON COMMIT DROP`, the table instead disappears at the commit
that ends the load. If an autocommit connection creates it outside a
transaction block, the creation statement commits and drops it immediately.
[PostgreSQL 16 temporary tables and ON COMMIT](https://www.postgresql.org/docs/16/sql-createtable.html)
· [Manage a transaction with Psycopg](03-transaction-boundaries.md#manage-a-transaction-with-psycopg)

Use the [lecture setup](../Lectures.md#run-the-lecture-examples). Save the
Python blocks in order as one script. The archive setup runs in autocommit
mode, and the import examples each open an explicit transaction.

```python
from io import BytesIO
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
conn.execute("CREATE SCHEMA lecture03_06")
conn.execute("""
    CREATE TABLE lecture03_06.reading_archive (
        meter_id text,
        reading_no integer,
        liters integer NOT NULL CHECK (liters >= 0),
        PRIMARY KEY (meter_id, reading_no)
    )
""")


def create_staging(conn):
    conn.execute("""
        CREATE TEMP TABLE lecture03_06_stage (
            meter_id text NOT NULL,
            reading_no integer NOT NULL,
            liters integer NOT NULL CHECK (liters >= 0)
        ) ON COMMIT DROP
    """)
```

## Stream formatted CSV with COPY FROM STDIN

`COPY FROM STDIN` takes input from the database client. With
`COPY FROM 'filename'`, the server opens the file on its own filesystem.
Use `STDIN` when Python is reading the file and sending its contents over
the connection. The column list also fixes their order. PostgreSQL 16
accepts `HEADER MATCH` to check the incoming header against those column
names in order.
[PostgreSQL 16 COPY](https://www.postgresql.org/docs/16/sql-copy.html)

Psycopg's `Copy.write()` accepts blocks from a stream already in the format
requested by `COPY`. Keep the CSV delimiters, quoting, and newlines intact.
The sample uses 32-byte reads so the tiny input spans several writes.
PostgreSQL can assemble one CSV record from data received across multiple
blocks. Use a larger block size for real files and open them in binary mode
to pass the same kind of stream. For a source that yields Python tuples,
pair `Copy.write_row()` with a plain `COPY ... FROM STDIN` command so
Psycopg can format the values itself.
[Psycopg 3.2.3 COPY](https://github.com/psycopg/psycopg/blob/3.2.3/docs/basic/copy.rst)

```python
def copy_readings(conn, source):
    with conn.cursor() as cursor:
        with cursor.copy("""
            COPY pg_temp.lecture03_06_stage (meter_id, reading_no, liters)
            FROM STDIN WITH (FORMAT CSV, HEADER MATCH)
        """) as copy:
            while chunk := source.read(32):
                copy.write(chunk)


first_file = (
    b"meter_id,reading_no,liters\n"
    b"harbor,2,29\n"
    b"ridge,1,17\n"
    b"harbor,2,29\n"
    b"harbor,1,34\n"
    b"ridge,3,12\n"
)
```

## Shape rows by the destination key

The source identifies one reading by `(meter_id, reading_no)` and assigns
larger reading numbers to later readings of the same meter. Copies of a
reading agree on `liters`. Under that contract, `SELECT DISTINCT` across
the three columns produces one row per reading. If copies can disagree,
the full-row `DISTINCT` retains both payloads for a single key and the
loader needs a validation or resolution policy.
[Identity and version contracts](05-idempotent-upserts.md#define-the-identity-and-version-contract)

The archive inserts the whole shaped set in one `INSERT ... SELECT`.
`ON CONFLICT (meter_id, reading_no) DO NOTHING` also handles readings
already archived by a previous input. `RETURNING` lets the example display
the rows inserted on each call.
[PostgreSQL 16 INSERT](https://www.postgresql.org/docs/16/sql-insert.html)

The latest-reading query uses one row per meter. `DISTINCT ON (meter_id)`
chooses the first row for each meter in the specified order. Sorting reading
numbers in descending order puts each meter's newest candidate first.
Meter `ridge` has readings 1 and 3 in the same file. Both belong in the
archive, and only reading 3 is the latest candidate for `ridge` from that
file. The result is a candidate set. A subsequent write to an existing
latest-reading table would also compare with its stored reading number.
[PostgreSQL 16 DISTINCT ON](https://www.postgresql.org/docs/16/sql-select.html#SQL-DISTINCT)
· [Selecting one row per key](../../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#selecting-one-row-per-key)
· [Apply only newer revisions](05-idempotent-upserts.md#apply-only-newer-revisions)

```python
def archive_staging(conn):
    inserted = conn.execute("""
        INSERT INTO lecture03_06.reading_archive (meter_id, reading_no, liters)
        SELECT DISTINCT meter_id, reading_no, liters
        FROM pg_temp.lecture03_06_stage
        ON CONFLICT (meter_id, reading_no) DO NOTHING
        RETURNING meter_id, reading_no, liters
    """).fetchall()
    return sorted(inserted)


with conn.transaction():
    create_staging(conn)
    copy_readings(conn, BytesIO(first_file))
    staged = conn.execute("SELECT count(*) FROM pg_temp.lecture03_06_stage")
    print("Staged rows", staged.fetchone()[0])
    print("Archived readings", archive_staging(conn))
    latest = conn.execute("""
        SELECT DISTINCT ON (meter_id) meter_id, reading_no, liters
        FROM pg_temp.lecture03_06_stage
        ORDER BY meter_id, reading_no DESC
    """).fetchall()
    print("Latest candidates", latest)
    print("Archive replay", archive_staging(conn))

stage = conn.execute("SELECT to_regclass('pg_temp.lecture03_06_stage')")
print("Staging after commit", stage.fetchone()[0])
```

```text
Staged rows 5
Archived readings [('harbor', 1, 34), ('harbor', 2, 29), ('ridge', 1, 17), ('ridge', 3, 12)]
Latest candidates [('harbor', 2, 29), ('ridge', 3, 12)]
Archive replay []
Staging after commit None
```

## Trace a COPY error through rollback

PostgreSQL 16 stops a `COPY FROM` at the first error. Here the second
transaction processes two files as one unit. It copies and archives
`harbor` reading 3 from the first file, then encounters a field that
cannot be parsed as an integer in the second file. Psycopg lets that
server error escape the COPY context and then the transaction context.
The transaction therefore rolls back the pending archive write and the
temporary table created in that transaction.
[PostgreSQL 16 COPY](https://www.postgresql.org/docs/16/sql-copy.html)
· [Transaction boundaries](03-transaction-boundaries.md#choose-the-transaction-boundary)

The demo catches the specific database error outside the transaction
context so it can show the archive afterward. Preserve this separation
when the code that owns the transaction calls a COPY helper. The helper
lets the error reach the transaction owner.

```python
next_file = b"meter_id,reading_no,liters\nharbor,3,25\n"
invalid_file = b"meter_id,reading_no,liters\nharbor,4,broken\n"

try:
    with conn.transaction():
        create_staging(conn)
        copy_readings(conn, BytesIO(next_file))
        print("Pending archive write", archive_staging(conn))
        copy_readings(conn, BytesIO(invalid_file))
except psycopg.errors.InvalidTextRepresentation as exc:
    print("COPY error", exc.sqlstate)

stage = conn.execute("SELECT to_regclass('pg_temp.lecture03_06_stage')")
print("Staging after rollback", stage.fetchone()[0])
archive = conn.execute("""
    SELECT meter_id, reading_no, liters
    FROM lecture03_06.reading_archive
    ORDER BY meter_id, reading_no
""").fetchall()
print("Archive after rollback", archive)
```

```text
Pending archive write [('harbor', 3, 25)]
COPY error 22P02
Staging after rollback None
Archive after rollback [('harbor', 1, 34), ('harbor', 2, 29), ('ridge', 1, 17), ('ridge', 3, 12)]
```

The final archive contains the four readings from the earlier committed
import. The pending row in the second transaction was visible to the
writer through `RETURNING` before the malformed data arrived.

Remove the example objects and close the connection.

```python
conn.execute("DROP TABLE lecture03_06.reading_archive")
conn.execute("DROP SCHEMA lecture03_06")
conn.close()
```

## Self-check

1. Which column or combination belongs in each destination's key for an
   archive of readings and a table of the latest readings?
2. The CSV contains `('ridge', 3, 12)` and `('ridge', 3, 19)`. What does
   full-row `DISTINCT` return, and which assumption has the input broken?
3. An importer commits after COPY, then tries to read an `ON COMMIT DROP`
   table in a new transaction. What happens to the staging table at commit?
