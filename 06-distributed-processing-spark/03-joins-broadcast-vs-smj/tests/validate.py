"""Validator for 03-joins-broadcast-vs-smj.

Needs a live SparkSession, so it runs inside the container:
    ./run.sh 03-joins-broadcast-vs-smj/tests/validate.py
"""

import sys
from collections import defaultdict
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))

from harness.common import (  # noqa: E402
    RAW_EVENTS_DIR,
    REFERENCE_DIR,
    adaptive_final_plan,
    check_notes_filled,
    count_plan_nodes,
    fail,
    guarded,
    load_ground_truth,
    load_learner_module,
    passed,
    plan_has,
    read_reference,
)


def _counts_by_label(counts_by_id, label_by_id):
    result = defaultdict(int)
    for item_id, count in counts_by_id.items():
        if count:
            (label,) = label_by_id[item_id]
            result[label] += count
    return dict(result)


def _category_counts(spark, gt):
    if "rows_by_category" in gt:
        return gt["rows_by_category"]

    # Datasets generated before rows_by_category was recorded can be reused.
    from pyspark.sql import functions as F

    raw = spark.read.text(str(RAW_EVENTS_DIR / "part-*.jsonl")).distinct()
    parsed = raw.select(
        F.from_json("value", "category_id INT, _corrupt_record STRING").alias("event")
    )
    counts = (
        parsed.where(F.col("event._corrupt_record").isNull() & F.col("event.category_id").isNotNull())
        .select("event.category_id")
        .groupBy("category_id")
        .count()
    )
    return {str(row["category_id"]): row["count"] for row in counts.collect()}


@guarded
def main():
    if not RAW_EVENTS_DIR.exists() or not any(RAW_EVENTS_DIR.glob("*.jsonl")):
        fail(f"no raw data at {RAW_EVENTS_DIR} — run `uv run python generate.py` from the module root first")
    if not (REFERENCE_DIR / "sources.csv").exists() or not (REFERENCE_DIR / "categories.csv").exists():
        fail(f"no reference tables at {REFERENCE_DIR} — run `uv run python generate.py` from the module root first")

    gt = load_ground_truth()

    mod = load_learner_module(TASK_ROOT / "src" / "joins.py", "joins")
    for fn in ("broadcast_enrich", "force_sort_merge", "aqe_converts_join"):
        if not hasattr(mod, fn):
            fail(f"src/joins.py has no {fn}(...) function")

    from pyspark.sql import SparkSession

    spark = SparkSession.builder.appName("03-joins-validate").master("local[*]").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")

    try:
        # --- broadcast_enrich ---
        be = mod.broadcast_enrich(spark, RAW_EVENTS_DIR, REFERENCE_DIR)
        if not isinstance(be, dict):
            fail(f"broadcast_enrich must return a dict, got {type(be).__name__}")
        for key in ("plan", "deduped_row_count", "rows_by_region", "rows_by_vertical"):
            if key not in be:
                fail(f"broadcast_enrich result missing key '{key}'")

        be_plan = be["plan"]
        if count_plan_nodes(be_plan, "BroadcastHashJoin") != 2:
            fail(
                "broadcast_enrich plan does not have exactly two BroadcastHashJoin nodes — "
                "expected both the sources and categories joins to broadcast"
            )
        if count_plan_nodes(be_plan, "SortMergeJoin"):
            fail("broadcast_enrich plan contains 'SortMergeJoin' — both joins should be broadcast, none sort-merge")

        if be["deduped_row_count"] != gt["distinct_rows"]:
            fail(
                f"broadcast_enrich deduped_row_count={be['deduped_row_count']}, "
                f"expected ground-truth distinct_rows={gt['distinct_rows']}"
            )

        regions = read_reference(REFERENCE_DIR / "sources.csv", "source_id", "region")
        expected_region = _counts_by_label(gt["rows_by_source"], regions)
        if be["rows_by_region"] != expected_region:
            fail(f"rows_by_region={be['rows_by_region']}, expected {expected_region}")

        verticals = read_reference(REFERENCE_DIR / "categories.csv", "category_id", "vertical")
        expected_vertical = _counts_by_label(_category_counts(spark, gt), verticals)
        if be["rows_by_vertical"] != expected_vertical:
            fail(f"rows_by_vertical={be['rows_by_vertical']}, expected {expected_vertical}")

        # --- force_sort_merge ---
        fsm = mod.force_sort_merge(spark, RAW_EVENTS_DIR)
        if not isinstance(fsm, dict):
            fail(f"force_sort_merge must return a dict, got {type(fsm).__name__}")
        for key in ("plan", "row_count", "broadcast_row_count"):
            if key not in fsm:
                fail(f"force_sort_merge result missing key '{key}'")

        fsm_plan = fsm["plan"]
        if count_plan_nodes(fsm_plan, "SortMergeJoin") != 1:
            fail("force_sort_merge plan does not contain 'SortMergeJoin'")
        if count_plan_nodes(fsm_plan, "BroadcastHashJoin"):
            fail("force_sort_merge plan contains 'BroadcastHashJoin' — expected a pure sort-merge join")

        if fsm["row_count"] <= 0:
            fail(f"force_sort_merge row_count={fsm['row_count']}, expected a positive row count")
        if fsm["row_count"] != fsm["broadcast_row_count"]:
            fail(
                f"force_sort_merge row_count={fsm['row_count']} != "
                f"broadcast_row_count={fsm['broadcast_row_count']} — "
                "join strategy must not change the result"
            )

        # --- aqe_converts_join ---
        aq = mod.aqe_converts_join(spark, RAW_EVENTS_DIR)
        if not isinstance(aq, dict):
            fail(f"aqe_converts_join must return a dict, got {type(aq).__name__}")
        for key in ("plan_before_action", "plan_after_action", "row_count"):
            if key not in aq:
                fail(f"aqe_converts_join result missing key '{key}'")

        plan_before = aq["plan_before_action"]
        plan_after = aq["plan_after_action"]

        if not plan_has(plan_before, "isFinalPlan=false"):
            fail(
                "aqe_converts_join plan_before_action does not show 'isFinalPlan=false' — "
                "expected the plan captured before any action to still be un-adapted"
            )
        if (count_plan_nodes(plan_before, "SortMergeJoin") != 1
                or count_plan_nodes(plan_before, "BroadcastHashJoin")):
            fail("aqe_converts_join initial plan must have one SortMergeJoin and no BroadcastHashJoin")
        if not plan_has(plan_after, "isFinalPlan=true"):
            fail(
                "aqe_converts_join plan_after_action does not show 'isFinalPlan=true' — "
                "expected the plan captured after materializing the DataFrame to be the adapted final plan"
            )

        final_section = adaptive_final_plan(plan_after)
        if final_section is None:
            fail("aqe_converts_join plan_after_action has no '== Final Plan ==' section")
        if (count_plan_nodes(final_section, "BroadcastHashJoin") != 1
                or count_plan_nodes(final_section, "SortMergeJoin")):
            fail(
                "aqe_converts_join's adopted Final Plan does not contain BroadcastHashJoin — "
                "expected AQE to convert the join to a broadcast at runtime"
            )

        if aq["row_count"] <= 0:
            fail(f"aqe_converts_join row_count={aq['row_count']}, expected a positive row count")

    finally:
        spark.stop()

    check_notes_filled(TASK_ROOT / "NOTES.md")

    passed("broadcast enrichment, forced sort-merge, and AQE runtime conversion all check out")


if __name__ == "__main__":
    main()
