"""Validate published records, independent consumer groups, and a reused cursor."""

import json
import re
import subprocess
import sys
import uuid
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))

from harness.common import (  # noqa: E402
    committed_offsets,
    end_offsets,
    guarded,
    iter_events,
    kafka_bootstrap,
    not_passed,
    passed,
    topic_exists,
)

TOPIC = "s07.t01.price-updates"
READER = TASK_ROOT / "src" / "read_history.py"

NOTES_MIN_CHARS = 600
NOTES_REQUIRED_TERMS = [
    "offset",
    "ack",
    "consumer group",
    "competing consum",
    "replay",
]


def check_notes():
    notes_path = TASK_ROOT / "NOTES.md"
    if not notes_path.exists():
        not_passed("NOTES.md not found in the task directory")
    text = notes_path.read_text(encoding="utf-8")

    m = re.search(r"## Log vs queue: written comparison\n(.*?)(?=\n## |\Z)", text, flags=re.S)
    if not m:
        not_passed('NOTES.md is missing the "## Log vs queue: written comparison" section')
    body = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S)
    stripped = body.strip()

    if len(stripped) < NOTES_MIN_CHARS:
        not_passed(
            f'the "## Log vs queue: written comparison" section has {len(stripped)} chars, '
            f"need at least {NOTES_MIN_CHARS} of actual written comparison (template text "
            "removed doesn't count)"
        )

    lowered = stripped.lower()
    for term in NOTES_REQUIRED_TERMS:
        if term not in lowered:
            not_passed(
                f'the "## Log vs queue: written comparison" section must discuss '
                f'"{term}" — not found'
            )


def verify_records(expected, offsets):
    from confluent_kafka import Consumer, OFFSET_BEGINNING, TopicPartition

    consumer = Consumer({
        "bootstrap.servers": kafka_bootstrap(),
        "group.id": f"t01-verify-records-{uuid.uuid4()}",
        "enable.auto.commit": False,
    })
    try:
        consumer.assign([TopicPartition(TOPIC, p, OFFSET_BEGINNING) for p in offsets])
        seen = set()
        product_partition = {}
        last_seq = {}
        while len(seen) < len(expected):
            msg = consumer.poll(10)
            if msg is None or msg.error():
                not_passed(f"could not read all published records ({len(seen)} of {len(expected)})")
            event = json.loads(msg.value())
            seq = event.get("seq")
            if seq in seen or expected.get(seq) != event:
                not_passed(f"unexpected or repeated event at partition {msg.partition()}, offset {msg.offset()}")
            product = event["product_id"]
            partition = msg.partition()
            if msg.key() != str(product).encode():
                not_passed(f"seq {seq} is not keyed by its product_id")
            if product_partition.setdefault(product, partition) != partition:
                not_passed(f"product {product} appeared on more than one partition")
            if seq <= last_seq.get(partition, -1):
                not_passed(f"partition {partition} does not preserve corpus order")
            last_seq[partition] = seq
            seen.add(seq)
    finally:
        consumer.close()


def read_with_group(group, expected_count, offsets):
    result = subprocess.run(
        [sys.executable, str(READER), group],
        cwd=TASK_ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode != 0:
        lines = (result.stderr or result.stdout).strip().splitlines()
        not_passed(f"read_history.py exited {result.returncode}: {lines[-1] if lines else 'no output'}")

    # The brief specifies the count, without prescribing the surrounding text.
    counts = re.findall(r"(?<![\w.,])\d[\d,]*(?![\w,])", result.stdout)
    if not any(token.replace(",", "") == str(expected_count) for token in counts):
        not_passed(f"reader group {group} did not print the expected count {expected_count}")
    if committed_offsets(group, TOPIC) != offsets:
        not_passed(f"reader group {group} did not commit its cursor to the end of all six partitions")


@guarded
def main():
    check_notes()
    if not topic_exists(TOPIC):
        not_passed(f"topic {TOPIC} does not exist; run your producer first")
    expected = {event["seq"]: event for event in iter_events()}
    offsets = end_offsets(TOPIC)
    if set(offsets) != set(range(6)):
        not_passed(f"expected six topic partitions, got {sorted(offsets)}")
    if sum(offsets.values()) != len(expected):
        not_passed(f"topic has {sum(offsets.values())} offsets, expected {len(expected)} published records")
    verify_records(expected, offsets)

    group_a = f"t01-verify-{uuid.uuid4().hex}"
    group_b = f"t01-verify-{uuid.uuid4().hex}"
    read_with_group(group_a, len(expected), offsets)
    read_with_group(group_b, len(expected), offsets)
    read_with_group(group_a, 0, offsets)
    passed(f"{len(expected)} correctly keyed records on six partitions; both groups read the full log, and the reused group resumed at the end")


if __name__ == "__main__":
    main()
