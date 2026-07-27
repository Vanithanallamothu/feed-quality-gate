"""Control-total check: row count and amount sum versus the manifest.

Sums are accumulated in integer cents, not floats. Accumulating millions
of float amounts drifts, and a control check that drifts is worse than
none: it either false-alarms on good files or needs a tolerance so wide
it stops catching real truncation.
"""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

from ..config import Config
from ..manifest import Manifest
from . import CheckResult


def control_totals_check(chunks: Iterable[pd.DataFrame], manifest: Manifest,
                         cfg: Config) -> CheckResult:
    rows = 0
    total_cents = 0
    for chunk in chunks:
        amounts = pd.to_numeric(chunk["amount"], errors="coerce").dropna()
        rows += len(chunk)
        total_cents += int((amounts * 100).round().astype("int64").sum())

    total = total_cents / 100.0
    count_ok = rows == manifest.row_count
    amount_diff = abs(total - manifest.control_total_amount)
    amount_ok = amount_diff <= cfg.control_total_tolerance
    return CheckResult(
        name="control_totals",
        passed=count_ok and amount_ok,
        stats={
            "rows_in_file": rows,
            "rows_in_manifest": manifest.row_count,
            "sum_in_file": round(total, 2),
            "sum_in_manifest": manifest.control_total_amount,
            "amount_difference": round(amount_diff, 2),
            "tolerance": cfg.control_total_tolerance,
        },
    )
