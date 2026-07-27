"""Check modules.

Each check consumes the feed in chunks and returns a CheckResult. Checks
never move files and never decide the verdict; they report facts, and
verdict.py applies policy. That separation is what keeps the gate
reviewable: policy lives in one place, measurement in another.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CheckResult:
    name: str
    passed: bool
    severity: str = "reject"          # reject | warn
    stats: dict = field(default_factory=dict)
    samples: list = field(default_factory=list)   # small, bounded evidence rows

    def as_dict(self) -> dict:
        return {
            "check": self.name,
            "passed": self.passed,
            "severity": self.severity,
            "stats": self.stats,
            "samples": self.samples[:10],
        }
