"""Validator for 09-prefect-migration.

Run from this task's directory:
    uv run python tests/validate.py

Targets module 07's own warehouse (localhost:54306, db pipelines).
"""

import shutil
import subprocess
import sys
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))

from harness.common import guarded, load_ground_truth, not_passed, passed, pg_connect, raw_day_file  # noqa: E402

FLOW_PATH = TASK_ROOT / "src" / "flow.py"
COMPARISON_PATH = TASK_ROOT / "COMPARISON.md"
SOURCE_DT = "2025-06-04"
VALIDATE_DT = "2025-06-17"
DAG_ID = "prefect:incremental_load"

REQUIRED_HEADINGS = [
    "Scheduling and backfill model",
    "Failure handling and retries",
    "Dev loop and testing",
    "Operational footprint",
    "Where I'd use which",
]

# The unfilled template (as shipped in src/COMPARISON.md, moved to
# COMPARISON.md for the learner to fill) is ~1672 chars of framing
# questions and headings. 1500 chars of real content on top of that
# comfortably rules out "left the template mostly as-is".
MIN_TOTAL_CHARS = 3170


def run_flow():
    return subprocess.run(
        ["uv", "run", "python", str(FLOW_PATH), "--date", VALIDATE_DT],
        cwd=str(TASK_ROOT),
        capture_output=True,
        text=True,
        timeout=300,
    )


def staging_rows(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT line_no, payload::text FROM staging.price_records_raw WHERE dt = %s ORDER BY line_no",
            (VALIDATE_DT,),
        )
        return cur.fetchall()


def audit_checkpoint(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT coalesce(max(id), 0) FROM ops.load_audit")
        return cur.fetchone()[0]


def check_fresh_audit(conn, checkpoint, run_number):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT status FROM ops.load_audit WHERE dag_id = %s AND dt = %s AND id > %s",
            (DAG_ID, VALIDATE_DT, checkpoint),
        )
        statuses = [row[0] for row in cur.fetchall()]
    if statuses != ["success"]:
        not_passed(f"flow run {run_number} must add exactly one successful audit row; found {statuses}")


def check_load(conn, expected_count):
    source = raw_day_file(SOURCE_DT)
    target = raw_day_file(VALIDATE_DT)
    if not source.is_file():
        not_passed(f"missing {source} — run the module generator first")
    if staging_rows(conn) or target.parent.exists():
        not_passed(f"validation date {VALIDATE_DT} already has input or staging data")

    target.parent.mkdir()
    try:
        shutil.copyfile(source, target)
        previous_rows = None
        for run_number in (1, 2):
            checkpoint = audit_checkpoint(conn)
            result = run_flow()
            if result.returncode != 0:
                tail = "\n".join((result.stdout + result.stderr).splitlines()[-40:])
                not_passed(f"flow run {run_number} exited {result.returncode}:\n{tail}")

            check_fresh_audit(conn, checkpoint, run_number)
            rows = staging_rows(conn)
            if len(rows) != expected_count:
                not_passed(f"flow run {run_number}: found {len(rows)} staging rows, expected {expected_count}")
            if previous_rows is not None and rows != previous_rows:
                not_passed("rerunning the flow changed the staged line numbers or payloads")
            previous_rows = rows
    finally:
        target.unlink(missing_ok=True)
        target.parent.rmdir()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM staging.price_records_raw WHERE dt = %s", (VALIDATE_DT,))
        conn.commit()


@guarded
def main():
    if not FLOW_PATH.exists():
        not_passed(f"missing {FLOW_PATH}")

    gt = load_ground_truth()
    day_gt = gt["per_day"].get(SOURCE_DT)
    if day_gt is None:
        not_passed(f"ground truth has no entry for {SOURCE_DT} — run generate.py from the module root first")

    if not COMPARISON_PATH.exists():
        not_passed(f"missing {COMPARISON_PATH}")
    text = COMPARISON_PATH.read_text(encoding="utf-8")

    missing_headings = [h for h in REQUIRED_HEADINGS if h not in text]
    if missing_headings:
        not_passed(f"COMPARISON.md is missing required section heading(s): {missing_headings}")

    if len(text) < MIN_TOTAL_CHARS:
        not_passed(
            f"COMPARISON.md is {len(text)} chars, expected at least {MIN_TOTAL_CHARS} "
            "(looks like the template was left mostly unfilled)"
        )

    with pg_connect() as conn:
        check_load(conn, day_gt["parseable_records"])

    passed("flow loaded an empty partition, preserved its rows on rerun, and added two successful audits")


if __name__ == "__main__":
    main()
