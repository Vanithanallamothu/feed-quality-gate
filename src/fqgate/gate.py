"""Gate orchestration: run checks, decide verdict, move files, write reports.

Fail-closed policy (ADR-001): a feed is accepted only when every
reject-severity check passes. Any structural failure (unreadable file,
missing manifest) is a quarantine, never a crash of the gate itself:
one bad feed must not stop the other feeds in the inbox.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pandas as pd

from .checks import CheckResult
from .checks.control_totals import control_totals_check
from .checks.duplicates import duplicates_check
from .checks.outliers import outliers_check
from .checks.schema import schema_check
from .config import Config
from .ledger import Ledger
from .logging_setup import ctx, get_logger
from .manifest import Manifest, ManifestError

logger = get_logger("fqgate")


def read_chunks(path: Path, cfg: Config):
    return pd.read_csv(path, dtype=str, chunksize=cfg.chunk_rows)


def process_feed(feed: Path, accepted_dir: Path, quarantine_dir: Path,
                 cfg: Config, ledger: Ledger) -> dict:
    """Process one feed file. Returns the verdict document."""
    t0 = time.perf_counter()
    verdict_doc: dict = {"feed": feed.name, "checks": [], "warnings": []}

    file_hash = Ledger.hash_file(feed)
    verdict_doc["file_sha256"] = file_hash
    prior = ledger.seen_file(file_hash)
    if prior is not None:
        verdict_doc["verdict"] = "duplicate_delivery"
        verdict_doc["detail"] = f"identical file already processed with verdict {prior}"
        _move_with_manifest(feed, quarantine_dir)
        _write_verdict(quarantine_dir, feed.name, verdict_doc)
        logger.warning("duplicate delivery quarantined",
                       extra=ctx(feed=feed.name, prior_verdict=prior))
        return verdict_doc

    try:
        manifest = Manifest.for_feed(feed)
    except ManifestError as exc:
        return _quarantine(feed, quarantine_dir, verdict_doc, ledger, file_hash,
                           reason=str(exc))

    try:
        results: list[CheckResult] = []
        results.append(schema_check(read_chunks(feed, cfg), cfg))
        if not results[0].passed:
            # Schema failure means later checks would report nonsense.
            return _quarantine(feed, quarantine_dir, verdict_doc, ledger, file_hash,
                               reason="schema check failed", results=results)
        results.append(control_totals_check(read_chunks(feed, cfg), manifest, cfg))
        results.append(duplicates_check(read_chunks(feed, cfg), cfg, ledger))
        results.append(outliers_check(read_chunks(feed, cfg), cfg))
    except (OSError, pd.errors.ParserError, UnicodeDecodeError) as exc:
        ledger.discard_staged()
        return _quarantine(feed, quarantine_dir, verdict_doc, ledger, file_hash,
                           reason=f"unreadable feed: {exc}")

    verdict_doc["checks"] = [r.as_dict() for r in results]
    rejecting = [r for r in results if not r.passed and r.severity == "reject"]
    warning = [r for r in results if not r.passed and r.severity == "warn"]
    verdict_doc["warnings"] = [r.name for r in warning]

    if rejecting:
        verdict_doc["verdict"] = "rejected"
        verdict_doc["failed_checks"] = [r.name for r in rejecting]
        ledger.discard_staged()
        _move_with_manifest(feed, quarantine_dir)
        _write_verdict(quarantine_dir, feed.name, verdict_doc)
        ledger.record_file(file_hash, feed.name, "rejected")
        logger.warning("feed rejected", extra=ctx(
            feed=feed.name, failed=[r.name for r in rejecting],
            elapsed_seconds=round(time.perf_counter() - t0, 3)))
    else:
        verdict_doc["verdict"] = "accepted"
        _move_with_manifest(feed, accepted_dir)
        _write_verdict(accepted_dir, feed.name, verdict_doc)
        ledger.record_file(file_hash, feed.name, "accepted")
        if cfg.cross_file_duplicates != "off":
            ledger.commit_staged(file_hash)
        else:
            ledger.discard_staged()
        logger.info("feed accepted", extra=ctx(
            feed=feed.name, warnings=verdict_doc["warnings"],
            elapsed_seconds=round(time.perf_counter() - t0, 3)))

    verdict_doc["elapsed_seconds"] = round(time.perf_counter() - t0, 3)
    return verdict_doc


def process_inbox(inbox: Path, accepted_dir: Path, quarantine_dir: Path,
                  cfg: Config, ledger: Ledger) -> dict:
    accepted_dir.mkdir(parents=True, exist_ok=True)
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    feeds = sorted(p for p in inbox.glob("*.csv") if p.is_file())
    summary = {"processed": 0, "accepted": 0, "rejected": 0,
               "duplicate_delivery": 0, "verdicts": []}
    for feed in feeds:
        doc = process_feed(feed, accepted_dir, quarantine_dir, cfg, ledger)
        summary["processed"] += 1
        v = doc["verdict"]
        summary[v if v in summary else "rejected"] += 1
        summary["verdicts"].append({"feed": doc["feed"], "verdict": v})
    return summary


def _move_with_manifest(feed: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(feed), dest_dir / feed.name)
    mpath = feed.with_suffix(feed.suffix + ".manifest.json")
    if mpath.exists():
        shutil.move(str(mpath), dest_dir / mpath.name)


def _write_verdict(dest_dir: Path, feed_name: str, doc: dict) -> None:
    out = dest_dir / f"{feed_name}.verdict.json"
    out.write_text(json.dumps(doc, indent=2, default=str) + "\n")


def _quarantine(feed: Path, quarantine_dir: Path, doc: dict, ledger: Ledger,
                file_hash: str, reason: str,
                results: list[CheckResult] | None = None) -> dict:
    doc["verdict"] = "rejected"
    doc["detail"] = reason
    if results:
        doc["checks"] = [r.as_dict() for r in results]
    _move_with_manifest(feed, quarantine_dir)
    _write_verdict(quarantine_dir, feed.name, doc)
    ledger.record_file(file_hash, feed.name, "rejected")
    logger.warning("feed quarantined", extra=ctx(feed=feed.name, reason=reason))
    return doc
