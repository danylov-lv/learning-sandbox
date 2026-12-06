# 03. Current state and entity lifecycles

A greenhouse operator records when each irrigation controller enters
service, goes offline, and returns to service. The maintenance console
needs the latest status. An incident review needs the status at a past
time. Technicians also have temporary assignments to devices, and they
compare pressure readings during each assignment.

By the end of this chapter, you should be able to model repeated state
transitions, decide whether to store a current-state projection, and
choose the rows a time-bounded report needs for comparison.

## Model transitions at their own grain

Assign a stable identity to the controller. The lifecycle log then has
one row per accepted transition for that controller. A controller can go
offline and return any number of times, so `(controller_code, new_state)`
cannot identify a transition. This feed has a source sequence number per
controller. It identifies the transition and resolves ties when changes
have the same effective time. Use the ordering rule from the source
contract when you replay it. A timestamp that happens to be unique in a
sample provides weaker evidence than an explicit ordering guarantee.
[Event identity](02-event-identity-and-ingestion.md#define-event-identity-before-deduplicating)

There are two questions to ask of the event payload. A transition carrying
the resulting state lets you read the last applicable event to get the
status. A transition carrying a change such as `toggle` requires the
previous state, so reconstructing status requires applying changes in
order. An initial event or baseline establishes the starting state.
[Martin Fowler on replaying events](https://martinfowler.com/eaaDev/EventSourcing.html)

## Read state at a cutoff

Open a fresh `psql` session on the [module database](../README.md#quick-start)
and run the blocks in order with autocommit enabled. The data is held in
temporary tables.

```sql
SET TIME ZONE 'UTC';

CREATE TEMP TABLE controller (
    controller_code text PRIMARY KEY
);

CREATE TEMP TABLE controller_transition (
    controller_code text REFERENCES controller,
    event_no integer,
    effective_at timestamptz NOT NULL,
    new_state text NOT NULL CHECK (new_state IN ('in_service', 'offline')),
    PRIMARY KEY (controller_code, event_no)
);

INSERT INTO controller VALUES ('C01'), ('C02'), ('C03');
INSERT INTO controller_transition VALUES
    ('C01', 1, '2025-04-01 08:00+00', 'in_service'),
    ('C01', 2, '2025-04-04 13:00+00', 'offline'),
    ('C01', 3, '2025-04-06 07:00+00', 'in_service'),
    ('C01', 4, '2025-04-10 11:00+00', 'offline'),
    ('C02', 1, '2025-04-09 12:00+00', 'in_service');

SELECT c.controller_code, at_cutoff.event_no, at_cutoff.new_state
FROM controller AS c
LEFT JOIN LATERAL (
    SELECT event_no, new_state
    FROM controller_transition AS t
    WHERE t.controller_code = c.controller_code
      AND t.effective_at <= TIMESTAMPTZ '2025-04-08 00:00+00'
    ORDER BY effective_at DESC, event_no DESC
    LIMIT 1
) AS at_cutoff ON true
ORDER BY c.controller_code;
```

| Controller | Event at cutoff | Status at cutoff |
| --- | ---: | --- |
| `C01` | 3 | `in_service` |
| `C02` | `NULL` | `NULL` |
| `C03` | `NULL` | `NULL` |

`C01` was already back in service by April 8. Its later transition on
April 10 makes it offline at the end of the loaded history. Both answers
can be true. The `LEFT JOIN` retains registered controllers even when no
transition is effective at the cutoff. The null means the history supplies
no status at that time. Reporting it as `offline` would add a business
assumption. [PostgreSQL 16 joins and lateral subqueries](https://www.postgresql.org/docs/16/queries-table-expressions.html)

## Maintain and reconcile a current-state projection

If the console reads the status often, keep a one-row-per-controller
projection with a pointer to the event that produced it. The projection
can be rebuilt from the log. It saves repeated latest-event lookups and
adds work during ingestion. This example treats the end of the loaded
history as current and assumes the log contains only effective changes.
A model that stores scheduled future changes needs a clock boundary even
for a current read.

```sql
CREATE TEMP TABLE controller_current (
    controller_code text PRIMARY KEY,
    event_no integer NOT NULL,
    FOREIGN KEY (controller_code, event_no)
        REFERENCES controller_transition (controller_code, event_no)
);

INSERT INTO controller_current (controller_code, event_no)
SELECT DISTINCT ON (controller_code) controller_code, event_no
FROM controller_transition
ORDER BY controller_code, effective_at DESC, event_no DESC;

SELECT p.controller_code, p.event_no, t.new_state
FROM controller_current AS p
JOIN controller_transition AS t USING (controller_code, event_no)
ORDER BY p.controller_code;
```

The rebuild records `C01 / 4 / offline` and `C02 / 1 / in_service`.
`C03` has no projected row yet. Here the projection stores only a pointer,
so the log still holds the status value. A projection could also cache
status values when it must serve reads independently of the log.

For a synchronous projection in the same database, commit the accepted
event and the projection change in one transaction. Compare by the same
order used for a rebuild so a late older event cannot move current state
backward. Concurrent updates also need a safe write strategy around that
comparison. For asynchronous consumers, make the update replayable and
publish the position through which the projection is complete. Reconcile
it against a deterministic replay through the same input position. A
mismatched event key points directly to the affected controller.
[Module 03 idempotent upsert exercise](../../03-postgresql-writes-and-transactions/04-idempotent-upsert/README.md)

Use the same decision process when a status transition can be applied
only after a particular previous state. The `CHECK` in the example limits
the set of resulting status values. A rule such as returning to service
only after an inspection needs a validated transition, including the
source of the inspection record and the ordering of concurrent changes.

## Give time-bound relationships their own grain

An assignment belongs to a technician and a controller for a specific
interval. A technician can later return to the same controller, so the
pair alone is insufficient. This example uses an assignment code and
retains the start and end as attributes of the assignment. If the business
requires exclusivity, decide whose assignments may overlap before adding
an interval constraint. Here different technicians can legitimately cover
the same controller.

For an assignment report, ask what the comparison means before filtering.
The report below shows the pressure change from the previous controller
reading. The previous reading can predate the assignment. Compute the
previous measurement at controller grain before applying each assignment
window. A report on consecutive measurements *within one assignment*
would use a different input set for its window. [Previous and next
observations](../../01-sql-for-analytics/lectures/04-windows-and-row-selection.md#previous-and-next-observations)

```sql
CREATE TEMP TABLE maintenance_assignment (
    assignment_code text PRIMARY KEY,
    technician_code text NOT NULL,
    controller_code text NOT NULL REFERENCES controller,
    starts_at timestamptz NOT NULL,
    ends_at timestamptz NOT NULL CHECK (starts_at < ends_at)
);

CREATE TEMP TABLE pressure_reading (
    controller_code text REFERENCES controller,
    measured_at timestamptz,
    pressure_kpa integer NOT NULL,
    PRIMARY KEY (controller_code, measured_at)
);

INSERT INTO maintenance_assignment VALUES
    ('A1', 'T11', 'C01', '2025-04-06 00:00+00', '2025-04-08 00:00+00'),
    ('A2', 'T11', 'C01', '2025-04-09 00:00+00', '2025-04-10 00:00+00'),
    ('A3', 'T24', 'C03', '2025-04-06 00:00+00', '2025-04-08 00:00+00');
INSERT INTO pressure_reading VALUES
    ('C01', '2025-04-05 18:00+00', 160),
    ('C01', '2025-04-06 10:00+00', 175),
    ('C01', '2025-04-07 10:00+00', 170),
    ('C01', '2025-04-08 00:00+00', 180),
    ('C01', '2025-04-09 11:00+00', 182);

WITH comparisons AS (
    SELECT controller_code, measured_at,
           pressure_kpa - lag(pressure_kpa) OVER (
               PARTITION BY controller_code ORDER BY measured_at
           ) AS pressure_change_kpa
    FROM pressure_reading
)
SELECT a.assignment_code, c.measured_at, c.pressure_change_kpa
FROM maintenance_assignment AS a
LEFT JOIN comparisons AS c
    ON c.controller_code = a.controller_code
   AND c.measured_at >= a.starts_at
   AND c.measured_at < a.ends_at
ORDER BY a.assignment_code, c.measured_at;
```

| Assignment | Measurement time (UTC) | Pressure change (kPa) |
| --- | --- | ---: |
| `A1` | `2025-04-06 10:00` | 15 |
| `A1` | `2025-04-07 10:00` | -5 |
| `A2` | `2025-04-09 11:00` | 2 |
| `A3` | `NULL` | `NULL` |

Filtering first to the assignment interval would deprive the April 6
measurement of its April 5 predecessor. The April 8 boundary reading
belongs to neither assignment. It still supplies a comparison for April 9.
The half-open interval includes the start and excludes the end. Keeping
both bounds in `ON` preserves `A3` as an assignment without readings.
[PostgreSQL 16 window input](https://www.postgresql.org/docs/16/tutorial-window.html)

## Self-check

1. A later delivery adds a controller transition whose effective time
   is earlier than the last projected transition. Which past answers can
   change? Which event key should the current projection retain?
2. A dashboard counts pressure readings per assignment, including empty
   assignments. Which column can it count to get zero for `A3`?
