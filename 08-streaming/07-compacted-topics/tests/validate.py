"""Verify the latest-price materialization against the generated event corpus."""

import os
import subprocess
import sys
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))

from harness.common import (  # noqa: E402
    admin_client,
    create_topic,
    guarded,
    iter_events,
    not_passed,
    passed,
    pg_connect,
    produce_events,
    reset_topics,
)

from harness.latest_prices import latest_price_failures, latest_price_fixture  # noqa: E402

os.environ.setdefault("PGCONNECT_TIMEOUT", "5")

TOPIC = "s07.t07.latest-price"
PARTITIONS = 6
CONSUMER_SCRIPT = TASK_ROOT / "src" / "consumer.py"
CONSUMER_TIMEOUT = 300


def _drop_table(conn):
    with conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS core.t07_latest_price")
    conn.commit()


def _assert_compacted():
    from confluent_kafka.admin import ConfigResource

    admin = admin_client()
    resource = ConfigResource(ConfigResource.Type.TOPIC, TOPIC)
    fut = admin.describe_configs([resource])[resource]
    try:
        configs = fut.result(timeout=15)
    except Exception as e:
        not_passed(f"could not describe configs for {TOPIC}: {e}")

    entry = configs.get("cleanup.policy")
    if entry is None:
        not_passed(f"topic {TOPIC} has no cleanup.policy config entry")
    if "compact" not in entry.value:
        not_passed(
            f"topic {TOPIC} cleanup.policy={entry.value!r} -- expected it to contain "
            "'compact'; the validator's own topic setup is broken, or the topic "
            "pre-existed with the wrong config"
        )


def _run_consumer(timeout):
    env = os.environ.copy()
    try:
        return subprocess.run(
            ["uv", "run", "python", str(CONSUMER_SCRIPT)],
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


@guarded
def main():
    if not CONSUMER_SCRIPT.exists():
        not_passed(f"src/consumer.py not found at {CONSUMER_SCRIPT}")

    reset_topics("s07.t07.")
    create_topic(
        TOPIC,
        partitions=PARTITIONS,
        cleanup_policy="compact",
        extra_config={"segment.ms": "1800000", "segment.bytes": "67108864"},
    )
    _assert_compacted()

    events, latest = latest_price_fixture(list(iter_events()))
    produced = produce_events(TOPIC, events, key_field="product_id")
    if produced != len(events):
        not_passed(f"produced {produced} events to {TOPIC}, expected {len(events)}")

    conn = pg_connect()
    try:
        _drop_table(conn)
    finally:
        conn.close()

    # --- run the learner consumer to completion.
    result = _run_consumer(CONSUMER_TIMEOUT)
    if result is None:
        not_passed(f"consumer did not exit within {CONSUMER_TIMEOUT}s -- did it fail to reach idle-exit?")
    if result.returncode != 0:
        lines = (result.stderr or result.stdout).strip().splitlines()
        not_passed(f"consumer exited {result.returncode}: {lines[-1] if lines else 'no output'}")

    with pg_connect() as conn:
        failures = latest_price_failures(conn, "core", "t07_latest_price", latest)
    if failures:
        not_passed("; ".join(failures[:8]))
    passed(f"all {len(latest)} latest-price rows match the highest-seq events")


if __name__ == "__main__":
    main()
