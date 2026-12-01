"""Validator for 07-spark-stage-silver-lake.

Run from the task directory:

    uv run python tests/validate.py

Expects the compose stack up, the DAG copied to dags/ and run for
2025-06-01, 2025-06-10, and 2025-06-14, and the operator-comparison section
in NOTES.md written. The validator reads S3 directly from the host and
reruns one day itself to prove overwrite idempotency.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from harness import common  # noqa: E402
from harness.common import guarded, not_passed, passed  # noqa: E402

TASK_DIR = Path(__file__).resolve().parents[1]
DAG_ID = "t07_spark_lake"
DAYS = ["2025-06-01", "2025-06-10", "2025-06-14"]
RERUN_DAY = "2025-06-01"
SILVER_PREFIX = "silver/prices"

NOTES_HEADING = "## Operator comparison"
NOTES_REQUIRED_TERMS = ["SparkSubmitOperator", "DockerOperator", "KubernetesPodOperator", "local"]
NOTES_MIN_PARAGRAPHS = 3
NOTES_MIN_PARAGRAPH_CHARS = 300


def s3_filesystem():
    from pyarrow import fs

    port = common.s3_port()
    return fs.S3FileSystem(
        access_key=common.S3_ACCESS_KEY,
        secret_key=common.S3_SECRET_KEY,
        endpoint_override=f"{common.S3_HOST}:{port}",
        scheme="http",
        connect_timeout=5,
        request_timeout=30,
    ), port


def partition_files(s3, day, port):
    from pyarrow import fs as pafs

    prefix = f"{common.LAKE_BUCKET}/{SILVER_PREFIX}/dt={day}"
    try:
        infos = s3.get_file_info(pafs.FileSelector(prefix, recursive=True))
    except OSError as e:
        not_passed(f"cannot reach S3 at {common.S3_HOST}:{port} — is the compose stack up? ({e})")
    parquet = [i.path for i in infos if i.type == pafs.FileType.File and i.path.endswith(".parquet")]
    if not parquet:
        not_passed(f"no parquet files under s3://{prefix}/ — run the DAG for {day}")
    return parquet


def row_values(row, columns):
    values = []
    for column in columns:
        value = row.get(column)
        if value is not None and column == "scraped_at":
            if isinstance(value, str):
                value = datetime.fromisoformat(value)
            value = (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        if value is not None and column in {"price", "seller_rating"}:
            try:
                value = Decimal(str(value))
            except InvalidOperation:
                pass
        values.append(value)
    return tuple(values)


def check_partition(filesystem, day, port, expected_count):
    import pyarrow.dataset as pads

    files = partition_files(filesystem, day, port)
    dataset = pads.dataset(files, format="parquet", filesystem=filesystem)
    corrupt_cols = [name for name in dataset.schema.names if "corrupt" in name.lower()]
    if corrupt_cols:
        not_passed(f"silver partition {day} still carries corrupt-record columns: {corrupt_cols}")

    source = common.raw_day_file(day)
    if not source.is_file():
        not_passed(f"missing {source} — run the module generator first")
    raw = []
    with source.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                raw.append(json.loads(line, parse_float=Decimal))
            except json.JSONDecodeError:
                continue
    columns = sorted({column for row in raw for column in row})
    missing = set(columns) - set(dataset.schema.names)
    if missing:
        not_passed(f"silver partition {day} is missing source fields: {', '.join(sorted(missing))}")

    expected = Counter({row_values(row, columns): 1 for row in raw})
    if len(expected) != expected_count:
        not_passed(f"raw input for {day} does not match its ground-truth count — regenerate the data")
    rows = dataset.to_table(columns=columns).to_pylist()
    if Counter(row_values(row, columns) for row in rows) != expected:
        not_passed(f"silver partition {day} does not contain exactly the distinct parseable source records")
    return files


def neighboring_objects(client):
    prefix = f"{SILVER_PREFIX}/dt="
    target = f"{prefix}{RERUN_DAY}/"
    versions = {}
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=common.LAKE_BUCKET, Prefix=prefix):
        for obj in page.get("Contents", []):
            if not obj["Key"].startswith(target):
                versions[obj["Key"]] = (obj["ETag"], obj["Size"], obj["LastModified"])
    return versions


def rerun_dag(day):
    cmd = [
        "docker", "compose", "exec", "-T", "airflow-scheduler",
        "airflow", "dags", "test", DAG_ID, day,
    ]
    try:
        proc = subprocess.run(
            cmd, cwd=common.MODULE_ROOT, capture_output=True, text=True, timeout=900,
        )
    except FileNotFoundError:
        not_passed("docker not found on PATH — cannot rerun the DAG for the idempotency check")
    except subprocess.TimeoutExpired:
        not_passed(f"`airflow dags test {DAG_ID} {day}` timed out after 900s")
    if proc.returncode != 0:
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-5:]
        not_passed(
            f"validator rerun of `airflow dags test {DAG_ID} {day}` failed "
            f"(is the compose stack up and the DAG copied to dags/?): {' | '.join(tail)}"
        )


def check_notes():
    notes_path = TASK_DIR / "NOTES.md"
    if not notes_path.exists():
        not_passed("NOTES.md not found in the task directory")
    text = notes_path.read_text(encoding="utf-8")

    m = re.search(re.escape(NOTES_HEADING) + r"\n(.*?)(?=\n## |\Z)", text, flags=re.S)
    if not m:
        not_passed(f'NOTES.md is missing the "{NOTES_HEADING}" section')
    body = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S)

    for term in NOTES_REQUIRED_TERMS:
        if term not in body:
            not_passed(f'the "{NOTES_HEADING}" section must discuss "{term}" — not found')

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body)]
    substantive = [p for p in paragraphs if len(p) >= NOTES_MIN_PARAGRAPH_CHARS and not p.startswith("#")]
    if len(substantive) < NOTES_MIN_PARAGRAPHS:
        not_passed(
            f'the "{NOTES_HEADING}" section has {len(substantive)} substantive paragraph(s) '
            f"(>= {NOTES_MIN_PARAGRAPH_CHARS} chars each); at least {NOTES_MIN_PARAGRAPHS} are required"
        )


@guarded
def main():
    check_notes()

    gt = common.load_ground_truth()
    for day in DAYS:
        if day not in gt["per_day"]:
            not_passed(f"{day} missing from ground-truth.json — regenerate data")

    filesystem, port = s3_filesystem()
    counts = {
        day: gt["per_day"][day]["parseable_records"] - gt["per_day"][day]["duplicate_lines"]
        for day in DAYS
    }
    files = {
        day: check_partition(filesystem, day, port, counts[day])
        for day in DAYS
    }

    client = common.s3_client()
    neighbors = neighboring_objects(client)
    stale_key = f"{SILVER_PREFIX}/dt={RERUN_DAY}/part-validator-{uuid4().hex}.parquet"
    try:
        client.copy_object(
            Bucket=common.LAKE_BUCKET,
            Key=stale_key,
            CopySource=files[RERUN_DAY][0],
        )
        rerun_dag(RERUN_DAY)
        check_partition(filesystem, RERUN_DAY, port, counts[RERUN_DAY])
        if neighboring_objects(client) != neighbors:
            not_passed("rerunning the DAG changed objects in neighboring partitions")
    finally:
        client.delete_object(Bucket=common.LAKE_BUCKET, Key=stale_key)

    passed("silver contains the distinct parseable records, the rerun replaced stale data, and neighbors stayed intact")


if __name__ == "__main__":
    main()
