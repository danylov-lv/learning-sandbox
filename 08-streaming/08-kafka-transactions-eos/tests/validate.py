"""Check transactional visibility and input offsets before and after restart."""

import json
import os
import runpy
import subprocess
import sys
import time
import uuid
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))

from harness.common import (  # noqa: E402
    committed_offsets,
    create_topic,
    end_offsets,
    guarded,
    iter_events,
    kafka_bootstrap,
    load_ground_truth,
    not_passed,
    passed,
    produce_events,
    reset_topics,
)

INPUT_TOPIC = "s07.t08.price-updates"
OUTPUT_TOPIC = "s07.t08.enriched"
GROUP_ID = "t08-processor"
PROCESSOR_SCRIPT = TASK_ROOT / "src" / "processor.py"
CRASH_AFTER = 70000
RUN_TIMEOUT = 300
CRASH_EVIDENCE = "[validator] open transaction output delivered before crash"


def _run_instrumented():
    import confluent_kafka

    producers = []

    class Producer(confluent_kafka.Producer):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.output_pending = False
            self.sent_input_offsets = False
            producers.append(self)

        def begin_transaction(self, *args, **kwargs):
            result = super().begin_transaction(*args, **kwargs)
            self.output_pending = False
            self.sent_input_offsets = False
            return result

        def produce(self, topic, *args, **kwargs):
            result = super().produce(topic, *args, **kwargs)
            if topic == OUTPUT_TOPIC:
                self.output_pending = True
            return result

        def send_offsets_to_transaction(self, offsets, group_metadata, *args, **kwargs):
            result = super().send_offsets_to_transaction(offsets, group_metadata, *args, **kwargs)
            if any(tp.topic == INPUT_TOPIC and tp.offset > 0 for tp in offsets):
                self.sent_input_offsets = True
            return result

        def commit_transaction(self, *args, **kwargs):
            if self.output_pending and not self.sent_input_offsets:
                raise RuntimeError("commit_transaction must include the current batch's input offsets")
            result = super().commit_transaction(*args, **kwargs)
            self.output_pending = False
            return result

        def abort_transaction(self, *args, **kwargs):
            result = super().abort_transaction(*args, **kwargs)
            self.output_pending = False
            return result

    class Consumer(confluent_kafka.Consumer):
        def commit(self, *args, **kwargs):
            raise RuntimeError("use send_offsets_to_transaction instead of Consumer.commit")

    real_exit = os._exit

    def observe_exit(status):
        if status == 1 and os.environ.get("S07_CRASH_AFTER"):
            pending = [producer for producer in producers if producer.output_pending]
            if len(pending) != 1 or pending[0].flush(15):
                raise RuntimeError("the crash must leave delivered output inside an open transaction")
            print(CRASH_EVIDENCE, file=sys.stderr, flush=True)
        real_exit(status)

    confluent_kafka.Producer = Producer
    confluent_kafka.Consumer = Consumer
    os._exit = observe_exit
    sys.path.insert(0, str(PROCESSOR_SCRIPT.parent))
    sys.argv = [str(PROCESSOR_SCRIPT)]
    runpy.run_path(str(PROCESSOR_SCRIPT), run_name="__main__")


def _run_processor(crash_after=None):
    env = os.environ.copy()
    env.pop("S07_CRASH_AFTER", None)
    if crash_after is not None:
        env["S07_CRASH_AFTER"] = str(crash_after)
    return subprocess.run(
        [sys.executable, __file__, "--run-processor"],
        cwd=TASK_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
    )


def _read_records(topic, isolation, until=None):
    from confluent_kafka import Consumer, KafkaError, OFFSET_BEGINNING, TopicPartition

    partitions = set(end_offsets(topic)) if until is None else {p for p, offset in until.items() if offset > 0}
    consumer = Consumer({
        "bootstrap.servers": kafka_bootstrap(),
        "group.id": f"t08-validator-{uuid.uuid4()}",
        "enable.auto.commit": False,
        "enable.partition.eof": True,
        "isolation.level": isolation,
    })
    results = {}
    try:
        if not partitions:
            return results
        consumer.assign([TopicPartition(topic, p, OFFSET_BEGINNING) for p in sorted(partitions)])
        deadline = time.monotonic() + 20
        while partitions and time.monotonic() < deadline:
            msg = consumer.poll(1)
            if msg is None:
                continue
            p = msg.partition()
            if msg.error():
                if msg.error().code() == KafkaError._PARTITION_EOF:
                    if until is not None and p in partitions and msg.offset() < until[p]:
                        not_passed(f"{topic} partition {p} ended before the expected offset")
                    partitions.discard(p)
                    continue
                not_passed(f"could not read {topic}: {msg.error()}")
            if p in partitions:
                if until is None or msg.offset() < until[p]:
                    results[p, msg.offset()] = msg.key(), json.loads(msg.value())
                if until is not None and msg.offset() + 1 >= until[p]:
                    partitions.remove(p)
                deadline = time.monotonic() + 20
    finally:
        consumer.close()
    if partitions:
        not_passed(f"timed out reading {topic} with {isolation}, partitions {sorted(partitions)}")
    return results


def _seqs(records):
    values = [event.get("seq") for _, event in records.values()]
    if not all(type(seq) is int for seq in values):
        not_passed("output records must contain integer seq values")
    if len(values) != len(set(values)):
        not_passed("duplicate seq values are visible under read_committed")
    return set(values)


@guarded
def main():
    if not PROCESSOR_SCRIPT.exists():
        not_passed("src/processor.py is missing")
    total_events = load_ground_truth()["total_events"]
    corpus = list(iter_events())
    if len(corpus) != total_events or len(corpus) <= CRASH_AFTER:
        not_passed("generate the full event corpus before running this crash scenario")

    reset_topics("s07.t08.")
    create_topic(INPUT_TOPIC, partitions=6)
    create_topic(OUTPUT_TOPIC, partitions=6)
    produce_events(INPUT_TOPIC, corpus)
    input_ends = end_offsets(INPUT_TOPIC)
    if sum(input_ends.values()) != total_events:
        not_passed("the broker did not receive the full input corpus")

    crash = _run_processor(CRASH_AFTER)
    marker = f"[crash-hook] hard-exiting after {CRASH_AFTER} messages"
    crash_lines = crash.stderr.splitlines()
    if crash.returncode != 1 or marker not in crash_lines or CRASH_EVIDENCE not in crash_lines:
        detail = (crash.stderr or crash.stdout).strip().splitlines()
        not_passed(f"the injected crash did not leave an open transaction: {detail[-1] if detail else 'no output'}")

    input_cursor = committed_offsets(GROUP_ID, INPUT_TOPIC)
    read_input = _read_records(INPUT_TOPIC, "read_uncommitted", until=input_cursor)
    raw_output = _read_records(OUTPUT_TOPIC, "read_uncommitted")
    visible_output = _read_records(OUTPUT_TOPIC, "read_committed")
    uncommitted_output = raw_output.keys() - visible_output.keys()
    if _seqs(raw_output) - {event["seq"] for event in corpus} or len(raw_output) != CRASH_AFTER:
        not_passed(f"expected {CRASH_AFTER} produced output records at the crash, got {len(raw_output)}")
    if not visible_output or not uncommitted_output:
        not_passed("the crash must leave both committed output and an invisible in-flight batch")
    if _seqs(visible_output) != _seqs(read_input):
        not_passed("committed input offsets and committed output cover different events at the crash")

    resumed = _run_processor()
    if resumed.returncode != 0:
        detail = (resumed.stderr or resumed.stdout).strip().splitlines()
        not_passed(f"the resumed processor exited {resumed.returncode}: {detail[-1] if detail else 'no output'}")
    records = _read_records(OUTPUT_TOPIC, "read_committed")
    if uncommitted_output & records.keys():
        not_passed("output from the interrupted transaction became visible after restart")
    if committed_offsets(GROUP_ID, INPUT_TOPIC) != input_ends:
        not_passed("the resumed processor did not commit all of the input offsets")

    expected = {event["seq"]: event for event in corpus}
    actual_seqs = _seqs(records)
    if actual_seqs != expected.keys():
        missing = sorted(expected.keys() - actual_seqs)[:5]
        extra = sorted(actual_seqs - expected.keys())[:5]
        not_passed(f"final output seq set differs: missing {missing}, unexpected {extra}")

    fields = {"seq", "product_id", "category", "price"}
    for key, event in records.values():
        source = expected[event["seq"]]
        if key != str(source["product_id"]).encode() or any(event.get(field) != source[field] for field in fields):
            not_passed(f"enriched record for seq {event['seq']} has a wrong key or input field")
        if not event.keys() - fields:
            not_passed(f"enriched record for seq {event['seq']} has no derived field")

    passed(f"{len(records)} committed output records with complete input offsets; interrupted output remained invisible")


if __name__ == "__main__":
    if sys.argv[1:] == ["--run-processor"]:
        _run_instrumented()
    else:
        main()
