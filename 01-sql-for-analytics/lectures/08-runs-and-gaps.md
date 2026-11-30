# 08. Runs and gaps in ordered data

A community radio station logs the start of each recorded segment.
The producer wants to group those starts into recording sessions.
At a given recording desk, a new session begins when the program changes
or when more than 20 minutes separate consecutive starts.

By the end of this chapter, you should be able to define what makes
observations consecutive, label each run in an ordered stream, and
summarize runs at their own grain. Review
[Partitions and window order](04-windows-and-row-selection.md#partitions-and-window-order)
and [Frame modes, peers, and boundaries](06-window-frames-and-rolling-statistics.md#frame-modes-peers-and-boundaries).

## What breaks a run

A **run** is a consecutive group of observations that continues as long
as each adjacent pair meets the continuity rule. It ends just before
the next break or at the last row in the stream. In the gaps-and-islands
pattern, each run is an island.

1. Decide which events can be neighbors. Here one row records one
   segment start, and each desk has its own stream.
2. Define the order within each stream. The station records start times to
   the minute and assigns increasing segment numbers in event order at
   each desk. Order by `started_at, segment_no` within each desk.
   A unique key can make an otherwise unresolved tie repeatable. Treat
   that order as a reporting convention unless it reflects the source's
   event sequence.
3. State what starts a run. At the station, the first logged segment at
   each desk starts a session. Every later segment starts a session if
   its program differs from its predecessor's program or the gap
   between the two logged starts exceeds 20 minutes. Exactly 20 minutes
   still meets the time rule.

In some reports, adjacency means successive observed rows regardless of
elapsed time. Other reports require observations close together or on
successive dates. A missing event leaves a gap in the evidence. The radio
log can establish that 26 minutes separate two logged starts. Segment
activity during those minutes remains unknown. The producer's cutoff
defines session boundaries for this report. A question about expected but
missing records needs a schedule or another basis for expecting a record.
[Expected keys and dense time series](07-coverage-and-missing-observations.md#expected-keys-and-dense-time-series)
develops that case.

Start PostgreSQL using the [module setup](../README.md#setup). From the module
directory, open one session with `docker compose exec postgres psql -U sandbox -d sandbox`.
Run the blocks in order in that session. The temporary fixtures work
without the module seed data. The recording desks use the same clock.

```sql
BEGIN;

CREATE TEMP TABLE radio_segments (
    desk text,
    segment_no integer,
    started_at timestamp NOT NULL,
    program text NOT NULL,
    PRIMARY KEY (desk, segment_no)
);

INSERT INTO radio_segments VALUES
    ('A', 101, '2026-05-04 09:00', 'Story'),
    ('A', 102, '2026-05-04 09:20', 'Story'),
    ('A', 103, '2026-05-04 09:20', 'Music'),
    ('A', 104, '2026-05-04 09:35', 'Music'),
    ('A', 105, '2026-05-04 10:01', 'Music'),
    ('A', 106, '2026-05-04 10:04', 'Story'),
    ('B', 201, '2026-05-04 09:20', 'Story'),
    ('B', 202, '2026-05-04 09:27', 'Story');
```

## Identifying and summarizing runs

### Transition flags and cumulative grouping

Use `LAG` to fetch the preceding start and program in the desk's event
order. The input start is non-null, so a null `previous_start` identifies
the first row of a desk. Mark every run start with `1` and every
continuation with `0`. Keep all rows used to define adjacency in the
window input. Any display filter on the resulting runs can come later,
after their boundaries are established.
[PostgreSQL 16 window functions](https://www.postgresql.org/docs/16/functions-window.html)
[PostgreSQL 16 window function tutorial](https://www.postgresql.org/docs/16/tutorial-window.html)

Each flag describes a single transition. A running sum of the flags
gives the run number by counting how many runs have begun so far.
Compute it over the same partition and order as `LAG`. The explicit
`ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW` frame stops at the
current segment. The frame and the complete ordering together let the
sum include segment 102 before it includes the new start at tied
segment 103.
[PostgreSQL 16 window frame syntax](https://www.postgresql.org/docs/16/sql-expressions.html#SYNTAX-WINDOW-FUNCTIONS)

Save the labeled rows as a temporary view so we can inspect them and
summarize them in two queries.

```sql
CREATE TEMP VIEW radio_segment_runs AS
WITH neighbors AS (
    SELECT desk, segment_no, started_at, program,
           LAG(started_at) OVER desk_sequence AS previous_start,
           LAG(program) OVER desk_sequence AS previous_program
    FROM radio_segments
    WINDOW desk_sequence AS (PARTITION BY desk ORDER BY started_at, segment_no)
),
transitions AS (
    SELECT desk, segment_no, started_at, program, previous_program,
           started_at - previous_start AS gap_since_previous,
           CASE
               WHEN previous_start IS NULL
                 OR program <> previous_program
                 OR started_at - previous_start > INTERVAL '20 minutes'
               THEN 1
               ELSE 0
           END AS starts_run
    FROM neighbors
)
SELECT desk, segment_no, started_at, program, previous_program,
       gap_since_previous, starts_run,
       SUM(starts_run) OVER (
           PARTITION BY desk ORDER BY started_at, segment_no
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
       ) AS run_no
FROM transitions;

SELECT desk, segment_no, started_at, program, previous_program,
       gap_since_previous, starts_run, run_no
FROM radio_segment_runs
ORDER BY desk, started_at, segment_no;
```

| desk | segment_no | started_at | program | previous_program | gap_since_previous | starts_run | run_no |
| --- | ---: | --- | --- | --- | --- | ---: | ---: |
| A | 101 | 2026-05-04 09:00:00 | Story | NULL | NULL | 1 | 1 |
| A | 102 | 2026-05-04 09:20:00 | Story | Story | 00:20:00 | 0 | 1 |
| A | 103 | 2026-05-04 09:20:00 | Music | Story | 00:00:00 | 1 | 2 |
| A | 104 | 2026-05-04 09:35:00 | Music | Music | 00:15:00 | 0 | 2 |
| A | 105 | 2026-05-04 10:01:00 | Music | Music | 00:26:00 | 1 | 3 |
| A | 106 | 2026-05-04 10:04:00 | Story | Music | 00:03:00 | 1 | 4 |
| B | 201 | 2026-05-04 09:20:00 | Story | NULL | NULL | 1 | 1 |
| B | 202 | 2026-05-04 09:27:00 | Story | Story | 00:07:00 | 0 | 1 |

The windows preserve one row per `(desk, segment_no)`. Within a desk,
`run_no` advances by one at each flagged start and stays constant at
continuations. Desk A's second Music session begins at 105 because the
gap exceeds 20 minutes. Desk B starts its count at one independently.

### One row per run

Group by `(desk, run_no)`. Each session has one program by construction,
so `MIN(program)` returns the program shared by its rows. Count the
segment starts with `COUNT(*)`. The earliest and latest timestamps bound
those starts, and their difference is the observed span between them.
For a one-segment run that span is zero. Measuring recording duration
would require information about when each segment ended.
[PostgreSQL 16 aggregate functions](https://www.postgresql.org/docs/16/functions-aggregate.html#FUNCTIONS-AGGREGATE-TABLE)
[PostgreSQL 16 date/time operators](https://www.postgresql.org/docs/16/functions-datetime.html#OPERATORS-DATETIME-TABLE)

```sql
SELECT desk, run_no, MIN(program) AS program,
       COUNT(*) AS segment_starts,
       MIN(started_at) AS first_start,
       MAX(started_at) AS last_start,
       MAX(started_at) - MIN(started_at) AS start_span
FROM radio_segment_runs
GROUP BY desk, run_no
ORDER BY desk, run_no;
```

| desk | run_no | program | segment_starts | first_start | last_start | start_span |
| --- | ---: | --- | ---: | --- | --- | --- |
| A | 1 | Story | 2 | 2026-05-04 09:00:00 | 2026-05-04 09:20:00 | 00:20:00 |
| A | 2 | Music | 2 | 2026-05-04 09:20:00 | 2026-05-04 09:35:00 | 00:15:00 |
| A | 3 | Music | 1 | 2026-05-04 10:01:00 | 2026-05-04 10:01:00 | 00:00:00 |
| A | 4 | Story | 1 | 2026-05-04 10:04:00 | 2026-05-04 10:04:00 | 00:00:00 |
| B | 1 | Story | 2 | 2026-05-04 09:20:00 | 2026-05-04 09:27:00 | 00:07:00 |

Check that the segment counts add back to the input count at each desk
and that the number of summarized runs matches the number of flags set
to `1`. Inspect adjacent labeled rows around a change and a threshold
boundary to verify that the right segments stayed together.

### Row-number difference for consecutive dates

A parks office tracks consecutive calendar days with a filed trail
survey. Its input is already one row per trail and local calendar day
with at least one filed survey. Continuity means the next recorded date
is exactly one calendar day later. Every calendar date counts, including
weekends.

Number the rows in date order within each trail. On consecutive dates
the calendar date and the row number each advance by one, so subtracting
the row number in days leaves the same date. Across a missing date, the
calendar date advances by more than one while the row number still
advances by one, so the difference increases. Use the resulting date as
a grouping key within each trail. The number comes from `ROW_NUMBER()`,
which returns `bigint`. Cast it to `integer` for PostgreSQL's
`date - integer` operator, which subtracts a number of days.
[PostgreSQL 16 window functions](https://www.postgresql.org/docs/16/functions-window.html)
[PostgreSQL 16 date/time operators](https://www.postgresql.org/docs/16/functions-datetime.html#OPERATORS-DATETIME-TABLE)

```sql
CREATE TEMP TABLE trail_survey_days (
    trail text,
    survey_day date,
    PRIMARY KEY (trail, survey_day)
);

INSERT INTO trail_survey_days VALUES
    ('Cedar', '2026-05-04'),
    ('Cedar', '2026-05-05'),
    ('Cedar', '2026-05-07'),
    ('Cedar', '2026-05-08'),
    ('Maple', '2026-05-04'),
    ('Maple', '2026-05-06');

CREATE TEMP VIEW trail_survey_runs AS
WITH numbered AS (
    SELECT trail, survey_day,
           ROW_NUMBER() OVER (PARTITION BY trail ORDER BY survey_day) AS day_no
    FROM trail_survey_days
)
SELECT trail, survey_day, day_no, survey_day - day_no::integer AS run_key
FROM numbered;

SELECT trail, survey_day, day_no, run_key
FROM trail_survey_runs
ORDER BY trail, survey_day;
```

| trail | survey_day | day_no | run_key |
| --- | --- | ---: | --- |
| Cedar | 2026-05-04 | 1 | 2026-05-03 |
| Cedar | 2026-05-05 | 2 | 2026-05-03 |
| Cedar | 2026-05-07 | 3 | 2026-05-04 |
| Cedar | 2026-05-08 | 4 | 2026-05-04 |
| Maple | 2026-05-04 | 1 | 2026-05-03 |
| Maple | 2026-05-06 | 2 | 2026-05-04 |

```sql
SELECT trail, MIN(survey_day) AS first_day, MAX(survey_day) AS last_day,
       COUNT(*) AS survey_days
FROM trail_survey_runs
GROUP BY trail, run_key
ORDER BY trail, first_day;
```

| trail | first_day | last_day | survey_days |
| --- | --- | --- | ---: |
| Cedar | 2026-05-04 | 2026-05-05 | 2 |
| Cedar | 2026-05-07 | 2026-05-08 | 2 |
| Maple | 2026-05-04 | 2026-05-04 | 1 |
| Maple | 2026-05-06 | 2026-05-06 | 1 |

The derived `run_key` is only a within-trail grouping label. Take
`MIN(survey_day)` and `MAX(survey_day)` for the actual endpoints.
If you start with individual survey filings, build one row per trail and
day before numbering. Duplicate dates advance the number while the date
stays fixed, which breaks the calculation's assumption. The date
difference works for a fixed one-day step. Transition flags accommodate
a rule with several conditions, such as the station's program change
and time cutoff.

### Self-check

1. The station changes the time cutoff to **at least** 20 minutes.
   Which segment's start flag changes? How many sessions does desk A
   now have?
2. A Cedar survey for May 6 arrives. What happens to Cedar's two runs?

<details>
<summary>Check your reasoning</summary>

1. Segment 102 starts a run because the gap is exactly 20 minutes.
   Desk A now has five sessions.
2. Cedar has a single five-day run from May 4 through May 8.

</details>

When you finish, roll back the fixtures or close the session.

```sql
ROLLBACK;
```

[Back to the lecture index](../Lectures.md)
