"""Outlier check: robust z-scores per transaction type.

Uses median and MAD (median absolute deviation) rather than mean and
standard deviation, because transaction amounts are heavy-tailed and a
single large legitimate wire would otherwise inflate the standard
deviation enough to hide real anomalies. Groups smaller than
outlier_min_group are skipped: a robust statistic on 30 rows is noise.

Policy is configurable: warn (default) annotates the verdict, reject
quarantines. Amount outliers are often legitimate, so reject is for
feeds where size discipline is contractual.
"""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

from ..config import Config
from . import CheckResult


def outliers_check(chunks: Iterable[pd.DataFrame], cfg: Config) -> CheckResult:
    frames = []
    for chunk in chunks:
        amounts = pd.to_numeric(chunk["amount"], errors="coerce")
        frames.append(pd.DataFrame({
            "txn_type": chunk["txn_type"].astype(str),
            "amount": amounts,
            "txn_id": chunk.get("txn_id", pd.Series(index=chunk.index, dtype=str)),
        }).dropna(subset=["amount"]))
    if not frames:
        return CheckResult(name="outliers", passed=True, severity=cfg.outlier_policy,
                           stats={"groups_tested": 0, "outlier_rows": 0})
    df = pd.concat(frames, ignore_index=True)

    outlier_rows = 0
    groups_tested = 0
    samples: list = []
    per_group: dict[str, int] = {}
    for txn_type, g in df.groupby("txn_type"):
        if len(g) < cfg.outlier_min_group:
            continue
        groups_tested += 1
        med = g["amount"].median()
        mad = (g["amount"] - med).abs().median()
        if mad == 0:
            continue  # constant-amount type (fees); z-score undefined
        z = 0.6745 * (g["amount"] - med).abs() / mad
        hits = g[z > cfg.outlier_mad_threshold]
        if not hits.empty:
            outlier_rows += len(hits)
            per_group[str(txn_type)] = len(hits)
            samples.extend(
                hits.assign(robust_z=z[hits.index].round(1))
                .nlargest(3, "robust_z").to_dict("records")
            )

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
