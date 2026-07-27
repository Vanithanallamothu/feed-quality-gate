"""S3 mode tested against moto's S3 mock.

The docker-compose MinIO gives a real endpoint for local runs; CI and
this suite use moto so the S3 code path is exercised without a daemon.
"""

from __future__ import annotations

import boto3
import pytest
from moto import mock_aws

from conftest import base_row, write_feed
from fqgate.config import Config
from fqgate.ledger import Ledger
from fqgate.s3_source import process_s3_inbox


@pytest.fixture
def cfg() -> Config:
    c = Config(chunk_rows=1000, outlier_min_group=50)
    c.validate()
    return c


@pytest.fixture(autouse=True)
def aws_creds(monkeypatch):
    for var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SECURITY_TOKEN",
                "AWS_SESSION_TOKEN"):
        monkeypatch.setenv(var, "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")


@mock_aws
def test_s3_inbox_end_to_end(tmp_path, cfg):
    s3 = boto3.client("s3")
    s3.create_bucket(Bucket="feeds")

    good = write_feed(tmp_path / "good.csv", [base_row(i) for i in range(100)])
    bad_rows = [base_row(i) for i in range(50)]
    bad = write_feed(tmp_path / "bad.csv", bad_rows, manifest={
        "row_count": 60, "control_total_amount": 999999.99,
        "business_date": "2025-06-30", "source_system": "test",
    })
    for f in (good, bad):
        s3.upload_file(str(f), "feeds", f"inbox/{f.name}")
        s3.upload_file(str(f) + ".manifest.json", "feeds",
                       f"inbox/{f.name}.manifest.json")

    ledger = Ledger(tmp_path / "ledger.db")
    summary = process_s3_inbox("feeds", cfg, ledger)
    ledger.close()

    assert summary["processed"] == 2
    assert summary["accepted"] == 1
    assert summary["rejected"] == 1

    keys = {o["Key"] for o in s3.list_objects_v2(Bucket="feeds")["Contents"]}
    assert "accepted/good.csv" in keys
    assert "accepted/good.csv.verdict.json" in keys
    assert "quarantine/bad.csv" in keys
    assert "quarantine/bad.csv.verdict.json" in keys
    # Inbox must be empty: objects removed only after outputs landed.
    assert not any(k.startswith("inbox/") for k in keys)


@mock_aws
def test_s3_feed_without_manifest_is_quarantined(tmp_path, cfg):
    s3 = boto3.client("s3")
    s3.create_bucket(Bucket="feeds")
    orphan = tmp_path / "orphan.csv"
    orphan.write_text("txn_id,account_id,txn_date,amount,currency,txn_type\n"
                      "T1,A1,2025-06-30,1.00,USD,fee\n")
    s3.upload_file(str(orphan), "feeds", "inbox/orphan.csv")

    ledger = Ledger(tmp_path / "ledger.db")
    summary = process_s3_inbox("feeds", cfg, ledger)
    ledger.close()

    assert summary["rejected"] == 1
    keys = {o["Key"] for o in s3.list_objects_v2(Bucket="feeds")["Contents"]}
    assert "quarantine/orphan.csv" in keys
    assert "quarantine/orphan.csv.verdict.json" in keys
