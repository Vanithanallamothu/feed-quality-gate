"""S3-compatible landing zone adapter (optional, requires boto3).

Pattern: feeds land under s3://bucket/inbox/, the gate downloads each to
a local staging directory, runs the identical local pipeline, then
uploads the file plus verdict to accepted/ or quarantine/ prefixes and
removes the inbox object only after the upload succeeds (move semantics
without a rename primitive, since S3 has none).

Works against AWS S3 or MinIO; the docker-compose file in this repo
starts a MinIO for local end-to-end runs. Credentials come exclusively
from the standard AWS environment variables or profile chain; this
module never touches secrets itself.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from .config import Config
from .gate import process_feed
from .ledger import Ledger
from .logging_setup import ctx, get_logger

logger = get_logger("fqgate.s3")


def process_s3_inbox(bucket: str, cfg: Config, ledger: Ledger,
                     endpoint_url: str | None = None,
                     inbox_prefix: str = "inbox/",
                     accepted_prefix: str = "accepted/",
                     quarantine_prefix: str = "quarantine/") -> dict:
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError(
            "S3 mode requires the s3 extra: pip install 'feed-quality-gate[s3]'"
        ) from exc

    s3 = boto3.client("s3", endpoint_url=endpoint_url)
    listing = s3.list_objects_v2(Bucket=bucket, Prefix=inbox_prefix)
    keys = [o["Key"] for o in listing.get("Contents", [])]
    feed_keys = sorted(k for k in keys if k.endswith(".csv"))

    summary = {"processed": 0, "accepted": 0, "rejected": 0,
               "duplicate_delivery": 0, "verdicts": []}
    with tempfile.TemporaryDirectory() as td:
        staging = Path(td)
        accepted_dir = staging / "accepted"
        quarantine_dir = staging / "quarantine"
        for key in feed_keys:
            name = key.rsplit("/", 1)[-1]
            local = staging / name
            s3.download_file(bucket, key, str(local))
            mkey = key + ".manifest.json"
            if mkey in keys:
                s3.download_file(bucket, mkey, str(local) + ".manifest.json")

            doc = process_feed(local, accepted_dir, quarantine_dir, cfg, ledger)
            dest_prefix = accepted_prefix if doc["verdict"] == "accepted" else quarantine_prefix
            dest_dir = accepted_dir if doc["verdict"] == "accepted" else quarantine_dir

            for suffix in ("", ".manifest.json", ".verdict.json"):
                fname = name + suffix
                fpath = dest_dir / fname
                if fpath.exists():
                    s3.upload_file(str(fpath), bucket, dest_prefix + fname)
            # Remove from inbox only after outputs are safely uploaded.
            s3.delete_object(Bucket=bucket, Key=key)
            if mkey in keys:
                s3.delete_object(Bucket=bucket, Key=mkey)

            summary["processed"] += 1
            v = doc["verdict"]
            summary[v if v in summary else "rejected"] += 1
            summary["verdicts"].append({"feed": name, "verdict": v})
            logger.info("s3 feed processed",
                        extra=ctx(key=key, verdict=v, dest=dest_prefix))
    return summary
