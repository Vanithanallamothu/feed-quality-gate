"""Outlier check: robust z-scores per transaction type.

Uses median and MAD (median absolute deviation) rather than mean and
standard deviation, because transaction amounts are heavy-tailed and a
single large legitimate wire would otherwise inflate the standard
deviation enough to hide real anomalies. Groups smaller than
outlier_min_group are skipped: a robust statistic on 30 rows is noise.

Memory design: only float64 amounts are accumulated per transaction
type (24 MB for 3M rows), never whole dataframes; sample evidence rows
are tracked with a bounded heap during the pass. The first
implementation concatenated all string columns and showed up in the
benchmark's linear memory growth.

Policy is configurable: warn (default) annotates the verdict, reject
quarantines. Amount outliers are often legitimate, so reject is for
feeds where size discipline is contractual.
"""

from __future__ import annotations

import heapq
from collections.abc import Iterable

import numpy as np
import pandas as pd

from ..config import Config
from . import CheckResult

_SAMPLE_HEAP_SIZE = 12


def outliers_check(chunks: Iterable[pd.DataFrame], cfg: Config) -> CheckResult:
    amounts_by_type: dict[str, list[np.ndarray]] = {}
    # Bounded heap of (abs_amount, txn_id, txn_type, amount) candidates for
    # evidence; the largest amounts are the only plausible sample rows.
    heap: list[tuple[float, str, str, float]] = []

    for chunk in chunks:
        amounts = pd.to_numeric(chunk["amount"], errors="coerce")
        types = chunk["txn_type"].astype(str)
        txn_ids = chunk.get("txn_id", pd.Series("", index=chunk.index)).astype(str)
        valid = ~amounts.isna()
        for ttype, group in amounts[valid].groupby(types[valid]):
            amounts_by_type.setdefault(str(ttype), []).append(
                group.to_numpy(dtype=np.float64)
            )
        # Track extreme candidates for evidence samples.
        a = amounts[valid]
        top = a.abs().nlargest(3)
        for idx in top.index:
            item = (float(abs(a[idx])), str(txn_ids[idx]), str(types[idx]), float(a[idx]))
            if len(heap) < _SAMPLE_HEAP_SIZE:
                heapq.heappush(heap, item)
            else:
                heapq.heappushpop(heap, item)

    outlier_rows = 0
    groups_tested = 0
    per_group: dict[str, dict] = {}
    for ttype, arrays in amounts_by_type.items():
        values = np.concatenate(arrays)
        if len(values) < cfg.outlier_min_group:
            continue
        groups_tested += 1
        med = float(np.median(values))
        mad = float(np.median(np.abs(values - med)))
        if mad == 0:
            continue  # constant-amount type (fees); z-score undefined
        z = 0.6745 * np.abs(values - med) / mad
        hits = int((z > cfg.outlier_mad_threshold).sum())
        if hits:
            outlier_rows += hits
            per_group[ttype] = {
                "outliers": hits,
                "median": round(med, 2),
                "mad": round(mad, 2),
            }

    samples = []
    for _, txn_id, ttype, amount in sorted(heap, reverse=True):
        stats = per_group.get(ttype)
        if not stats:
            continue
        z = 0.6745 * abs(amount - stats["median"]) / stats["mad"] if stats["mad"] else 0
        if z > cfg.outlier_mad_threshold:
            samples.append({"txn_id": txn_id, "txn_type": ttype,
                            "amount": amount, "robust_z": round(z, 1)})

    return CheckResult(
        name="outliers",
        passed=outlier_rows == 0,
        severity=cfg.outlier_policy,
        stats={
            "groups_tested": groups_tested,
            "outlier_rows": outlier_rows,
            "by_txn_type": per_group,
            "mad_threshold": cfg.outlier_mad_threshold,
        },
        samples=samples,
    )
