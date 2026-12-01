"""Verify crash recovery, observed group reassignment, and lag against the broker."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))
sys.path.insert(0, str(TASK_ROOT / "tests"))

from confluent_kafka import KafkaError, KafkaException
from harness.common import (  # noqa: E402
    admin_client,
    committed_offsets,
    end_offsets,
    guarded,
    not_passed,
    passed,
    pg_connect,
)
from validate_cp1 import (  # noqa: E402
    TOPIC,
    drop_result_tables,
    prepare_corpus,
    publish,
    run_pipeline,
    verify_all_tables,
)

PIPELINE_SCRIPT = TASK_ROOT / "src" / "pipeline.py"
MONITOR_SCRIPT = TASK_ROOT / "src" / "monitor.py"

GROUP_ID = "t10-pipeline"
CRASH_AFTER = 60000
REBALANCE_OBSERVATION_TIMEOUT = 45
CRASH_RUN_TIMEOUT = 300
REBALANCE_RUN_TIMEOUT = 900
FINAL_RUN_TIMEOUT = 600
MONITOR_TIMEOUT = 60


def _last_line(text):
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else "(no output)"


def _launch_pipeline(output):
    env = os.environ.copy()
    env.pop("S07_CRASH_AFTER", None)
    return subprocess.Popen(
        [sys.executable, str(PIPELINE_SCRIPT)],
        cwd=TASK_ROOT,
        env=env,
        stdout=output,
        stderr=subprocess.STDOUT,
    )


def _group_assignments(admin):
    try:
        description = admin.describe_consumer_groups([GROUP_ID], request_timeout=5)[GROUP_ID].result()
    except KafkaException as exc:
        if exc.args[0].code() != KafkaError.GROUP_ID_NOT_FOUND:
            raise
        return {}
    if description.state.name != "STABLE":
        return {}
    return {
        member.member_id: {tp.partition for tp in member.assignment.topic_partitions if tp.topic == TOPIC}
        for member in description.members
    }


def _wait_for_assignments(admin, processes, partitions):
    deadline = time.monotonic() + REBALANCE_OBSERVATION_TIMEOUT
    while time.monotonic() < deadline and all(process.poll() is None for process in processes):
        assignments = _group_assignments(admin)
        if (
            len(assignments) == len(processes)
            and all(assignments.values())
            and set.union(*assignments.values()) == partitions
            and sum(map(len, assignments.values())) == len(partitions)
        ):
            return assignments
        time.sleep(0.25)
    not_passed(f"never observed {len(processes)} pipeline member(s) owning disjoint partitions covering the topic")


def _verify_concurrent_progress(admin, processes, before, assignments, deadline):
    while time.monotonic() < deadline and all(process.poll() is None for process in processes):
        offsets = committed_offsets(GROUP_ID, TOPIC)
        advanced = {p for p, offset in offsets.items() if offset > before.get(p, -1)}
        if all(owned & advanced for owned in assignments.values()) and _group_assignments(admin) == assignments:
            if all(process.poll() is None for process in processes):
                return
        time.sleep(0.25)
    not_passed("did not observe both assigned members committing new work while active")


def run_concurrent_pair(remaining, timeout):
    admin = admin_client()
    initial_ends = end_offsets(TOPIC)
    partitions = set(initial_ends)
    processes = []
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        outputs = [stack.enter_context(tempfile.TemporaryFile(mode="w+b")) for _ in range(2)]
        try:
            processes.append(_launch_pipeline(outputs[0]))
            _wait_for_assignments(admin, processes, partitions)
            commits = committed_offsets(GROUP_ID, TOPIC)
            if all(commits.get(p, -1) >= end for p, end in initial_ends.items()):
                not_passed("first member drained the initial batch before the rebalance started")
            processes.append(_launch_pipeline(outputs[1]))
            assignments = _wait_for_assignments(admin, processes, partitions)
            before = committed_offsets(GROUP_ID, TOPIC)
            publish(remaining)
            _verify_concurrent_progress(admin, processes, before, assignments, deadline)
            for index, (proc, output) in enumerate(zip(processes, outputs), start=1):
                try:
                    proc.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    not_passed("both pipeline members must finish within the rebalance run timeout")
                if proc.returncode != 0:
                    output.seek(0)
                    detail = _last_line(output.read().decode(errors="replace"))
                    not_passed(f"concurrent instance #{index} exited {proc.returncode}: {detail}")

            after = committed_offsets(GROUP_ID, TOPIC)
            if after != end_offsets(TOPIC):
                not_passed("the concurrent pair did not commit through the end of all partitions")
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.wait()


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


def fetch_latest_snapshot(conn):
    with conn.cursor() as cur:
        try:
            cur.execute("SELECT MAX(snapshot_id) FROM ops.t10_lag_snapshots")
        except Exception as e:
            return None, f"could not query ops.t10_lag_snapshots -- did monitor.py create it? ({e})"
        snapshot_id = cur.fetchone()[0]
        if snapshot_id is None:
            return None, "ops.t10_lag_snapshots has no rows after monitor.py ran"
        cur.execute(
            "SELECT partition, high_watermark, committed_offset, lag "
            "FROM ops.t10_lag_snapshots WHERE snapshot_id = %s",
            (snapshot_id,),
        )
        rows = cur.fetchall()
    return rows, None


@guarded
def main():
    if not PIPELINE_SCRIPT.exists():
        not_passed(f"src/pipeline.py not found at {PIPELINE_SCRIPT}")
    if not MONITOR_SCRIPT.exists():
        not_passed(f"src/monitor.py not found at {MONITOR_SCRIPT}")

    gt, latest, events = prepare_corpus()
    split_at = min(CRASH_AFTER + CRASH_AFTER // 2, len(events) - 1)
    if split_at <= CRASH_AFTER:
        not_passed(f"the rebalance scenario needs more than {CRASH_AFTER + 1} events")
    publish(events[:split_at])

    conn = pg_connect()
    try:
        drop_result_tables(conn)
        with conn.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS ops.t10_lag_snapshots CASCADE")
        conn.commit()
    finally:
        conn.close()

    crash = run_pipeline({"S07_CRASH_AFTER": str(CRASH_AFTER)}, CRASH_RUN_TIMEOUT)
    marker = f"[crash-hook] hard-exiting after {CRASH_AFTER} messages"
    if crash is None:
        not_passed("the crash run timed out")
    if crash.returncode != 1 or marker not in crash.stderr.splitlines():
        not_passed(f"the injected crash hook did not fire: {_last_line(crash.stderr or crash.stdout)}")
    with pg_connect() as conn:
        seen = conn.execute("SELECT count(*) FROM ops.t10_seen").fetchone()[0]
    if seen != CRASH_AFTER:
        not_passed(f"expected {CRASH_AFTER} durable events before the crash, found {seen}")
    commits = committed_offsets(GROUP_ID, TOPIC)
    committed_count = sum(max(0, offset) for offset in commits.values())
    if not 0 < committed_count < seen:
        not_passed(f"expected a committed cursor behind the crash point, found {committed_count} committed events")

    run_concurrent_pair(events[split_at:], REBALANCE_RUN_TIMEOUT)
    r_final = run_pipeline({}, FINAL_RUN_TIMEOUT)
    if r_final is None:
        not_passed(f"final clean run did not exit within {FINAL_RUN_TIMEOUT}s")
    if r_final.returncode != 0:
        not_passed(f"final clean run exited {r_final.returncode} -- {_last_line(r_final.stderr or r_final.stdout)}")

    # --- (d) lag monitoring survives all of the above.
    r_monitor = run_monitor()
    if r_monitor is None:
        not_passed(f"monitor.py did not exit within {MONITOR_TIMEOUT}s")
    if r_monitor.returncode != 0:
        not_passed(f"monitor.py exited {r_monitor.returncode} -- {_last_line(r_monitor.stderr or r_monitor.stdout)}")

    conn = pg_connect()
    try:
        snapshot_rows, snapshot_err = fetch_latest_snapshot(conn)
        if snapshot_err:
            not_passed(snapshot_err)
        ends = end_offsets(TOPIC)
        committed = committed_offsets(GROUP_ID, TOPIC)
        expected = {
            (part, high, committed.get(part, -1), max(0, high - max(0, committed.get(part, -1))))
            for part, high in ends.items()
        }
        if len(snapshot_rows) != len(expected) or set(snapshot_rows) != expected:
            not_passed(f"lag snapshot {snapshot_rows} differs from broker offsets: {sorted(expected)}")

        failures = verify_all_tables(conn, gt, latest)
    finally:
        conn.close()

    if failures:
        over_counts = [f for f in failures if "double-counting" in f]
        note = " -- looks like a broken exactly-once path (double-counting under crash/rebalance)" if over_counts else ""
        not_passed(
            "; ".join(failures[:8]) + (f" (+{len(failures) - 8} more)" if len(failures) > 8 else "") + note
        )

    passed(
        "aggregate state matches ground truth exactly after an injected crash, a forced rebalance "
        "between two concurrent instances, and a final clean run; lag snapshot recorded with "
        f"{len(snapshot_rows)} partition row(s) checked against the broker"
    )


if __name__ == "__main__":
    main()
