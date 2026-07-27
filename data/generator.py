"""Synthetic transaction feed generator with optional seeded defects.

Writes a feed CSV plus its manifest sidecar. Defects are opt-in flags so
tests and benchmarks can produce exactly the failure they want:

    --defect none            clean feed, manifest matches
    --defect truncated       drop the last 1% of rows AFTER computing the manifest
    --defect dup-rows        duplicate 50 rows within the file
    --defect bad-amounts     corrupt 20 amounts into text
    --defect outliers        inject 10 amounts 100x the typical size
    --defect blank-keys      blank out 15 txn_ids

Usage:
    python data/generator.py --rows 100000 --out /tmp/inbox/feed_a.csv --seed 7
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from datetime import date, timedelta

TXN_TYPES = ["card_purchase", "ach_credit", "ach_debit", "wire_out", "fee", "refund"]
TYPE_SCALE = {"card_purchase": 60, "ach_credit": 900, "ach_debit": 700,
              "wire_out": 9000, "fee": 25, "refund": 80}
CURRENCIES = ["USD", "USD", "USD", "EUR", "GBP"]


def gen_rows(n: int, rng: random.Random, business_date: str, seq_start: int = 0):
    d0 = date.fromisoformat(business_date)
    for i in range(n):
        ttype = rng.choice(TXN_TYPES)
        scale = TYPE_SCALE[ttype]
        amount = round(rng.lognormvariate(0, 0.9) * scale, 2)
        if ttype in ("ach_debit", "wire_out", "fee", "card_purchase"):
            amount = -amount
        yield {
            "txn_id": f"T{seq_start + i:010d}",
            "account_id": f"A{rng.randint(1, 5000):06d}",
            "txn_date": (d0 - timedelta(days=rng.randint(0, 2))).isoformat(),
            "amount": f"{amount:.2f}",
            "currency": rng.choice(CURRENCIES),
            "txn_type": ttype,
            "description": f"{ttype} ref {rng.randint(100000, 999999)}",
        }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=100_000)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--business-date", default="2025-06-30")
    ap.add_argument("--seq-start", type=int, default=0,
                    help="txn_id sequence start, vary between files to avoid overlap")
    ap.add_argument("--defect", default="none",
                    choices=["none", "truncated", "dup-rows", "bad-amounts",
                             "outliers", "blank-keys"])
    args = ap.parse_args()

    rng = random.Random(args.seed)
    rows = list(gen_rows(args.rows, rng, args.business_date, args.seq_start))

    if args.defect == "dup-rows":
        dupes = rng.sample(rows, 50)
        rows.extend(dupes)
        rng.shuffle(rows)
    elif args.defect == "outliers":
        for r in rng.sample(rows, 10):
            r["amount"] = f"{float(r['amount']) * 100:.2f}"

    # Manifest reflects what the sender INTENDED to send.
    total_cents = sum(int(round(float(r["amount"]) * 100)) for r in rows)
    manifest = {
        "row_count": len(rows),
        "control_total_amount": total_cents / 100.0,
        "business_date": args.business_date,
        "source_system": "synthetic-corebanking",
    }

    if args.defect == "truncated":
        rows = rows[: int(len(rows) * 0.99)]
    elif args.defect == "bad-amounts":
        for r in rng.sample(rows, 20):
            r["amount"] = "N/A"
    elif args.defect == "blank-keys":
        for r in rng.sample(rows, 15):
            r["txn_id"] = ""

    fields = ["txn_id", "account_id", "txn_date", "amount", "currency",
              "txn_type", "description"]
    with open(args.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    with open(args.out + ".manifest.json", "w") as fh:
        json.dump(manifest, fh, indent=2)
    print(f"wrote {args.out} ({len(rows)} rows, defect={args.defect}) and manifest")


if __name__ == "__main__":
    main()
