# 01. Relational modeling and normalization

A harbour authority runs safety training for crew members. Each scheduled
session has a room, and a crew member can register for many sessions. The
office exports a roster that puts room details, session details, and crew
names beside every reservation. The export is convenient to read. Using it
as the write model means that a room capacity change can leave different
rows claiming different capacities for the same room.

By the end of this chapter, you should be able to derive table grains and
keys from business rules, use functional dependencies to find update
anomalies, and decompose a flat relation while preserving its information.

## Start with grain and business rules

Write down what one row represents and what identifies it. The authority
uses one stable code per crew member, one per room, and one per scheduled
session. A session has exactly one room. A member can hold one reservation
per session. These rules imply four grains.

| Relation | What one row represents | Candidate key |
| --- | --- | --- |
| `training_room` | One training room | `room_code` |
| `training_session` | One scheduled training session | `session_code` |
| `crew_member` | One registered crew member | `member_code` |
| `reservation` | One crew member's reservation for one session | `(session_code, member_code)` |

A candidate key is a minimal set of attributes that uniquely identifies a
row. Both codes in the reservation key are necessary. A session can have
several members, and a member can register for several sessions. The time
a reservation was made belongs to this relationship. The same member can
reserve two sessions at different times.

A primary key is the candidate key you choose as the table's primary
identifier. The codes here come from the business and are natural keys.
You can use a generated surrogate identifier when a business identifier
can change or is awkward to reference. Keep a `UNIQUE` and `NOT NULL`
constraint on the business key when that uniqueness still applies. In
particular, a generated `reservation_id` by itself would allow two rows
for the same session and member. [PostgreSQL 16 constraints](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-PRIMARY-KEYS)

## Read functional dependencies from the rules

The notation `X → Y` means that any two rows with equal values for `X`
must also have equal values for `Y`. The rule applies to every valid
instance of the relation. A small sample can disprove a proposed dependency
with a counterexample. Even a clean sample needs a business rule to justify
enforcing that dependency in every future load.

| Dependency in the roster | Business rule |
| --- | --- |
| `member_code → member_name` | A member has one current display name. |
| `session_code → room_code` | A scheduled session has one assigned room. |
| `room_code → room_capacity` | A room has one current capacity. |
| `(session_code, member_code) → reserved_at` | There is one reservation time for the pair. |

A reservation also determines its room capacity through its session and
room. This is a transitive dependency. If the requirement were to preserve
the capacity approved for a particular session, that would be a distinct
fact with its own dependency on the session. The word *capacity* alone
cannot establish where it belongs. [Codd on functional dependencies and normalization](https://thaumatorium.com/articles/the-papers-of-ef-the-coddfather-codd/1971b-further-normalization-of-the-data-base-relational-model/)

## Find the anomalies in a flat roster

Open a fresh `psql` session on the [module database](../README.md#quick-start).
Run the blocks in order with autocommit enabled. The example uses temporary
tables containing only its own training data.

```sql
SET TIME ZONE 'UTC';

CREATE TEMP TABLE roster_flat (
    session_code text NOT NULL,
    room_code text NOT NULL,
    room_capacity integer NOT NULL,
    member_code text NOT NULL,
    member_name text NOT NULL,
    reserved_at timestamptz NOT NULL,
    PRIMARY KEY (session_code, member_code)
);

INSERT INTO roster_flat VALUES
    ('RADIO-1', 'EAST', 12, 'C17', 'Mina Shah', '2025-02-03 09:00+00'),
    ('RADIO-1', 'EAST', 12, 'C28', 'Louis Cole', '2025-02-03 10:00+00'),
    ('FIRST-1', 'EAST', 12, 'C17', 'Mina Shah', '2025-02-04 08:30+00');

BEGIN;

UPDATE roster_flat
SET room_capacity = 10
WHERE session_code = 'RADIO-1' AND member_code = 'C17';

SELECT room_code, array_agg(DISTINCT room_capacity ORDER BY room_capacity) AS capacities
FROM roster_flat
GROUP BY room_code;

ROLLBACK;
```

The query reports `EAST` with `{10,12}`. The **update anomaly** occurs
because the primary key enforces reservation identity while the duplicated
room fact has no such protection. An **insertion anomaly** appears when the
office tries to schedule a session before anyone reserves. Every roster
row requires a member and a reservation time. A **deletion anomaly**
appears when the last reservation for `FIRST-1` is deleted and the office
loses the information that the session was scheduled. The rollback leaves
all three original rows available for the next step.

## Decompose the roster into normal forms

**First normal form (1NF)** represents tuples with one value from the
declared domain per attribute. Put independently modeled reservations in
rows, with a single member code in each reservation. Using numbered
columns such as `member_1` and `member_2` would cap bookings at the number
of columns and make each new slot require its own constraints. An imported
list of names can be kept as a raw payload, with separate reservation rows
for the relationship the database must enforce. The flat roster already
has one row per reservation.

**Second normal form (2NF)** also requires each attribute outside all
candidate keys to depend on the whole of every candidate key. Here,
`member_name` depends on `member_code` alone. Room details depend on
`session_code` alone within the roster. Move member details to
`crew_member` and session details to a session relation. Keep `reserved_at`
on the reservation because it depends on the pair.

**Third normal form (3NF)** addresses the remaining dependency from
`room_code` to `room_capacity` within the session relation. Several
sessions can share a room, so `room_code` does not identify a session. Move
room capacity to `training_room` and reference it from `training_session`.
For a relation with just one candidate key, this example illustrates the
rule of looking for non-key attributes determined by other non-key
attributes. More generally, for each nontrivial dependency `X → A`, 3NF
requires that `X` be a superkey or that `A` belong to a candidate key. A
superkey identifies a row and may contain extra attributes. [Codd's original treatment](https://thaumatorium.com/articles/the-papers-of-ef-the-coddfather-codd/1971b-further-normalization-of-the-data-base-relational-model/)

```sql
CREATE TEMP TABLE training_room (
    room_code text PRIMARY KEY,
    room_capacity integer NOT NULL CHECK (room_capacity > 0)
);

CREATE TEMP TABLE training_session (
    session_code text PRIMARY KEY,
    room_code text NOT NULL REFERENCES training_room (room_code)
);

CREATE TEMP TABLE crew_member (
    member_code text PRIMARY KEY,
    member_name text NOT NULL
);

CREATE TEMP TABLE reservation (
    session_code text REFERENCES training_session (session_code),
    member_code text REFERENCES crew_member (member_code),
    reserved_at timestamptz NOT NULL,
    PRIMARY KEY (session_code, member_code)
);

INSERT INTO training_room SELECT DISTINCT room_code, room_capacity FROM roster_flat;
INSERT INTO training_session SELECT DISTINCT session_code, room_code FROM roster_flat;
INSERT INTO crew_member SELECT DISTINCT member_code, member_name FROM roster_flat;
INSERT INTO reservation SELECT session_code, member_code, reserved_at FROM roster_flat;
```

The loaded tables contain one room, two sessions, two members, and three
reservations. `DISTINCT` removes repeated copies of identical facts in this
consistent fixture. With conflicting capacities, two different rows for
`EAST` would cause the room insert to fail. An actual migration needs a rule
for determining the authoritative value before loading it.

The two foreign keys on `reservation` require both entities to exist. Its
composite primary key also makes both columns mandatory and prevents a
duplicate pair. At the other end of the relationship, a session can exist
with zero reservations. These constraints capture the four grains and the
cardinality rules. [PostgreSQL 16 foreign keys](https://www.postgresql.org/docs/16/ddl-constraints.html#DDL-CONSTRAINTS-FK)

## Verify the joins and write paths

A decomposition is lossless when joining the resulting relations
reconstructs the original legal rows without losing any or inventing new
ones. This fixture has one session and member match per reservation and
one room match per session. The following check compares the reconstructed
roster in both directions, including multiplicity with `EXCEPT ALL`.

```sql
WITH rebuilt AS (
    SELECT s.session_code, r.room_code, r.room_capacity,
           m.member_code, m.member_name, b.reserved_at
    FROM reservation AS b
    JOIN training_session AS s USING (session_code)
    JOIN training_room AS r USING (room_code)
    JOIN crew_member AS m USING (member_code)
)
SELECT count(*) AS differing_rows
FROM (
    (TABLE rebuilt EXCEPT ALL TABLE roster_flat)
    UNION ALL
    (TABLE roster_flat EXCEPT ALL TABLE rebuilt)
) AS differences;

UPDATE training_room SET room_capacity = 10 WHERE room_code = 'EAST';
INSERT INTO training_session VALUES ('RADIO-2', 'EAST');

SELECT s.session_code, r.room_capacity, count(b.member_code) AS reservations
FROM training_session AS s
JOIN training_room AS r USING (room_code)
LEFT JOIN reservation AS b USING (session_code)
GROUP BY s.session_code, r.room_capacity
ORDER BY s.session_code;
```

The comparison returns `0`. The report after the writes contains these
rows.

| Session | Room capacity | Reservations |
| --- | ---: | ---: |
| `FIRST-1` | 10 | 1 |
| `RADIO-1` | 10 | 2 |
| `RADIO-2` | 10 | 0 |

One update changes the capacity used by every session. The newly scheduled
session exists with zero bookings. A read path can still expose a flat
roster through a view over the normalized tables. If a read workload later
justifies persisting a flattened copy, define its refresh and ownership so
room capacity still has an authoritative write path.

## Self-check

1. The authority introduces larger rooms and may move sessions between
   rooms. Which fact changes during a move, and which keys stay stable?
2. The same member can now cancel and reserve the same session again, and
   the office wants to preserve both reservation attempts. How does the
   grain of the history change? Which uniqueness rule still applies to an
   active reservation?
