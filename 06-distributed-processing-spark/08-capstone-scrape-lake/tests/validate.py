"""Validator for 08-capstone-scrape-lake.

Three checkpoints:

--cp1   Calls the learner's src/pipeline.py build_silver(...) directly (this
        IS the write job, not a separate read-only check — running this
        builds s3a://price-lake-05/capstone/silver). Then checks: per-month
        row counts match ground-truth.json's rows_by_month exactly (18/18);
        total matches distinct_rows; rows_by_region (derived independently,
        in pure Python, from rows_by_source + sources.csv's source_id ->
        region map) matches the lake's actual per-region counts;
        region/vertical/tier columns present; layout is month=<value>
        directories with a small, bounded file count per partition; the
        returned plan shows two distinct BroadcastHashJoin nodes and no
        SortMergeJoin.

--cp2   Calls the learner's src/tuned.py run_naive(...) and run_tuned(...)
        directly against the CP1 silver lake (fails cleanly if it isn't
        there yet). Checks: both DataFrames agree with an independent
        month-over-month result per region; the naive plan contains a
        SortMergeJoin; the tuned plan's "== Final Plan ==" section
        contains two BroadcastHashJoin nodes and no SortMergeJoin; and
        results-local.json (written separately by tests/bench.py, not by
        this validator) shows tuned_seconds meaningfully below
        naive_seconds.

--cp3   NOTES.md and DESIGN.md both have real content (check_notes_filled,
        DESIGN.md held to a higher bar).

No flags: run all three in order, stop at the first failure.

Usage (from module root, always via the container -- CP1/CP2 need a live
SparkSession with s3a wired up):
    ./run.sh 08-capstone-scrape-lake/tests/validate.py [--cp1] [--cp2] [--cp3]
"""

import argparse
import math
import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TASK_ROOT = TESTS_DIR.parent
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))

from harness.common import (  # noqa: E402
    REFERENCE_DIR,
    RAW_EVENTS_DIR,
    S3_BUCKET,
    adaptive_final_plan,
    approx,
    check_notes_filled,
    count_plan_nodes,
    get_plan,
    load_ground_truth,
    load_learner_module,
    load_results,
    passed,
    read_reference,
)

SILVER_DEST = f"s3a://{S3_BUCKET}/capstone/silver"
NOTES_PATH = TASK_ROOT / "NOTES.md"
DESIGN_PATH = TASK_ROOT / "DESIGN.md"
RESULTS_PATH = TASK_ROOT / "results-local.json"

MONTH_A, MONTH_B = "2025-11", "2025-12"
RESULT_COLUMNS = {"region", "sum_delta", "avg_delta", "n"}
MAX_FILES_PER_MONTH = 8
# Empirically measured on the reference machine (2M-row committed dataset,
# local[*], S3 endpoint in the same Compose stack): naive ~1.1s, tuned ~0.4-0.5s
# via the noop sink, consistently a >2x gap across repeated runs. This
# margin (require tuned at most 90% of naive) is generous slack under
# that observed ratio -- see README/NOTES for the honesty caveat about
# local-mode timing noise at small scale.
MAX_TUNED_OVER_NAIVE_RATIO = 0.9


def _cp_fail(cp, reason):
    print(f"NOT PASSED [{cp}]: {reason}")
    sys.exit(1)


def _expected_rows_by_region(gt, source_labels):
    expected = {}
    for source_id, count in gt["rows_by_source"].items():
        if count:
            region, _ = source_labels[source_id]
            expected[region] = expected.get(region, 0) + count
    return expected


def _check_enrichment(lake_df, labels_by_id, id_column, *fields):
    for row in lake_df.select(id_column, *fields).distinct().take(len(labels_by_id) + 1):
        item_id = str(row[id_column])
        expected = labels_by_id.get(item_id)
        actual = tuple(row[field] for field in fields)
        if expected is None or actual != expected:
            _cp_fail("cp1", f"{id_column}={item_id} has {fields}={actual}, expected {expected}")


def _reference_cp2(lake_df, regions):
    from pyspark.sql import functions as F

    monthly = lake_df.where(
        (F.col("http_status") == 200) & F.col("month").isin(MONTH_A, MONTH_B)
    ).groupBy("product_id", "source_id").agg(
        F.avg(F.when(F.col("month") == MONTH_A, F.col("price"))).alias("previous"),
        F.avg(F.when(F.col("month") == MONTH_B, F.col("price"))).alias("current"),
    )
    lookup = F.create_map(*[
        F.lit(value)
        for source_id, (region,) in regions.items()
        for value in (source_id, region)
    ])
    deltas = (
        monthly.select(
            F.element_at(lookup, F.col("source_id").cast("string")).alias("region"),
            (F.col("current") - F.col("previous")).alias("delta"),
        )
        .where(F.col("delta").isNotNull() & F.col("region").isNotNull())
    )
    return {
        row["region"]: (row["sum_delta"], row["avg_delta"], row["n"])
        for row in deltas.groupBy("region").agg(
            F.sum("delta").alias("sum_delta"),
            F.avg("delta").alias("avg_delta"),
            F.count("delta").alias("n"),
        ).collect()
    }


def _check_cp2_rows(name, rows, expected):
    actual = {}
    for row in rows:
        region = row["region"]
        if region in actual:
            _cp_fail("cp2", f"{name} returned duplicate rows for region {region!r}")
        actual[region] = row
    if actual.keys() != expected.keys():
        missing = expected.keys() - actual.keys()
        extra = actual.keys() - expected.keys()
        _cp_fail("cp2", f"{name} region mismatch: missing {list(missing)}, unexpected {list(extra)}")
    for region, (expected_sum, expected_avg, expected_n) in expected.items():
        row = actual[region]
        if row["n"] != expected_n:
            _cp_fail("cp2", f"{name} region {region}: n={row['n']}, expected {expected_n}")
        approx(row["sum_delta"], expected_sum, what=f"{name} region {region} sum_delta")
        approx(row["avg_delta"], expected_avg, what=f"{name} region {region} avg_delta")


def run_cp1():
    gt = load_ground_truth()
    mod = load_learner_module(TASK_ROOT / "src" / "pipeline.py", "pipeline")
    if not hasattr(mod, "build_silver"):
        _cp_fail("cp1", "src/pipeline.py has no build_silver(...) function")

    from pyspark.sql import SparkSession
    from pyspark.sql import functions as F

    spark = SparkSession.builder.appName("08-capstone-cp1-validate").master("local[*]").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")

    try:
        print("running build_silver (this writes the lake) ...")
        try:
            report = mod.build_silver(spark, RAW_EVENTS_DIR, REFERENCE_DIR, SILVER_DEST)
        except NotImplementedError:
            _cp_fail("cp1", "scaffold not implemented yet (NotImplementedError)")
        except Exception as e:
            _cp_fail("cp1", f"build_silver() raised {type(e).__name__}: {e}")

        if not isinstance(report, dict) or not {"plan", "total_rows", "rows_by_month"} <= report.keys():
            _cp_fail("cp1", "build_silver() must return {'plan': str, 'total_rows': int, 'rows_by_month': dict}")

        plan = report["plan"]
        n_broadcast = count_plan_nodes(plan, "BroadcastHashJoin")
        if n_broadcast != 2:
            _cp_fail("cp1", f"returned plan shows {n_broadcast} BroadcastHashJoin nodes, expected 2")
        if count_plan_nodes(plan, "SortMergeJoin"):
            _cp_fail("cp1", "returned plan contains a SortMergeJoin -- expected both reference joins to broadcast")

        # --- independent read-back of the lake ---
        try:
            lake_df = spark.read.parquet(SILVER_DEST)
        except Exception as e:
            _cp_fail("cp1", f"could not read {SILVER_DEST} after build_silver() returned: {type(e).__name__}: {e}")

        if "month" not in lake_df.columns:
            _cp_fail("cp1", f"lake at {SILVER_DEST} has no 'month' column")
        required_columns = {"source_id", "category_id", "region", "vertical", "tier"}
        missing_columns = required_columns - set(lake_df.columns)
        if missing_columns:
            _cp_fail("cp1", f"lake at {SILVER_DEST} is missing columns {sorted(missing_columns)}")

        counts = {
            row["month"]: row["cnt"]
            for row in lake_df.groupBy("month").agg(F.count(F.lit(1)).alias("cnt")).collect()
        }
        total = sum(counts.values())
        expected_rows_by_month = gt["rows_by_month"]

        missing = sorted(set(expected_rows_by_month) - set(counts))
        extra = sorted(set(counts) - set(expected_rows_by_month))
        if missing:
            _cp_fail("cp1", f"lake is missing month partition(s): {missing}")
        if extra:
            _cp_fail("cp1", f"lake has unexpected month partition(s): {extra}")
        mismatches = {m: (counts[m], expected_rows_by_month[m]) for m in expected_rows_by_month if counts[m] != expected_rows_by_month[m]}
        if mismatches:
            sample = dict(list(mismatches.items())[:5])
            _cp_fail("cp1", f"per-month row counts wrong for {len(mismatches)} month(s), e.g. {sample}")
        if total != gt["distinct_rows"]:
            _cp_fail("cp1", f"total rows in lake = {total}, expected ground-truth distinct_rows = {gt['distinct_rows']}")

        if report["total_rows"] != total or report["rows_by_month"] != counts:
            _cp_fail("cp1", "returned totals and per-month counts must agree with the written lake")

        source_labels = read_reference(REFERENCE_DIR / "sources.csv", "source_id", "region", "tier")
        category_labels = read_reference(REFERENCE_DIR / "categories.csv", "category_id", "vertical")
        _check_enrichment(lake_df, source_labels, "source_id", "region", "tier")
        _check_enrichment(lake_df, category_labels, "category_id", "vertical")

        expected_region = _expected_rows_by_region(gt, source_labels)
        actual_region = {
            row["region"]: row["cnt"]
            for row in lake_df.groupBy("region").agg(F.count(F.lit(1)).alias("cnt")).collect()
        }
        region_mismatches = {
            r: (actual_region.get(r), expected_region[r])
            for r in expected_region
            if actual_region.get(r) != expected_region[r]
        }
        if region_mismatches:
            _cp_fail("cp1", f"rows_by_region mismatch vs. sources.csv-derived expectation: {region_mismatches}")

        # --- layout: month= dirs, bounded file count per partition ---
        files_df = lake_df.withColumn("_f", F.input_file_name())
        file_rows = files_df.select("month", "_f").distinct().collect()
        files_per_month = {}
        for row in file_rows:
            files_per_month.setdefault(row["month"], set()).add(row["_f"])
            if f"month={row['month']}" not in row["_f"]:
                _cp_fail("cp1", f"file path for month={row['month']} does not contain its own month= segment: {row['_f']}")
        bad = {m: len(fs) for m, fs in files_per_month.items() if len(fs) > MAX_FILES_PER_MONTH or len(fs) == 0}
        if bad:
            sample = dict(list(bad.items())[:5])
            _cp_fail("cp1", f"file count per month partition out of bounds (1..{MAX_FILES_PER_MONTH}): {sample}")

        print(
            f"PASSED [cp1]: {total} rows across {len(counts)} months, "
            f"{n_broadcast} BroadcastHashJoin nodes, enrichment and regional counts match"
        )
    finally:
        spark.stop()

    return True


def run_cp2():
    mod = load_learner_module(TASK_ROOT / "src" / "tuned.py", "tuned")
    for fn in ("run_naive", "run_tuned"):
        if not hasattr(mod, fn):
            _cp_fail("cp2", f"src/tuned.py has no {fn}(...) function")

    from pyspark.sql import SparkSession
    from pyspark.errors import AnalysisException

    spark = SparkSession.builder.appName("08-capstone-cp2-validate").master("local[*]").getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")

    try:
        try:
            lake_df = spark.read.parquet(SILVER_DEST)
            lake_df.take(1)
        except (AnalysisException, Exception) as e:
            msg = str(e)
            if "Path does not exist" in msg or "does not exist" in msg or "NoSuchBucket" in msg or "404" in msg:
                _cp_fail("cp2", f"no silver lake found at {SILVER_DEST} -- run your CP1 job first (./run.sh .../tests/validate.py --cp1)")
            raise

        try:
            naive_df = mod.run_naive(spark, SILVER_DEST)
        except NotImplementedError:
            _cp_fail("cp2", "run_naive scaffold not implemented yet (NotImplementedError)")
        if set(naive_df.columns) != RESULT_COLUMNS or len(naive_df.columns) != len(RESULT_COLUMNS):
            _cp_fail("cp2", f"run_naive() result must have these columns: {sorted(RESULT_COLUMNS)}")
        plan_naive = get_plan(naive_df)
        rows_naive = naive_df.collect()

        try:
            tuned_df = mod.run_tuned(spark, SILVER_DEST)
        except NotImplementedError:
            _cp_fail("cp2", "run_tuned scaffold not implemented yet (NotImplementedError)")
        if set(tuned_df.columns) != RESULT_COLUMNS or len(tuned_df.columns) != len(RESULT_COLUMNS):
            _cp_fail("cp2", f"run_tuned() result must have these columns: {sorted(RESULT_COLUMNS)}")
        rows_tuned = tuned_df.collect()
        plan_tuned_after = get_plan(tuned_df)

        regions = read_reference(REFERENCE_DIR / "sources.csv", "source_id", "region")
        expected = _reference_cp2(lake_df, regions)
        _check_cp2_rows("run_naive", rows_naive, expected)
        _check_cp2_rows("run_tuned", rows_tuned, expected)

        if not count_plan_nodes(plan_naive, "SortMergeJoin") or count_plan_nodes(plan_naive, "BroadcastHashJoin"):
            _cp_fail("cp2", "run_naive's plan must use SortMergeJoin without BroadcastHashJoin")

        final_section = adaptive_final_plan(plan_tuned_after)
        if final_section is None:
            _cp_fail("cp2", "run_tuned's executed plan is missing the AQE Final Plan section")
        if count_plan_nodes(final_section, "BroadcastHashJoin") != 2:
            _cp_fail("cp2", "run_tuned's final plan must broadcast the monthly join and the source dimension")
        if count_plan_nodes(final_section, "SortMergeJoin"):
            _cp_fail("cp2", "run_tuned's final plan still contains a SortMergeJoin")

        # --- timing, informational-but-gated per results-local.json ---
        results = load_results(RESULTS_PATH, what="results-local.json (run tests/bench.py first)")
        for key in ("naive_seconds", "tuned_seconds"):
            if key not in results:
                _cp_fail("cp2", f"results-local.json missing '{key}' -- run tests/bench.py, don't hand-edit this file")
        naive_s, tuned_s = results["naive_seconds"], results["tuned_seconds"]
        if any(not math.isfinite(seconds) or seconds <= 0 for seconds in (naive_s, tuned_s)):
            _cp_fail("cp2", "benchmark times must be finite and positive; rerun tests/bench.py")
        if tuned_s > naive_s * MAX_TUNED_OVER_NAIVE_RATIO:
            _cp_fail(
                "cp2",
                f"tuned_seconds ({tuned_s:.2f}) is not clearly below naive_seconds ({naive_s:.2f}) -- "
                f"expected tuned <= {MAX_TUNED_OVER_NAIVE_RATIO} x naive; rerun tests/bench.py if this looks like a fluke",
            )

        print(
            f"PASSED [cp2]: both results match the reference for {len(expected)} region(s); naive plan has SortMergeJoin, "
            f"tuned's final plan has BroadcastHashJoin only; tuned {tuned_s:.2f}s vs naive {naive_s:.2f}s"
        )
    finally:
        spark.stop()

    return True


def run_cp3():
    check_notes_filled(DESIGN_PATH, min_chars=1500, what="DESIGN.md")
    check_notes_filled(NOTES_PATH, min_chars=250, what="NOTES.md")
    print("PASSED [cp3]: DESIGN.md and NOTES.md both have real content")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cp1", action="store_true")
    ap.add_argument("--cp2", action="store_true")
    ap.add_argument("--cp3", action="store_true")
    args = ap.parse_args()

    selected = [flag for flag in (args.cp1, args.cp2, args.cp3) if flag]
    run_all = not selected

    try:
        if run_all or args.cp1:
            run_cp1()
        if run_all or args.cp2:
            run_cp2()
        if run_all or args.cp3:
            run_cp3()
    except SystemExit:
        raise
    except Exception as e:
        print(f"NOT PASSED: unexpected error: {type(e).__name__}: {e}")
        sys.exit(1)

    passed("cp1, cp2, cp3" if run_all else "requested checkpoint(s)")


if __name__ == "__main__":
    main()
