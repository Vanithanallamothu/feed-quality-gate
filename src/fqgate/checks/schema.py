"""Schema and integrity check: columns, parseability, nulls, key blanks."""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

from ..config import Config
from . import CheckResult


def schema_check(chunks: Iterable[pd.DataFrame], cfg: Config) -> CheckResult:
    total_rows = 0
    null_counts: dict[str, int] = {}
    bad_amount_rows = 0
    bad_date_rows = 0
    samples: list = []
    columns_ok = True
    missing_cols: list[str] = []

    for chunk in chunks:
        if total_rows == 0:
            missing_cols = [c for c in cfg.required_columns if c not in chunk.columns]
            if missing_cols:
                columns_ok = False
                break
        total_rows += len(chunk)

        for col in cfg.key_columns:
            blank = chunk[col].isna() | (chunk[col].astype(str).str.strip() == "")
            n = int(blank.sum())
            if n:
                null_counts[col] = null_counts.get(col, 0) + n
                samples.extend(chunk.loc[blank].head(3).to_dict("records"))

        amounts = pd.to_numeric(chunk["amount"], errors="coerce")
        bad = amounts.isna()
        if bad.any():
            bad_amount_rows += int(bad.sum())
            samples.extend(chunk.loc[bad].head(3).to_dict("records"))

        dates = pd.to_datetime(chunk["txn_date"], format="%Y-%m-%d", errors="coerce")
        badd = dates.isna()
        if badd.any():
            bad_date_rows += int(badd.sum())
            samples.extend(chunk.loc[badd].head(3).to_dict("records"))

    if not columns_ok:
        return CheckResult(
            name="schema", passed=False,
            stats={"missing_columns": missing_cols},
        )
    problems = bool(null_counts) or bad_amount_rows or bad_date_rows
    return CheckResult(
        name="schema",
        passed=not problems,
        stats={
            "rows_seen": total_rows,
            "blank_key_values": null_counts,
            "unparseable_amount_rows": bad_amount_rows,
            "unparseable_date_rows": bad_date_rows,
        },
        samples=samples,
    )
