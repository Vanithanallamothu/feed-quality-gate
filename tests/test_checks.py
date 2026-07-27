from __future__ import annotations

import pandas as pd

from conftest import base_row
from fqgate.checks.control_totals import control_totals_check
from fqgate.checks.duplicates import canonical_fingerprint, duplicates_check
from fqgate.checks.outliers import outliers_check
from fqgate.checks.schema import schema_check
from fqgate.manifest import Manifest


def chunks_of(rows: list[dict], size: int = 500):
    df = pd.DataFrame(rows, dtype=str)
    return (df.iloc[i:i + size] for i in range(0, len(df), size))


def manifest_for(rows: list[dict]) -> Manifest:
    return Manifest(
        row_count=len(rows),
        control_total_amount=round(sum(float(r["amount"]) for r in rows), 2),
        business_date="2025-06-30",
        source_system="test",
    )


def test_schema_passes_clean(cfg):
    rows = [base_row(i) for i in range(100)]
    r = schema_check(chunks_of(rows), cfg)
    assert r.passed
    assert r.stats["rows_seen"] == 100


def test_schema_catches_missing_column(cfg):
    df = pd.DataFrame([{"txn_id": "T1", "amount": "1.00"}])
    r = schema_check(iter([df]), cfg)
    assert not r.passed
    assert "account_id" in r.stats["missing_columns"]


def test_schema_catches_blank_keys_and_bad_values(cfg):
    rows = [base_row(i) for i in range(50)]
    rows[3]["txn_id"] = "  "
    rows[7]["amount"] = "N/A"
    rows[9]["txn_date"] = "06/30/2025"
    r = schema_check(chunks_of(rows), cfg)
    assert not r.passed
    assert r.stats["blank_key_values"] == {"txn_id": 1}
    assert r.stats["unparseable_amount_rows"] == 1
    assert r.stats["unparseable_date_rows"] == 1
    assert r.samples


def test_control_totals_pass_and_fail(cfg):
    rows = [base_row(i, amount="10.01") for i in range(1000)]
    m = manifest_for(rows)
    assert control_totals_check(chunks_of(rows), m, cfg).passed
    m_short = Manifest(m.row_count - 5, m.control_total_amount, m.business_date,
                       m.source_system)
    r = control_totals_check(chunks_of(rows), m_short, cfg)
    assert not r.passed
    assert r.stats["rows_in_file"] == 1000


def test_control_totals_use_cent_accumulation(cfg):
    # 0.1 + 0.2 style float traps: 300k rows of 0.10 must sum to exactly 30000.00
    rows = [base_row(i, amount="0.10") for i in range(300_000)]
    m = Manifest(300_000, 30000.00, "2025-06-30", "test")
    r = control_totals_check(chunks_of(rows, size=50_000), m, cfg)
    assert r.passed
    assert r.stats["sum_in_file"] == 30000.00
    assert r.stats["amount_difference"] == 0.0


def test_fingerprint_canonicalizes_amount_formats():
    a = canonical_fingerprint(base_row(1, amount="100.5"), ["txn_id", "amount"])
    b = canonical_fingerprint(base_row(1, amount="100.50"), ["txn_id", "amount"])
    c = canonical_fingerprint(base_row(1, amount="100.51"), ["txn_id", "amount"])
    assert a == b
    assert a != c


def test_duplicates_within_file(cfg, ledger):
    rows = [base_row(i) for i in range(100)] + [base_row(5)]
    r = duplicates_check(chunks_of(rows), cfg, ledger)
    assert not r.passed
    assert r.stats["within_file_duplicates"] == 1
    assert r.samples[0]["txn_id"] == base_row(5)["txn_id"]


def test_duplicates_cross_file(cfg, ledger):
    rows_a = [base_row(i) for i in range(100)]
    r_a = duplicates_check(chunks_of(rows_a), cfg, ledger)
    assert r_a.passed
    ledger.commit_staged("hash_a")

    rows_b = [base_row(i) for i in range(90, 120)]  # 10 overlapping rows
    r = duplicates_check(chunks_of(rows_b), cfg, ledger)
    assert not r.passed
    assert r.stats["cross_file_duplicates"] == 10
    assert r.samples[0]["first_seen_in"] == "hash_a"


def test_outliers_flags_extreme_amounts(cfg):
    rows = [base_row(i, amount=f"{100 + (i % 7)}.00") for i in range(400)]
    rows.append(base_row(9999, amount="250000.00"))
    r = outliers_check(chunks_of(rows), cfg)
    assert not r.passed
    assert r.stats["outlier_rows"] == 1
    assert r.severity == "warn"


def test_outliers_skips_small_and_constant_groups(cfg):
    small = [base_row(i, txn_type="rare_type") for i in range(10)]
    constant = [base_row(i + 100, amount="25.00", txn_type="fee") for i in range(300)]
    r = outliers_check(chunks_of(small + constant), cfg)
    assert r.passed
    assert r.stats["outlier_rows"] == 0
