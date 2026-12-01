"""Validator for 10-olap-clickhouse-duckdb task 01 -- mergetree-and-primary-index.

Checks TWO independent things about the learner's src/queries.py:

  1. Correctness -- category_instock_agg() must reproduce
     data/ground-truth.json's per_category_instock exactly (count) and
     within a rounding tolerance (avg_price).
  2. The pruning proof -- pruned_sum() must read far fewer rows off disk
     (harness.ch_read_rows) than full_scan_sum(), and one_product_history()
     for a single real product must read far fewer rows still. This is the
     structural evidence that the MergeTree ORDER BY acts as a sparse
     primary index and lets ClickHouse skip granules.

Run from this task's directory:

    uv run python tests/validate.py
"""

import sys
from collections import Counter
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))
sys.path.insert(0, str(TASK_ROOT))

from harness.common import (  # noqa: E402
    ch_client,
    ch_query,
    ch_profile_query,
    guarded,
    load_ground_truth,
    matches_count,
    not_passed,
    passed,
    within_tolerance,
)
from src.queries import (  # noqa: E402
    category_instock_agg,
    full_scan_sum,
    one_product_history,
    pruned_sum,
)

AVG_TOLERANCE = 0.01
SUM_TOLERANCE = 0.01
PRUNE_MAX_PRODUCT_ID = 50
# The pruned read must be a small fraction of the full-scan read to count
# as proof of pruning, not just "somewhat less".
PRUNE_FRACTION = 0.10


def _check_sum(label, rows, expected):
    if len(rows) != 1 or len(rows[0]) != 1 or not within_tolerance(rows[0][0], expected, SUM_TOLERANCE):
        not_passed(f"{label}() must return the correct price sum as a single value")


@guarded
def main():
    gt = load_ground_truth()
    expected = gt["per_category_instock"]
    total_rows = gt["row_counts"]["observations"]

    client = ch_client()
    try:
        # 1. Correctness: category_instock_agg() vs ground truth.
        rows = ch_query(category_instock_agg(), client=client)
        if not rows:
            not_passed("category_instock_agg() returned no rows")

        got = {r[0]: (r[1], r[2]) for r in rows}

        if set(expected) != set(got) or len(rows) != len(expected):
            not_passed("category_instock_agg() must return one row per category")

        for cat, (exp_count, exp_avg) in (
            (c, (v["count"], v["avg"])) for c, v in expected.items()
        ):
            count, avg = got[cat]
            if not matches_count(count, exp_count):
                not_passed(
                    f"category_instock_agg(): category={cat!r} count={count}, "
                    f"expected {exp_count} exactly"
                )
            if not within_tolerance(avg, exp_avg, AVG_TOLERANCE):
                not_passed(
                    f"category_instock_agg(): category={cat!r} avg={avg}, "
                    f"expected {exp_avg} within {AVG_TOLERANCE}"
                )

        # 2. Pruning proof: full scan vs an ORDER-BY-prefix-aligned filter.
        full_rows, full_reads, _ = ch_profile_query(full_scan_sum(), client=client)
        _check_sum("full_scan_sum", full_rows, gt["price_sum"])
        if full_reads < total_rows * 0.9:
            not_passed(
                f"full_scan_sum() read only {full_reads} rows out of {total_rows} -- "
                "expected it to read (close to) the whole table; check it has no "
                "prunable WHERE clause"
            )

        category = "electronics"
        expected_pruned = ch_query(
            "SELECT sum(price) FROM observations_raw "
            "WHERE category = {category:String} AND product_id < {limit:UInt32}",
            params={"category": category, "limit": PRUNE_MAX_PRODUCT_ID},
            client=client,
        )[0][0]
        pruned_rows, pruned_reads, _ = ch_profile_query(
            pruned_sum(category, PRUNE_MAX_PRODUCT_ID), client=client
        )
        _check_sum("pruned_sum", pruned_rows, expected_pruned)
        if pruned_reads >= full_reads:
            not_passed(
                f"pruned_sum() read {pruned_reads} rows, full_scan_sum() read "
                f"{full_reads} -- pruned read did not beat the full scan"
            )
        if pruned_reads >= total_rows * PRUNE_FRACTION:
            not_passed(
                f"pruned_sum() read {pruned_reads} rows out of {total_rows} total "
                f"({pruned_reads / total_rows:.1%}) -- expected under "
                f"{PRUNE_FRACTION:.0%}; check the WHERE clause aligns with "
                "ORDER BY (category, product_id, scraped_at)"
            )

        sample = ch_query(
            "SELECT category, product_id FROM observations_raw "
            "WHERE category = {category:String} LIMIT 1",
            params={"category": category},
            client=client,
        )
        if not sample:
            not_passed("could not find a sample (category, product_id) row to probe")
        sample_category, sample_product_id = sample[0]
        expected_history = ch_query(
            "SELECT scraped_at, price FROM observations_raw "
            "WHERE category = {category:String} AND product_id = {product_id:UInt32}",
            params={"category": sample_category, "product_id": sample_product_id},
            client=client,
        )
        history_rows, history_reads, _ = ch_profile_query(
            one_product_history(sample_category, sample_product_id), client=client
        )
        if Counter(history_rows) != Counter(expected_history):
            not_passed("one_product_history() must return every (scraped_at, price) row for the requested product")
        if any(a[0] > b[0] for a, b in zip(history_rows, history_rows[1:])):
            not_passed("one_product_history() must return rows in scraped_at order")

        if history_reads >= full_reads:
            not_passed(
                f"one_product_history() read {history_reads} rows, full scan read "
                f"{full_reads} -- expected far fewer (single-product lookup should "
                "prune hard on category + product_id)"
            )

        passed(
            f"correctness OK for {len(expected)} categories; pruning proven: "
            f"full_scan={full_reads} rows, pruned_sum={pruned_reads} rows "
            f"({pruned_reads / total_rows:.2%} of {total_rows}), "
            f"one_product_history={history_reads} rows"
        )
    finally:
        client.close()


if __name__ == "__main__":
    main()
