# 05. Idempotent writes and late events

A parks office publishes the latest access notice for each trail. A ranger
can resend a notice after losing connectivity. Two devices can also deliver
revisions in a different order from the one in which the office issued
them. The public directory should show the newest notice it has received
for each trail.

By the end of this chapter, you should be able to choose an upsert's
conflict target, tell whether a repeated or late write can change state,
and explain which parts of that behavior depend on the input contract.

## Define the identity and version contract

A write is idempotent with respect to a state when applying the same
operation again leaves that state as it was after the first successful
application. Here the state is the directory's committed rows. Identical
output on each attempt is a separate requirement. A first attempt can
insert a row and return it, while a repeat returns an empty result.

The office issues notices under these rules.

- A trail ID identifies an entity. The directory has one row per trail.
- A trail ID and revision together identify one published notice. Revision
  numbers increase within a trail. On an unrelated trail, the sequence can
  start at 1 even when another trail has reached 100.
- Each notice carries a complete access state. While the same trail and
  revision can arrive many times, each copy carries the same access state.

The entity key identifies the row in the directory. An archive that
retained each published notice would use the notice key instead. The
directory can skip an earlier revision because a later notice supplies the
complete state. A stream of increments or partial patches needs a rule
for applying those operations and cannot in general discard stale inputs
as if they were complete replacements.
[Row grain and identity](01-row-identity-and-write-invariants.md#row-grain-and-identity)

## Choose a conflict target

Use the [lecture setup](../Lectures.md#run-the-lecture-examples). Run all
blocks in one `psql` session with its default autocommit setting. The schema
contains only this example's data. `PREPARE` names a statement in the
session, and `EXECUTE` supplies values for its positional parameters.
[PostgreSQL 16 PREPARE](https://www.postgresql.org/docs/16/sql-prepare.html)

```sql
CREATE SCHEMA lecture03_05;

CREATE TABLE lecture03_05.trail_directory (
    trail_id integer PRIMARY KEY,
    revision integer NOT NULL CHECK (revision > 0),
    access_status text NOT NULL CHECK (access_status IN ('open', 'closed', 'limited'))
);

PREPARE register_trail_notice (integer, integer, text) AS
INSERT INTO lecture03_05.trail_directory (trail_id, revision, access_status)
VALUES ($1, $2, $3)
ON CONFLICT (trail_id) DO NOTHING
RETURNING trail_id, revision, access_status;

EXECUTE register_trail_notice(7, 2, 'closed');
EXECUTE register_trail_notice(7, 2, 'closed');
```

The conflict target `(trail_id)` tells PostgreSQL to infer a suitable
unique index from those columns. Here the index supporting the primary key
serves as the arbiter. PostgreSQL uses it to identify a conflicting row and
choose the alternative action in the same statement. The action is
specific to conflicts on the target. An invalid value can still fail a
check constraint.
[PostgreSQL 16 ON CONFLICT](https://www.postgresql.org/docs/16/sql-insert.html#SQL-ON-CONFLICT)

The first call returns `(7, 2, closed)`. The second returns zero rows
because `DO NOTHING` skips the conflicting insertion. This action suits an
insert-once convention where the existing row is authoritative. For the
directory, it would also discard an incoming revision 4 when a row for
trail 7 already exists. The alternative action needs to compare revisions.
[Returned rows](02-scoped-writes-and-returning.md#verify-the-resulting-table)

## Apply only newer revisions

```sql
PREPARE publish_trail_notice (integer, integer, text) AS
INSERT INTO lecture03_05.trail_directory AS stored (
    trail_id, revision, access_status
)
VALUES ($1, $2, $3)
ON CONFLICT (trail_id) DO UPDATE
SET revision = EXCLUDED.revision,
    access_status = EXCLUDED.access_status
WHERE EXCLUDED.revision > stored.revision
RETURNING trail_id, revision, access_status;

EXECUTE publish_trail_notice(7, 4, 'limited');
EXECUTE publish_trail_notice(7, 3, 'open');
EXECUTE publish_trail_notice(7, 4, 'limited');
EXECUTE publish_trail_notice(8, 1, 'open');
```

`EXCLUDED` refers to the row proposed for insertion. `stored` names the
existing target row on the update path. When the key conflicts, the
`WHERE` clause gates the update. The `SET` clause replaces the revision
and access status together so the directory row describes one notice.

| Incoming notice | Action | Returned row |
| --- | --- | --- |
| Trail 7, revision 4, limited | Updates the stored revision 2 | `(7, 4, limited)` |
| Trail 7, revision 3, open | Skips the older revision | Zero rows |
| Trail 7, revision 4, limited | Skips the equal revision | Zero rows |
| Trail 8, revision 1, open | Inserts a row for a new key | `(8, 1, open)` |

Only inserted or updated rows appear in the result. In PostgreSQL 16, a
conflicting target row can still be locked even if the `DO UPDATE WHERE`
condition is false. A zero-row result describes the write outcome. It
cannot tell you whether the statement had to wait for another writer.
[PostgreSQL 16 ON CONFLICT and RETURNING](https://www.postgresql.org/docs/16/sql-insert.html#SQL-ON-CONFLICT)

The strict comparison treats every equal revision as a repeat. If two
notices with the same trail and revision carry different access states,
this guard would silently retain the stored value. Decide what equal
revision means in the source contract. If equal versions can disagree and
you need to detect that disagreement, compare the payload or use a separate
validation rule. Arrival time supplies no information about which
conflicting payload the publisher intended.

## Shape a batch for its target key

Several proposed rows can address the same existing target row even when
their event identities differ. PostgreSQL 16 forbids one `INSERT ... ON
CONFLICT DO UPDATE` statement from affecting the same row twice. Both rows
in this statement propose newer revisions of trail 7.
[PostgreSQL 16 ON CONFLICT](https://www.postgresql.org/docs/16/sql-insert.html#SQL-ON-CONFLICT)

```sql
INSERT INTO lecture03_05.trail_directory AS stored (
    trail_id, revision, access_status
)
VALUES (7, 5, 'closed'), (7, 6, 'open')
ON CONFLICT (trail_id) DO UPDATE
SET revision = EXCLUDED.revision,
    access_status = EXCLUDED.access_status
WHERE EXCLUDED.revision > stored.revision;
```

The statement raises SQLSTATE `21000` (`cardinality_violation`). Run
`\errverbose` in `psql` after the error to see the code. The failed
statement leaves the directory at revisions 4 and 1. The two input rows
are different notices, so deduplicating only by the notice key would leave
both rows in the input. Shape the input by the directory's conflict key
and choose one candidate per trail using the revision contract.
[PostgreSQL 16 error codes](https://www.postgresql.org/docs/16/errcodes-appendix.html)

```sql
SELECT trail_id, revision, access_status
FROM lecture03_05.trail_directory
ORDER BY trail_id;
```

| trail_id | revision | access_status |
| ---: | ---: | --- |
| 7 | 4 | limited |
| 8 | 1 | open |

These results describe one table. If a business operation must also write
to another table, choose a shared transaction boundary so the writes
commit or roll back together.
[Choose the transaction boundary](03-transaction-boundaries.md#choose-the-transaction-boundary)

## Self-check

1. Trail 7 receives revision 2 again after revision 4 has committed.
   What row does the caller receive, and what can a reader see afterward?
2. Two input rows carry different notices for the same trail. What grain
   do the notice keys represent, and what grain does the directory upsert
   require?
3. A new device restarts revision numbers at 1 for an existing trail.
   Which assumption breaks, and what would the directory do with its notice?

Remove the example objects in the same session.

```sql
DEALLOCATE publish_trail_notice;
DEALLOCATE register_trail_notice;
DROP TABLE lecture03_05.trail_directory;
DROP SCHEMA lecture03_05;
```
