"""CP2 validator for 08-capstone-converge: chaos consistency.

Exercises recovery from a crash during snapshot consumption and a second
crash during streaming. Adds a column while the connector is running,
resumes the connector after writes made during a stop, verifies a lag
snapshot, and checks convergence and applied changes after a final run.

Run from this task's directory:

    uv run python tests/validate_cp2.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))
sys.path.insert(0, str(TASK_ROOT / "tests"))

from harness.common import (  # noqa: E402
    committed_offsets,
    end_offsets,
    guarded,
    load_ground_truth,
    mart_connect,
    not_passed,
    passed,
    resume_connector,
    slot_lsn_positions,
    source_connect,
    stop_connector,
    verify_injected_crash,
    wait_for_topic_total,
    wal_lag_bounds,
)
from generate import build_workload  # noqa: E402
from validate_cp1 import (  # noqa: E402
    CONNECTOR_NAME,
    PIPELINE_SCRIPT,
    SLOT_NAME,
    TOPIC,
    apply_workload,
    check_converged,
    checkpoint,
    count_non_tombstone_events,
    fetch_applied_changes,
    register_cap_connector,
    run_pipeline,
)

MONITOR_SCRIPT = TASK_ROOT / "src" / "monitor.py"
GROUP_ID = "cap-materializer"
ALERT_CONSUMER_LAG_THRESHOLD = 5000
ALERT_SLOT_LAG_BYTES_THRESHOLD = 5_000_000

CRASH_1_AFTER = 9000
CRASH_RUN_TIMEOUT = 300
BURST_RUN_TIMEOUT = 600
FINAL_RUN_TIMEOUT = 600
MONITOR_TIMEOUT = 60

DISCOUNT_OFFER_IDS = list(range(1, 41))  # deterministic: offers 1..40
DISCOUNT_INSERT_BASE = 2_000_000
DISCOUNT_INSERT_COUNT = 5

WORKLOAD_SEED = 102
WORKLOAD_N_INSERT = 600
WORKLOAD_N_UPDATE = 1200
WORKLOAD_N_DELETE = 300


def _last_line(text):
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else "(no output)"


def evolve_schema():
    conn = source_connect()
    try:
        cur = conn.cursor()
        cur.execute("ALTER TABLE shop.offers ADD COLUMN discount_pct NUMERIC(5, 2)")
        conn.commit()
    finally:
        conn.close()


def apply_discount_burst():
    """Deterministic: sets discount_pct on offers 1..40 (formula on
    offer_id, no randomness needed) and inserts a handful of brand new
    offers that already carry discount_pct -- both cases the pipeline must
    pick up via after.get("discount_pct") once the ALTER above has landed."""
    conn = source_connect()
    try:
        cur = conn.cursor()
        for offer_id in DISCOUNT_OFFER_IDS:
            pct = round((offer_id * 3.7) % 45.0, 2)
            cur.execute(
                "UPDATE shop.offers SET discount_pct = %s, updated_at = now() WHERE offer_id = %s",
                (pct, offer_id),
            )
        for i in range(DISCOUNT_INSERT_COUNT):
            offer_id = DISCOUNT_INSERT_BASE + i
            pct = round((i + 1) * 5.5, 2)
            cur.execute(
                "INSERT INTO shop.offers "
                "(offer_id, product_id, seller, price, currency, in_stock, discount_pct, updated_at) "
                "VALUES (%s, 1, 'NovaMarket', 19.99, 'USD', true, %s, now())",
                (offer_id, pct),
            )
        conn.commit()
    finally:
        conn.close()


def run_monitor(timeout=MONITOR_TIMEOUT):
    env = os.environ.copy()
    try:
        return subprocess.run(
            ["uv", "run", "python", str(MONITOR_SCRIPT)],
            cwd=str(TASK_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        not_passed("uv not found on PATH")
    except subprocess.TimeoutExpired:
        return None


def check_lag_snapshot():
    high = end_offsets(TOPIC)
    committed = committed_offsets(GROUP_ID, TOPIC)
    before = slot_lsn_positions(SLOT_NAME, "restart_lsn")
    result = run_monitor()
    if result is None:
        not_passed(f"monitor.py did not exit within {MONITOR_TIMEOUT}s")
    if result.returncode != 0:
        not_passed(f"monitor.py exited {result.returncode} -- {_last_line(result.stderr or result.stdout)}")
    low_slot_lag, high_slot_lag = wal_lag_bounds(before, slot_lsn_positions(SLOT_NAME, "restart_lsn"))

    with mart_connect() as conn:
        rows = conn.execute(
            "SELECT snapshot_id, topic, group_id, partition, high_watermark, "
            "committed_offset, consumer_lag, slot_lag_bytes, alert "
            "FROM ops.cap_lag_snapshots ORDER BY partition"
        ).fetchall()

    if not rows or len({row[0] for row in rows}) != 1:
        not_passed("monitor.py must write exactly one lag snapshot")
    if [row[3] for row in rows] != sorted(high):
        not_passed(f"lag snapshot must contain exactly one row per partition: {sorted(high)}")
    for _, topic, group, partition, watermark, offset, lag, slot_lag, alert in rows:
        expected_offset = committed.get(partition, -1)
        expected_lag = max(0, high[partition] - max(0, expected_offset))
        if (topic, group, watermark, offset, lag) != (
            TOPIC, GROUP_ID, high[partition], expected_offset, expected_lag
        ):
            not_passed(f"partition {partition}: lag snapshot does not match Kafka watermarks and committed offsets")
        if slot_lag is None or not low_slot_lag <= slot_lag <= high_slot_lag:
            not_passed(f"partition {partition}: slot lag {slot_lag!r} outside [{low_slot_lag}, {high_slot_lag}]")
        expected_alert = lag > ALERT_CONSUMER_LAG_THRESHOLD or slot_lag > ALERT_SLOT_LAG_BYTES_THRESHOLD
        if alert != expected_alert:
            not_passed(f"partition {partition}: alert={alert}, expected {expected_alert}")
    if len({row[7] for row in rows}) != 1:
        not_passed("all partitions in one snapshot must report the same slot lag")
    return len(rows)


def run_chaos_checkpoint():
    register_cap_connector()
    snapshot_count = load_ground_truth()["n_offers"]
    wait_for_topic_total(TOPIC, snapshot_count)

    first = run_pipeline({"S08_CRASH_AFTER": str(CRASH_1_AFTER)}, CRASH_RUN_TIMEOUT)
    snapshot_applied = verify_injected_crash(
        first, CRASH_1_AFTER, TOPIC, GROUP_ID, fetch_applied_changes, phase="snapshot",
    )

    evolve_schema()
    apply_discount_burst()
    discount_total = snapshot_count + len(DISCOUNT_OFFER_IDS) + DISCOUNT_INSERT_COUNT
    wait_for_topic_total(TOPIC, discount_total)

    if not stop_connector(CONNECTOR_NAME):
        not_passed(f"could not stop connector {CONNECTOR_NAME} before the second burst")
    ops = build_workload(
        seed=WORKLOAD_SEED,
        n_insert=WORKLOAD_N_INSERT,
        n_update=WORKLOAD_N_UPDATE,
        n_delete=WORKLOAD_N_DELETE,
    )
    apply_workload(ops)
    wait_for_topic_total(TOPIC, discount_total)
    resume_connector(CONNECTOR_NAME)
    offsets = wait_for_topic_total(
        TOPIC, discount_total + WORKLOAD_N_INSERT + WORKLOAD_N_UPDATE + 2 * WORKLOAD_N_DELETE
    )

    partition = next(iter(offsets))
    next_unread = max(0, committed_offsets(GROUP_ID, TOPIC).get(partition, -1))
    crash_after = discount_total - next_unread + WORKLOAD_N_INSERT // 2
    second = run_pipeline({"S08_CRASH_AFTER": str(crash_after)}, BURST_RUN_TIMEOUT)
    verify_injected_crash(
        second, crash_after, TOPIC, GROUP_ID, fetch_applied_changes,
        previous_applied=snapshot_applied, start_offset=next_unread,
        phase="streaming", min_offset=discount_total,
    )

    partitions = check_lag_snapshot()
    final = run_pipeline({}, FINAL_RUN_TIMEOUT)
    if final is None:
        not_passed(f"final clean run did not exit within {FINAL_RUN_TIMEOUT}s")
    if final.returncode != 0:
        not_passed(f"final clean run exited {final.returncode} -- {_last_line(final.stderr or final.stdout)}")

    problem = check_converged(include_discount=True)
    if problem is not None:
        not_passed(f"after crashes, schema evolution, and connector resume: {problem}")

    expected_changes = count_non_tombstone_events()
    applied_changes = fetch_applied_changes()
    if applied_changes != expected_changes:
        not_passed(f"mart.cap_meta.applied_changes={applied_changes}, expected {expected_changes} from topic")

    return (
        f"replica.offers converged after two injected crashes, schema evolution, and connector resume; "
        f"{applied_changes} changes applied exactly once; lag verified for {partitions} partition(s)"
    )


@guarded
def main():
    if not PIPELINE_SCRIPT.exists():
        not_passed(f"src/pipeline.py not found at {PIPELINE_SCRIPT}")
    if not MONITOR_SCRIPT.exists():
        not_passed(f"src/monitor.py not found at {MONITOR_SCRIPT}")
    with checkpoint():
        message = run_chaos_checkpoint()
    passed(message)


if __name__ == "__main__":
    main()
