"""Validate the initial backfill and the scope of its repair."""

import argparse
import json
import os
import sys
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))

from harness.common import guarded, load_ground_truth, not_passed, passed, pg_connect  # noqa: E402

os.environ.setdefault("PGCONNECT_TIMEOUT", "5")

DAG_ID = "t02_incremental_load"
REPAIRED_DAYS = {"2025-06-06", "2025-06-07", "2025-06-08"}
CHECKPOINT = TASK_ROOT / "tests" / "repair-checkpoint-local.json"


def check_staging(cur, expected, absent_days):
    cur.execute(
        "SELECT dt::text, count(*), count(DISTINCT line_no) "
        "FROM staging.price_records_raw WHERE dt = ANY(%s::date[]) GROUP BY dt",
        (list(expected),),
    )
    actual = {day: (count, unique) for day, count, unique in cur.fetchall()}
    for day, expected_count in expected.items():
        count, unique = actual.get(day, (0, 0))
        wanted = 0 if day in absent_days else expected_count
        if count != wanted or unique != wanted:
            not_passed(f"{day}: found {count} staging rows and {unique} distinct line numbers, expected {wanted}")


def record_checkpoint(cur, expected):
    check_staging(cur, expected, REPAIRED_DAYS)
    cur.execute(
        "SELECT id, dt::text, status, run_id FROM ops.load_audit WHERE dag_id = %s",
        (DAG_ID,),
    )
    records = cur.fetchall()
    completed = {
        day for _, day, status, run_id in records
        if status == "success" and run_id.startswith("backfill__")
    }
    missing = set(expected) - completed
    if missing:
        not_passed(f"initial Airflow backfill audit is missing for {', '.join(sorted(missing))}")
    CHECKPOINT.write_text(
        json.dumps({"last_audit_id": max(record[0] for record in records)}) + "\n",
        encoding="utf-8",
    )


def check_repair(cur, expected):
    if not CHECKPOINT.exists():
        not_passed("missing repair checkpoint — apply src/repair.sql and run with --before-repair")
    checkpoint = json.loads(CHECKPOINT.read_text(encoding="utf-8"))
    check_staging(cur, expected, set())
    cur.execute(
        "SELECT dt::text, status, run_id FROM ops.load_audit WHERE dag_id = %s AND id > %s",
        (DAG_ID, checkpoint["last_audit_id"]),
    )
    records = cur.fetchall()
    extra = {day for day, _, _ in records} - REPAIRED_DAYS
    if extra:
        not_passed(f"repair ran for unaffected dates: {', '.join(sorted(extra))}")
    repaired = {
        day for day, status, run_id in records
        if status == "success" and run_id.startswith("backfill__")
    }
    missing = REPAIRED_DAYS - repaired
    if missing:
        not_passed(f"successful Airflow repair audit is missing for {', '.join(sorted(missing))}")


@guarded
def main():
    import psycopg

    parser = argparse.ArgumentParser()
    parser.add_argument("--before-repair", action="store_true")
    args = parser.parse_args()

    gt = load_ground_truth()
    days = gt["days"]
    if len(days) != 14:
        not_passed(f"ground truth lists {len(days)} days, expected 14")
    expected = {day: gt["per_day"][day]["parseable_records"] for day in days}
    try:
        with pg_connect() as conn, conn.cursor() as cur:
            if args.before_repair:
                record_checkpoint(cur, expected)
            else:
                check_repair(cur, expected)
    except psycopg.errors.UndefinedTable:
        not_passed("warehouse tables do not exist — apply src/ddl.sql from Task 01 first")

    if args.before_repair:
        passed("recorded the three empty partitions and the initial backfill audit")
    passed("all 14 partitions restored, with new backfill audit only for the three repair dates")


if __name__ == "__main__":
    main()
