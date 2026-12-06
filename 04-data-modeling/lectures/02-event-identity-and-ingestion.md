# 02. Event identity and lossless ingestion

A ferry operator receives port service charges from one billing processor.
The processor can resend a charge if it loses an acknowledgment. A port
can also submit a charge days after performing the service. The operator
needs an expense ledger it can reload without counting the same charge
twice. It also needs to explain which charges had arrived when a report ran.

By the end of this chapter, you should be able to define the identity and
arrival rules for an event, turn JSON into typed records without losing
its source information, and test what happens when a load is replayed.

## Define event identity before deduplicating

The [relational model](01-relational-modeling.md#start-with-grain-and-business-rules)
starts with the grain of a row. Here a delivery and a charge have distinct
grains. A delivery has an immutable receipt number assigned by the
receiving system. A charge has a code that the processor promises to keep
stable and unique within its feed. Each code describes one immutable
charge. Another source might reuse the same codes, so a loader combining
several feeds would need the source in its charge key.

When two deliveries share a charge code and contain equal parsed JSON
objects, this feed treats the later delivery as a repeat. Two payloads
with the same charge code and different amounts violate the contract.
They need investigation. A feed that supports legitimate corrections
needs an explicit version or correction identity and a rule for using it.

Keep the service time and receipt time. The former determines when the
service occurred. The latter determines when a delivery was available to
the receiver. Rerunning a loader needs the original receipt time and
receipt number so the rerun can reproduce earlier decisions.

## Preserve the source and extract typed fields

Open a fresh `psql` session on the [module database](../README.md#quick-start)
and run the blocks in order with autocommit enabled. All tables and views
in this example are temporary. The receipt table retains the delivered
JSON text. The load uses a `jsonb` representation of that text to inspect
fields and compare parsed objects. `jsonb` has its own rules for whitespace,
object key order, and repeated keys. Keep the received text when those
details may matter to an audit. Archive the original bytes separately if
the audit requires byte-for-byte retention. [PostgreSQL 16 JSON types](https://www.postgresql.org/docs/16/datatype-json.html)

```sql
SET TIME ZONE 'UTC';

CREATE TEMP TABLE charge_receipt (
    receipt_no integer PRIMARY KEY,
    received_at timestamptz NOT NULL,
    body text NOT NULL
);

INSERT INTO charge_receipt VALUES
    (1, '2025-03-03 10:02+00',
     '{"code":"F81","service_at":"2025-03-03T08:00:00Z","amount":19.95,"currency":"GBP"}'),
    (2, '2025-03-03 10:05+00',
     '{"code":"F82","service_at":"2025-03-02T16:00:00Z","amount":20.04,"currency":"CAD","note":null}'),
    (3, '2025-03-03 10:07+00',
     '{"code":"F81","service_at":"2025-03-03T08:00:00Z","amount":19.95,"currency":"GBP"}'),
    (4, '2025-03-03 10:08+00',
     '{"code":"F83","service_at":"2025-03-03T09:00:00Z","amount":11.50,"currency":"GBP","note":"dock fee"}'),
    (5, '2025-03-03 10:09+00',
     '{"code":"F83","service_at":"2025-03-03T09:00:00Z","amount":12.50,"currency":"GBP","note":"dock fee"}');

CREATE TEMP TABLE staged_charge (
    receipt_no integer PRIMARY KEY REFERENCES charge_receipt,
    received_at timestamptz NOT NULL,
    charge_code text NOT NULL CHECK (charge_code <> ''),
    service_at timestamptz NOT NULL,
    original_amount numeric NOT NULL,
    currency_code text NOT NULL CHECK (currency_code ~ '^[A-Z]{3}$'),
    payload jsonb NOT NULL,
    CHECK (jsonb_typeof(payload -> 'code') IS NOT DISTINCT FROM 'string'),
    CHECK (jsonb_typeof(payload -> 'service_at') IS NOT DISTINCT FROM 'string'),
    CHECK (jsonb_typeof(payload -> 'amount') IS NOT DISTINCT FROM 'number'),
    CHECK (jsonb_typeof(payload -> 'currency') IS NOT DISTINCT FROM 'string')
);

INSERT INTO staged_charge
SELECT receipt_no, received_at, payload ->> 'code',
       (payload ->> 'service_at')::timestamptz,
       (payload ->> 'amount')::numeric, payload ->> 'currency', payload
FROM (
    SELECT receipt_no, received_at, body::jsonb AS payload
    FROM charge_receipt
) AS receipts;

SELECT receipt_no, payload ? 'note' AS note_present,
       coalesce(jsonb_typeof(payload -> 'note'), 'missing') AS note_kind,
       payload ->> 'note' AS note_text
FROM staged_charge
WHERE receipt_no IN (1, 2, 4)
ORDER BY receipt_no;
```

| Receipt | Note present | Note kind | Note text |
| ---: | --- | --- | --- |
| 1 | false | missing | SQL `NULL` |
| 2 | true | null | SQL `NULL` |
| 4 | true | string | `dock fee` |

`->` accesses the JSON value. `->>` extracts text, so an absent key and an
explicit JSON null both appear as SQL `NULL`. Use key existence and JSON
type checks before extracting text when the distinction matters. An
optional note can allow both cases. A feed can give them different
meanings, for example leaving a field alone or clearing it in a patch.
The amount type check rejects a JSON string containing a number, even if
the cast could parse it. [PostgreSQL 16 JSON operators and functions](https://www.postgresql.org/docs/16/functions-json.html)

The processor supplies timestamps with offsets. `timestamptz` preserves the
instant and displays it in the session time zone. The received text is
where this example preserves the original spelling and offset. If a
contract requires offsets, validate that requirement as part of parsing.
An offset-free string cast to `timestamptz` uses the session time zone.
[PostgreSQL 16 timestamp input](https://www.postgresql.org/docs/16/datatype-datetime.html#DATATYPE-TIMEZONES)

## Validate identities and keep the first receipt

The ledger accepts one payload per charge. The following view reports
charge codes whose payloads disagree either within staging or with the
ledger. The other view selects one receipt per valid code, breaking a
timestamp tie by receipt number. `DISTINCT ON` takes the first row in each
group, so the order must encode a deterministic choice. [PostgreSQL 16 `SELECT DISTINCT ON`](https://www.postgresql.org/docs/16/sql-select.html#SQL-DISTINCT)

```sql
CREATE TEMP TABLE accepted_charge (
    charge_code text PRIMARY KEY,
    service_at timestamptz NOT NULL,
    original_amount numeric NOT NULL,
    currency_code text NOT NULL,
    payload jsonb NOT NULL,
    first_received_at timestamptz NOT NULL,
    first_receipt_no integer NOT NULL REFERENCES charge_receipt
);

CREATE TEMP VIEW conflicting_charge AS
SELECT charge_code, count(DISTINCT payload) AS payload_versions
FROM (
    SELECT charge_code, payload FROM staged_charge
    UNION ALL
    SELECT charge_code, payload FROM accepted_charge
) AS payloads
GROUP BY charge_code
HAVING count(DISTINCT payload) > 1;

CREATE TEMP VIEW first_valid_receipt AS
SELECT DISTINCT ON (s.charge_code)
       s.charge_code, s.service_at, s.original_amount, s.currency_code,
       s.payload, s.received_at, s.receipt_no
FROM staged_charge AS s
WHERE NOT EXISTS (
    SELECT 1 FROM conflicting_charge AS c WHERE c.charge_code = s.charge_code
)
ORDER BY s.charge_code, s.received_at, s.receipt_no;

SELECT * FROM conflicting_charge;

INSERT INTO accepted_charge
SELECT * FROM first_valid_receipt
ON CONFLICT (charge_code) DO UPDATE
SET first_received_at = EXCLUDED.first_received_at,
    first_receipt_no = EXCLUDED.first_receipt_no
WHERE (EXCLUDED.first_received_at, EXCLUDED.first_receipt_no)
    < (accepted_charge.first_received_at, accepted_charge.first_receipt_no)
RETURNING charge_code;

INSERT INTO accepted_charge
SELECT * FROM first_valid_receipt
ON CONFLICT (charge_code) DO UPDATE
SET first_received_at = EXCLUDED.first_received_at,
    first_receipt_no = EXCLUDED.first_receipt_no
WHERE (EXCLUDED.first_received_at, EXCLUDED.first_receipt_no)
    < (accepted_charge.first_received_at, accepted_charge.first_receipt_no)
RETURNING charge_code;

SELECT charge_code, service_at, first_received_at, first_receipt_no,
       first_received_at <= timestamptz '2025-03-03 10:04+00' AS available_at_cutoff
FROM accepted_charge
ORDER BY service_at, charge_code;
```

The conflict check returns `F83` with two payload versions. The first
insert returns `F81` and `F82`. Replaying the insert returns zero rows.
The update predicate would accept a newly staged, identical delivery
whose original receipt was earlier, for example during an archive
backfill. A repeat with the same receipt cannot advance that history.
[PostgreSQL 16 `INSERT` and conflict handling](https://www.postgresql.org/docs/16/sql-insert.html#SQL-ON-CONFLICT)

| Charge | Service time (UTC) | First receipt time (UTC) | Receipt | Available at 10:04 on March 3 |
| --- | --- | --- | ---: | --- |
| `F82` | March 2, 16:00 | March 3, 10:05 | 2 | false |
| `F81` | March 3, 08:00 | March 3, 10:02 | 1 | true |

`F82` is earlier in the expense timeline and later in the receipt timeline.
Keeping receipt 3 for `F81` would erase its availability at the cutoff.
The receipt table retains all five deliveries, including the conflicting
ones. This loader skips conflicting codes and leaves any previously
accepted record for those codes in place. A production loader needs to
surface those conflicts to operators. The example has one writer, so the
validation and the write see a stable set of competing payloads. For
shared tables, coordinate competing writers so the validation and write
behave as one operation. See the Module 03 exercises on
[COPY and staging](../../03-postgresql-writes-and-transactions/05-copy-staging/README.md)
and [idempotent upserts](../../03-postgresql-writes-and-transactions/04-idempotent-upsert/README.md).

## Preserve original money and version the conversion

Store the source amount alongside its currency. Computing a report in one
currency also requires a rate policy with a version, a rate direction, and
a documented rounding stage. The example uses a two-row fixed rate card.
Both charges match rates in that card. If a feed introduces a new
currency, validate rate coverage before aggregating so the conversion
preserves the intended population.

```sql
WITH rate_card (version, currency_code, usd_per_unit) AS (
    VALUES ('A', 'GBP', numeric '1.25'), ('A', 'CAD', numeric '0.75')
)
SELECT count(*) AS charges, sum(c.original_amount * r.usd_per_unit) AS usd_unrounded,
       round(sum(c.original_amount * r.usd_per_unit), 2) AS usd_reported
FROM accepted_charge AS c
JOIN rate_card AS r USING (currency_code)
WHERE r.version = 'A';
```

The report contains two charges. Their unrounded USD values are `24.9375`
and `15.0300`. The exact sum is `39.9675`, displayed as `39.97` after
rounding the total. A ledger that rounds each charge before summation is
implementing a different policy. Record the chosen rate-card version and
the rounding rule with a published report so it can be reproduced.
[PostgreSQL 16 exact numeric types](https://www.postgresql.org/docs/16/datatype-numeric.html#DATATYPE-NUMERIC-DECIMAL)

## Self-check

1. Two identical payloads share a receipt timestamp. Which rule selects the
   canonical receipt, and what must a replay preserve to make the same choice?
2. An upstream partner begins sending a correction with a changed amount
   under an existing charge code. What identity and history rules would
   you establish before allowing that correction into the ledger?
