from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import base_row, write_feed
from fqgate.config import Config, ConfigError, load_config
from fqgate.manifest import Manifest, ManifestError


def test_default_config_valid():
    cfg = load_config(None)
    assert cfg.outlier_policy == "warn"


def test_yaml_config_overrides(tmp_path):
    p = tmp_path / "cfg.yml"
    p.write_text("control_total_tolerance: 0.05\noutlier_policy: reject\n")
    cfg = load_config(p)
    assert cfg.control_total_tolerance == 0.05
    assert cfg.outlier_policy == "reject"


def test_unknown_config_key_rejected(tmp_path):
    p = tmp_path / "cfg.yml"
    p.write_text("control_tolerance: 0.05\n")
    with pytest.raises(ConfigError, match="unknown config keys"):
        load_config(p)


def test_missing_config_file_rejected(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yml")


def test_key_columns_must_be_required():
    cfg = Config(key_columns=["not_a_column"])
    with pytest.raises(ConfigError, match="key_columns"):
        cfg.validate()


def test_bad_policy_rejected():
    cfg = Config(outlier_policy="ignore")
    with pytest.raises(ConfigError, match="outlier_policy"):
        cfg.validate()


def test_manifest_roundtrip(tmp_path):
    feed = write_feed(tmp_path / "f.csv", [base_row(1)])
    m = Manifest.for_feed(feed)
    assert m.row_count == 1
    assert m.source_system == "test"


def test_manifest_missing_field(tmp_path):
    feed = tmp_path / "f.csv"
    feed.write_text("x\n")
    Path(str(feed) + ".manifest.json").write_text(json.dumps({"row_count": 1}))
    with pytest.raises(ManifestError, match="missing fields"):
        Manifest.for_feed(feed)


def test_manifest_invalid_json(tmp_path):
    feed = tmp_path / "f.csv"
    feed.write_text("x\n")
    Path(str(feed) + ".manifest.json").write_text("{not json")
    with pytest.raises(ManifestError, match="not valid JSON"):
        Manifest.for_feed(feed)


def test_manifest_bad_types(tmp_path):
    feed = tmp_path / "f.csv"
    feed.write_text("x\n")
    Path(str(feed) + ".manifest.json").write_text(json.dumps({
        "row_count": "many", "control_total_amount": 1.0,
        "business_date": "2025-06-30", "source_system": "t",
    }))
    with pytest.raises(ManifestError, match="bad field types"):
        Manifest.for_feed(feed)
