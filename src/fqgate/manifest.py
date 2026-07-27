"""Manifest sidecar handling.

Every feed file must arrive with a sidecar manifest named
<feed>.manifest.json declaring what the sender believes they sent:

    {
      "row_count": 125000,
      "control_total_amount": 91827364.55,
      "business_date": "2025-06-30",
      "source_system": "corebanking-eu"
    }

The gate verifies the file against the manifest, never the other way
around. A feed without a manifest is quarantined: if the sender cannot
say what they sent, the receiver cannot verify it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

REQUIRED_FIELDS = ("row_count", "control_total_amount", "business_date", "source_system")


class ManifestError(ValueError):
    pass


@dataclass
class Manifest:
    row_count: int
    control_total_amount: float
    business_date: str
    source_system: str

    @classmethod
    def for_feed(cls, feed_path: Path) -> "Manifest":
        mpath = feed_path.with_suffix(feed_path.suffix + ".manifest.json")
        if not mpath.exists():
            raise ManifestError(f"missing manifest sidecar {mpath.name}")
        try:
            raw = json.loads(mpath.read_text())
        except json.JSONDecodeError as exc:
            raise ManifestError(f"manifest {mpath.name} is not valid JSON: {exc}") from exc
        missing = [f for f in REQUIRED_FIELDS if f not in raw]
        if missing:
            raise ManifestError(f"manifest {mpath.name} missing fields: {missing}")
        try:
            return cls(
                row_count=int(raw["row_count"]),
                control_total_amount=float(raw["control_total_amount"]),
                business_date=str(raw["business_date"]),
                source_system=str(raw["source_system"]),
            )
        except (TypeError, ValueError) as exc:
            raise ManifestError(f"manifest {mpath.name} has bad field types: {exc}") from exc
