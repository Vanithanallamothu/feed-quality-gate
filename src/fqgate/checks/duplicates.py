"""Duplicate detection: within the file and against previously accepted feeds.

Every row gets a SHA-256 fingerprint over canonicalized business fields.
Canonicalization matters: "100.5" and "100.50" are the same amount and
must hash identically, so amounts are normalized to cents and strings
are stripped before hashing.

Within-file duplicates catch extraction bugs (the same transaction
emitted twice). Cross-file duplicates catch the operationally nastier
case: yesterday's file redelivered with today's name, or overlapping
incremental extracts. Cross-file checking uses the ledger of accepted
row fingerprints.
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
                     ledger: Ledger) -> tuple[CheckResult, list[str]]:
    """Returns (result, all_fingerprints_in_file_order)."""
    seen: set[str] = set()
    within = 0
    cross = 0
    all_fps: list[str] = []
    samples: list = []

    for chunk in chunks:
        fps = fingerprint_frame(chunk, cfg.fingerprint_columns)
        for idx, fp in fps.items():
            all_fps.append(fp)
            if fp in seen:
                within += 1
                if len(samples) < 10:
                    samples.append(chunk.loc[idx].to_dict())
            seen.add(fp)
        if cfg.cross_file_duplicates != "off":
            hits = ledger.known_fingerprints(list(set(fps)))
            if hits:
                cross += int(fps.isin(hits).sum())
                if len(samples) < 10:
                    samples.extend(chunk[fps.isin(hits)].head(3).to_dict("records"))

    severity = "warn" if (within == 0 and cfg.cross_file_duplicates == "warn") else "reject"
    passed = within == 0 and (cross == 0 or cfg.cross_file_duplicates == "off")
    return (
        CheckResult(
            name="duplicates",
            passed=passed,
            severity=severity,
            stats={
                "rows": len(all_fps),
                "within_file_duplicates": within,
                "cross_file_duplicates": cross,
            },
            samples=samples,
        ),
        all_fps,
    )
