# 06. Loading and reconciling a dimensional mart

The distribution centre from [chapter 05](05-facts-dimensions-and-star-schema.md)
receives a batch of completed unloads. Before publishing totals, the loader
needs to associate each unload with the dock version effective at completion.
It also needs to account for every source event that should reach the mart.

By the end of this chapter, you should be able to check dimension matches
before inserting facts, reconcile a load at its declared grain, and explain
how late facts and retroactive dimension changes affect the result.

## Require one effective version per fact

Open a fresh `psql` session using the [lecture setup](../Lectures.md#run-the-lecture-examples)
and run the blocks in order. The fixture isolates dock lookup. A full unload
mart also resolves its calendar key from the
[site's business date](05-facts-dimensions-and-star-schema.md#choose-dimension-keys-and-shared-definitions).

Stage one row per unload. Match the source dock code and the completion
timestamp to [half-open validity intervals](04-scd2-and-point-in-time-state.md#store-nonoverlapping-validity-intervals).
Use a left join for diagnosis so a row with zero matches stays visible, and
count the matching version keys. An inner join would drop that source row.
With two matches it would emit two copies, one per match.
[PostgreSQL 16 joined tables](https://www.postgresql.org/docs/16/queries-table-expressions.html#QUERIES-JOIN).

```sql
CREATE TEMP TABLE unload_source (
    unload_code text PRIMARY KEY,
    dock_code text NOT NULL,
    completed_at timestamptz NOT NULL,
    ingested_at timestamptz NOT NULL,
    pallet_count integer NOT NULL
);

CREATE TEMP TABLE dock_version_candidate (
    dock_version_key integer PRIMARY KEY,
    dock_code text NOT NULL,
    handling_zone text NOT NULL,
    valid_from timestamptz NOT NULL,
    valid_to timestamptz CHECK (valid_from < valid_to)
);

INSERT INTO unload_source VALUES
    ('U201', 'D12', '2025-07-12 17:00+00', '2025-07-12 17:03+00', 8),
    ('U202', 'D07', '2025-07-14 15:00+00', '2025-07-14 15:02+00', 8),
    ('U203', 'D07', '2025-07-12 23:00+00', '2025-07-15 02:00+00', 12),
    ('U204', 'D07', '2025-07-14 17:00+00', '2025-07-14 17:04+00', 10);

INSERT INTO dock_version_candidate VALUES
    (201, 'D07', 'general', '2025-07-11 05:00+00', '2025-07-13 05:00+00'),
    (202, 'D07', 'chilled', '2025-07-13 05:00+00', NULL),
    (299, 'D07', 'general', '2025-07-14 14:00+00', '2025-07-14 16:00+00');

CREATE TEMP VIEW unload_candidate_match AS
SELECT s.unload_code, s.pallet_count, d.dock_version_key
FROM unload_source AS s
LEFT JOIN dock_version_candidate AS d
  ON d.dock_code = s.dock_code
 AND d.valid_from <= s.completed_at
 AND (s.completed_at < d.valid_to OR d.valid_to IS NULL);

CREATE TEMP VIEW unload_dock_lookup AS
SELECT unload_code, count(dock_version_key) AS match_count,
       CASE WHEN count(dock_version_key) = 1 THEN min(dock_version_key) END
           AS dock_version_key
FROM unload_candidate_match
GROUP BY unload_code;

SELECT * FROM unload_dock_lookup ORDER BY unload_code;

SELECT 'source' AS step, count(*) AS unloads, sum(pallet_count) AS pallets
FROM unload_source
UNION ALL
SELECT 'naive inner join', count(*), sum(pallet_count)
FROM unload_candidate_match
WHERE dock_version_key IS NOT NULL;
```

| Unload | Matches | Resolved key |
| --- | ---: | ---: |
| `U201` | 0 | `NULL` |
| `U202` | 2 | `NULL` |
| `U203` | 1 | 201 |
| `U204` | 1 | 202 |

Both the source and the naive inner join show four rows and 38 pallets.
The missing eight-pallet unload cancels out the duplicated eight-pallet
unload. The per-event check catches both errors. The lookup emits a key
only when the count is one. Using the minimum without that check would
hide the conflict.

For a known dock with missing history, a load can hold the event and retry
when authoritative history arrives. If reports must include the event
immediately, an explicit unresolved member is possible with a follow-up
policy. Overlaps require resolving competing claims in the dimension
input. Selecting whichever record sorts first would turn an input defect
into a business classification.
[Kimball on resolving dimension keys during fact loading](https://www.kimballgroup.com/2015/01/design-tip-171-unclogging-fact-table-surrogate-key-pipeline/).

## Load the facts and reconcile by source key

In this fixture the dock registry supplies the missing `D12` interval and
identifies version 299 as an erroneous import. Apply those corrections to
the scratch candidates, then verify the mapping before inserting facts.
The fact's foreign key ensures its target exists. The lookup establishes
that the target was effective at the event time.

```sql
DELETE FROM dock_version_candidate WHERE dock_version_key = 299;

INSERT INTO dock_version_candidate VALUES
    (203, 'D12', 'general', '2025-07-11 05:00+00', NULL);

CREATE TEMP TABLE dim_dock (LIKE dock_version_candidate INCLUDING ALL);

INSERT INTO dim_dock SELECT * FROM dock_version_candidate;

CREATE TEMP TABLE fact_unload (
    unload_code text PRIMARY KEY,
    completed_at timestamptz NOT NULL,
    dock_version_key integer NOT NULL REFERENCES dim_dock,
    pallet_count integer NOT NULL
);

BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM unload_dock_lookup WHERE match_count <> 1) THEN
        RAISE EXCEPTION 'An unload has no unique effective dock version';
    END IF;
END;
$$;

INSERT INTO fact_unload
    (unload_code, completed_at, dock_version_key, pallet_count)
SELECT s.unload_code, s.completed_at, k.dock_version_key, s.pallet_count
FROM unload_source AS s
JOIN unload_dock_lookup AS k USING (unload_code);

COMMIT;

SELECT coalesce(s.unload_code, f.unload_code) AS unload_code,
       s.pallet_count AS source_pallets, f.pallet_count AS fact_pallets,
       f.dock_version_key,
       CASE
           WHEN s.unload_code IS NULL THEN 'extra fact'
           WHEN f.unload_code IS NULL THEN 'missing fact'
           WHEN (s.completed_at, s.pallet_count, k.dock_version_key)
                IS DISTINCT FROM
                (f.completed_at, f.pallet_count, f.dock_version_key)
           THEN 'values differ'
           ELSE 'matched'
       END AS status
FROM unload_source AS s
FULL JOIN fact_unload AS f ON f.unload_code = s.unload_code
LEFT JOIN unload_dock_lookup AS k ON k.unload_code = s.unload_code
ORDER BY unload_code;

SELECT d.handling_zone, count(*) AS unloads, sum(f.pallet_count) AS pallets
FROM fact_unload AS f
JOIN dim_dock AS d USING (dock_version_key)
GROUP BY d.handling_zone
ORDER BY d.handling_zone;
```

| Unload | Source pallets | Fact pallets | Dock version | Status |
| --- | ---: | ---: | ---: | --- |
| `U201` | 8 | 8 | 203 | matched |
| `U202` | 8 | 8 | 202 | matched |
| `U203` | 12 | 12 | 201 | matched |
| `U204` | 10 | 10 | 202 | matched |

The report now shows two chilled unloads and 18 pallets, and two general
unloads and 20 pallets. Keep control totals alongside the per-key check.
In a shared pipeline, compare the same batch and dimension revision that
the fact load used. Keep that revision stable through validation and
publication, and track any held events explicitly.
[Module 03 batch loader capstone](../../03-postgresql-writes-and-transactions/09-capstone-batch-loader/README.md).

## Handle late facts and retroactive corrections

Unload `U203` reached the system after `D07` switched to chilled handling.
It completed before the switch, so its fact uses key 201. The receipt time
helps explain when the report could include the event, while completion
time determines its dock classification.
[Kimball on late arriving facts](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/late-arriving-fact/).

Suppose the registry later corrects the switch to July 12 at 23:00 UTC.
That changes which version covers `U203` at the new boundary. To restate the
report, repair the dimension intervals and resolve the version keys again
for affected events. The 12 pallets move from general to chilled. The
overall total stays 38. Keep enough prior state to reproduce a previously
published result when required. [Kimball on late arriving dimensions](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/late-arriving-dimension/).

## Self-check

- Why do four matched join rows and 38 pallets fail to prove the load
  includes exactly one row for each unload?
- If `D12` arrives a day later, which source fields are needed to retry
  the dock lookup for `U201`?
- Which report groups change when the corrected switch takes effect at
  the exact completion time of `U203`?
