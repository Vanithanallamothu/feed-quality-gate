"""Command line interface.

Local mode:
    fqgate process --inbox in/ --accepted ok/ --quarantine bad/ --ledger ledger.db

S3 mode (MinIO or AWS):
    fqgate process --s3-bucket feeds --s3-endpoint http://localhost:9000 \
        --ledger ledger.db
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .config import ConfigError, load_config
from .gate import process_inbox
from .ledger import Ledger
from .logging_setup import ctx, get_logger

logger = get_logger("fqgate.cli")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fqgate")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="command", required=True)
    proc = sub.add_parser("process", help="validate every feed in the inbox")
    proc.add_argument("--inbox")
    proc.add_argument("--accepted")
    proc.add_argument("--quarantine")
    proc.add_argument("--s3-bucket")
    proc.add_argument("--s3-endpoint", default=None)
    proc.add_argument("--ledger", required=True)
    proc.add_argument("--config", default=None)
    proc.add_argument("--summary-json", default=None,
                      help="write the run summary to this path")
    return p


def process_cmd(args: argparse.Namespace) -> int:
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        logger.error("invalid configuration", extra=ctx(error=str(exc)))
        return 2

    s3_mode = bool(args.s3_bucket)
    local_mode = bool(args.inbox)
    if s3_mode == local_mode:
        logger.error("choose exactly one mode: --inbox or --s3-bucket")
        return 2
    if local_mode and not (args.accepted and args.quarantine):
        logger.error("--accepted and --quarantine are required with --inbox")
        return 2

    ledger = Ledger(args.ledger)
    try:
        if local_mode:
            inbox = Path(args.inbox)
            if not inbox.is_dir():
                logger.error("inbox directory not found", extra=ctx(inbox=args.inbox))
                return 1
            summary = process_inbox(inbox, Path(args.accepted), Path(args.quarantine),
                                    cfg, ledger)
        else:
            from .s3_source import process_s3_inbox
            summary = process_s3_inbox(args.s3_bucket, cfg, ledger,
                                       endpoint_url=args.s3_endpoint)
    finally:
        ledger.close()

    logger.info("run summary", extra=ctx(**{k: v for k, v in summary.items()
                                            if k != "verdicts"}))
    if args.summary_json:
        Path(args.summary_json).write_text(json.dumps(summary, indent=2) + "\n")
    # Exit 0 even when feeds were rejected: rejection is the gate working.
    # Nonzero exits are reserved for the gate itself failing.
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "process":
        return process_cmd(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
