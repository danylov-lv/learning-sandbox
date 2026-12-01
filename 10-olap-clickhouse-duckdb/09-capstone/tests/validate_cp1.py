"""CP1 validator for the s09 capstone -- ClickHouse serving layer.

Drops any leftover t09_* objects, calls the learner's create_rollup, STREAMS
observations_raw into t09_landing across several batches (split by
product_id modulo, same technique as task 02) -- proving the materialized
view accumulates the rollup incrementally, not in one shot -- then checks:

  1. rollup_query() matches data/ground-truth.json's daily_category (exact
     key set, count exact, price_sum within 0.01).
  2. total_price_sum() matches ground truth's price_sum within 0.01.
  3. per_category_instock() matches ground truth's per_category_instock
     (count exact, avg within 0.01, category set matching exactly).
  4. top_sellers() matches ground truth's top_sellers_by_count exactly, in
     order (top 10, ties broken by seller_id ascending).

Drops all t09_* objects in a finally, whether the run passed or failed.

Run from this task's directory:

    uv run python tests/validate_cp1.py
"""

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
    check_daily_rollup,
    check_incremental_rollup,
    guarded,
    load_ground_truth,
    not_passed,
    passed,
    read_daily_rollup,
)

import build  # noqa: E402

LANDING_TABLE = "t09_landing"
TARGET_TABLE = "t09_daily_category"
MV_NAME = "t09_daily_category_mv"

N_BATCHES = 5
PRICE_SUM_TOLERANCE = 0.01
AVG_TOLERANCE = 0.01

SOURCE_COLUMNS = (
    "observation_id, product_id, seller_id, category, currency, price, in_stock, scraped_at"
)


def _drop_all_t09(client):
    """Drop every t09_* object this checkpoint creates, in dependency order
    (the view depends on the landing table as source and the target as
    destination). Safe to call even if create_rollup never ran."""
    ch_command(f"DROP VIEW IF EXISTS {MV_NAME}", client=client)
    ch_command(f"DROP TABLE IF EXISTS {TARGET_TABLE}", client=client)
    ch_command(f"DROP TABLE IF EXISTS {LANDING_TABLE}", client=client)


def _stream_corpus(client, n_batches):
    """Insert observations_raw into t09_landing in n_batches separate
    INSERT statements, split by product_id modulo -- so each batch spans
    most categories and days, exercising the view's incremental
    accumulation of the SAME (day, category) keys across multiple inserts."""
    for i in range(n_batches):
        client.command(
            f"INSERT INTO {LANDING_TABLE} ({SOURCE_COLUMNS}) "
            f"SELECT {SOURCE_COLUMNS} FROM observations_raw "
            f"WHERE product_id % {n_batches} = {i}"
        )


@guarded
def main():
    gt = load_ground_truth()

    client = ch_client()
    try:
        _drop_all_t09(client)

        build.create_rollup(client)
        check_incremental_rollup(
            client, LANDING_TABLE, TARGET_TABLE, MV_NAME, build.rollup_query, PRICE_SUM_TOLERANCE
        )

        _stream_corpus(client, N_BATCHES)

        landed = ch_query(f"SELECT count() FROM {LANDING_TABLE}", client=client)[0][0]
        source_total = ch_query("SELECT count() FROM observations_raw", client=client)[0][0]
        if landed != source_total:
            not_passed(
                f"{LANDING_TABLE} has {landed} rows after streaming, expected {source_total} "
                "(sum of observations_raw) -- the batches did not cover the whole corpus"
            )

        # 1. Rollup (day, category) -> (count, price_sum).
        expected_daily = gt["daily_category"]
        check_daily_rollup(
            read_daily_rollup(client, build.rollup_query(), TARGET_TABLE),
            expected_daily,
            PRICE_SUM_TOLERANCE,
        )

        # 2. Grand total price sum.
        total = build.total_price_sum(client)
        if not isinstance(total, (int, float)):
            not_passed(f"total_price_sum() returned {total!r}, expected a number")
        if abs(float(total) - gt["price_sum"]) > PRICE_SUM_TOLERANCE:
            not_passed(
                f"total_price_sum()={total}, expected {gt['price_sum']} within {PRICE_SUM_TOLERANCE}"
            )

        # 3. Per-category in-stock count + avg.
        expected_cat = gt["per_category_instock"]
        got_cat = build.per_category_instock(client)
        if not got_cat:
            not_passed("per_category_instock() returned nothing")

        missing_cat = [c for c in expected_cat if c not in got_cat]
        if missing_cat:
            not_passed(f"per_category_instock() is missing categories: {missing_cat}")
        extra_cat = [c for c in got_cat if c not in expected_cat]
        if extra_cat:
            not_passed(f"per_category_instock() has unexpected categories: {extra_cat}")

        for cat, exp in expected_cat.items():
            count, avg = got_cat[cat]
            if int(count) != exp["count"]:
                not_passed(
                    f"per_category_instock(): category={cat!r} count={count}, "
                    f"expected {exp['count']} exactly"
                )
            if abs(float(avg) - exp["avg"]) > AVG_TOLERANCE:
                not_passed(
                    f"per_category_instock(): category={cat!r} avg={avg}, "
                    f"expected {exp['avg']} within {AVG_TOLERANCE}"
                )

        # 4. Top 10 sellers by observation count.
        expected_sellers = gt["top_sellers_by_count"]
        got_sellers = build.top_sellers(client)
        got_sellers = [[int(sid), int(cnt)] for sid, cnt in got_sellers]
        if got_sellers != [[int(sid), int(cnt)] for sid, cnt in expected_sellers]:
            not_passed(
                f"top_sellers()={got_sellers}, expected {expected_sellers} exactly, in order"
            )

        passed(
            f"{len(expected_daily)} rollup keys matched; total_price_sum within "
            f"{PRICE_SUM_TOLERANCE}; {len(expected_cat)} categories matched "
            f"per_category_instock; top {len(expected_sellers)} sellers matched exactly"
        )
    finally:
        try:
            _drop_all_t09(client)
        finally:
            client.close()


if __name__ == "__main__":
    main()
