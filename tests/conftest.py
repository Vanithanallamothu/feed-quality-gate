from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from fqgate.config import Config
from fqgate.ledger import Ledger

FIELDS = ["txn_id", "account_id", "txn_date", "amount", "currency",
          "txn_type", "description"]


def base_row(i: int, amount: str = "100.00", **overrides) -> dict:
    row = {
        "txn_id": f"T{i:010d}",
        "account_id": "A000001",
        "txn_date": "2025-06-30",
        "amount": amount,
        "currency": "USD",
        "txn_type": "ach_credit",
        "description": "test",
    }
    row.update(overrides)
    return row


def write_feed(path: Path, rows: list[dict], manifest: dict | None = None) -> Path:
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    if manifest is None:
        total = round(sum(float(r["amount"]) for r in rows), 2)
        manifest = {
            "row_count": len(rows),
            "control_total_amount": total,
            "business_date": "2025-06-30",
            "source_system": "test",
        }
    Path(str(path) + ".manifest.json").write_text(json.dumps(manifest))
    return path


@pytest.fixture
def cfg() -> Config:
    c = Config(chunk_rows=1000, outlier_min_group=50)
    c.validate()
    return c


@pytest.fixture
def ledger(tmp_path) -> Ledger:
    led = Ledger(tmp_path / "ledger.db")
    yield led
    led.close()
