from __future__ import annotations

import json

from conftest import base_row, write_feed
from fqgate.cli import main
from fqgate.gate import process_feed, process_inbox


def test_clean_feed_accepted(tmp_path, cfg, ledger):
    feed = write_feed(tmp_path / "in.csv", [base_row(i) for i in range(200)])
    doc = process_feed(feed, tmp_path / "ok", tmp_path / "bad", cfg, ledger)
    assert doc["verdict"] == "accepted"
    assert (tmp_path / "ok" / "in.csv").exists()
    assert (tmp_path / "ok" / "in.csv.verdict.json").exists()
    assert not feed.exists()


def test_truncated_feed_rejected_with_reasons(tmp_path, cfg, ledger):
    rows = [base_row(i) for i in range(200)]
    manifest = {
        "row_count": 210,  # sender claims more rows than delivered
        "control_total_amount": round(sum(float(r["amount"]) for r in rows) + 1000, 2),
        "business_date": "2025-06-30", "source_system": "test",
    }
    feed = write_feed(tmp_path / "in.csv", rows, manifest)
    doc = process_feed(feed, tmp_path / "ok", tmp_path / "bad", cfg, ledger)
    assert doc["verdict"] == "rejected"
    assert "control_totals" in doc["failed_checks"]
    verdict = json.loads((tmp_path / "bad" / "in.csv.verdict.json").read_text())
    ct = next(c for c in verdict["checks"] if c["check"] == "control_totals")
    assert ct["stats"]["rows_in_manifest"] == 210


def test_missing_manifest_quarantined(tmp_path, cfg, ledger):
    feed = tmp_path / "in.csv"
    feed.write_text("txn_id,account_id,txn_date,amount,currency,txn_type\n"
                    "T1,A1,2025-06-30,1.00,USD,fee\n")
    doc = process_feed(feed, tmp_path / "ok", tmp_path / "bad", cfg, ledger)
    assert doc["verdict"] == "rejected"
    assert "manifest" in doc["detail"]
    assert (tmp_path / "bad" / "in.csv").exists()


def test_identical_redelivery_flagged(tmp_path, cfg, ledger):
    rows = [base_row(i) for i in range(50)]
    feed1 = write_feed(tmp_path / "a.csv", rows)
    process_feed(feed1, tmp_path / "ok", tmp_path / "bad", cfg, ledger)
    feed2 = write_feed(tmp_path / "a_renamed.csv", rows)
    doc = process_feed(feed2, tmp_path / "ok", tmp_path / "bad", cfg, ledger)
    assert doc["verdict"] == "duplicate_delivery"
    assert (tmp_path / "bad" / "a_renamed.csv").exists()


def test_one_bad_feed_does_not_stop_inbox(tmp_path, cfg, ledger):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    write_feed(inbox / "good.csv", [base_row(i) for i in range(50)])
    (inbox / "broken.csv").write_text("\x00\x01 not a csv at all")
    write_feed(inbox / "also_good.csv",
               [base_row(i, txn_type="refund") for i in range(1000, 1050)])
    summary = process_inbox(inbox, tmp_path / "ok", tmp_path / "bad", cfg, ledger)
    assert summary["processed"] == 3
    assert summary["accepted"] == 2
    assert summary["rejected"] == 1


def test_cli_local_end_to_end(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    write_feed(inbox / "f.csv", [base_row(i) for i in range(100)])
    rc = main(["process", "--inbox", str(inbox),
               "--accepted", str(tmp_path / "ok"),
               "--quarantine", str(tmp_path / "bad"),
               "--ledger", str(tmp_path / "l.db"),
               "--summary-json", str(tmp_path / "s.json")])
    assert rc == 0
    summary = json.loads((tmp_path / "s.json").read_text())
    assert summary == {"processed": 1, "accepted": 1, "rejected": 0,
                       "duplicate_delivery": 0,
                       "verdicts": [{"feed": "f.csv", "verdict": "accepted"}]}


def test_cli_mode_validation(tmp_path):
    assert main(["process", "--ledger", str(tmp_path / "l.db")]) == 2
    assert main(["process", "--inbox", "x", "--s3-bucket", "y",
                 "--ledger", str(tmp_path / "l.db")]) == 2
    assert main(["process", "--inbox", str(tmp_path / "nope"),
                 "--accepted", "a", "--quarantine", "q",
                 "--ledger", str(tmp_path / "l.db")]) == 1
