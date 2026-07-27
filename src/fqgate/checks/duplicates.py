"""Duplicate detection: within the file and against previously accepted feeds.

Every row gets a SHA-256 fingerprint over canonicalized business fields.
Canonicalization matters: "100.5" and "100.50" are the same amount and
must hash identically, so amounts are normalized to cents and strings
are stripped before hashing.

Within-file duplicates catch extraction bugs (the same transaction
emitted twice). Cross-file duplicates catch the operationally nastier
case: yesterday's file redelivered with today's name, or overlapping
incremental extracts.

Memory design: fingerprints are staged into a SQLite table chunk by
chunk and the set arithmetic happens in SQL. The first implementation
held every fingerprint in Python sets and lists; the benchmark showed
peak RSS growing linearly to 1.8 GB at 3M rows, which defeats chunked
reading entirely. With staging, peak memory is bounded by chunk size.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

import pandas as pd

from ..config import Config
from ..ledger import Ledger
from . import CheckResult


def canonical_fingerprint(row: dict, columns: list[str]) -> str:
    parts = []
    for col in columns:
        v = row.get(col, "")
        if col == "amount":
            try:
                v = str(int(round(float(v) * 100)))
            except (TypeError, ValueError):
                v = str(v)
        else:
            v = str(v).strip()
        parts.append(v)
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def fingerprint_frame(chunk: pd.DataFrame, columns: list[str]) -> pd.Series:
    return pd.Series(
        [canonical_fingerprint(r, columns) for r in chunk[columns].to_dict("records")],
        index=chunk.index,
    )


def duplicates_check(chunks: Iterable[pd.DataFrame], cfg: Config,
                     ledger: Ledger) -> CheckResult:
    """Stage fingerprints into the ledger and report duplicate counts.

    Leaves the staging table in place: the gate commits it to the
    accepted-rows ledger on accept, or discards it on reject.
    """
    ledger.begin_staging()
    rows = 0
    for chunk in chunks:
        fps = fingerprint_frame(chunk, cfg.fingerprint_columns)
        txn_ids = chunk.get("txn_id", pd.Series("", index=chunk.index)).astype(str)
        ledger.stage_fingerprints(list(zip(fps.tolist(), txn_ids.tolist(), strict=True)))
        rows += len(chunk)

    within, samples = ledger.staged_within_duplicates()
    cross = 0
    if cfg.cross_file_duplicates != "off":
        cross, cross_samples = ledger.staged_cross_duplicates()
        samples = (samples + cross_samples)[:10]

    severity = "warn" if (within == 0 and cfg.cross_file_duplicates == "warn") else "reject"
    passed = within == 0 and (cross == 0 or cfg.cross_file_duplicates == "off")
    return CheckResult(
        name="duplicates",
        passed=passed,
        severity=severity,
        stats={
            "rows": rows,
            "within_file_duplicates": within,
            "cross_file_duplicates": cross,
        },
        samples=samples,
    )
