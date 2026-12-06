# 04. SCD Type 2 and point-in-time state

A lab assigns each analyzer a calibration mode and an optional backup
contact. Its authorization log records changes to individual fields. The
lab needs to know which configuration applied when a sample was processed,
including samples processed before a mode changed.

By the end of this chapter, you should be able to turn authorized changes
into version rows, enforce nonoverlap, and check exactly which version an
observation matches. Review [event identity and ordering](02-event-identity-and-ingestion.md#define-event-identity-before-deduplicating),
[how a baseline supports replay](03-current-state-and-lifecycles.md#model-transitions-at-their-own-grain),
and [the mechanics of an as-of join](../../01-sql-for-analytics/lectures/05-as-of-joins.md).

## Choose what history to preserve

A Type 1 change overwrites an attribute. Use that policy when past reports
should use the corrected value, such as an analyzer description whose
spelling was wrong. A Type 2 change creates a version with its own validity
period. Use it when past reports need the value that applied then, such as
the calibration mode used at the time. The rules can differ by attribute.

The analyzer code identifies the entity across all versions. Each version
has its own identity and a copy of the tracked attributes in effect during
its interval. The version table is derived from the authorization log. An
audit of rejected or redundant messages starts with the retained messages.
[Kimball on Type 1](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/type-1/)
and [Type 2](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/type-2/).

## Fold authorized changes into states

Open a fresh `psql` session using the [lecture setup](../Lectures.md#run-the-lecture-examples).
Run the SQL blocks in order. The lab's first authorization is a complete
baseline. Later authorizations carry flat patches. The diagnostics feed
also sends descriptive snapshots, which can repeat cached values. Only
authorizations can establish or change the configuration.

### Record the messages

```sql
SET TIME ZONE 'UTC';

CREATE TEMP TABLE calibration_message (
    release_order integer PRIMARY KEY,
    effective_at timestamptz NOT NULL,
    kind text NOT NULL CHECK (kind IN ('baseline', 'patch', 'diagnostic')),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object')
);

INSERT INTO calibration_message VALUES
    (1, '2025-04-01 09:00+00', 'baseline',
     '{"mode":"routine","backup_contact":"Desk A"}'),
    (2, '2025-04-01 10:00+00', 'patch', '{"mode":"precision"}'),
    (3, '2025-04-01 10:05+00', 'diagnostic',
     '{"mode":"routine","backup_contact":"Desk A"}'),
    (4, '2025-04-01 11:00+00', 'patch', '{"mode":"inspection"}'),
    (5, '2025-04-01 11:00+00', 'patch', '{"backup_contact":null}'),
    (6, '2025-04-01 12:00+00', 'patch', '{"mode":"inspection"}');
```

The 10:00 patch omits the contact, so Desk A stays assigned. The 11:00
contact patch explicitly clears the assignment. The JSONB `||` operator
merges top-level object keys and takes the right-hand value on a repeated
key, including JSON null. This fits the feed's flat patch contract. A nested
patch format would require its own merge rules. Extracting each field with
`->>` before applying the patch would turn both an omitted key and an
explicit JSON null into SQL `NULL`.
[PostgreSQL 16 JSON operators](https://www.postgresql.org/docs/16/functions-json.html).

The lab applies changes in effective-time order. At the same timestamp,
the authority's release order breaks ties, and all changes at that instant
contribute to the state visible then. Keeping only the last patch before
folding would discard the mode change at 11:00. A feed without a defined
tie rule needs a way to resolve ambiguous changes before producing history.

### Reconstruct a complete state at each effective time

```sql
CREATE TEMP TABLE calibration_state_at_change AS
WITH RECURSIVE ordered AS (
    SELECT row_number() OVER (ORDER BY effective_at, release_order) AS step,
           effective_at, kind, payload
    FROM calibration_message
    WHERE kind IN ('baseline', 'patch')
), folded AS (
    SELECT step, effective_at, payload AS state
    FROM ordered
    WHERE step = 1 AND kind = 'baseline'

    UNION ALL

    SELECT o.step, o.effective_at, f.state || o.payload
    FROM folded AS f
    JOIN ordered AS o ON o.step = f.step + 1
)
SELECT DISTINCT ON (effective_at) effective_at, state
FROM folded
ORDER BY effective_at, step DESC;

SELECT effective_at::time, state ->> 'mode' AS mode,
       state ->> 'backup_contact' AS backup_contact
FROM calibration_state_at_change
ORDER BY effective_at;
```

Think of the recursive query as a replay for one analyzer. It starts with
the baseline and applies each eligible patch to the previous complete
state. A feed with multiple analyzers needs an independent replay and
baseline for each identity. After each timestamp's patches have been
applied, the lab has these states.

| Effective time (UTC) | Mode | Backup contact |
| --- | --- | --- |
| 09:00 | routine | Desk A |
| 10:00 | precision | Desk A |
| 11:00 | inspection | `NULL` |
| 12:00 | inspection | `NULL` |

## Store nonoverlapping validity intervals

Store each changed state with a half-open interval `[start, end)`. When a
version ends at 10:00 and the next one starts at 10:00, an observation
exactly at 10:00 has one match. Leave the upper endpoint unbounded when
the source has supplied no end. A lookup before the first version or in a
gap returns no version.

`LEAD` can supply the next change time after equal consecutive states have
been removed. The 12:00 authorization confirms the existing configuration,
so it does not introduce a new version. The database should also reject
overlaps if a later write bypasses this load.

### Load version rows

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TEMP TABLE calibration_version (
    version_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    analyzer_code text NOT NULL,
    during tstzrange NOT NULL,
    mode text NOT NULL,
    backup_contact text,
    CHECK (NOT isempty(during) AND lower_inc(during) AND NOT upper_inc(during)),
    CONSTRAINT calibration_no_overlap
        EXCLUDE USING gist (analyzer_code WITH =, during WITH &&)
);

WITH compared AS (
    SELECT effective_at, state,
           lag(state) OVER (ORDER BY effective_at) AS previous_state
    FROM calibration_state_at_change
), bounded AS (
    SELECT effective_at, state,
           lead(effective_at) OVER (ORDER BY effective_at) AS ends_at
    FROM compared
    WHERE state IS DISTINCT FROM previous_state
)
INSERT INTO calibration_version (analyzer_code, during, mode, backup_contact)
SELECT 'bench', tstzrange(effective_at, ends_at, '[)'),
       state ->> 'mode', state ->> 'backup_contact'
FROM bounded;

SELECT lower(during)::time AS starts_at, upper(during)::time AS ends_at,
       upper_inf(during) AS open_end, mode
FROM calibration_version
ORDER BY lower(during);
```

The bench analyzer has three versions.

| Starts at (UTC) | Ends at (UTC) | Open end | Mode |
| --- | --- | --- | --- |
| 09:00 | 10:00 | false | routine |
| 10:00 | 11:00 | false | precision |
| 11:00 | `NULL` | true | inspection |

The exclusion rule rejects a pair of rows when the analyzer codes are
equal and the ranges overlap. `btree_gist` supplies the GiST equality
operator class for the code. The separate range check rules out empty
periods and enforces inclusive starts and exclusive ends. Exclusion
guarantees at most one match per analyzer at an instant. Contiguous coverage,
if the business requires it, needs a separate check.
[PostgreSQL 16 range constraints](https://www.postgresql.org/docs/16/rangetypes.html#RANGETYPES-CONSTRAINT)
and [unbounded ranges](https://www.postgresql.org/docs/16/rangetypes.html#RANGETYPES-INFINITE).

## Validate point-in-time lookups

The following probe attempts an overlapping insert into the bench
analyzer's known history. The named constraint makes the probe return
zero rows. An ordinary insert without the probe's `ON CONFLICT` clause
would raise an exclusion violation.

### Probe an overlap, a shared boundary, and a gap

```sql
INSERT INTO calibration_version (analyzer_code, during, mode)
VALUES ('bench', '[2025-04-01 09:30+00,2025-04-01 10:30+00)', 'routine')
ON CONFLICT ON CONSTRAINT calibration_no_overlap DO NOTHING
RETURNING analyzer_code;

INSERT INTO calibration_version (analyzer_code, during, mode)
VALUES
    ('field', '[2025-04-01 09:00+00,2025-04-01 10:00+00)', 'routine'),
    ('field', '[2025-04-01 11:00+00,)', 'inspection');

WITH probes (probe_id, analyzer_code, sampled_at) AS (
    VALUES
        (1, 'bench', TIMESTAMPTZ '2025-04-01 08:59+00'),
        (2, 'bench', TIMESTAMPTZ '2025-04-01 10:00+00'),
        (3, 'field', TIMESTAMPTZ '2025-04-01 10:30+00'),
        (4, 'bench', TIMESTAMPTZ '2025-04-01 11:00+00'),
        (5, 'bench', TIMESTAMPTZ '2025-04-02 14:00+00')
)
SELECT p.probe_id, v.version_id IS NOT NULL AS matched, v.mode, v.backup_contact
FROM probes AS p
LEFT JOIN calibration_version AS v
  ON v.analyzer_code = p.analyzer_code
 AND v.during @> p.sampled_at
ORDER BY p.probe_id;
```

| Probe | Matched | Mode | Backup contact |
| --- | --- | --- | --- |
| 1 | false | `NULL` | `NULL` |
| 2 | true | precision | Desk A |
| 3 | false | `NULL` | `NULL` |
| 4 | true | inspection | `NULL` |
| 5 | true | inspection | `NULL` |

The left join keeps probes without coverage visible. The version ID
distinguishes an absent version from a valid version with a cleared
contact. For a schema with two scalar time columns, the equivalent
containment rule is `valid_from <= sampled_at AND (sampled_at < valid_to OR valid_to IS NULL)`
when a null end represents an open interval.

## Self-check

- Suppose the 11:00 contact patch omitted the contact key. What would
  probes 4 and 5 return for the contact?
- If the lab requires uninterrupted coverage for the field analyzer,
  which gap should a coverage check flag?
- Why should a calibration report match the version at the sample time
  even when the current version has a different mode?
