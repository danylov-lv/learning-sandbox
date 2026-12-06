# 07. Late data and bitemporal reporting

A June report can change in July for two reasons. More June events may
arrive, or a correction may change what the system knows about those
events. By the end of this chapter, you should be able to separate an
event window from a reporting cutoff, measure ingest lag, and reconstruct
a past classification after a retroactive correction.

## Separate the business window from the reporting cutoff

Business time describes when an event happened. Ingest time describes
when the receiving system recorded its arrival. Preserve both at load
time. A June report places an event in June using business time. A cutoff
answers a separate question about which of those events were available at
the chosen reporting time. State the boundary rule for each predicate.
[Business and receipt times](02-event-identity-and-ingestion.md#define-event-identity-before-deduplicating)

Transit staff measure how long passengers wait for station elevators.
Some observations are submitted later. In this fixture, accepted rows are
append-only, and `ingested_at` stands for the instant each row became
available to the report. The period is `[June 1, July 1)` in UTC. The
report includes all receipts at or before its cutoff. A receipt is late
when the elapsed time since observation exceeds 24 hours.

Open a fresh `psql` session on the [module database](../README.md#quick-start)
and run the blocks in order with autocommit enabled. The two examples have
separate fixtures.

```sql
SET TIME ZONE 'UTC';

CREATE TEMP TABLE elevator_sample (
    sample_no integer PRIMARY KEY,
    station text NOT NULL,
    observed_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL CHECK (ingested_at >= observed_at),
    wait_seconds integer NOT NULL CHECK (wait_seconds >= 0)
);

INSERT INTO elevator_sample VALUES
    (1, 'North', '2025-06-29 10:00+00', '2025-06-29 11:00+00', 30),
    (2, 'North', '2025-06-30 00:00+00', '2025-07-01 00:00+00', 50),
    (3, 'North', '2025-06-30 12:00+00', '2025-07-02 13:00+00', 100),
    (4, 'South', '2025-06-28 12:00+00', '2025-07-02 14:00+00', 70),
    (5, 'North', '2025-07-01 00:00+00', '2025-07-01 01:00+00', 500);

WITH cutoffs (known_at) AS (
    VALUES (TIMESTAMPTZ '2025-07-01 00:00+00'),
           (TIMESTAMPTZ '2025-07-03 00:00+00')
), reporting_stations (station) AS (
    VALUES ('North'), ('South')
)
SELECT c.known_at, s.station,
       count(e.sample_no) AS samples,
       count(e.sample_no) FILTER (
           WHERE e.ingested_at - e.observed_at > INTERVAL '24 hours'
       ) AS late_samples,
       max(e.wait_seconds) AS longest_wait_seconds
FROM cutoffs AS c
CROSS JOIN reporting_stations AS s
LEFT JOIN elevator_sample AS e
    ON e.station = s.station
   AND e.observed_at >= TIMESTAMPTZ '2025-06-01 00:00+00'
   AND e.observed_at < TIMESTAMPTZ '2025-07-01 00:00+00'
   AND e.ingested_at <= c.known_at
GROUP BY c.known_at, s.station
ORDER BY c.known_at, s.station;
```

| Cutoff (UTC) | Station | Samples | Late samples | Longest wait (seconds) |
| --- | --- | ---: | ---: | ---: |
| July 1 at 00:00 | North | 2 | 0 | 50 |
| July 1 at 00:00 | South | 0 | 0 | `NULL` |
| July 3 at 00:00 | North | 3 | 1 | 100 |
| July 3 at 00:00 | South | 1 | 1 | 70 |

Sample 2 arrived exactly at the first cutoff. Its lag was exactly 24 hours
and the threshold is strict, so it is included in the observation count
and excluded from the late count. Sample 5 falls on the upper edge of the
business window and belongs to July. `NULL` for South at the first cutoff
means no eligible measurement exists. A late share divides the late
count by the eligible count and also has no value when the count is zero.
Use an elapsed duration such as `INTERVAL '24 hours'` if that is what the
business measures. Adding a calendar day to a timestamp in a local time
zone can span a different number of hours at a daylight-saving boundary.
[PostgreSQL 16 date and time arithmetic](https://www.postgresql.org/docs/16/functions-datetime.html)

## Record when a classification was believed

An arrival filter handles delayed facts in an append-only feed. A
retroactive correction changes the historical dimension used when those
facts are interpreted. The [mart load](06-loading-and-reconciling-a-mart.md#handle-late-facts-and-retroactive-corrections)
showed why a restatement may need to repair the version keys. Reproducing
an earlier result also requires the old account of what was effective.

A library grouped book returns by district. It initially recorded branch
`B12` in the central district. On July 4 at noon UTC it recorded a
correction stating that `B12` had moved to the east district effective
June 10. The books returned on June 10 stay the same. Their classification
can differ depending on when the report was prepared.

Give each assertion two half-open intervals. Effective time describes
when the classification applies to the branch. Recorded time describes
when that assertion was available to the reporting model. A lookup uses
the return's timestamp on the effective axis and the report's cutoff on
the recorded axis. Closing one assertion on the recorded axis keeps it
visible to earlier cutoffs. [Martin Fowler on bitemporal history](https://martinfowler.com/articles/bitemporal-history.html)

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TEMP TABLE branch_district_history (
    branch_code text NOT NULL,
    district text NOT NULL,
    effective_during tstzrange NOT NULL,
    recorded_during tstzrange NOT NULL,
    CHECK (NOT isempty(effective_during)
           AND lower_inc(effective_during) AND NOT upper_inc(effective_during)),
    CHECK (NOT isempty(recorded_during)
           AND lower_inc(recorded_during) AND NOT upper_inc(recorded_during)),
    EXCLUDE USING gist (branch_code WITH =, effective_during WITH &&,
                        recorded_during WITH &&)
);

CREATE TEMP TABLE book_return (
    return_no integer PRIMARY KEY,
    branch_code text NOT NULL,
    returned_at timestamptz NOT NULL
);

INSERT INTO branch_district_history VALUES (
    'B12', 'central',
    tstzrange('2025-01-01 00:00+00', NULL, '[)'),
    tstzrange('2025-01-01 00:00+00', NULL, '[)')
);

INSERT INTO book_return VALUES
    (1, 'B12', '2025-06-09 14:00+00'),
    (2, 'B12', '2025-06-10 00:00+00');

CREATE TEMP VIEW return_district_at_cutoff AS
SELECT c.known_at, r.return_no, d.district
FROM book_return AS r
CROSS JOIN (VALUES (TIMESTAMPTZ '2025-07-01 00:00+00'),
                   (TIMESTAMPTZ '2025-07-04 12:00+00')) AS c(known_at)
JOIN branch_district_history AS d
    ON d.branch_code = r.branch_code
   AND d.effective_during @> r.returned_at
   AND d.recorded_during @> c.known_at;

SELECT known_at, return_no, district
FROM return_district_at_cutoff
WHERE known_at = TIMESTAMPTZ '2025-07-01 00:00+00'
ORDER BY return_no;
```

Before the correction, both return 1 and return 2 are classified as
`central` at the July 1 cutoff. In this example the return facts were
already available at both cutoffs, so the lookup only needs to select the
known version of the classification. Run the extension setup with a role
that can install `btree_gist` in the module database if it is absent.

## Apply a correction and replay the earlier report

Close the old assertion in recorded time and write the revised effective
history in one transaction. The exclusion constraint rejects two rows for
the same branch only when their effective intervals and recorded intervals
both overlap. This lets successive versions of the library's knowledge
describe the same effective date. [PostgreSQL 16 range constraints](https://www.postgresql.org/docs/16/rangetypes.html#RANGETYPES-CONSTRAINT)

```sql
BEGIN;

UPDATE branch_district_history
SET recorded_during = tstzrange(
    lower(recorded_during), '2025-07-04 12:00+00', '[)'
)
WHERE branch_code = 'B12' AND upper_inf(recorded_during);

INSERT INTO branch_district_history VALUES
    ('B12', 'central',
     tstzrange('2025-01-01 00:00+00', '2025-06-10 00:00+00', '[)'),
     tstzrange('2025-07-04 12:00+00', NULL, '[)')),
    ('B12', 'east',
     tstzrange('2025-06-10 00:00+00', NULL, '[)'),
     tstzrange('2025-07-04 12:00+00', NULL, '[)'));

COMMIT;

SELECT known_at, return_no, district
FROM return_district_at_cutoff
ORDER BY known_at, return_no;
```

| Recorded cutoff (UTC) | Return 1 on June 9 | Return 2 on June 10 |
| --- | --- | --- |
| July 1 at 00:00 | `central` | `central` |
| July 4 at 12:00 | `central` | `east` |

The fixed July 1 cutoff reproduces both classifications after the
correction. At the July 4 cutoff, the correction is already in force on
the recorded axis. Return 2 lies exactly on its effective boundary and
moves to `east`. Return 1 keeps its classification. The exclusion rule
guarantees at most one match at any pair of instants. Check coverage
separately before publishing a report that requires one match per fact.

## Reproduce a publication

An arrival timestamp and the snapshot used by a report can describe
different boundaries. A receipt recorded at 11:59 can still be inside a
batch that commits after a noon report starts. The report did not have
that row even though its receipt time precedes noon. Capture the actual
input snapshot or committed batch positions used by the report if the
distinction matters. An isolation level controls the consistency of one
execution. Its snapshot does not supply durable report history by itself.
[PostgreSQL 16 transaction isolation](https://www.postgresql.org/docs/16/transaction-iso.html)

For a report that must be reproducible, record its business period, input
and dimension revisions, and report definition. Include parameters, time
zone, and versions of reference data such as [currency conversion rates](02-event-identity-and-ingestion.md#preserve-original-money-and-version-the-conversion).
If someone needs the exact published artifact, retaining it with the run
record preserves that output even if a renderer or dependency changes.

## Self-check

1. An observation occurred in June and arrived in July after the initial
   report cutoff. Which time puts it in a reporting period, and which
   condition decides whether a given run can include it?
2. A second district correction changes the effective boundary again.
   Which recorded intervals would you close, and which earlier cutoffs
   must still give their original classifications?
