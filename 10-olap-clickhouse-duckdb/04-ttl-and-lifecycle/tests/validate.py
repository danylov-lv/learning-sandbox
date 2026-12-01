"""Check that ClickHouse physically removes expired observations under TTL."""

import re
import sys
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))
sys.path.insert(0, str(TASK_ROOT / "src"))

from harness.common import (  # noqa: E402
    ch_client,
    ch_command,
    ch_query,
    ch_sorting_columns,
    ch_table_metadata,
    guarded,
    matches_count,
    not_passed,
    passed,
)

import ttl  # noqa: E402

TABLE = "t04_observations_ttl"
EXPIRES_AT = "scraped_at + INTERVAL 15 MONTH"
COLUMNS = "observation_id, product_id, seller_id, category, currency, price, in_stock, scraped_at"
PROBE_ROWS = (
    "SELECT toUInt64(18446744073709551614) + number AS observation_id, "
    "toUInt32(1) AS product_id, toUInt32(1) AS seller_id, "
    "'toys' AS category, 'USD' AS currency, toFloat64(12.50) AS price, "
    "toUInt8(1) AS in_stock, "
    "fromUnixTimestamp({fixture_time:UInt32}) - toIntervalMonth(if(number = 0, 18, 1)) AS scraped_at "
    "FROM numbers(2)"
)


def _snapshot(client, source, where="1", params=None):
    return ch_query(
        f"SELECT count(), minOrNull(scraped_at), sum(cityHash64({COLUMNS})) "
        f"FROM ({source}) WHERE {where}",
        params=params,
        client=client,
    )[0]


def _time_us(client):
    return ch_query("SELECT toUnixTimestamp64Micro(now64(6))", client=client)[0][0]


def _check_table(client):
    meta = ch_table_metadata(client, TABLE)
    if meta["engine"] != "MergeTree" or ch_sorting_columns(meta) != ("category", "product_id", "scraped_at"):
        not_passed(f"{TABLE} must use MergeTree ordered by (category, product_id, scraped_at)")
    ddl = meta["create_table_query"].replace("`", "").lower()
    if not re.search(
        r"\bttl\s+(?:scraped_at\s*\+\s*tointervalmonth\(15\)"
        r"|addmonths\(scraped_at,\s*15\))(?=\s*(?:delete\b|settings\b|$))",
        ddl,
    ):
        not_passed(f"{TABLE} must expire rows 15 months after scraped_at using table-level TTL")


def _check_force_command(client, started_at):
    client.command("SYSTEM FLUSH LOGS")
    actions = ch_query(
        "SELECT query FROM system.query_log "
        "WHERE type = 'QueryFinish' AND query_kind IN ('Alter', 'Optimize') "
        "AND event_time_microseconds >= fromUnixTimestamp64Micro({started_at:Int64}) "
        "AND positionCaseInsensitive(query, {table:String}) > 0",
        params={"started_at": started_at, "table": TABLE},
        client=client,
    )
    table_name = rf"(?:\w+\s*\.\s*)?{TABLE}\b"
    force = re.compile(
        rf"(?is)^\s*(?:OPTIMIZE\s+TABLE\s+{table_name}.*\bFINAL\b|"
        rf"ALTER\s+TABLE\s+{table_name}.*\bMATERIALIZE\s+TTL\b)"
    )
    if not any(force.search(query.replace("`", "").replace('"', "")) for query, in actions):
        not_passed(f"force_ttl() must explicitly apply TTL to {TABLE}")


@guarded
def main():
    client = ch_client()
    try:
        ch_command(f"DROP TABLE IF EXISTS {TABLE}", client=client)
        ttl.create_table_with_ttl(client)
        _check_table(client)

        raw = f"SELECT {COLUMNS} FROM observations_raw"
        target = f"SELECT {COLUMNS} FROM {TABLE}"
        fixture_time = _time_us(client) // 1_000_000
        fixture_params = {"fixture_time": fixture_time}

        client.command(f"SYSTEM STOP MERGES {TABLE}")
        try:
            ttl.load_from_raw(client)
            if _snapshot(client, target) != _snapshot(client, raw):
                not_passed(f"load_from_raw() must copy all observations unchanged into {TABLE}")
            client.command(f"INSERT INTO {TABLE} ({COLUMNS}) {PROBE_ROWS}", parameters=fixture_params)
            before, _, _ = _snapshot(client, target)
            started_at = _time_us(client)
        finally:
            client.command(f"SYSTEM START MERGES {TABLE}")

        ttl.force_ttl(client)
        ended_at = _time_us(client)
        survivors, oldest, _ = _snapshot(client, target)
        if not 0 < survivors < before:
            not_passed(f"force_ttl() must remove expired rows and preserve live rows, got {survivors} of {before}")
        if _snapshot(
            client, target, f"{EXPIRES_AT} <= fromUnixTimestamp64Micro({{at:Int64}})",
            {"at": started_at},
        )[0]:
            not_passed(f"{TABLE} still physically contains rows which expired before force_ttl() began")

        eligible = f"{EXPIRES_AT} > fromUnixTimestamp64Micro({{at:Int64}})"
        eligible_params = {"at": ended_at}
        # Rows that reach expiry while force_ttl runs may be present or absent.
        expected = _snapshot(
            client, f"{raw} UNION ALL {PROBE_ROWS}", eligible, {**eligible_params, **fixture_params}
        )
        if _snapshot(client, target, eligible, eligible_params) != expected:
            not_passed(f"{TABLE} did not preserve all observations that were still live after force_ttl()")
        _check_force_command(client, started_at)

        count = ch_query(ttl.surviving_count_query(), client=client)
        if len(count) != 1 or len(count[0]) != 1 or not matches_count(count[0][0], survivors):
            not_passed(f"surviving_count_query() must report the physical survivor count ({survivors})")
        oldest_rows = ch_query(ttl.oldest_surviving_query(), client=client)
        if oldest_rows != [(oldest,)]:
            not_passed(f"oldest_surviving_query() must report the oldest physical survivor ({oldest})")

        passed(f"TTL retained {survivors} of {before} rows, with oldest remaining observation {oldest}")
    finally:
        try:
            ch_command(f"DROP TABLE IF EXISTS {TABLE}", client=client)
        finally:
            client.close()


if __name__ == "__main__":
    main()
