"""Gate configuration.

The whole point of a gate is that its rules are explicit and reviewable,
so everything tunable lives in YAML: the schema contract, control-total
tolerance, duplicate scope, and outlier policy. FQGATE_CONFIG overrides
the default path.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_CONFIG_ENV = "FQGATE_CONFIG"


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    required_columns: list[str] = field(default_factory=lambda: [
        "txn_id", "account_id", "txn_date", "amount", "currency", "txn_type",
    ])
    key_columns: list[str] = field(default_factory=lambda: ["txn_id"])
    fingerprint_columns: list[str] = field(default_factory=lambda: [
        "txn_id", "account_id", "txn_date", "amount", "currency", "txn_type",
    ])
    chunk_rows: int = 200_000
    control_total_tolerance: float = 0.01
    outlier_mad_threshold: float = 8.0
    outlier_min_group: int = 200
    outlier_policy: str = "warn"          # warn | reject
    cross_file_duplicates: str = "reject"  # reject | warn | off

    def validate(self) -> None:
        if not self.required_columns:
            raise ConfigError("required_columns must not be empty")
        missing_keys = set(self.key_columns) - set(self.required_columns)
        if missing_keys:
            raise ConfigError(f"key_columns not in required_columns: {sorted(missing_keys)}")
        missing_fp = set(self.fingerprint_columns) - set(self.required_columns)
        if missing_fp:
            raise ConfigError(
                f"fingerprint_columns not in required_columns: {sorted(missing_fp)}"
            )
        if self.chunk_rows < 1000:
            raise ConfigError("chunk_rows below 1000 is pointless overhead")
        if self.control_total_tolerance < 0:
            raise ConfigError("control_total_tolerance must be >= 0")
        if self.outlier_policy not in ("warn", "reject"):
            raise ConfigError("outlier_policy must be warn or reject")
        if self.cross_file_duplicates not in ("reject", "warn", "off"):
            raise ConfigError("cross_file_duplicates must be reject, warn, or off")


def load_config(path: str | Path | None = None) -> Config:
    if path is None:
        path = os.environ.get(DEFAULT_CONFIG_ENV)
    if path is None:
        cfg = Config()
        cfg.validate()
        return cfg
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"config file not found: {p}")
    raw = yaml.safe_load(p.read_text()) or {}
    if not isinstance(raw, dict):
        raise ConfigError("config root must be a mapping")
    unknown = set(raw) - set(Config.__dataclass_fields__)
    if unknown:
        raise ConfigError(f"unknown config keys: {sorted(unknown)}")
    cfg = Config(**raw)
    cfg.validate()
    return cfg
